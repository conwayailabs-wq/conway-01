"""
economic_core/trade_memory.py — Phase LEARN-1 + BLACKLIST: close the write->recall loop.

O agente APRENDE com cada trade:
  - recall_mint_history(mint): historico de propostas + exits
  - should_skip_mint(mint): True quando o historico diz "nao toca nisso"
  - record_permanent_blacklist(mint, reason, loss_usd): BANE PERMANENTEMENTE
    um mint apos perda real confirmada. Nunca mais sera proposto.
  - is_blacklisted(mint): checado ANTES de qualquer proposta.

All functions never raise (return empty/False on DB error).
"""
from __future__ import annotations

import math
import time
import logging
from typing import Any, Dict, List

from database import get_db

log = logging.getLogger("conway.trade_memory")

PERMANENT_BLACKLIST_LOSS_THRESHOLD_USD = 0.10   # $0.10 -> blacklist permanente


def _ensure_blacklist_table() -> None:
    try:
        with get_db() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS mint_blacklist (
                    mint        TEXT PRIMARY KEY,
                    reason      TEXT NOT NULL,
                    loss_usd    REAL NOT NULL DEFAULT 0.0,
                    blacklisted_at REAL NOT NULL
                )
            """)
            conn.commit()
    except Exception as e:
        log.debug("blacklist table ensure failed: %s", e)


def record_permanent_blacklist(mint: str, reason: str, loss_usd: float = 0.0) -> bool:
    """
    Banir permanentemente um mint. O agente NUNCA mais negocia este token.
    Chame apos perda real confirmada on-chain.
    """
    if not mint or not isinstance(mint, str) or not mint.strip():
        return False
    if isinstance(loss_usd, bool):
        safe_loss = 0.0
    else:
        try:
            loss_val = float(loss_usd)
            safe_loss = loss_val if (math.isfinite(loss_val) and loss_val >= 0.0) else 0.0
        except (TypeError, ValueError):
            safe_loss = 0.0
    _ensure_blacklist_table()
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO mint_blacklist"
                " (mint, reason, loss_usd, blacklisted_at)"
                " VALUES (?, ?, ?, ?)",
                (mint.strip(), (reason or "")[:300], safe_loss, time.time()),
            )
            conn.commit()
        log.warning("[BLACKLIST] Mint banido permanentemente: %s | %s | perda=$%.4f",
                    mint[:20], reason, safe_loss)
        return True
    except Exception as e:
        log.debug("record_permanent_blacklist failed: %s", e)
        return False


def is_blacklisted(mint: str) -> Dict[str, Any]:
    """Verifica se o mint esta na blacklist permanente."""
    if not mint or not isinstance(mint, str):
        return {"blacklisted": False}
    _ensure_blacklist_table()
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT reason, loss_usd, blacklisted_at FROM mint_blacklist WHERE mint = ?",
                (mint.strip(),),
            ).fetchone()
        if row:
            return {
                "blacklisted": True,
                "reason": row[0],
                "loss_usd": row[1],
                "blacklisted_at": row[2],
            }
    except Exception as e:
        log.debug("is_blacklisted query failed: %s", e)
    return {"blacklisted": False}


def get_all_blacklisted() -> List[Dict[str, Any]]:
    """Retorna toda a blacklist permanente."""
    _ensure_blacklist_table()
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT mint, reason, loss_usd, blacklisted_at"
                " FROM mint_blacklist ORDER BY blacklisted_at DESC"
            ).fetchall()
        return [{"mint": r[0], "reason": r[1], "loss_usd": r[2], "at": r[3]}
                for r in rows]
    except Exception:
        return []


def recall_mint_history(mint: str, agent_id: str = "conway-01",
                        limit: int = 10) -> Dict[str, Any]:
    """Past proposals for a mint (newest first). Never raises."""
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT action, verdict, risk_score, amount_usdc, status, created_at "
                "FROM trade_proposals WHERE agent_id = ? AND mint = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (agent_id, mint, max(1, int(limit))),
            ).fetchall()
    except Exception:
        return {"mint": mint, "trades": 0, "history": []}
    hist = [
        {"action": r[0], "verdict": r[1], "risk": r[2], "amount": r[3],
         "status": r[4], "at": r[5]}
        for r in rows
    ]
    fails = sum(1 for h in hist if h["status"] in ("FAILED", "QUARANTINED"))
    return {
        "mint": mint,
        "trades": len(hist),
        "fails": fails,
        "last_status": hist[0]["status"] if hist else None,
        "last_verdict": hist[0]["verdict"] if hist else None,
        "history": hist,
    }


def should_skip_mint(mint: str, agent_id: str = "conway-01") -> Dict[str, Any]:
    """
    True when history says: nao toca neste mint agora.

    Skip signals (qualquer um basta):
      - mint esta na blacklist PERMANENTE (perda real confirmada);
      - ultimo QUARANTINED/FAILED (path de memoria — sobrevive ao cooldown);
      - STOP_LOSS exit existe (sangrou antes);
      - 3+ FAILED no historico (perdedor cronico).
    """
    # PRIORIDADE 0: blacklist permanente (mais rapido, sem RPC)
    bl = is_blacklisted(mint)
    if bl["blacklisted"]:
        return {
            "skip": True,
            "reason": f"BLACKLISTED:{bl['reason']}",
            "permanent": True,
            "loss_usd": bl.get("loss_usd", 0),
        }

    hist = recall_mint_history(mint, agent_id, limit=10)
    if hist["trades"] == 0:
        return {"skip": False, "reason": "no_history"}
    if hist["last_status"] in ("QUARANTINED", "FAILED"):
        return {"skip": True,
                "reason": f"memory:last_{hist['last_status'].lower()}"}
    if hist["fails"] >= 3:
        return {"skip": True,
                "reason": f"memory:chronic_fails_{hist['fails']}"}
    try:
        with get_db() as conn:
            stop = conn.execute(
                "SELECT reason FROM position_exits WHERE mint = ? "
                "AND reason LIKE '%STOP_LOSS%' ORDER BY created_at DESC LIMIT 1",
                (mint,),
            ).fetchone()
        if stop:
            # Auto-blacklist permanente apos stop loss — o agente aprende com a dor
            record_permanent_blacklist(
                mint,
                reason=f"auto_blacklist:stop_loss:{stop[0][:80]}",
                loss_usd=0.0,
            )
            return {"skip": True, "reason": "memory:prior_stop_loss (now blacklisted permanently)"}
    except Exception as _e:
        log.debug("stop_loss query failed: %s", _e)
    return {"skip": False, "reason": "history_clean"}


def recall_recent_exits(agent_id: str = "conway-01",
                        limit: int = 5) -> List[Dict[str, Any]]:
    """Recent TAKE_PROFIT/STOP_LOSS exits (for monitor + reflection)."""
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT mint, reason, pnl_pct, created_at FROM position_exits "
                "ORDER BY created_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
    except Exception:
        return []
    return [{"mint": r[0][:16], "reason": r[1], "pnl": r[2], "at": r[3]}
            for r in rows]


__all__ = [
    "recall_mint_history",
    "should_skip_mint",
    "recall_recent_exits",
    "record_permanent_blacklist",
    "is_blacklisted",
    "get_all_blacklisted",
    "PERMANENT_BLACKLIST_LOSS_THRESHOLD_USD",
]
