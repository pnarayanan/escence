"""Minimal CLI to run one video scan, save raw JSON, and print expiry estimates."""

import argparse
from pathlib import Path

from escence.adapters.base import ScanAdapter
from escence.context import local_context
from escence.presets import estimate_expiry
from escence.schemas import ScanTier, StorageLocation, today_utc
from escence.service import ScanOutcome, run_scan


def _print_outcome(outcome: ScanOutcome) -> None:
    scan_id = outcome.scan_id
    today = today_utc()
    print(f"[{scan_id}] Saved raw response: {outcome.raw_response_path}")
    print(f"[{scan_id}] Latency: {outcome.usage.latency_ms} ms")
    print(
        f"[{scan_id}] Tokens: in={outcome.usage.input_tokens} "
        f"out={outcome.usage.output_tokens} reasoning={outcome.usage.reasoning_tokens}"
    )
    if outcome.result.transcript:
        print(f"[{scan_id}] Transcript: {outcome.result.transcript}")
    if outcome.result.warnings:
        print(f"[{scan_id}] Warnings: {', '.join(outcome.result.warnings)}")

    print(f"\nDetected items ({len(outcome.result.observations)}):")
    for obs in outcome.result.observations:
        expires_at, storage_tip = estimate_expiry(obs.name, today, obs.observed_expires_at)
        exp_str = expires_at.isoformat() if expires_at else "unknown"
        tip_str = storage_tip or "unknown"
        parts = [obs.name, f"expires={exp_str}", f"storage={tip_str}"]
        if obs.location:
            parts.append(f"position={obs.location}")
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

    print(f"\nInventory ({len(outcome.items)} items):")
    for item in outcome.items:
        expires = item.expires_at.isoformat() if item.expires_at else "unknown"
        storage = item.storage_tip or "unknown"
        parts = [
            item.label,
            item.name,
            f"status={item.status.value}",
            f"missed={item.missed_scans}",
        ]
        if item.storage_location:
            parts.append(f"storage_location={item.storage_location.value}")
        if item.position_note:
            parts.append(f"position={item.position_note}")
        parts.extend([f"expires={expires}", f"storage={storage}"])
        print(f"- {' | '.join(parts)}")


def run_single_scan(
    video_path: Path,
    *,
    location: StorageLocation,
    tier: ScanTier = ScanTier.ROUTINE,
    provider: str | None = None,
    note: str | None = None,
    config_path: str | Path | None = None,
    adapter: ScanAdapter | None = None,
) -> Path:
    """Run one live scan through the shared service layer and print a summary."""
    context = local_context()
    outcome = run_scan(
        video_path,
        household_id=context.household_id,
        location=location,
        user_id=context.user_id,
        tier=tier,
        provider=provider,
        note=note,
        config_path=config_path,
        adapter=adapter,
        on_status=print,
    )
    _print_outcome(outcome)
    return outcome.raw_response_path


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
        "--location",
        required=True,
        choices=[loc.value for loc in StorageLocation],
        help="Storage location covered by this scan",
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
            location=StorageLocation(args.location),
            tier=ScanTier(args.tier),
            provider=args.provider,
            note=args.note,
            config_path=args.config,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
