"""Benchmark planning and execution."""

import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from escence.adapters.base import ScanAdapter
from escence.adapters.registry import build_adapter, resolve_tier_config
from escence.benchmark.models import (
    BenchmarkProgress,
    BenchmarkReport,
    BenchmarkRunResult,
    BenchmarkTarget,
    TokenPricing,
    estimate_cost,
)
from escence.config import TierConfig
from escence.schemas import ScanRequest, ScanTier, StorageLocation


def _safe_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    return token.strip("_") or "run"


def build_targets(
    tiers: dict[ScanTier, TierConfig],
    fallbacks: dict[str, TierConfig],
    providers: Sequence[str],
    scan_tiers: Sequence[ScanTier],
    video_fps_values: Sequence[str | float],
) -> list[BenchmarkTarget]:
    """Expand providers, tiers, and video_fps overrides into target configs."""
    targets: list[BenchmarkTarget] = []
    for provider in providers:
        for scan_tier in scan_tiers:
            base_config = resolve_tier_config(tiers, fallbacks, scan_tier, provider)
            for fps_value in video_fps_values:
                if fps_value == "auto":
                    fps: str | float = "auto"
                else:
                    fps = float(fps_value)
                    if fps <= 0:
                        raise ValueError("video_fps must be 'auto' or a positive number")
                target_config = base_config.model_copy(update={"video_fps": fps})
                targets.append(
                    BenchmarkTarget(
                        provider=provider,
                        tier=scan_tier,
                        tier_config=target_config,
                    )
                )
    return targets


def _raw_filename(
    video_index: int,
    video: Path,
    target: BenchmarkTarget,
    repeat_index: int,
) -> str:
    fps_label = _safe_token(str(target.tier_config.video_fps))
    return (
        f"{video_index:02d}_{_safe_token(video.stem)}"
        f"__{_safe_token(target.provider)}"
        f"__{target.tier.value}"
        f"__fps-{fps_label}"
        f"__r{repeat_index:02d}.json"
    )


def _lookup_pricing(
    pricing: Mapping[str, TokenPricing] | None,
    provider: str,
    model: str,
) -> TokenPricing | None:
    if not pricing:
        return None
    return pricing.get(f"{provider}/{model}") or pricing.get(model)


def run_benchmark(
    *,
    videos: Sequence[Path],
    targets: Sequence[BenchmarkTarget],
    artifact_dir: Path,
    adapters: Mapping[str, ScanAdapter] | None = None,
    pricing: Mapping[str, TokenPricing] | None = None,
    note: str | None = None,
    location: StorageLocation = StorageLocation.COUNTER,
    repeat: int = 1,
    progress: Callable[[BenchmarkProgress], None] | None = None,
) -> BenchmarkReport:
    """Run each video against each target and collect comparable telemetry."""
    if repeat < 1:
        raise ValueError("repeat must be at least 1")

    created_at = datetime.now(UTC)
    raw_dir = artifact_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    adapter_map = dict(adapters or {})
    timestamp = created_at.strftime("%Y%m%d_%H%M%S")

    runs: list[BenchmarkRunResult] = []
    run_index = 0
    total_runs = len(videos) * len(targets) * repeat

    for video_index, video in enumerate(videos, start=1):
        for target in targets:
            adapter = adapter_map.get(target.provider)
            if adapter is None:
                adapter = build_adapter(target.provider)
                adapter_map[target.provider] = adapter

            for repeat_index in range(1, repeat + 1):
                run_index += 1
                scan_id = f"bench_{timestamp}_{run_index:03d}"
                request = ScanRequest(
                    scan_id=scan_id,
                    video_path=str(video),
                    location=location,
                    tier=target.tier,
                    narration_notes=note,
                )
                started = time.perf_counter()
                event_base = {
                    "current": run_index,
                    "total": total_runs,
                    "video": str(video),
                    "provider": target.provider,
                    "model": target.tier_config.model,
                    "tier": target.tier,
                    "requested_video_fps": target.tier_config.video_fps,
                    "repeat_index": repeat_index,
                }
                if progress is not None:
                    progress(BenchmarkProgress(**event_base, status="started"))

                try:
                    output = adapter.run_scan(request, target.tier_config)
                except Exception as exc:
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    error = f"{type(exc).__name__}: {exc}"
                    runs.append(
                        BenchmarkRunResult(
                            video=str(video),
                            provider=target.provider,
                            model=target.tier_config.model,
                            tier=target.tier,
                            requested_video_fps=target.tier_config.video_fps,
                            repeat_index=repeat_index,
                            status="error",
                            latency_ms=elapsed_ms,
                            error=error,
                        )
                    )
                    if progress is not None:
                        progress(
                            BenchmarkProgress(
                                **event_base,
                                status="error",
                                latency_ms=elapsed_ms,
                                error=error,
                            )
                        )
                    continue

                raw_path = raw_dir / _raw_filename(
                    video_index,
                    video,
                    target,
                    repeat_index,
                )
                raw_path.write_text(
                    json.dumps(output.raw_response, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )

                usage = output.usage
                pricing_entry = _lookup_pricing(
                    pricing,
                    target.provider,
                    target.tier_config.model,
                )
                cost = estimate_cost(
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.reasoning_tokens,
                    pricing_entry,
                )
                observations_count = len(output.result.observations)
                runs.append(
                    BenchmarkRunResult(
                        video=str(video),
                        provider=target.provider,
                        model=target.tier_config.model,
                        tier=target.tier,
                        requested_video_fps=target.tier_config.video_fps,
                        repeat_index=repeat_index,
                        status="ok",
                        latency_ms=usage.latency_ms,
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        reasoning_tokens=usage.reasoning_tokens,
                        estimated_cost_usd=cost,
                        observations_count=observations_count,
                        warnings=list(output.result.warnings),
                        raw_response_path=str(raw_path.relative_to(artifact_dir)),
                    )
                )
                if progress is not None:
                    progress(
                        BenchmarkProgress(
                            **event_base,
                            status="ok",
                            latency_ms=usage.latency_ms,
                            input_tokens=usage.input_tokens,
                            output_tokens=usage.output_tokens,
                            reasoning_tokens=usage.reasoning_tokens,
                            observations_count=observations_count,
                        )
                    )

    return BenchmarkReport(
        created_at=created_at,
        note=note,
        videos=[str(video) for video in videos],
        runs=runs,
    )
