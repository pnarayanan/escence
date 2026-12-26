"""Offline tests for config, presets, GeminiAdapter, and CLI scan flow."""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from escence import db
from escence.adapters.gemini import GeminiAdapter
from escence.cli import run_single_scan
from escence.config import TierConfig, load_config, load_dotenv
from escence.presets import estimate_expiry, lookup_preset
from escence.schemas import ScanRequest, ScanStatus, ScanTier


class _FakeGeminiClient:
    def __init__(self, payload: dict) -> None:
        self._payload = payload
        self.deleted: list[str] = []
        self.last_model: str | None = None
        self.last_contents = None
        self.files = SimpleNamespace(
            upload=self._upload,
            get=self._get,
            delete=self._delete,
        )
        self.models = SimpleNamespace(generate_content=self._generate_content)

    def _upload(self, *, file: str):
        return SimpleNamespace(
            name="files/abc123",
            uri="https://example.invalid/files/abc123",
            mime_type="video/mp4",
            state=SimpleNamespace(name="PROCESSING"),
        )

    def _get(self, *, name: str):
        return SimpleNamespace(
            name=name,
            uri="https://example.invalid/files/abc123",
            mime_type="video/mp4",
            state=SimpleNamespace(name="ACTIVE"),
        )

    def _delete(self, *, name: str):
        self.deleted.append(name)

    def _generate_content(self, *, model: str, contents, config):
        self.last_model = model
        self.last_contents = contents
        text = json.dumps(self._payload)
        usage = SimpleNamespace(
            prompt_token_count=900,
            candidates_token_count=120,
            thoughts_token_count=35,
        )
        return SimpleNamespace(
            text=text,
            usage_metadata=usage,
            model_dump=lambda mode="json": {"text": text, "model": model},
        )


def test_presets_and_label_override() -> None:
    bought = date(2026, 12, 25)
    assert lookup_preset("Cherry Tomatoes") is not None
    expires, tip = estimate_expiry("Cherry Tomatoes", bought)
    assert expires == date(2027, 1, 8)
    assert tip == "outside_dry"

    label_date = date(2026, 12, 29)
    expires_override, tip_override = estimate_expiry("Baby Spinach", bought, label_date)
    assert expires_override == label_date
    assert tip_override == "fridge"

    assert estimate_expiry("Dragonfruit", bought) == (None, None)


def test_load_dotenv_and_config_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nESCENCE_DB_PATH=custom.db\nEMPTY_KEY=\n", encoding="utf-8")
    monkeypatch.delenv("ESCENCE_DB_PATH", raising=False)
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))

    load_dotenv(env_file)
    repo_cfg = Path(__file__).resolve().parent.parent / "config.yaml"
    cfg = load_config(repo_cfg)
    assert cfg.storage.db_path == Path("custom.db")
    assert cfg.storage.scans_dir == tmp_path / "scans"


def test_gemini_adapter_uploads_sets_fps_cleans_up_and_logs_tokens() -> None:
    fake = _FakeGeminiClient(
        {
            "observations": [
                {
                    "item_id": None,
                    "name": "Tomatoes",
                    "category": "vegetable",
                    "seen": True,
                    "observed_expires_at": "2027-01-03",
                }
            ],
            "transcript": None,
            "audio_available": False,
            "warnings": [],
        }
    )
    adapter = GeminiAdapter(client=fake, poll_seconds=0.0)
    req = ScanRequest(scan_id="scan_test", video_path="clip.mp4", tier=ScanTier.ROUTINE)
    tier_cfg = TierConfig(provider="gemini", model="gemini-2.5-flash", video_fps=1.0)

    out = adapter.run_scan(req, tier_cfg)

    assert fake.last_model == "gemini-2.5-flash"
    video_part = fake.last_contents[0]
    assert video_part.video_metadata.fps == 1.0
    assert fake.deleted == ["files/abc123"]
    assert out.result.observations[0].observed_expires_at == date(2027, 1, 3)
    assert "audio_unavailable" in out.result.warnings
    assert out.usage.input_tokens == 900
    assert out.usage.output_tokens == 120
    assert out.usage.reasoning_tokens == 35
    assert out.usage.video_fps_effective == 1.0


def test_cli_run_single_scan_persists_raw_json_and_db_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    video = tmp_path / "fridge.mp4"
    video.write_bytes(b"fake-mp4")
    db_path = tmp_path / "escence.db"
    scans_dir = tmp_path / "scans"
    monkeypatch.setenv("ESCENCE_DB_PATH", str(db_path))
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(scans_dir))

    fake = _FakeGeminiClient(
        {
            "observations": [{"item_id": None, "name": "Spinach", "seen": True}],
            "transcript": "Bought fresh spinach.",
            "audio_available": True,
            "warnings": [],
        }
    )
    raw_path = run_single_scan(
        video,
        note="fresh bag",
        config_path=str(Path(__file__).resolve().parent.parent / "config.yaml"),
        adapter=GeminiAdapter(client=fake, poll_seconds=0.0),
    )

    assert raw_path.is_file()
    saved = json.loads(raw_path.read_text(encoding="utf-8"))
    assert saved["model"] == "gemini-3.5-flash-lite"

    conn = db.connect(db_path)
    try:
        scans = db.list_scans(conn)
        logs = db.list_usage_logs(conn)
        assert len(scans) == 1
        assert scans[0].status == ScanStatus.COMPLETED
        assert len(logs) == 1
        assert logs[0].input_tokens == 900
    finally:
        conn.close()

    stdout = capsys.readouterr().out
    assert "Spinach" in stdout
    assert "storage=fridge" in stdout
