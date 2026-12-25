"""
economic_core/position_monitor.py — Phase SURVIVAL-3: take-profit + stop-loss.

    The agent now HOLDS JUP (bought 1.02938 @ ~$0.2426). Without an exit plan
it is just a bag-holder. This module closes the loop: cost basis tracking,
live PnL, and SELL proposals through the SAME gated pipeline.

Fail-closed everywhere: no basis = no action; no price = no action;
no balance = no action; gate checks re-run at execution time.
"""
from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Optional

from config import config
from database import get_db, log_audit


def _table() -> None:
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS position_exits (
                id          TEXT PRIMARY KEY,
                mint        TEXT NOT NULL,
                reason      TEXT NOT NULL,
                pnl_pct     REAL NOT NULL,
                created_at  REAL NOT NULL
            )
            """
        )
        conn.commit()


def get_cost_basis(mint: str, agent_id: str = "conway-01") -> Optional[Dict[str, Any]]:
    """Weighted-average cost basis from EXECUTED buy proposals for a mint."""
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT amount_usdc, price_usd FROM trade_proposals "
                "WHERE agent_id = ? AND mint = ? AND status = 'EXECUTED' "
                "AND action = 'BUY_MEMECOIN'",
                (agent_id, mint),
            ).fetchall()
    except Exception:
        return None
    if not rows:
        return None
    total_usdc = sum(float(r[0] or 0) for r in rows)
    if total_usdc <= 0:
        return None
    total_tokens = sum(
        (float(r[0] or 0) / float(r[1])) for r in rows if float(r[1] or 0) > 0
    )
    if total_tokens <= 0:
        return None
    return {
        "total_usdc_in": total_usdc,
        "total_tokens": total_tokens,
        "avg_price": total_usdc / total_tokens,
        "buys": len(rows),
    }


def get_token_balance(mint: str) -> float:
    """Live SPL token balance of the agent wallet (RPC, read-only).

    FIXED: always query the RPC directly first — the finance adapter does not
    implement get_token_balance for the mainnet solana adapter and silently
    returns 0, which causes the position monitor to report no_balance for all
    positions and never trigger TP/SL exits.
    """
    try:
        import json
        import urllib.request

        body = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "getTokenAccountsByOwner",
            "params": [
                config.MAINNET_SIGNER_PUBKEY,
                {"mint": mint},
                {"encoding": "jsonParsed"},
            ],
        }).encode()
        req = urllib.request.Request(
            config.SOLANA_RPC_URL, data=body,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
        if data.get("error"):
            raise RuntimeError(f"RPC error: {data['error']}")
        total = 0.0
        for a in (data.get("result") or {}).get("value", []):
            amt = a["account"]["data"]["parsed"]["info"]["tokenAmount"]
            total += float(amt.get("uiAmount") or 0.0)
        return total
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"get_token_balance RPC failed: {_e}")
    # Fallback: try the finance adapter
    try:
        from finance import get_finance_adapter

        adapter = get_finance_adapter()
        if hasattr(adapter, "get_token_balance"):
            return float(adapter.get_token_balance(mint) or 0.0)
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"get_token_balance adapter failed: {_e}")
    return 0.0


def get_live_price(mint: str) -> float:
    """Live USD price via skills layer (Jupiter -> DexScreener fallback)."""
    try:
        from skills.memecoins.tools import fetch_token_price

        px = fetch_token_price(mint)
        if isinstance(px, dict) and "error" not in px:
            return float(px.get("price_usd", 0) or 0.0)
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return 0.0


def check_position(mint: str, agent_id: str = "conway-01") -> Dict[str, Any]:
    """
    Avalia uma posição aberta: HOLD / TAKE_PROFIT / STOP_LOSS.

    Matemática correta:
      - avg_price  = total_usdc_investido / total_tokens_comprados (weighted avg)
      - live_price = preço atual em USD via Jupiter/DexScreener
      - pnl_pct    = (live_price - avg_price) / avg_price * 100
      - pnl_usd    = (live_price - avg_price) * balance_atual
                   = ganho/perda REAL baseado em tokens ainda em carteira

    Proteções:
      - Sanity check: valor atual > 50x investido → preço suspeito → HOLD
      - Dust floor: valor < $0.10 → não paga o gas da venda → HOLD
      - Anti-loop: mesmo mint não pode receber SELL a cada 60s
    """
    try:
        basis = get_cost_basis(mint, agent_id)
        if not basis:
            return {"action": "HOLD", "reason": "no_cost_basis"}

        avg_price = float(basis["avg_price"])
        if not math.isfinite(avg_price) or avg_price <= 0:
            return {"action": "HOLD", "reason": "invalid_avg_price"}

        # Preço ATUAL (live) — não o preço de compra
        live_price = get_live_price(mint)
        if not math.isfinite(live_price) or live_price <= 0:
            return {"action": "HOLD", "reason": "no_live_price"}

        # Saldo atual de tokens na carteira
        balance = get_token_balance(mint)
        if not math.isfinite(balance) or balance <= 0:
            return {"action": "HOLD", "reason": "no_balance"}

        # ── Cálculo de P&L correto ────────────────────────────────────────────
        # Quanto valem os tokens que ainda tenho, ao preço ATUAL
        value_usdc = balance * live_price

        # Quanto custariam esses tokens ao meu preço médio de entrada
        cost_of_current_balance = avg_price * balance

        # Lucro/Perda real: diferença de preço × quantidade atual
        pnl_usd = (live_price - avg_price) * balance
        pnl_pct = (live_price - avg_price) / avg_price * 100.0

        # ── Sanity check: preço absurdo = não vende ────────────────────────────
        # Se valor atual for > 50x o custo de todas as compras = feed corrompido
        total_cost = float(basis.get("total_usdc_in") or cost_of_current_balance)
        if total_cost > 0 and value_usdc > total_cost * 50:
            import logging
            logging.getLogger("conway.position").warning(
                "[PNL_SANITY] %s value_usdc=%.4f >> total_cost=%.4f (%.0fx) — preço suspeito, HOLD",
                mint[:14], value_usdc, total_cost, value_usdc / total_cost
            )
            return {"action": "HOLD", "reason": f"price_sanity_fail:value${value_usdc:.2f}>50x_cost${total_cost:.2f}"}

        take     = float(getattr(config, "TRADING_TAKE_PROFIT_PCT",
                         getattr(config, "TAKE_PROFIT_PCT", 20.0)) or 20.0)
        stop     = -abs(float(getattr(config, "TRADING_STOP_LOSS_PCT",
                         getattr(config, "STOP_LOSS_PCT", 15.0)) or 15.0))
        # Mínimo em USD para take-profit (garante que cobre gas)
        take_min_usd = 0.05  # mínimo 0.05 USDC de lucro real para fechar

        info = {
            "mint":            mint,
            "avg_price":       round(avg_price, 8),
            "live_price":      round(live_price, 8),
            "balance":         round(balance, 4),
            "value_usdc":      round(value_usdc, 6),
            "cost_basis_usdc": round(cost_of_current_balance, 6),
            "total_invested":  round(total_cost, 6),
            "pnl_usd":         round(pnl_usd, 6),
            "pnl_pct":         round(pnl_pct, 2),
            "take_profit_pct": take,
            "stop_loss_pct":   stop,
        }

        import logging
        log = logging.getLogger("conway.position")
        log.info(
            "[PNL] %s | entry=%.8f live=%.8f | bal=%.2f | "
            "pnl=%.2f%% ($%.4f) | TP>=+%.0f%% SL<=%.0f%%",
            mint[:14], avg_price, live_price, balance,
            pnl_pct, pnl_usd, take, stop
        )

        # ── Dust floor ────────────────────────────────────────────────────────
        _dust_floor = 0.05  # 0.05 USDC mínimo para vender (cobre gas)
        if value_usdc < _dust_floor:
            return {**info, "action": "HOLD",
                    "reason": f"dust:${value_usdc:.6f}<${_dust_floor}"}

        # ── Trailing sell (se habilitado) ─────────────────────────────────────
        if getattr(config, "TRAILING_SELL_ENABLED", False):
            tmin = float(getattr(config, "TRAILING_SELL_MIN_GAIN_PCT", 25.0) or 25.0)
            tmax = float(getattr(config, "TRAILING_SELL_PARTIAL_THRESHOLD_PCT", 50.0) or 50.0)
            if pnl_pct >= tmax:
                return {**info, "action": "TRAILING_SELL_FULL",
                        "reason": f"pnl {pnl_pct:.1f}%>={tmax:.0f}% trailing full"}
            if pnl_pct >= tmin:
                return {**info, "action": "TRAILING_SELL_PARTIAL",
                        "reason": f"pnl {pnl_pct:.1f}%>={tmin:.0f}% trailing partial"}

        # ── Take-Profit: lucro % E lucro USD mínimo ───────────────────────────
        # Ambas as condições devem ser verdadeiras para evitar falsos positivos
        if pnl_pct >= take and pnl_usd >= take_min_usd:
            return {**info, "action": "TAKE_PROFIT",
                    "reason": f"TP: pnl={pnl_pct:.1f}% (${pnl_usd:.4f}) >= +{take:.0f}% e >= ${take_min_usd}"}

        # ── Stop-Loss ─────────────────────────────────────────────────────────
        if pnl_pct <= stop:
            return {**info, "action": "STOP_LOSS",
                    "reason": f"SL: pnl={pnl_pct:.1f}% <= {stop:.0f}%"}

        return {**info, "action": "HOLD",
                "reason": f"inside band: {pnl_pct:.1f}% (${pnl_usd:.4f})"}

    except Exception as exc:
        return {"action": "HOLD", "reason": f"monitor_error:{str(exc)[:100]}"}




def stage_sell_proposal(
    mint: str,
    info: Dict[str, Any],
    agent_id: str = "conway-01",
    sell_fraction: float = 1.0,
) -> Dict[str, Any]:
    """Stage a SELL (mint -> USDC) proposal through the standard pipeline.

    `sell_fraction` in (0, 1] liquidates that share of the position: a full exit
    passes 1.0 (the default, so every pre-existing caller behaves exactly as
    before) while a trailing PARTIAL exit passes
    TRAILING_SELL_PARTIAL_FRACTION. The value is clamped into (0, 1] — a
    fraction of 0 would stage nothing and >1 would ask the chain for more tokens
    than the wallet holds. An unusable value falls back to 1.0 (a full exit is
    the behaviour every caller already had).
    """
    import uuid

    try:
        fraction = float(sell_fraction)
    except (TypeError, ValueError):
        fraction = 1.0
    fraction = min(1.0, max(0.0, fraction))
    if fraction <= 0.0:
        return {"proposed": False, "reason": "zero_fraction"}

    _table()
    # Ensure the trade_proposals schema BEFORE any guard reads it (forensic
    # 2026-09-19). trading_engine owns that table and creates it lazily via
    # _ensure_table(), which this function used to call only just before the
    # INSERT — i.e. AFTER the dust-floor early return and AFTER the
    # dedupe/backoff SELECTs. On a database without the table (fresh install, a
    # restored older snapshot, or a test's temp DB) every read raised, the
    # exception was swallowed by the debug handler below, and the anti-storm
    # guards SILENTLY vanished: no dedupe, no backoff, one SELL attempt per
    # cycle forever — precisely the 27-attempts/24h storm this code exists to
    # stop. Best-effort: a schema failure must never make this function raise.
    try:
        from economic_core.trading_engine import _ensure_table as _ensure_proposals_table

        _ensure_proposals_table()
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    raw_val = info.get("value_usdc", 0) if isinstance(info, dict) else 0
    if isinstance(raw_val, bool):
        return {"proposed": False, "reason": "zero_value"}
    try:
        value = float(raw_val or 0.0)
    except (TypeError, ValueError):
        return {"proposed": False, "reason": "zero_value"}
    if not math.isfinite(value) or value <= 0.0:
        return {"proposed": False, "reason": "zero_value"}

    # SELL is never capped at the max-BUY size: it returns capital instead of
    # spending it. The staged amount is the share of the real position being
    # liquidated (fraction 1.0 = full exit, the historical behaviour).
    amount = round(value * fraction, 6)
    if amount <= 0:
        return {"proposed": False, "reason": "zero_value"}

    # Anti-storm (forensic 2026-09-19). This function INSERTs into
    # trade_proposals directly, so it used to bypass every propose_trade gate.
    # A FAILED/REJECTED exit was therefore re-staged on every cycle forever:
    # the live DB showed 27 SELL_TOKEN attempts in 24h for the SAME two mints
    # (~one pair every 5-8 min), each burning a Jupiter quote and a broadcast
    # attempt. Two guards, both read-only:
    #   1. dust floor — a position that cannot pay for its own exit is held;
    #   2. retry backoff — no new attempt within SELL_RETRY_BACKOFF_SECONDS,
    #      whatever the previous outcome was (READY/PENDING keep the old dedupe).
    min_sell = float(getattr(config, "TRADING_MIN_SELL_SOL", 0.005) or 0.0)
    # The floor applies to the amount actually being liquidated, not to the whole
    # position: a partial exit small enough to be eaten by AMM costs must not be
    # staged either.
    if min_sell > 0 and amount < min_sell:
        log_audit(
            "SELL_SKIPPED_DUST", "INFO",
            f"[SURVIVAL-3] SELL {mint[:12]} skipped: staging {amount:.6f} SOL "
            f"({fraction:.0%} of {value:.6f} SOL) < dust floor {min_sell:.4f} SOL "
            f"(exit would cost more than it returns).",
            details={"mint": mint, "value_sol": value, "amount_sol": amount,
                     "sell_fraction": fraction, "dust_floor_sol": min_sell},
        )
        return {"proposed": False, "reason": "below_dust_floor",
                "value_sol": value, "amount_sol": amount, "dust_floor_sol": min_sell}

    backoff = float(getattr(config, "SELL_RETRY_BACKOFF_SECONDS", 3600) or 0.0)
    try:
        with get_db() as conn:
            dup = conn.execute(
                "SELECT id FROM trade_proposals WHERE agent_id = ? AND mint = ? "
                "AND action = 'SELL_TOKEN' AND status IN ('READY','PENDING_APPROVAL')",
                (agent_id, mint),
            ).fetchone()
        if dup:
            return {"proposed": False, "reason": "sell_already_staged"}
        # Guard: DEAD TOKEN — never re-stage a position already written off as
        # having zero liquidity. Without this guard the monitor would re-stage
        # the sell every cycle (every 5 min) forever after the first write-off.
        with get_db() as conn:
            dead = conn.execute(
                "SELECT id FROM trade_proposals WHERE agent_id = ? AND mint = ? "
                "AND action = 'SELL_TOKEN' AND status = 'DEAD_TOKEN_WRITEOFF' LIMIT 1",
                (agent_id, mint),
            ).fetchone()
        if dead:
            return {"proposed": False, "reason": "dead_token_writeoff"}
        if backoff > 0:
            with get_db() as conn:
                recent = conn.execute(
                    "SELECT id, status, created_at FROM trade_proposals "
                    "WHERE agent_id = ? AND mint = ? AND action = 'SELL_TOKEN' "
                    "AND created_at > ? ORDER BY created_at DESC LIMIT 1",
                    (agent_id, mint, time.time() - backoff),
                ).fetchone()
            if recent:
                return {"proposed": False, "reason": "sell_retry_backoff",
                        "last_status": recent[1],
                        "retry_in_seconds": round(
                            backoff - (time.time() - float(recent[2])), 1)}
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    pid = f"sel_{uuid.uuid4().hex[:12]}"
    now = time.time()
    if getattr(config, "TRADING_AUTO_EXECUTE", False):
        status = "READY"
    else:
        status = "PENDING_APPROVAL"
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, "
                "risk_score, price_usd, amount_usdc, status, metadata, created_at) "
                "VALUES (?, ?, ?, 'SELL_TOKEN', 'SAFE', 10.0, ?, ?, ?, '{}', ?)",
                (pid, agent_id, mint, float(info.get("live_price", 0) or 0),
                 amount, status, now),
            )
            conn.commit()
            conn.execute(
                "INSERT OR IGNORE INTO position_exits "
                "(id, mint, reason, pnl_pct, created_at) VALUES (?, ?, ?, ?, ?)",
                (pid, mint, str(info.get("reason", "")),
                 float(info.get("pnl_pct", 0) or 0), now),
            )
            conn.commit()
    except Exception as exc:
        return {"proposed": False, "reason": f"db_error: {str(exc)[:100]}"}
    log_audit(
        "SELL_PROPOSED", "INFO",
        f"[SURVIVAL-3] Agent {agent_id} staged SELL {mint[:12]} "
        f"({info.get('reason')}, value~${amount:.4f}, {fraction:.0%} of position) — {status}.",
        details={"id": pid, "mint": mint, "pnl_pct": info.get("pnl_pct"),
                 "amount_usdc": amount, "position_usdc": value,
                 "sell_fraction": fraction, "action": info.get("action"),
                 "status": status},
    )
    return {"proposed": True, "proposal_id": pid, "status": status,
            "sell_fraction": fraction, "amount_usdc": amount, **info}


#: Exit actions this driver actually executes. TRAILING_SELL_* are returned by
#: check_position() when the operator enables trailing exits, but they were
#: MISSING from the old two-item allow-list — so the monitor did nothing for
#: them. Worse, the trailing bands shadow the 8% TAKE_PROFIT threshold, so
#: turning the feature on silently SUPPRESSED a profitable exit instead of
#: improving it (forensic 2026-09-19).
_EXIT_ACTIONS = (
    "TAKE_PROFIT",
    "STOP_LOSS",
    "TRAILING_SELL_FULL",
    "TRAILING_SELL_PARTIAL",
)


def _exit_fraction(action: str) -> float:
    """Share of the position a given exit action must liquidate (fail-closed).

    Resolved from config at CALL time (never at import) so an operator change or
    a test monkeypatch takes effect immediately. Anything that is not an
    explicit partial exit liquidates the whole position.
    """
    if action == "TRAILING_SELL_PARTIAL":
        try:
            return float(getattr(config, "TRAILING_SELL_PARTIAL_FRACTION", 0.5))
        except (TypeError, ValueError):
            return 0.5
    return 1.0


def run_position_monitor_safe(agent_id: str = "conway-01") -> Dict[str, Any]:
    """Check all EXECUTED buy positions, stage exits when thresholds hit."""
    out: Dict[str, Any] = {"checked": [], "exits": []}
    try:
        active_mints = []
        try:
            with get_db() as conn:
                rows = conn.execute(
                    "SELECT DISTINCT mint FROM trade_proposals "
                    "WHERE agent_id = ? AND status = 'EXECUTED' AND action = 'BUY_MEMECOIN'",
                    (agent_id,)
                ).fetchall()
                active_mints = [r[0] for r in rows if r[0]]
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed db error in monitor: {_e}")
        
        for mint in active_mints:
            chk = check_position(mint, agent_id)
            out["checked"].append({
                "mint": mint[:12], "action": chk.get("action"),
                "pnl_pct": chk.get("pnl_pct"), "reason": chk.get("reason"),
            })
            action = chk.get("action")
            if action in _EXIT_ACTIONS:
                out["exits"].append(
                    stage_sell_proposal(
                        mint, chk, agent_id, sell_fraction=_exit_fraction(action)
                    )
                )
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)[:150]
    return out


__all__ = [
    "get_cost_basis", "get_token_balance", "get_live_price",
    "check_position", "stage_sell_proposal", "run_position_monitor_safe",
]
