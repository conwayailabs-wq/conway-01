"""Regression tests for Bloco 1 runtime & autonomy bugfixes."""
from __future__ import annotations

import asyncio
import json
import time

from solders.keypair import Keypair
from solders.signature import Signature

from agent_core.context import (
    AgentContext,
    AgentDecision,
    AgentIdentity,
    EconomicSnapshot,
    SurvivalTier,
    TaskContext,
    TurnFinalStatus,
)
from agent_core.core import AgentCore
from agent_core.llm_adapter import (
    LLMExecutionMetadata,
    OllamaProviderAdapter,
    StructuredLLMResponse,
)
from agent_core.mock_decider import MockDecider
from database import get_db, init_db
from payment_service import api as payment_api
from payment_service import reconciliation as rec
from payment_service import work_receipts


def test_get_invoice_payments_converts_sqlite_row():
    """payment_service.api.get_invoice_payments must convert sqlite3.Row to dict."""
    init_db()
    inv_id = "inv_row_fix_test_1"
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO invoices (
                invoice_id, amount, currency, status, created_at,
                payment_network, payment_asset, payment_address,
                expected_amount_base_units, expected_mint, reconciliation_status
            ) VALUES (?, 1.0, 'USDC', 'OPEN', ?, 'solana-devnet', 'USDC', 'Addr1', 1000000, 'Mint1', 'PENDING')
            """,
            (inv_id, now),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO invoice_payments (
                payment_id, invoice_id, signature, amount_base_units, mint,
                sender, recipient, slot, status, detected_at, finalized_at,
                reconciliation_status, error_code, error_message
            ) VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, 'EXACT', ?, NULL, 'RECONCILED', NULL, NULL)
            """,
            ("pay_row_fix_1", inv_id, "Sig" * 20, 1_000_000, "Mint1", now),
        )
        conn.commit()

    resp = payment_api.get_invoice_payments(inv_id, None)
    assert resp.count == 1
    assert resp.payments[0].payment_id == "pay_row_fix_1"
    assert resp.payments[0].sender is None
    assert resp.payments[0].error_code is None


def test_reconcile_payment_closes_self_opened_connection(monkeypatch):
    """reconcile_payment(..., db_conn=None) must close its self-opened connection."""
    import database

    init_db()
    orig_get_db = database.get_db
    close_calls = {"count": 0}
    opened = []

    class _ConnProxy:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, item):
            return getattr(self._inner, item)

        def close(self):
            close_calls["count"] += 1
            return self._inner.close()

    class _Ctx:
        def __enter__(self):
            conn = orig_get_db().__enter__()
            opened.append(conn)
            return _ConnProxy(conn)

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(database, "get_db", lambda: _Ctx())
    monkeypatch.setattr(rec, "_assert_devnet_rpc", lambda *_a, **_kw: None)
    try:
        res = rec.reconcile_payment("inv_missing_close_test", "Sig" * 20, db_conn=None)
        assert res.invoice_status == "NOT_FOUND"
        assert close_calls["count"] == 1
    finally:
        if close_calls["count"] == 0:
            for c in opened:
                c.close()


def test_resolve_treasury_usdc_address_tracks_dynamic_lookup(monkeypatch):
    """Dynamic resolution tracks get_treasury_usdc_address when not monkeypatched."""
    monkeypatch.setattr(rec, "get_treasury_usdc_address", lambda: "DynamicTreasuryATA111111111111111111111111")
    monkeypatch.setattr(rec, "_IMPORT_TREASURY_USDC_ADDRESS", rec.TREASURY_USDC_ADDRESS)
    assert rec._resolve_treasury_usdc_address() == "DynamicTreasuryATA111111111111111111111111"

    monkeypatch.setattr(rec, "TREASURY_USDC_ADDRESS", "ExplicitOverrideATA2222222222222222222222")
    assert rec._resolve_treasury_usdc_address() == "ExplicitOverrideATA2222222222222222222222"


def test_verify_receipt_handles_none_memo():
    """None memo returns False cleanly instead of raising inside startswith."""
    sig = str(Signature.default())
    owner = str(Keypair().pubkey())
    assert work_receipts.verify_receipt(sig, 0.05, owner, None) is False  # type: ignore[arg-type]


def test_cognitive_metrics_nonblocking_rpc_timeout_fallback(monkeypatch):
    """Slow wallet RPC must time out cleanly and fall back to persisted DB state."""
    import threading
    from api import routes_cognitive
    import database
    import wallet

    def _slow_balances():
        time.sleep(2.5)
        return (9.99, 99.99)

    async def _timeout_daemon_probe(fn, timeout):
        done = threading.Event()
        result = {}

        def _worker():
            try:
                result["val"] = fn()
            except Exception as exc:  # noqa: BLE001
                result["err"] = exc
            finally:
                done.set()

        threading.Thread(target=_worker, daemon=True).start()
        if not done.wait(timeout):
            raise TimeoutError("live balance probe timed out")
        if "err" in result:
            raise result["err"]
        return result["val"]

    monkeypatch.setattr(routes_cognitive, "_LIVE_BALANCE_TIMEOUT_SEC", 0.15)
    monkeypatch.setattr(routes_cognitive, "_run_daemon_probe", _timeout_daemon_probe)
    monkeypatch.setattr(
        database,
        "get_agent_state",
        lambda: {"status": "ALIVE", "energy": 88.0, "sol_balance": 0.0115, "usdc_balance": 2.97},
    )
    monkeypatch.setattr(wallet.agent_wallet, "get_balances", _slow_balances)

    t0 = time.time()
    coro = routes_cognitive.cognitive_metrics()
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        out = exc.value
    elapsed = time.time() - t0
    assert elapsed < 1.5
    assert out["live"]["status"] == "ALIVE"
    assert out["live"]["sol_balance"] == 0.0115
    assert out["live"]["usdc_balance"] == 2.97


def test_free_llm_followed_by_mock_decider_does_not_overflow_token_budget():
    """Free Ollama cycles must not exhaust global TokenBudget for subsequent MockDecider cycles."""
    class _HeavyFreeOllama:
        is_free = True

        def decide(self, ctx, schemas, timeout=10.0):
            return StructuredLLMResponse(
                decision=AgentDecision(action="noop", arguments={}, reason="ok"),
                metadata=LLMExecutionMetadata(
                    provider="ollama",
                    model="llama3.2:1b",
                    input_tokens=19_500,
                    output_tokens=500,
                    total_tokens=20_000,
                    estimated_cost=0.0,
                    request_duration=0.1,
                    request_id="req_free_heavy",
                ),
            )

    def _ctx():
        return AgentContext(
            identity=AgentIdentity(agent_id="conway-test"),
            economy=EconomicSnapshot(
                usdc_balance=2.97,
                total_spent=0.0,
                total_revenue=0.0,
                runway_days=30.0,
                survival_tier=SurvivalTier.CRITICAL,
                cognitive_budget_usd=0.05,
            ),
            task=TaskContext(task_id="t_budget_test", description="Heartbeat tick"),
            memory=[],
            soul="Test Soul",
            max_steps=1,
        )

    core = AgentCore(llm_adapter=_HeavyFreeOllama())
    core._token_budget.reset()

    rep_free = core.run_full_turn(_ctx())
    assert rep_free.final_status != TurnFinalStatus.BUDGET_EXHAUSTED

    # Switch to MockDecider as ProductionRunner does on non-LLM ticks
    core._llm_adapter = None
    core._decider = MockDecider()
    rep_mock = core.run_full_turn(_ctx())
    assert rep_mock.termination_reason != "token budget overflow"
    assert rep_mock.final_status != TurnFinalStatus.BUDGET_EXHAUSTED


def test_ollama_prompt_allows_knowledge_query_arguments(monkeypatch):
    """Ollama system prompt must permit query/topic_id for consult_knowledge_library."""
    captured = {}

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "choices": [{
                    "message": {
                        "content": json.dumps({
                            "action": "consult_knowledge_library",
                            "arguments": {"query": "solana rpc"},
                            "reason": "learn rpc",
                        })
                    }
                }],
                "usage": {"prompt_tokens": 100, "completion_tokens": 15, "total_tokens": 115},
            }).encode("utf-8")

    def _fake_urlopen(req, timeout=10.0):
        body = json.loads(req.data.decode("utf-8"))
        captured["system"] = body["messages"][0]["content"]
        return _FakeResp()

    monkeypatch.setattr("agent_core.llm_adapter._loopback_urlopen", _fake_urlopen)

    adapter = OllamaProviderAdapter(model_name="llama3.2:1b", endpoint="http://127.0.0.1:11434/v1/chat/completions")
    ctx = AgentContext(
        identity=AgentIdentity(agent_id="conway-test"),
        economy=EconomicSnapshot(
            usdc_balance=2.97,
            total_spent=0.0,
            total_revenue=0.0,
            runway_days=30.0,
            survival_tier=SurvivalTier.CRITICAL,
            cognitive_budget_usd=0.05,
        ),
        task=TaskContext(task_id="t_prompt_test", description="Scan"),
        memory=[],
        soul="Test",
        max_steps=1,
    )
    schemas = {
        "consult_knowledge_library": {
            "description": "Consult canonical knowledge library",
            "input_schema": {"type": "object", "properties": {"query": {"type": "string"}, "topic_id": {"type": "string"}}},
        }
    }
    resp = adapter.decide(ctx, schemas)
    assert resp.decision.action == "consult_knowledge_library"
    assert 'consult_knowledge_library takes {"query":' in captured["system"]

