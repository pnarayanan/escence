"""Tests for native Google ID-token verification and bearer sessions."""

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from escence import auth, google_auth
from escence.api.app import create_app


def _rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


def _google_claims(**overrides):
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "sub": "google-native-subject",
        "email": "native@example.com",
        "email_verified": True,
        "aud": "ios-client.apps.googleusercontent.com",
        "iat": now,
        "exp": now + 3600,
        "nonce": "nonce-12345678",
        "name": "Native User",
    }
    claims.update(overrides)
    return claims


def test_allowed_google_client_ids_include_ios_and_extra_audiences(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GOOGLE_ALLOWED_CLIENT_IDS", raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "web-client-id")
    monkeypatch.setenv("GOOGLE_IOS_CLIENT_ID", "ios-client-id")
    assert google_auth.allowed_google_client_ids() == ["web-client-id", "ios-client-id"]

    monkeypatch.setenv("GOOGLE_ALLOWED_CLIENT_IDS", "extra-client-id, ios-client-id")
    assert google_auth.allowed_google_client_ids() == [
        "extra-client-id",
        "ios-client-id",
        "web-client-id",
    ]


def test_verify_google_id_token_checks_signature_issuer_expiry_audience_nonce() -> None:
    private_key, public_key = _rsa_keypair()
    fake_jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=public_key)
    )
    valid_token = jwt.encode(
        _google_claims(),
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    claims = google_auth.verify_google_id_token(
        valid_token,
        nonce="nonce-12345678",
        allowed_client_ids=["ios-client.apps.googleusercontent.com"],
        jwks_client=fake_jwks,
    )
    assert claims["sub"] == "google-native-subject"

    multi_audience = jwt.encode(
        _google_claims(aud=["other-client", "ios-client.apps.googleusercontent.com"]),
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    assert (
        google_auth.verify_google_id_token(
            multi_audience,
            nonce="nonce-12345678",
            allowed_client_ids=["ios-client.apps.googleusercontent.com"],
            jwks_client=fake_jwks,
        )["email"]
        == "native@example.com"
    )

    for claims_override, nonce in (
        ({"aud": "someone-else.apps.googleusercontent.com"}, "nonce-12345678"),
        ({"iss": "https://evil.example"}, "nonce-12345678"),
        ({"nonce": "different-nonce"}, "nonce-12345678"),
        ({"exp": int(time.time()) - 60}, "nonce-12345678"),
        ({}, "different-request-nonce"),
    ):
        token = jwt.encode(
            _google_claims(**claims_override),
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )
        with pytest.raises(google_auth.GoogleAuthError):
            google_auth.verify_google_id_token(
                token,
                nonce=nonce,
                allowed_client_ids=["ios-client.apps.googleusercontent.com"],
                jwks_client=fake_jwks,
            )


def test_native_google_signin_returns_bearer_token_and_respects_csrf_rules(
    admin_conn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invite_token = auth.create_invite(
        admin_conn,
        email="native@example.com",
        kind="new_household",
    )
    monkeypatch.setattr(
        google_auth,
        "verify_google_id_token",
        lambda _token, *, nonce: _google_claims(nonce=nonce),
    )
    client = TestClient(create_app(), base_url="https://testserver")
    response = client.post(
        "/auth/native/google",
        json={
            "id_token": "x" * 32,
            "nonce": "nonce-12345678",
            "invite_token": invite_token,
            "terms_accepted": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["role"] == "owner"
    assert body["household_name"] == "Native's household"
    assert body["token"]
    token = body["token"]
    assert "token_hash" not in body

    bearer = {"Authorization": f"Bearer {token}"}
    me = client.get("/auth/me", headers=bearer)
    assert me.status_code == 200
    assert me.json()["household_id"] == body["household_id"]
    assert client.get("/inventory", headers=bearer).status_code == 200

    # Bearer + no session cookie skips the Origin CSRF requirement for writes.
    created = client.post("/shopping-list", headers=bearer, json={"name": "Milk"})
    assert created.status_code == 201

    user = admin_conn.execute(
        "SELECT terms_accepted_at FROM users WHERE email = %s",
        ("native@example.com",),
    ).fetchone()
    assert user is not None and user["terms_accepted_at"] is not None

    # Bearer + an ambient session cookie still requires an Origin check.
    client.cookies.set(auth.SESSION_COOKIE_NAME, token, path="/")
    denied = client.post("/shopping-list", headers=bearer, json={"name": "Eggs"})
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "csrf_failed"
    client.cookies.clear()

    logout = client.post("/auth/logout", headers=bearer)
    assert logout.status_code == 200
    assert logout.json() == {"status": "ok"}
    assert client.get("/auth/me", headers=bearer).status_code == 401


def test_native_google_signin_rejects_invalid_token_and_missing_invite(
    admin_conn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app(), base_url="https://testserver")

    def reject(_token, *, nonce):
        raise google_auth.GoogleAuthError("invalid")

    monkeypatch.setattr(google_auth, "verify_google_id_token", reject)
    invalid = client.post(
        "/auth/native/google",
        json={"id_token": "x" * 32, "nonce": "nonce-12345678"},
    )
    assert invalid.status_code == 401
    assert invalid.json()["detail"]["code"] == "invalid_google_token"

    monkeypatch.setattr(
        google_auth,
        "verify_google_id_token",
        lambda _token, *, nonce: _google_claims(nonce=nonce),
    )
    missing_invite = client.post(
        "/auth/native/google",
        json={"id_token": "x" * 32, "nonce": "nonce-12345678"},
    )
    assert missing_invite.status_code == 403
    assert missing_invite.json()["detail"]["code"] == "invite_required"

    invite_token = auth.create_invite(
        admin_conn,
        email="native@example.com",
        kind="new_household",
    )
    terms_missing = client.post(
        "/auth/native/google",
        json={
            "id_token": "x" * 32,
            "nonce": "nonce-12345678",
            "invite_token": invite_token,
        },
    )
    assert terms_missing.status_code == 403
    assert terms_missing.json()["detail"]["code"] == "terms_required"
    user = admin_conn.execute(
        "SELECT id FROM users WHERE email = %s",
        ("native@example.com",),
    ).fetchone()
    assert user is None
    still_valid = admin_conn.execute(
        "SELECT used_at FROM invites WHERE token_hash = %s",
        (auth._hash_token(invite_token),),
    ).fetchone()
    assert still_valid is not None and still_valid["used_at"] is None
