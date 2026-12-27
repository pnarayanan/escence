"""Minimal CLI to run one video scan, save raw JSON, and print expiry estimates."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from escence import db
from escence.adapters.base import ScanAdapter
from escence.adapters.gemini import GeminiAdapter
from escence.adapters.glimpse import GlimpseAdapter
from escence.config import TierConfig, load_config, load_dotenv
from escence.diff_engine import process_scan
from escence.presets import estimate_expiry
from escence.schemas import ScanRecord, ScanRequest, ScanStatus, ScanTier, today_utc


def _make_scan_id(now: datetime | None = None) -> str:
    ts = now or datetime.now(UTC)
    return f"scan_{ts.strftime('%Y%m%d_%H%M%S')}"


def _save_raw_json(scans_dir: Path, scan_id: str, raw_response: dict) -> Path:
    out_path = scans_dir / scan_id / "raw_response.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(raw_response, indent=2, ensure_ascii=False) + "\n"
    out_path.write_text(text, encoding="utf-8")
    return out_path


def _resolve_tier_config(
    tiers: dict[ScanTier, TierConfig],
    fallbacks: dict[str, TierConfig],
    tier: ScanTier,
    provider_override: str | None,
) -> TierConfig:
    if provider_override is None:
        return tiers[tier]
    tier_cfg = tiers[tier]
    if tier_cfg.provider == provider_override:
        return tier_cfg
    fallback_key = f"{provider_override}_{tier.value}"
    if fallback_key in fallbacks:
        return fallbacks[fallback_key]
    raise ValueError(
        f"No config found for provider '{provider_override}' and tier '{tier.value}' "
        f"(expected 'fallbacks.{fallback_key}' in config.yaml)."
    )


def _build_adapter(provider: str) -> ScanAdapter:
    if provider == "gemini":
        return GeminiAdapter()
    if provider == "glimpse":
        return GlimpseAdapter()
    raise ValueError(f"Unsupported provider '{provider}'. Expected 'gemini' or 'glimpse'.")


def run_single_scan(
    video_path: Path,
    *,
    tier: ScanTier = ScanTier.ROUTINE,
    provider: str | None = None,
    note: str | None = None,
    config_path: str | None = None,
    adapter: ScanAdapter | None = None,
) -> Path:
    """Run one live scan, store raw JSON + metadata + usage in SQLite, and print summary."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    load_dotenv()
    cfg = load_config(config_path)
    tier_cfg = _resolve_tier_config(cfg.tiers, cfg.fallbacks, tier, provider)
    active_adapter = adapter or _build_adapter(tier_cfg.provider)

    conn = db.connect(cfg.storage.db_path)
    db.init_db(conn)
    scan_id = _make_scan_id()
    record = ScanRecord(
        scan_id=scan_id,
        video_path=str(video_path),
        tier=tier,
        status=ScanStatus.PENDING,
    )
    db.upsert_scan(conn, record)

    try:
        current_items = db.list_items(conn)
        request = ScanRequest(
            scan_id=scan_id,
            video_path=str(video_path),
            tier=tier,
            narration_notes=note,
            inventory_items=current_items,
        )
        print(
            f"[{scan_id}] Uploading and analyzing {video_path} "
            f"with {tier_cfg.provider}/{tier_cfg.model}..."
        )
        output = active_adapter.run_scan(request, tier_cfg)
        raw_path = _save_raw_json(cfg.storage.scans_dir, scan_id, output.raw_response)

        completed = record.model_copy(
            update={
                "raw_response_path": str(raw_path),
                "status": ScanStatus.COMPLETED,
                "transcript": output.result.transcript,
                "warnings": output.result.warnings,
            }
        )
        db.upsert_scan(conn, completed)
        db.add_usage_log(conn, output.usage)

        updated_items = process_scan(current_items, output.result, scan_id)
        for item in updated_items:
            db.upsert_item(conn, item)
    except Exception as exc:
        failed = record.model_copy(update={"status": ScanStatus.FAILED, "error": str(exc)})
        db.upsert_scan(conn, failed)
        raise
    finally:
        conn.close()

    today = today_utc()
    print(f"[{scan_id}] Saved raw response: {raw_path}")
    print(f"[{scan_id}] Latency: {output.usage.latency_ms} ms")
    print(
        f"[{scan_id}] Tokens: in={output.usage.input_tokens} "
        f"out={output.usage.output_tokens} reasoning={output.usage.reasoning_tokens}"
    )
    if output.result.transcript:
        print(f"[{scan_id}] Transcript: {output.result.transcript}")
    if output.result.warnings:
        print(f"[{scan_id}] Warnings: {', '.join(output.result.warnings)}")

    print(f"\nDetected items ({len(output.result.observations)}):")
    for obs in output.result.observations:
        expires_at, storage_tip = estimate_expiry(obs.name, today, obs.observed_expires_at)
        exp_str = expires_at.isoformat() if expires_at else "unknown"
        tip_str = storage_tip or "unknown"
        parts = [obs.name, f"expires={exp_str}", f"storage={tip_str}"]
        if obs.location:
            parts.append(f"location={obs.location}")
        if obs.quantity_note:
            parts.append(f"qty={obs.quantity_note}")
        if obs.confidence is not None:
            parts.append(f"conf={obs.confidence:.2f}")
        if obs.notes:
            parts.append(f"notes={obs.notes}")
        flags = []
        if obs.empty_spot:
            flags.append("empty_spot")
        if obs.narrated_finished:
            flags.append("narrated_finished")
        flag_str = f" [{', '.join(flags)}]" if flags else ""
        print(f"- {' | '.join(parts)}{flag_str}")

    print(f"\nInventory ({len(updated_items)} items):")
    for item in updated_items:
        expires = item.expires_at.isoformat() if item.expires_at else "unknown"
        storage = item.storage_tip or "unknown"
        print(
            f"- {item.id} | {item.name} | status={item.status.value} | "
            f"missed={item.missed_scans} | expires={expires} | storage={storage}"
        )

    return raw_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Escence CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_parser = sub.add_parser("scan", help="Run a single video scan and save raw_response.json")
    scan_parser.add_argument("video", type=Path, help="Path to a short .mp4/.mov video")
    scan_parser.add_argument(
        "--provider",
        choices=["gemini", "glimpse"],
        default=None,
        help="Override provider from config.yaml (uses fallbacks.<provider>_<tier>)",
    )
    scan_parser.add_argument(
        "--tier",
        choices=[t.value for t in ScanTier],
        default=ScanTier.ROUTINE.value,
        help="Model tier from config.yaml",
    )
    scan_parser.add_argument("--note", default=None, help="Optional text narration note")
    scan_parser.add_argument("--config", default=None, help="Path to config.yaml")

    args = parser.parse_args(argv)
    if args.command == "scan":
        run_single_scan(
            args.video,
            tier=ScanTier(args.tier),
            provider=args.provider,
            note=args.note,
            config_path=args.config,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
