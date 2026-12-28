"""Markdown and JSON reporting for benchmark results."""

from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from escence.benchmark.models import BenchmarkReport, BenchmarkRunResult


def _cell(value: Any) -> str:
    if value is None:
        return "—"
    text = str(value).replace("|", "\\|").replace("\n", " ").strip()
    return text or "—"


def _fmt_cost(value: float | None) -> str:
    if value is None:
        return "—"
    return f"${value:.6f}"


def _warnings_cell(run: BenchmarkRunResult) -> str:
    warnings = list(run.warnings)
    if run.error:
        warnings.insert(0, run.error)
    return "; ".join(warnings) if warnings else "—"


def _summary_rows(report: BenchmarkReport) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str, str], list[BenchmarkRunResult]] = defaultdict(list)
    for run in report.runs:
        key = (
            run.provider,
            run.model,
            run.tier.value,
            str(run.requested_video_fps),
        )
        groups[key].append(run)

    rows: list[dict[str, Any]] = []
    for key in sorted(groups):
        group = groups[key]
        ok_runs = [run for run in group if run.status == "ok"]
        costs = [
            run.estimated_cost_usd
            for run in ok_runs
            if run.estimated_cost_usd is not None
        ]
        rows.append(
            {
                "provider": key[0],
                "model": key[1],
                "tier": key[2],
                "fps": key[3],
                "runs": len(group),
                "ok": len(ok_runs),
                "avg_latency_ms": (
                    f"{mean(run.latency_ms for run in ok_runs):.0f}" if ok_runs else "—"
                ),
                "avg_tokens": (
                    f"{mean(run.input_tokens for run in ok_runs):.0f} / "
                    f"{mean(run.output_tokens for run in ok_runs):.0f} / "
                    f"{mean(run.reasoning_tokens for run in ok_runs):.0f}"
                    if ok_runs
                    else "—"
                ),
                "avg_cost": _fmt_cost(mean(costs)) if costs else "—",
                "avg_items": (
                    f"{mean(run.observations_count for run in ok_runs):.1f}"
                    if ok_runs
                    else "—"
                ),
            }
        )
    return rows


def render_markdown(report: BenchmarkReport) -> str:
    """Render a human-readable benchmark report."""
    lines = [
        "# Escence provider benchmark",
        "",
        f"- Created: `{report.created_at.isoformat()}`",
        f"- Videos: {len(report.videos)}",
        f"- Runs: {len(report.runs)}",
    ]
    if report.note:
        lines.append(f"- Note: {report.note}")
    lines.extend(["", "Raw provider responses are stored under `raw/`.", "", "## Summary", ""])
    lines.append(
        "| Provider | Model | Tier | FPS | Runs | OK | Avg latency (ms) | "
        "Avg tokens (in/out/reasoning) | Avg est. cost | Avg items |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in _summary_rows(report):
        lines.append(
            "| "
            + " | ".join(
                _cell(row[column])
                for column in (
                    "provider",
                    "model",
                    "tier",
                    "fps",
                    "runs",
                    "ok",
                    "avg_latency_ms",
                    "avg_tokens",
                    "avg_cost",
                    "avg_items",
                )
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "## Runs",
            "",
            "| Video | Provider | Model | Tier | FPS | Run | Status | Latency (ms) | "
            "In | Out | Reasoning | Est. cost | Items | Warnings |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for run in report.runs:
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(Path(run.video).name),
                    _cell(run.provider),
                    _cell(run.model),
                    _cell(run.tier.value),
                    _cell(run.requested_video_fps),
                    _cell(run.repeat_index),
                    _cell(run.status),
                    _cell(run.latency_ms),
                    _cell(run.input_tokens),
                    _cell(run.output_tokens),
                    _cell(run.reasoning_tokens),
                    _cell(_fmt_cost(run.estimated_cost_usd)),
                    _cell(run.observations_count),
                    _cell(_warnings_cell(run)),
                ]
            )
            + " |"
        )

    return "\n".join(lines) + "\n"


def write_report(report: BenchmarkReport, artifact_dir: Path) -> tuple[Path, Path]:
    """Write JSON and Markdown benchmark reports into artifact_dir."""
    artifact_dir.mkdir(parents=True, exist_ok=True)
    json_path = artifact_dir / "report.json"
    markdown_path = artifact_dir / "report.md"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, markdown_path
