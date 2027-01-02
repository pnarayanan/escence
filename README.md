# Escence

**Stay on top of your kitchen. Waste less.**

Escence keeps track of what’s in your kitchen so you can use things in time, waste less, and plan what to get. Record a short video pan of a fridge, shelf, cabinet, or counter; Escence uses a video-capable model to notice what is there, then keeps item history with explicit rules: what was seen, what is running low, what was used, and what is likely to expire. The goal is a practical, inspectable local tool, not a black box that asks a model to remember your inventory.

## Design ideas

- **State is passed, not inferred.** Each scan sends one new video plus a compact list of existing items with stable IDs. The model observes; it does not own the inventory history.
- **Models observe, the application decides.** `PRESENT`, `UNSEEN`, `CONSUMED`, and `WASTED` transitions are deterministic rules, so the same raw result can be replayed and tested.
- **Expiry is grounded.** Visible use-by or sell-by dates override estimates; otherwise expiry comes from a shelf-life preset.
- **Raw output is preserved.** Provider responses are saved as `raw_response.json`, with latency and token usage recorded in Postgres for offline replay and model comparison.
- **Audio is optional.** Missing narration or transcription produces a warning instead of failing the scan.

## Current status

Early prototype. The tested path currently includes:

- Gemini and Elorian Glimpse video adapters
- Pydantic contracts, Postgres storage with household-scoped row-level security
- Google OIDC and optional Sign in with Apple, hashed server-side sessions, verified-email account linking, invite-only onboarding, and owner join invites
- Native iOS app under `ios/` (Slices 1–3 + Cook): Google and Apple ID-token sign-in with Keychain bearer sessions; Today with questions, undo, and Used it/Tossed; video scanning with 720p/60-second compression, one-time AI-provider consent, direct R2 upload progress, polling, and interrupted-scan recovery; shared Shopping list; grouped Kitchen list; account deletion; local morning reminder that stays silent when nothing is urgent; and a refreshed leaf app icon
- **Cook** on both web and iOS: household meal preferences (diet, cuisines, meals, prep time, avoid/allergies), curated recipe ideas grounded in active inventory and ranked toward expiring items, pantry-staple assumptions, and one-tap adding of missing ingredients to the shared Shopping list
- CLI scan runner that persists inventory state, raw responses, and usage telemetry
- Deterministic state transitions with whole-word shelf-life matching, per-storage estimates (fridge/freezer/pantry/counter), and label-date preservation
- Self-updating inventory: forgotten-ID matching, partial-scan protection, careful automatic `CONSUMED` after spaced misses, 7-day undo, expired-item “Used or tossed?” questions, restock detection, and storage moves
- Today-first web UI with use-first list, questions/undo, shared shopping list with share/copy, compact scan, and Kitchen grouped by location
- Household timezone-aware expiry/digest/quota dates; plain grocery item naming fields and cleaner inventory display
- Shared service layer for scan execution, household locations, inventory, resolution, and daily digest
- Local FastAPI endpoints for scans, locations, inventory, resolution, digest, and usage
- Server-side provider/tier allowlist, upload size limits, safe API errors, and CSRF origin checks
- Mobile-friendly web UI served by FastAPI with sign-in/out state, location-grouped inventory, and compact expandable scan history
- Offline replay fixtures and an evaluation CLI
- Repeatable live benchmark CLI for comparing providers, tiers, and FPS settings
- Postgres-backed job queue and background worker with leases, retries, quiet-shutdown handling, and idempotent artifact reuse
- Direct browser uploads to private Cloudflare R2 in hosted/queue mode, with presigned upload/download URLs
- Video retention cleanup (30 days by default), plus scan, account, and household deletion including R2 artifacts
- Live cost estimates from configured per-model token prices; global daily scan/spend cap, per-household daily quota, and readiness endpoint
- Plain-language privacy and terms pages served at `/privacy` and `/terms`, linked from auth and footers
- Offline tests, Ruff checks, and GitHub Actions CI
- Docker image and Render Blueprint for web + worker + Postgres; hosted scanning can be enabled after configuring the R2 bucket and secrets

Still in progress:

- Hosted error tracking/alerts, backup automation, and a completed restore drill (M6)
- Recording broader multi-provider comparison results on a small set of clips
- Location rename/archive and first-run setup polish

Local development defaults to synchronous scans and the local filesystem. Setting `ESCENCE_STORAGE_BACKEND=r2` enables the queued flow: the browser requests a signed R2 upload URL, the worker claims the Postgres job, and results are written back atomically. State transitions are applied after each scan and persisted in Postgres; replay runs the same diff path from saved raw responses without a provider call.

```mermaid
flowchart LR
    B["Browser"] -->|"POST /scans → signed upload URL"| W["FastAPI"]
    B -->|"PUT video"| R2[("Cloudflare R2\nprivate bucket")]
    W -->|"scan + job rows"| DB[("Postgres\ninventory, scans, jobs")]
    DB -->|"claim job with lease"| K["Worker\n(same Docker image)"]
    R2 -->|"download video"| K
    K --> A["Provider adapter\n(Gemini / Glimpse)"]
    A --> Q["Scan artifact JSON\n(raw provider response + result + usage)"]
    Q --> R2
    A --> U["usage_log"]
    Q --> D["diff_engine.py\n(deterministic rules)"]
    P["Expiry presets\n& storage tips"] --> D
    D --> DB
```

Provider routing lives in `config.yaml`: `routine`, `thorough`, and `reanalyze` tiers map to adapters, with Glimpse fallback configurations for comparison runs.

## Quickstart

Requires Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and Docker (for local Postgres).

```bash
git clone https://github.com/pnarayanan/escence.git
cd escence
cp .env.example .env   # fill in provider keys; local Postgres URLs are already included
uv sync
docker compose up -d --wait db
uv run python -m escence.migrate
uv run python -m escence.seed
uv run ruff check .
uv run pytest -v
uv run python -m escence.eval_cli
```

What the setup commands do:

- `docker compose up -d --wait db` starts local Postgres on port `5433` and creates the app/migration roles and test database.
- `uv run python -m escence.migrate` applies schema/RLS migrations using `MIGRATION_DATABASE_URL`.
- `uv run python -m escence.seed` creates the deterministic local user, household, and locations used before sign-in exists.
- `uv run python -m escence.api` uses the restricted app role via `DATABASE_URL`.

Tests and replay require no API keys. For live scans, fill in `GEMINI_API_KEY` and/or `ELORIAN_API_KEY` in `.env`. Everything except `.env` is repo-driven, so a fresh machine only needs Python/`uv`, Docker, and the commands above. To reset local Postgres data, run `docker compose down -v` and repeat from `docker compose up`.

### Sign-in and invites (local)

The API and web UI support Google OIDC sign-in and optional Sign in with Apple. In Google Cloud Console, create a Web application OAuth client with:

- Authorized redirect URI: `http://127.0.0.1:8000/auth/callback`
- Scopes: `openid`, `email`, `profile`

Then set these values in `.env`:

```bash
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
ESCENCE_APP_ORIGIN=http://127.0.0.1:8000
ESCENCE_SESSION_SECRET=a-long-random-value
```

For Sign in with Apple, create an Apple Developer Services ID (for example `app.escence.web`) with return URL `https://app.escence.app/auth/apple/callback`, a Sign in with Apple key (`.p8`), and set:

```bash
APPLE_CLIENT_ID=app.escence.web
APPLE_TEAM_ID=...
APPLE_KEY_ID=...
APPLE_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----"
# or APPLE_PRIVATE_KEY_PATH=path/to/AuthKey_XXXXXXXXXX.p8
```

The web Apple button appears only when all Apple variables are configured. Accounts with the same verified email are linked across Google and Apple sign-in; Apple's Hide My Email relay address will not match an invite sent to a normal email address. Native iOS Apple sign-in verifies identity tokens against Apple's public keys and accepts audience `app.escence.ios` by default (optional `APPLE_IOS_CLIENT_ID` override) plus the configured Services ID; it does not need the p8 private key in the app.

Create the first new-household invite from the operator CLI:

```bash
uv run python -m escence.admin create-invite --email you@example.com --kind new_household
```

Start the API with `uv run python -m escence.api`, open the printed invite URL, and sign in with Google. Claiming the invite creates the household, four default locations (`fridge`, `freezer`, `pantry`, `counter`), and an owner membership. Household members can add custom locations (for example `Garage freezer`) from the web UI or `POST /locations`; the scan picker and inventory sections use the household's configured locations.

Household owners can create join-household invites in the web UI under
**Account → Invite someone**, through
`POST /households/{household_id}/invites`, or locally through:

```bash
uv run python -m escence.admin create-invite \
  --email friend@example.com \
  --kind join_household \
  --household-id <household-uuid>
```

For TestFlight/App Store external review, create an email-unbound, reusable review invite from the Render **escence-web** shell (or locally):

```bash
python -m escence.admin create-invite --kind review
# local: uv run python -m escence.admin create-invite --kind review
```

Review invites are not tied to an email, are not consumed on first use, and default to 30 days (`--ttl-days` overrides). The first verified Google/Apple account that uses the link creates an owner household; signing in again with the same account returns to that household, so reviewers can sign out, delete the account, and retry. Paste the printed link into the TestFlight/App Store review notes.

The **Account** menu shows the signed-in role and the friendly household name
(no raw internal UUID). Owners can rename the household; new households default
to a first-name name such as “Priyesh’s household.” Only owners see the invite
generator (“Invite someone to this household”); members cannot create invites.
Multiple households per account are intentionally postponed; sign-in currently
resolves the first membership.

The CLI scan command continues to use the seeded local household for local development. The API/web UI require a valid session cookie for all data endpoints, and state-changing requests require a matching `Origin` header. In production (`ESCENCE_ENV=production`), `/docs` and `/openapi.json` are disabled and session cookies are HTTPS-only.

### Native iOS app (Slices 1–3)

The SwiftUI client lives in `ios/` as its own Xcode project (bundle ID `app.escence.ios`, iOS 17+). It opens on a five-tab shell shared with the same bearer session, with a single icon-only Account button in the header:

- **Today:** pending questions, automatic-resolution undo, up to five urgent items, the “next item” line, and Used it/Tossed actions.
- **Cook:** “From your kitchen” recipe ideas with household meal preferences, meal-type filters (All/Breakfast/Lunch/Dinner), uses/missing ingredient lines, expandable steps, and one-tap “Add missing to shopping.” Preferences live in a sheet (diet, cuisines, meals, max prep time, avoid/allergies) and are stored per household.
- **Shopping:** shared household list with add, mark purchased, dismiss, reasons, and system share.
- **Scan:** record with the camera or choose a video from the library; trim to 60 seconds and export 720p MP4; choose a location and optional note; consent once to sending video (and any audio) to **Google Gemini**; upload directly to the signed R2 URL with progress; poll to completion; show observations, warnings, and failures. A pending scan is stored locally so an upload or processing job survives lost connections or the app being closed, and expired upload links are cleaned up automatically. Daily limits, paused scanning, active-scan conflicts, failed scans, storage errors, and permission denials have explicit messages.
- **Kitchen:** active inventory grouped by configured location, sorted by expiry, with expandable rows, Still here/Used it/Tossed actions, unidentified items, and recently resolved items.
- **Sign in:** **Continue with Google** and **Continue with Apple** are both native buttons on the sign-in card. Apple uses `ASAuthorizationController` with a raw app nonce; Apple receives its SHA-256 digest, and the backend verifies signature, issuer, expiry, bundle ID audience, and nonce digest. The name is sent only when Apple provides it on first authorization.
- **Account:** the header’s icon-only silhouette button pushes a full Account page from the right (tab bar hidden, standard back button). It contains role, timezone, an editable household name for owners (read-only for members; the internal UUID is no longer shown), sign out, a local morning reminder toggle/time, and—for owners—an **Invite someone to this household** card that generates a 7-day single-use join link with Copy/Share. A collapsed **Danger zone** holds **Start fresh** (owner: clears inventory, scans, videos, and shopping while keeping household/locations/preferences) and **Delete account**, each with confirmation. The reminder is rescheduled from Today and sends nothing when there are no questions or urgent items. On the web, the Account panel has the same household-name editing, **Invite someone to this household** section, and a collapsed **Danger zone** with Start fresh, Delete account, and Delete household. Web headings are shortened to **Use first / Next up**, **Buy next**, and **In your kitchen**, and a **Cook — From your kitchen** card sits at the same level as Today and Shopping.

Invite deep links, push notifications, UI test suite, and App Store/TestFlight setup remain later work.

For Sign in with Apple in Apple Developer:

1. Enable **Sign in with Apple** on the explicit App ID `app.escence.ios` and create the **Services ID** `app.escence.web` with return URL `https://app.escence.app/auth/apple/callback`, primary App ID `app.escence.ios`, and domain `app.escence.app`.
2. Create a Sign in with Apple key (`.p8`), note its Key ID and your Team ID, and set `APPLE_CLIENT_ID=app.escence.web`, `APPLE_TEAM_ID`, `APPLE_KEY_ID`, and `APPLE_PRIVATE_KEY` on Render/`.env`. The p8 key is a secret; never commit it.
3. Native iOS Apple tokens use audience `app.escence.ios` by default (override with `APPLE_IOS_CLIENT_ID` only for a different bundle ID), so no extra key is needed on device. The Xcode target includes the Sign in with Apple entitlement in `ios/Escence/Escence.entitlements`; automatic signing with Team `ESCENCE_DEVELOPMENT_TEAM` registers the capability for the App ID once enabled in the portal.

Backend setup:

1. In Google Cloud Console, create an **iOS** OAuth 2.0 client ID with bundle ID `app.escence.ios` (no client secret).
2. Set `GOOGLE_IOS_CLIENT_ID=<ios-client-id>` in `.env` and on the Render `escence-web` service. The accepted ID-token audiences are `GOOGLE_CLIENT_ID`, `GOOGLE_IOS_CLIENT_ID`, and the optional comma-separated `GOOGLE_ALLOWED_CLIENT_IDS`.
3. Deploy or run the API. `POST /auth/native/google` accepts `{"id_token", "nonce", "invite_token"?, "terms_accepted"}` and verifies the token signature, issuer, expiry, audience, and nonce. Invite claims require `terms_accepted: true`. It returns the same hashed Escence session token as `token`, usable as `Authorization: Bearer <token>`.

Xcode setup:

1. Edit `ios/Config/Local.xcconfig` and set `GOOGLE_IOS_CLIENT_ID`, `REVERSED_GOOGLE_CLIENT_ID` (the reversed client ID / iOS URL scheme shown for the iOS OAuth client), and `ESCENCE_DEVELOPMENT_TEAM` (your Apple Team ID for automatic signing). These identifiers are public configuration, not secrets. `ESCENCE_API_BASE_URL` defaults to `https://app.escence.app`; for a local backend use `http:/$()/127.0.0.1:8000`.
2. Open `ios/Escence.xcodeproj`, select the **Escence** target, and confirm the Team under **Signing & Capabilities** plus your iPhone.
3. Install and run on the device. Existing members can tap **Continue with Google** directly. New members tap **Have an invite link?**, paste the invite URL (or code), check the Terms/Privacy box, and continue with the invited Google account. The first scan asks for camera/microphone or photo access as needed and for one-time consent to send video to Google Gemini; the first morning-reminder toggle asks for notification permission.
4. Run the iOS unit tests with **Product → Test** in Xcode, or from the command line with `xcodebuild -project ios/Escence.xcodeproj -scheme Escence -destination 'platform=iOS Simulator,name=<your simulator>' test`.

`ios/Escence.xcodeproj` is generated from `ios/project.yml` with `xcodegen generate` (run from `ios/` after changing the project definition). Never put Apple `.p8` keys, OAuth client secrets, or signing profiles in the repository.

### Live scan

```bash
# Gemini (default provider)
uv run python -m escence.cli scan path/to/video.mp4 --location fridge --tier routine

# Glimpse comparison run
uv run python -m escence.cli scan path/to/video.mov --location pantry --provider glimpse --tier routine

# Optional narration note
uv run python -m escence.cli scan path/to/video.mp4 --location counter --tier routine --note "Finished the spinach"
```

Each run writes `data/scans/<scan_id>/raw_response.json`, records scan and usage rows in Postgres, and prints detected items with expiry estimates and storage tips.

### Provider benchmark

Run the same clips through a matrix of providers, tiers, and `video_fps` settings:

```bash
# Preview the run matrix without making API calls
uv run python -m escence.benchmark path/to/clips/*.MOV \
  --providers gemini glimpse \
  --tiers routine thorough \
  --video-fps auto 1.0 \
  --dry-run

# Run the benchmark and write JSON/Markdown reports plus raw responses
uv run python -m escence.benchmark path/to/clips/*.MOV \
  --providers gemini glimpse \
  --tiers routine thorough \
  --video-fps auto 1.0 \
  --output data/benchmarks/run_001
```

Reports include latency, input/output/reasoning tokens, warnings, observation counts, and optional estimated cost. Cost is left blank unless `--pricing` points to a YAML mapping of `provider/model` keys to per-million-token input, output, and reasoning rates.

## Local API

Start the FastAPI server:

```bash
uv run python -m escence.api
# Web UI: http://127.0.0.1:8000/
# Interactive docs: http://127.0.0.1:8000/docs
```

The web UI opens on **Today** with up to five things to use first, pending questions
and undo prompts for automatic changes, followed by a shared **Shopping list**,
a compact **Scan** action, and **Kitchen** inventory grouped by location and sorted
by use-by date. Invites, household name, timezone, and scan history live under
**Account**. Inventory allows per-item `Still here`, `Consumed`, `Wasted`, and undo
of automatic scan resolutions; unidentified items are collapsed and excluded from
reminders and shopping suggestions. Signed-out visitors see a sign-in prompt; the
apex host (`escence.app`) serves the public landing page while
`app.escence.app` serves the application.

Auth endpoints:

- `GET /auth/login` — start Google OIDC sign-in; with `?invite=<token>` shows the sign-up consent page (terms checkbox) first
- `GET /auth/google` — start Google OIDC sign-in for an invite after terms acceptance (`invite`, `terms=1`)
- `GET /auth/apple` — start Sign in with Apple (`invite`, `terms=1`); requires Apple Developer env vars
- `POST /auth/apple/callback` — Apple form_post callback; verifies Apple ID token and links by verified email
- `GET /auth/providers` — public availability of configured sign-in providers (`google`, `apple`)
- `GET /auth/callback` — Google OIDC callback; records terms acceptance for invite sign-ups
- `POST /auth/native/google` — native iOS Google sign-in; verifies a Google ID token (signature, issuer, expiry, allowed audience, nonce), requires an invite plus terms for new/join claims, and returns an Escence bearer token
- `POST /auth/native/apple` — native iOS Apple sign-in; verifies an Apple identity token (signature, issuer, expiry, bundle/Services ID audience, SHA-256 nonce digest), accepts `name` on first authorization, and returns an Escence bearer token. Returning users can sign in without an `email` claim.
- `GET /auth/needs-invite` — invite-required page
- `POST /auth/logout` — revoke the bearer token (JSON response) or cookie session (redirect), and clear the cookie
- `GET /auth/me` — current user, household, role, timezone, and `scan_mode` (`sync` or `queue`); accepts a session cookie or Bearer token
- `GET /auth/session` — whether a valid session exists (including accounts with no household)

Data endpoints accept either the browser session cookie or `Authorization: Bearer <token>`. The `Origin` CSRF check is skipped only for bearer requests that carry no session cookie; browser cookie requests still require it.

Authenticated data endpoints:

- `POST /scans` — sync mode: multipart video upload (`video`, required `location`, optional `tier`, `provider`, `note`); queue mode: metadata form (`location`, `video_name`, optional `content_type`, `tier`, `provider`, `note`) returning a signed upload URL
- `POST /scans/{scan_id}/complete` — queue mode: verify the uploaded R2 object and enqueue the scan (idempotent)
- `GET /scans/{scan_id}` — scan status/detail for polling, including observations once completed
- `GET /scans` — recent safe scan summaries newest-first, optional `?limit=20`
- `GET /scans/{scan_id}/video` — stream the uploaded video (or redirect to a short-lived signed URL in R2 mode)
- `GET /inventory` — list inventory, optional `?status=UNSEEN`
- `GET /locations` — list the household's configured storage locations and kinds
- `POST /locations` — add a household location (`{"name": "Garage freezer", "kind": "freezer"}`; name normalized to snake_case)
- `PATCH /households/{household_id}/timezone` — owner sets the household IANA timezone (`auto: true` lets first sign-in detection replace UTC)
- `GET /digest` — daily `UNSEEN`, soon-to-expire, auto-resolved, and pending-question summary, optional `?horizon_days=3`
- `GET /shopping-list` — shared household open shopping-list entries
- `POST /shopping-list` — add a manual shopping entry (`{"name": "Oat milk"}`)
- `PATCH /shopping-list/{item_id}` — mark an entry `purchased` or `dismissed`
- `GET /meal-preferences` — household meal preferences (defaults: any diet, any cuisine, all meals, 45 min prep)
- `PUT /meal-preferences` — save diet, cuisines, meal types, avoid/allergy ingredients, and max prep time for the household
- `GET /meal-ideas` — ranked recipe ideas grounded in active inventory; optional `?meal=breakfast|lunch|dinner` and `?limit=1..6` (default 3)
- `POST /meal-ideas/{recipe_id}/add-missing` — add a recipe’s missing ingredients to the shared Shopping list (idempotent for open entries)
- `POST /inventory/{item_id}/resolve` — set `CONSUMED` or `WASTED` with optional date; adds automatic shopping suggestions unless leftovers/unidentified
- `POST /inventory/{item_id}/confirm` — mark an item `PRESENT` and reset misses; also undoes an automatic scan resolution
- `GET /usage` — usage telemetry, optional `?scan_id=...`
- `PATCH /households/{household_id}/name` — owner renames the household (1–60 characters, whitespace normalized)
- `POST /households/{household_id}/invites` — owner creates a join-household invite
- `DELETE /scans/{scan_id}` — delete a completed/failed scan and its stored artifacts; inventory stays
- `DELETE /households/{household_id}/data` — owner clears inventory, scans, videos, usage logs, jobs, and shopping list while keeping the household, locations, invites, and meal preferences; active scans must finish first
- `DELETE /households/{household_id}` — owner deletes the household, data, and stored artifacts
- `DELETE /auth/account` — delete the signed-in account, transferring ownership or removing sole-member households; also available from `/auth/needs-invite` when an account has no household
- `GET /privacy` — public plain-language privacy page
- `GET /terms` — public plain-language terms of service
- `GET /health` — public process health check
- `GET /ready` — public readiness check (verifies database connectivity)

For LAN access from a phone, bind to all interfaces:

```bash
ESCENCE_API_HOST=0.0.0.0 uv run python -m escence.api
```

### Queued scans with R2 and a worker

Hosted deployments use queue mode so video uploads never pass through the web process and long provider calls run in a separate worker. Local sync mode remains the default.

Required environment variables for queue mode (set on **both** web and worker unless noted):

```bash
ESCENCE_STORAGE_BACKEND=r2
ESCENCE_R2_BUCKET=escence-scans
ESCENCE_R2_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com
ESCENCE_R2_ACCESS_KEY_ID=...
ESCENCE_R2_SECRET_ACCESS_KEY=...
# Worker only:
GEMINI_API_KEY=...
ELORIAN_API_KEY=...
```

Create a private Cloudflare R2 bucket and an S3 API token with Object Read & Write access for that bucket. Add a CORS policy on the bucket allowing the app origin to upload directly:

```json
[
  {
    "AllowedOrigins": ["https://app.escence.app"],
    "AllowedMethods": ["PUT", "GET", "HEAD"],
    "AllowedHeaders": ["Content-Type"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3000
  }
]
```

Run the worker locally or in its own process:

```bash
# Process queued jobs continuously
uv run python -m escence.worker

# Process at most one job (useful for debugging)
uv run python -m escence.worker --once
```

Queue behaviour:

- `POST /scans` creates an `AWAITING_UPLOAD` scan and returns a short-lived presigned R2 `PUT` URL.
- The browser uploads the file directly to R2, then calls `POST /scans/{scan_id}/complete`.
- Completion verifies size/content type and creates one Postgres job; repeated calls are idempotent.
- The worker claims jobs with leases, renews leases while the provider call runs, retries transient failures with exponential backoff, and fences stale workers before saving results.
- After the provider responds, the worker saves the raw response + normalized result + usage artifact to R2. If the worker dies before finishing, a retry reuses that artifact instead of paying for a second model call.
- Each household can have one active scan at a time and is limited to `api.daily_scan_limit` scans per UTC day (default 10).
- A global UTC-day safety cap (`api.global_daily_scan_limit`, `api.global_daily_spend_cap_usd`) pauses new scans across all households. Spend uses `estimated_cost_usd`, calculated from configured `pricing` token rates; keep those rates current in `config.yaml`.
- The worker also runs video retention cleanup at startup and every `retention.cleanup_interval_seconds`: videos older than `retention.video_days` (default 30) are deleted from local storage/R2 and marked `video_deleted_at`; scan results and raw model artifacts remain available.
- Scan, account, and household deletion remove corresponding R2 objects; deleting a scan keeps inventory items and detaches their history references.

The Render Blueprint includes the `escence-worker` service and leaves `ESCENCE_SCANNING_ENABLED=false` on the web service until the R2 bucket, CORS policy, and secrets are in place. After adding the `ESCENCE_R2_*` values and provider keys to both services, sync the Blueprint and set `ESCENCE_SCANNING_ENABLED=true` on `escence-web`.

## Repository layout

| Path | Description |
| --- | --- |
| `src/escence/schemas.py` | Pydantic v2 contracts for inventory, scans, and usage logs |
| `src/escence/db.py` | Postgres data access with household-scoped RLS transactions, jobs, and leases |
| `src/escence/storage.py` | Private object storage abstraction, R2 presigning, and key helpers |
| `src/escence/worker.py` | Background worker for queued scans, retries, leases, and idempotent saves |
| `src/escence/migrations/` | Versioned Postgres schema, RLS, and queue SQL migrations |
| `src/escence/migrate.py` | Migration runner CLI |
| `src/escence/seed.py` | Local seeded user, household, and locations |
| `src/escence/context.py` | Local development request context |
| `src/escence/auth.py` | OIDC claim validation, hashed sessions, and invite completion |
| `src/escence/google_auth.py` | Native iOS Google ID-token verification (signature, issuer, expiry, audience, nonce) |
| `src/escence/recipes.py` | Curated recipe catalog, preference/avoid filters, inventory matching, urgency ranking, and missing-ingredient calculation |
| `src/escence/admin.py` | Operator CLI for invites |
| `ios/` | SwiftUI Xcode project for the native iPhone app (`app.escence.ios`) |
| `ios/Config/Local.xcconfig` | Public local iOS config: API base URL, Google iOS client identifiers, and signing Team ID (no secrets) |
| `ios/EscenceTests/Fixtures/` | Captured API responses used to keep Swift models aligned with the backend |
| `ios/EscenceTests/` | Swift unit tests for auth/session, Today, scanning/recovery, Shopping, Kitchen, and reminder planning |
| `src/escence/presets.py` | Produce shelf-life windows and storage tips |
| `src/escence/cli.py` | Single-video scan CLI |
| `src/escence/adapters/gemini.py` | Gemini video adapter |
| `src/escence/adapters/glimpse.py` | Elorian Glimpse video adapter |
| `src/escence/adapters/registry.py` | Provider registry and tier/fallback resolution |
| `src/escence/service.py` | Shared scan, inventory, resolution, digest, and usage service layer |
| `src/escence/api/` | FastAPI application, auth/session routes, request/response models, and static web UI/landing page |
| `Dockerfile` | Production container image (non-root, `$PORT`-aware) |
| `.dockerignore` | Keeps local artifacts/secrets out of the image |
| `compose.yaml` | Local Postgres container |
| `render.yaml` | Render Blueprint for web + worker services, Postgres, and migrations |
| `src/escence/diff_engine.py` | Deterministic inventory state transition rules |
| `src/escence/replay.py` | Offline parsing of saved provider responses |
| `src/escence/eval_cli.py` | Fixture replay and evaluation CLI |
| `src/escence/benchmark/` | Repeatable live provider benchmark framework |
| `samples/` | Anonymized scan fixtures for offline replay |
| `config.yaml` | Tier routing, fallback providers, and local storage paths |
| `docker/postgres/init.sql` | Local DB roles and test database bootstrap |
| `.env.example` | Environment variable template (copy to `.env`) |
| `.github/workflows/ci.yml` | GitHub Actions lint and test workflow |
| `tests/conftest.py` | Postgres migration/seed fixtures and test isolation |
| `tests/test_db.py` | Postgres CRUD, constraints, and RLS isolation tests |
| `tests/test_scan_pipeline.py` | Adapter, preset, config, and CLI tests |
| `tests/test_diff_engine.py` | State-transition and expiry rule tests |
| `tests/test_eval_cli.py` | Replay parsing and fixture evaluation tests |
| `tests/test_benchmark.py` | Benchmark planning, runner, and report tests |
| `tests/test_service.py` | Service-layer inventory, resolution, and digest tests |
| `tests/test_api.py` | FastAPI endpoint and upload tests |
| `tests/test_auth.py` | OIDC claims, sessions, and invite tests |
| `tests/test_native_auth.py` | Native Google ID-token verification, bearer sessions, CSRF rules, and invite/terms tests |
| `tests/test_recipes.py`, `tests/test_meal_api.py` | Recipe matching, preference/avoid filters, urgency ranking, meal API, and household isolation |
| `tests/test_api_auth.py` | HTTP OIDC callback, CSRF, docs, and upload-limit tests |
| `tests/test_api_isolation.py` | Route coverage and household isolation tests |
| `tests/test_queue.py` | Queue API flow, job leases, retries, and worker idempotency tests |
| `tests/test_storage.py` | R2 storage configuration, presigning, and round-trip tests |
| `architecture.md` | System design, constraints, and data model notes |
| `plan.md` | Milestone checklist |

## License

MIT — see [`LICENSE`](LICENSE).
