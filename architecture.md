# Escence — Architecture

## North Star
Escence is a multi-model video inventory & expiry tracker (eventually an iPhone app for personal use and friends, plus a public GitHub portfolio project). Long-term goals include cloud hosting, push reminders, multi-category tracking (groceries, cosmetics, electronics, etc.), barcode lookup, and dynamic routing across proprietary and open-weight models.

## V1 Scope (What We're Building First)
A lean, local-first Python backend + CLI eval harness on Mac mini:
1. Take a short fridge video pan (+ optional narration) and current item list from SQLite.
2. Send it to a configurable AI model (Elorian Glimpse, Gemini, Claude, OpenAI, or open-weight via LiteLLM/OpenRouter).
3. Save the untouched `raw_response.json` beside the video (`scan_id`) for **$0 offline replay**.
4. Run simple deterministic diff rules (plain Python, no separate service) to update SQLite.

## Stack
- **Language:** Python 3.12+ managed with `uv`
- **API & Schemas:** FastAPI + Pydantic v2
- **Database:** Built-in `sqlite3` (no SQLAlchemy/ORM in V1)
- **Model Routing:** `config.yaml` mapping `routine` / `thorough` / `reanalyze` tiers to provider adapters
- **Media:** `ffmpeg` (for frame extraction if a model lacks native video)
- **Testing & Lint:** `pytest` (offline replay tests) + `ruff`
- **Future Cloud / iOS Path:** Supabase (Postgres), Cloudflare R2, Fly.io/Railway, Langfuse/Helicone, and SwiftUI/Expo iOS client.

## Core Rules
- **State passing, not two videos:** Send the new video + compact `inventory_items` JSON (deterministic IDs like `veg_tomato_01`).
- **Conservative occlusion (just `if` statements in `diff_engine.py`):**
  - Seen → `PRESENT` (reset `missed_scans = 0`)
  - 1st miss → `UNSEEN` (ask in Morning Check)
  - 2nd consecutive miss, empty spot, or narrated finish → `CONSUMED`
- **Soft audio degradation:** Missing/failed transcription logs a warning; it never fails the scan.
- **No unneeded web search:** Disable search tools by default on routine scans (`tools: []` on Glimpse).
- **Log every run:** Store `provider`, `model`, `latency_ms`, `input_tokens`, `output_tokens`, `reasoning_tokens`, `video_fps_effective`, `frames_processed`, `estimated_cost_usd`, and `warnings` in `usage_log`.

## Repo Layout
```text
escence/
├── ARCHITECTURE.md
├── PLAN.md
├── config.yaml          # Model tier routing (switch providers here)
├── .env.example
├── pyproject.toml
├── src/escence/
│   ├── schemas.py       # ScanRequest, ScanResult, UsageLog
│   ├── db.py            # Plain sqlite3 wrapper + schema.sql
│   ├── diff_engine.py   # Deterministic state & occlusion rules
│   ├── adapters/        # base.py, glimpse.py, gemini.py, gateway.py
│   ├── worker.py        # Orchestrates scan -> save raw JSON -> diff -> DB
│   ├── eval_cli.py      # CLI scan, replay, and benchmark table
│   └── api.py           # FastAPI endpoints (Phase 2)
├── samples/             # Anonymized raw_response.json fixtures ($0 demo mode)
└── tests/
