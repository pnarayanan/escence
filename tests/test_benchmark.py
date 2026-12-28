"""Offline tests for the repeatable provider benchmark framework."""

import json
from pathlib import Path

import pytest

from escence.adapters.base import AdapterOutput
from escence.benchmark.cli import _print_progress, main
from escence.benchmark.models import (
    BenchmarkProgress,
    BenchmarkTarget,
    TokenPricing,
    estimate_cost,
)
from escence.benchmark.report import render_markdown, write_report
from escence.benchmark.runner import build_targets, run_benchmark
from escence.config import TierConfig, load_config
from escence.schemas import (
    ObservedItem,
    ScanRequest,
    ScanResult,
    ScanTier,
    UsageLog,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class _FakeAdapter:
    provider = "fake"

    def __init__(self, *, fail_after: int | None = None) -> None:
        self.calls: list[tuple[str, str, float | str]] = []
        self.fail_after = fail_after

    def run_scan(self, request: ScanRequest, tier_config: TierConfig) -> AdapterOutput:
        self.calls.append((request.scan_id, request.video_path, tier_config.video_fps))
        if self.fail_after is not None and len(self.calls) > self.fail_after:
            raise RuntimeError("provider unavailable")

        warnings = ["audio_unavailable"]
        return AdapterOutput(
            result=ScanResult(
                scan_id=request.scan_id,
                observations=[ObservedItem(name="Spinach", category="vegetable")],
                warnings=warnings,
            ),
            raw_response={"scan_id": request.scan_id, "ok": True},
            usage=UsageLog(
                scan_id=request.scan_id,
                tier=request.tier,
                provider=self.provider,
                model=tier_config.model,
                latency_ms=1234,
                input_tokens=1000,
                output_tokens=500,
                reasoning_tokens=100,
                video_fps_effective=1.0,
                warnings=warnings,
            ),
        )


def test_build_targets_resolves_fallbacks_and_fps_overrides() -> None:
    cfg = load_config(REPO_ROOT / "config.yaml")
    targets = build_targets(
        cfg.tiers,
        cfg.fallbacks,
        ["gemini", "glimpse"],
        [ScanTier.ROUTINE],
        ["auto", 1.0],
    )

    assert len(targets) == 4
    by_key = {(target.provider, target.tier_config.video_fps): target for target in targets}
    assert by_key[("gemini", "auto")].tier_config.model == "gemini-3.5-flash-lite"
    assert by_key[("glimpse", "auto")].tier_config.model == "glimpse"
    assert by_key[("glimpse", "auto")].tier_config.reasoning_effort == "high"
    assert by_key[("glimpse", 1.0)].tier_config.video_fps == 1.0


def test_run_benchmark_records_metrics_raw_files_and_reports(tmp_path: Path) -> None:
    videos = [tmp_path / "clip_a.mp4", tmp_path / "clip_b.mov"]
    for video in videos:
        video.write_bytes(b"fake-video")

    target = BenchmarkTarget(
        provider="fake",
        tier=ScanTier.ROUTINE,
        tier_config=TierConfig(provider="fake", model="fake-vlm", video_fps=1.0),
    )
    pricing = {
        "fake/fake-vlm": TokenPricing(
            input_per_million_usd=1.0,
            output_per_million_usd=2.0,
            reasoning_per_million_usd=3.0,
        )
    }
    adapter = _FakeAdapter()
    artifact_dir = tmp_path / "benchmark"
    events = []

    report = run_benchmark(
        videos=videos,
        targets=[target],
        artifact_dir=artifact_dir,
        adapters={"fake": adapter},
        pricing=pricing,
        note="offline test",
        repeat=2,
        progress=events.append,
    )

    assert len(adapter.calls) == 4
    assert len(report.runs) == 4
    assert [event.status for event in events] == ["started", "ok"] * 4
    assert [event.current for event in events if event.status == "started"] == [1, 2, 3, 4]
    assert all(event.total == 4 for event in events)
    assert events[1].input_tokens == 1000
    assert events[1].latency_ms == 1234
    assert all(run.status == "ok" for run in report.runs)
    assert all(run.observations_count == 1 for run in report.runs)
    assert all(run.input_tokens == 1000 for run in report.runs)
    assert all(run.estimated_cost_usd == pytest.approx(0.0023) for run in report.runs)
    for run in report.runs:
        assert run.raw_response_path is not None
        raw_path = artifact_dir / run.raw_response_path
        assert raw_path.is_file()
        assert json.loads(raw_path.read_text(encoding="utf-8"))["ok"] is True

    json_path, markdown_path = write_report(report, artifact_dir)
    assert json_path.is_file()
    assert markdown_path.is_file()
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "# Escence provider benchmark" in markdown
    assert "fake-vlm" in markdown
    assert "$0.002300" in markdown


def test_run_benchmark_records_errors_without_aborting(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video")
    target = BenchmarkTarget(
        provider="fake",
        tier=ScanTier.ROUTINE,
        tier_config=TierConfig(provider="fake", model="fake-vlm"),
    )
    adapter = _FakeAdapter(fail_after=1)
    events = []

    report = run_benchmark(
        videos=[video],
        targets=[target],
        artifact_dir=tmp_path / "benchmark",
        adapters={"fake": adapter},
        repeat=2,
        progress=events.append,
    )

    assert len(report.runs) == 2
    assert report.runs[0].status == "ok"
    assert report.runs[1].status == "error"
    assert report.runs[1].error == "RuntimeError: provider unavailable"
    assert report.runs[1].raw_response_path is None
    assert "RuntimeError: provider unavailable" in render_markdown(report)
    assert [event.status for event in events] == ["started", "ok", "started", "error"]
    assert events[-1].error == "RuntimeError: provider unavailable"


def test_benchmark_cli_dry_run_plans_matrix(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video")

    exit_code = main(
        [
            str(video),
            "--providers",
            "gemini",
            "glimpse",
            "--tiers",
            "routine",
            "--video-fps",
            "auto",
            "1.0",
            "--config",
            str(REPO_ROOT / "config.yaml"),
            "--dry-run",
        ]
    )

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "Planned benchmark: 1 video(s) x 4 target(s) x 1 repeat(s) = 4 run(s)" in output
    assert "gemini/routine" in output
    assert "glimpse/routine" in output


def test_estimate_cost_returns_none_without_pricing() -> None:
    assert estimate_cost(100, 50, 25, None) is None


def test_print_progress_formats_ok_and_error_events(
    capsys: pytest.CaptureFixture[str],
) -> None:
    base = {
        "current": 2,
        "total": 4,
        "video": "clip.mp4",
        "provider": "glimpse",
        "model": "glimpse",
        "tier": ScanTier.ROUTINE,
        "requested_video_fps": "auto",
    }
    _print_progress(BenchmarkProgress(**base, status="started"))
    _print_progress(
        BenchmarkProgress(
            **base,
            status="ok",
            latency_ms=1234,
            input_tokens=100,
            output_tokens=50,
            reasoning_tokens=25,
            observations_count=2,
        )
    )
    _print_progress(
        BenchmarkProgress(
            **base,
            status="error",
            latency_ms=500,
            error="RuntimeError: boom",
        )
    )
    output = capsys.readouterr().out
    assert "[2/4] clip.mp4 | glimpse/routine | fps=auto | model=glimpse ..." in output
    assert "ok in 1.2s | in=100 out=50 reasoning=25 | items=2" in output
    assert "ERROR after 0.5s: RuntimeError: boom" in output
