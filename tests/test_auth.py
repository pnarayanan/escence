"""Tests for OIDC claim validation, sessions, invites, and sign-in completion."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from escence import admin, auth
from escence.schemas import StorageLocation

ISSUER = "https://accounts.google.com"


def _identity(subject: str, email: str, *, verified: bool = True, name: str = "Person") -> dict:
    return {
        "iss": ISSUER,
        "sub": subject,
        "email": email,
        "email_verified": verified,
        "name": name,
        "aud": "test-client-id",
        "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
    }


def test_oidc_claim_validation() -> None:
    claims = _identity("subject-1", "person@example.com")
    auth.validate_oidc_claims(claims, expected_client_id="test-client-id")

    with pytest.raises(auth.AuthError):
        auth.validate_oidc_claims({**claims, "iss": "https://evil.example"})
    with pytest.raises(auth.AuthError):
        auth.validate_oidc_claims(
            {**claims, "aud": "someone-else"},
            expected_client_id="test-client-id",
        )
    with pytest.raises(auth.AuthError):
        auth.validate_oidc_claims(
            {**claims, "exp": (datetime.now(UTC) - timedelta(seconds=1)).timestamp()}
        )


def test_new_household_invite_creates_household_and_session(
    admin_conn,
    app_conn,
) -> None:
    invite_token = auth.create_invite(
        admin_conn,
        email="new@example.com",
        kind="new_household",
    )
    result = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="google-new",
        email="new@example.com",
        email_verified=True,
        name="New Person",
        invite_token=invite_token,
    )

    assert result.status == "ok"
    assert result.session_token is not None
    assert result.household_id is not None
    context = auth.get_session_context(app_conn, result.session_token)
    assert context is not None
    assert context.household_id == result.household_id
    assert context.user_id == result.user_id
    assert context.role == "owner"
    assert context.household_name == "New's household"

    locations = admin_conn.execute(
        "SELECT count(*) AS count FROM locations WHERE household_id = %s",
        (result.household_id,),
    ).fetchone()
    assert locations["count"] == len(StorageLocation)
    used = admin_conn.execute(
        "SELECT used_at FROM invites WHERE email = 'new@example.com'"
    ).fetchone()
    assert used["used_at"] is not None


def test_join_household_invite_adds_member(
    admin_conn,
    app_conn,
    make_household,
) -> None:
    household = make_household(house_name="Join target")
    invite_token = auth.create_invite(
        admin_conn,
        email="joiner@example.com",
        kind="join_household",
        household_id=household["household_id"],
    )
    result = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="google-joiner",
        email="joiner@example.com",
        email_verified=True,
        name="Joiner",
        invite_token=invite_token,
    )

    assert result.status == "ok"
    assert result.household_id == household["household_id"]
    membership = admin_conn.execute(
        """
        SELECT role FROM memberships
        WHERE household_id = %s AND user_id = %s
        """,
        (household["household_id"], result.user_id),
    ).fetchone()
    assert membership["role"] == "member"


def test_used_expired_wrong_email_and_unverified_invites_fail(
    admin_conn,
    app_conn,
) -> None:
    # Wrong email
    token = auth.create_invite(admin_conn, email="right@example.com", kind="new_household")
    result = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="wrong-email-subject",
        email="wrong@example.com",
        email_verified=True,
        name="Wrong",
        invite_token=token,
    )
    assert result.status == "invalid_invite"
    assert result.reason == "email_mismatch"

    # Unverified email
    result = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="unverified-subject",
        email="right@example.com",
        email_verified=False,
        name="Unverified",
        invite_token=token,
    )
    assert result.status == "invalid_invite"
    assert result.reason == "email_unverified"

    # Expired invite
    admin_conn.execute(
        "UPDATE invites SET expires_at = now() - interval '1 minute' WHERE token_hash = %s",
        (auth._hash_token(token),),
    )
    result = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="expired-subject",
        email="right@example.com",
        email_verified=True,
        name="Expired",
        invite_token=token,
    )
    assert result.status == "invalid_invite"
    assert result.reason == "invite_not_found"

    # Used invite
    fresh_token = auth.create_invite(
        admin_conn,
        email="used@example.com",
        kind="new_household",
    )
    first = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="used-subject",
        email="used@example.com",
        email_verified=True,
        name="Used",
        invite_token=fresh_token,
    )
    assert first.status == "ok"
    second = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="used-subject-2",
        email="used@example.com",
        email_verified=True,
        name="Used",
        invite_token=fresh_token,
    )
    assert second.status == "invalid_invite"
    assert second.reason == "invite_not_found"


def test_sign_in_without_invite_or_membership_creates_nothing(
    admin_conn,
    app_conn,
) -> None:
    before_users = admin_conn.execute("SELECT count(*) AS count FROM users").fetchone()
    before_sessions = admin_conn.execute("SELECT count(*) AS count FROM sessions").fetchone()

    result = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="uninvited-subject",
        email="uninvited@example.com",
        email_verified=True,
        name="Uninvited",
    )

    assert result.status == "invite_required"
    assert result.session_token is None
    assert admin_conn.execute("SELECT count(*) AS count FROM users").fetchone() == before_users
    assert (
        admin_conn.execute("SELECT count(*) AS count FROM sessions").fetchone() == before_sessions
    )


def test_existing_member_can_sign_in_without_invite(
    admin_conn,
    app_conn,
    make_household,
) -> None:
    household = make_household(house_name="Existing member")
    admin_conn.execute(
        "INSERT INTO identities (user_id, issuer, subject) VALUES (%s, %s, %s)",
        (household["user_id"], ISSUER, "existing-subject"),
    )
    result = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="existing-subject",
        email="existing@example.com",
        email_verified=True,
        name="Existing",
    )
    assert result.status == "ok"
    assert result.household_id == household["household_id"]
    assert result.session_token is not None


def test_sessions_expire_and_revoke(app_conn, make_household) -> None:
    household = make_household(house_name="Session household")
    token = auth.create_session(app_conn, household["user_id"])
    assert auth.get_session_context(app_conn, token) is not None

    auth.revoke_session(app_conn, token)
    assert auth.get_session_context(app_conn, token) is None

    expiring = auth.create_session(app_conn, household["user_id"])
    with app_conn.transaction():
        app_conn.execute(
            """
            UPDATE sessions
            SET expires_at = now() - interval '1 minute'
            WHERE token_hash = %s
            """,
            (auth._hash_token(expiring),),
        )
    assert auth.get_session_context(app_conn, expiring) is None
    assert auth.get_session_context(app_conn, "not-a-real-token") is None


def test_create_invite_validation(admin_conn) -> None:
    with pytest.raises(ValueError):
        auth.create_invite(admin_conn, email="x@example.com", kind="bogus")
    with pytest.raises(ValueError):
        auth.create_invite(admin_conn, email="x@example.com", kind="join_household")
    with pytest.raises(ValueError):
        auth.create_invite(
            admin_conn,
            email="x@example.com",
            kind="new_household",
            household_id=str(uuid4()),
        )


def test_admin_cli_creates_new_household_invite(
    admin_conn,
    capsys,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ESCENCE_APP_ORIGIN", "https://app.example")
    assert admin.main(["create-invite", "--email", "cli@example.com"]) == 0
    output = capsys.readouterr().out.strip()
    assert output.startswith("https://app.example/auth/login?invite=")
    row = admin_conn.execute(
        "SELECT count(*) AS count FROM invites WHERE email = 'cli@example.com'"
    ).fetchone()
    assert row["count"] == 1
