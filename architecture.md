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
- Native mobile client.

## Stack

- **Runtime:** Python 3.12+, managed with `uv`.
- **Models and config:** Pydantic v2 and PyYAML (`config.yaml`).
- **Storage:** Postgres via `psycopg` (local Postgres runs in Docker Compose; no ORM in v1).
- **Object storage:** local filesystem in development; private Cloudflare R2 bucket with presigned URLs in hosted queue mode.
- **API and worker:** FastAPI web service plus a background worker using the same Docker image; Postgres job table for queueing/leases.
- **Media:** `ffmpeg` (used only for frame extraction when a model lacks native video input).
- **Tests and lint:** `pytest` and `ruff`.
- **Deployment target:** containerized FastAPI web + worker with managed Postgres and private-network DB access; telemetry, retention, spend caps, and restore drills remain M6 work.

## Design Rules

1. **State passing:** send one video plus a compact JSON list of existing items (deterministic IDs such as `veg_tomato_01`, no DB timestamps).
2. **Conservative occlusion** (implemented in `diff_engine.py`, not in the model prompt):
   - Seen -> `PRESENT` (reset `missed_scans = 0`).
   - Misses alone never consume an item; it stays `UNSEEN` and `missed_scans` keeps counting.
   - Only an empty spot, narrated finish, or explicit user action resolves an item (`CONSUMED` or `WASTED` with `resolved_at`).
   - Each scan covers one household-configured storage location (seeded defaults plus optional custom names); only items in that location can be missed.
   - Empty-spot or narrated-finish signals apply only to the matching item ID, wherever it is stored.
3. **Expiry dates:** use `observed_expires_at` when a label date is detected and keep `expiry_source=label` until a newer label appears; otherwise compute `bought_at + shelf_life_days` using whole-word/plural/longest-match food presets and the location's storage kind (`fridge`, `freezer`, `pantry`, `counter`). Household timezone determines “today” for expiry, digest, and household daily quotas.
4. **Item naming:** prompts ask for plain 1–3 word grocery names, separate optional `brand`, fixed `category`, `identified`, and `amount_left` (`full`/`some`/`low`/`unknown`); unexpected values degrade gracefully instead of failing a scan. Unidentified items are collapsed in the UI and excluded from reminders/digest suggestions.
5. **Audio degradation:** missing or failed transcription records a warning and does not fail the scan.
6. **Tooling defaults:** web search tools are disabled on routine scans (`tools: []` on Glimpse).
7. **Telemetry:** every live run inserts a row in `usage_log` with `provider`, `model`, `latency_ms`, `input_tokens`, `output_tokens`, `reasoning_tokens`, `video_fps_effective`, `frames_processed`, `estimated_cost_usd`, and `warnings`.
8. **Queued hosted scans:** one active scan per household; browser uploads directly to private R2; worker claims jobs with `FOR UPDATE SKIP LOCKED` leases, renews leases while running, retries temporary failures with backoff, and verifies its lease token before atomically saving inventory changes and marking the scan complete.
9. **Idempotent paid calls:** the worker persists a scan artifact containing the raw provider response, normalized result, and usage telemetry to R2 immediately after the provider responds. Retries reuse that artifact and do not call the provider or record duplicate usage.
10. **Limits and timeouts:** server-side provider/tier allowlists, upload size/type checks, daily per-household scan quota, a global UTC-day scan/spend cap, and explicit provider polling/request timeouts.
11. **Retention and deletion:** the worker deletes videos older than the retention window (default 30 days) and marks `scans.video_deleted_at`; raw model artifacts and inventory history remain. Scan, account, and household deletion remove associated local/R2 artifacts; sole-member household deletion and ownership transfer are handled transactionally.
12. **Privacy and readiness:** `/privacy` serves a plain-language privacy page; `/health` is process-only and `/ready` verifies database connectivity. External error tracking/alerts and a restore drill remain M6 follow-ups.

## Layers

- **Models (`src/escence/schemas.py`):** Pydantic v2 contracts shared across adapters, transition logic, and storage.
- **Storage (`src/escence/migrations/`, `src/escence/db.py`):** Postgres persistence behind household-scoped functions with row-level security returning Pydantic models; the `locations` table holds seeded defaults and household-defined names; `jobs` holds queued/leased worker jobs and `claim_next_job` is a narrowly scoped security-definer function for worker claiming.
- **Object storage and worker (`src/escence/storage.py`, `src/escence/worker.py`):** R2 presigning/download/upload plus the background worker loop, lease heartbeat, retry classification, fencing, and atomic result application.
- **Config (`config.yaml`, `src/escence/config.py`):** Maps `routine`, `thorough`, and `reanalyze` tiers to provider adapters, sets local paths, and defines server-side API limits/allowlists.
- **Auth (`src/escence/auth.py`, `src/escence/admin.py`):** Validates OIDC claims, stores hashed sessions, claims single-use invites, and creates household memberships.
- **Presets (`src/escence/presets.py`):** Shelf-life windows and storage tips for common vegetables, used when no label date is visible.
- **Provider adapters (`src/escence/adapters/`):** Thin wrappers per model provider (Gemini first, then Elorian Glimpse) returning normalized `ScanResult`, raw JSON, and `UsageLog`.
- **Transition logic and orchestration:** Deterministic Python rules (`PRESENT` / `UNSEEN` / `CONSUMED` / `WASTED`) in `diff_engine.py`; replay helpers and fixtures; shared service layer (`service.py`); CLI, FastAPI, and static web UI.
