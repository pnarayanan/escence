"""Shared adapter protocol and state-passing prompt builder."""

import json
from dataclasses import dataclass
from typing import Any, Protocol

from escence.config import TierConfig
from escence.schemas import ScanRequest, ScanResult, UsageLog


@dataclass(slots=True)
class AdapterOutput:
    """Normalized scan result, untouched raw provider JSON, and usage telemetry."""

    result: ScanResult
    raw_response: dict[str, Any]
    usage: UsageLog


class ScanAdapter(Protocol):
    """Contract implemented by each video model provider adapter."""

    provider: str

    def run_scan(self, request: ScanRequest, tier_config: TierConfig) -> AdapterOutput:
        """Analyze a video scan and return structured output, raw JSON, and usage."""
        ...


_JSON_SCHEMA_HINT = """Expected JSON shape (respond with JSON only, no extra prose):
{
  "observations": [
    {
      "item_id": null,
      "name": "plain grocery name (1-3 words)",
      "brand": "string or null",
      "category": "one of the fixed grocery categories",
      "location": "string or null",
      "quantity_note": "string or null",
      "identified": true,
      "amount_left": "full | some | low | unknown",
      "seen": true,
      "empty_spot": false,
      "narrated_finished": false,
      "observed_expires_at": "YYYY-MM-DD or null",
      "confidence": 0.9,
      "notes": "string or null"
    }
  ],
  "transcript": "string or null",
  "audio_available": true,
  "warnings": []
}"""


def build_scan_prompt(request: ScanRequest, *, include_json_schema: bool = False) -> str:
    """Build a compact prompt passing current inventory state without DB timestamps."""
    compact_items = [item.to_prompt_dict() for item in request.inventory_items]
    lines = [
        "Analyze this short video pan of vegetables or groceries to track inventory and expiry.",
        "Return JSON matching the required schema.",
        (
            "Match items already in existing_inventory_json by their exact `id`; "
            "leave `item_id` null for new items."
        ),
        "Use a plain grocery name in `name`: 1-3 words, with no brand, packaging or color.",
        "Put a brand separately in `brand` when visible; otherwise null.",
        (
            "Use `category` from: Fruit & veg, Dairy & eggs, Meat & fish, Meals & leftovers, "
            "Bread & bakery, Pantry staples, Sauces & condiments, Snacks & sweets, Drinks, Other."
        ),
        "Set `identified` to false when you cannot tell what the item is.",
        "Set `amount_left` to full, some, low, or unknown.",
        "Include item counts and container sizes in `quantity_note` (e.g., '2 x half gallon').",
        "Set `observed_expires_at` (YYYY-MM-DD) only if a use-by or sell-by date is legible.",
        "Set `empty_spot: true` only when an existing item's spot is visibly empty.",
        "Set `narrated_finished: true` only if speech or notes say the item is finished.",
        "If audio is missing or unclear, still analyze the video, set `audio_available: false`,",
        "and record a short warning instead of failing.",
        "",
        f"scan_id: {request.scan_id}",
        f"scanned_location: {request.location.value}",
        f"existing_inventory_json: {json.dumps(compact_items, ensure_ascii=True)}",
    ]
    if request.narration_notes:
        lines.append(f"narration_notes: {request.narration_notes}")
    if include_json_schema:
        lines.extend(["", _JSON_SCHEMA_HINT])
    return "\n".join(lines)
