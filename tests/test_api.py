"""Tests for the FastAPI endpoints backed by the shared service layer."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from escence import db, service
from escence.api.app import create_app
from escence.context import LOCAL_HOUSEHOLD_ID, LOCAL_USER_ID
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
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))
    monkeypatch.setenv("ESCENCE_UPLOADS_DIR", str(tmp_path / "uploads"))


def test_post_scans_saves_upload_and_returns_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auth_client,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    captured: dict = {}
    scan_id = str(uuid4())
    item_id = str(uuid4())

    def fake_run_scan(video_path: Path, **kwargs):
        captured["path"] = video_path
        captured["content"] = video_path.read_bytes()
        captured["kwargs"] = kwargs
        today = today_utc()
        obs = ObservedItem(item_id=None, name="Spinach", category="vegetable", seen=True)
        item = InventoryItem(
            id=item_id,
            label="veg_spinach_01",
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
            scan_id=scan_id,
            video_path=str(video_path),
            raw_response_path=str(tmp_path / "raw_response.json"),
            tier=kwargs["tier"],
            location=kwargs["location"],
            status=ScanStatus.COMPLETED,
        )
        usage = UsageLog(
            scan_id=scan_id,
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
            scan_id=scan_id,
            observations=[obs],
            warnings=["audio_unavailable"],
        )
        return service.ScanOutcome(
            scan_id=scan_id,
            raw_response_path=tmp_path / "raw_response.json",
            scan=scan,
            result=result,
            usage=usage,
            items=[item],
        )

    monkeypatch.setattr(service, "run_scan", fake_run_scan)
    client = auth_client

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
    assert captured["kwargs"]["household_id"] == LOCAL_HOUSEHOLD_ID
    assert captured["kwargs"]["user_id"] == LOCAL_USER_ID
    assert captured["kwargs"]["location"] is StorageLocation.FRIDGE
    assert captured["kwargs"]["tier"] is ScanTier.ROUTINE
    assert captured["kwargs"]["provider"] == "glimpse"
    assert captured["kwargs"]["note"] == "hello"
    assert body["scan_id"] == scan_id
    assert body["status"] == "COMPLETED"
    assert body["location"] == "fridge"
    assert body["provider"] == "glimpse"
    assert body["model"] == "glimpse"
    assert body["video_name"].endswith("_fridge.mov")
    assert "raw_response_path" not in body
    assert "video_path" not in body
    assert body["observations"][0]["name"] == "Spinach"
    assert body["items"][0]["id"] == item_id
    assert body["items"][0]["label"] == "veg_spinach_01"
    assert body["items"][0]["storage_location"] == "fridge"
    assert body["items"][0]["position_note"] == "crisper"


def test_post_scans_rejects_unsupported_upload_type(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auth_client,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    client = auth_client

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


def test_locations_endpoint_lists_and_creates_custom_locations(auth_client) -> None:
    listed = auth_client.get("/locations")
    assert listed.status_code == 200
    assert [row["name"] for row in listed.json()] == [
        "counter",
        "freezer",
        "fridge",
        "pantry",
    ]
    assert {row["name"]: row["kind"] for row in listed.json()} == {
        "counter": "counter",
        "freezer": "freezer",
        "fridge": "fridge",
        "pantry": "pantry",
    }

    created = auth_client.post(
        "/locations",
        json={"name": "Garage Freezer", "kind": "freezer"},
    )
    assert created.status_code == 201
    assert created.json() == {"name": "garage_freezer", "kind": "freezer"}

    listed_again = auth_client.get("/locations")
    assert "garage_freezer" in {row["name"] for row in listed_again.json()}

    duplicate = auth_client.post("/locations", json={"name": "garage-freezer"})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "location_exists"

    invalid = auth_client.post("/locations", json={"name": "!!!"})
    assert invalid.status_code == 422
    assert invalid.json()["detail"]["code"] == "invalid_location_name"


def test_post_scans_accepts_household_custom_location(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auth_client,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    created = auth_client.post("/locations", json={"name": "Garage Freezer"})
    assert created.status_code == 201

    def failing_run_scan(video_path: Path, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(service, "run_scan", failing_run_scan)
    response = auth_client.post(
        "/scans",
        files={"video": ("garage.mp4", b"fake-video", "video/mp4")},
        data={"location": "garage_freezer"},
    )
    assert response.status_code == 502


def test_post_scans_maps_provider_failure_to_502(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auth_client,
) -> None:
    _configure_env(tmp_path, monkeypatch)

    def failing_run_scan(video_path: Path, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(service, "run_scan", failing_run_scan)
    client = auth_client

    response = client.post(
        "/scans",
        files={"video": ("fridge.mp4", b"fake-video", "video/mp4")},
        data={"location": "fridge"},
    )

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail == {"code": "scan_failed", "message": "Scan failed. Please try again."}
    assert "provider down" not in response.text


def test_web_ui_is_served() -> None:
    client = TestClient(create_app())

    index = client.get("/")
    assert index.status_code == 200
    assert "Escence" in index.text
    assert "/static/mark.png" in index.text
    assert "/static/mark.svg" not in index.text
    mark = client.get("/static/mark.png")
    assert mark.status_code == 200
    assert mark.headers["content-type"] == "image/png"
    assert 'capture="environment"' not in index.text
    assert "Recent scans" in index.text
    assert "Use first" in index.text
    assert "Next up" in index.text
    assert "Know what’s in your kitchen—and what to use first." in index.text
    assert "plan what to get" in index.text
    assert "Buy next" in index.text
    assert 'id="shopping-list"' in index.text
    assert 'id="today-use-list"' in index.text
    assert 'id="cook-section"' in index.text
    assert "From your kitchen" in index.text
    assert 'id="meal-preferences-dialog"' in index.text
    assert 'id="meal-ideas-list"' in index.text
    assert "In your kitchen" in index.text
    assert 'id="location-select"' in index.text
    assert 'id="provider-select"' in index.text
    assert "Scan options" in index.text
    assert 'id="new-location-input"' in index.text
    assert 'id="refresh-button"' not in index.text
    assert 'id="new-location-kind"' in index.text
    assert 'id="timezone-input"' in index.text
    assert 'id="household-name-input"' in index.text
    assert 'id="save-household-name-button"' in index.text
    assert "Household ID" not in index.text
    assert "Invite someone to this household" in index.text
    assert 'id="invite-form"' in index.text
    assert 'id="account-danger-zone"' in index.text
    assert "Danger zone" in index.text
    assert 'id="clear-household-button"' in index.text
    assert "Start fresh" in index.text
    assert index.text.index('id="sign-out-button"') < index.text.index(
        'id="clear-household-button"'
    )
    assert index.text.index('id="clear-household-button"') < index.text.index(
        'id="delete-account-button"'
    )
    assert "/static/google-g.svg" in index.text
    assert "/static/apple-logo.svg" in index.text
    assert 'id="auth-dialog"' in index.text
    assert "Continue with Google" in index.text
    assert "Continue with Apple" in index.text
    assert "/static/auth-modal.js" in index.text
    assert 'href="/terms"' in index.text
    assert 'href="/privacy"' in index.text
    assert "By continuing, you agree" in index.text
    assert 'id="auth-terms-checkbox"' in index.text
    assert "I agree to the" in index.text
    assert "mailto:contact@escence.app" in index.text

    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "/inventory" in script.text
    assert "/invites" in script.text
    modal_script = client.get("/static/auth-modal.js")
    assert modal_script.status_code == 200
    assert "showModal" in modal_script.text

    styles = client.get("/static/styles.css")
    assert styles.status_code == 200


def test_landing_page_served_on_apex_host() -> None:
    apex = TestClient(create_app(), base_url="https://escence.app")
    landing = apex.get("/")
    assert landing.status_code == 200
    assert "Stay on top of your kitchen. Waste less." in landing.text
    assert "/static/mark.png" in landing.text
    assert "/static/mark.svg" not in landing.text
    assert "Escence keeps track of what’s in your kitchen so you can use things in" in landing.text
    assert "time, waste less, and plan what to get." in landing.text
    assert "Three simple steps." in landing.text
    assert "See what to use first." in landing.text
    assert "plan meals" not in landing.text
    assert "ledger" not in landing.text
    assert "https://app.escence.app/" in landing.text
    assert ">Sign up</a>" in landing.text
    assert ">Log in</a>" in landing.text
    assert 'id="auth-dialog"' in landing.text
    assert "/static/apple-logo.svg" in landing.text
    assert "Continue with Apple" in landing.text
    assert "/static/auth-modal.js" in landing.text
    assert 'href="/terms"' in landing.text
    assert 'href="/privacy"' in landing.text
    assert "By continuing, you agree" in landing.text
    assert 'id="auth-terms-checkbox"' in landing.text
    assert "I agree to the" in landing.text
    assert "mailto:contact@escence.app" in landing.text

    app_client = TestClient(create_app(), base_url="https://app.escence.app")
    app_page = app_client.get("/")
    assert app_page.status_code == 200
    assert 'id="location-select"' in app_page.text


def test_scans_list_and_video_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    auth_client,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    old_video = tmp_path / "old.mov"
    old_video.write_bytes(b"old-video")
    new_video = tmp_path / "new.mp4"
    new_video.write_bytes(b"new-video")
    old_scan_id = str(uuid4())
    new_scan_id = str(uuid4())
    db.insert_scan(
        admin_conn,
        LOCAL_HOUSEHOLD_ID,
        ScanRecord(
            scan_id=old_scan_id,
            video_path=str(old_video),
            tier=ScanTier.ROUTINE,
            location=StorageLocation.FRIDGE,
            status=ScanStatus.COMPLETED,
            created_at=datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
        ),
    )
    db.insert_scan(
        admin_conn,
        LOCAL_HOUSEHOLD_ID,
        ScanRecord(
            scan_id=new_scan_id,
            video_path=str(new_video),
            tier=ScanTier.THOROUGH,
            location=StorageLocation.FRIDGE,
            status=ScanStatus.FAILED,
            error="provider timeout",
            created_at=datetime(2026, 12, 27, 13, 0, tzinfo=UTC),
        ),
    )

    client = auth_client
    scans = client.get("/scans", params={"limit": 1})
    assert scans.status_code == 200
    assert [scan["scan_id"] for scan in scans.json()] == [new_scan_id]
    assert scans.json()[0]["error_code"] == "scan_failed"
    assert "error" not in scans.json()[0]
    assert "video_path" not in scans.json()[0]
    assert scans.json()[0]["video_name"] == "new.mp4"

    all_scans = client.get("/scans")
    assert [scan["scan_id"] for scan in all_scans.json()] == [new_scan_id, old_scan_id]

    video = client.get(f"/scans/{old_scan_id}/video")
    assert video.status_code == 200
    assert video.content == b"old-video"
    assert "video" in video.headers["content-type"]

    assert client.get(f"/scans/{uuid4()}/video").status_code == 404


def test_confirm_item_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    auth_client,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    spinach = InventoryItem(
        id=str(uuid4()),
        label="veg_spinach_01",
        name="Spinach",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.UNSEEN,
        missed_scans=2,
        bought_at=today_utc(),
    )
    apple = InventoryItem(
        id=str(uuid4()),
        label="fruit_apple_01",
        name="Apple",
        storage_location=StorageLocation.PANTRY,
        status=ItemStatus.CONSUMED,
        bought_at=today_utc(),
        resolved_at=today_utc(),
    )
    db.upsert_item(admin_conn, LOCAL_HOUSEHOLD_ID, spinach)
    db.upsert_item(admin_conn, LOCAL_HOUSEHOLD_ID, apple)

    client = auth_client

    confirmed = client.post(f"/inventory/{spinach.id}/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "PRESENT"
    assert confirmed.json()["missed_scans"] == 0

    assert client.post(f"/inventory/{uuid4()}/confirm").status_code == 404
    assert client.post(f"/inventory/{apple.id}/confirm").status_code == 409


def test_inventory_digest_resolve_and_usage_endpoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    auth_client,
) -> None:
    _configure_env(tmp_path, monkeypatch)
    today = today_utc()
    spinach = InventoryItem(
        id=str(uuid4()),
        label="veg_spinach_01",
        name="Spinach",
        category="vegetable",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.UNSEEN,
        missed_scans=1,
        bought_at=today,
        expires_at=today,
    )
    milk = InventoryItem(
        id=str(uuid4()),
        label="dairy_milk_01",
        name="Milk",
        category="dairy",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.PRESENT,
        bought_at=today,
        expires_at=today + timedelta(days=2),
    )
    apple = InventoryItem(
        id=str(uuid4()),
        label="fruit_apple_01",
        name="Apple",
        category="fruit",
        storage_location=StorageLocation.PANTRY,
        status=ItemStatus.PRESENT,
        bought_at=today,
        expires_at=today + timedelta(days=30),
    )
    for item in (spinach, milk, apple):
        db.upsert_item(admin_conn, LOCAL_HOUSEHOLD_ID, item)
    scan_id = str(uuid4())
    db.insert_scan(
        admin_conn,
        LOCAL_HOUSEHOLD_ID,
        ScanRecord(
            scan_id=scan_id,
            video_path="clip.mp4",
            tier=ScanTier.ROUTINE,
            location=StorageLocation.FRIDGE,
            status=ScanStatus.COMPLETED,
        ),
    )
    db.add_usage_log(
        admin_conn,
        LOCAL_HOUSEHOLD_ID,
        UsageLog(
            scan_id=scan_id,
            tier=ScanTier.ROUTINE,
            provider="gemini",
            model="gemini-3.5-flash-lite",
            latency_ms=100,
            input_tokens=10,
            output_tokens=5,
        ),
    )

    client = auth_client

    assert client.get("/health").json() == {"status": "ok"}

    inventory = client.get("/inventory")
    assert inventory.status_code == 200
    assert len(inventory.json()) == 3
    assert len(client.get("/inventory", params={"status": "UNSEEN"}).json()) == 1
    assert client.get("/inventory", params={"status": "BOGUS"}).status_code == 422

    digest = client.get("/digest", params={"horizon_days": 3})
    assert digest.status_code == 200
    digest_body = digest.json()
    assert [item["label"] for item in digest_body["unseen"]] == ["veg_spinach_01"]
    assert [item["label"] for item in digest_body["expiring_soon"]] == [
        "veg_spinach_01",
        "dairy_milk_01",
    ]

    resolved = client.post(
        f"/inventory/{spinach.id}/resolve",
        json={"status": "WASTED", "resolved_at": today.isoformat()},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "WASTED"
    assert resolved.json()["resolved_at"] == today.isoformat()

    missing = client.post(
        f"/inventory/{uuid4()}/resolve",
        json={"status": "CONSUMED"},
    )
    assert missing.status_code == 404

    invalid = client.post(
        f"/inventory/{milk.id}/resolve",
        json={"status": "PRESENT"},
    )
    assert invalid.status_code == 422

    usage = client.get("/usage")
    assert usage.status_code == 200
    assert len(usage.json()) == 1
    assert usage.json()[0]["scan_id"] == scan_id
    assert len(client.get("/usage", params={"scan_id": scan_id}).json()) == 1
    assert client.get("/usage", params={"scan_id": str(uuid4())}).json() == []
