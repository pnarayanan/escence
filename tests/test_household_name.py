"""Tests for friendly household names and owner-only renaming."""

from uuid import uuid4


def test_owner_renames_household_and_context_reflects_name(
    admin_conn,
    make_household,
    make_bearer_client,
) -> None:
    house = make_household(house_name="Old kitchen")
    owner = make_bearer_client(house["user_id"])

    assert owner.get("/auth/me").json()["household_name"] == "Old kitchen"

    renamed = owner.patch(
        f"/households/{house['household_id']}/name",
        json={"name": "  Priyesh's   kitchen  "},
    )
    assert renamed.status_code == 200
    assert renamed.json() == {"name": "Priyesh's kitchen"}

    me = owner.get("/auth/me").json()
    assert me["household_name"] == "Priyesh's kitchen"
    assert me["household_id"] == house["household_id"]

    stored = admin_conn.execute(
        "SELECT name FROM households WHERE id = %s",
        (house["household_id"],),
    ).fetchone()
    assert stored["name"] == "Priyesh's kitchen"

    for bad_name in ("   ", "x" * 61):
        response = owner.patch(
            f"/households/{house['household_id']}/name",
            json={"name": bad_name},
        )
        assert response.status_code == 422


def test_household_rename_requires_owner_and_matching_household(
    admin_conn,
    make_household,
    make_bearer_client,
) -> None:
    house = make_household(house_name="Shared kitchen")
    other = make_household(house_name="Other kitchen")
    member_id = str(uuid4())
    with admin_conn.transaction():
        admin_conn.execute(
            "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
            (member_id, f"{member_id}@example.com", "Member"),
        )
        admin_conn.execute(
            """
            INSERT INTO memberships (household_id, user_id, role)
            VALUES (%s, %s, 'member')
            """,
            (house["household_id"], member_id),
        )

    member = make_bearer_client(member_id)
    other_client = make_bearer_client(other["user_id"])

    forbidden = member.patch(
        f"/households/{house['household_id']}/name",
        json={"name": "Member rename"},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["detail"]["code"] == "forbidden"

    missing = other_client.patch(
        f"/households/{house['household_id']}/name",
        json={"name": "Other rename"},
    )
    assert missing.status_code == 404
