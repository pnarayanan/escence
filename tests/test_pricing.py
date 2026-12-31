"""Tests for configured token pricing and the global daily spend cap."""

import importlib
from pathlib import Path
from uuid import uuid4

import pytest

from escence import storage
from escence.adapters.base import AdapterOutput
from escence.config import load_config
from escence.pricing import TokenPricing, apply_usage_cost
from escence.schemas import ObservedItem, ScanResult, ScanTier, UsageLog
from escence.worker import Worker

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config.yaml"


class _FakeAdapter:
    provider = "gemini"

    def run_scan(self, request, tier_config):
        return AdapterOutput(
            result=ScanResult(
                scan_id=request.scan_id,
                observations=[ObservedItem(name="Spinach", seen=True)],
            ),
            raw_response={"fake": True},
            usage=UsageLog(
                scan_id=request.scan_id,
                tier=request.tier,
                provider=tier_config.provider,
                model=tier_config.model,
                latency_ms=100,
                input_tokens=1000,
                output_tokens=500,
                reasoning_tokens=100,
            ),
        )


def test_apply_usage_cost_uses_provider_model_pricing() -> None:
    pricing = {
        "gemini/gemini-3.5-flash-lite": TokenPricing(
            input_per_million_usd=0.10,
            output_per_million_usd=0.40,
            reasoning_per_million_usd=0.40,
        )
    }
    usage = UsageLog(
        scan_id=str(uuid4()),
        tier=ScanTier.ROUTINE,
        provider="gemini",
        model="gemini-3.5-flash-lite",
        latency_ms=100,
        input_tokens=1_000_000,
        output_tokens=500_000,
        reasoning_tokens=250_000,
    )
    priced = apply_usage_cost(usage, pricing)
    assert priced.estimated_cost_usd == pytest.approx(0.4)
    assert usage.estimated_cost_usd is None


def test_global_spend_cap_blocks_new_scan_after_live_cost_recorded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auth_client,
    fake_storage,
) -> None:
    monkeypatch.setenv("ESCENCE_CONFIG_PATH", str(CONFIG_PATH))
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))
    monkeypatch.setenv("ESCENCE_UPLOADS_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("ESCENCE_STORAGE_BACKEND", "r2")
    monkeypatch.setattr(storage, "get_storage", lambda _cfg: fake_storage)
    base_cfg = load_config(CONFIG_PATH)
    cfg = base_cfg.model_copy(
        update={
            "api": base_cfg.api.model_copy(
                update={
                    "global_daily_spend_cap_usd": 0.00001,
                    "global_daily_scan_limit": 100,
                }
            ),
            "pricing": {
                "gemini/gemini-3.5-flash-lite": TokenPricing(
                    input_per_million_usd=10.0,
                    output_per_million_usd=10.0,
                    reasoning_per_million_usd=10.0,
                )
            },
        }
    )
    app_module = importlib.import_module("escence.api.app")
    monkeypatch.setattr(app_module, "load_config", lambda: cfg)

    queued = auth_client.post(
        "/scans",
        data={
            "location": "fridge",
            "video_name": "clip.mp4",
            "content_type": "video/mp4",
        },
    )
    assert queued.status_code == 200
    scan_id = queued.json()["scan_id"]
    key = next(key for key in fake_storage.upload_targets if scan_id in key)
    fake_storage.put_bytes(key, b"fake-video", "video/mp4")
    assert auth_client.post(f"/scans/{scan_id}/complete").status_code == 202

    worker = Worker(
        config=cfg,
        storage=fake_storage,
        adapter_factory=lambda _tier_config: _FakeAdapter(),
        jitter=lambda: 0.0,
    )
    assert worker.process_next_job().status == "completed"
    usage = auth_client.get("/usage", params={"scan_id": scan_id}).json()
    assert usage[0]["estimated_cost_usd"] > 0.00001

    blocked = auth_client.post(
        "/scans",
        data={
            "location": "fridge",
            "video_name": "second.mp4",
            "content_type": "video/mp4",
        },
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "scan_budget_exhausted"
