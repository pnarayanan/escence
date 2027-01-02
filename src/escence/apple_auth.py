"""Sign in with Apple helpers for the server-side OAuth flow."""

from __future__ import annotations

import hashlib
import hmac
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
APPLE_IOS_BUNDLE_ID = "app.escence.ios"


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


def allowed_native_audiences() -> list[str]:
    """Audiences accepted for native iOS Apple identity tokens.

    Native tokens use the app bundle ID; APPLE_CLIENT_ID (the web Services ID)
    is also accepted so a Services-ID token can be used by other native clients.
    """
    candidates: list[str] = []
    ios_client = (os.environ.get("APPLE_IOS_CLIENT_ID") or APPLE_IOS_BUNDLE_ID).strip()
    if ios_client:
        candidates.append(ios_client)
    web_client = (os.environ.get("APPLE_CLIENT_ID") or "").strip()
    if web_client:
        candidates.append(web_client)
    return list(dict.fromkeys(candidates))


def hash_nonce(raw_nonce: str) -> str:
    """Return the lowercase SHA-256 hex digest Apple places in the token nonce."""
    return hashlib.sha256(raw_nonce.encode("utf-8")).hexdigest()


def verify_native_id_token(
    id_token: str,
    *,
    nonce: str | None,
    allowed_audiences: list[str] | None = None,
    jwks_client: PyJWKClient | None = None,
) -> dict[str, Any]:
    """Verify a native Sign in with Apple identity token.

    The iOS app sends the raw nonce; Apple receives its SHA-256 hex digest and
    returns that digest in the identity token's ``nonce`` claim.
    """
    audiences = (
        list(allowed_audiences) if allowed_audiences is not None else allowed_native_audiences()
    )
    if not audiences:
        raise AppleAuthError("Apple sign-in is not configured")
    if not nonce:
        raise AppleAuthError("A sign-in nonce is required")
    try:
        key_client = jwks_client or PyJWKClient(APPLE_KEYS_URL)
        signing_key = key_client.get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=["RS256"],
            audience=audiences,
            issuer=APPLE_ISSUER,
            options={"require": ["exp", "iss", "aud", "sub", "nonce"]},
        )
    except Exception as exc:
        raise AppleAuthError("Apple identity token verification failed") from exc
    actual_nonce = claims.get("nonce")
    expected_nonce = hash_nonce(nonce)
    if not isinstance(actual_nonce, str) or not hmac.compare_digest(actual_nonce, expected_nonce):
        raise AppleAuthError("Apple identity token nonce mismatch")
    if not claims.get("sub"):
        raise AppleAuthError("Apple token subject is missing")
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
