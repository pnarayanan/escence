"""FastAPI endpoints backed by the shared Escence service layer."""

import logging
import mimetypes
import os
import secrets
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from uuid import uuid4

from authlib.integrations.starlette_client import OAuth
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from escence import __version__, apple_auth, auth, db, google_auth, service, storage
from escence.adapters.registry import resolve_tier_config
from escence.api.models import (
    CurrentContextResponse,
    HouseholdNameRequest,
    HouseholdNameResponse,
    HouseholdTimezoneRequest,
    HouseholdTimezoneResponse,
    InviteRequest,
    InviteResponse,
    LocationCreateRequest,
    LocationResponse,
    NativeAppleAuthRequest,
    NativeAuthResponse,
    NativeGoogleAuthRequest,
    ResolveRequest,
    ScanDetailResponse,
    ScanResponse,
    ScanSummary,
    ScanUploadResponse,
    ShoppingItemCreateRequest,
    ShoppingItemUpdateRequest,
)
from escence.config import load_config, load_dotenv
from escence.context import RequestContext
from escence.schemas import (
    Digest,
    InventoryItem,
    ItemStatus,
    MealIdea,
    MealPreferences,
    MealType,
    ScanRecord,
    ScanStatus,
    ScanTier,
    ShoppingListItem,
    StorageLocation,
    UsageLog,
)

logger = logging.getLogger(__name__)

_ALLOWED_VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm"}
_UPLOAD_CHUNK_SIZE = 1024 * 1024
_STATIC_DIR = Path(__file__).resolve().parent / "static"


def _is_production() -> bool:
    return os.environ.get("ESCENCE_ENV", "development").lower() == "production"


def _request_origin(request: Request) -> str:
    configured = os.environ.get("ESCENCE_APP_ORIGIN")
    if configured:
        return configured.rstrip("/")
    return str(request.base_url).rstrip("/")


def _api_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        return token or None
    return None


def _session_or_bearer_token(request: Request) -> str | None:
    return _bearer_token(request) or request.cookies.get(auth.SESSION_COOKIE_NAME)


def _session_cookie_max_age() -> int:
    return (
        int(os.environ.get("ESCENCE_SESSION_TTL_DAYS", str(auth.DEFAULT_SESSION_TTL_DAYS))) * 86400
    )


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        auth.SESSION_COOKIE_NAME,
        token,
        max_age=_session_cookie_max_age(),
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )


def _complete_native_sign_in(
    *,
    issuer: str,
    subject: str,
    email: str | None,
    email_verified: bool,
    name: str | None,
    invite_token: str | None,
    terms_accepted: bool,
) -> NativeAuthResponse:
    """Finish a verified native sign-in and issue an Escence bearer session."""
    cfg = load_config()
    conn = db.connect()
    try:
        result = auth.complete_sign_in(
            conn,
            issuer=issuer,
            subject=subject,
            email=email,
            email_verified=email_verified,
            name=name,
            invite_token=invite_token,
            terms_accepted=terms_accepted,
        )
    finally:
        conn.close()
    if result.status != "ok" or result.session_token is None or result.household_id is None:
        if result.status == "invite_required":
            raise _api_error(
                403,
                "invite_required",
                "Escence is invite-only; an invite is required",
            )
        raise _api_error(403, "invalid_invite", "That invite is not valid")
    conn = db.connect()
    try:
        context = auth.get_session_context(conn, result.session_token)
    finally:
        conn.close()
    if context is None:
        raise _api_error(401, "not_authenticated", "Sign in required")
    ttl_days = int(
        os.environ.get(
            "ESCENCE_SESSION_TTL_DAYS",
            str(auth.DEFAULT_SESSION_TTL_DAYS),
        )
    )
    return NativeAuthResponse(
        token=result.session_token,
        user_id=context.user_id,
        household_id=context.household_id,
        household_name=context.household_name,
        role=context.role,
        timezone=context.timezone,
        scan_mode="queue" if cfg.storage.backend == "r2" else "sync",
        expires_in_days=ttl_days,
    )


def _build_oauth_client():
    client_id = os.environ.get("GOOGLE_CLIENT_ID")
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        return None
    oauth = OAuth()
    oauth.register(
        name="google",
        client_id=client_id,
        client_secret=client_secret,
        server_metadata_url=os.environ.get(
            "GOOGLE_OIDC_METADATA_URL",
            "https://accounts.google.com/.well-known/openid-configuration",
        ),
        client_kwargs={"scope": "openid email profile"},
    )
    return oauth.create_client("google")


def get_current_context(request: Request) -> RequestContext:
    """Resolve a cookie or bearer session into a household/user context."""
    raw_token = _session_or_bearer_token(request)
    if not raw_token:
        raise _api_error(401, "not_authenticated", "Sign in required")
    conn = db.connect()
    try:
        context = auth.get_session_context(conn, raw_token)
    finally:
        conn.close()
    if context is None:
        raise _api_error(401, "not_authenticated", "Sign in required")
    return context


def get_authenticated_user(request: Request) -> str:
    """Resolve a valid cookie/bearer session to a user ID even without a household."""
    raw_token = _session_or_bearer_token(request)
    if not raw_token:
        raise _api_error(401, "not_authenticated", "Sign in required")
    conn = db.connect()
    try:
        user_id = auth.get_session_user_id(conn, raw_token)
    finally:
        conn.close()
    if user_id is None:
        raise _api_error(401, "not_authenticated", "Sign in required")
    return user_id


def _scan_summary(scan: ScanRecord) -> ScanSummary:
    return ScanSummary(
        scan_id=scan.scan_id,
        status=scan.status,
        tier=scan.tier,
        location=scan.location,
        video_name=Path(scan.video_path).name if scan.video_path else None,
        video_available=bool(scan.video_path) and scan.video_deleted_at is None,
        transcript=scan.transcript,
        warnings=list(scan.warnings),
        error_code="scan_failed" if scan.status is ScanStatus.FAILED else None,
        created_at=scan.created_at,
        updated_at=scan.updated_at,
    )


def _scan_detail(
    scan: ScanRecord,
    object_storage: storage.ObjectStorage | None = None,
) -> ScanDetailResponse:
    detail = ScanDetailResponse(**_scan_summary(scan).model_dump())
    if scan.status is not ScanStatus.COMPLETED or object_storage is None:
        return detail
    try:
        artifact = service.load_scan_artifact(scan, object_storage)
    except storage.StorageError:
        logger.exception("Could not load scan artifact for %s", scan.scan_id)
        return detail
    if artifact is None:
        return detail
    return detail.model_copy(
        update={
            "observations": artifact.result.observations,
            "warnings": list(scan.warnings or artifact.result.warnings),
        }
    )


def _storage_for(cfg) -> storage.ObjectStorage:
    try:
        return storage.get_storage(cfg)
    except storage.StorageError as exc:
        logger.warning("Scan storage unavailable: %s", exc)
        raise _api_error(
            503,
            "storage_unavailable",
            "Scan storage is not configured",
        ) from None


async def _save_upload(
    video: UploadFile,
    uploads_dir: Path,
    max_bytes: int,
) -> Path:
    original_name = Path(video.filename or "upload.mp4").name
    suffix = Path(original_name).suffix.lower()
    if suffix not in _ALLOWED_VIDEO_SUFFIXES:
        raise _api_error(
            415,
            "unsupported_video_type",
            f"Unsupported video type '{suffix or 'unknown'}'",
        )
    content_type = (video.content_type or "").lower()
    if not content_type.startswith("video/"):
        raise _api_error(415, "unsupported_video_type", "Expected a video upload")

    stem = "".join(
        char if char.isalnum() or char in "._-" else "_" for char in Path(original_name).stem
    )
    filename = f"{uuid4().hex[:12]}_{stem or 'upload'}{suffix}"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    destination = uploads_dir / filename
    total_bytes = 0
    try:
        with destination.open("wb") as handle:
            while chunk := await video.read(_UPLOAD_CHUNK_SIZE):
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise _api_error(
                        413,
                        "upload_too_large",
                        "Video exceeds the maximum upload size",
                    )
                handle.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await video.close()
    return destination


def create_app() -> FastAPI:
    """Create the FastAPI app with local API and web UI routes."""
    docs_enabled = not _is_production()
    app = FastAPI(
        title="Escence API",
        version=__version__,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )

    session_secret = os.environ.get("ESCENCE_SESSION_SECRET")
    if not session_secret:
        if _is_production():
            raise RuntimeError("ESCENCE_SESSION_SECRET is required in production")
        session_secret = "dev-insecure-oauth-state-secret"
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        session_cookie="esc_oauth_state",
        max_age=600,
        # Apple posts its form_post callback cross-site, so production needs
        # SameSite=None (with Secure) for the short-lived OAuth state cookie.
        same_site="none" if _is_production() else "lax",
        https_only=_is_production(),
    )
    app.state.oauth_client = _build_oauth_client()
    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")

    @app.middleware("http")
    async def csrf_origin_check(request: Request, call_next):
        bearer = _bearer_token(request)
        has_session_cookie = auth.SESSION_COOKIE_NAME in request.cookies
        skip_origin_check = request.url.path in {
            "/auth/apple/callback",
            "/auth/native/google",
            "/auth/native/apple",
        } or (bearer is not None and not has_session_cookie)
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not skip_origin_check:
            origin = request.headers.get("origin")
            allowed_origins = {
                _request_origin(request),
                f"{request.url.scheme}://{request.headers.get('host', '')}",
            }
            if not origin or origin.rstrip("/") not in {
                candidate.rstrip("/") for candidate in allowed_origins
            }:
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": {
                            "code": "csrf_failed",
                            "message": "Origin check failed",
                        }
                    },
                )
        return await call_next(request)

    @app.get("/", include_in_schema=False)
    def index(request: Request) -> FileResponse:
        host = request.headers.get("host", "").split(":")[0].lower()
        if host in {"escence.app", "www.escence.app"}:
            return FileResponse(_STATIC_DIR / "landing.html")
        return FileResponse(_STATIC_DIR / "index.html")

    @app.get("/auth/needs-invite", include_in_schema=False)
    def needs_invite() -> FileResponse:
        return FileResponse(_STATIC_DIR / "needs_invite.html")

    @app.get("/privacy", include_in_schema=False)
    def privacy() -> FileResponse:
        return FileResponse(_STATIC_DIR / "privacy.html")

    @app.get("/terms", include_in_schema=False)
    def terms() -> FileResponse:
        return FileResponse(_STATIC_DIR / "terms.html")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        try:
            conn = db.connect()
            try:
                conn.execute("SELECT 1")
            finally:
                conn.close()
        except Exception:
            logger.exception("Readiness check failed")
            raise _api_error(503, "not_ready", "Database is unavailable") from None
        return {"status": "ok"}

    def _sign_in_redirect(result: auth.AuthResult) -> RedirectResponse:
        if result.status != "ok" or result.session_token is None:
            reason = result.reason or result.status
            response = RedirectResponse(
                f"/auth/needs-invite?reason={reason}",
                status_code=303,
            )
            if result.session_token is not None:
                _set_session_cookie(response, result.session_token)
            return response
        response = RedirectResponse("/", status_code=303)
        _set_session_cookie(response, result.session_token)
        return response

    async def _start_oauth(
        request: Request,
        *,
        invite: str | None,
        terms: bool,
    ) -> Response:
        if invite and not terms:
            return RedirectResponse(
                f"/auth/login?invite={quote(invite)}",
                status_code=303,
            )
        client = request.app.state.oauth_client
        if client is None:
            raise _api_error(503, "auth_not_configured", "Sign-in is not configured")
        if invite:
            request.session["invite_token"] = invite
        else:
            request.session.pop("invite_token", None)
        request.session["terms_accepted"] = bool(terms)
        redirect_uri = f"{_request_origin(request)}/auth/callback"
        return await client.authorize_redirect(
            request,
            redirect_uri,
            prompt="select_account",
        )

    @app.get("/auth/login", response_model=None)
    async def auth_login(
        request: Request,
        invite: Annotated[str | None, Query()] = None,
        terms: bool = False,
    ) -> Response:
        if invite:
            return FileResponse(_STATIC_DIR / "signup.html")
        return await _start_oauth(request, invite=None, terms=terms)

    @app.get("/auth/google", response_model=None)
    async def auth_google(
        request: Request,
        invite: Annotated[str | None, Query()] = None,
        terms: bool = False,
    ) -> Response:
        return await _start_oauth(request, invite=invite, terms=terms)

    @app.get("/auth/providers")
    def auth_providers() -> dict[str, bool]:
        return {
            "google": bool(
                os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET")
            ),
            "apple": apple_auth.AppleConfig.from_env() is not None,
        }

    @app.post("/auth/native/google", response_model=NativeAuthResponse)
    def auth_native_google(
        body: NativeGoogleAuthRequest,
    ) -> NativeAuthResponse:
        try:
            claims = google_auth.verify_google_id_token(
                body.id_token,
                nonce=body.nonce,
            )
        except google_auth.GoogleAuthError:
            logger.info("Rejected native Google ID token")
            raise _api_error(
                401,
                "invalid_google_token",
                "Google sign-in could not be verified",
            ) from None
        email = claims.get("email")
        email_verified_value = claims.get("email_verified")
        email_verified = email_verified_value is True or str(email_verified_value).lower() == "true"
        if not isinstance(email, str) or not email_verified:
            raise _api_error(
                403,
                "email_unverified",
                "A verified Google email is required",
            )
        if body.invite_token and not body.terms_accepted:
            raise _api_error(
                403,
                "terms_required",
                "Please agree to the Terms and Privacy Policy to continue",
            )
        raw_name = claims.get("name")
        name = raw_name if isinstance(raw_name, str) else None
        return _complete_native_sign_in(
            issuer=str(claims["iss"]),
            subject=str(claims["sub"]),
            email=email,
            email_verified=True,
            name=name,
            invite_token=body.invite_token,
            terms_accepted=body.terms_accepted,
        )

    @app.post("/auth/native/apple", response_model=NativeAuthResponse)
    def auth_native_apple(body: NativeAppleAuthRequest) -> NativeAuthResponse:
        try:
            claims = apple_auth.verify_native_id_token(
                body.identity_token,
                nonce=body.nonce,
            )
        except apple_auth.AppleAuthError:
            logger.info("Rejected native Apple identity token")
            raise _api_error(
                401,
                "invalid_apple_token",
                "Apple sign-in could not be verified",
            ) from None
        if body.invite_token and not body.terms_accepted:
            raise _api_error(
                403,
                "terms_required",
                "Please agree to the Terms and Privacy Policy to continue",
            )
        raw_email = claims.get("email")
        email = raw_email if isinstance(raw_email, str) and raw_email else None
        email_verified_value = claims.get("email_verified")
        email_verified = email_verified_value is True or str(email_verified_value).lower() == "true"
        return _complete_native_sign_in(
            issuer=apple_auth.APPLE_ISSUER,
            subject=str(claims["sub"]),
            email=email,
            email_verified=email_verified,
            name=body.name.strip() if body.name and body.name.strip() else None,
            invite_token=body.invite_token,
            terms_accepted=body.terms_accepted,
        )

    @app.get("/auth/apple", response_model=None)
    async def auth_apple(
        request: Request,
        invite: Annotated[str | None, Query()] = None,
        terms: bool = False,
    ) -> Response:
        config = apple_auth.AppleConfig.from_env()
        if config is None:
            raise _api_error(
                503,
                "auth_not_configured",
                "Sign in with Apple is not configured",
            )
        if invite and not terms:
            return RedirectResponse(
                f"/auth/login?invite={quote(invite)}",
                status_code=303,
            )
        if invite:
            request.session["invite_token"] = invite
        else:
            request.session.pop("invite_token", None)
        request.session["terms_accepted"] = bool(terms)
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        request.session["apple_state"] = state
        request.session["apple_nonce"] = nonce
        redirect_uri = f"{_request_origin(request)}/auth/apple/callback"
        return RedirectResponse(
            apple_auth.authorization_url(
                config,
                redirect_uri=redirect_uri,
                state=state,
                nonce=nonce,
            ),
            status_code=303,
        )

    @app.post("/auth/apple/callback", response_model=None)
    async def auth_apple_callback(request: Request) -> Response:
        config = apple_auth.AppleConfig.from_env()
        if config is None:
            raise _api_error(
                503,
                "auth_not_configured",
                "Sign in with Apple is not configured",
            )
        form = await request.form()
        state = form.get("state")
        expected_state = request.session.pop("apple_state", None)
        nonce = request.session.pop("apple_nonce", None)
        if not state or state != expected_state:
            raise _api_error(400, "auth_failed", "Sign-in failed. Please try again.")
        code = form.get("code")
        if not code:
            raise _api_error(400, "auth_failed", "Sign-in failed. Please try again.")
        redirect_uri = f"{_request_origin(request)}/auth/apple/callback"
        try:
            tokens = await run_in_threadpool(
                apple_auth.exchange_code,
                config,
                code=str(code),
                redirect_uri=redirect_uri,
            )
            claims = await run_in_threadpool(
                apple_auth.verify_id_token,
                config,
                tokens["id_token"],
                nonce=nonce,
            )
        except apple_auth.AppleAuthError:
            logger.exception("Apple sign-in failed")
            raise _api_error(400, "auth_failed", "Sign-in failed. Please try again.") from None
        email = claims.get("email")
        email_verified_value = claims.get("email_verified")
        email_verified = email_verified_value is True or str(email_verified_value).lower() == "true"
        invite_token = request.session.pop("invite_token", None)
        terms_accepted = bool(request.session.pop("terms_accepted", False))
        conn = db.connect()
        try:
            result = auth.complete_sign_in(
                conn,
                issuer=apple_auth.APPLE_ISSUER,
                subject=str(claims["sub"]),
                email=email if isinstance(email, str) else None,
                email_verified=email_verified,
                name=apple_auth.parse_user_name(form.get("user")),
                invite_token=invite_token,
                terms_accepted=terms_accepted,
            )
        finally:
            conn.close()
        return _sign_in_redirect(result)

    @app.get("/auth/callback", name="auth_callback")
    async def auth_callback(request: Request) -> RedirectResponse:
        client = request.app.state.oauth_client
        if client is None:
            raise _api_error(503, "auth_not_configured", "Sign-in is not configured")
        try:
            token = await client.authorize_access_token(request)
        except Exception:
            logger.exception("OIDC callback failed")
            raise _api_error(400, "auth_failed", "Sign-in failed. Please try again.") from None

        claims = token.get("userinfo") or {}
        try:
            auth.validate_oidc_claims(
                claims,
                expected_client_id=os.environ.get("GOOGLE_CLIENT_ID") or None,
            )
        except auth.AuthError:
            logger.warning("Rejected OIDC claims during sign-in")
            raise _api_error(400, "auth_failed", "Sign-in failed. Please try again.") from None

        invite_token = request.session.pop("invite_token", None)
        terms_accepted = bool(request.session.pop("terms_accepted", False))
        conn = db.connect()
        try:
            result = auth.complete_sign_in(
                conn,
                issuer=claims["iss"],
                subject=claims["sub"],
                email=claims.get("email"),
                email_verified=bool(claims.get("email_verified")),
                name=claims.get("name"),
                invite_token=invite_token,
                terms_accepted=terms_accepted,
            )
        finally:
            conn.close()

        return _sign_in_redirect(result)

    @app.get("/auth/session")
    def auth_session(request: Request) -> dict[str, bool]:
        raw_token = _session_or_bearer_token(request)
        if not raw_token:
            return {"authenticated": False}
        conn = db.connect()
        try:
            user_id = auth.get_session_user_id(conn, raw_token)
        finally:
            conn.close()
        return {"authenticated": user_id is not None}

    @app.delete("/auth/account", status_code=204)
    def delete_account(
        user_id: Annotated[str, Depends(get_authenticated_user)],
    ) -> Response:
        cfg = load_config()
        object_storage = None
        if cfg.storage.backend == "r2":
            object_storage = _storage_for(cfg)
        try:
            service.delete_account(
                user_id,
                storage=object_storage,
            )
        except storage.StorageError:
            logger.exception("Could not delete account artifacts")
            raise _api_error(
                503,
                "storage_unavailable",
                "Scan storage is unavailable",
            ) from None
        response = Response(status_code=204)
        response.delete_cookie(
            auth.SESSION_COOKIE_NAME,
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        return response

    @app.post("/auth/logout", response_model=None)
    def auth_logout(request: Request) -> Response:
        bearer = _bearer_token(request)
        has_cookie = auth.SESSION_COOKIE_NAME in request.cookies
        raw_token = bearer or request.cookies.get(auth.SESSION_COOKIE_NAME)
        if raw_token:
            conn = db.connect()
            try:
                auth.revoke_session(conn, raw_token)
            finally:
                conn.close()
        if bearer is not None and not has_cookie:
            return JSONResponse({"status": "ok"})
        response = RedirectResponse("/", status_code=303)
        response.delete_cookie(
            auth.SESSION_COOKIE_NAME,
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        return response

    @app.get("/auth/me", response_model=CurrentContextResponse)
    def auth_me(
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> CurrentContextResponse:
        cfg = load_config()
        return CurrentContextResponse(
            user_id=context.user_id,
            household_id=context.household_id,
            household_name=context.household_name,
            role=context.role,
            timezone=context.timezone,
            scan_mode="queue" if cfg.storage.backend == "r2" else "sync",
        )

    @app.post("/scans", response_model=ScanResponse | ScanUploadResponse)
    async def create_scan(
        context: Annotated[RequestContext, Depends(get_current_context)],
        location: Annotated[str, Form()],
        video: Annotated[UploadFile | None, File()] = None,
        tier: Annotated[str, Form()] = ScanTier.ROUTINE.value,
        provider: Annotated[str | None, Form()] = None,
        note: Annotated[str | None, Form()] = None,
        video_name: Annotated[str | None, Form()] = None,
        content_type: Annotated[str | None, Form()] = None,
    ) -> ScanResponse | ScanUploadResponse:
        try:
            scan_tier = ScanTier(tier)
        except ValueError:
            raise _api_error(422, "invalid_tier", f"Unsupported tier '{tier}'") from None
        if not service.location_exists(
            location,
            household_id=context.household_id,
        ):
            raise _api_error(
                422,
                "invalid_location",
                f"Unsupported location '{location}'",
            )
        scan_location = StorageLocation(location)

        cfg = load_config()
        if not cfg.api.scanning_enabled:
            raise _api_error(
                503,
                "scanning_disabled",
                "Scanning is currently disabled",
            )
        if scan_tier not in cfg.api.allowed_tiers:
            raise _api_error(403, "tier_not_allowed", "That scan tier is not allowed")
        provider_override = provider.strip() if provider else None
        resolved_provider = (
            provider_override
            or resolve_tier_config(
                cfg.tiers,
                cfg.fallbacks,
                scan_tier,
                None,
            ).provider
        )
        if resolved_provider not in cfg.api.allowed_providers:
            raise _api_error(
                403,
                "provider_not_allowed",
                "That provider is not allowed",
            )

        if cfg.storage.backend == "r2":
            if not video_name:
                raise _api_error(
                    422,
                    "video_metadata_required",
                    "video_name is required for queued scans",
                )
            suffix = Path(video_name).suffix.lower()
            if suffix not in _ALLOWED_VIDEO_SUFFIXES:
                raise _api_error(
                    415,
                    "unsupported_video_type",
                    f"Unsupported video type '{suffix or 'unknown'}'",
                )
            if content_type and not content_type.lower().startswith("video/"):
                raise _api_error(415, "unsupported_video_type", "Expected a video upload")
            resolved_content_type = storage.guess_video_content_type(video_name, content_type)
            object_storage = _storage_for(cfg)
            try:
                record, upload = await run_in_threadpool(
                    service.create_queued_scan,
                    household_id=context.household_id,
                    location=scan_location,
                    video_name=video_name,
                    content_type=resolved_content_type,
                    tier=scan_tier,
                    provider=provider_override,
                    note=note,
                    storage=object_storage,
                    upload_url_ttl_seconds=cfg.storage.upload_url_ttl_seconds,
                    daily_scan_limit=cfg.api.daily_scan_limit,
                    config=cfg,
                )
            except service.ActiveScanError:
                raise _api_error(
                    409,
                    "scan_in_progress",
                    "A scan is already in progress",
                ) from None
            except service.ScanQuotaExceededError:
                raise _api_error(
                    429,
                    "daily_scan_limit_reached",
                    "Daily scan limit reached",
                ) from None
            except service.GlobalScanBudgetError:
                raise _api_error(
                    429,
                    "scan_budget_exhausted",
                    "Scanning is temporarily paused",
                ) from None
            except storage.StorageError:
                logger.exception("Could not create queued scan upload")
                raise _api_error(
                    503,
                    "storage_unavailable",
                    "Scan storage is unavailable",
                ) from None
            return ScanUploadResponse(
                scan_id=record.scan_id,
                status=record.status,
                location=record.location,
                upload_url=upload.url,
                upload_method=upload.method,
                upload_headers=upload.headers,
                expires_in_seconds=upload.expires_in_seconds,
            )

        if video is None:
            raise _api_error(422, "video_required", "A video upload is required")
        upload_path = await _save_upload(
            video,
            cfg.storage.uploads_dir,
            cfg.api.max_upload_bytes,
        )

        try:
            outcome = await run_in_threadpool(
                service.run_scan,
                upload_path,
                household_id=context.household_id,
                location=scan_location,
                user_id=context.user_id,
                tier=scan_tier,
                provider=provider_override,
                note=note,
            )
        except service.GlobalScanBudgetError:
            raise _api_error(
                429,
                "scan_budget_exhausted",
                "Scanning is temporarily paused",
            ) from None
        except ValueError as exc:
            logger.info("Invalid scan request: %s", exc)
            raise _api_error(400, "invalid_scan_request", "Invalid scan request") from None
        except Exception:
            logger.exception("Scan failed")
            raise _api_error(502, "scan_failed", "Scan failed. Please try again.") from None

        return ScanResponse(
            scan_id=outcome.scan_id,
            status=outcome.scan.status,
            tier=outcome.scan.tier,
            location=outcome.scan.location,
            provider=outcome.usage.provider,
            model=outcome.usage.model,
            video_name=Path(outcome.scan.video_path).name if outcome.scan.video_path else None,
            latency_ms=outcome.usage.latency_ms,
            input_tokens=outcome.usage.input_tokens,
            output_tokens=outcome.usage.output_tokens,
            reasoning_tokens=outcome.usage.reasoning_tokens,
            transcript=outcome.result.transcript,
            warnings=list(outcome.result.warnings),
            observations=list(outcome.result.observations),
            items=list(outcome.items),
        )

    @app.get("/scans", response_model=list[ScanSummary])
    def list_scans(
        context: Annotated[RequestContext, Depends(get_current_context)],
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[ScanSummary]:
        scans = service.list_scans(limit=limit, household_id=context.household_id)
        return [_scan_summary(scan) for scan in scans]

    @app.get("/scans/{scan_id}", response_model=ScanDetailResponse)
    def get_scan_detail(
        scan_id: str,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> ScanDetailResponse:
        scan = service.get_scan(scan_id, household_id=context.household_id)
        if scan is None:
            raise _api_error(404, "scan_not_found", f"Scan '{scan_id}' not found")
        cfg = load_config()
        object_storage = None
        if cfg.storage.backend == "r2":
            try:
                object_storage = storage.get_storage(cfg)
            except storage.StorageError:
                logger.warning("Scan storage unavailable while reading scan status")
        return _scan_detail(scan, object_storage)

    @app.delete("/scans/{scan_id}", status_code=204)
    def delete_scan(
        scan_id: str,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> Response:
        cfg = load_config()
        object_storage = None
        if cfg.storage.backend == "r2":
            object_storage = _storage_for(cfg)
        try:
            deleted = service.delete_scan(
                scan_id,
                household_id=context.household_id,
                storage=object_storage,
            )
        except service.ActiveScanError:
            raise _api_error(
                409,
                "scan_in_progress",
                "An active scan cannot be deleted",
            ) from None
        except storage.StorageError:
            logger.exception("Could not delete scan artifacts")
            raise _api_error(
                503,
                "storage_unavailable",
                "Scan storage is unavailable",
            ) from None
        if not deleted:
            raise _api_error(404, "scan_not_found", f"Scan '{scan_id}' not found")
        return Response(status_code=204)

    @app.post("/scans/{scan_id}/complete", response_model=ScanDetailResponse, status_code=202)
    def complete_scan(
        scan_id: str,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> ScanDetailResponse:
        cfg = load_config()
        if cfg.storage.backend != "r2":
            raise _api_error(409, "queue_not_enabled", "Queued scans are not enabled")
        object_storage = _storage_for(cfg)
        try:
            scan = service.complete_queued_scan(
                scan_id,
                household_id=context.household_id,
                max_upload_bytes=cfg.api.max_upload_bytes,
                storage=object_storage,
            )
        except service.ScanUploadNotFoundError:
            raise _api_error(404, "upload_not_found", "Uploaded video not found") from None
        except service.InvalidUploadError as exc:
            raise _api_error(422, "invalid_upload", str(exc)) from None
        except storage.StorageError:
            logger.exception("Could not verify uploaded scan video")
            raise _api_error(
                503,
                "storage_unavailable",
                "Scan storage is unavailable",
            ) from None
        if scan is None:
            raise _api_error(404, "scan_not_found", f"Scan '{scan_id}' not found")
        if scan.status is ScanStatus.FAILED:
            raise _api_error(409, "scan_failed", "Scan failed. Please try again.")
        return _scan_detail(scan, object_storage)

    @app.get("/scans/{scan_id}/video", include_in_schema=False, response_model=None)
    def get_scan_video(
        scan_id: str,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> FileResponse | RedirectResponse:
        scan = service.get_scan(scan_id, household_id=context.household_id)
        if scan is None:
            raise _api_error(404, "scan_not_found", f"Scan '{scan_id}' not found")
        if scan.video_deleted_at is not None:
            raise _api_error(
                404,
                "video_expired",
                "This video has been removed by the retention policy",
            )
        cfg = load_config()
        if cfg.storage.backend == "r2":
            object_storage = _storage_for(cfg)
            try:
                url = object_storage.presign_get(
                    scan.video_path,
                    expires_in=cfg.storage.download_url_ttl_seconds,
                )
            except storage.StorageError:
                logger.exception("Could not create video download URL")
                raise _api_error(
                    503,
                    "storage_unavailable",
                    "Scan storage is unavailable",
                ) from None
            return RedirectResponse(url, status_code=302)
        video_path = Path(scan.video_path)
        if not video_path.is_file():
            raise _api_error(404, "video_not_found", "Uploaded video file not found")
        media_type = mimetypes.guess_type(video_path.name)[0] or "application/octet-stream"
        return FileResponse(video_path, media_type=media_type, filename=video_path.name)

    @app.get("/inventory", response_model=list[InventoryItem])
    def list_inventory(
        context: Annotated[RequestContext, Depends(get_current_context)],
        status: Annotated[str | None, Query()] = None,
    ) -> list[InventoryItem]:
        item_status: ItemStatus | None = None
        if status is not None:
            try:
                item_status = ItemStatus(status)
            except ValueError:
                raise _api_error(
                    422,
                    "invalid_status",
                    f"Unsupported status '{status}'",
                ) from None
        return service.list_inventory(
            item_status,
            household_id=context.household_id,
        )

    @app.get("/locations", response_model=list[LocationResponse])
    def list_locations(
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> list[LocationResponse]:
        return [
            LocationResponse(name=name, kind=kind)
            for name, kind in service.list_locations_with_kinds(household_id=context.household_id)
        ]

    @app.post("/locations", response_model=LocationResponse, status_code=201)
    def create_location(
        body: LocationCreateRequest,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> LocationResponse:
        try:
            name = service.create_location(
                body.name,
                household_id=context.household_id,
                kind=body.kind,
            )
        except service.LocationAlreadyExistsError:
            raise _api_error(
                409,
                "location_exists",
                "That location already exists",
            ) from None
        except ValueError as exc:
            raise _api_error(422, "invalid_location_name", str(exc)) from None
        return LocationResponse(name=name, kind=body.kind)

    @app.get("/digest", response_model=Digest)
    def get_digest(
        context: Annotated[RequestContext, Depends(get_current_context)],
        horizon_days: Annotated[int, Query(ge=0)] = 3,
    ) -> Digest:
        return service.build_digest(
            horizon_days=horizon_days,
            household_id=context.household_id,
        )

    @app.get("/shopping-list", response_model=list[ShoppingListItem])
    def list_shopping_list(
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> list[ShoppingListItem]:
        return service.list_shopping_items(household_id=context.household_id)

    @app.post("/shopping-list", response_model=ShoppingListItem, status_code=201)
    def add_shopping_list_item(
        body: ShoppingItemCreateRequest,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> ShoppingListItem:
        try:
            return service.add_shopping_item(
                body.name,
                household_id=context.household_id,
            )
        except ValueError as exc:
            raise _api_error(422, "invalid_shopping_item", str(exc)) from None

    @app.patch("/shopping-list/{item_id}", response_model=ShoppingListItem)
    def update_shopping_list_item(
        item_id: str,
        body: ShoppingItemUpdateRequest,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> ShoppingListItem:
        try:
            updated = service.update_shopping_item(
                item_id,
                body.status,
                household_id=context.household_id,
            )
        except ValueError as exc:
            raise _api_error(422, "invalid_shopping_status", str(exc)) from None
        if updated is None:
            raise _api_error(404, "shopping_item_not_found", "Shopping item not found")
        return updated

    @app.get("/meal-preferences", response_model=MealPreferences)
    def get_meal_preferences(
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> MealPreferences:
        return service.get_meal_preferences(household_id=context.household_id)

    @app.put("/meal-preferences", response_model=MealPreferences)
    def update_meal_preferences(
        body: MealPreferences,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> MealPreferences:
        return service.update_meal_preferences(
            body,
            household_id=context.household_id,
        )

    @app.get("/meal-ideas", response_model=list[MealIdea])
    def get_meal_ideas(
        context: Annotated[RequestContext, Depends(get_current_context)],
        meal: Annotated[MealType | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=6)] = 3,
    ) -> list[MealIdea]:
        return service.suggest_meal_ideas(
            household_id=context.household_id,
            meal=meal,
            limit=limit,
        )

    @app.post(
        "/meal-ideas/{recipe_id}/add-missing",
        response_model=list[ShoppingListItem],
    )
    def add_missing_recipe_ingredients(
        recipe_id: str,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> list[ShoppingListItem]:
        try:
            return service.add_missing_recipe_ingredients(
                recipe_id,
                household_id=context.household_id,
            )
        except service.MealRecipeNotFoundError:
            raise _api_error(404, "recipe_not_found", "Recipe not found") from None

    @app.post("/inventory/{item_id}/resolve", response_model=InventoryItem)
    def resolve_inventory_item(
        item_id: str,
        body: ResolveRequest,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> InventoryItem:
        try:
            return service.resolve_item(
                item_id,
                body.status,
                household_id=context.household_id,
                user_id=context.user_id,
                resolved_at=body.resolved_at,
            )
        except service.ItemNotFoundError:
            raise _api_error(404, "item_not_found", f"Item '{item_id}' not found") from None
        except ValueError as exc:
            raise _api_error(422, "invalid_resolution", str(exc)) from None

    @app.post("/inventory/{item_id}/confirm", response_model=InventoryItem)
    def confirm_inventory_item(
        item_id: str,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> InventoryItem:
        try:
            return service.confirm_item(
                item_id,
                household_id=context.household_id,
                user_id=context.user_id,
            )
        except service.ItemNotFoundError:
            raise _api_error(404, "item_not_found", f"Item '{item_id}' not found") from None
        except ValueError as exc:
            raise _api_error(409, "item_resolved", str(exc)) from None

    @app.get("/usage", response_model=list[UsageLog])
    def get_usage(
        context: Annotated[RequestContext, Depends(get_current_context)],
        scan_id: Annotated[str | None, Query()] = None,
    ) -> list[UsageLog]:
        return service.get_usage(
            scan_id=scan_id,
            household_id=context.household_id,
        )

    @app.patch(
        "/households/{household_id}/name",
        response_model=HouseholdNameResponse,
    )
    def update_household_name(
        household_id: str,
        body: HouseholdNameRequest,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> HouseholdNameResponse:
        if household_id != context.household_id:
            raise _api_error(404, "household_not_found", "Household not found")
        if context.role != "owner":
            raise _api_error(403, "forbidden", "Only household owners can rename the household")
        try:
            name = service.update_household_name(
                body.name,
                household_id=context.household_id,
            )
        except ValueError as exc:
            raise _api_error(422, "invalid_household_name", str(exc)) from None
        return HouseholdNameResponse(name=name)

    @app.patch(
        "/households/{household_id}/timezone",
        response_model=HouseholdTimezoneResponse,
    )
    def update_household_timezone(
        household_id: str,
        body: HouseholdTimezoneRequest,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> HouseholdTimezoneResponse:
        if household_id != context.household_id:
            raise _api_error(404, "household_not_found", "Household not found")
        if not body.auto and context.role != "owner":
            raise _api_error(403, "forbidden", "Only household owners can change timezone")
        try:
            timezone = service.update_household_timezone(
                body.timezone,
                household_id=context.household_id,
                auto=body.auto,
            )
        except ValueError as exc:
            raise _api_error(422, "invalid_timezone", str(exc)) from None
        return HouseholdTimezoneResponse(timezone=timezone)

    @app.delete("/households/{household_id}/data", status_code=204)
    def clear_household_kitchen(
        household_id: str,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> Response:
        if household_id != context.household_id:
            raise _api_error(404, "household_not_found", "Household not found")
        if context.role != "owner":
            raise _api_error(403, "forbidden", "Only household owners can clear the kitchen")
        cfg = load_config()
        object_storage = None
        if cfg.storage.backend == "r2":
            object_storage = _storage_for(cfg)
        try:
            service.clear_household_data(
                context.household_id,
                storage=object_storage,
            )
        except service.ActiveScanError:
            raise _api_error(
                409,
                "scan_in_progress",
                "Wait for the active scan to finish before clearing",
            ) from None
        except storage.StorageError:
            logger.exception("Could not clear household artifacts")
            raise _api_error(
                503,
                "storage_unavailable",
                "Scan storage is unavailable",
            ) from None
        return Response(status_code=204)

    @app.delete("/households/{household_id}", status_code=204)
    def delete_household(
        household_id: str,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> Response:
        if household_id != context.household_id:
            raise _api_error(404, "household_not_found", "Household not found")
        if context.role != "owner":
            raise _api_error(403, "forbidden", "Only household owners can delete a household")
        cfg = load_config()
        object_storage = None
        if cfg.storage.backend == "r2":
            object_storage = _storage_for(cfg)
        try:
            deleted = service.delete_household(
                context.household_id,
                storage=object_storage,
            )
        except storage.StorageError:
            logger.exception("Could not delete household artifacts")
            raise _api_error(
                503,
                "storage_unavailable",
                "Scan storage is unavailable",
            ) from None
        if not deleted:
            raise _api_error(404, "household_not_found", "Household not found")
        response = Response(status_code=204)
        response.delete_cookie(
            auth.SESSION_COOKIE_NAME,
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        return response

    @app.post("/households/{household_id}/invites", response_model=InviteResponse)
    def create_household_invite(
        household_id: str,
        body: InviteRequest,
        request: Request,
        context: Annotated[RequestContext, Depends(get_current_context)],
    ) -> InviteResponse:
        if household_id != context.household_id:
            raise _api_error(404, "household_not_found", "Household not found")
        if context.role != "owner":
            raise _api_error(403, "forbidden", "Only household owners can invite")
        conn = db.connect()
        try:
            token = auth.create_invite(
                conn,
                email=body.email,
                kind="join_household",
                household_id=context.household_id,
            )
        finally:
            conn.close()
        invite_url = f"{_request_origin(request)}/auth/login?invite={token}"
        return InviteResponse(
            email=body.email.strip().lower(),
            invite_url=invite_url,
            expires_in_days=auth.DEFAULT_INVITE_TTL_DAYS,
        )

    return app


load_dotenv()
app = create_app()
