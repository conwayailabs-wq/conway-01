"""L-1: an LLM-chosen USDC transfer in the legacy agent.py pipeline must never
be staged READY (auto-executable) — not even with MAINNET_AUTOMATON_MODE on."""
import json

from config import config
from database import init_db, get_db, update_agent_state
from llm.models import LLMResponse
from agent import conway_agent
import agent as agent_module


class _TransferPlanProvider:
    def generate_completion(self, system_prompt, user_prompt, response_format=None):
        plan = {
            "steps": [{"description": "send funds", "tool_name": "SolanaUSDCTransferTool",
                       "estimated_cost": 2.005}],
            "client_fee_usd": 0.0,
            "transfer_amount_usd": 2.0,
        }
        return LLMResponse(content=json.dumps(plan), provider="mock", model="mock",
                           input_tokens=1, output_tokens=1, total_tokens=2,
                           latency=0.0, calculated_cost_usd=0.0)


def test_llm_transfer_never_staged_ready_in_automaton_mode(monkeypatch):
    init_db()
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.commit()
    update_agent_state({"energy": 100.0, "usdc_balance": 50.0, "sol_balance": 2.5,
                        "is_paused": 0, "is_killed": 0, "status": "ALIVE"})
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    monkeypatch.setattr(agent_module, "get_llm_provider", lambda: _TransferPlanProvider())

    conway_agent.run_entire_task("pay the partner 2 USDC")

    with get_db() as conn:
        statuses = [r["status"] for r in conn.execute(
            "SELECT status FROM transactions WHERE tx_type = 'USDC_TRANSFER'").fetchall()]
    assert all(s == "PENDING_APPROVAL" for s in statuses), statuses
