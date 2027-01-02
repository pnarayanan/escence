"""Tests for native Sign in with Apple token verification and bearer sessions."""

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from escence import apple_auth, auth
from escence.api.app import create_app

RAW_NONCE = "raw-apple-nonce-1234567890abcdef"


def _rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


def _apple_claims(**overrides):
    now = int(time.time())
    claims = {
        "iss": apple_auth.APPLE_ISSUER,
        "sub": "apple-native-subject",
        "email": "apple-native@example.com",
        "email_verified": True,
        "aud": apple_auth.APPLE_IOS_BUNDLE_ID,
        "iat": now,
        "exp": now + 3600,
        "nonce": apple_auth.hash_nonce(RAW_NONCE),
    }
    claims.update(overrides)
    return claims


def test_hash_nonce_matches_sha256_hex() -> None:
    assert apple_auth.hash_nonce("abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_allowed_native_audiences_include_bundle_and_services_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("APPLE_IOS_CLIENT_ID", raising=False)
    monkeypatch.setenv("APPLE_CLIENT_ID", "app.escence.web")
    assert apple_auth.allowed_native_audiences() == ["app.escence.ios", "app.escence.web"]

    monkeypatch.setenv("APPLE_IOS_CLIENT_ID", "app.escence.ios.dev")
    assert apple_auth.allowed_native_audiences() == [
        "app.escence.ios.dev",
        "app.escence.web",
    ]


def test_verify_native_apple_id_token_checks_signature_issuer_expiry_audience_and_nonce() -> None:
    private_key, public_key = _rsa_keypair()
    fake_jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=public_key)
    )
    valid_token = jwt.encode(
        _apple_claims(),
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    claims = apple_auth.verify_native_id_token(
        valid_token,
        nonce=RAW_NONCE,
        allowed_audiences=["app.escence.ios"],
        jwks_client=fake_jwks,
    )
    assert claims["sub"] == "apple-native-subject"

    multi_audience = jwt.encode(
        _apple_claims(aud=["app.escence.ios", "app.escence.web"]),
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    assert (
        apple_auth.verify_native_id_token(
            multi_audience,
            nonce=RAW_NONCE,
            allowed_audiences=["app.escence.ios"],
            jwks_client=fake_jwks,
        )["email"]
        == "apple-native@example.com"
    )

    for claims_override, nonce in (
        ({"aud": "someone-else.apps.example"}, RAW_NONCE),
        ({"iss": "https://evil.example"}, RAW_NONCE),
        ({"nonce": "different-nonce"}, RAW_NONCE),
        ({"exp": int(time.time()) - 60}, RAW_NONCE),
        ({"nonce": RAW_NONCE}, RAW_NONCE),  # raw nonce instead of SHA-256 digest
        ({"nonce": None}, RAW_NONCE),
        ({}, "different-request-nonce"),
    ):
        token = jwt.encode(
            _apple_claims(**claims_override),
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )
        with pytest.raises(apple_auth.AppleAuthError):
            apple_auth.verify_native_id_token(
                token,
                nonce=nonce,
                allowed_audiences=["app.escence.ios"],
                jwks_client=fake_jwks,
            )


def test_native_apple_signin_returns_bearer_token_and_allows_returning_user_without_email(
    admin_conn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invite_token = auth.create_invite(
        admin_conn,
        email="apple-native@example.com",
        kind="new_household",
    )
    monkeypatch.setattr(
        apple_auth,
        "verify_native_id_token",
        lambda _token, *, nonce: _apple_claims(nonce=apple_auth.hash_nonce(RAW_NONCE)),
    )
    client = TestClient(create_app(), base_url="https://testserver")

    terms_missing = client.post(
        "/auth/native/apple",
        json={
            "identity_token": "x" * 40,
            "nonce": RAW_NONCE,
            "name": "Apple User",
            "invite_token": invite_token,
        },
    )
    assert terms_missing.status_code == 403
    assert terms_missing.json()["detail"]["code"] == "terms_required"

    response = client.post(
        "/auth/native/apple",
        json={
            "identity_token": "x" * 40,
            "nonce": RAW_NONCE,
            "name": "Apple User",
            "invite_token": invite_token,
            "terms_accepted": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["role"] == "owner"
    bearer = {"Authorization": f"Bearer {body['token']}"}
    assert client.get("/auth/me", headers=bearer).json()["household_id"] == body["household_id"]

    user = admin_conn.execute(
        "SELECT name, terms_accepted_at FROM users WHERE email = %s",
        ("apple-native@example.com",),
    ).fetchone()
    assert user is not None
    assert user["name"] == "Apple User"
    assert user["terms_accepted_at"] is not None

    # Apple only includes email on the first authorization; the identity subject
    # must still sign an existing member back in without an email claim.
    monkeypatch.setattr(
        apple_auth,
        "verify_native_id_token",
        lambda _token, *, nonce: _apple_claims(
            email=None,
            email_verified=None,
            nonce=apple_auth.hash_nonce(RAW_NONCE),
        ),
    )
    returning = client.post(
        "/auth/native/apple",
        json={"identity_token": "x" * 40, "nonce": RAW_NONCE},
    )
    assert returning.status_code == 200
    assert returning.json()["household_id"] == body["household_id"]

    logout = client.post("/auth/logout", headers=bearer)
    assert logout.status_code == 200
    assert client.get("/auth/me", headers=bearer).status_code == 401


def test_native_apple_signin_rejects_invalid_token_and_missing_invite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app(), base_url="https://testserver")

    def reject(_token, *, nonce):
        raise apple_auth.AppleAuthError("invalid")

    monkeypatch.setattr(apple_auth, "verify_native_id_token", reject)
    invalid = client.post(
        "/auth/native/apple",
        json={"identity_token": "x" * 40, "nonce": RAW_NONCE},
    )
    assert invalid.status_code == 401
    assert invalid.json()["detail"]["code"] == "invalid_apple_token"

    monkeypatch.setattr(
        apple_auth,
        "verify_native_id_token",
        lambda _token, *, nonce: _apple_claims(nonce=apple_auth.hash_nonce(RAW_NONCE)),
    )
    missing_invite = client.post(
        "/auth/native/apple",
        json={"identity_token": "x" * 40, "nonce": RAW_NONCE},
    )
    assert missing_invite.status_code == 403
    assert missing_invite.json()["detail"]["code"] == "invite_required"
