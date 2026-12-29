# Escence

A short-video inventory and expiry tracker for everyday items.

Point a short video pan at a fridge, shelf, cabinet, or kitchen counter. Escence uses a video-capable model to notice what is there, then keeps item history with explicit rules: what was seen, what is running low, what was used, and what is likely to expire. The goal is a practical, inspectable local tool, not a black box that asks a model to remember your inventory.

## Design ideas

- **State is passed, not inferred.** Each scan sends one new video plus a compact list of existing items with stable IDs. The model observes; it does not own the inventory history.
- **Models observe, the application decides.** `PRESENT`, `UNSEEN`, `CONSUMED`, and `WASTED` transitions are deterministic rules, so the same raw result can be replayed and tested.
- **Expiry is grounded.** Visible use-by or sell-by dates override estimates; otherwise expiry comes from a shelf-life preset.
- **Raw output is preserved.** Provider responses are saved as `raw_response.json`, with latency and token usage recorded in Postgres for offline replay and model comparison.
- **Audio is optional.** Missing narration or transcription produces a warning instead of failing the scan.

## Current status

Early local prototype. The tested local path currently includes:

- Gemini and Elorian Glimpse video adapters
- Pydantic contracts, Postgres storage with household-scoped row-level security
- CLI scan runner that persists inventory state, raw responses, and usage telemetry
- Deterministic state transitions with shelf-life presets and label-date override
- Shared service layer for scan execution, inventory, resolution, and daily digest
- Local FastAPI endpoints for scans, inventory, resolution, digest, and usage
- Mobile-friendly web UI served by FastAPI for upload, daily checks, and item actions
- Offline replay fixtures and an evaluation CLI
- Repeatable live benchmark CLI for comparing providers, tiers, and FPS settings
- Offline tests, Ruff checks, and GitHub Actions CI

Still in progress:

- Recording multi-provider comparison results on a small set of clips
- Hosted deployment and multi-user hardening (Phase 3)

State transitions are applied after each scan and persisted locally; replay runs the same diff path from saved raw responses without a provider call.

```mermaid
flowchart LR
    V["Video pan\n(+ optional audio)"] --> A["Provider adapter\n(Gemini / Glimpse)"]
    DB[("Postgres\ninventory & expiry")] -->|"compact item list"| A
    A --> R["raw_response.json\n(offline replay)"]
    A --> U["usage_log\n(latency, tokens, warnings)"]
    R --> D["diff_engine.py\n(deterministic rules)"]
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

The web UI supports phone video capture/upload, a required storage-location
picker, recent scans with uploaded-video preview, inventory viewing, a daily
`UNSEEN` / expiring-soon check, and per-item `Still here`, `Consumed`, and
`Wasted` actions.

Available endpoints:

- `POST /scans` — multipart video upload (`video`, required `location`, optional `tier`, `provider`, `note`)
- `GET /scans` — recent scans newest-first, optional `?limit=20`
- `GET /scans/{scan_id}/video` — stream the uploaded video for a scan
- `GET /inventory` — list inventory, optional `?status=UNSEEN`
- `GET /digest` — daily `UNSEEN` / soon-to-expire summary, optional `?horizon_days=3`
- `POST /inventory/{item_id}/resolve` — set `CONSUMED` or `WASTED` with optional date
- `POST /inventory/{item_id}/confirm` — mark an item `PRESENT` and reset misses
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
| `src/escence/db.py` | Postgres data access with household-scoped RLS transactions |
| `src/escence/migrations/` | Versioned Postgres schema and RLS SQL migrations |
| `src/escence/migrate.py` | Migration runner CLI |
| `src/escence/seed.py` | Local seeded user, household, and locations |
| `src/escence/context.py` | Local development request context before sign-in |
| `src/escence/presets.py` | Produce shelf-life windows and storage tips |
| `src/escence/cli.py` | Single-video scan CLI |
| `src/escence/adapters/gemini.py` | Gemini video adapter |
| `src/escence/adapters/glimpse.py` | Elorian Glimpse video adapter |
| `src/escence/adapters/registry.py` | Provider registry and tier/fallback resolution |
| `src/escence/service.py` | Shared scan, inventory, resolution, digest, and usage service layer |
| `src/escence/api/` | FastAPI application, request/response models, and static web UI |
| `src/escence/diff_engine.py` | Deterministic inventory state transition rules |
| `src/escence/replay.py` | Offline parsing of saved provider responses |
| `src/escence/eval_cli.py` | Fixture replay and evaluation CLI |
| `src/escence/benchmark/` | Repeatable live provider benchmark framework |
| `samples/` | Anonymized scan fixtures for offline replay |
| `config.yaml` | Tier routing, fallback providers, and local storage paths |
| `compose.yaml` | Local Postgres container |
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
| `architecture.md` | System design, constraints, and data model notes |
| `plan.md` | Milestone checklist |

## License

MIT — see [`LICENSE`](LICENSE).
