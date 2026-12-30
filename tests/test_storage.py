"""Tests for R2 storage helpers and configuration."""

import io
import json
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from escence.storage import (
    ObjectNotFoundError,
    R2Settings,
    R2Storage,
    StorageError,
    scan_raw_response_key,
    scan_video_key,
)


class _FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.presign_calls: list[tuple[str, dict, int]] = []

    def generate_presigned_url(self, operation, *, Params, ExpiresIn, HttpMethod):
        self.presign_calls.append((operation, Params, ExpiresIn))
        return f"https://r2.test/{operation}/{Params['Key']}?method={HttpMethod}"

    def head_object(self, *, Bucket, Key):
        if Key not in self.objects:
            raise ClientError(
                {
                    "Error": {"Code": "404"},
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                },
                "HeadObject",
            )
        body, content_type = self.objects[Key]
        return {"ContentLength": len(body), "ContentType": content_type}

    def put_object(self, *, Bucket, Key, Body, ContentType):
        self.objects[Key] = (bytes(Body), ContentType)

    def get_object(self, *, Bucket, Key):
        if Key not in self.objects:
            raise ClientError(
                {
                    "Error": {"Code": "NoSuchKey"},
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                },
                "GetObject",
            )
        body, _ = self.objects[Key]
        return {"Body": io.BytesIO(body)}

    def download_file(self, bucket, key, destination):
        if key not in self.objects:
            raise ClientError(
                {
                    "Error": {"Code": "404"},
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                },
                "GetObject",
            )
        Path(destination).write_bytes(self.objects[key][0])

    def delete_object(self, *, Bucket, Key):
        self.objects.pop(Key, None)


def _settings() -> R2Settings:
    return R2Settings(
        bucket="escence-test",
        endpoint_url="https://account.r2.cloudflarestorage.com",
        access_key_id="key",
        secret_access_key="secret",
    )


def test_r2_settings_from_env_validates_required_values(monkeypatch) -> None:
    for name in (
        "ESCENCE_R2_BUCKET",
        "ESCENCE_R2_ENDPOINT_URL",
        "ESCENCE_R2_ACCOUNT_ID",
        "ESCENCE_R2_ACCESS_KEY_ID",
        "ESCENCE_R2_SECRET_ACCESS_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(StorageError):
        R2Settings.from_env()

    monkeypatch.setenv("ESCENCE_R2_BUCKET", "bucket")
    monkeypatch.setenv("ESCENCE_R2_ACCOUNT_ID", "acct123")
    monkeypatch.setenv("ESCENCE_R2_ACCESS_KEY_ID", "key")
    monkeypatch.setenv("ESCENCE_R2_SECRET_ACCESS_KEY", "secret")
    settings = R2Settings.from_env()
    assert settings.endpoint_url == "https://acct123.r2.cloudflarestorage.com"


def test_r2_storage_round_trip_and_presigning(tmp_path: Path) -> None:
    client = _FakeS3Client()
    storage = R2Storage(_settings(), client=client)
    key = "households/h/scans/s/raw_response.json"

    target = storage.presign_put(key, content_type="video/mp4", expires_in=600)
    assert target.url.startswith("https://r2.test/put_object/")
    assert target.headers == {"Content-Type": "video/mp4"}
    assert target.expires_in_seconds == 600

    assert storage.head(key) is None
    storage.put_json(key, {"hello": "world"})
    assert storage.get_json(key) == {"hello": "world"}
    info = storage.head(key)
    assert info is not None
    assert info.size > 0
    assert info.content_type == "application/json"

    destination = tmp_path / "artifact.json"
    storage.download(key, destination)
    assert json.loads(destination.read_text()) == {"hello": "world"}

    assert storage.presign_get(key, expires_in=300).startswith("https://r2.test/get_object/")
    storage.delete(key)
    assert storage.get_json(key) is None
    with pytest.raises(ObjectNotFoundError):
        storage.download(key, destination)


def test_scan_object_keys_are_household_and_scan_scoped() -> None:
    video = scan_video_key("house-a", "scan-1", "clip.mov")
    raw = scan_raw_response_key("house-a", "scan-1")
    assert video == "households/house-a/scans/scan-1/clip.mov"
    assert raw == "households/house-a/scans/scan-1/raw_response.json"
