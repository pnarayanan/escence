"""Background worker for queued Escence scans."""

from __future__ import annotations

import argparse
import logging
import random
import re
import signal
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal

import httpx

from escence import db, service
from escence.adapters.base import ScanAdapter
from escence.adapters.registry import build_adapter, resolve_tier_config
from escence.config import AppConfig, TierConfig, load_config, load_dotenv
from escence.diff_engine import process_scan
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ScanArtifact,
    ScanRecord,
    ScanRequest,
    ScanStatus,
    StorageKind,
    utc_now,
)
from escence.storage import ObjectStorage, StorageError, get_storage

logger = logging.getLogger(__name__)

_TEMPORARY_ERROR_RE = re.compile(
    r"(\b(?:429|500|502|503|504)\b|rate limit|temporarily|timed out|timeout)",
    re.IGNORECASE,
)


class LeaseLostError(RuntimeError):
    """Raised when a worker no longer owns its job's lease."""


@dataclass(frozen=True, slots=True)
class ProcessOutcome:
    """Result of one worker poll/processing attempt."""

    status: Literal["idle", "completed", "retry_scheduled", "failed", "lease_lost"]
    scan_id: str | None = None
    attempts: int | None = None
    error: str | None = None


def is_retryable_error(exc: Exception) -> bool:
    """Return whether a provider/storage failure is likely temporary."""
    if isinstance(
        exc,
        (
            TimeoutError,
            ConnectionError,
            httpx.TimeoutException,
            httpx.TransportError,
            StorageError,
        ),
    ):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in {429, 500, 502, 503, 504}
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        status_code = getattr(exc, "code", None)
    if isinstance(status_code, int) and status_code in {429, 500, 502, 503, 504}:
        return True
    return bool(_TEMPORARY_ERROR_RE.search(str(exc)))


def _active_items(items: list[InventoryItem]) -> list[InventoryItem]:
    return [item for item in items if item.status not in (ItemStatus.CONSUMED, ItemStatus.WASTED)]


class _LeaseHeartbeat:
    """Extend a job lease in the background while a provider call is running."""

    def __init__(self, lease: db.JobLease, lease_seconds: int) -> None:
        self._lease = lease
        self._lease_seconds = lease_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.lost = threading.Event()

    def _run(self) -> None:
        interval = max(0.05, self._lease_seconds / 3)
        conn = db.connect()
        try:
            while not self._stop.wait(interval):
                try:
                    with db.household_transaction(conn, self._lease.household_id):
                        renewed = db.extend_job_lease(
                            conn,
                            self._lease.household_id,
                            self._lease.scan_id,
                            self._lease.lease_token,
                            self._lease_seconds,
                        )
                except Exception:
                    logger.exception("Could not extend job lease for scan %s", self._lease.scan_id)
                    continue
                if not renewed:
                    self.lost.set()
                    return
        finally:
            conn.close()

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run,
            name=f"lease-{self._lease.scan_id[:8]}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)


class Worker:
    """Claims queued scans and runs them with leases, retries, and idempotency."""

    def __init__(
        self,
        *,
        config: AppConfig,
        storage: ObjectStorage,
        adapter_factory: Callable[[TierConfig], ScanAdapter] | None = None,
        jitter: Callable[[], float] | None = None,
    ) -> None:
        self._config = config
        self._storage = storage
        self._adapter_factory = adapter_factory or (
            lambda tier_config: build_adapter(tier_config.provider)
        )
        self._jitter = jitter or random.random

    def process_next_job(self) -> ProcessOutcome:
        """Claim and process at most one job."""
        conn = db.connect()
        try:
            lease = db.claim_next_job(conn, self._config.worker.lease_seconds)
        finally:
            conn.close()
        if lease is None:
            return ProcessOutcome(status="idle")
        return self.process_job(lease)

    def process_job(self, lease: db.JobLease) -> ProcessOutcome:
        """Process one already-claimed job lease."""
        if lease.attempts > self._config.worker.max_attempts:
            return self._handle_failure(
                lease,
                RuntimeError("Maximum scan attempts exceeded"),
                retryable=False,
            )

        heartbeat = _LeaseHeartbeat(lease, self._config.worker.lease_seconds)
        heartbeat.start()
        try:
            scan, active_items, location_kind, household_timezone = self._prepare_scan(lease)
            artifact = service.load_scan_artifact(scan, self._storage)
            if artifact is None:
                artifact = self._run_adapter(scan, active_items)
                if not scan.raw_response_path:
                    raise RuntimeError("Queued scan has no raw response object key")
                self._storage.put_json(
                    scan.raw_response_path,
                    artifact.model_dump(mode="json"),
                )
            else:
                logger.info("Reusing saved provider output for scan %s", lease.scan_id)
            self._record_usage_once(lease.household_id, artifact)
            return self._finish_job(
                lease,
                scan,
                artifact,
                location_kind=location_kind,
                household_timezone=household_timezone,
            )
        except LeaseLostError as exc:
            logger.info("Worker lost lease for scan %s: %s", lease.scan_id, exc)
            return ProcessOutcome(
                status="lease_lost",
                scan_id=lease.scan_id,
                attempts=lease.attempts,
                error=str(exc),
            )
        except Exception as exc:
            logger.exception("Scan job %s failed", lease.scan_id)
            return self._handle_failure(lease, exc)
        finally:
            heartbeat.stop()

    def _prepare_scan(
        self,
        lease: db.JobLease,
    ) -> tuple[ScanRecord, list[InventoryItem], StorageKind, str]:
        conn = db.connect()
        try:
            with db.household_transaction(conn, lease.household_id):
                scan = db.get_scan(conn, lease.household_id, lease.scan_id)
                if scan is None:
                    raise RuntimeError("Scan not found for job")
                if scan.location is None:
                    raise RuntimeError("Scan has no storage location")
                if scan.status is not ScanStatus.PROCESSING:
                    scan = scan.model_copy(
                        update={"status": ScanStatus.PROCESSING, "updated_at": utc_now()}
                    )
                    db.update_scan(conn, lease.household_id, scan)
                items = _active_items(db.list_items(conn, lease.household_id))
                location_kind = db.get_location_kind(
                    conn,
                    lease.household_id,
                    scan.location.value,
                )
                household_timezone = db.get_household_timezone(conn, lease.household_id)
                return scan, items, location_kind, household_timezone
        finally:
            conn.close()

    def _run_adapter(
        self,
        scan: ScanRecord,
        active_items: list[InventoryItem],
    ) -> ScanArtifact:
        if scan.location is None:
            raise RuntimeError("Scan has no storage location")
        tier_config = resolve_tier_config(
            self._config.tiers,
            self._config.fallbacks,
            scan.tier,
            scan.provider,
        )
        adapter = self._adapter_factory(tier_config)
        artifact = None
        with tempfile.TemporaryDirectory(prefix="escence-scan-") as tmp_dir:
            local_video = Path(tmp_dir) / Path(scan.video_path).name
            self._storage.download(scan.video_path, local_video)
            request = ScanRequest(
                scan_id=scan.scan_id,
                video_path=str(local_video),
                location=scan.location,
                tier=scan.tier,
                narration_notes=scan.note,
                inventory_items=active_items,
            )
            output = adapter.run_scan(request, tier_config)
            artifact = ScanArtifact(
                result=output.result,
                usage=output.usage,
                raw_response=output.raw_response,
            )
        return artifact

    def _record_usage_once(self, household_id: str, artifact: ScanArtifact) -> None:
        conn = db.connect()
        try:
            with db.household_transaction(conn, household_id):
                if not db.has_usage_log(conn, household_id, artifact.usage.scan_id):
                    db.add_usage_log(conn, household_id, artifact.usage)
        finally:
            conn.close()

    def _finish_job(
        self,
        lease: db.JobLease,
        scan: ScanRecord,
        artifact: ScanArtifact,
        *,
        location_kind: StorageKind,
        household_timezone: str,
    ) -> ProcessOutcome:
        conn = db.connect()
        try:
            with db.household_transaction(conn, lease.household_id):
                if not db.is_job_lease_valid(
                    conn,
                    lease.household_id,
                    lease.scan_id,
                    lease.lease_token,
                ):
                    raise LeaseLostError("Job lease is no longer valid")
                current_scan = db.get_scan(conn, lease.household_id, lease.scan_id)
                if current_scan is None or current_scan.location is None:
                    raise RuntimeError("Scan not found for job completion")
                latest_items = db.list_items(conn, lease.household_id)
                latest_by_id = {item.id: item for item in latest_items}
                protected_ids = {
                    item.id
                    for item in latest_items
                    if item.last_user_action_at is not None
                    and item.last_user_action_at > scan.created_at
                }
                protected_labels = {latest_by_id[item_id].label for item_id in protected_ids}
                scan_result = artifact.result
                if protected_labels:
                    scan_result = scan_result.model_copy(
                        update={
                            "observations": [
                                obs
                                for obs in scan_result.observations
                                if obs.item_id not in protected_labels
                            ]
                        }
                    )
                diff = process_scan(
                    latest_items,
                    scan_result,
                    scan.scan_id,
                    location=current_scan.location,
                    location_kind=location_kind,
                    today=service.today_in_timezone(household_timezone),
                )
                for item in diff.items:
                    if item.id in protected_ids:
                        continue
                    previous = latest_by_id.get(item.id)
                    if previous is None or previous.model_dump() != item.model_dump():
                        db.upsert_item(conn, lease.household_id, item)
                        db.insert_item_event(
                            conn,
                            lease.household_id,
                            item.id,
                            item.status,
                            old_status=previous.status if previous else None,
                            reason="scan",
                            scan_id=scan.scan_id,
                        )
                combined_warnings = [*artifact.result.warnings, *diff.warnings]
                completed = current_scan.model_copy(
                    update={
                        "status": ScanStatus.COMPLETED,
                        "transcript": artifact.result.transcript,
                        "warnings": combined_warnings,
                        "error": None,
                        "updated_at": utc_now(),
                    }
                )
                db.update_scan(conn, lease.household_id, completed)
                if not db.complete_job(
                    conn,
                    lease.household_id,
                    lease.scan_id,
                    lease.lease_token,
                ):
                    raise LeaseLostError("Job lease changed before completion")
                logger.info(
                    "Completed scan %s on attempt %s",
                    lease.scan_id,
                    lease.attempts,
                )
                return ProcessOutcome(
                    status="completed",
                    scan_id=lease.scan_id,
                    attempts=lease.attempts,
                )
        finally:
            conn.close()

    def _handle_failure(
        self,
        lease: db.JobLease,
        exc: Exception,
        *,
        retryable: bool | None = None,
    ) -> ProcessOutcome:
        if retryable is None:
            retryable = is_retryable_error(exc)
        error_text = f"{type(exc).__name__}: {exc}"[:1000]
        if retryable and lease.attempts < self._config.worker.max_attempts:
            base = self._config.worker.retry_base_seconds
            delay = base * (2 ** (lease.attempts - 1))
            if delay > 0:
                delay += delay * 0.2 * self._jitter()
            logger.warning(
                "Scheduling retry for scan %s in %.1fs (attempt %s/%s): %s",
                lease.scan_id,
                delay,
                lease.attempts,
                self._config.worker.max_attempts,
                error_text,
            )
            run_after = utc_now() + timedelta(seconds=delay)
            conn = db.connect()
            try:
                with db.household_transaction(conn, lease.household_id):
                    requeued = db.requeue_job(
                        conn,
                        lease.household_id,
                        lease.scan_id,
                        lease.lease_token,
                        run_after,
                        error_text,
                    )
                    if not requeued:
                        return ProcessOutcome(
                            status="lease_lost",
                            scan_id=lease.scan_id,
                            attempts=lease.attempts,
                            error=error_text,
                        )
                    scan = db.get_scan(conn, lease.household_id, lease.scan_id)
                    if scan is not None:
                        queued = scan.model_copy(
                            update={
                                "status": ScanStatus.QUEUED,
                                "error": None,
                                "updated_at": utc_now(),
                            }
                        )
                        db.update_scan(conn, lease.household_id, queued)
            finally:
                conn.close()
            return ProcessOutcome(
                status="retry_scheduled",
                scan_id=lease.scan_id,
                attempts=lease.attempts,
                error=error_text,
            )

        logger.error(
            "Giving up on scan %s after attempt %s: %s",
            lease.scan_id,
            lease.attempts,
            error_text,
        )
        conn = db.connect()
        try:
            with db.household_transaction(conn, lease.household_id):
                failed = db.fail_job(
                    conn,
                    lease.household_id,
                    lease.scan_id,
                    lease.lease_token,
                    error_text,
                )
                if not failed:
                    return ProcessOutcome(
                        status="lease_lost",
                        scan_id=lease.scan_id,
                        attempts=lease.attempts,
                        error=error_text,
                    )
                scan = db.get_scan(conn, lease.household_id, lease.scan_id)
                if scan is not None and scan.status is not ScanStatus.COMPLETED:
                    failed_scan = scan.model_copy(
                        update={
                            "status": ScanStatus.FAILED,
                            "error": error_text,
                            "updated_at": utc_now(),
                        }
                    )
                    db.update_scan(conn, lease.household_id, failed_scan)
        finally:
            conn.close()
        return ProcessOutcome(
            status="failed",
            scan_id=lease.scan_id,
            attempts=lease.attempts,
            error=error_text,
        )

    def cleanup_expired_videos(self, now=None) -> int:
        """Run the video retention cleanup once."""
        return service.run_retention_cleanup(
            storage=self._storage,
            now=now,
            config=self._config,
        )

    def run(self, stop_event: threading.Event | None = None) -> None:
        """Poll and process jobs until the stop event is set."""
        stop = stop_event or threading.Event()
        last_cleanup: float | None = None
        while not stop.is_set():
            now_monotonic = time.monotonic()
            if (
                last_cleanup is None
                or now_monotonic - last_cleanup
                >= self._config.retention.cleanup_interval_seconds
            ):
                try:
                    self.cleanup_expired_videos()
                except Exception:
                    logger.exception("Retention cleanup failed")
                last_cleanup = now_monotonic
            try:
                outcome = self.process_next_job()
            except Exception:
                logger.exception("Worker loop error")
                outcome = ProcessOutcome(status="idle")
            if outcome.status == "idle":
                stop.wait(self._config.worker.poll_interval_seconds)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run the Escence scan worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process at most one queued job, then exit",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=None,
        help="Override worker poll interval in seconds",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = load_config()
    if args.poll_interval is not None:
        config = config.model_copy(
            update={
                "worker": config.worker.model_copy(
                    update={"poll_interval_seconds": args.poll_interval}
                )
            }
        )
    storage = get_storage(config)
    worker = Worker(config=config, storage=storage)

    if args.once:
        outcome = worker.process_next_job()
        print(outcome.status)
        return 0

    stop_event = threading.Event()

    def _request_stop(signum: int, _frame: object) -> None:
        logger.info("Received signal %s; stopping after current job", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    logger.info("Escence worker started")
    worker.run(stop_event)
    logger.info("Escence worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
