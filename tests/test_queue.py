"""Tests for queued scan API flow, job leasing, retries, and worker idempotency."""

import importlib
from pathlib import Path
from uuid import uuid4

import pytest

from escence import db, storage
from escence.adapters.base import AdapterOutput
from escence.config import load_config
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ObservedItem,
    ScanArtifact,
    ScanRecord,
    ScanResult,
    ScanStatus,
    ScanTier,
    StorageLocation,
    UsageLog,
)
from escence.storage import scan_raw_response_key, scan_video_key
from escence.worker import Worker, is_retryable_error


class FakeAdapter:
    provider = "gemini"

    def __init__(
        self,
        *,
        fail_times: int = 0,
        error: Exception | None = None,
        observations: list[ObservedItem] | None = None,
    ) -> None:
        self.calls = 0
        self.requests: list[tuple] = []
        self.fail_times = fail_times
        self.error = error or RuntimeError("Elorian API 503 for https://example.test")
        self.observations = observations

    def run_scan(self, request, tier_config):
        self.calls += 1
        self.requests.append((request, tier_config))
        if self.calls <= self.fail_times:
            raise self.error
        observations = self.observations or [
            ObservedItem(item_id=None, name="Spinach", category="vegetable", seen=True)
        ]
        return AdapterOutput(
            result=ScanResult(
                scan_id=request.scan_id,
                observations=observations,
                transcript="spinach on shelf",
                warnings=["audio_unavailable"],
            ),
            raw_response={"provider_raw": True},
            usage=UsageLog(
                scan_id=request.scan_id,
                tier=request.tier,
                provider=tier_config.provider,
                model=tier_config.model,
                latency_ms=1234,
                input_tokens=100,
                output_tokens=40,
                reasoning_tokens=10,
                warnings=["audio_unavailable"],
            ),
        )


def _worker_config(*, retry_base_seconds: float = 0.0):
    cfg = load_config(Path(__file__).resolve().parent.parent / "config.yaml")
    return cfg.model_copy(
        update={
            "worker": cfg.worker.model_copy(
                update={"retry_base_seconds": retry_base_seconds, "poll_interval_seconds": 0.01}
            )
        }
    )


def _enqueue_scan(
    admin_conn,
    household: dict,
    fake_storage,
    *,
    scan_id: str | None = None,
    location: str = "fridge",
    note: str | None = None,
    provider: str | None = None,
    raw_artifact: ScanArtifact | None = None,
) -> tuple[ScanRecord, str, str]:
    scan_id = scan_id or str(uuid4())
    video_key = scan_video_key(household["household_id"], scan_id, "clip.mp4")
    raw_key = scan_raw_response_key(household["household_id"], scan_id)
    scan = ScanRecord(
        scan_id=scan_id,
        video_path=video_key,
        raw_response_path=raw_key,
        tier=ScanTier.ROUTINE,
        location=StorageLocation(location),
        provider=provider,
        note=note,
        status=ScanStatus.QUEUED,
    )
    with admin_conn.transaction():
        db.insert_scan(admin_conn, household["household_id"], scan)
        db.insert_job(admin_conn, household["household_id"], scan_id)
    fake_storage.put_bytes(video_key, b"fake-video", "video/mp4")
    if raw_artifact is not None:
        fake_storage.put_json(raw_key, raw_artifact.model_dump(mode="json"))
    return scan, video_key, raw_key


def test_worker_processes_queued_scan_end_to_end(
    admin_conn,
    make_household,
    fake_storage,
) -> None:
    household = make_household(house_name="Worker household")
    scan, _video_key, raw_key = _enqueue_scan(
        admin_conn,
        household,
        fake_storage,
        note="spinach on the middle shelf",
        provider="glimpse",
    )
    adapter = FakeAdapter()
    captured_tier_configs = []

    def adapter_factory(tier_config):
        captured_tier_configs.append(tier_config)
        return adapter

    worker = Worker(
        config=_worker_config(),
        storage=fake_storage,
        adapter_factory=adapter_factory,
        jitter=lambda: 0.0,
    )

    outcome = worker.process_next_job()

    assert outcome.status == "completed"
    assert outcome.scan_id == scan.scan_id
    assert adapter.calls == 1
    assert captured_tier_configs[0].provider == "glimpse"
    request = adapter.requests[0][0]
    assert request.scan_id == scan.scan_id
    assert request.narration_notes == "spinach on the middle shelf"
    assert request.location == StorageLocation.FRIDGE

    stored_scan = db.get_scan(admin_conn, household["household_id"], scan.scan_id)
    assert stored_scan is not None
    assert stored_scan.status is ScanStatus.COMPLETED
    assert stored_scan.transcript == "spinach on shelf"
    assert "audio_unavailable" in stored_scan.warnings

    items = db.list_items(admin_conn, household["household_id"])
    assert [item.name for item in items] == ["Spinach"]
    assert items[0].storage_location == StorageLocation.FRIDGE
    assert items[0].status is ItemStatus.PRESENT

    usage = db.list_usage_logs(admin_conn, household["household_id"], scan_id=scan.scan_id)
    assert len(usage) == 1
    assert usage[0].input_tokens == 100

    stored_job = db.get_job(admin_conn, household["household_id"], scan.scan_id)
    assert stored_job is not None
    assert stored_job["status"] == "COMPLETED"
    assert stored_job["attempts"] == 1

    artifact = fake_storage.get_json(raw_key)
    assert artifact is not None
    assert artifact["result"]["observations"][0]["name"] == "Spinach"
    assert artifact["raw_response"] == {"provider_raw": True}

    assert worker.process_next_job().status == "idle"


def test_worker_schedules_retry_for_temporary_failure(
    admin_conn,
    make_household,
    fake_storage,
) -> None:
    household = make_household(house_name="Retry household")
    scan, _video_key, raw_key = _enqueue_scan(admin_conn, household, fake_storage)
    adapter = FakeAdapter(fail_times=1)
    worker = Worker(
        config=_worker_config(retry_base_seconds=0.0),
        storage=fake_storage,
        adapter_factory=lambda _tier_config: adapter,
        jitter=lambda: 0.0,
    )

    first = worker.process_next_job()
    assert first.status == "retry_scheduled"
    assert first.attempts == 1
    assert adapter.calls == 1
    assert fake_storage.get_json(raw_key) is None
    assert db.list_usage_logs(admin_conn, household["household_id"], scan_id=scan.scan_id) == []
    job = db.get_job(admin_conn, household["household_id"], scan.scan_id)
    assert job is not None
    assert job["status"] == "QUEUED"
    assert job["attempts"] == 1
    stored_scan = db.get_scan(admin_conn, household["household_id"], scan.scan_id)
    assert stored_scan is not None
    assert stored_scan.status is ScanStatus.QUEUED

    admin_conn.execute(
        "UPDATE jobs SET run_after = now() - interval '1 second' WHERE scan_id = %s",
        (scan.scan_id,),
    )
    second = worker.process_next_job()
    assert second.status == "completed"
    assert second.attempts == 2
    assert adapter.calls == 2
    assert len(db.list_usage_logs(admin_conn, household["household_id"], scan_id=scan.scan_id)) == 1
    assert len(db.list_items(admin_conn, household["household_id"])) == 1
    assert fake_storage.get_json(raw_key) is not None


def test_worker_reuses_saved_artifact_without_second_provider_call(
    admin_conn,
    make_household,
    fake_storage,
) -> None:
    household = make_household(house_name="Idempotent household")
    scan_id = str(uuid4())
    artifact = ScanArtifact(
        result=ScanResult(
            scan_id=scan_id,
            observations=[
                ObservedItem(item_id=None, name="Yogurt", category="dairy", seen=True)
            ],
            transcript="yogurt",
        ),
        usage=UsageLog(
            scan_id=scan_id,
            tier=ScanTier.ROUTINE,
            provider="gemini",
            model="gemini-3.5-flash-lite",
            latency_ms=500,
            input_tokens=20,
            output_tokens=10,
        ),
        raw_response={"provider_raw": True},
    )
    scan, _video_key, _raw_key = _enqueue_scan(
        admin_conn,
        household,
        fake_storage,
        scan_id=scan_id,
        raw_artifact=artifact,
    )
    db.add_usage_log(admin_conn, household["household_id"], artifact.usage)

    adapter = FakeAdapter()
    worker = Worker(
        config=_worker_config(),
        storage=fake_storage,
        adapter_factory=lambda _tier_config: adapter,
        jitter=lambda: 0.0,
    )

    outcome = worker.process_next_job()

    assert outcome.status == "completed"
    assert adapter.calls == 0
    assert len(db.list_usage_logs(admin_conn, household["household_id"], scan_id=scan.scan_id)) == 1
    items = db.list_items(admin_conn, household["household_id"])
    assert [item.name for item in items] == ["Yogurt"]
    assert worker.process_next_job().status == "idle"


def test_expired_job_lease_is_reclaimed_and_old_token_is_fenced(
    admin_conn,
    app_conn,
    make_household,
    fake_storage,
) -> None:
    household = make_household(house_name="Lease household")
    scan, _video_key, _raw_key = _enqueue_scan(admin_conn, household, fake_storage)

    first = db.claim_next_job(app_conn, -1)
    assert first is not None
    assert first.scan_id == scan.scan_id
    assert first.attempts == 1

    second = db.claim_next_job(app_conn, 60)
    assert second is not None
    assert second.scan_id == scan.scan_id
    assert second.attempts == 2
    assert second.lease_token != first.lease_token

    with db.household_transaction(app_conn, household["household_id"]):
        assert not db.is_job_lease_valid(
            app_conn,
            household["household_id"],
            scan.scan_id,
            first.lease_token,
        )
        assert db.is_job_lease_valid(
            app_conn,
            household["household_id"],
            scan.scan_id,
            second.lease_token,
        )
        assert not db.extend_job_lease(
            app_conn,
            household["household_id"],
            scan.scan_id,
            first.lease_token,
            60,
        )
        assert not db.complete_job(
            app_conn,
            household["household_id"],
            scan.scan_id,
            first.lease_token,
        )
        assert db.complete_job(
            app_conn,
            household["household_id"],
            scan.scan_id,
            second.lease_token,
        )


def test_queue_api_upload_complete_poll_and_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    auth_client,
    fake_storage,
) -> None:
    config_path = Path(__file__).resolve().parent.parent / "config.yaml"
    monkeypatch.setenv("ESCENCE_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))
    monkeypatch.setenv("ESCENCE_UPLOADS_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("ESCENCE_STORAGE_BACKEND", "r2")
    monkeypatch.setattr(storage, "get_storage", lambda _cfg: fake_storage)

    me = auth_client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["scan_mode"] == "queue"

    missing_name = auth_client.post(
        "/scans",
        data={"location": "fridge", "content_type": "video/mp4"},
    )
    assert missing_name.status_code == 422
    assert missing_name.json()["detail"]["code"] == "video_metadata_required"

    bad_suffix = auth_client.post(
        "/scans",
        data={"location": "fridge", "video_name": "notes.txt", "content_type": "video/mp4"},
    )
    assert bad_suffix.status_code == 415

    bad_type = auth_client.post(
        "/scans",
        data={"location": "fridge", "video_name": "clip.mp4", "content_type": "text/plain"},
    )
    assert bad_type.status_code == 415

    queued_response = auth_client.post(
        "/scans",
        data={
            "location": "fridge",
            "video_name": "clip.mov",
            "content_type": "video/quicktime",
            "tier": "routine",
            "provider": "glimpse",
            "note": "hello worker",
        },
    )
    assert queued_response.status_code == 200
    queued = queued_response.json()
    assert queued["status"] == "AWAITING_UPLOAD"
    assert queued["location"] == "fridge"
    assert queued["upload_method"] == "PUT"
    assert queued["upload_headers"] == {"Content-Type": "video/quicktime"}
    assert queued["upload_url"].startswith("https://r2.test/upload/")
    assert queued["expires_in_seconds"] == 900
    scan_id = queued["scan_id"]

    incomplete = auth_client.post(f"/scans/{scan_id}/complete")
    assert incomplete.status_code == 404
    assert incomplete.json()["detail"]["code"] == "upload_not_found"

    conflict = auth_client.post(
        "/scans",
        data={
            "location": "fridge",
            "video_name": "second.mp4",
            "content_type": "video/mp4",
        },
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "scan_in_progress"

    object_key = next(key for key in fake_storage.upload_targets if scan_id in key)
    fake_storage.put_bytes(object_key, b"fake-video-bytes", "video/quicktime")

    completed = auth_client.post(f"/scans/{scan_id}/complete")
    assert completed.status_code == 202
    assert completed.json()["status"] == "QUEUED"
    repeated = auth_client.post(f"/scans/{scan_id}/complete")
    assert repeated.status_code == 202
    assert repeated.json()["status"] == "QUEUED"
    job_count = admin_conn.execute(
        "SELECT count(*) AS count FROM jobs WHERE scan_id = %s",
        (scan_id,),
    ).fetchone()["count"]
    assert job_count == 1

    queued_detail = auth_client.get(f"/scans/{scan_id}")
    assert queued_detail.status_code == 200
    assert queued_detail.json()["status"] == "QUEUED"
    assert queued_detail.json()["observations"] == []

    redirect = auth_client.get(f"/scans/{scan_id}/video", follow_redirects=False)
    assert redirect.status_code == 302
    assert redirect.headers["location"].startswith("https://r2.test/download/")

    adapter = FakeAdapter()
    captured = []

    def adapter_factory(tier_config):
        captured.append(tier_config)
        return adapter

    config = load_config(config_path)
    worker = Worker(
        config=config,
        storage=fake_storage,
        adapter_factory=adapter_factory,
        jitter=lambda: 0.0,
    )
    outcome = worker.process_next_job()
    assert outcome.status == "completed"
    assert adapter.calls == 1
    assert captured[0].provider == "glimpse"
    assert adapter.requests[0][0].narration_notes == "hello worker"

    detail = auth_client.get(f"/scans/{scan_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "COMPLETED"
    assert [obs["name"] for obs in body["observations"]] == ["Spinach"]
    assert "audio_unavailable" in body["warnings"]

    inventory = auth_client.get("/inventory")
    assert [item["name"] for item in inventory.json()] == ["Spinach"]
    scans = auth_client.get("/scans")
    assert scans.json()[0]["scan_id"] == scan_id
    assert scans.json()[0]["status"] == "COMPLETED"


def test_worker_marks_permanent_failure(
    admin_conn,
    make_household,
    fake_storage,
) -> None:
    household = make_household(house_name="Permanent failure household")
    scan, _video_key, raw_key = _enqueue_scan(admin_conn, household, fake_storage)
    adapter = FakeAdapter(
        fail_times=10,
        error=ValueError("model returned invalid JSON"),
    )
    worker = Worker(
        config=_worker_config(retry_base_seconds=0.0),
        storage=fake_storage,
        adapter_factory=lambda _tier_config: adapter,
        jitter=lambda: 0.0,
    )

    outcome = worker.process_next_job()

    assert outcome.status == "failed"
    assert adapter.calls == 1
    stored_scan = db.get_scan(admin_conn, household["household_id"], scan.scan_id)
    assert stored_scan is not None
    assert stored_scan.status is ScanStatus.FAILED
    assert "invalid JSON" in (stored_scan.error or "")
    job = db.get_job(admin_conn, household["household_id"], scan.scan_id)
    assert job is not None
    assert job["status"] == "FAILED"
    assert fake_storage.get_json(raw_key) is None


def test_queue_expires_abandoned_uploads_and_enforces_daily_quota(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    admin_conn,
    auth_client,
    fake_storage,
) -> None:
    config_path = Path(__file__).resolve().parent.parent / "config.yaml"
    monkeypatch.setenv("ESCENCE_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("ESCENCE_STORAGE_BACKEND", "r2")
    monkeypatch.setattr(storage, "get_storage", lambda _cfg: fake_storage)
    base_cfg = load_config(config_path)
    cfg = base_cfg.model_copy(
        update={
            "api": base_cfg.api.model_copy(update={"daily_scan_limit": 2}),
            "storage": base_cfg.storage.model_copy(update={"upload_url_ttl_seconds": 1}),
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
    first_id = first.json()["scan_id"]
    admin_conn.execute(
        "UPDATE scans SET created_at = date_trunc('day', now()) WHERE id = %s",
        (first_id,),
    )

    second = queue_scan("second.mp4")
    assert second.status_code == 200

    expired = admin_conn.execute(
        "SELECT status, error FROM scans WHERE id = %s",
        (first_id,),
    ).fetchone()
    assert expired["status"] == "FAILED"
    assert expired["error"] == "upload_expired"

    third = queue_scan("third.mp4")
    assert third.status_code == 429
    assert third.json()["detail"]["code"] == "daily_scan_limit_reached"


def test_retryable_error_detection_handles_provider_status_codes() -> None:
    class ProviderUnavailable(Exception):
        status_code = 503

    class ProviderBadRequest(Exception):
        status_code = 400

    assert is_retryable_error(ProviderUnavailable("high demand"))
    assert is_retryable_error(RuntimeError("google.genai.errors.ServerError: 503 UNAVAILABLE"))
    assert is_retryable_error(TimeoutError("timed out"))
    assert not is_retryable_error(ProviderBadRequest("invalid request"))
    assert not is_retryable_error(ValueError("model returned invalid JSON"))


def test_inventory_item_model_still_supports_custom_locations() -> None:
    item = InventoryItem(
        id=str(uuid4()),
        label="dairy_milk_01",
        name="Milk",
        storage_location=StorageLocation("Garage Freezer"),
    )
    assert item.storage_location == "garage_freezer"
