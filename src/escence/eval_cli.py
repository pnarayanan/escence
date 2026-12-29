"""Offline replay CLI for saved scan fixtures."""

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Any

from escence.diff_engine import process_scan
from escence.replay import scan_result_from_raw
from escence.schemas import InventoryItem, StorageLocation


def _item_to_dict(item: InventoryItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "label": item.label,
        "name": item.name,
        "category": item.category,
        "storage_location": (
            item.storage_location.value if item.storage_location else None
        ),
        "position_note": item.position_note,
        "status": item.status.value,
        "missed_scans": item.missed_scans,
        "storage_tip": item.storage_tip,
        "expires_at": item.expires_at.isoformat() if item.expires_at else None,
        "last_seen_scan_id": item.last_seen_scan_id,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
    }


def _compare_items(
    items: list[InventoryItem],
    expected_items: list[dict[str, Any]],
    label: str,
) -> list[str]:
    errors: list[str] = []
    by_label = {item.label: item for item in items}
    expected_labels = {
        expected.get("label") or expected.get("id") for expected in expected_items
    }

    for expected in expected_items:
        expected_label = expected.get("label") or expected.get("id")
        actual_item = by_label.get(expected_label)
        if actual_item is None:
            errors.append(f"{label}: missing item '{expected_label}'")
            continue
        actual = _item_to_dict(actual_item)
        for key, expected_value in expected.items():
            if key == "id" and "label" not in expected:
                continue
            if actual.get(key) != expected_value:
                errors.append(
                    f"{label}: item '{expected_label}' field '{key}' "
                    f"expected {expected_value!r}, got {actual.get(key)!r}"
                )

    extra_labels = sorted(set(by_label) - expected_labels)
    if extra_labels:
        errors.append(f"{label}: unexpected items {extra_labels}")
    return errors


def run_fixture(fixture: dict[str, Any]) -> list[str]:
    """Replay one fixture through the deterministic state rules."""
    errors: list[str] = []
    fixture_name = fixture.get("name", "fixture")
    today = date.fromisoformat(fixture["today"]) if fixture.get("today") else None
    items: list[InventoryItem] = []

    for index, step in enumerate(fixture["steps"], start=1):
        scan_id = step.get("scan_id") or f"{fixture_name}_step_{index}"
        scan_result = scan_result_from_raw(
            step["provider"],
            step["raw_response"],
            scan_id,
        )
        location = StorageLocation(step["location"])
        diff = process_scan(
            items,
            scan_result,
            scan_id,
            location=location,
            today=today,
        )
        items = diff.items
        if "expected_items" in step:
            errors.extend(_compare_items(items, step["expected_items"], f"step {index}"))

    if "expected_final_items" in fixture:
        errors.extend(_compare_items(items, fixture["expected_final_items"], "final"))
    return errors


def _load_fixture(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay saved Escence scan fixtures offline")
    parser.add_argument("fixtures", nargs="*", type=Path, help="Fixture JSON files")
    parser.add_argument(
        "--samples-dir",
        type=Path,
        default=Path("samples"),
        help="Directory to search when no fixture paths are provided",
    )
    args = parser.parse_args(argv)

    paths = args.fixtures or sorted(args.samples_dir.glob("*.json"))
    if not paths:
        parser.error("No fixture files found")

    failed = False
    for path in paths:
        fixture = _load_fixture(path)
        errors = run_fixture(fixture)
        name = fixture.get("name", path.stem)
        if errors:
            failed = True
            print(f"FAIL {name}")
            for error in errors:
                print(f"  - {error}")
        else:
            print(f"PASS {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
