"""Sign in with Apple helpers for the server-side OAuth flow."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx
import jwt
from jwt import PyJWKClient

APPLE_ISSUER = "https://appleid.apple.com"
APPLE_AUTHORIZE_URL = "https://appleid.apple.com/auth/authorize"
APPLE_TOKEN_URL = "https://appleid.apple.com/auth/token"
APPLE_KEYS_URL = "https://appleid.apple.com/auth/keys"


class AppleAuthError(RuntimeError):
    """Raised when Apple sign-in configuration or token verification fails."""


@dataclass(frozen=True, slots=True)
class AppleConfig:
    """Apple Developer Sign in with Apple configuration."""

    client_id: str
    team_id: str
    key_id: str
    private_key: str

    @classmethod
    def from_env(cls) -> AppleConfig | None:
        client_id = (os.environ.get("APPLE_CLIENT_ID") or "").strip()
        team_id = (os.environ.get("APPLE_TEAM_ID") or "").strip()
        key_id = (os.environ.get("APPLE_KEY_ID") or "").strip()
        private_key = os.environ.get("APPLE_PRIVATE_KEY") or ""
        key_path = (os.environ.get("APPLE_PRIVATE_KEY_PATH") or "").strip()
        if not private_key and key_path:
            try:
                private_key = Path(key_path).read_text(encoding="utf-8")
            except OSError:
                private_key = ""
        private_key = private_key.replace("\\n", "\n").strip()
        if not all((client_id, team_id, key_id, private_key)):
            return None
        return cls(
            client_id=client_id,
            team_id=team_id,
            key_id=key_id,
            private_key=private_key,
        )


def build_client_secret(
    config: AppleConfig,
    *,
    now: int | None = None,
    ttl_days: int = 30,
) -> str:
    """Create the short-lived ES256 client secret JWT Apple requires."""
    issued_at = int(now if now is not None else time.time())
    expires_at = issued_at + min(ttl_days * 86400, 15_552_000)
    try:
        return jwt.encode(
            {
                "iss": config.team_id,
                "iat": issued_at,
                "exp": expires_at,
                "aud": APPLE_ISSUER,
                "sub": config.client_id,
            },
            config.private_key,
            algorithm="ES256",
            headers={"kid": config.key_id},
        )
    except Exception as exc:
        raise AppleAuthError("Could not create Apple client secret") from exc


def authorization_url(
    config: AppleConfig,
    *,
    redirect_uri: str,
    state: str,
    nonce: str,
) -> str:
    """Build Apple's authorization URL for the web redirect flow."""
    params = {
        "client_id": config.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code id_token",
        "scope": "name email",
        "response_mode": "form_post",
        "state": state,
        "nonce": nonce,
    }
    return f"{APPLE_AUTHORIZE_URL}?{urlencode(params, quote_via=quote)}"


def exchange_code(
    config: AppleConfig,
    *,
    code: str,
    redirect_uri: str,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Exchange an Apple authorization code for tokens."""
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=20.0)
    try:
        response = client.post(
            APPLE_TOKEN_URL,
            data={
                "client_id": config.client_id,
                "client_secret": build_client_secret(config),
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        raise AppleAuthError("Apple token exchange failed") from exc
    finally:
        if owns_client:
            client.close()
    if not isinstance(payload, dict) or not payload.get("id_token"):
        raise AppleAuthError("Apple token response did not include an id_token")
    return payload


def verify_id_token(
    config: AppleConfig,
    id_token: str,
    *,
    nonce: str | None = None,
    jwks_client: PyJWKClient | None = None,
) -> dict[str, Any]:
    """Verify an Apple id_token signature, issuer, audience, and nonce."""
    try:
        key_client = jwks_client or PyJWKClient(APPLE_KEYS_URL)
        signing_key = key_client.get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=["RS256"],
            audience=config.client_id,
            issuer=APPLE_ISSUER,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except Exception as exc:
        raise AppleAuthError("Apple identity token verification failed") from exc
    if nonce is not None and claims.get("nonce") != nonce:
        raise AppleAuthError("Apple identity token nonce mismatch")
    return claims


def parse_user_name(user_field: str | None) -> str | None:
    """Extract the name Apple sends only on the first authorization."""
    if not user_field:
        return None
    try:
        data = json.loads(user_field)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    name = data.get("name")
    if not isinstance(name, dict):
        return None
    parts = [name.get("firstName"), name.get("lastName")]
    cleaned = " ".join(str(part).strip() for part in parts if part and str(part).strip())
    return cleaned or None
