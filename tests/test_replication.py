"""Phase R1 — logical replication tests.

Covers: spawn (lineage, hereditary budgets, caps), funding (staging,
whitelist, human approval → child credit, idempotency), health transitions
(DEGRADED/DEAD without revival), prune (terminal + fail-closed), and the
operator-gated API surface.
"""

import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from fastapi.testclient import TestClient
from solders.pubkey import Pubkey

from database import get_db, init_db
from agents_store import (
    DEFAULT_AGENT_ID,
    ensure_agents_schema,
    get_agent,
    seed_default_agent_if_needed,
    update_agent,
)
import replication
from replication import (
    _resolve_child_by_funding_address,
    apply_child_funding,
    child_funding_address,
    fund_child,
    health_check_child,
    lineage_summary,
    list_child_events,
    prune_child,
    spawn_child,
)
from wallet import agent_wallet

OPERATOR_HEADERS = {"X-Operator-Token": "test-operator-token"}


@pytest.fixture(autouse=True)
def _setup_lineage_env(monkeypatch):
    init_db()
    # create_agent refuses real-money adapters; replication tests run on the
    # MockLedger exactly like the rest of the suite (staging stays the same).
    from finance.mock_ledger import MockLedger
    import agents_store

    monkeypatch.setattr(agents_store, "get_finance_adapter", lambda: MockLedger())
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        seed_default_agent_if_needed(cursor)
        replication.ensure_replication_schema(cursor)
        cursor.execute("DELETE FROM replication_children")
        cursor.execute("DELETE FROM child_lifecycle_events")
        cursor.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM whitelisted_addresses")
        conn.commit()
    # Fresh, well-funded, alive parent for every test.
    update_agent(
        DEFAULT_AGENT_ID,
        {
            "usdc_balance": 50.0,
            "sol_balance": 2.5,
            "transfer_spent": 0.0,
            "compute_spent": 0.0,
            "total_spent": 0.0,
            "is_paused": 0,
            "is_killed": 0,
            "status": "ALIVE",
        },
    )
    yield


def _spawn(name: str = "trabalhador", **kwargs):
    return spawn_child(
        name,
        kwargs.pop("genesis_prompt", "Missão: executar tarefas e remeter lucro."),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Spawn & lineage
# ---------------------------------------------------------------------------

def test_spawn_creates_child_with_valid_wallet_and_lineage():
    child = _spawn(budget_multiplier=0.5)
    assert child["parent_id"] == DEFAULT_AGENT_ID
    assert child["generation"] == 1

    agent = get_agent(child["agent_id"])
    assert agent and agent["name"] == "trabalhador"
    # The child's dedicated funding address must be a real, base58-valid
    # Solana pubkey (mock public_key labels are intentionally not).
    Pubkey.from_string(child_funding_address(child["agent_id"]))

    # Hereditary budgets: parent defaults (5/3/10) × 0.5
    assert abs(agent["budget_per_tx_usd"] - 2.5) < 1e-6
    assert abs(agent["budget_hourly_usd"] - 1.5) < 1e-6
    assert abs(agent["budget_daily_usd"] - 5.0) < 1e-6

    row = replication.get_child(child["agent_id"])
    assert row["status"] == "SPAWNED"
    events = list_child_events(child["agent_id"])
    assert any(e["to_state"] == "SPAWNED" for e in events)


def test_siblings_share_generation_and_caps_are_enforced():
    c1 = _spawn("a1")
    c2 = _spawn("a2")
    assert c1["generation"] == 1 and c2["generation"] == 1

    # Grandchild: gen 2 (cap default = 2) — allowed.
    grandchild = spawn_child("neto", "gen2", parent_id=c1["agent_id"])
    assert grandchild["generation"] == 2

    # Great-grandchild would be gen 3 → blocked.
    with pytest.raises(ValueError, match="Maximum generation"):
        spawn_child("bisneto", "gen3", parent_id=grandchild["agent_id"])

    # max_children (default 3): prune one to free capacity, then fill the rest.
    prune_child(c2["agent_id"], "teste")
    _spawn("a3")
    _spawn("a4")
    with pytest.raises(ValueError, match="Active children cap"):
        _spawn("a5")


def test_spawn_requires_live_parent():
    update_agent(DEFAULT_AGENT_ID, {"is_killed": 1, "status": "KILLED"})
    with pytest.raises(ValueError, match="DEACTIVATED"):
        _spawn("orfao")


# ---------------------------------------------------------------------------
# Funding: staging → human approval → child credit (exactly once)
# ---------------------------------------------------------------------------

def test_fund_child_stages_whitelisted_fund_child_tx():
    child = _spawn()
    update_agent(child["agent_id"], {"usdc_balance": 0.0})

    tx = fund_child(DEFAULT_AGENT_ID, child["agent_id"], 1.0)
    assert tx["tx_type"] == "FUND_CHILD"
    assert tx["recipient"] == child_funding_address(child["agent_id"])
    # Status may already be READY/COMPLETED if the autonomous executor ran
    # (it shares the test DB when DEVNET_AUTONOMOUS_EXECUTION=true in .env).
    assert tx["status"] in ("PENDING_APPROVAL", "READY", "COMPLETED")

    with get_db() as conn:
        row = conn.execute(
            "SELECT label FROM whitelisted_addresses WHERE address = ?",
            (tx["recipient"],),
        ).fetchone()
    assert row and child["agent_id"] in row["label"]

    # Lifecycle: SPAWNED → FUNDING while awaiting the human.
    assert replication.get_child(child["agent_id"])["status"] == "FUNDING"

    # Cross-lineage funding is impossible (child belongs to another parent).
    # Runs BEFORE the cap test: a guardrail block auto-pauses the agent by
    # design, so the cap check must be the last thing this test does.
    other = _spawn("outro")
    with pytest.raises(ValueError, match="belong"):
        fund_child(other["agent_id"], child["agent_id"], 1.0)

    # Over the parent's per-tx cap → guardrails block (and auto-pause).
    with pytest.raises(ValueError, match="guardrails"):
        fund_child(DEFAULT_AGENT_ID, child["agent_id"], 50.0)


def test_approval_credits_child_exactly_once():
    child = _spawn()
    update_agent(child["agent_id"], {"usdc_balance": 0.0})
    parent_before = get_agent(DEFAULT_AGENT_ID)["usdc_balance"]

    tx = fund_child(DEFAULT_AGENT_ID, child["agent_id"], 1.5)
    updated = agent_wallet.execute_approved_transaction(tx["id"])
    assert updated["status"] == "COMPLETED"
    assert get_agent(DEFAULT_AGENT_ID)["usdc_balance"] == pytest.approx(parent_before - 1.5)

    resolved = _resolve_child_by_funding_address(updated["recipient"])
    assert resolved == child["agent_id"]

    first = apply_child_funding({**updated, "child_id": resolved})
    assert first["credited"] == pytest.approx(1.5)
    assert get_agent(child["agent_id"])["usdc_balance"] == pytest.approx(1.5)
    assert replication.get_child(child["agent_id"])["status"] == "ALIVE"

    # Replay protection: second application is a no-op.
    second = apply_child_funding({**updated, "child_id": resolved})
    assert second.get("already_credited") is True
    assert get_agent(child["agent_id"])["usdc_balance"] == pytest.approx(1.5)

    with get_db() as conn:
        rows = conn.execute(
            "SELECT COUNT(*) AS c FROM economy_ledger"
            " WHERE agent_id = ? AND entry_type = 'FUNDING_RECEIVED'",
            (child["agent_id"],),
        ).fetchone()
    assert rows["c"] == 1


def test_api_approve_endpoint_credits_child_end_to_end():
    from main import app

    client = TestClient(app)
    child = _spawn()
    update_agent(child["agent_id"], {"usdc_balance": 0.0})

    tx = fund_child(DEFAULT_AGENT_ID, child["agent_id"], 1.0)

    # Operator-gated: no token → 401.
    denied = client.post("/api/approve-tx", json={"transaction_id": tx["id"]})
    assert denied.status_code == 401

    ok = client.post(
        "/api/approve-tx", json={"transaction_id": tx["id"]}, headers=OPERATOR_HEADERS
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["funding_credit"]["child_id"] == child["agent_id"]
    assert body["funding_credit"]["credited"] == pytest.approx(1.0)
    assert get_agent(child["agent_id"])["usdc_balance"] == pytest.approx(1.0)

    # Replication endpoints are operator-gated too.
    assert client.get("/api/replication/children").status_code == 200
    assert client.post(
        "/api/replication/children",
        json={"parent_id": DEFAULT_AGENT_ID, "name": "x", "genesis_prompt": "y"},
    ).status_code == 401


# ---------------------------------------------------------------------------
# Health & prune: degrade, die, never revive, terminal removal
# ---------------------------------------------------------------------------

def test_health_degrades_and_dies_without_revival():
    child = _spawn()
    cid = child["agent_id"]

    update_agent(cid, {"usdc_balance": 1.0})  # < 25% of the 10 USDC endowment
    health = health_check_child(cid)
    assert health["lifecycle_status"] == "DEGRADED" and health["healthy"] is False

    update_agent(cid, {"usdc_balance": 0.0})
    health = health_check_child(cid)
    assert health["lifecycle_status"] == "DEAD" and health["healthy"] is False

    # Invariant: money reappearing never revives a DEAD child.
    update_agent(cid, {"usdc_balance": 5.0})
    health = health_check_child(cid)
    assert health["lifecycle_status"] == "DEAD"


def test_prune_is_terminal_and_fail_closed():
    child = _spawn()
    cid = child["agent_id"]

    result = prune_child(cid, "desligamento")
    assert result["pruned"] is True
    assert replication.get_child(cid)["status"] == "PRUNED"
    assert get_agent(cid)["is_killed"] == 1

    # Pruned children can never receive funding again.
    with pytest.raises(ValueError, match="invariant"):
        fund_child(DEFAULT_AGENT_ID, cid, 1.0)

    # Prune is idempotent.
    again = prune_child(cid, "repetido")
    assert again.get("already_pruned") is True

    # Pruned capacity is freed for new lineage.
    assert _spawn("substituto")["generation"] == 1


# ---------------------------------------------------------------------------
# Lineage summary
# ---------------------------------------------------------------------------

def test_lineage_summary_reports_caps_and_counts():
    c1 = _spawn("a")
    _spawn("b")
    prune_child(c1["agent_id"], "cleanup")
    summary = lineage_summary(DEFAULT_AGENT_ID)
    assert summary["parent_id"] == DEFAULT_AGENT_ID
    assert summary["active_children"] == 1
    assert summary["by_status"].get("PRUNED") == 1
    assert summary["caps"] == {"max_children": 3, "max_generation": 2}