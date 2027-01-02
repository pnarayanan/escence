"""Shared Postgres test fixtures."""

import json
import os
from uuid import uuid4

import pytest

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql://escence_app:escence_app_dev@localhost:5433/escence_test",
)
os.environ.setdefault(
    "MIGRATION_DATABASE_URL",
    "postgresql://escence_migrator:escence_migrator_dev@localhost:5433/escence_test",
)
os.environ.setdefault("ESCENCE_APP_ORIGIN", "https://testserver")
os.environ.setdefault("ESCENCE_SESSION_SECRET", "test-session-secret")
# Tests must not depend on real Google OAuth credentials in a local .env.
os.environ["GOOGLE_CLIENT_ID"] = "test-client-id"
os.environ["GOOGLE_CLIENT_SECRET"] = "test-client-secret"

from fastapi.testclient import TestClient  # noqa: E402

from escence import auth, db  # noqa: E402
from escence.api.app import create_app  # noqa: E402
from escence.context import LOCAL_USER_ID  # noqa: E402
from escence.migrate import run_migrations  # noqa: E402
from escence.schemas import StorageKind, StorageLocation  # noqa: E402
from escence.seed import seed_local  # noqa: E402
from escence.storage import ObjectInfo, ObjectNotFoundError, UploadTarget  # noqa: E402


class FakeObjectStorage:
    """In-memory object storage used by API and worker tests."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str | None] = {}
        self.upload_targets: dict[str, UploadTarget] = {}

    def put_bytes(self, key: str, data: bytes, content_type: str = "video/mp4") -> None:
        self.objects[key] = data
        self.content_types[key] = content_type

    def presign_put(
        self,
        key: str,
        *,
        content_type: str,
        expires_in: int,
    ) -> UploadTarget:
        target = UploadTarget(
            url=f"https://r2.test/upload/{key}?expires={expires_in}",
            method="PUT",
            headers={"Content-Type": content_type},
            expires_in_seconds=expires_in,
        )
        self.upload_targets[key] = target
        return target

    def presign_get(self, key: str, *, expires_in: int) -> str:
        return f"https://r2.test/download/{key}?expires={expires_in}"

    def head(self, key: str) -> ObjectInfo | None:
        data = self.objects.get(key)
        if data is None:
            return None
        return ObjectInfo(size=len(data), content_type=self.content_types.get(key))

    def download(self, key: str, destination):
        data = self.objects.get(key)
        if data is None:
            raise ObjectNotFoundError(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        return destination

    def put_json(self, key: str, payload: dict) -> None:
        self.objects[key] = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        self.content_types[key] = "application/json"

    def get_json(self, key: str) -> dict | None:
        data = self.objects.get(key)
        if data is None:
            return None
        return json.loads(data.decode("utf-8"))

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)
        self.content_types.pop(key, None)


TABLES = (
    "item_events",
    "usage_log",
    "jobs",
    "items",
    "scans",
    "locations",
    "invites",
    "sessions",
    "identities",
    "memberships",
    "meal_preferences",
    "households",
    "users",
)


@pytest.fixture(scope="session", autouse=True)
def _migrate_test_database() -> None:
    run_migrations(os.environ["MIGRATION_DATABASE_URL"])


@pytest.fixture(autouse=True)
def _clean_database() -> None:
    conn = db.connect_admin()
    try:
        with conn.transaction():
            conn.execute(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        seed_local(conn)
    finally:
        conn.close()


@pytest.fixture
def admin_conn():
    conn = db.connect_admin()
    yield conn
    conn.close()


@pytest.fixture
def app_conn():
    conn = db.connect()
    yield conn
    conn.close()


@pytest.fixture
def make_client(app_conn):
    """Build an authenticated TestClient for the given user."""

    def _make(user_id: str) -> TestClient:
        with app_conn.transaction():
            token = auth.create_session(app_conn, user_id)
        client = TestClient(create_app(), base_url="https://testserver")
        client.cookies.set(auth.SESSION_COOKIE_NAME, token, path="/")
        client.headers.update({"Origin": "https://testserver"})
        return client

    return _make


@pytest.fixture
def make_bearer_client(app_conn):
    """Build an unauthenticated-cookie client using only Authorization: Bearer."""

    def _make(user_id: str) -> TestClient:
        with app_conn.transaction():
            token = auth.create_session(app_conn, user_id)
        client = TestClient(create_app(), base_url="https://testserver")
        client.headers.update({"Authorization": f"Bearer {token}"})
        return client

    return _make


@pytest.fixture
def auth_client(make_client) -> TestClient:
    return make_client(LOCAL_USER_ID)


@pytest.fixture
def fake_storage() -> FakeObjectStorage:
    return FakeObjectStorage()


@pytest.fixture
def make_household(admin_conn):
    """Create a household with owner, user, and the four standard locations."""

    def _make(*, house_name: str = "Test household", email: str | None = None) -> dict:
        user_id = str(uuid4())
        household_id = str(uuid4())
        user_email = email or f"{user_id}@example.com"
        with admin_conn.transaction():
            admin_conn.execute(
                "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
                (user_id, user_email, house_name + " user"),
            )
            admin_conn.execute(
                "INSERT INTO households (id, name) VALUES (%s, %s)",
                (household_id, house_name),
            )
            admin_conn.execute(
                """
                INSERT INTO memberships (household_id, user_id, role)
                VALUES (%s, %s, 'owner')
                """,
                (household_id, user_id),
            )
            location_ids: dict[str, str] = {}
            for location in StorageLocation:
                row = admin_conn.execute(
                    """
                    INSERT INTO locations (household_id, name, kind)
                    VALUES (%s, %s, %s)
                    RETURNING id
                    """,
                    (
                        household_id,
                        location.value,
                        StorageKind(location.value).value,
                    ),
                ).fetchone()
                location_ids[location.value] = str(row["id"])
        return {
            "household_id": household_id,
            "user_id": user_id,
            "locations": location_ids,
        }

    return _make
