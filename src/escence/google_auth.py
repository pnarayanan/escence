"""Google ID-token verification for native app sign-in."""

from __future__ import annotations

import os
from typing import Any

import jwt
from jwt import PyJWKClient

from escence.auth import GOOGLE_ISSUERS

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"


class GoogleAuthError(RuntimeError):
    """Raised when a Google ID token cannot be accepted."""


def allowed_google_client_ids() -> list[str]:
    """Return all configured Google OAuth client IDs accepted as audiences."""
    candidates: list[str] = []
    raw = os.environ.get("GOOGLE_ALLOWED_CLIENT_IDS") or ""
    candidates.extend(part.strip() for part in raw.split(",") if part.strip())
    for env_name in ("GOOGLE_CLIENT_ID", "GOOGLE_IOS_CLIENT_ID"):
        value = (os.environ.get(env_name) or "").strip()
        if value:
            candidates.append(value)
    # Preserve order while removing duplicates.
    return list(dict.fromkeys(candidates))


def verify_google_id_token(
    id_token: str,
    *,
    nonce: str | None,
    allowed_client_ids: list[str] | None = None,
    jwks_client: PyJWKClient | None = None,
) -> dict[str, Any]:
    """Verify Google ID token signature, issuer, expiry, audience, and nonce."""
    audiences = (
        list(allowed_client_ids) if allowed_client_ids is not None else allowed_google_client_ids()
    )
    if not audiences:
        raise GoogleAuthError("Google sign-in is not configured")
    if not nonce:
        raise GoogleAuthError("A sign-in nonce is required")
    try:
        key_client = jwks_client or PyJWKClient(GOOGLE_JWKS_URL)
        signing_key = key_client.get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=["RS256"],
            audience=audiences,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except Exception as exc:
        raise GoogleAuthError("Google ID token verification failed") from exc
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise GoogleAuthError("Unexpected Google token issuer")
    if claims.get("nonce") != nonce:
        raise GoogleAuthError("Google ID token nonce mismatch")
    if not claims.get("sub"):
        raise GoogleAuthError("Google token subject is missing")
    return claims
