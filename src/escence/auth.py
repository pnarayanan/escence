"""OIDC sign-in, server-side sessions, and invite handling."""

import hashlib
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

import psycopg

from escence import db
from escence.context import RequestContext
from escence.schemas import StorageKind, StorageLocation

SESSION_COOKIE_NAME = "__Host-esc_session"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
APPLE_ISSUER = "https://appleid.apple.com"
ALLOWED_SIGN_IN_ISSUERS = GOOGLE_ISSUERS | {APPLE_ISSUER}
DEFAULT_SESSION_TTL_DAYS = 30
DEFAULT_INVITE_TTL_DAYS = 7


class AuthError(ValueError):
    """Raised when an OIDC identity or invite cannot be accepted."""


@dataclass(slots=True)
class AuthResult:
    """Outcome of completing an OIDC callback."""

    status: Literal["ok", "invite_required", "invalid_invite"]
    reason: str | None = None
    session_token: str | None = None
    user_id: str | None = None
    household_id: str | None = None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_token() -> str:
    return secrets.token_urlsafe(32)


def _validate_invite_email(invite_email: str, email: str | None) -> bool:
    return email is not None and invite_email.lower() == email.strip().lower()


def validate_oidc_claims(
    claims: dict,
    *,
    expected_client_id: str | None = None,
    now: datetime | None = None,
) -> None:
    """Verify the OIDC claims we rely on after Authlib's token validation."""
    issuer = claims.get("iss")
    if issuer not in GOOGLE_ISSUERS:
        raise AuthError("Unexpected OIDC issuer")
    if not claims.get("sub"):
        raise AuthError("OIDC subject is missing")

    audience = claims.get("aud")
    if expected_client_id and audience:
        if isinstance(audience, list):
            valid_audience = expected_client_id in audience
        else:
            valid_audience = audience == expected_client_id
        if not valid_audience:
            raise AuthError("Unexpected OIDC audience")

    expires_at = claims.get("exp")
    if expires_at is not None:
        current_timestamp = (now or datetime.now(UTC)).timestamp()
        if float(expires_at) <= current_timestamp:
            raise AuthError("OIDC token is expired")


def create_session(
    conn: psycopg.Connection,
    user_id: str,
    *,
    ttl_days: int | None = None,
) -> str:
    """Create a random session token and store only its hash."""
    token = _new_token()
    days = ttl_days or int(
        os.environ.get("ESCENCE_SESSION_TTL_DAYS", str(DEFAULT_SESSION_TTL_DAYS))
    )
    expires_at = datetime.now(UTC) + timedelta(days=days)
    conn.execute(
        """
        INSERT INTO sessions (token_hash, user_id, expires_at)
        VALUES (%s, %s, %s)
        """,
        (_hash_token(token), user_id, expires_at),
    )
    return token


def get_session_user_id(
    conn: psycopg.Connection,
    raw_token: str | None,
) -> str | None:
    """Resolve a raw session cookie to a verified user ID, regardless of membership."""
    if not raw_token:
        return None
    row = conn.execute(
        """
        SELECT user_id
        FROM sessions
        WHERE token_hash = %s
          AND revoked_at IS NULL
          AND expires_at > now()
        """,
        (_hash_token(raw_token),),
    ).fetchone()
    return str(row["user_id"]) if row is not None else None


def get_session_context(
    conn: psycopg.Connection,
    raw_token: str | None,
) -> RequestContext | None:
    """Resolve a raw session cookie to a verified user and household context."""
    user_id = get_session_user_id(conn, raw_token)
    if user_id is None:
        return None
    with conn.transaction():
        conn.execute(
            "SELECT set_config('app.user_id', %s, true)",
            (user_id,),
        )
        conn.execute("SELECT set_config('app.household_id', '', true)")
        membership = conn.execute(
            """
            SELECT m.household_id, m.role, h.timezone, h.name
            FROM memberships m
            JOIN households h ON h.id = m.household_id
            WHERE m.user_id = %s
            ORDER BY m.created_at ASC, m.household_id ASC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
    if membership is None:
        return None
    return RequestContext(
        household_id=str(membership["household_id"]),
        user_id=user_id,
        role=membership["role"],
        timezone=str(membership["timezone"] or "UTC"),
        household_name=str(membership["name"] or "Household"),
    )


def revoke_session(conn: psycopg.Connection, raw_token: str | None) -> None:
    """Revoke a session if it exists."""
    if not raw_token:
        return
    conn.execute(
        """
        UPDATE sessions
        SET revoked_at = now()
        WHERE token_hash = %s AND revoked_at IS NULL
        """,
        (_hash_token(raw_token),),
    )


def create_invite(
    conn: psycopg.Connection,
    *,
    email: str,
    kind: str,
    household_id: str | None = None,
    ttl_days: int = DEFAULT_INVITE_TTL_DAYS,
) -> str:
    """Create a single-use invite (or reusable App Review invite) and return its token."""
    if kind not in {"new_household", "join_household", "review"}:
        raise ValueError("kind must be 'new_household', 'join_household', or 'review'")
    if kind == "join_household" and household_id is None:
        raise ValueError("join_household invites require household_id")
    if kind in {"new_household", "review"} and household_id is not None:
        raise ValueError(f"{kind} invites must not have household_id")

    token = _new_token()
    expires_at = datetime.now(UTC) + timedelta(days=ttl_days)
    conn.execute(
        """
        INSERT INTO invites (token_hash, email, kind, household_id, expires_at)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (
            _hash_token(token),
            email.strip().lower(),
            kind,
            household_id,
            expires_at,
        ),
    )
    return token


def _find_valid_invite(
    conn: psycopg.Connection,
    raw_token: str,
) -> dict | None:
    return conn.execute(
        """
        SELECT id, email, kind, household_id
        FROM invites
        WHERE token_hash = %s
          AND used_at IS NULL
          AND expires_at > now()
        """,
        (_hash_token(raw_token),),
    ).fetchone()


def _find_membership(
    conn: psycopg.Connection,
    user_id: str,
) -> dict | None:
    conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
    conn.execute("SELECT set_config('app.household_id', '', true)")
    return conn.execute(
        """
        SELECT household_id, role
        FROM memberships
        WHERE user_id = %s
        ORDER BY created_at ASC, household_id ASC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def _create_household_for_user(
    conn: psycopg.Connection,
    *,
    user_id: str,
    household_name: str,
) -> str:
    household_id = str(uuid4())
    conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
    conn.execute(
        "SELECT set_config('app.household_id', %s, true)",
        (household_id,),
    )
    conn.execute(
        "INSERT INTO households (id, name) VALUES (%s, %s)",
        (household_id, household_name),
    )
    for location in StorageLocation:
        conn.execute(
            "INSERT INTO locations (household_id, name, kind) VALUES (%s, %s, %s)",
            (household_id, location.value, StorageKind(location.value).value),
        )
    conn.execute(
        """
        INSERT INTO memberships (household_id, user_id, role)
        VALUES (%s, %s, 'owner')
        """,
        (household_id, user_id),
    )
    return household_id


def complete_sign_in(
    conn: psycopg.Connection,
    *,
    issuer: str,
    subject: str,
    email: str | None,
    email_verified: bool,
    name: str | None,
    invite_token: str | None = None,
    terms_accepted: bool = False,
) -> AuthResult:
    """Sign in an existing member or claim a valid invite in one transaction."""
    if issuer not in ALLOWED_SIGN_IN_ISSUERS or not subject:
        raise AuthError("Invalid OIDC identity")
    normalized_email = email.strip().lower() if email else None

    with conn.transaction():
        identity = conn.execute(
            """
            SELECT user_id
            FROM identities
            WHERE issuer = %s AND subject = %s
            """,
            (issuer, subject),
        ).fetchone()
        user_id = str(identity["user_id"]) if identity else None

        invite = None
        if invite_token:
            invite = _find_valid_invite(conn, invite_token)
            if invite is None:
                return AuthResult(status="invalid_invite", reason="invite_not_found")
            if invite["kind"] != "review" or user_id is None:
                if not email_verified:
                    return AuthResult(status="invalid_invite", reason="email_unverified")
                if invite["kind"] != "review" and not _validate_invite_email(
                    invite["email"], normalized_email
                ):
                    return AuthResult(status="invalid_invite", reason="email_mismatch")

        if user_id is None and email_verified and normalized_email:
            existing = db.find_user_id_by_email(conn, normalized_email)
            if existing is not None:
                user_id = existing
                conn.execute(
                    """
                    INSERT INTO identities (user_id, issuer, subject)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (issuer, subject) DO NOTHING
                    """,
                    (user_id, issuer, subject),
                )

        if user_id is None:
            if invite is None:
                return AuthResult(status="invite_required", reason="no_invite")
            if not normalized_email:
                return AuthResult(status="invalid_invite", reason="email_missing")
            user_id = str(uuid4())
            conn.execute(
                "SELECT set_config('app.user_id', %s, true)",
                (user_id,),
            )
            conn.execute("SELECT set_config('app.household_id', '', true)")
            conn.execute(
                "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
                (user_id, normalized_email, name),
            )
            conn.execute(
                """
                INSERT INTO identities (user_id, issuer, subject)
                VALUES (%s, %s, %s)
                """,
                (user_id, issuer, subject),
            )
        elif invite is None:
            membership = _find_membership(conn, user_id)
            if membership is None:
                token = create_session(conn, user_id)
                return AuthResult(
                    status="invite_required",
                    reason="no_membership",
                    session_token=token,
                    user_id=user_id,
                )
            token = create_session(conn, user_id)
            return AuthResult(
                status="ok",
                session_token=token,
                user_id=user_id,
                household_id=str(membership["household_id"]),
            )

        if invite is not None:
            existing_membership = (
                _find_membership(conn, user_id) if invite["kind"] == "review" else None
            )
            if existing_membership is not None:
                household_id = str(existing_membership["household_id"])
            elif invite["kind"] in {"new_household", "review"}:
                if name and name.strip():
                    first_name = name.strip().split()[0]
                    household_name = f"{first_name}'s household"
                else:
                    household_name = "Household"
                household_id = _create_household_for_user(
                    conn,
                    user_id=user_id,
                    household_name=household_name,
                )
            else:
                household_id = str(invite["household_id"])
                conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
                conn.execute(
                    "SELECT set_config('app.household_id', %s, true)",
                    (household_id,),
                )
                conn.execute(
                    """
                    INSERT INTO memberships (household_id, user_id, role)
                    VALUES (%s, %s, 'member')
                    ON CONFLICT (household_id, user_id) DO NOTHING
                    """,
                    (household_id, user_id),
                )
            if invite["kind"] != "review":
                conn.execute(
                    "UPDATE invites SET used_at = now() WHERE id = %s AND used_at IS NULL",
                    (invite["id"],),
                )
            if terms_accepted:
                conn.execute(
                    """
                    UPDATE users
                    SET terms_accepted_at = COALESCE(terms_accepted_at, now())
                    WHERE id = %s
                    """,
                    (user_id,),
                )
        else:
            # New users cannot reach this branch; existing members handled above.
            raise AuthError("Invalid sign-in state")

        token = create_session(conn, user_id)
        return AuthResult(
            status="ok",
            session_token=token,
            user_id=user_id,
            household_id=household_id,
        )
