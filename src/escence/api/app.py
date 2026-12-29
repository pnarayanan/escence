"""FastAPI endpoints backed by the shared Escence service layer."""

import mimetypes
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from escence import __version__, service
from escence.api.models import ResolveRequest, ScanResponse
from escence.config import load_config
from escence.context import local_context
from escence.schemas import (
    Digest,
    InventoryItem,
    ItemStatus,
    ScanRecord,
    ScanTier,
    StorageLocation,
    UsageLog,
)

_ALLOWED_VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm"}
_UPLOAD_CHUNK_SIZE = 1024 * 1024
_STATIC_DIR = Path(__file__).resolve().parent / "static"


async def _save_upload(video: UploadFile, uploads_dir: Path) -> Path:
    original_name = Path(video.filename or "upload.mp4").name
    suffix = Path(original_name).suffix.lower()
    if suffix not in _ALLOWED_VIDEO_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported video type '{suffix or 'unknown'}'; "
            f"expected one of {sorted(_ALLOWED_VIDEO_SUFFIXES)}",
        )

    stem = "".join(
        char if char.isalnum() or char in "._-" else "_" for char in Path(original_name).stem
    )
    filename = f"{uuid4().hex[:12]}_{stem or 'upload'}{suffix}"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    destination = uploads_dir / filename
    try:
        with destination.open("wb") as handle:
            while chunk := await video.read(_UPLOAD_CHUNK_SIZE):
                handle.write(chunk)
    finally:
        await video.close()
    return destination


def create_app() -> FastAPI:
    """Create the FastAPI app with all local API routes."""
    app = FastAPI(title="Escence API", version=__version__)
    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(_STATIC_DIR / "index.html")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/scans", response_model=ScanResponse)
    async def create_scan(
        video: Annotated[UploadFile, File()],
        location: Annotated[str, Form()],
        tier: Annotated[str, Form()] = ScanTier.ROUTINE.value,
        provider: Annotated[str | None, Form()] = None,
        note: Annotated[str | None, Form()] = None,
    ) -> ScanResponse:
        try:
            scan_tier = ScanTier(tier)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Unsupported tier '{tier}'") from exc
        try:
            scan_location = StorageLocation(location)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported location '{location}'",
            ) from exc

        provider_override = provider.strip() if provider else None
        cfg = load_config()
        context = local_context()
        upload_path = await _save_upload(video, cfg.storage.uploads_dir)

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
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Scan failed: {exc}") from exc

        return ScanResponse(
            scan_id=outcome.scan_id,
            status=outcome.scan.status,
            tier=outcome.scan.tier,
            location=outcome.scan.location,
            provider=outcome.usage.provider,
            model=outcome.usage.model,
            video_path=outcome.scan.video_path,
            raw_response_path=str(outcome.raw_response_path),
            latency_ms=outcome.usage.latency_ms,
            input_tokens=outcome.usage.input_tokens,
            output_tokens=outcome.usage.output_tokens,
            reasoning_tokens=outcome.usage.reasoning_tokens,
            transcript=outcome.result.transcript,
            warnings=list(outcome.result.warnings),
            observations=list(outcome.result.observations),
            items=list(outcome.items),
        )

    @app.get("/scans", response_model=list[ScanRecord])
    def list_scans(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[ScanRecord]:
        context = local_context()
        return service.list_scans(limit=limit, household_id=context.household_id)

    @app.get("/scans/{scan_id}/video", include_in_schema=False)
    def get_scan_video(scan_id: str) -> FileResponse:
        context = local_context()
        scan = service.get_scan(scan_id, household_id=context.household_id)
        if scan is None:
            raise HTTPException(status_code=404, detail=f"Scan '{scan_id}' not found")
        video_path = Path(scan.video_path)
        if not video_path.is_file():
            raise HTTPException(status_code=404, detail="Uploaded video file not found")
        media_type = mimetypes.guess_type(video_path.name)[0] or "application/octet-stream"
        return FileResponse(video_path, media_type=media_type, filename=video_path.name)

    @app.get("/inventory", response_model=list[InventoryItem])
    def list_inventory(
        status: Annotated[str | None, Query()] = None,
    ) -> list[InventoryItem]:
        item_status: ItemStatus | None = None
        if status is not None:
            try:
                item_status = ItemStatus(status)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unsupported status '{status}'",
                ) from exc
        context = local_context()
        return service.list_inventory(item_status, household_id=context.household_id)

    @app.get("/digest", response_model=Digest)
    def get_digest(
        horizon_days: Annotated[int, Query(ge=0)] = 3,
    ) -> Digest:
        context = local_context()
        return service.build_digest(
            horizon_days=horizon_days,
            household_id=context.household_id,
        )

    @app.post("/inventory/{item_id}/resolve", response_model=InventoryItem)
    def resolve_inventory_item(item_id: str, body: ResolveRequest) -> InventoryItem:
        context = local_context()
        try:
            return service.resolve_item(
                item_id,
                body.status,
                household_id=context.household_id,
                user_id=context.user_id,
                resolved_at=body.resolved_at,
            )
        except service.ItemNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Item '{item_id}' not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/inventory/{item_id}/confirm", response_model=InventoryItem)
    def confirm_inventory_item(item_id: str) -> InventoryItem:
        context = local_context()
        try:
            return service.confirm_item(
                item_id,
                household_id=context.household_id,
                user_id=context.user_id,
            )
        except service.ItemNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Item '{item_id}' not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/usage", response_model=list[UsageLog])
    def get_usage(
        scan_id: Annotated[str | None, Query()] = None,
    ) -> list[UsageLog]:
        context = local_context()
        return service.get_usage(scan_id=scan_id, household_id=context.household_id)

    return app


app = create_app()
