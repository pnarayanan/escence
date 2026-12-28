# Escence

A short-video inventory and expiry tracker for everyday items.

Point a short video pan at a fridge, shelf, cabinet, or kitchen counter. Escence uses a video-capable model to notice what is there, then keeps item history with explicit Python rules: what was seen, what is running low, what was used, and what is likely to expire. The goal is a practical, inspectable local tool, not a black box that asks a model to remember your inventory.

## Design ideas

- **State is passed, not inferred.** Each scan sends one new video plus a compact list of existing items with stable IDs. The model observes; it does not own the inventory history.
- **Models observe, Python decides.** `PRESENT`, `UNSEEN`, `CONSUMED`, and `WASTED` transitions are deterministic rules, so the same raw result can be replayed and tested.
- **Expiry is grounded.** Visible use-by or sell-by dates override estimates; otherwise expiry comes from a shelf-life preset.
- **Raw output is preserved.** Provider responses are saved as `raw_response.json`, with latency and token usage recorded in SQLite for offline replay and model comparison.
- **Audio is optional.** Missing narration or transcription produces a warning instead of failing the scan.

## Current status

Early working prototype (Phase 1). The tested path currently includes:

- Gemini and Elorian Glimpse video adapters
- Pydantic contracts, SQLite storage (`scans`, `inventory_items`, `usage_log`)
- CLI scan runner that persists inventory state, raw responses, and usage telemetry
- Deterministic state transitions with shelf-life presets and label-date override
- Shared service layer for scan execution, inventory, resolution, and daily digest
- Local FastAPI endpoints for scans, inventory, resolution, digest, and usage
- Offline replay fixtures and an evaluation CLI
- Repeatable live benchmark CLI for comparing providers, tiers, and FPS settings
- Offline tests, Ruff checks, and GitHub Actions CI

Still in progress:

- Recording multi-provider comparison results on a small set of clips
- Minimal web UI (Phase 2)

State transitions are applied after each scan and persisted locally; replay runs the same diff path from saved raw responses without a provider call.

```mermaid
flowchart LR
    V["Video pan\n(+ optional audio)"] --> A["Provider adapter\n(Gemini / Glimpse)"]
    DB[("SQLite\ninventory & expiry")] -->|"compact item list"| A
    A --> R["raw_response.json\n(offline replay)"]
    A --> U["usage_log\n(latency, tokens, warnings)"]
    R --> D["diff_engine.py\n(deterministic rules)"]
    P["Expiry presets\n& storage tips"] --> D
    D --> DB
```

Provider routing lives in `config.yaml`: `routine`, `thorough`, and `reanalyze` tiers map to adapters, with Glimpse fallback configurations for comparison runs.

## Quickstart

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/pnarayanan/escence.git
cd escence
uv sync
uv run ruff check .
uv run pytest -v
uv run python -m escence.eval_cli
```

Offline tests and replay require no API keys. For live scans, copy `.env.example` to `.env` and fill in the provider key(s).

### Live scan

```bash
# Gemini (default provider)
uv run python -m escence.cli scan path/to/video.mp4 --tier routine

# Glimpse comparison run
uv run python -m escence.cli scan path/to/video.mov --provider glimpse --tier routine

# Optional narration note
uv run python -m escence.cli scan path/to/video.mp4 --tier routine --note "Finished the spinach"
```

Each run writes `data/scans/<scan_id>/raw_response.json`, records scan and usage rows in `data/escence.db`, and prints detected items with expiry estimates and storage tips.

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
# Interactive docs: http://127.0.0.1:8000/docs
```

Available endpoints:

- `POST /scans` — multipart video upload (`video`, optional `tier`, `provider`, `note`)
- `GET /inventory` — list inventory, optional `?status=UNSEEN`
- `GET /digest` — daily `UNSEEN` / soon-to-expire summary, optional `?horizon_days=3`
- `POST /inventory/{item_id}/resolve` — set `CONSUMED` or `WASTED` with optional date
- `GET /usage` — usage telemetry, optional `?scan_id=...`
- `GET /health`

For LAN access from a phone, bind to all interfaces:

```bash
ESCENCE_API_HOST=0.0.0.0 uv run python -m escence.api
```

## Repository layout

| Path | Description |
| --- | --- |
| `src/escence/schemas.py` | Pydantic v2 contracts for inventory, scans, and usage logs |
| `src/escence/schema.sql` | SQLite DDL, constraints, foreign keys, and indexes |
| `src/escence/db.py` | Plain `sqlite3` persistence helpers |
| `src/escence/presets.py` | Produce shelf-life windows and storage tips |
| `src/escence/cli.py` | Single-video scan CLI |
| `src/escence/adapters/gemini.py` | Gemini video adapter |
| `src/escence/adapters/glimpse.py` | Elorian Glimpse video adapter |
| `src/escence/adapters/registry.py` | Provider registry and tier/fallback resolution |
| `src/escence/service.py` | Shared scan, inventory, resolution, digest, and usage service layer |
| `src/escence/api/` | FastAPI application and request/response models |
| `src/escence/diff_engine.py` | Deterministic inventory state transition rules |
| `src/escence/replay.py` | Offline parsing of saved provider responses |
| `src/escence/eval_cli.py` | Fixture replay and evaluation CLI |
| `src/escence/benchmark/` | Repeatable live provider benchmark framework |
| `samples/` | Anonymized scan fixtures for offline replay |
| `config.yaml` | Tier routing, fallback providers, and local storage paths |
| `.env.example` | Environment variable template (copy to `.env`) |
| `.github/workflows/ci.yml` | GitHub Actions lint and test workflow |
| `tests/test_db.py` | Schema and database helper tests |
| `tests/test_scan_pipeline.py` | Adapter, preset, config, and CLI tests |
| `tests/test_diff_engine.py` | State-transition and expiry rule tests |
| `tests/test_eval_cli.py` | Replay parsing and fixture evaluation tests |
| `tests/test_benchmark.py` | Benchmark planning, runner, and report tests |
| `tests/test_service.py` | Service-layer inventory, resolution, and digest tests |
| `tests/test_api.py` | FastAPI endpoint and upload tests |
| `architecture.md` | System design, constraints, and data model notes |
| `plan.md` | Milestone checklist |

## License

MIT — see [`LICENSE`](LICENSE).
