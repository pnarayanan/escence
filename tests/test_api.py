"""Tests for the FastAPI endpoints backed by the shared service layer."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from escence import db, service
from escence.api.app import create_app
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ObservedItem,
    ScanRecord,
    ScanResult,
    ScanStatus,
    ScanTier,
    StorageLocation,
    UsageLog,
    today_utc,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config.yaml"


def _configure_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ESCENCE_CONFIG_PATH", str(CONFIG_PATH))
    monkeypatch.setenv("ESCENCE_DB_PATH", str(tmp_path / "escence.db"))
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))
    monkeypatch.setenv("ESCENCE_UPLOADS_DIR", str(tmp_path / "uploads"))


def test_post_scans_saves_upload_and_returns_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    captured: dict = {}

    def fake_run_scan(video_path: Path, **kwargs):
        captured["path"] = video_path
        captured["content"] = video_path.read_bytes()
        captured["kwargs"] = kwargs
        today = today_utc()
        obs = ObservedItem(item_id=None, name="Spinach", category="vegetable", seen=True)
        item = InventoryItem(
            id="veg_spinach_01",
            name="Spinach",
            category="vegetable",
            storage_location=kwargs["location"],
            position_note="crisper",
            status=ItemStatus.PRESENT,
            bought_at=today,
            expires_at=today + timedelta(days=5),
            storage_tip="fridge",
        )
        scan = ScanRecord(
            scan_id="scan_api_test",
            video_path=str(video_path),
            raw_response_path=str(tmp_path / "raw_response.json"),
            tier=kwargs["tier"],
            location=kwargs["location"],
            status=ScanStatus.COMPLETED,
        )
        usage = UsageLog(
            scan_id="scan_api_test",
            tier=kwargs["tier"],
            provider="glimpse",
            model="glimpse",
            latency_ms=1234,
            input_tokens=100,
            output_tokens=50,
            reasoning_tokens=25,
            warnings=["audio_unavailable"],
        )
        result = ScanResult(
            scan_id="scan_api_test",
            observations=[obs],
            warnings=["audio_unavailable"],
        )
        return service.ScanOutcome(
            scan_id="scan_api_test",
            raw_response_path=tmp_path / "raw_response.json",
            scan=scan,
            result=result,
            usage=usage,
            items=[item],
        )

    monkeypatch.setattr(service, "run_scan", fake_run_scan)
    client = TestClient(create_app())

    response = client.post(
        "/scans",
        files={"video": ("fridge.mov", b"fake-video-bytes", "video/quicktime")},
        data={
            "location": "fridge",
            "tier": "routine",
            "provider": "glimpse",
            "note": "hello",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert captured["content"] == b"fake-video-bytes"
    assert captured["path"].parent == tmp_path / "uploads"
    assert captured["kwargs"]["location"] is StorageLocation.FRIDGE
    assert captured["kwargs"]["tier"] is ScanTier.ROUTINE
    assert captured["kwargs"]["provider"] == "glimpse"
    assert captured["kwargs"]["note"] == "hello"
    assert body["scan_id"] == "scan_api_test"
    assert body["status"] == "COMPLETED"
    assert body["location"] == "fridge"
    assert body["provider"] == "glimpse"
    assert body["model"] == "glimpse"
    assert body["raw_response_path"] == str(tmp_path / "raw_response.json")
    assert body["observations"][0]["name"] == "Spinach"
    assert body["items"][0]["id"] == "veg_spinach_01"
    assert body["items"][0]["storage_location"] == "fridge"
    assert body["items"][0]["position_note"] == "crisper"


def test_post_scans_rejects_unsupported_upload_type(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    client = TestClient(create_app())

    response = client.post(
        "/scans",
        files={"video": ("notes.txt", b"not a video", "text/plain")},
        data={"location": "fridge"},
    )

    assert response.status_code == 415

    missing_location = client.post(
        "/scans",
        files={"video": ("fridge.mp4", b"fake", "video/mp4")},
    )
    assert missing_location.status_code == 422

    invalid_location = client.post(
        "/scans",
        files={"video": ("fridge.mp4", b"fake", "video/mp4")},
        data={"location": "garage"},
    )
    assert invalid_location.status_code == 422


def test_post_scans_maps_provider_failure_to_502(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_env(tmp_path, monkeypatch)

    def failing_run_scan(video_path: Path, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(service, "run_scan", failing_run_scan)
    client = TestClient(create_app())

    response = client.post(
        "/scans",
        files={"video": ("fridge.mp4", b"fake-video", "video/mp4")},
        data={"location": "fridge"},
    )

    assert response.status_code == 502
    assert "provider down" in response.json()["detail"]


def test_web_ui_is_served() -> None:
    client = TestClient(create_app())

    index = client.get("/")
    assert index.status_code == 200
    assert "Escence" in index.text
    assert 'capture="environment"' in index.text
    assert "Recent scans" in index.text
    assert 'id="location-select"' in index.text

    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "/inventory" in script.text

    styles = client.get("/static/styles.css")
    assert styles.status_code == 200


def test_scans_list_and_video_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    old_video = tmp_path / "old.mov"
    old_video.write_bytes(b"old-video")
    new_video = tmp_path / "new.mp4"
    new_video.write_bytes(b"new-video")
    conn = db.connect(tmp_path / "escence.db")
    db.init_db(conn)
    db.upsert_scan(
        conn,
        ScanRecord(
            scan_id="scan_old",
            video_path=str(old_video),
            tier=ScanTier.ROUTINE,
            location=StorageLocation.FRIDGE,
            status=ScanStatus.COMPLETED,
            created_at=datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
        ),
    )
    db.upsert_scan(
        conn,
        ScanRecord(
            scan_id="scan_new",
            video_path=str(new_video),
            tier=ScanTier.THOROUGH,
            status=ScanStatus.FAILED,
            error="provider timeout",
            created_at=datetime(2026, 12, 27, 13, 0, tzinfo=UTC),
        ),
    )
    conn.close()

    client = TestClient(create_app())
    scans = client.get("/scans", params={"limit": 1})
    assert scans.status_code == 200
    assert [scan["scan_id"] for scan in scans.json()] == ["scan_new"]
    assert scans.json()[0]["error"] == "provider timeout"

    all_scans = client.get("/scans")
    assert [scan["scan_id"] for scan in all_scans.json()] == ["scan_new", "scan_old"]

    video = client.get("/scans/scan_old/video")
    assert video.status_code == 200
    assert video.content == b"old-video"
    assert "video" in video.headers["content-type"]

    assert client.get("/scans/missing/video").status_code == 404


def test_confirm_item_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    conn = db.connect(tmp_path / "escence.db")
    db.init_db(conn)
    db.upsert_item(
        conn,
        InventoryItem(
            id="veg_spinach_01",
            name="Spinach",
            status=ItemStatus.UNSEEN,
            missed_scans=2,
            bought_at=today_utc(),
        ),
    )
    db.upsert_item(
        conn,
        InventoryItem(
            id="fruit_apple_01",
            name="Apple",
            status=ItemStatus.CONSUMED,
            bought_at=today_utc(),
            resolved_at=today_utc(),
        ),
    )
    conn.close()
    client = TestClient(create_app())

    confirmed = client.post("/inventory/veg_spinach_01/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "PRESENT"
    assert confirmed.json()["missed_scans"] == 0

    assert client.post("/inventory/missing/confirm").status_code == 404
    assert client.post("/inventory/fruit_apple_01/confirm").status_code == 409


def test_inventory_digest_resolve_and_usage_endpoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    today = today_utc()
    conn = db.connect(tmp_path / "escence.db")
    db.init_db(conn)
    for item in (
        InventoryItem(
            id="veg_spinach_01",
            name="Spinach",
            category="vegetable",
            status=ItemStatus.UNSEEN,
            missed_scans=1,
            bought_at=today,
            expires_at=today,
        ),
        InventoryItem(
            id="dairy_milk_01",
            name="Milk",
            category="dairy",
            status=ItemStatus.PRESENT,
            bought_at=today,
            expires_at=today + timedelta(days=2),
        ),
        InventoryItem(
            id="fruit_apple_01",
            name="Apple",
            category="fruit",
            status=ItemStatus.PRESENT,
            bought_at=today,
            expires_at=today + timedelta(days=30),
        ),
    ):
        db.upsert_item(conn, item)
    db.upsert_scan(
        conn,
        ScanRecord(
            scan_id="scan_usage_01",
            video_path="clip.mp4",
            tier=ScanTier.ROUTINE,
            status=ScanStatus.COMPLETED,
        ),
    )
    db.add_usage_log(
        conn,
        UsageLog(
            scan_id="scan_usage_01",
            tier=ScanTier.ROUTINE,
            provider="gemini",
            model="gemini-3.5-flash-lite",
            latency_ms=100,
            input_tokens=10,
            output_tokens=5,
        ),
    )
    conn.close()

    client = TestClient(create_app())

    assert client.get("/health").json() == {"status": "ok"}

    inventory = client.get("/inventory")
    assert inventory.status_code == 200
    assert len(inventory.json()) == 3
    assert len(client.get("/inventory", params={"status": "UNSEEN"}).json()) == 1
    assert client.get("/inventory", params={"status": "BOGUS"}).status_code == 422

    digest = client.get("/digest", params={"horizon_days": 3})
    assert digest.status_code == 200
    digest_body = digest.json()
    assert [item["id"] for item in digest_body["unseen"]] == ["veg_spinach_01"]
    assert [item["id"] for item in digest_body["expiring_soon"]] == [
        "veg_spinach_01",
        "dairy_milk_01",
    ]

    resolved = client.post(
        "/inventory/veg_spinach_01/resolve",
        json={"status": "WASTED", "resolved_at": today.isoformat()},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "WASTED"
    assert resolved.json()["resolved_at"] == today.isoformat()

    missing = client.post(
        "/inventory/missing_item/resolve",
        json={"status": "CONSUMED"},
    )
    assert missing.status_code == 404

    invalid = client.post(
        "/inventory/dairy_milk_01/resolve",
        json={"status": "PRESENT"},
    )
    assert invalid.status_code == 422

    usage = client.get("/usage")
    assert usage.status_code == 200
    assert len(usage.json()) == 1
    assert usage.json()[0]["scan_id"] == "scan_usage_01"
    assert len(client.get("/usage", params={"scan_id": "scan_usage_01"}).json()) == 1
    assert client.get("/usage", params={"scan_id": "other"}).json() == []
