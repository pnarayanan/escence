# Plan

## Phase 1: Core Pipeline (Local)

- [x] **M1.1 Schema and storage:** `uv` project, `config.yaml`, `.env.example`, Pydantic `schemas.py`, SQLite `schema.sql` and `db.py` (`scans`, `inventory_items`, `usage_log`), `README.md`, and offline `test_db.py`.
- [x] **M1.2 First live scan and presets:** add `presets.py` (produce shelf-life windows and storage tips), `adapters/base.py`, first provider adapter (`gemini.py`), and `cli.py`. Run one `.mp4`/`.mov` scan and persist `raw_response.json`.
- [x] **M1.3 Diff engine, replay, and CLI:** add `diff_engine.py` (state, occlusion, and expiry rules), wire it into scan persistence, 3 anonymized JSON fixtures in `samples/`, `eval_cli.py`, offline replay tests, and CI (`uv run pytest`).
- [ ] **M1.4 Multi-provider evaluation:** benchmark framework and initial 2-clip Gemini/Glimpse run are done; expand to 5 to 10 clips comparing tiers, `auto` vs. fixed `video_fps`, latency, token counts, cost, warnings, and record the results.

## Phase 2: Local API and Web UI

- [x] **M2.1 FastAPI endpoints:** `POST /scans`, `GET /inventory`, `GET /digest`, `POST /inventory/{item_id}/resolve` (`CONSUMED` or `WASTED` with date), and `GET /usage`.
- [x] **M2.2 Minimal web UI:** mobile-friendly scan upload, expiring items list with storage tips, and daily check for `UNSEEN` items (`Still here`, `Consumed`, `Wasted`).
- [x] **M2.3 Household isolation and auth:** Postgres RLS, Google OIDC, hashed sessions, invite-only onboarding, join invites, API hardening, and household-scoped data access.
- [x] **M2.4 Household locations and dashboard polish:** seeded default locations plus custom household locations, location-grouped inventory sections, inline add-location UI, and compact collapsed scan history.
- [x] **M2.5 Trustworthy dates, names, and storage kinds:** whole-word/longest food preset matching, per-storage shelf lives, label-date preservation, household timezone, plain-name prompt fields, and cleaner inventory display.
- [x] **M2.6 Self-updating inventory and Today view:** shared scan-apply layer, forgotten-ID matching, partial-scan protection, spaced automatic consumption with undo/questions, restock/move handling, shared shopping list with RLS, Today/Shopping/Scan/Kitchen layout, compact scan, account-menu history/invites.

## Phase 3: Hosted Service and CI

- [x] Move persistence to Postgres with household RLS, add Dockerfile + Render Blueprint, and deploy with scanning disabled pending the worker/R2 pipeline.
- [x] Add background worker/job queue with leases, retries, quiet shutdown, and idempotent artifact reuse; direct-to-R2 private uploads/artifacts; one-active-scan and daily scan quotas; provider polling/request timeouts.
- [x] Configure production R2 bucket/CORS/secrets, add the worker service in Render, and enable hosted scanning after verification.
- [x] Add video retention cleanup (30 days), scan/account/household deletion including R2 artifacts, privacy page, global daily scan/spend cap, and database readiness endpoint.
- [ ] Add structured hosted error tracking/alerts, backup automation, and complete a restore drill (M6).
- [x] Add GitHub Actions CI (`ruff` and `pytest`).
- [ ] Record broader provider benchmark results in `README.md`.

## Phase 4: Later Expansion

- [ ] Barcode lookup, receipt OCR, and reorder integrations.
- [ ] Additional item categories (cosmetics, electronics, returnable items).
- [ ] Habit analysis, nutrition-based suggestions, reports, scheduled notifications, and preparation links.
- [x] Native iOS client foundation (Slice 1) against the hosted FastAPI endpoints; remaining slices tracked below.

## Phase 5: Native iOS App

- [x] **Slice 1 backend:** verify native Google ID tokens (signature, issuer, expiry, allowed audience, nonce), issue hashed Escence bearer sessions, support bearer auth on data endpoints, enforce invite/terms/verified-email/household-isolation rules, and skip cookie CSRF only for bearer requests with no session cookie.
- [x] **Slice 1 iOS:** `ios/` Xcode project (`app.escence.ios`), Google sign-in, Keychain token storage, sign out, invite-link/code entry with terms consent, real Today screen (questions/undo, urgent items, next-item line, Used it/Tossed), API error handling, and Swift unit tests built from captured API responses.
- [ ] **Slice 2 scanning:** pick a location, record/choose a video, shrink to 720p and 60 seconds max, consent once to sending video to the named AI provider, upload to the signed URL with progress, poll the result, and handle denied permission, lost connection, app closed mid-upload, failed scans, and daily limits.
- [ ] **Slice 3:** shared Shopping list, simple Kitchen list, in-app account deletion, and a local morning reminder (no reminder when nothing is urgent).
- [ ] **Later:** Sign in with Apple (after Apple Developer approval), invite deep links, push notifications, UI tests, and App Store setup.
- [ ] Keep the web app working throughout and never commit secrets or Apple private keys.
