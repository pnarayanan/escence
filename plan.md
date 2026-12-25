---

### `~/ws/escence/PLAN.md`

```markdown
# Escence — Milestone Plan

## Phase 1: Core Loop & CLI Eval Harness (Weekend MVP — Mac mini)
- [ ] **M1.1 Repo & DB:** Init `uv` project, `config.yaml`, `.env.example`, `schemas.py`, and plain `sqlite3` `db.py` (`inventory_items`, `scans`, `usage_log`).
- [ ] **M1.2 First Live Scan:** Build `adapters/base.py` + first adapter (`glimpse.py` or `gemini.py`) and `worker.py`. Run one `.mp4` scan and save `raw_response.json` to disk.
- [ ] **M1.3 Replay & Tests:** Build `diff_engine.py` + offline replay command. Commit 2–3 anonymized JSON fixtures in `samples/` and verify rules with `uv run pytest` (zero API keys needed).
- [ ] **M1.4 Multi-Model Eval:** Add a second provider (`gemini.py` or LiteLLM/OpenRouter gateway). Run 5–10 clips comparing tiers, `auto` vs fixed `video_fps`, tokens, latency, and warnings.

## Phase 2: Local API & Minimal Web UI
- [ ] **M2.1 FastAPI Routes:** `POST /scans`, `GET /inventory`, `POST /inventory/{item_id}/resolve`, `GET /usage`.
- [ ] **M2.2 Simple 3-Screen UI:** Scan upload, Inventory list, Morning Check (`UNSEEN` items with Still Here / Finished / Re-analyze).

## Phase 3: Cloud & Portfolio Polish
- [ ] Move DB to Supabase, artifacts to Cloudflare R2, API to Fly.io/Railway, telemetry to Langfuse/Helicone.
- [ ] Add GitHub Actions CI (`ruff` + `pytest`) and publish benchmark table in `README.md`.

## Phase 4: iPhone App & North Star
- [ ] Build iOS client (SwiftUI or Expo) against the hosted FastAPI endpoints.
- [ ] Add barcode lookup, categories, expiry presets, notifications, and per-user auth.
