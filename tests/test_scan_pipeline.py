"""Offline tests for config, presets, GeminiAdapter, and CLI scan flow."""

import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from escence import db
from escence.adapters.gemini import GeminiAdapter
from escence.adapters.glimpse import GlimpseAdapter
from escence.adapters.registry import resolve_tier_config
from escence.cli import run_single_scan
from escence.config import TierConfig, load_config, load_dotenv
from escence.context import LOCAL_HOUSEHOLD_ID, LOCAL_USER_ID
from escence.presets import estimate_expiry, lookup_preset
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ScanRequest,
    ScanStatus,
    ScanTier,
    StorageLocation,
    today_utc,
)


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

    banana_expires, banana_tip = estimate_expiry("Bananas", bought)
    assert banana_expires == date(2027, 1, 1)
    assert banana_tip == "outside_dry"

    egg_expires, egg_tip = estimate_expiry("Eggs", bought)
    assert egg_expires == date(2027, 1, 22)
    assert egg_tip == "fridge"
    assert lookup_preset("Organic Whole Milk") is not None
    assert lookup_preset("Whole Milk Yogurt") is not None

    assert estimate_expiry("Dragonfruit", bought) == (None, None)


def test_load_dotenv_and_config_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "ESCENCE_SCANS_DIR=custom_scans\n"
        "ESCENCE_UPLOADS_DIR=custom_uploads\n"
        "EMPTY_KEY=\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("ESCENCE_SCANS_DIR", raising=False)
    monkeypatch.delenv("ESCENCE_UPLOADS_DIR", raising=False)
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))
    monkeypatch.setenv("ESCENCE_UPLOADS_DIR", str(tmp_path / "uploads"))

    load_dotenv(env_file)
    repo_cfg = Path(__file__).resolve().parent.parent / "config.yaml"
    cfg = load_config(repo_cfg)
    assert cfg.storage.scans_dir == tmp_path / "scans"
    assert cfg.storage.uploads_dir == tmp_path / "uploads"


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
    req = ScanRequest(
        scan_id="scan_test",
        video_path="clip.mp4",
        tier=ScanTier.ROUTINE,
        location=StorageLocation.FRIDGE,
    )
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


def test_gemini_adapter_poll_timeout_cleans_up_file() -> None:
    class StuckGeminiClient:
        def __init__(self) -> None:
            self.deleted: list[str] = []
            self.files = SimpleNamespace(
                upload=self._upload,
                get=self._get,
                delete=self._delete,
            )

        def _upload(self, *, file: str):
            return SimpleNamespace(
                name="files/stuck",
                uri="https://example.invalid/files/stuck",
                mime_type="video/mp4",
                state=SimpleNamespace(name="PROCESSING"),
            )

        def _get(self, *, name: str):
            return SimpleNamespace(
                name=name,
                uri="https://example.invalid/files/stuck",
                mime_type="video/mp4",
                state=SimpleNamespace(name="PROCESSING"),
            )

        def _delete(self, *, name: str):
            self.deleted.append(name)

    fake = StuckGeminiClient()
    adapter = GeminiAdapter(client=fake, poll_seconds=0.0, poll_timeout_seconds=0.0)
    req = ScanRequest(
        scan_id="scan_timeout",
        video_path="clip.mp4",
        tier=ScanTier.ROUTINE,
        location=StorageLocation.FRIDGE,
    )
    tier_cfg = TierConfig(provider="gemini", model="gemini-2.5-flash")

    with pytest.raises(TimeoutError):
        adapter.run_scan(req, tier_cfg)
    assert fake.deleted == ["files/stuck"]


def test_cli_run_single_scan_persists_raw_json_and_db_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    video = tmp_path / "fridge.mp4"
    video.write_bytes(b"fake-mp4")
    scans_dir = tmp_path / "scans"
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(scans_dir))

    fake = _FakeGeminiClient(
        {
            "observations": [
                {
                    "item_id": None,
                    "name": "Spinach",
                    "category": "vegetable",
                    "location": "crisper",
                    "quantity_note": "1 bag",
                    "confidence": 0.92,
                    "notes": "fresh bag",
                    "seen": True,
                }
            ],
            "transcript": "Bought fresh spinach.",
            "audio_available": True,
            "warnings": [],
        }
    )
    raw_path = run_single_scan(
        video,
        location=StorageLocation.FRIDGE,
        note="fresh bag",
        config_path=str(Path(__file__).resolve().parent.parent / "config.yaml"),
        adapter=GeminiAdapter(client=fake, poll_seconds=0.0),
    )

    assert raw_path.is_file()
    saved = json.loads(raw_path.read_text(encoding="utf-8"))
    assert saved["model"] == "gemini-3.5-flash-lite"

    conn = db.connect()
    try:
        with db.household_transaction(conn, LOCAL_HOUSEHOLD_ID, LOCAL_USER_ID):
            scans = db.list_scans(conn, LOCAL_HOUSEHOLD_ID)
            logs = db.list_usage_logs(conn, LOCAL_HOUSEHOLD_ID)
            items = db.list_items(conn, LOCAL_HOUSEHOLD_ID)
            assert len(scans) == 1
            assert scans[0].status == ScanStatus.COMPLETED
            assert len(logs) == 1
            assert logs[0].input_tokens == 900
            assert len(items) == 1
            assert items[0].label == "veg_spinach_01"
            assert items[0].status == ItemStatus.PRESENT
            assert items[0].missed_scans == 0
            assert items[0].last_seen_scan_id == scans[0].scan_id
            assert items[0].expires_at == today_utc() + timedelta(days=5)
            assert items[0].storage_tip == "fridge"
            assert items[0].storage_location is StorageLocation.FRIDGE
            assert items[0].position_note == "crisper"
    finally:
        conn.close()

    stdout = capsys.readouterr().out
    assert "Spinach" in stdout
    assert "storage=fridge" in stdout
    assert "position=crisper" in stdout
    assert "qty=1 bag" in stdout
    assert "conf=0.92" in stdout
    assert "notes=fresh bag" in stdout
    assert "veg_spinach_01 | Spinach | status=PRESENT" in stdout
    assert "storage_location=fridge" in stdout


def test_cli_persists_item_state_transitions_across_scans(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    video = tmp_path / "fridge.mp4"
    video.write_bytes(b"fake-mp4")
    scans_dir = tmp_path / "scans"
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(scans_dir))

    scan_ids = iter(
        [
            "11111111-1111-1111-1111-111111111111",
            "22222222-2222-2222-2222-222222222222",
            "33333333-3333-3333-3333-333333333333",
            "44444444-4444-4444-4444-444444444444",
        ]
    )
    monkeypatch.setattr("escence.service._make_scan_id", lambda: next(scan_ids))

    payloads = iter(
        [
            {
                "observations": [
                    {
                        "item_id": None,
                        "name": "Spinach",
                        "category": "vegetable",
                        "location": "crisper",
                        "seen": True,
                    },
                    {
                        "item_id": None,
                        "name": "Eggs",
                        "category": "dairy",
                        "location": "middle shelf",
                        "seen": True,
                    },
                ],
                "transcript": None,
                "audio_available": True,
                "warnings": [],
            },
            {
                "observations": [
                    {
                        "item_id": "dairy_egg_01",
                        "name": "Eggs",
                        "category": "dairy",
                        "seen": True,
                    }
                ],
                "transcript": None,
                "audio_available": True,
                "warnings": [],
            },
            {
                "observations": [
                    {
                        "item_id": "dairy_egg_01",
                        "name": "Eggs",
                        "category": "dairy",
                        "seen": True,
                    }
                ],
                "transcript": None,
                "audio_available": True,
                "warnings": [],
            },
            {
                "observations": [
                    {
                        "item_id": "dairy_egg_01",
                        "name": "Eggs",
                        "category": "dairy",
                        "seen": True,
                    }
                ],
                "transcript": None,
                "audio_available": True,
                "warnings": [],
            },
        ]
    )
    config_path = str(Path(__file__).resolve().parent.parent / "config.yaml")

    for _ in range(4):
        fake = _FakeGeminiClient(next(payloads))
        run_single_scan(
            video,
            location=StorageLocation.FRIDGE,
            config_path=config_path,
            adapter=GeminiAdapter(client=fake, poll_seconds=0.0),
        )

    conn = db.connect()
    try:
        with db.household_transaction(conn, LOCAL_HOUSEHOLD_ID, LOCAL_USER_ID):
            items = db.list_items(conn, LOCAL_HOUSEHOLD_ID)
            scans = db.list_scans(conn, LOCAL_HOUSEHOLD_ID)
            by_label = {item.label: item for item in items}
            assert len(scans) == 4
            assert len(items) == 2
            assert by_label["veg_spinach_01"].status is ItemStatus.UNSEEN
            assert by_label["veg_spinach_01"].missed_scans == 3
            assert by_label["veg_spinach_01"].resolved_at is None
            assert by_label["dairy_egg_01"].status is ItemStatus.PRESENT
    finally:
        conn.close()

    stdout = capsys.readouterr().out
    assert "status=UNSEEN" in stdout


def test_cli_sends_active_items_with_locations_and_shows_diff_warnings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    admin_conn,
) -> None:
    video = tmp_path / "fridge.mp4"
    video.write_bytes(b"fake-mp4")
    scans_dir = tmp_path / "scans"
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(scans_dir))

    spinach = InventoryItem(
        id=str(uuid4()),
        label="veg_spinach_01",
        name="Spinach",
        category="vegetable",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.PRESENT,
        bought_at=today_utc(),
    )
    rice = InventoryItem(
        id=str(uuid4()),
        label="pantry_rice_01",
        name="Rice",
        category="pantry",
        storage_location=StorageLocation.PANTRY,
        status=ItemStatus.UNSEEN,
        missed_scans=1,
        bought_at=today_utc(),
    )
    old = InventoryItem(
        id=str(uuid4()),
        label="item_old_01",
        name="Old item",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.CONSUMED,
        bought_at=today_utc(),
    )
    for item in (spinach, rice, old):
        db.upsert_item(admin_conn, LOCAL_HOUSEHOLD_ID, item)

    fake = _FakeGeminiClient(
        {
            "observations": [],
            "transcript": None,
            "audio_available": True,
            "warnings": [],
        }
    )
    run_single_scan(
        video,
        location=StorageLocation.FRIDGE,
        config_path=str(Path(__file__).resolve().parent.parent / "config.yaml"),
        adapter=GeminiAdapter(client=fake, poll_seconds=0.0),
    )

    prompt = fake.last_contents[1]
    assert "scanned_location: fridge" in prompt
    assert '"storage_location": "fridge"' in prompt
    assert '"storage_location": "pantry"' in prompt
    assert "Rice" in prompt
    assert "Old item" not in prompt

    stdout = capsys.readouterr().out
    assert "No usable observations" in stdout

    items = db.get_item(admin_conn, LOCAL_HOUSEHOLD_ID, spinach.id)
    assert items is not None
    assert items.status is ItemStatus.PRESENT
    assert items.missed_scans == 0


def test_glimpse_adapter_uploads_polls_disables_tools_and_parses_fenced_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = tmp_path / "fridge.mov"
    video.write_bytes(b"fake-mov")
    monkeypatch.setenv("ELORIAN_API_KEY", "test-key")
    monkeypatch.setenv("ELORIAN_BASE_URL", "https://api.elorian.ai/v1")

    poll_count = 0
    captured_chat_body: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count, captured_chat_body
        assert request.headers["Authorization"] == "Bearer test-key"
        if request.method == "POST" and request.url.path == "/v1/files":
            return httpx.Response(200, json={"id": "file_42", "status": "processing"})
        if request.method == "GET" and request.url.path == "/v1/files/file_42":
            poll_count += 1
            return httpx.Response(200, json={"id": "file_42", "status": "ready"})
        if request.method == "POST" and request.url.path == "/v1/chat/completions":
            captured_chat_body = json.loads(request.content.decode("utf-8"))
            content = (
                "```json\n"
                + json.dumps(
                    {
                        "observations": [
                            {
                                "item_id": None,
                                "name": "Eggs",
                                "location": "middle shelf",
                                "quantity_note": "1 dozen",
                                "seen": True,
                                "observed_expires_at": "2027-01-09",
                            }
                        ],
                        "transcript": None,
                        "audio_available": False,
                        "warnings": [],
                    }
                )
                + "\n```"
            )
            return httpx.Response(
                200,
                json={
                    "id": "chat_1",
                    "choices": [{"message": {"content": content}}],
                    "usage": {
                        "prompt_tokens": 700,
                        "completion_tokens": 220,
                        "completion_tokens_details": {"reasoning_tokens": 90},
                    },
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as http_client:
        adapter = GlimpseAdapter(http_client=http_client, poll_seconds=0.0)
        cfg = load_config(Path(__file__).resolve().parent.parent / "config.yaml")
        tier_cfg = resolve_tier_config(cfg.tiers, cfg.fallbacks, ScanTier.ROUTINE, "glimpse")
        req = ScanRequest(
            scan_id="scan_glimpse",
            video_path=str(video),
            tier=ScanTier.ROUTINE,
            location=StorageLocation.FRIDGE,
        )
        out = adapter.run_scan(req, tier_cfg)

    assert poll_count == 1
    assert captured_chat_body["model"] == "glimpse"
    assert captured_chat_body["tools"] == []
    assert captured_chat_body["reasoning_effort"] == "high"
    assert captured_chat_body["video_fps"] == "auto"
    assert captured_chat_body["messages"][0]["content"][1]["video_url"]["url"] == "file://file_42"
    assert out.result.observations[0].name == "Eggs"
    assert out.result.observations[0].observed_expires_at == date(2027, 1, 9)
    assert "audio_unavailable" in out.result.warnings
    assert out.usage.provider == "glimpse"
    assert out.usage.input_tokens == 700
    assert out.usage.output_tokens == 220
    assert out.usage.reasoning_tokens == 90
