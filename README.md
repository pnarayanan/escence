# Escence

Multimodal expiry and consumption tracker for groceries and household items.

Takes a short video pan (with optional voice narration) alongside the current inventory list, extracts item updates via a configurable vision-language model, estimates expiry dates from shelf-life presets or visible labels, and tracks items through consumption or spoilage.

Status: early development (M1.1 complete: schemas, SQLite storage, config, offline DB tests).

## Overview

```mermaid
flowchart LR
    V["Video pan\n(+ optional audio)"] --> A["Provider adapter\n(Gemini / Glimpse)"]
    DB[("SQLite\ninventory & expiry")] -->|"compact item list"| A
    A --> R["raw_response.json\n(offline replay)"]
    A --> U["usage_log\n(latency, tokens, cost)"]
    R --> D["diff_engine.py\n(deterministic rules)"]
    P["Expiry presets\n& storage tips"] --> D
    D --> DB
```

- **State passing:** Each scan sends one new video plus a compact JSON list of existing items (deterministic IDs such as `veg_tomato_01`), rather than comparing two videos.
- **Offline replay:** Raw provider output is stored as `raw_response.json` so diff and expiry logic can be re-run and tested without API calls.
- **Deterministic state transitions:** Plain Python rules handle `PRESENT`, `UNSEEN` (first miss), `CONSUMED` (second consecutive miss or narrated finish), and user-reported `WASTED`.
- **Provider routing:** `config.yaml` maps `routine`, `thorough`, and `reanalyze` tiers to provider adapters and logs latency, token counts, effective FPS, cost, and warnings to `usage_log`.

## Repository Layout

| Path | Description |
| --- | --- |
| `src/escence/schemas.py` | Pydantic v2 models (`InventoryItem`, `ObservedItem`, `ScanRequest`, `ScanResult`, `ScanRecord`, `UsageLog`) |
| `src/escence/schema.sql` | SQLite DDL, constraints, foreign keys, and indexes |
| `src/escence/db.py` | `sqlite3` CRUD helpers |
| `config.yaml` | Tier routing and local storage paths |
| `.env.example` | Environment variable template (copy to `.env`) |
| `tests/test_db.py` | Offline unit tests for the schema and DB helpers |
| `architecture.md` | System design, constraints, and data model notes |
| `plan.md` | Milestone checklist |

## Quickstart

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
uv run ruff check .
uv run pytest -v
```

Offline tests require no API keys. For live scans, copy `.env.example` to `.env` and set the provider key(s).
