"""HTTP-level OIDC, session, CSRF, upload, and production-hardening tests."""

import importlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient

from escence import auth, service
from escence.api.app import create_app

ISSUER = "https://accounts.google.com"


class _FakeOAuthClient:
    def __init__(self, claims: dict) -> None:
        self.claims = claims
        self.redirect_uri: str | None = None
        self.authorize_kwargs: dict = {}

    async def authorize_redirect(
        self,
        request,
        redirect_uri: str,
        **kwargs,
    ) -> RedirectResponse:
        self.redirect_uri = redirect_uri
        self.authorize_kwargs = kwargs
        return RedirectResponse("/auth/callback", status_code=303)

    async def authorize_access_token(self, request) -> dict:
        return {"userinfo": self.claims}


def _claims(subject: str, email: str) -> dict:
    return {
        "iss": ISSUER,
        "sub": subject,
        "aud": "test-client-id",
        "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        "email": email,
        "email_verified": True,
        "name": "Test Person",
    }


def _oauth_app(claims: dict):
    app = create_app()
    app.state.oauth_client = _FakeOAuthClient(claims)
    return app


def test_oidc_login_claims_new_household_invite_and_logout(
    admin_conn,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ESCENCE_APP_ORIGIN", "https://testserver")
    invite_token = auth.create_invite(
        admin_conn,
        email="oidc@example.com",
        kind="new_household",
    )
    app = _oauth_app(_claims("new-subject", "oidc@example.com"))
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)

    signup = client.get("/auth/login", params={"invite": invite_token})
    assert signup.status_code == 200
    assert "Create your Escence account" in signup.text
    assert 'id="signup-terms-checkbox"' in signup.text
    assert "I agree to the" in signup.text

    blocked = client.get("/auth/google", params={"invite": invite_token})
    assert blocked.status_code == 303
    assert blocked.headers["location"].startswith("/auth/login?invite=")

    login = client.get(
        "/auth/google",
        params={"invite": invite_token, "terms": "1"},
    )
    assert login.status_code == 303
    assert login.headers["location"] == "/auth/callback"
    assert app.state.oauth_client.authorize_kwargs["prompt"] == "select_account"

    callback = client.get("/auth/callback")
    assert callback.status_code == 303
    assert callback.headers["location"] == "/"
    assert auth.SESSION_COOKIE_NAME in client.cookies
    accepted = admin_conn.execute(
        "SELECT terms_accepted_at FROM users WHERE email = %s",
        ("oidc@example.com",),
    ).fetchone()
    assert accepted is not None and accepted["terms_accepted_at"] is not None

    me = client.get("/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["user_id"] is not None
    assert body["role"] == "owner"

    # CSRF: state-changing request without Origin is rejected.
    no_origin = client.post("/auth/logout")
    assert no_origin.status_code == 403
    assert no_origin.json()["detail"]["code"] == "csrf_failed"

    logout = client.post("/auth/logout", headers={"Origin": "https://testserver"})
    assert logout.status_code == 303
    assert client.get("/auth/me").status_code == 401


def test_oidc_login_without_invite_shows_needs_invite() -> None:
    app = _oauth_app(_claims("stranger-subject", "stranger@example.com"))
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)

    login = client.get("/auth/login")
    assert login.status_code == 303
    callback = client.get("/auth/callback")
    assert callback.status_code == 303
    assert callback.headers["location"].startswith("/auth/needs-invite")
    assert auth.SESSION_COOKIE_NAME not in client.cookies
    needs_invite = client.get("/auth/needs-invite")
    assert "You need an invite" in needs_invite.text
    assert "Continue with Google" in needs_invite.text
    assert 'action="/auth/logout"' in needs_invite.text
    assert "/static/google-g.svg" in needs_invite.text


def test_orphaned_existing_user_gets_session_to_delete_account(
    admin_conn,
    make_household,
) -> None:
    household = make_household(
        house_name="Orphan OIDC",
        email="orphan-oidc@example.com",
    )
    admin_conn.execute(
        """
        INSERT INTO identities (user_id, issuer, subject)
        VALUES (%s, %s, %s)
        """,
        (household["user_id"], ISSUER, "orphan-subject"),
    )
    assert service.delete_household(household["household_id"]) is True

    app = _oauth_app(_claims("orphan-subject", "orphan-oidc@example.com"))
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)
    client.get("/auth/login")
    callback = client.get("/auth/callback")
    assert callback.status_code == 303
    assert callback.headers["location"].startswith("/auth/needs-invite")
    assert auth.SESSION_COOKIE_NAME in client.cookies
    assert client.get("/auth/session").json() == {"authenticated": True}
    assert client.get("/auth/me").status_code == 401

    deleted = client.delete(
        "/auth/account",
        headers={"Origin": "https://testserver"},
    )
    assert deleted.status_code == 204
    assert admin_conn.execute(
        "SELECT 1 FROM users WHERE id = %s",
        (household["user_id"],),
    ).fetchone() is None


def test_production_disables_docs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ESCENCE_ENV", "production")
    client = TestClient(create_app(), base_url="https://testserver")
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_api_returns_503_when_scanning_disabled(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    auth_client,
) -> None:
    uploads = tmp_path / "uploads"
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))
    monkeypatch.setenv("ESCENCE_UPLOADS_DIR", str(uploads))
    monkeypatch.setenv("ESCENCE_SCANNING_ENABLED", "false")
    response = auth_client.post(
        "/scans",
        files={"video": ("fridge.mp4", b"fake-video", "video/mp4")},
        data={"location": "fridge"},
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "scanning_disabled"
    assert not uploads.exists() or not any(uploads.iterdir())


def test_api_rejects_disallowed_provider_and_oversized_upload(
    auth_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disallowed = auth_client.post(
        "/scans",
        files={"video": ("fridge.mp4", b"fake", "video/mp4")},
        data={"location": "fridge", "provider": "not-a-provider"},
    )
    assert disallowed.status_code == 403
    assert disallowed.json()["detail"]["code"] == "provider_not_allowed"

    from escence.config import load_config

    cfg = load_config(Path(__file__).resolve().parent.parent / "config.yaml")
    small_limit = cfg.model_copy(
        update={"api": cfg.api.model_copy(update={"max_upload_bytes": 4})}
    )
    app_module = importlib.import_module("escence.api.app")
    monkeypatch.setattr(app_module, "load_config", lambda: small_limit)
    too_large = auth_client.post(
        "/scans",
        files={"video": ("fridge.mp4", b"more-than-four-bytes", "video/mp4")},
        data={"location": "fridge"},
    )
    assert too_large.status_code == 413
    assert too_large.json()["detail"]["code"] == "upload_too_large"
