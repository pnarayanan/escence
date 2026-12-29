"""CLI for repeatable live provider benchmarks."""

import argparse
from datetime import UTC, datetime
from pathlib import Path

import yaml

from escence.adapters.registry import available_providers, build_adapter
from escence.benchmark.models import BenchmarkProgress, TokenPricing
from escence.benchmark.report import render_markdown, write_report
from escence.benchmark.runner import build_targets, run_benchmark
from escence.config import load_config, load_dotenv
from escence.schemas import ScanTier, StorageLocation


def _parse_video_fps(value: str) -> str | float:
    if value == "auto":
        return "auto"
    try:
        fps = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"video_fps must be 'auto' or a positive number, got '{value}'"
        ) from exc
    if fps <= 0:
        raise argparse.ArgumentTypeError("video_fps must be positive")
    return fps


def _print_progress(event: BenchmarkProgress) -> None:
    repeat = f" r{event.repeat_index}" if event.repeat_index > 1 else ""
    prefix = (
        f"[{event.current}/{event.total}] {Path(event.video).name} | "
        f"{event.provider}/{event.tier.value}{repeat} | "
        f"fps={event.requested_video_fps} | model={event.model}"
    )
    if event.status == "started":
        print(f"{prefix} ...", flush=True)
    elif event.status == "ok":
        latency_seconds = (event.latency_ms or 0) / 1000
        print(
            f"{prefix} | ok in {latency_seconds:.1f}s | "
            f"in={event.input_tokens} out={event.output_tokens} "
            f"reasoning={event.reasoning_tokens} | items={event.observations_count}",
            flush=True,
        )
    else:
        latency_seconds = (event.latency_ms or 0) / 1000
        print(
            f"{prefix} | ERROR after {latency_seconds:.1f}s: {event.error}",
            flush=True,
        )


def _load_pricing(path: Path | None) -> dict[str, TokenPricing] | None:
    if path is None:
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if "pricing" in data and isinstance(data["pricing"], dict):
        data = data["pricing"]
    if not isinstance(data, dict):
        raise ValueError("Pricing file must map 'provider/model' keys to pricing entries")
    return {str(key): TokenPricing.model_validate(value) for key, value in data.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run repeatable Gemini/Glimpse benchmarks over local video clips"
    )
    parser.add_argument("videos", nargs="+", type=Path, help="Video clips to benchmark")
    parser.add_argument(
        "--providers",
        nargs="+",
        default=None,
        help="Providers to compare (default: providers referenced in config.yaml)",
    )
    parser.add_argument(
        "--tiers",
        nargs="+",
        choices=[tier.value for tier in ScanTier],
        default=[ScanTier.ROUTINE.value],
        help="Scan tiers to benchmark",
    )
    parser.add_argument(
        "--video-fps",
        nargs="+",
        type=_parse_video_fps,
        default=["auto"],
        dest="video_fps",
        help="video_fps values to compare, e.g. auto 1.0",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="Number of runs per video/target combination",
    )
    parser.add_argument("--note", default=None, help="Optional narration note for each scan")
    parser.add_argument(
        "--location",
        choices=[loc.value for loc in StorageLocation],
        default=StorageLocation.COUNTER.value,
        help="Storage location used for benchmark scan requests",
    )
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    parser.add_argument(
        "--pricing",
        type=Path,
        default=None,
        help="Optional YAML pricing map keyed by provider/model",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Artifact directory (default: data/benchmarks/<timestamp>)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned runs without calling any provider",
    )
    args = parser.parse_args(argv)

    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    for video in args.videos:
        if not video.is_file():
            parser.error(f"Video file not found: {video}")

    load_dotenv()
    cfg = load_config(args.config)
    providers = list(
        dict.fromkeys(args.providers or available_providers(cfg.tiers, cfg.fallbacks))
    )
    scan_tiers = [ScanTier(value) for value in args.tiers]

    try:
        targets = build_targets(
            cfg.tiers,
            cfg.fallbacks,
            providers,
            scan_tiers,
            args.video_fps,
        )
    except ValueError as exc:
        parser.error(str(exc))

    total_runs = len(args.videos) * len(targets) * args.repeat
    if args.dry_run:
        print(
            f"Planned benchmark: {len(args.videos)} video(s) x "
            f"{len(targets)} target(s) x {args.repeat} repeat(s) = {total_runs} run(s)"
        )
        for target in targets:
            reasoning = target.tier_config.reasoning_effort or "default"
            print(
                f"- {target.provider}/{target.tier.value} "
                f"model={target.tier_config.model} "
                f"video_fps={target.tier_config.video_fps} "
                f"reasoning={reasoning}"
            )
        return 0

    try:
        pricing = _load_pricing(args.pricing)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        parser.error(f"Failed to load pricing file: {exc}")

    try:
        adapters = {provider: build_adapter(provider) for provider in providers}
    except ValueError as exc:
        parser.error(str(exc))

    output_dir = args.output or (
        Path("data/benchmarks") / datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    )
    print(f"Running {total_runs} benchmark run(s)...", flush=True)
    report = run_benchmark(
        videos=args.videos,
        targets=targets,
        artifact_dir=output_dir,
        adapters=adapters,
        pricing=pricing,
        note=args.note,
        location=StorageLocation(args.location),
        repeat=args.repeat,
        progress=_print_progress,
    )
    json_path, markdown_path = write_report(report, output_dir)
    print(render_markdown(report), end="")
    print(f"\nReport JSON: {json_path}")
    print(f"Report Markdown: {markdown_path}")
    return 0 if all(run.status == "ok" for run in report.runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
