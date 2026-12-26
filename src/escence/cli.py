"""Minimal CLI to run one video scan, save raw JSON, and print expiry estimates."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from escence import db
from escence.adapters.gemini import GeminiAdapter
from escence.config import load_config, load_dotenv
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


def run_single_scan(
    video_path: Path,
    *,
    tier: ScanTier = ScanTier.ROUTINE,
    note: str | None = None,
    config_path: str | None = None,
    adapter: GeminiAdapter | None = None,
) -> Path:
    """Run one live scan, store raw JSON + metadata + usage in SQLite, and print summary."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    load_dotenv()
    cfg = load_config(config_path)
    tier_cfg = cfg.tiers[tier]
    if tier_cfg.provider != "gemini":
        raise ValueError(f"Only provider 'gemini' is wired up in M1.2 (got '{tier_cfg.provider}').")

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
        request = ScanRequest(
            scan_id=scan_id,
            video_path=str(video_path),
            tier=tier,
            narration_notes=note,
            inventory_items=db.list_items(conn),
        )
        print(f"[{scan_id}] Uploading and analyzing {video_path} with {tier_cfg.model}...")
        output = (adapter or GeminiAdapter()).run_scan(request, tier_cfg)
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
        flags = []
        if obs.empty_spot:
            flags.append("empty_spot")
        if obs.narrated_finished:
            flags.append("narrated_finished")
        flag_str = f" [{', '.join(flags)}]" if flags else ""
        print(f"- {obs.name}{flag_str} | expires={exp_str} | storage={tip_str}")

    return raw_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Escence CLI (M1.2 live scan)")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_parser = sub.add_parser("scan", help="Run a single video scan and save raw_response.json")
    scan_parser.add_argument("video", type=Path, help="Path to a short .mp4/.mov video")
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
            note=args.note,
            config_path=args.config,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
