"""Tests for Sign in with Apple secret generation, providers, and callback flow."""

import json
import time
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from escence import apple_auth, auth
from escence.api.app import create_app

ISSUER = "https://accounts.google.com"


def _ec_private_key() -> tuple[str, object]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    return pem, private_key.public_key()


def _apple_config() -> tuple[apple_auth.AppleConfig, object]:
    pem, public_key = _ec_private_key()
    return (
        apple_auth.AppleConfig(
            client_id="app.escence.web",
            team_id="TEAM123",
            key_id="KEY123",
            private_key=pem,
        ),
        public_key,
    )


def test_build_client_secret_signs_expected_claims() -> None:
    config, public_key = _apple_config()
    now = int(time.time())
    secret = apple_auth.build_client_secret(config, now=now, ttl_days=1)
    headers = jwt.get_unverified_header(secret)
    claims = jwt.decode(
        secret,
        public_key,
        algorithms=["ES256"],
        audience=apple_auth.APPLE_ISSUER,
    )
    assert headers["kid"] == "KEY123"
    assert claims["iss"] == "TEAM123"
    assert claims["sub"] == "app.escence.web"
    assert claims["iat"] == now
    assert claims["exp"] == now + 86400


def test_authorization_url_requests_form_post_and_scope() -> None:
    config, _ = _apple_config()
    url = apple_auth.authorization_url(
        config,
        redirect_uri="https://app.escence.app/auth/apple/callback",
        state="state-1",
        nonce="nonce-1",
    )
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    assert parsed.netloc == "appleid.apple.com"
    assert params["client_id"] == ["app.escence.web"]
    assert params["response_mode"] == ["form_post"]
    assert params["response_type"] == ["code id_token"]
    assert params["scope"] == ["name email"]
    assert params["state"] == ["state-1"]
    assert params["nonce"] == ["nonce-1"]


def test_auth_providers_reflects_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "APPLE_CLIENT_ID",
        "APPLE_TEAM_ID",
        "APPLE_KEY_ID",
        "APPLE_PRIVATE_KEY",
        "APPLE_PRIVATE_KEY_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    client = TestClient(create_app(), base_url="https://testserver")
    assert client.get("/auth/providers").json() == {"google": True, "apple": False}

    monkeypatch.setenv("APPLE_CLIENT_ID", "app.escence.web")
    monkeypatch.setenv("APPLE_TEAM_ID", "TEAM123")
    monkeypatch.setenv("APPLE_KEY_ID", "KEY123")
    monkeypatch.setenv("APPLE_PRIVATE_KEY", "dummy-key")
    assert (
        TestClient(create_app(), base_url="https://testserver")
        .get("/auth/providers")
        .json()["apple"]
        is True
    )


def test_apple_callback_signs_up_new_household_with_terms(
    admin_conn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APPLE_CLIENT_ID", "app.escence.web")
    monkeypatch.setenv("APPLE_TEAM_ID", "TEAM123")
    monkeypatch.setenv("APPLE_KEY_ID", "KEY123")
    monkeypatch.setenv("APPLE_PRIVATE_KEY", "dummy-key")
    invite_token = auth.create_invite(
        admin_conn,
        email="apple-user@example.com",
        kind="new_household",
    )
    seen: dict = {}

    def fake_exchange(config, *, code, redirect_uri):
        seen["code"] = code
        seen["redirect_uri"] = redirect_uri
        return {"id_token": "fake-id-token"}

    def fake_verify(config, id_token, *, nonce=None):
        seen["nonce"] = nonce
        return {
            "iss": apple_auth.APPLE_ISSUER,
            "sub": "apple-subject-1",
            "email": "apple-user@example.com",
            "email_verified": "true",
            "nonce": nonce,
        }

    monkeypatch.setattr(apple_auth, "exchange_code", fake_exchange)
    monkeypatch.setattr(apple_auth, "verify_id_token", fake_verify)
    client = TestClient(
        create_app(),
        base_url="https://testserver",
        follow_redirects=False,
    )
    start = client.get(
        "/auth/apple",
        params={"invite": invite_token, "terms": "1"},
    )
    assert start.status_code == 303
    parsed = urlparse(start.headers["location"])
    params = parse_qs(parsed.query)
    state = params["state"][0]
    nonce = params["nonce"][0]

    callback = client.post(
        "/auth/apple/callback",
        data={
            "state": state,
            "code": "apple-code",
            "user": json.dumps({"name": {"firstName": "Apple", "lastName": "User"}}),
        },
    )
    assert callback.status_code == 303
    assert callback.headers["location"] == "/"
    assert seen == {
        "code": "apple-code",
        "redirect_uri": "https://testserver/auth/apple/callback",
        "nonce": nonce,
    }
    user = admin_conn.execute(
        "SELECT id, name, terms_accepted_at FROM users WHERE email = %s",
        ("apple-user@example.com",),
    ).fetchone()
    assert user is not None
    assert user["name"] == "Apple User"
    assert user["terms_accepted_at"] is not None
    identity = admin_conn.execute(
        "SELECT 1 FROM identities WHERE issuer = %s AND subject = %s",
        (apple_auth.APPLE_ISSUER, "apple-subject-1"),
    ).fetchone()
    assert identity is not None
    assert client.get("/auth/me").status_code == 200


def test_apple_login_links_existing_user_by_verified_email(app_conn, admin_conn) -> None:
    invite_token = auth.create_invite(
        admin_conn,
        email="same-person@example.com",
        kind="new_household",
    )
    first = auth.complete_sign_in(
        app_conn,
        issuer=ISSUER,
        subject="google-subject-1",
        email="same-person@example.com",
        email_verified=True,
        name="Same Person",
        invite_token=invite_token,
    )
    assert first.status == "ok" and first.user_id

    second = auth.complete_sign_in(
        app_conn,
        issuer=apple_auth.APPLE_ISSUER,
        subject="apple-subject-1",
        email="same-person@example.com",
        email_verified=True,
        name="Same Person",
    )
    assert second.status == "ok"
    assert second.user_id == first.user_id
    assert second.household_id == first.household_id
    identities = admin_conn.execute(
        "SELECT issuer FROM identities WHERE user_id = %s ORDER BY issuer",
        (first.user_id,),
    ).fetchall()
    assert [row["issuer"] for row in identities] == [
        ISSUER,
        apple_auth.APPLE_ISSUER,
    ]
