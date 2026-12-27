"""Offline replay helpers for saved provider raw responses."""

import json
import re
from typing import Any

from pydantic import BaseModel, Field

from escence.schemas import ObservedItem, ScanResult

_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


class ReplayPayload(BaseModel):
    """Normalized model payload extracted from a saved raw response."""

    observations: list[ObservedItem] = Field(default_factory=list)
    transcript: str | None = None
    audio_available: bool = True
    warnings: list[str] = Field(default_factory=list)


def _extract_json_text(content: str) -> str:
    fenced = _JSON_FENCE_RE.match(content)
    if fenced:
        return fenced.group(1)
    start = content.find("{")
    end = content.rfind("}")
    if start != -1 and end > start:
        return content[start : end + 1]
    return content


def _gemini_payload(raw_response: dict[str, Any]) -> dict[str, Any]:
    parsed = raw_response.get("parsed")
    if isinstance(parsed, dict):
        return parsed

    text = raw_response.get("text")
    if not isinstance(text, str):
        candidates = raw_response.get("candidates") or []
        if candidates:
            parts = candidates[0].get("content", {}).get("parts") or []
            text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
    if not isinstance(text, str):
        raise ValueError("Gemini raw response contains no parsed payload or text")
    return json.loads(_extract_json_text(text))


def _glimpse_payload(raw_response: dict[str, Any]) -> dict[str, Any]:
    content = raw_response["choices"][0]["message"]["content"]
    if isinstance(content, list):
        content = "\n".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    return json.loads(_extract_json_text(str(content)))


def scan_result_from_raw(
    provider: str,
    raw_response: dict[str, Any],
    scan_id: str,
) -> ScanResult:
    """Parse a saved provider response into the normalized ScanResult shape."""
    normalized_provider = provider.lower()
    if normalized_provider == "gemini":
        payload_dict = _gemini_payload(raw_response)
    elif normalized_provider == "glimpse":
        payload_dict = _glimpse_payload(raw_response)
    elif "choices" in raw_response:
        payload_dict = _glimpse_payload(raw_response)
    elif "parsed" in raw_response or "text" in raw_response or "candidates" in raw_response:
        payload_dict = _gemini_payload(raw_response)
    else:
        raise ValueError(f"Unsupported raw response for provider '{provider}'")

    payload = ReplayPayload.model_validate(payload_dict)
    warnings = list(payload.warnings)
    if not payload.audio_available and "audio_unavailable" not in warnings:
        warnings.append("audio_unavailable")

    return ScanResult(
        scan_id=scan_id,
        observations=payload.observations,
        transcript=payload.transcript,
        audio_available=payload.audio_available,
        warnings=warnings,
    )
