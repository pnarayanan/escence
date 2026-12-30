"""Private object storage abstraction for queued scan artifacts."""

from __future__ import annotations

import json
import mimetypes
import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from escence.config import AppConfig


class StorageError(RuntimeError):
    """Raised when object storage is unavailable or misconfigured."""


class ObjectNotFoundError(StorageError):
    """Raised when an expected stored object does not exist."""


@dataclass(frozen=True, slots=True)
class ObjectInfo:
    """Metadata returned by a storage HEAD request."""

    size: int
    content_type: str | None = None


@dataclass(frozen=True, slots=True)
class UploadTarget:
    """Short-lived direct-upload details returned by the API."""

    url: str
    method: str = "PUT"
    headers: dict[str, str] = field(default_factory=dict)
    expires_in_seconds: int = 900


class ObjectStorage(Protocol):
    """Minimal private object store used by the web API and worker."""

    def presign_put(
        self,
        key: str,
        *,
        content_type: str,
        expires_in: int,
    ) -> UploadTarget: ...

    def presign_get(self, key: str, *, expires_in: int) -> str: ...

    def head(self, key: str) -> ObjectInfo | None: ...

    def download(self, key: str, destination: Path) -> Path: ...

    def put_json(self, key: str, payload: dict[str, Any]) -> None: ...

    def get_json(self, key: str) -> dict[str, Any] | None: ...

    def delete(self, key: str) -> None: ...


@dataclass(frozen=True, slots=True)
class R2Settings:
    """Cloudflare R2 connection settings loaded from the environment."""

    bucket: str
    endpoint_url: str
    access_key_id: str
    secret_access_key: str

    @classmethod
    def from_env(cls) -> R2Settings:
        bucket = (os.environ.get("ESCENCE_R2_BUCKET") or "").strip()
        endpoint = (os.environ.get("ESCENCE_R2_ENDPOINT_URL") or "").strip()
        if not endpoint:
            account_id = (os.environ.get("ESCENCE_R2_ACCOUNT_ID") or "").strip()
            if account_id:
                endpoint = f"https://{account_id}.r2.cloudflarestorage.com"
        access_key_id = (os.environ.get("ESCENCE_R2_ACCESS_KEY_ID") or "").strip()
        secret_access_key = (os.environ.get("ESCENCE_R2_SECRET_ACCESS_KEY") or "").strip()
        missing = [
            name
            for name, value in (
                ("ESCENCE_R2_BUCKET", bucket),
                ("ESCENCE_R2_ENDPOINT_URL", endpoint),
                ("ESCENCE_R2_ACCESS_KEY_ID", access_key_id),
                ("ESCENCE_R2_SECRET_ACCESS_KEY", secret_access_key),
            )
            if not value
        ]
        if missing:
            raise StorageError(
                "Cloudflare R2 is not configured; missing " + ", ".join(missing)
            )
        return cls(
            bucket=bucket,
            endpoint_url=endpoint.rstrip("/"),
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
        )


def _is_missing_error(exc: ClientError) -> bool:
    error = exc.response.get("Error") or {}
    status = (exc.response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
    return str(error.get("Code")) in {"404", "NoSuchKey", "NotFound"} or status == 404


class R2Storage:
    """Cloudflare R2 implementation of the object storage protocol."""

    def __init__(self, settings: R2Settings, *, client: Any | None = None) -> None:
        self._settings = settings
        self._client = client or boto3.client(
            "s3",
            endpoint_url=settings.endpoint_url,
            aws_access_key_id=settings.access_key_id,
            aws_secret_access_key=settings.secret_access_key,
            region_name="auto",
            config=Config(signature_version="s3v4"),
        )

    @property
    def bucket(self) -> str:
        return self._settings.bucket

    def presign_put(
        self,
        key: str,
        *,
        content_type: str,
        expires_in: int,
    ) -> UploadTarget:
        try:
            url = self._client.generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": self._settings.bucket,
                    "Key": key,
                    "ContentType": content_type,
                },
                ExpiresIn=expires_in,
                HttpMethod="PUT",
            )
        except Exception as exc:
            raise StorageError("Could not create upload URL") from exc
        return UploadTarget(
            url=url,
            method="PUT",
            headers={"Content-Type": content_type},
            expires_in_seconds=expires_in,
        )

    def presign_get(self, key: str, *, expires_in: int) -> str:
        try:
            return self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._settings.bucket, "Key": key},
                ExpiresIn=expires_in,
                HttpMethod="GET",
            )
        except Exception as exc:
            raise StorageError("Could not create download URL") from exc

    def head(self, key: str) -> ObjectInfo | None:
        try:
            response = self._client.head_object(Bucket=self._settings.bucket, Key=key)
        except ClientError as exc:
            if _is_missing_error(exc):
                return None
            raise StorageError("Object storage request failed") from exc
        return ObjectInfo(
            size=int(response.get("ContentLength", 0)),
            content_type=response.get("ContentType"),
        )

    def download(self, key: str, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._client.download_file(
                self._settings.bucket,
                key,
                str(destination),
            )
        except ClientError as exc:
            if _is_missing_error(exc):
                raise ObjectNotFoundError(f"Stored object '{key}' not found") from exc
            raise StorageError("Could not download stored object") from exc
        return destination

    def put_json(self, key: str, payload: dict[str, Any]) -> None:
        body = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self._client.put_object(
                Bucket=self._settings.bucket,
                Key=key,
                Body=body,
                ContentType="application/json",
            )
        except Exception as exc:
            raise StorageError("Could not save stored object") from exc

    def get_json(self, key: str) -> dict[str, Any] | None:
        try:
            response = self._client.get_object(Bucket=self._settings.bucket, Key=key)
            body = response["Body"].read()
        except ClientError as exc:
            if _is_missing_error(exc):
                return None
            raise StorageError("Could not read stored object") from exc
        except Exception as exc:
            raise StorageError("Could not read stored object") from exc
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StorageError("Stored object is not valid JSON") from exc
        if not isinstance(payload, dict):
            raise StorageError("Stored object must be a JSON object")
        return payload

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self._settings.bucket, Key=key)
        except Exception as exc:
            raise StorageError("Could not delete stored object") from exc


def get_storage(config: AppConfig) -> ObjectStorage:
    """Build the configured object storage backend."""
    if config.storage.backend == "r2":
        return R2Storage(R2Settings.from_env())
    raise StorageError("Object storage is only configured for the R2 backend")


def guess_video_content_type(video_name: str, fallback: str | None = None) -> str:
    """Pick a video MIME type from the filename or supplied upload type."""
    if fallback and fallback.lower().startswith("video/"):
        return fallback.lower()
    guessed, _ = mimetypes.guess_type(video_name)
    return guessed if guessed and guessed.startswith("video/") else "video/mp4"


def scan_artifact_prefix(household_id: str, scan_id: str) -> str:
    """Object key prefix for one household scan."""
    return f"households/{household_id}/scans/{scan_id}"


def scan_video_key(household_id: str, scan_id: str, video_filename: str) -> str:
    """Object key for an uploaded scan video."""
    return str(PurePosixPath(scan_artifact_prefix(household_id, scan_id)) / video_filename)


def scan_raw_response_key(household_id: str, scan_id: str) -> str:
    """Object key for the worker output/raw response artifact."""
    return str(PurePosixPath(scan_artifact_prefix(household_id, scan_id)) / "raw_response.json")
