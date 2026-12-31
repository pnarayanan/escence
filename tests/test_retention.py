"""Tests for retention cleanup, deletion, privacy, readiness, and global budget."""

import importlib
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from escence import db, service, storage
from escence.api.app import create_app
from escence.config import load_config
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ScanRecord,
    ScanStatus,
    ScanTier,
    StorageLocation,
    utc_now,
)
from escence.storage import scan_raw_response_key, scan_video_key

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config.yaml"


def _configure_queue_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ESCENCE_CONFIG_PATH", str(CONFIG_PATH))
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))
    monkeypatch.setenv("ESCENCE_UPLOADS_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("ESCENCE_STORAGE_BACKEND", "r2")


def _insert_completed_scan(
    admin_conn,
    household_id: str,
    fake_storage,
    *,
    created_at=None,
    with_item: bool = False,
    actor_user_id: str | None = None,
) -> tuple[ScanRecord, str, str]:
    scan_id = str(uuid4())
    video_key = scan_video_key(household_id, scan_id, "clip.mp4")
    raw_key = scan_raw_response_key(household_id, scan_id)
    created = created_at or utc_now()
    scan = ScanRecord(
        scan_id=scan_id,
        video_path=video_key,
        raw_response_path=raw_key,
        tier=ScanTier.ROUTINE,
        location=StorageLocation.FRIDGE,
        status=ScanStatus.COMPLETED,
        created_at=created,
        updated_at=created,
    )
    fake_storage.put_bytes(video_key, b"video-bytes", "video/mp4")
    fake_storage.put_json(raw_key, {"result": {"observations": []}})
    with admin_conn.transaction():
        db.insert_scan(admin_conn, household_id, scan)
        if with_item:
            item = InventoryItem(
                id=str(uuid4()),
                label="veg_spinach_01",
                name="Spinach",
                storage_location=StorageLocation.FRIDGE,
                status=ItemStatus.PRESENT,
                last_seen_scan_id=scan_id,
            )
            db.upsert_item(admin_conn, household_id, item)
            db.insert_item_event(
                admin_conn,
                household_id,
                item.id,
                ItemStatus.PRESENT,
                reason="scan",
                scan_id=scan_id,
                user_id=actor_user_id,
            )
    return scan, video_key, raw_key


def test_privacy_page_readiness_and_health_are_public() -> None:
    client = TestClient(create_app(), base_url="https://testserver")
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ok"}

    privacy = client.get("/privacy")
    assert privacy.status_code == 200
    assert "Plain-language privacy" in privacy.text
    assert "30 days" in privacy.text
    assert "contact@escence.app" in privacy.text

    terms = client.get("/terms")
    assert terms.status_code == 200
    assert "Terms of Service" in terms.text
    assert "Acceptable use" in terms.text
    assert "AI output and food safety" in terms.text
    assert 'href="/privacy"' in terms.text


def test_global_scan_budget_pauses_new_scans(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auth_client,
    fake_storage,
) -> None:
    _configure_queue_env(monkeypatch, tmp_path)
    monkeypatch.setattr(storage, "get_storage", lambda _cfg: fake_storage)
    base_cfg = load_config(CONFIG_PATH)
    cfg = base_cfg.model_copy(
        update={
            "api": base_cfg.api.model_copy(update={"global_daily_scan_limit": 1})
        }
    )
    app_module = importlib.import_module("escence.api.app")
    monkeypatch.setattr(app_module, "load_config", lambda: cfg)

    def queue_scan(name: str):
        return auth_client.post(
            "/scans",
            data={
                "location": "fridge",
                "video_name": name,
                "content_type": "video/mp4",
            },
        )

    first = queue_scan("first.mp4")
    assert first.status_code == 200
    second = queue_scan("second.mp4")
    assert second.status_code == 429
    assert second.json()["detail"]["code"] == "scan_budget_exhausted"


def test_delete_scan_removes_artifacts_and_keeps_inventory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    auth_client,
    fake_storage,
) -> None:
    _configure_queue_env(monkeypatch, tmp_path)
    monkeypatch.setattr(storage, "get_storage", lambda _cfg: fake_storage)
    household_id = "00000000-0000-0000-0000-000000000002"
    scan, video_key, raw_key = _insert_completed_scan(
        admin_conn,
        household_id,
        fake_storage,
        with_item=True,
    )

    response = auth_client.delete(f"/scans/{scan.scan_id}")
    assert response.status_code == 204
    assert video_key not in fake_storage.objects
    assert raw_key not in fake_storage.objects
    assert db.get_scan(admin_conn, household_id, scan.scan_id) is None

    items = db.list_items(admin_conn, household_id)
    assert [item.name for item in items] == ["Spinach"]
    assert items[0].last_seen_scan_id is None
    events = admin_conn.execute(
        "SELECT scan_id, reason FROM item_events WHERE household_id = %s",
        (household_id,),
    ).fetchall()
    assert len(events) == 1
    assert events[0]["scan_id"] is None
    assert events[0]["reason"] == "scan"
    assert auth_client.delete(f"/scans/{scan.scan_id}").status_code == 404


def test_delete_scan_rejects_active_scan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    auth_client,
    fake_storage,
) -> None:
    _configure_queue_env(monkeypatch, tmp_path)
    monkeypatch.setattr(storage, "get_storage", lambda _cfg: fake_storage)
    household_id = "00000000-0000-0000-0000-000000000002"
    scan_id = str(uuid4())
    scan = ScanRecord(
        scan_id=scan_id,
        video_path=scan_video_key(household_id, scan_id, "clip.mp4"),
        tier=ScanTier.ROUTINE,
        location=StorageLocation.FRIDGE,
        status=ScanStatus.QUEUED,
    )
    with admin_conn.transaction():
        db.insert_scan(admin_conn, household_id, scan)

    response = auth_client.delete(f"/scans/{scan_id}")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scan_in_progress"


def test_retention_cleanup_deletes_only_expired_videos(
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    make_household,
    fake_storage,
) -> None:
    monkeypatch.setenv("ESCENCE_CONFIG_PATH", str(CONFIG_PATH))
    monkeypatch.setenv("ESCENCE_STORAGE_BACKEND", "r2")
    household = make_household(house_name="Retention household")
    now = utc_now()
    old_scan, old_video, old_raw = _insert_completed_scan(
        admin_conn,
        household["household_id"],
        fake_storage,
        created_at=now - timedelta(days=31),
    )
    fresh_scan, fresh_video, _fresh_raw = _insert_completed_scan(
        admin_conn,
        household["household_id"],
        fake_storage,
        created_at=now,
    )
    cfg = load_config(CONFIG_PATH)

    deleted_count = service.run_retention_cleanup(
        storage=fake_storage,
        now=now,
        config=cfg,
    )

    assert deleted_count == 1
    assert old_video not in fake_storage.objects
    assert old_raw in fake_storage.objects
    assert fresh_video in fake_storage.objects
    stored_old = db.get_scan(admin_conn, household["household_id"], old_scan.scan_id)
    stored_fresh = db.get_scan(admin_conn, household["household_id"], fresh_scan.scan_id)
    assert stored_old is not None and stored_old.video_deleted_at is not None
    assert stored_fresh is not None and stored_fresh.video_deleted_at is None

    # Running cleanup again is idempotent.
    assert service.run_retention_cleanup(storage=fake_storage, now=now, config=cfg) == 0


def test_delete_household_requires_owner_and_removes_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    make_household,
    make_client,
    fake_storage,
) -> None:
    _configure_queue_env(monkeypatch, tmp_path)
    monkeypatch.setattr(storage, "get_storage", lambda _cfg: fake_storage)
    household = make_household(house_name="Delete household")
    scan, video_key, raw_key = _insert_completed_scan(
        admin_conn,
        household["household_id"],
        fake_storage,
        with_item=True,
        actor_user_id=household["user_id"],
    )
    member_id = str(uuid4())
    admin_conn.execute(
        "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
        (member_id, "member-delete@example.com", "Member"),
    )
    admin_conn.execute(
        """
        INSERT INTO memberships (household_id, user_id, role)
        VALUES (%s, %s, 'member')
        """,
        (household["household_id"], member_id),
    )
    member_client = make_client(member_id)
    denied = member_client.delete(f"/households/{household['household_id']}")
    assert denied.status_code == 403

    owner_client = make_client(household["user_id"])
    deleted = owner_client.delete(f"/households/{household['household_id']}")
    assert deleted.status_code == 204
    assert video_key not in fake_storage.objects
    assert raw_key not in fake_storage.objects
    assert admin_conn.execute(
        "SELECT 1 FROM households WHERE id = %s",
        (household["household_id"],),
    ).fetchone() is None
    assert admin_conn.execute(
        "SELECT 1 FROM scans WHERE id = %s",
        (scan.scan_id,),
    ).fetchone() is None


def test_delete_account_sole_member_deletes_household_and_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    make_household,
    fake_storage,
) -> None:
    _configure_queue_env(monkeypatch, tmp_path)
    household = make_household(house_name="Sole member account")
    _scan, video_key, raw_key = _insert_completed_scan(
        admin_conn,
        household["household_id"],
        fake_storage,
        with_item=True,
        actor_user_id=household["user_id"],
    )

    deleted = service.delete_account(
        household["user_id"],
        household_id=household["household_id"],
        storage=fake_storage,
    )

    assert deleted is True
    assert video_key not in fake_storage.objects
    assert raw_key not in fake_storage.objects
    assert admin_conn.execute(
        "SELECT 1 FROM households WHERE id = %s",
        (household["household_id"],),
    ).fetchone() is None
    assert admin_conn.execute(
        "SELECT 1 FROM users WHERE id = %s",
        (household["user_id"],),
    ).fetchone() is None


def test_delete_account_endpoint_removes_household_data_and_cookie(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    make_household,
    make_client,
    fake_storage,
) -> None:
    _configure_queue_env(monkeypatch, tmp_path)
    monkeypatch.setattr(storage, "get_storage", lambda _cfg: fake_storage)
    household = make_household(house_name="Delete account API")
    _scan, video_key, raw_key = _insert_completed_scan(
        admin_conn,
        household["household_id"],
        fake_storage,
        with_item=True,
        actor_user_id=household["user_id"],
    )
    client = make_client(household["user_id"])

    response = client.delete("/auth/account")

    assert response.status_code == 204
    assert video_key not in fake_storage.objects
    assert raw_key not in fake_storage.objects
    assert admin_conn.execute(
        "SELECT 1 FROM households WHERE id = %s",
        (household["household_id"],),
    ).fetchone() is None
    assert admin_conn.execute(
        "SELECT 1 FROM users WHERE id = %s",
        (household["user_id"],),
    ).fetchone() is None
    assert client.get("/auth/me").status_code == 401


def test_orphaned_account_can_sign_in_and_delete_itself(
    admin_conn,
    make_household,
    make_client,
) -> None:
    household = make_household(house_name="Orphaned account")
    assert service.delete_household(household["household_id"]) is True
    assert admin_conn.execute(
        "SELECT 1 FROM users WHERE id = %s",
        (household["user_id"],),
    ).fetchone() is not None

    client = make_client(household["user_id"])
    assert client.get("/auth/session").json() == {"authenticated": True}
    assert client.get("/auth/me").status_code == 401
    assert "Delete my account" in client.get("/auth/needs-invite").text

    deleted = client.delete("/auth/account")
    assert deleted.status_code == 204
    assert admin_conn.execute(
        "SELECT 1 FROM users WHERE id = %s",
        (household["user_id"],),
    ).fetchone() is None
    assert client.get("/auth/session").json() == {"authenticated": False}


def test_delete_account_owner_promotes_remaining_member_and_keeps_household(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    make_household,
    fake_storage,
) -> None:
    _configure_queue_env(monkeypatch, tmp_path)
    household = make_household(house_name="Shared account household")
    member_id = str(uuid4())
    admin_conn.execute(
        "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
        (member_id, "remaining@example.com", "Remaining Member"),
    )
    admin_conn.execute(
        """
        INSERT INTO memberships (household_id, user_id, role)
        VALUES (%s, %s, 'member')
        """,
        (household["household_id"], member_id),
    )
    _scan, video_key, _raw_key = _insert_completed_scan(
        admin_conn,
        household["household_id"],
        fake_storage,
        with_item=True,
        actor_user_id=household["user_id"],
    )

    deleted = service.delete_account(
        household["user_id"],
        household_id=household["household_id"],
        storage=fake_storage,
    )

    assert deleted is True
    assert admin_conn.execute(
        "SELECT 1 FROM households WHERE id = %s",
        (household["household_id"],),
    ).fetchone() is not None
    assert video_key in fake_storage.objects
    promoted = admin_conn.execute(
        """
        SELECT role FROM memberships
        WHERE household_id = %s AND user_id = %s
        """,
        (household["household_id"], member_id),
    ).fetchone()
    assert promoted is not None
    assert promoted["role"] == "owner"
