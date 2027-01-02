"""HTTP-level route coverage and household isolation tests."""

from uuid import uuid4

from escence import db
from escence.api.app import create_app
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ScanRecord,
    ScanStatus,
    ScanTier,
    StorageLocation,
    UsageLog,
)

EXPECTED_ROUTES = {
    ("GET", "/"),
    ("GET", "/auth/needs-invite"),
    ("GET", "/privacy"),
    ("GET", "/terms"),
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/auth/login"),
    ("GET", "/auth/google"),
    ("POST", "/auth/native/google"),
    ("POST", "/auth/native/apple"),
    ("GET", "/auth/providers"),
    ("GET", "/auth/apple"),
    ("POST", "/auth/apple/callback"),
    ("GET", "/auth/callback"),
    ("POST", "/auth/logout"),
    ("GET", "/auth/me"),
    ("GET", "/auth/session"),
    ("DELETE", "/auth/account"),
    ("POST", "/scans"),
    ("GET", "/scans"),
    ("GET", "/scans/{scan_id}"),
    ("DELETE", "/scans/{scan_id}"),
    ("POST", "/scans/{scan_id}/complete"),
    ("GET", "/scans/{scan_id}/video"),
    ("GET", "/inventory"),
    ("GET", "/locations"),
    ("POST", "/locations"),
    ("GET", "/digest"),
    ("GET", "/shopping-list"),
    ("POST", "/shopping-list"),
    ("PATCH", "/shopping-list/{item_id}"),
    ("GET", "/meal-preferences"),
    ("PUT", "/meal-preferences"),
    ("GET", "/meal-ideas"),
    ("POST", "/meal-ideas/{recipe_id}/add-missing"),
    ("POST", "/inventory/{item_id}/resolve"),
    ("POST", "/inventory/{item_id}/confirm"),
    ("GET", "/usage"),
    ("POST", "/households/{household_id}/invites"),
    ("PATCH", "/households/{household_id}/name"),
    ("PATCH", "/households/{household_id}/timezone"),
    ("DELETE", "/households/{household_id}/data"),
    ("DELETE", "/households/{household_id}"),
}


def _api_routes() -> set[tuple[str, str]]:
    app = create_app()
    routes: set[tuple[str, str]] = set()
    for route in app.routes:
        methods = getattr(route, "methods", None)
        if not methods:
            continue
        path = route.path
        if path.startswith(("/docs", "/redoc", "/openapi.json", "/static")):
            continue
        for method in methods:
            routes.add((method, path))
    return routes


def _seed_household_data(admin_conn, household: dict, tmp_path) -> tuple[InventoryItem, str]:
    item = InventoryItem(
        id=str(uuid4()),
        label="secret_item",
        name="Secret item",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.PRESENT,
    )
    db.upsert_item(admin_conn, household["household_id"], item)
    video = tmp_path / "secret.mp4"
    video.write_bytes(b"secret-video")
    scan_id = str(uuid4())
    db.insert_scan(
        admin_conn,
        household["household_id"],
        ScanRecord(
            scan_id=scan_id,
            video_path=str(video),
            tier=ScanTier.ROUTINE,
            location=StorageLocation.FRIDGE,
            status=ScanStatus.COMPLETED,
        ),
    )
    db.add_usage_log(
        admin_conn,
        household["household_id"],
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
    return item, scan_id


def test_all_api_routes_are_covered() -> None:
    assert _api_routes() == EXPECTED_ROUTES


def test_unauthenticated_protected_routes_rejected() -> None:
    from fastapi.testclient import TestClient

    client = TestClient(create_app(), base_url="https://testserver")
    for method, path in (
        ("GET", "/inventory"),
        ("GET", "/locations"),
        ("POST", "/locations"),
        ("GET", "/digest"),
        ("GET", "/shopping-list"),
        ("POST", "/shopping-list"),
        ("PATCH", "/shopping-list/nope"),
        ("GET", "/meal-preferences"),
        ("PUT", "/meal-preferences"),
        ("GET", "/meal-ideas"),
        ("POST", "/meal-ideas/nope/add-missing"),
        ("GET", "/usage"),
        ("GET", "/scans"),
        ("GET", "/scans/nope"),
        ("POST", "/scans/nope/complete"),
        ("GET", "/auth/me"),
        ("DELETE", "/auth/account"),
        ("DELETE", "/scans/nope"),
        ("GET", "/scans/nope/video"),
        ("POST", "/inventory/nope/resolve"),
        ("POST", "/inventory/nope/confirm"),
        ("POST", "/households/nope/invites"),
        ("PATCH", "/households/nope/name"),
        ("PATCH", "/households/nope/timezone"),
        ("DELETE", "/households/nope/data"),
        ("DELETE", "/households/nope"),
    ):
        kwargs = (
            {"headers": {"Origin": "https://testserver"}}
            if method in {"POST", "PUT", "PATCH", "DELETE"}
            else {}
        )
        if method == "POST" and "resolve" in path:
            kwargs["json"] = {"status": "CONSUMED"}
        if method == "POST" and "invites" in path:
            kwargs["json"] = {"email": "x@example.com"}
        if method == "POST" and path == "/locations":
            kwargs["json"] = {"name": "Garage"}
        if method == "PATCH" and path.endswith("/timezone"):
            kwargs["json"] = {"timezone": "UTC"}
        if method == "POST" and path == "/shopping-list":
            kwargs["json"] = {"name": "Milk"}
        if method == "PATCH" and path.startswith("/shopping-list/"):
            kwargs["json"] = {"status": "purchased"}
        response = client.request(method, path, **kwargs)
        assert response.status_code == 401
        assert response.json()["detail"]["code"] == "not_authenticated"


def test_owner_creates_join_invite_and_member_cannot(
    tmp_path,
    admin_conn,
    app_conn,
    make_household,
    make_client,
) -> None:
    from urllib.parse import parse_qs, urlparse

    from escence import auth

    household = make_household(house_name="Invite household")
    owner_client = make_client(household["user_id"])
    created = owner_client.post(
        f"/households/{household['household_id']}/invites",
        json={"email": "joiner@example.com"},
    )
    assert created.status_code == 200
    body = created.json()
    assert body["email"] == "joiner@example.com"
    invite_token = parse_qs(urlparse(body["invite_url"]).query)["invite"][0]

    joined = auth.complete_sign_in(
        app_conn,
        issuer="https://accounts.google.com",
        subject="joiner-subject",
        email="joiner@example.com",
        email_verified=True,
        name="Joiner",
        invite_token=invite_token,
    )
    assert joined.status == "ok"
    assert joined.household_id == household["household_id"]

    member_id = str(uuid4())
    admin_conn.execute(
        "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
        (member_id, "member@example.com", "Member"),
    )
    admin_conn.execute(
        """
        INSERT INTO memberships (household_id, user_id, role)
        VALUES (%s, %s, 'member')
        """,
        (household["household_id"], member_id),
    )
    member_client = make_client(member_id)
    denied = member_client.post(
        f"/households/{household['household_id']}/invites",
        json={"email": "another@example.com"},
    )
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "forbidden"


def test_household_a_cannot_access_household_b(
    tmp_path,
    admin_conn,
    make_household,
    make_client,
) -> None:
    house_a = make_household(house_name="House A")
    house_b = make_household(house_name="House B")
    client_a = make_client(house_a["user_id"])
    item_b, scan_b = _seed_household_data(admin_conn, house_b, tmp_path)

    inventory = client_a.get("/inventory")
    assert inventory.status_code == 200
    assert inventory.json() == []

    client_b = make_client(house_b["user_id"])
    custom = client_b.post("/locations", json={"name": "Garage freezer"})
    assert custom.status_code == 201
    assert custom.json()["name"] == "garage_freezer"

    locations_a = client_a.get("/locations")
    assert locations_a.status_code == 200
    assert "garage_freezer" not in {row["name"] for row in locations_a.json()}

    not_configured = client_a.post(
        "/scans",
        files={"video": ("fridge.mp4", b"fake-video", "video/mp4")},
        data={"location": "garage_freezer"},
    )
    assert not_configured.status_code == 422
    assert not_configured.json()["detail"]["code"] == "invalid_location"

    scans = client_a.get("/scans")
    assert scans.status_code == 200
    assert [scan["scan_id"] for scan in scans.json()] == []

    assert client_a.get(f"/scans/{scan_b}").status_code == 404
    assert client_a.delete(f"/scans/{scan_b}").status_code == 404
    assert client_a.get(f"/scans/{scan_b}/video").status_code == 404
    assert client_a.delete(f"/households/{house_b['household_id']}").status_code == 404
    assert client_a.get("/usage", params={"scan_id": scan_b}).json() == []

    resolve = client_a.post(
        f"/inventory/{item_b.id}/resolve",
        json={"status": "WASTED"},
    )
    assert resolve.status_code == 404
    assert resolve.json()["detail"]["code"] == "item_not_found"

    confirm = client_a.post(f"/inventory/{item_b.id}/confirm")
    assert confirm.status_code == 404
    assert confirm.json()["detail"]["code"] == "item_not_found"

    invite = client_a.post(
        f"/households/{house_b['household_id']}/invites",
        json={"email": "friend@example.com"},
    )
    assert invite.status_code == 404
    assert invite.json()["detail"]["code"] == "household_not_found"


def test_bearer_household_a_cannot_access_household_b(
    tmp_path,
    admin_conn,
    make_household,
    make_bearer_client,
) -> None:
    house_a = make_household(house_name="Bearer House A")
    house_b = make_household(house_name="Bearer House B")
    client_a = make_bearer_client(house_a["user_id"])
    client_b = make_bearer_client(house_b["user_id"])
    item_b, scan_b = _seed_household_data(admin_conn, house_b, tmp_path)

    assert client_a.get("/auth/session").json() == {"authenticated": True}
    assert client_a.get("/inventory").json() == []
    assert client_a.get("/scans").json() == []
    assert client_a.get("/shopping-list").json() == []
    assert client_a.get(f"/scans/{scan_b}").status_code == 404
    assert client_a.delete(f"/scans/{scan_b}").status_code == 404
    assert client_a.get(f"/scans/{scan_b}/video").status_code == 404
    assert client_a.delete(f"/households/{house_b['household_id']}").status_code == 404
    assert (
        client_a.post(
            f"/inventory/{item_b.id}/resolve",
            json={"status": "WASTED"},
        ).status_code
        == 404
    )
    assert client_a.post(f"/inventory/{item_b.id}/confirm").status_code == 404
    assert (
        client_a.post(
            f"/households/{house_b['household_id']}/invites",
            json={"email": "friend@example.com"},
        ).status_code
        == 404
    )

    # Bearer writes without Origin work for the caller's own household.
    created = client_a.post("/shopping-list", json={"name": "Milk"})
    assert created.status_code == 201
    assert client_b.get("/shopping-list").json() == []

    bad_client = make_bearer_client(house_a["user_id"])
    bad_client.headers["Authorization"] = "Bearer not-a-valid-token"
    assert bad_client.get("/auth/me").status_code == 401
