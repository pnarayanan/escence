# Architecture

Escence tracks item inventory, storage recommendations, and expiry dates from short video pans with optional voice narration.

## Scope

Initial scope (v1):

- **Category:** vegetables and groceries.
- **Input:** short `.mp4` video pan (optional audio track) sent to a video-capable model adapter (`gemini` or `glimpse`).
- **Expiry estimation:** shelf-life presets and storage tips (`fridge`, `outside_dry`, `outside_wet`), overridden when a visible use-by or sell-by date is detected in the video.
- **State tracking:** pass the current compact item list with each new video and apply deterministic state rules in Python.
- **Outcomes:** record `CONSUMED` or `WASTED` with dates, and produce a daily summary of `UNSEEN` and soon-to-expire items.
- **Evaluation:** persist raw model JSON for offline replay and log provider telemetry (`usage_log`) to compare latency, token usage, cost, and accuracy across models.

Out of scope for v1 (schema fields remain compatible):

- Barcode scanning, receipt OCR, and reorder APIs.
- Non-grocery categories (cosmetics, electronics, returnable items).
- Nutrition targets, habit analysis, and spending reports.
- Scheduled push notifications and recipe link lookup.
- Sign in with Apple, invite deep links, push notifications, UI tests, and App Store/TestFlight setup for the iOS app (Slices 1–3 are implemented in `ios/`).

## Stack

- **Runtime:** Python 3.12+, managed with `uv`.
- **Models and config:** Pydantic v2 and PyYAML (`config.yaml`).
- **Storage:** Postgres via `psycopg` (local Postgres runs in Docker Compose; no ORM in v1).
- **Object storage:** local filesystem in development; private Cloudflare R2 bucket with presigned URLs in hosted queue mode.
- **API and worker:** FastAPI web service plus a background worker using the same Docker image; Postgres job table for queueing/leases.
- **Media:** `ffmpeg` (used only for frame extraction when a model lacks native video input).
- **iOS client (Slices 1–3):** SwiftUI (iOS 17+), `GoogleSignIn` iOS SDK via Swift Package Manager, Keychain session storage, `AVFoundation`/`PhotosUI` for video capture/import/export, `UserNotifications` for the local morning reminder, and XcodeGen (`ios/project.yml`) for the generated Xcode project. The Xcode project lives in the same repository but remains separate from the Python package.
- **Tests and lint:** `pytest`, `ruff`, and Xcode unit tests for the iOS client.
- **Deployment target:** containerized FastAPI web + worker with managed Postgres and private-network DB access; telemetry, retention, spend caps, and restore drills remain M6 work.

## Design Rules

1. **State passing:** send one video plus a compact JSON list of existing items (deterministic IDs such as `veg_tomato_01`, no DB timestamps).
2. **Conservative occlusion** (implemented in `diff_engine.py`, not in the model prompt):
   - Seen -> `PRESENT` (reset `missed_scans = 0`).
   - A single miss does not consume an item; it becomes `UNSEEN` and can be auto-consumed only after the spaced-miss rule below.
   - Empty spot, narrated finish, automatic spaced misses, or explicit user action resolves an item (`CONSUMED` or `WASTED` with `resolved_at`).
   - Each scan covers one household-configured storage location (seeded defaults plus optional custom names); only items in that location can be missed.
   - Empty-spot or narrated-finish signals apply only to the matching item ID, wherever it is stored.
3. **Expiry dates:** use `observed_expires_at` when a label date is detected and keep `expiry_source=label` until a newer label appears; otherwise compute `bought_at + shelf_life_days` using whole-word/plural/longest-match food presets and the location's storage kind (`fridge`, `freezer`, `pantry`, `counter`). Household timezone determines “today” for expiry, digest, and household daily quotas.
4. **Item naming:** prompts ask for plain 1–3 word grocery names, separate optional `brand`, fixed `category`, `identified`, and `amount_left` (`full`/`some`/`low`/`unknown`); unexpected values degrade gracefully instead of failing a scan. Unidentified items are collapsed in the UI and excluded from reminders/digest suggestions.
5. **Self-updating inventory:** match forgotten IDs only when one unmatched active item of the same food is in the scanned location; ignore misses on partial views (<half expected items in location); after 2 good misses 12h apart (3 for freezer/pantry) mark `CONSUMED` with `resolved_by=scan`; expired missing items become a `used_or_tossed` question instead; restocks reset `bought_at`; fridge→freezer restarts with freezer estimate and freezer→fridge gets a short ~3-day estimate.
6. **Shopping list:** one shared open entry per food with RLS; auto-add when items are finished or low (skip leftovers/unidentified); clear on later new/restocked scan; 14-day cooldown after dismissal; undoing an auto-resolution removes the entry it created.
7. **Audio degradation:** missing or failed transcription records a warning and does not fail the scan.
8. **Tooling defaults:** web search tools are disabled on routine scans (`tools: []` on Glimpse).
9. **Telemetry:** every live run inserts a row in `usage_log` with `provider`, `model`, `latency_ms`, `input_tokens`, `output_tokens`, `reasoning_tokens`, `video_fps_effective`, `frames_processed`, `estimated_cost_usd`, and `warnings`.
10. **Queued hosted scans:** one active scan per household; browser uploads directly to private R2; worker claims jobs with `FOR UPDATE SKIP LOCKED` leases, renews leases while running, retries temporary failures with backoff, and verifies its lease token before atomically saving inventory changes and marking the scan complete.
11. **Idempotent paid calls:** the worker persists a scan artifact containing the raw provider response, normalized result, and usage telemetry to R2 immediately after the provider responds. Retries reuse that artifact and do not call the provider or record duplicate usage.
12. **Limits and timeouts:** server-side provider/tier allowlists, upload size/type checks, daily per-household scan quota, a global UTC-day scan/spend cap, and explicit provider polling/request timeouts.
13. **Retention and deletion:** the worker deletes videos older than the retention window (default 30 days) and marks `scans.video_deleted_at`; raw model artifacts and inventory history remain. Scan, account, and household deletion remove associated local/R2 artifacts; sole-member household deletion and ownership transfer are handled transactionally.
14. **Privacy and readiness:** `/privacy` serves a plain-language privacy page; `/health` is process-only and `/ready` verifies database connectivity. External error tracking/alerts and a restore drill remain M6 follow-ups.
15. **Native sign-in:** the iOS app obtains a Google ID token bound to a client-generated nonce and posts it to `/auth/native/google`. The backend verifies the token signature, issuer, expiry, nonce, and that the audience is one of our configured Google client IDs; it then applies the same invite, verified-email, terms, and household-isolation rules as the web flow. Escence issues its own random bearer token, stores only its hash in `sessions`, and the app keeps the raw token in the Keychain. Bearer requests without a session cookie skip the cookie `Origin` check; cookie-authenticated browser writes still require it.
16. **Grounded recipe ideas:** meal ideas come from a curated catalog and deterministic matching—no model call. Preferences (diet, cuisines, meals, max prep, avoid/allergies) are stored per household; avoid terms expand common groups (dairy, nuts, gluten, eggs, soy, fish, meat). Only active, identified, non-pending, non-expired items count as available. Recipes are filtered by preferences and hard exclusions, ranked by ingredient coverage plus an expiring-soon bonus, and returned only when there is real inventory overlap. Missing ingredients can be added to the shared Shopping list; oil, salt, and spices are assumed pantry staples, and the UI warns users to check labels for allergies.

## Layers

- **Models (`src/escence/schemas.py`):** Pydantic v2 contracts shared across adapters, transition logic, and storage.
- **Storage (`src/escence/migrations/`, `src/escence/db.py`):** Postgres persistence behind household-scoped functions with row-level security returning Pydantic models; the `locations` table holds seeded defaults and household-defined names; `jobs` holds queued/leased worker jobs and `claim_next_job` is a narrowly scoped security-definer function for worker claiming.
- **Object storage and worker (`src/escence/storage.py`, `src/escence/worker.py`):** R2 presigning/download/upload plus the background worker loop, lease heartbeat, retry classification, fencing, and atomic result application.
- **Config (`config.yaml`, `src/escence/config.py`):** Maps `routine`, `thorough`, and `reanalyze` tiers to provider adapters, sets local paths, and defines server-side API limits/allowlists.
- **Recipes (`src/escence/recipes.py`):** Curated recipe catalog plus deterministic preference/avoid filtering, inventory ingredient matching, expiry-urgency scoring, and missing-ingredient calculation. `meal_preferences` is a household-scoped RLS table (migration `0010`).
- **Auth (`src/escence/auth.py`, `src/escence/google_auth.py`, `src/escence/admin.py`):** Validates OIDC/Google ID-token claims, stores hashed sessions, claims single-use invites, and creates household memberships. Native bearer sessions use the same `sessions` table and authorization checks as browser sessions.
- **Presets (`src/escence/presets.py`):** Shelf-life windows and storage tips for common vegetables, used when no label date is visible.
- **Provider adapters (`src/escence/adapters/`):** Thin wrappers per model provider (Gemini first, then Elorian Glimpse) returning normalized `ScanResult`, raw JSON, and `UsageLog`.
- **Transition logic and orchestration:** Deterministic Python rules (`PRESENT` / `UNSEEN` / `CONSUMED` / `WASTED`) in `diff_engine.py`; replay helpers and fixtures; shared service layer (`service.py`); CLI, FastAPI, and static web UI.

## iOS client (Slices 1–3 + Cook)

- **Project:** `ios/Escence.xcodeproj` is generated from `ios/project.yml`; bundle ID `app.escence.ios`; SwiftUI app target plus an `EscenceTests` unit-test target. Public client settings live in `ios/Config/Local.xcconfig` (API base URL, Google iOS client identifiers, signing Team ID); Apple private keys and OAuth secrets never do. The app icon is a full-bleed forest/cream leaf mark in `Assets.xcassets/AppIcon.appiconset`.
- **Sign-in:** `GoogleSignInService` runs the Google SDK flow with a fresh random nonce, then `SessionStore` posts the Google ID token to `/auth/native/google` together with an optional pasted invite link/code and terms acceptance. The backend returns an Escence bearer token, saved through `KeychainTokenStore` (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`). On launch `SessionStore` restores the token via `/auth/me`; a 401 clears it, and network failures keep it for retry.
- **API client:** `APIClient` builds Swift `Codable` models from the real API response shapes (snake_case, `YYYY-MM-DD` dates, ISO-8601 timestamps), attaches `Authorization: Bearer`, and maps the API's `{detail: {code, message}}` errors to typed `APIError` values. It supports JSON, form-urlencoded, and multipart requests. Captured responses in `ios/EscenceTests/Fixtures/` guard against model drift.
- **Shell:** `MainTabView` keeps the shared brand header above a five-tab shell: Today, Cook, Shopping, Scan, Kitchen. The header has one icon-only Account button (no duplicate bottom Account tab); it pushes `AccountView` horizontally onto a `NavigationStack`, hides the tab bar on that destination, and relies on the standard back button. Each tab reloads when it reappears so scan results and actions show up across Today/Cook/Shopping/Kitchen without manual pull-to-refresh.
- **Today:** `TodayViewModel` loads `/inventory` and `/digest` together and applies the same rules as the web UI: pending questions and automatic-resolution undo first, then up to five identified, unanswered items expiring within three days; otherwise a "next item" line or "Nothing urgent right now." Actions call `/inventory/{id}/resolve` (`CONSUMED`/`WASTED`) or `/confirm` and reload. A 401 during any action returns the app to sign-in.
- **Cook:** `CookViewModel` loads `/meal-preferences` and `/meal-ideas` together, supports All/Breakfast/Lunch/Dinner filtering via `?meal=`, and opens `MealPreferencesSheet` (diet, cuisine/meal chips, prep-time menu, comma-separated avoid/allergies). Each idea shows uses with expiry hints, missing ingredients, prep/cuisine/diet meta, expandable steps, and an “Add missing to shopping” button backed by `/meal-ideas/{recipe_id}/add-missing`; added recipes switch to an “Added to shopping” state.
- **Scanning:** `ScanVideoProcessor` uses `AVAssetExportSession` (`AVAssetExportPreset1280x720`) to trim every source to 60 seconds and produce an MP4 under the 75 MB API limit. Recording uses `UIImagePickerController` after camera/microphone permission prompts; library selection uses `PhotosPicker`. Before the first upload, a one-time sheet names the provider (`Google Gemini`) and explains video/audio processing; consent is stored in `UserDefaults`.
  - Queue mode (`scan_mode=queue`, production): `POST /scans` returns a signed R2 URL, `ScanUploader` PUTs the file directly to R2 with progress, then `POST /scans/{id}/complete` enqueues it and the app polls `GET /scans/{id}` until `COMPLETED`/`FAILED`.
  - Sync mode (`scan_mode=sync`, local): the file is sent as multipart to `POST /scans` and the completed response is mapped into the same result view.
  - Recovery: `PendingScanStore` persists the scan id, local video path, signed upload URL/method/headers, and expiry before upload. On launch the Scan tab checks the pending scan: completed/failed results are shown and cleared; queued/processing scans resume polling; an unexpired awaiting-upload scan resumes uploading; expired/missing uploads delete the stale scan server-side and ask for the video again. Network failures keep the pending record for Retry. Daily limits, budget pause, disabled scanning, active-scan conflicts, failed scans, storage errors, and permission denials map to explicit copy.
- **Shopping:** `ShoppingViewModel` loads the shared open list, adds items, marks purchased/dismissed, and exposes a plain-text ShareLink. Reasons mirror web copy (`finished …`, `tossed … — buy less?`, `running low`).
- **Kitchen:** `KitchenBuilder` groups identified active items by configured location, sorts by expiry then name, adds unassigned locations when needed, and separates unidentified and resolved items. Rows expand to show Still here (for `UNSEEN`), Used it, and Tossed; actions reload inventory and Today picks up the change on its next appearance.
- **Account:** pushed page reachable from the icon-only header button, showing role, timezone, household ID copy, sign out, the morning-reminder controls, and—for owners—an **Invite someone** card backed by `POST /households/{id}/invites` with Copy/Share for the single-use 7-day link. Destructive actions are hidden inside a collapsed **Danger zone** disclosure: owners get **Start fresh** (`DELETE /households/{id}/data`, clearing inventory/scans/videos/usage/jobs/shopping while keeping the household, locations, invites, and meal preferences; active scans return 409) and everyone gets **Delete account** (`DELETE /auth/account`), each with confirmation. Deletion or a 401 ends the local session, clears the Keychain token, signs out the Google SDK, and cancels pending reminder state. The web Account panel has the same Invite someone section and collapsed **Danger zone** with Start fresh, Delete account, and Delete household; the web dashboard adds a top-level **Cook — From your kitchen** card with a preferences dialog and meal-type chips.
- **Morning reminder:** `MorningReminder` stores the latest attention list from Today (question items first, then urgent use-first items) and, when enabled, schedules one local notification for the next chosen hour:minute via `UNCalendarNotificationTrigger`. It cancels any pending reminder when the attention list is empty, so nothing fires when nothing is urgent. Enabling requests notification permission; denial leaves the toggle off with a Settings hint. Notification scheduling itself is one-shot and rescheduled on Today loads/actions.
- **Apple sign-in:** deliberately absent from the Xcode project and native API until Apple Developer enrollment is approved. The session/API structure leaves room to add an Apple ID-token verifier and provider button later.
