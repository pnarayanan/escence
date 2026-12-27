"""Offline tests for saved raw-response replay and fixture evaluation."""

import json
from pathlib import Path

import pytest

from escence.eval_cli import main, run_fixture
from escence.replay import scan_result_from_raw

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"


def test_all_sample_fixtures_replay_successfully(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixture_paths = sorted(SAMPLES_DIR.glob("*.json"))
    assert len(fixture_paths) >= 3

    exit_code = main([str(path) for path in fixture_paths])
    assert exit_code == 0
    output = capsys.readouterr().out
    assert "PASS kitchen_lifecycle" in output
    assert "PASS expiry_dates" in output
    assert "PASS narrated_finish" in output


def test_replay_reports_mismatched_expected_state(tmp_path: Path) -> None:
    fixture = json.loads((SAMPLES_DIR / "expiry_dates.json").read_text(encoding="utf-8"))
    fixture["expected_final_items"][0]["status"] = "CONSUMED"

    errors = run_fixture(fixture)
    assert any("veg_spinach_01" in error and "status" in error for error in errors)


def test_scan_result_from_raw_handles_gemini_text_and_glimpse_fences() -> None:
    gemini_raw = {
        "text": json.dumps(
            {
                "observations": [{"name": "Eggs", "seen": True}],
                "audio_available": False,
                "warnings": [],
            }
        )
    }
    gemini_result = scan_result_from_raw("gemini", gemini_raw, "scan_gemini")
    assert gemini_result.observations[0].name == "Eggs"
    assert "audio_unavailable" in gemini_result.warnings

    glimpse_raw = {
        "choices": [
            {
                "message": {
                    "content": (
                        "```json\n"
                        + json.dumps({"observations": [{"name": "Bananas", "seen": True}]})
                        + "\n```"
                    )
                }
            }
        ]
    }
    glimpse_result = scan_result_from_raw("glimpse", glimpse_raw, "scan_glimpse")
    assert glimpse_result.observations[0].name == "Bananas"
