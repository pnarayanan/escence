# Plan

## Phase 1: Core Pipeline (Local)

- [x] **M1.1 Schema and storage:** `uv` project, `config.yaml`, `.env.example`, Pydantic `schemas.py`, SQLite `schema.sql` and `db.py` (`scans`, `inventory_items`, `usage_log`), `README.md`, and offline `test_db.py`.
- [x] **M1.2 First live scan and presets:** add `presets.py` (produce shelf-life windows and storage tips), `adapters/base.py`, first provider adapter (`gemini.py`), and `cli.py`. Run one `.mp4`/`.mov` scan and persist `raw_response.json`.
- [x] **M1.3 Diff engine, replay, and CLI:** add `diff_engine.py` (state, occlusion, and expiry rules), wire it into scan persistence, 3 anonymized JSON fixtures in `samples/`, `eval_cli.py`, offline replay tests, and CI (`uv run pytest`).
- [ ] **M1.4 Multi-provider evaluation:** add a second adapter (`glimpse.py` or `gemini.py`). Run 5 to 10 clips comparing tiers, `auto` vs. fixed `video_fps`, latency, token counts, cost, and warnings.

## Phase 2: Local API and Web UI

- [x] **M2.1 FastAPI endpoints:** `POST /scans`, `GET /inventory`, `GET /digest`, `POST /inventory/{item_id}/resolve` (`CONSUMED` or `WASTED` with date), and `GET /usage`.
- [x] **M2.2 Minimal web UI:** mobile-friendly scan upload, expiring items list with storage tips, and daily check for `UNSEEN` items (`Still here`, `Consumed`, `Wasted`).

## Phase 3: Hosted Service and CI

- [ ] Move database to Postgres (Supabase), scan artifacts to R2, API to Fly.io or Railway, and telemetry to Langfuse or Helicone.
- [ ] Add GitHub Actions CI (`ruff` and `pytest`) and record provider benchmark results in `README.md`.

## Phase 4: Later Expansion

- [ ] Barcode lookup, receipt OCR, and reorder integrations.
- [ ] Additional item categories (cosmetics, electronics, returnable items).
- [ ] Habit analysis, nutrition-based suggestions, reports, scheduled notifications, and preparation links.
- [ ] Native iOS client against the hosted FastAPI endpoints.
