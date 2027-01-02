"""Postgres data access helpers with household-scoped RLS transactions."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from escence.schemas import (
    ExpirySource,
    InventoryItem,
    ItemAmountLeft,
    ItemStatus,
    MealDiet,
    MealPreferences,
    MealType,
    ResolvedBy,
    ScanRecord,
    ShoppingListItem,
    ShoppingStatus,
    StorageKind,
    StorageLocation,
    UsageLog,
)


def connect(dsn: str | None = None) -> psycopg.Connection:
    """Open a Postgres connection for the app role.

    Prefers DATABASE_URL. If unset, builds a connection from libpq-style PG*
    variables plus ESCENCE_APP_DB_PASSWORD (used by Render Blueprint wiring).
    """
    database_url = dsn or os.environ.get("DATABASE_URL")
    if database_url:
        return psycopg.connect(database_url, row_factory=dict_row, autocommit=True)

    host = os.environ.get("PGHOST")
    database = os.environ.get("PGDATABASE")
    user = os.environ.get("PGUSER")
    password = os.environ.get("PGPASSWORD") or os.environ.get("ESCENCE_APP_DB_PASSWORD")
    if not host or not database or not user or not password:
        raise RuntimeError(
            "DATABASE_URL is not set (or provide PGHOST/PGDATABASE/PGUSER and "
            "PGPASSWORD/ESCENCE_APP_DB_PASSWORD)"
        )
    return psycopg.connect(
        host=host,
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=database,
        user=user,
        password=password,
        row_factory=dict_row,
        autocommit=True,
    )


def connect_admin(dsn: str | None = None) -> psycopg.Connection:
    """Open the migration/admin connection using MIGRATION_DATABASE_URL."""
    database_url = dsn or os.environ.get("MIGRATION_DATABASE_URL")
    if not database_url:
        raise RuntimeError("MIGRATION_DATABASE_URL is not set")
    return psycopg.connect(database_url, row_factory=dict_row, autocommit=True)


@contextmanager
def household_transaction(
    conn: psycopg.Connection,
    household_id: str,
    user_id: str | None = None,
) -> Iterator[None]:
    """Start a transaction with RLS context set locally for this household."""
    with conn.transaction():
        conn.execute(
            "SELECT set_config('app.household_id', %s, true)",
            (str(UUID(str(household_id))),),
        )
        conn.execute(
            "SELECT set_config('app.user_id', %s, true)",
            (str(UUID(str(user_id))) if user_id else "",),
        )
        yield


def _location_id(
    conn: psycopg.Connection,
    household_id: str,
    storage_location: StorageLocation | None,
) -> UUID | None:
    if storage_location is None:
        return None
    row = conn.execute(
        "SELECT id FROM locations WHERE household_id = %s AND name = %s",
        (UUID(str(household_id)), storage_location.value),
    ).fetchone()
    if row is None:
        raise ValueError(f"Location '{storage_location.value}' is not configured for household")
    return row["id"]


def list_locations(conn: psycopg.Connection, household_id: str) -> list[str]:
    """List a household's configured storage locations in creation order."""
    rows = conn.execute(
        """
        SELECT name
        FROM locations
        WHERE household_id = %s
        ORDER BY created_at ASC, name ASC
        """,
        (UUID(str(household_id)),),
    ).fetchall()
    return [row["name"] for row in rows]


def list_locations_with_kinds(
    conn: psycopg.Connection,
    household_id: str,
) -> list[tuple[str, StorageKind]]:
    """List configured locations with their storage kind in creation order."""
    rows = conn.execute(
        """
        SELECT name, kind
        FROM locations
        WHERE household_id = %s
        ORDER BY created_at ASC, name ASC
        """,
        (UUID(str(household_id)),),
    ).fetchall()
    return [(row["name"], StorageKind(row["kind"])) for row in rows]


def get_location_kind(
    conn: psycopg.Connection,
    household_id: str,
    name: str,
) -> StorageKind:
    """Return the storage kind for a household location, defaulting to pantry."""
    row = conn.execute(
        """
        SELECT kind
        FROM locations
        WHERE household_id = %s AND name = %s
        """,
        (UUID(str(household_id)), name),
    ).fetchone()
    if row is None:
        return StorageKind.PANTRY
    return StorageKind(row["kind"])


def insert_location(
    conn: psycopg.Connection,
    household_id: str,
    name: str,
    kind: StorageKind = StorageKind.PANTRY,
) -> bool:
    """Insert a household location; return False if it already exists."""
    cursor = conn.execute(
        """
        INSERT INTO locations (household_id, name, kind)
        VALUES (%s, %s, %s)
        ON CONFLICT (household_id, name) DO NOTHING
        """,
        (UUID(str(household_id)), name, kind.value),
    )
    return cursor.rowcount == 1


def get_household_timezone(conn: psycopg.Connection, household_id: str) -> str:
    """Return the household's configured IANA timezone."""
    row = conn.execute(
        "SELECT timezone FROM households WHERE id = %s",
        (UUID(str(household_id)),),
    ).fetchone()
    return str(row["timezone"]) if row else "UTC"


def update_household_name(
    conn: psycopg.Connection,
    household_id: str,
    name: str,
) -> bool:
    """Update the household's display name."""
    cursor = conn.execute(
        """
        UPDATE households
        SET name = %s
        WHERE id = %s
        """,
        (name, UUID(str(household_id))),
    )
    return cursor.rowcount == 1


def update_household_timezone(
    conn: psycopg.Connection,
    household_id: str,
    timezone: str,
) -> bool:
    """Update the household's IANA timezone."""
    cursor = conn.execute(
        """
        UPDATE households
        SET timezone = %s
        WHERE id = %s
        """,
        (timezone, UUID(str(household_id))),
    )
    return cursor.rowcount == 1


@dataclass(frozen=True, slots=True)
class JobLease:
    """A worker's claimed job and fencing token."""

    scan_id: str
    household_id: str
    attempts: int
    lease_token: str


def expire_stale_scans(
    conn: psycopg.Connection,
    household_id: str,
    older_than_seconds: int,
) -> int:
    """Fail abandoned AWAITING_UPLOAD scans so a new scan can start."""
    cursor = conn.execute(
        """
        UPDATE scans
        SET status = 'FAILED',
            error = 'upload_expired',
            updated_at = now()
        WHERE household_id = %s
          AND status = 'AWAITING_UPLOAD'
          AND created_at < now() - make_interval(secs => %s)
        """,
        (UUID(str(household_id)), older_than_seconds),
    )
    return cursor.rowcount


def has_active_scan(conn: psycopg.Connection, household_id: str) -> bool:
    """Return whether the household already has an in-flight scan."""
    row = conn.execute(
        """
        SELECT 1
        FROM scans
        WHERE household_id = %s
          AND status IN ('AWAITING_UPLOAD', 'QUEUED', 'PROCESSING')
        LIMIT 1
        """,
        (UUID(str(household_id)),),
    ).fetchone()
    return row is not None


def count_scans_since(
    conn: psycopg.Connection,
    household_id: str,
    since: datetime,
) -> int:
    """Count scans created for a household since a timestamp."""
    row = conn.execute(
        """
        SELECT count(*) AS count
        FROM scans
        WHERE household_id = %s AND created_at >= %s
        """,
        (UUID(str(household_id)), since),
    ).fetchone()
    return int(row["count"])


def insert_job(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
) -> bool:
    """Queue a job for a scan; return False if it was already queued."""
    cursor = conn.execute(
        """
        INSERT INTO jobs (scan_id, household_id, status)
        VALUES (%s, %s, 'QUEUED')
        ON CONFLICT (scan_id) DO NOTHING
        """,
        (UUID(str(scan_id)), UUID(str(household_id))),
    )
    return cursor.rowcount == 1


def get_job(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
) -> dict | None:
    """Fetch job state for a scan within the current household context."""
    return conn.execute(
        """
        SELECT *
        FROM jobs
        WHERE scan_id = %s AND household_id = %s
        """,
        (UUID(str(scan_id)), UUID(str(household_id))),
    ).fetchone()


def claim_next_job(
    conn: psycopg.Connection,
    lease_seconds: int,
) -> JobLease | None:
    """Atomically claim the next queued or lease-expired job."""
    row = conn.execute(
        "SELECT * FROM claim_next_job(%s)",
        (lease_seconds,),
    ).fetchone()
    if row is None:
        return None
    return JobLease(
        scan_id=str(row["scan_id"]),
        household_id=str(row["household_id"]),
        attempts=int(row["attempts"]),
        lease_token=str(row["lease_token"]),
    )


def is_job_lease_valid(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
    lease_token: str,
) -> bool:
    """Check whether a worker still owns the job lease."""
    row = conn.execute(
        """
        SELECT 1
        FROM jobs
        WHERE household_id = %s
          AND scan_id = %s
          AND status = 'PROCESSING'
          AND lease_token = %s
        """,
        (UUID(str(household_id)), UUID(str(scan_id)), UUID(str(lease_token))),
    ).fetchone()
    return row is not None


def extend_job_lease(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
    lease_token: str,
    lease_seconds: int,
) -> bool:
    """Extend a processing job's lease if the token still matches."""
    cursor = conn.execute(
        """
        UPDATE jobs
        SET lease_expires_at = now() + make_interval(secs => %s),
            updated_at = now()
        WHERE household_id = %s
          AND scan_id = %s
          AND status = 'PROCESSING'
          AND lease_token = %s
        """,
        (
            lease_seconds,
            UUID(str(household_id)),
            UUID(str(scan_id)),
            UUID(str(lease_token)),
        ),
    )
    return cursor.rowcount == 1


def complete_job(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
    lease_token: str,
) -> bool:
    """Mark a leased job completed if the lease token still matches."""
    cursor = conn.execute(
        """
        UPDATE jobs
        SET status = 'COMPLETED',
            lease_token = NULL,
            lease_expires_at = NULL,
            last_error = NULL,
            completed_at = now(),
            updated_at = now()
        WHERE household_id = %s
          AND scan_id = %s
          AND status = 'PROCESSING'
          AND lease_token = %s
        """,
        (UUID(str(household_id)), UUID(str(scan_id)), UUID(str(lease_token))),
    )
    return cursor.rowcount == 1


def requeue_job(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
    lease_token: str,
    run_after: datetime,
    error: str,
) -> bool:
    """Return a leased job to the queue for a later retry."""
    cursor = conn.execute(
        """
        UPDATE jobs
        SET status = 'QUEUED',
            run_after = %s,
            lease_token = NULL,
            lease_expires_at = NULL,
            last_error = %s,
            updated_at = now()
        WHERE household_id = %s
          AND scan_id = %s
          AND status = 'PROCESSING'
          AND lease_token = %s
        """,
        (
            run_after,
            error,
            UUID(str(household_id)),
            UUID(str(scan_id)),
            UUID(str(lease_token)),
        ),
    )
    return cursor.rowcount == 1


def fail_job(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
    lease_token: str,
    error: str,
) -> bool:
    """Mark a leased job permanently failed."""
    cursor = conn.execute(
        """
        UPDATE jobs
        SET status = 'FAILED',
            lease_token = NULL,
            lease_expires_at = NULL,
            last_error = %s,
            completed_at = now(),
            updated_at = now()
        WHERE household_id = %s
          AND scan_id = %s
          AND status = 'PROCESSING'
          AND lease_token = %s
        """,
        (error, UUID(str(household_id)), UUID(str(scan_id)), UUID(str(lease_token))),
    )
    return cursor.rowcount == 1


def has_usage_log(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
) -> bool:
    """Return whether usage has already been recorded for a scan."""
    row = conn.execute(
        """
        SELECT 1
        FROM usage_log
        WHERE household_id = %s AND scan_id = %s
        LIMIT 1
        """,
        (UUID(str(household_id)), UUID(str(scan_id))),
    ).fetchone()
    return row is not None


def _row_to_scan(row: dict) -> ScanRecord:
    return ScanRecord(
        scan_id=str(row["id"]),
        video_path=row["video_path"] or "",
        raw_response_path=row["raw_response_path"],
        tier=row["tier"],
        location=StorageLocation(row["location_name"]) if row["location_name"] else None,
        provider=row.get("provider"),
        note=row.get("note"),
        status=row["status"],
        transcript=row["transcript"],
        warnings=list(row["warnings"] or []),
        error=row["error"],
        video_deleted_at=row.get("video_deleted_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_item(row: dict) -> InventoryItem:
    return InventoryItem(
        id=str(row["id"]),
        label=row["label"],
        name=row["name"],
        category=row["category"],
        storage_location=(StorageLocation(row["location_name"]) if row["location_name"] else None),
        position_note=row["position_note"],
        storage_tip=row["storage_tip"],
        quantity_note=row["quantity_note"],
        brand=row.get("brand"),
        identified=bool(row.get("identified", True)),
        amount_left=ItemAmountLeft(row.get("amount_left") or "unknown"),
        expiry_source=(ExpirySource(row["expiry_source"]) if row.get("expiry_source") else None),
        status=ItemStatus(row["status"]),
        missed_scans=row["missed_scans"],
        last_missed_at=row.get("last_missed_at"),
        resolved_by=ResolvedBy(row["resolved_by"]) if row.get("resolved_by") else None,
        pending_question=row.get("pending_question"),
        last_seen_scan_id=(str(row["last_seen_scan_id"]) if row["last_seen_scan_id"] else None),
        bought_at=row["bought_at"],
        expires_at=row["expires_at"],
        resolved_at=row["resolved_at"],
        last_user_action_at=row["last_user_action_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_usage_log(row: dict) -> UsageLog:
    return UsageLog(
        id=str(row["id"]),
        scan_id=str(row["scan_id"]),
        tier=row["tier"],
        provider=row["provider"],
        model=row["model"],
        latency_ms=row["latency_ms"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        reasoning_tokens=row["reasoning_tokens"],
        video_fps_effective=row["video_fps_effective"],
        frames_processed=row["frames_processed"],
        estimated_cost_usd=row["estimated_cost_usd"],
        warnings=list(row["warnings"] or []),
        created_at=row["created_at"],
    )


def insert_scan(
    conn: psycopg.Connection,
    household_id: str,
    scan: ScanRecord,
) -> ScanRecord:
    """Insert a new scan; conflicts raise instead of overwriting."""
    location_id = _location_id(conn, household_id, scan.location)
    if location_id is None:
        raise ValueError("Scan location is required")
    conn.execute(
        """
        INSERT INTO scans (
            id, household_id, location_id, tier, provider, note, status,
            video_path, raw_response_path, transcript, warnings, error,
            video_deleted_at, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            UUID(scan.scan_id),
            UUID(household_id),
            location_id,
            scan.tier.value,
            scan.provider,
            scan.note,
            scan.status.value,
            scan.video_path,
            scan.raw_response_path,
            scan.transcript,
            Jsonb(scan.warnings),
            scan.error,
            scan.video_deleted_at,
            scan.created_at,
            scan.updated_at,
        ),
    )
    return scan


def update_scan(
    conn: psycopg.Connection,
    household_id: str,
    scan: ScanRecord,
) -> ScanRecord:
    """Update an existing scan row scoped to the household."""
    location_id = _location_id(conn, household_id, scan.location)
    cursor = conn.execute(
        """
        UPDATE scans
        SET location_id = %s,
            tier = %s,
            provider = %s,
            note = %s,
            status = %s,
            video_path = %s,
            raw_response_path = %s,
            transcript = %s,
            warnings = %s,
            error = %s,
            video_deleted_at = %s,
            updated_at = %s
        WHERE id = %s AND household_id = %s
        """,
        (
            location_id,
            scan.tier.value,
            scan.provider,
            scan.note,
            scan.status.value,
            scan.video_path,
            scan.raw_response_path,
            scan.transcript,
            Jsonb(scan.warnings),
            scan.error,
            scan.video_deleted_at,
            scan.updated_at,
            UUID(scan.scan_id),
            UUID(household_id),
        ),
    )
    if cursor.rowcount != 1:
        raise LookupError(f"Scan '{scan.scan_id}' not found")
    return scan


def get_scan(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
) -> ScanRecord | None:
    """Fetch one scan scoped to the household."""
    row = conn.execute(
        """
        SELECT s.*, l.name AS location_name
        FROM scans s
        LEFT JOIN locations l
          ON l.household_id = s.household_id AND l.id = s.location_id
        WHERE s.id = %s AND s.household_id = %s
        """,
        (UUID(scan_id), UUID(household_id)),
    ).fetchone()
    return _row_to_scan(row) if row else None


def list_scans(conn: psycopg.Connection, household_id: str) -> list[ScanRecord]:
    """List scans for a household oldest-first."""
    rows = conn.execute(
        """
        SELECT s.*, l.name AS location_name
        FROM scans s
        LEFT JOIN locations l
          ON l.household_id = s.household_id AND l.id = s.location_id
        WHERE s.household_id = %s
        ORDER BY s.created_at ASC, s.id ASC
        """,
        (UUID(household_id),),
    ).fetchall()
    return [_row_to_scan(row) for row in rows]


def list_expired_scan_videos(
    conn: psycopg.Connection,
    cutoff: datetime,
    limit: int = 100,
) -> list[dict]:
    """List scans whose videos are past retention and not yet deleted."""
    rows = conn.execute(
        "SELECT * FROM list_expired_scan_videos(%s, %s)",
        (cutoff, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def global_scan_usage_today(conn: psycopg.Connection) -> tuple[int, float]:
    """Return global UTC-day scan count and estimated model spend."""
    row = conn.execute("SELECT * FROM global_scan_usage_today()").fetchone()
    if row is None:
        return 0, 0.0
    return int(row["scan_count"]), float(row["estimated_spend_usd"] or 0.0)


def delete_scan(
    conn: psycopg.Connection,
    household_id: str,
    scan_id: str,
) -> bool:
    """Delete a scan and detach event/item references, keeping inventory state."""
    conn.execute(
        """
        UPDATE items
        SET last_seen_scan_id = NULL
        WHERE household_id = %s AND last_seen_scan_id = %s
        """,
        (UUID(str(household_id)), UUID(str(scan_id))),
    )
    conn.execute(
        """
        UPDATE item_events
        SET scan_id = NULL
        WHERE household_id = %s AND scan_id = %s
        """,
        (UUID(str(household_id)), UUID(str(scan_id))),
    )
    cursor = conn.execute(
        "DELETE FROM scans WHERE household_id = %s AND id = %s",
        (UUID(str(household_id)), UUID(str(scan_id))),
    )
    return cursor.rowcount == 1


def delete_household(
    conn: psycopg.Connection,
    household_id: str,
) -> bool:
    """Delete a household and all household-scoped data in FK-safe order."""
    household_uuid = UUID(str(household_id))
    conn.execute(
        "UPDATE items SET last_seen_scan_id = NULL WHERE household_id = %s",
        (household_uuid,),
    )
    conn.execute("DELETE FROM item_events WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM usage_log WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM jobs WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM invites WHERE household_id = %s", (household_uuid,))
    conn.execute(
        "DELETE FROM shopping_list_items WHERE household_id = %s",
        (household_uuid,),
    )
    conn.execute("DELETE FROM items WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM scans WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM locations WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM memberships WHERE household_id = %s", (household_uuid,))
    cursor = conn.execute(
        "DELETE FROM households WHERE id = %s",
        (household_uuid,),
    )
    return cursor.rowcount == 1


def clear_household_data(
    conn: psycopg.Connection,
    household_id: str,
) -> None:
    """Clear kitchen data while keeping the household, locations, invites, and preferences."""
    household_uuid = UUID(str(household_id))
    conn.execute(
        "UPDATE items SET last_seen_scan_id = NULL WHERE household_id = %s",
        (household_uuid,),
    )
    conn.execute("DELETE FROM item_events WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM usage_log WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM jobs WHERE household_id = %s", (household_uuid,))
    conn.execute(
        "DELETE FROM shopping_list_items WHERE household_id = %s",
        (household_uuid,),
    )
    conn.execute("DELETE FROM items WHERE household_id = %s", (household_uuid,))
    conn.execute("DELETE FROM scans WHERE household_id = %s", (household_uuid,))


def find_user_id_by_email(
    conn: psycopg.Connection,
    email: str,
) -> str | None:
    """Look up an existing user by verified email (narrow security-definer helper)."""
    row = conn.execute(
        "SELECT find_user_id_by_email(%s) AS id",
        (email,),
    ).fetchone()
    return str(row["id"]) if row and row.get("id") else None


def delete_user(
    conn: psycopg.Connection,
    user_id: str,
) -> bool:
    """Delete a user and cascading identities/sessions/memberships."""
    cursor = conn.execute(
        "DELETE FROM users WHERE id = %s",
        (UUID(str(user_id)),),
    )
    return cursor.rowcount == 1


def _row_to_shopping_item(row: dict) -> ShoppingListItem:
    return ShoppingListItem(
        id=str(row["id"]),
        name=row["name"],
        normalized_name=row["normalized_name"],
        status=ShoppingStatus(row["status"]),
        source_item_id=str(row["source_item_id"]) if row.get("source_item_id") else None,
        last_outcome=row.get("last_outcome"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_meal_preferences(row: dict) -> MealPreferences:
    return MealPreferences(
        diet=MealDiet(row["diet"]),
        cuisines=list(row.get("cuisines") or []),
        meal_types=[MealType(value) for value in row.get("meal_types") or []],
        avoid_ingredients=list(row.get("avoid_ingredients") or []),
        max_prep_minutes=int(row["max_prep_minutes"]),
    )


def get_meal_preferences(
    conn: psycopg.Connection,
    household_id: str,
) -> MealPreferences | None:
    row = conn.execute(
        "SELECT * FROM meal_preferences WHERE household_id = %s",
        (UUID(str(household_id)),),
    ).fetchone()
    return _row_to_meal_preferences(row) if row else None


def upsert_meal_preferences(
    conn: psycopg.Connection,
    household_id: str,
    preferences: MealPreferences,
) -> MealPreferences:
    row = conn.execute(
        """
        INSERT INTO meal_preferences (
            household_id, diet, cuisines, meal_types, avoid_ingredients, max_prep_minutes
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (household_id) DO UPDATE SET
            diet = EXCLUDED.diet,
            cuisines = EXCLUDED.cuisines,
            meal_types = EXCLUDED.meal_types,
            avoid_ingredients = EXCLUDED.avoid_ingredients,
            max_prep_minutes = EXCLUDED.max_prep_minutes,
            updated_at = now()
        RETURNING *
        """,
        (
            UUID(str(household_id)),
            preferences.diet.value,
            preferences.cuisines,
            [meal_type.value for meal_type in preferences.meal_types],
            preferences.avoid_ingredients,
            preferences.max_prep_minutes,
        ),
    ).fetchone()
    return _row_to_meal_preferences(row)


def list_shopping_items(
    conn: psycopg.Connection,
    household_id: str,
    *,
    statuses: tuple[ShoppingStatus, ...] = (ShoppingStatus.OPEN,),
) -> list[ShoppingListItem]:
    """List shopping-list entries for a household in the requested states."""
    if not statuses:
        return []
    placeholders = ", ".join(["%s"] * len(statuses))
    params: list[object] = [UUID(str(household_id))]
    params.extend(status.value for status in statuses)
    rows = conn.execute(
        f"""
        SELECT *
        FROM shopping_list_items
        WHERE household_id = %s AND status IN ({placeholders})
        ORDER BY created_at ASC, id ASC
        """,
        params,
    ).fetchall()
    return [_row_to_shopping_item(row) for row in rows]


def get_open_shopping_item(
    conn: psycopg.Connection,
    household_id: str,
    normalized_name: str,
) -> ShoppingListItem | None:
    row = conn.execute(
        """
        SELECT *
        FROM shopping_list_items
        WHERE household_id = %s AND normalized_name = %s AND status = 'open'
        """,
        (UUID(str(household_id)), normalized_name),
    ).fetchone()
    return _row_to_shopping_item(row) if row else None


def insert_shopping_item(
    conn: psycopg.Connection,
    household_id: str,
    *,
    name: str,
    normalized_name: str,
    source_item_id: str | None = None,
    last_outcome: str | None = None,
) -> ShoppingListItem | None:
    """Insert an open shopping entry; return existing open entry on conflict."""
    row = conn.execute(
        """
        INSERT INTO shopping_list_items (
            household_id, name, normalized_name, source_item_id, last_outcome
        )
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
        RETURNING *
        """,
        (
            UUID(str(household_id)),
            name,
            normalized_name,
            UUID(str(source_item_id)) if source_item_id else None,
            last_outcome,
        ),
    ).fetchone()
    if row is not None:
        return _row_to_shopping_item(row)
    return get_open_shopping_item(conn, household_id, normalized_name)


def update_shopping_status(
    conn: psycopg.Connection,
    household_id: str,
    item_id: str,
    status: ShoppingStatus,
) -> ShoppingListItem | None:
    row = conn.execute(
        """
        UPDATE shopping_list_items
        SET status = %s, updated_at = now()
        WHERE household_id = %s AND id = %s
        RETURNING *
        """,
        (status.value, UUID(str(household_id)), UUID(str(item_id))),
    ).fetchone()
    return _row_to_shopping_item(row) if row else None


def delete_open_shopping_for_name(
    conn: psycopg.Connection,
    household_id: str,
    normalized_name: str,
) -> int:
    cursor = conn.execute(
        """
        DELETE FROM shopping_list_items
        WHERE household_id = %s AND normalized_name = %s AND status = 'open'
        """,
        (UUID(str(household_id)), normalized_name),
    )
    return cursor.rowcount


def delete_auto_shopping_for_item(
    conn: psycopg.Connection,
    household_id: str,
    source_item_id: str,
) -> int:
    cursor = conn.execute(
        """
        DELETE FROM shopping_list_items
        WHERE household_id = %s AND source_item_id = %s AND status = 'open'
        """,
        (UUID(str(household_id)), UUID(str(source_item_id))),
    )
    return cursor.rowcount


def was_shopping_dismissed_since(
    conn: psycopg.Connection,
    household_id: str,
    normalized_name: str,
    since: datetime,
) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM shopping_list_items
        WHERE household_id = %s
          AND normalized_name = %s
          AND status = 'dismissed'
          AND updated_at >= %s
        LIMIT 1
        """,
        (UUID(str(household_id)), normalized_name, since),
    ).fetchone()
    return row is not None


def upsert_item(
    conn: psycopg.Connection,
    household_id: str,
    item: InventoryItem,
) -> InventoryItem:
    """Insert or update an item scoped to the household."""
    location_id = _location_id(conn, household_id, item.storage_location)
    conn.execute(
        """
        INSERT INTO items (
            id, household_id, location_id, label, name, brand, category,
            position_note, storage_tip, quantity_note, identified, amount_left,
            expiry_source, status, missed_scans, last_missed_at, resolved_by,
            pending_question, last_seen_scan_id, bought_at, expires_at, resolved_at,
            last_user_action_at, created_at, updated_at
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (id) DO UPDATE SET
            location_id = excluded.location_id,
            label = excluded.label,
            name = excluded.name,
            brand = excluded.brand,
            category = excluded.category,
            position_note = excluded.position_note,
            storage_tip = excluded.storage_tip,
            quantity_note = excluded.quantity_note,
            identified = excluded.identified,
            amount_left = excluded.amount_left,
            expiry_source = excluded.expiry_source,
            status = excluded.status,
            missed_scans = excluded.missed_scans,
            last_missed_at = excluded.last_missed_at,
            resolved_by = excluded.resolved_by,
            pending_question = excluded.pending_question,
            last_seen_scan_id = excluded.last_seen_scan_id,
            bought_at = excluded.bought_at,
            expires_at = excluded.expires_at,
            resolved_at = excluded.resolved_at,
            last_user_action_at = excluded.last_user_action_at,
            updated_at = excluded.updated_at
        """,
        (
            UUID(item.id),
            UUID(household_id),
            location_id,
            item.label,
            item.name,
            item.brand,
            item.category,
            item.position_note,
            item.storage_tip,
            item.quantity_note,
            item.identified,
            item.amount_left.value,
            item.expiry_source.value if item.expiry_source else None,
            item.status.value,
            item.missed_scans,
            item.last_missed_at,
            item.resolved_by.value if item.resolved_by else None,
            item.pending_question,
            UUID(item.last_seen_scan_id) if item.last_seen_scan_id else None,
            item.bought_at,
            item.expires_at,
            item.resolved_at,
            item.last_user_action_at,
            item.created_at,
            item.updated_at,
        ),
    )
    return item


def get_item(
    conn: psycopg.Connection,
    household_id: str,
    item_id: str,
) -> InventoryItem | None:
    """Fetch one inventory item scoped to the household."""
    row = conn.execute(
        """
        SELECT i.*, l.name AS location_name
        FROM items i
        LEFT JOIN locations l
          ON l.household_id = i.household_id AND l.id = i.location_id
        WHERE i.id = %s AND i.household_id = %s
        """,
        (UUID(item_id), UUID(household_id)),
    ).fetchone()
    return _row_to_item(row) if row else None


def list_items(
    conn: psycopg.Connection,
    household_id: str,
    *,
    status: ItemStatus | None = None,
) -> list[InventoryItem]:
    """List inventory items for a household, optionally filtered by status."""
    params: list[object] = [UUID(household_id)]
    status_clause = ""
    if status is not None:
        status_clause = " AND i.status = %s"
        params.append(status.value)
    rows = conn.execute(
        f"""
        SELECT i.*, l.name AS location_name
        FROM items i
        LEFT JOIN locations l
          ON l.household_id = i.household_id AND l.id = i.location_id
        WHERE i.household_id = %s{status_clause}
        ORDER BY i.label ASC
        """,
        params,
    ).fetchall()
    return [_row_to_item(row) for row in rows]


def insert_item_event(
    conn: psycopg.Connection,
    household_id: str,
    item_id: str,
    new_status: ItemStatus,
    *,
    old_status: ItemStatus | None = None,
    reason: str,
    scan_id: str | None = None,
    user_id: str | None = None,
) -> None:
    """Record why an item changed state."""
    conn.execute(
        """
        INSERT INTO item_events (
            household_id, item_id, scan_id, user_id, old_status, new_status, reason
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            UUID(household_id),
            UUID(item_id),
            UUID(scan_id) if scan_id else None,
            UUID(user_id) if user_id else None,
            old_status.value if old_status else None,
            new_status.value,
            reason,
        ),
    )


def add_usage_log(
    conn: psycopg.Connection,
    household_id: str,
    entry: UsageLog,
) -> UsageLog:
    """Append a telemetry row scoped to the household."""
    row = conn.execute(
        """
        INSERT INTO usage_log (
            household_id, scan_id, tier, provider, model, latency_ms,
            input_tokens, output_tokens, reasoning_tokens,
            video_fps_effective, frames_processed, estimated_cost_usd,
            warnings, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            UUID(household_id),
            UUID(entry.scan_id),
            entry.tier.value,
            entry.provider,
            entry.model,
            entry.latency_ms,
            entry.input_tokens,
            entry.output_tokens,
            entry.reasoning_tokens,
            entry.video_fps_effective,
            entry.frames_processed,
            entry.estimated_cost_usd,
            Jsonb(entry.warnings),
            entry.created_at,
        ),
    ).fetchone()
    return entry.model_copy(update={"id": str(row["id"])})


def list_usage_logs(
    conn: psycopg.Connection,
    household_id: str,
    *,
    scan_id: str | None = None,
) -> list[UsageLog]:
    """List usage logs for a household, optionally filtered by scan."""
    params: list[object] = [UUID(household_id)]
    scan_clause = ""
    if scan_id is not None:
        scan_clause = " AND scan_id = %s"
        params.append(UUID(scan_id))
    rows = conn.execute(
        f"""
        SELECT *
        FROM usage_log
        WHERE household_id = %s{scan_clause}
        ORDER BY created_at ASC, id ASC
        """,
        params,
    ).fetchall()
    return [_row_to_usage_log(row) for row in rows]
