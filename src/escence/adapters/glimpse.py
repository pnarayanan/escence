"""Elorian Glimpse video adapter using plain httpx."""

import json
import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from escence.adapters.base import AdapterOutput, build_scan_prompt
from escence.config import TierConfig
from escence.schemas import ObservedItem, ScanRequest, ScanResult, UsageLog

_DEFAULT_BASE_URL = "https://api.elorian.ai/v1"
_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


class _GlimpseScanPayload(BaseModel):
    """Expected JSON structure returned by Glimpse."""

    observations: list[ObservedItem] = Field(default_factory=list)
    transcript: str | None = None
    audio_available: bool = True
    warnings: list[str] = Field(default_factory=list)


def _guess_mime_type(video_path: str) -> str:
    guessed, _ = mimetypes.guess_type(video_path)
    return guessed or "video/mp4"


def _raise_with_body(resp: httpx.Response) -> None:
    """Raise a RuntimeError including the HTTP status, Retry-After, and response body."""
    if resp.is_success:
        return
    retry_after = resp.headers.get("retry-after")
    suffix = f" (Retry-After: {retry_after}s)" if retry_after else ""
    body = resp.text.strip()
    raise RuntimeError(f"Elorian API {resp.status_code}{suffix} for {resp.url}: {body}")


def _extract_json_text(content: str) -> str:
    """Strip optional markdown code fences or surrounding prose around a JSON object."""
    fenced = _JSON_FENCE_RE.match(content)
    if fenced:
        return fenced.group(1)
    start = content.find("{")
    end = content.rfind("}")
    if start != -1 and end > start:
        return content[start : end + 1]
    return content


class GlimpseAdapter:
    """Runs video inventory scans via Elorian's OpenAI-compatible Files + Chat API."""

    provider = "glimpse"

    def __init__(
        self,
        http_client: httpx.Client | None = None,
        *,
        poll_seconds: float = 2.0,
        poll_timeout_seconds: float = 120.0,
        request_timeout_seconds: float = 180.0,
    ) -> None:
        self._http_client = http_client
        self._poll_seconds = poll_seconds
        self._poll_timeout_seconds = poll_timeout_seconds
        self._request_timeout_seconds = request_timeout_seconds

    def _resolve_auth(self, tier_config: TierConfig) -> tuple[str, dict[str, str]]:
        api_key = os.environ.get("ELORIAN_API_KEY")
        if not api_key:
            raise RuntimeError("ELORIAN_API_KEY is not set. Add it to .env or your environment.")
        base_url = (
            tier_config.base_url
            or os.environ.get("ELORIAN_BASE_URL")
            or _DEFAULT_BASE_URL
        ).rstrip("/")
        headers = {"Authorization": f"Bearer {api_key}"}
        return base_url, headers

    def _upload_and_wait(
        self, client: httpx.Client, base_url: str, headers: dict[str, str], video_path: str
    ) -> str:
        path = Path(video_path)
        mime_type = _guess_mime_type(video_path)
        with path.open("rb") as handle:
            upload_resp = client.post(
                f"{base_url}/files",
                headers=headers,
                data={"purpose": "vision"},
                files={"file": (path.name, handle, mime_type)},
            )
        _raise_with_body(upload_resp)
        file_data = upload_resp.json()
        file_id = file_data["id"]

        deadline = time.monotonic() + self._poll_timeout_seconds
        status = str(file_data.get("status", "")).lower()
        while status not in {"ready", "processed"}:
            if status in {"error", "failed"}:
                raise RuntimeError(f"Elorian file processing failed: {file_data}")
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for Elorian file {file_id} (last={status})")
            time.sleep(self._poll_seconds)
            poll_resp = client.get(f"{base_url}/files/{file_id}", headers=headers)
            _raise_with_body(poll_resp)
            file_data = poll_resp.json()
            status = str(file_data.get("status", "")).lower()
        return file_id

    def run_scan(self, request: ScanRequest, tier_config: TierConfig) -> AdapterOutput:
        base_url, headers = self._resolve_auth(tier_config)
        owns_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=self._request_timeout_seconds)
        started = time.perf_counter()

        try:
            file_id = self._upload_and_wait(client, base_url, headers, request.video_path)
            prompt = build_scan_prompt(request, include_json_schema=True)
            body: dict[str, Any] = {
                "model": tier_config.model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "video_url", "video_url": {"url": f"file://{file_id}"}},
                        ],
                    }
                ],
                "reasoning_effort": tier_config.reasoning_effort or "high",
                "video_fps": tier_config.video_fps,
                "max_completion_tokens": 8000,
            }
            if not tier_config.allow_web_search:
                body["tools"] = []

            resp = client.post(
                f"{base_url}/chat/completions",
                headers={**headers, "Content-Type": "application/json"},
                json=body,
            )
            _raise_with_body(resp)
            raw_response: dict[str, Any] = resp.json()
        finally:
            if owns_client:
                client.close()

        latency_ms = int((time.perf_counter() - started) * 1000)
        message_content = raw_response["choices"][0]["message"]["content"]
        if isinstance(message_content, list):
            text_parts = [p.get("text", "") for p in message_content if isinstance(p, dict)]
            content_str = "\n".join(text_parts)
        else:
            content_str = str(message_content)

        json_text = _extract_json_text(content_str)
        payload = _GlimpseScanPayload.model_validate(json.loads(json_text))
        warnings = list(payload.warnings)
        if not payload.audio_available and "audio_unavailable" not in warnings:
            warnings.append("audio_unavailable")

        result = ScanResult(
            scan_id=request.scan_id,
            observations=payload.observations,
            transcript=payload.transcript,
            audio_available=payload.audio_available,
            warnings=warnings,
        )

        usage_raw = raw_response.get("usage") or {}
        details = usage_raw.get("completion_tokens_details") or {}
        fps_effective = None if tier_config.video_fps == "auto" else float(tier_config.video_fps)
        usage = UsageLog(
            scan_id=request.scan_id,
            tier=request.tier,
            provider=self.provider,
            model=tier_config.model,
            latency_ms=latency_ms,
            input_tokens=int(usage_raw.get("prompt_tokens", 0) or 0),
            output_tokens=int(usage_raw.get("completion_tokens", 0) or 0),
            reasoning_tokens=int(details.get("reasoning_tokens", 0) or 0),
            video_fps_effective=fps_effective,
            warnings=warnings,
        )
        return AdapterOutput(result=result, raw_response=raw_response, usage=usage)
