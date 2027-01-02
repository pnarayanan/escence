"""Tests for reusable, email-unbound App Review invites."""

import pytest

from escence import admin, auth

GOOGLE_ISSUER = "https://accounts.google.com"


def test_review_invite_is_reusable_and_unbound_to_email(admin_conn, app_conn) -> None:
    token = auth.create_invite(
        admin_conn,
        email="app-review@escence.local",
        kind="review",
        ttl_days=30,
    )

    first = auth.complete_sign_in(
        app_conn,
        issuer=GOOGLE_ISSUER,
        subject="reviewer-google",
        email="apple-reviewer@example.com",
        email_verified=True,
        name="App Reviewer",
        invite_token=token,
    )
    assert first.status == "ok"
    assert first.household_id is not None
    context = auth.get_session_context(app_conn, first.session_token)
    assert context is not None
    assert context.role == "owner"
    assert context.household_name == "App's household"

    # A review invite is reusable until it expires, so reviewers can sign out,
    # delete the account, and try again without needing a new link.
    second = auth.complete_sign_in(
        app_conn,
        issuer=GOOGLE_ISSUER,
        subject="reviewer-google",
        email=None,
        email_verified=False,
        name=None,
        invite_token=token,
    )
    assert second.status == "ok"
    assert second.household_id == first.household_id

    invite = admin_conn.execute(
        "SELECT used_at, kind FROM invites WHERE email = 'app-review@escence.local'"
    ).fetchone()
    assert invite["kind"] == "review"
    assert invite["used_at"] is None


def test_review_invite_requires_verified_email_for_new_account(admin_conn, app_conn) -> None:
    token = auth.create_invite(
        admin_conn,
        email="app-review@escence.local",
        kind="review",
    )
    result = auth.complete_sign_in(
        app_conn,
        issuer=GOOGLE_ISSUER,
        subject="unverified-reviewer",
        email="reviewer@example.com",
        email_verified=False,
        name="Reviewer",
        invite_token=token,
    )
    assert result.status == "invalid_invite"
    assert result.reason == "email_unverified"


def test_admin_cli_creates_review_invite_without_email(
    admin_conn,
    capsys,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ESCENCE_APP_ORIGIN", "https://app.escence.app")
    assert admin.main(["create-invite", "--kind", "review"]) == 0
    output = capsys.readouterr().out.strip()
    assert output.startswith("https://app.escence.app/auth/login?invite=")
    row = admin_conn.execute(
        """
        SELECT kind, used_at, expires_at > now() + interval '29 days' AS long_lived
        FROM invites
        WHERE email = 'app-review@escence.local'
        """
    ).fetchone()
    assert row["kind"] == "review"
    assert row["used_at"] is None
    assert row["long_lived"] is True
