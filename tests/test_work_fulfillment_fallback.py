"""2026-11-27: after two refusals from the primary model, one last attempt runs on
WORK_FULFILLMENT_FALLBACK_MODEL; if that also refuses, the order is released."""
import json

import pytest

from database import init_db
from payment_service.work_orders import create_paid_work_order, get_order

import agent_core.work_fulfillment as wf

REFUSAL = ("I cannot provide information on how to create or use a specific Solana protocol, "
           "especially one that may be used for illicit activities. Is there anything else I can help you with?")


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    init_db()
    from config import config
    monkeypatch.setattr(config, "WORK_FULFILLMENT_ENABLED", True, raising=False)


def _sig(i):
    return f"test_sig_fallback_{i}_" + "c" * 20


def test_fallback_model_answers_after_two_refusals(monkeypatch):
    from config import config
    monkeypatch.setattr(config, "WORK_FULFILLMENT_FALLBACK_MODEL", "qwen2.5:3b", raising=False)
    calls = []

    def fake(prompt, system_prompt=None, model=None):
        calls.append(model)
        return "TOKEN-2022 ANALYSIS OK" if model == "qwen2.5:3b" else REFUSAL

    monkeypatch.setattr(wf, "_run_ollama", fake)
    order = create_paid_work_order("Specify SPL Token-2022 architecture", 0.10, _sig(1))
    counts = wf.process_pending_orders(limit=1)
    assert counts["delivered"] == 1
    assert json.loads(get_order(order["id"])["result"])["analysis"] == "TOKEN-2022 ANALYSIS OK"
    assert calls == [None, None, "qwen2.5:3b"]


def test_fallback_refusal_still_releases_without_delivery(monkeypatch):
    from config import config
    monkeypatch.setattr(config, "WORK_FULFILLMENT_FALLBACK_MODEL", "qwen2.5:3b", raising=False)
    monkeypatch.setattr(wf, "_run_ollama", lambda prompt, system_prompt=None, model=None: REFUSAL)
    order = create_paid_work_order("Specify SPL Token-2022 architecture", 0.10, _sig(2))
    counts = wf.process_pending_orders(limit=3)
    assert counts == {"claimed": 1, "delivered": 0, "failed": 1}
    assert get_order(order["id"])["status"] == "FAILED"


def test_no_fallback_configured_keeps_two_attempts(monkeypatch):
    from config import config
    monkeypatch.setattr(config, "WORK_FULFILLMENT_FALLBACK_MODEL", "", raising=False)
    calls = []
    monkeypatch.setattr(wf, "_run_ollama", lambda p: calls.append(p) or REFUSAL)
    order = create_paid_work_order("Specify SPL Token-2022 architecture", 0.10, _sig(3))
    wf.process_pending_orders(limit=1)
    assert len(calls) == 2
    assert get_order(order["id"])["status"] == "FAILED"

