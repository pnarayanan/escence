"""Gemini video adapter using the official google-genai SDK."""

import mimetypes
import os
import time
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from escence.adapters.base import AdapterOutput, build_scan_prompt
from escence.config import TierConfig
from escence.schemas import ObservedItem, ScanRequest, ScanResult, UsageLog


class _GeminiScanPayload(BaseModel):
    """Structured JSON schema requested from Gemini."""

    observations: list[ObservedItem] = Field(default_factory=list)
    transcript: str | None = None
    audio_available: bool = True
    warnings: list[str] = Field(default_factory=list)


def _guess_mime_type(video_path: str) -> str:
    guessed, _ = mimetypes.guess_type(video_path)
    return guessed or "video/mp4"


class GeminiAdapter:
    """Runs video inventory scans through Gemini's Files API and structured output."""

    provider = "gemini"

    def __init__(
        self,
        client: Any | None = None,
        *,
        poll_seconds: float = 2.0,
        poll_timeout_seconds: float = 120.0,
        request_timeout_seconds: float = 180.0,
    ) -> None:
        self._client = client
        self._poll_seconds = poll_seconds
        self._poll_timeout_seconds = poll_timeout_seconds
        self._request_timeout_seconds = request_timeout_seconds

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not os.environ.get("GEMINI_API_KEY"):
            raise RuntimeError("GEMINI_API_KEY is not set. Add it to .env or your environment.")
        return genai.Client(
            http_options=types.HttpOptions(
                timeout=int(self._request_timeout_seconds * 1000)
            )
        )

    def _wait_until_active(self, client: Any, uploaded: Any) -> Any:
        current = uploaded
        deadline = time.monotonic() + self._poll_timeout_seconds
        while getattr(getattr(current, "state", None), "name", None) == "PROCESSING":
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for Gemini file {current.name}")
            time.sleep(max(0.0, min(self._poll_seconds, deadline - time.monotonic())))
            current = client.files.get(name=current.name)
        state_name = getattr(getattr(current, "state", None), "name", "ACTIVE")
        if state_name != "ACTIVE":
            raise RuntimeError(f"Gemini file processing failed with state: {state_name}")
        return current

    def run_scan(self, request: ScanRequest, tier_config: TierConfig) -> AdapterOutput:
        client = self._get_client()
        started = time.perf_counter()
        uploaded = client.files.upload(file=request.video_path)
        try:
            active_file = self._wait_until_active(client, uploaded)
            fps = None if tier_config.video_fps == "auto" else float(tier_config.video_fps)
            video_part = types.Part(
                file_data=types.FileData(
                    file_uri=active_file.uri,
                    mime_type=getattr(active_file, "mime_type", None)
                    or _guess_mime_type(request.video_path),
                ),
                video_metadata=types.VideoMetadata(fps=fps) if fps is not None else None,
            )
            prompt = build_scan_prompt(request)
            response = client.models.generate_content(
                model=tier_config.model,
                contents=[video_part, prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=_GeminiScanPayload,
                    temperature=0.2,
                ),
            )
        finally:
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass

        latency_ms = int((time.perf_counter() - started) * 1000)
        payload = _GeminiScanPayload.model_validate_json(response.text)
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

        if hasattr(response, "model_dump"):
            raw_response: dict[str, Any] = response.model_dump(mode="json")
        else:
            raw_response = {"text": response.text}

        meta = getattr(response, "usage_metadata", None)
        usage = UsageLog(
            scan_id=request.scan_id,
            tier=request.tier,
            provider=self.provider,
            model=tier_config.model,
            latency_ms=latency_ms,
            input_tokens=getattr(meta, "prompt_token_count", 0) or 0,
            output_tokens=getattr(meta, "candidates_token_count", 0) or 0,
            reasoning_tokens=getattr(meta, "thoughts_token_count", 0) or 0,
            video_fps_effective=fps,
            warnings=warnings,
        )
        return AdapterOutput(result=result, raw_response=raw_response, usage=usage)
