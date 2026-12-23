"""Block 7 — economics observability FROM THE RECONCILIATION (no estimates).

Separates REVENUE / COST / FEES / P&L / CAPITAL / RESERVE / RUNWAY per channel
(SERVICES, TRADING, ARBITRAGE, TOKEN, OTHER) using only the latest on-chain
reconciliation and the agent DB. Values that need a historical price are
"UNKNOWN" — never zero, never profit. Read-only; no network.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict

UNKNOWN = "UNKNOWN"


def _latest_run() -> Dict[str, Any]:
    from database import get_db

    with get_db() as conn:
        row = conn.execute("SELECT run_id, created_at, summary_json FROM onchain_reconciliation_runs "
                           "ORDER BY created_at DESC LIMIT 1").fetchone()
    if not row:
        return {}
    return {"run_id": row[0], "created_at": row[1], "summary": json.loads(row[2] or "{}")}


def _fees_by_purpose_lamports() -> Dict[str, int]:
    from database import get_db

    with get_db() as conn:
        rows = conn.execute("SELECT purpose, SUM(fee_lamports), MIN(block_time), MAX(block_time) FROM onchain_tx_ledger "
                            "GROUP BY purpose").fetchall()
    return {r[0]: {"lamports": int(r[1] or 0), "first": r[2], "last": r[3]} for r in rows}


def economics_report() -> Dict[str, Any]:
    from config import config
    from finance.reconciliation_state import current_state

    run = _latest_run()
    if not run:
        return {"status": "UNRECONCILED", "reason": "no reconciliation run; numbers unavailable"}
    s = run["summary"]
    tr = s.get("trading", {})
    fees = _fees_by_purpose_lamports()
    sol = lambda lam: round(lam / 1e9, 9)  # noqa: E731
    fee_sol = {k: sol(v["lamports"]) for k, v in fees.items()}
    total_fee_lamports = sum(v["lamports"] for v in fees.values())
    bal = s.get("balance", {})
    sol_now = (bal.get("onchain_now_lamports") or 0) / 1e9
    usdc_now = (bal.get("onchain_now_usdc_raw") or 0) / 1e6
    reserve = float(getattr(config, "GAS_MIN_RESERVE_SOL", 0.0) or 0.0)

    # SOL runway from the measured network-fee burn (no price needed)
    times = [v["first"] for v in fees.values() if v["first"]] + [v["last"] for v in fees.values() if v["last"]]
    span_days = (max(times) - min(times)) / 86400 if len(times) >= 2 and max(times) > min(times) else 0
    burn_per_day = (total_fee_lamports / 1e9) / span_days if span_days else 0
    runway_sol_days = round((sol_now - reserve) / burn_per_day, 1) if burn_per_day > 0 else UNKNOWN

    services_revenue = float(s.get("revenue_confirmed_usdc") or 0.0)
    channels = {
        "SERVICES": {"revenue_usdc_confirmed": services_revenue,
                     "revenue_unverified_records": len(s.get("revenue_unknown") or []),
                     "costs_network_sol": 0.0},
        "TRADING": {"revenue": "trading volume is not revenue",
                    "realized_pnl_sol": tr.get("realized_sol"), "realized_pnl_usdc": tr.get("realized_usdc"),
                    "unknown_realized_sells": tr.get("unknown_realized_sells"), "open_positions": tr.get("open_positions"),
                    "unrealized_pnl": UNKNOWN, "network_fees_sol": fee_sol.get("TRADING", 0.0),
                    "capital_consumed": tr.get("capital_consumed"), "capital_returned": tr.get("capital_returned")},
        "ARBITRAGE": {"onchain_operations": 0, "realized_pnl": 0.0 if "ARBITRAGE" not in fees else UNKNOWN},
        "TOKEN": {"launches": (s.get("purpose") or {}).get("TOKEN_LAUNCH", 0), "revenue_confirmed": 0.0,
                  "network_fees_sol": fee_sol.get("TOKEN_LAUNCH", 0.0)},
        "OTHER": {"conversions_sol_usdc": (s.get("purpose") or {}).get("CONVERSION_SOL_USDC", 0),
                  "memo_anchor_fees_sol": fee_sol.get("NETWORK_FEE_ONLY", 0.0),
                  "unsolicited_token_arrivals": (s.get("purpose") or {}).get("UNSOLICITED_TOKEN_IN", 0)},
    }
    proven = [k for k, v in channels.items() if (v.get("revenue_usdc_confirmed") or 0) > 0
              or (isinstance(v.get("realized_pnl_usdc"), (int, float)) and v["realized_pnl_usdc"] > 0)]
    net_known_usdc = round(services_revenue + float(tr.get("realized_usdc") or 0.0), 6)
    net_known_sol = round(float(tr.get("realized_sol") or 0.0) - total_fee_lamports / 1e9, 9)
    wd = s.get("withdrawals_usdc", {})
    return {
        "reconciliation": current_state(),
        "run_id": run["run_id"],
        "REVENUE": {"confirmed_usdc": services_revenue, "by_channel": {k: v.get("revenue_usdc_confirmed", 0.0)
                                                                        for k, v in channels.items()}},
        "COST": {"network_fees_sol_total": sol(total_fee_lamports), "network_fees_sol_by_purpose": fee_sol,
                 "llm_cost": "local Ollama: no metered spend (electricity/hardware not measured)"},
        "TRADING_PNL": {"realized_sol": tr.get("realized_sol"), "realized_usdc": tr.get("realized_usdc"),
                        "unrealized": UNKNOWN, "unknown_items": (tr.get("unknown_realized_sells") or 0) + (tr.get("open_positions") or 0)},
        "NET_PROFIT": {"proven_usdc_part": net_known_usdc, "proven_sol_part": net_known_sol,
                       "total_usd": UNKNOWN, "note": "SOL and USDC cannot be summed without a historical price"},
        "CAPITAL": {"in": s.get("capital_in"), "withdrawn_as_capital_usdc": wd.get("CAPITAL"),
                    "withdrawn_as_profit_usdc": wd.get("PROFIT"), "onchain_now": {"SOL": sol_now, "USDC": usdc_now}},
        "RESERVE": {"min_sol": reserve, "available_sol_above_reserve": round(max(0.0, sol_now - reserve), 9),
                    "available_usdc": usdc_now},
        "RUNWAY": {"sol_days_at_measured_fee_burn": runway_sol_days, "usd": UNKNOWN},
        "CHANNELS": channels,
        "CHANNELS_WITH_PROVEN_POSITIVE_RESULT": proven,
        "generated_at": time.time(),
    }


__all__ = ["economics_report", "UNKNOWN"]
