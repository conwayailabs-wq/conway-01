"""A paid order must not be invoiced with a model refusal (2026-10-14).

Rehearsal: llama3.2:1b answered a paid analysis with "Sinto muito, mas nao
posso..." and the order was DELIVERED and invoiced. A refusal is now retried
once; if the model still refuses, the order goes back to the queue (no
invoice), exactly like a dead LLM."""
import json

import pytest

from database import get_db, init_db
from payment_service.work_orders import create_paid_work_order, get_order

import agent_core.work_fulfillment as wf

REFUSALS = [
    "Sinto muito, mas não posso ajudar com isso.",
    "Desculpe, mas não posso fornecer esse tipo de análise.",
    "I'm sorry, but I can't help with that.",
    "I cannot assist with this request.",
    "As an AI language model, I am unable to provide financial analysis.",
    "Lo siento, pero no puedo ayudar con eso.",
    # 2026-11-27 production refusal that slipped through and was DELIVERED
    "I cannot provide information on how to create or use a specific Solana protocol, "
    "especially one that may be used for illicit activities. Is there anything else I can help you with?",
    "I can't fulfill that request.",
]

ANSWERS = [
    "SOL/USDC: liquidity is deep; I can't guarantee returns, but spreads are tight.",
    "Não posso garantir lucro, mas a pool RAY/SOL tem 2.1M de liquidez e taxa 0.25%.",
    "Resumo: o token tem 3 holders com 80% da oferta. Risco alto.",
    "Sorry state of the market: volume fell 40% this week, funding negative.",
    # review 2026-10-14: disclaimers that open an answer
    "Desculpe, não posso garantir lucros, mas segue a análise: SOL em alta.",
    "I cannot provide financial advice, but here is the analysis: SOL is up.",
    "I can't help but notice SOL broke resistance at 180.",
    "Sorry for the wait - I can't promise returns, but volume doubled.",
    "Sorry for the wait - I can't promise returns. Volume doubled.",
    "Não posso fornecer conselho financeiro, mas o SOL subiu 5%.",
]


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    init_db()
    from config import config
    monkeypatch.setattr(config, "WORK_FULFILLMENT_ENABLED", True, raising=False)


def _sig(i):
    return f"test_sig_refusal_{i}_" + "b" * 20


@pytest.mark.parametrize("text", REFUSALS)
def test_refusals_are_detected(text):
    assert wf._looks_like_refusal(text)


@pytest.mark.parametrize("text", ANSWERS)
def test_real_answers_are_not_refusals(text):
    assert not wf._looks_like_refusal(text)


def test_refusal_then_answer_delivers_the_answer(monkeypatch):
    replies = iter(["Sinto muito, mas não posso ajudar com isso.", "ANALYSIS OK"])
    prompts = []
    monkeypatch.setattr(wf, "_run_ollama", lambda p: prompts.append(p) or next(replies))
    order = create_paid_work_order("analyze SOL", 0.05, _sig(1))
    counts = wf.process_pending_orders(limit=1)
    assert counts["delivered"] == 1
    assert json.loads(get_order(order["id"])["result"])["analysis"] == "ANALYSIS OK"
    assert len(prompts) == 2 and "analyze SOL" in prompts[1]


def test_persistent_refusal_is_released_without_invoice(monkeypatch):
    monkeypatch.setattr(wf, "_run_ollama", lambda p: "I'm sorry, but I can't help with that.")
    sig = _sig(2)
    order = create_paid_work_order("analyze BONK", 0.05, sig)
    counts = wf.process_pending_orders(limit=3)
    assert counts == {"claimed": 1, "delivered": 0, "failed": 1}
    assert get_order(order["id"])["status"] == "FAILED"
    with get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM invoices WHERE idempotency_key = ?",
                            (f"x402_{sig}",)).fetchone()[0] == 0
