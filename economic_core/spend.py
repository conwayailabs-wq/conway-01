"""
economic_core/spend.py
======================
Automaton alignment, Fase A — UNIFIED spend tracker.

Single append-only ledger of every real cost the agent incurs
(cognitive/inference, tool execution, on-chain fees), replacing the
scattered per-subsystem counters. Ports the automaton
`agent/spend-tracker.ts` design.

INVARIANTS:
  - amount MUST be > 0 (ValueError otherwise — spending is explicit).
  - Append-only: rows are never updated/deleted except by prune().
  - Fail-closed: DB errors return recorded=False / 0.0, never crash.
  - Solana-only scope; no chain/signing here — this is accounting.
"""
from __future__ import annotations

import json as _json
import logging
import math
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from database import get_db

_log = logging.getLogger(__name__)

# Spend categories (automaton SpendCategory parity + Solana legs).
CATEGORY_INFERENCE = "inference"
CATEGORY_TOOL = "tool_execution"
CATEGORY_ONCHAIN_FEE = "onchain_fee"
CATEGORY_GAS_REFILL = "gas_refill"

KNOWN_CATEGORIES = frozenset({
    CATEGORY_INFERENCE,
    CATEGORY_TOOL,
    CATEGORY_ONCHAIN_FEE,
    CATEGORY_GAS_REFILL,
})

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS unified_spend_ledger (
    id          TEXT PRIMARY KEY,
    task_id     TEXT NOT NULL DEFAULT '',
    category    TEXT NOT NULL,
    amount_usd  REAL NOT NULL CHECK(amount_usd > 0),
    agent_id    TEXT NOT NULL DEFAULT 'conway-01',
    metadata    TEXT NOT NULL DEFAULT '{}',
    recorded_at REAL NOT NULL
);
"""

_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_spend_ledger_cat_time
    ON unified_spend_ledger(category, recorded_at);
"""

_CREATE_TIME_INDEX = "CREATE INDEX IF NOT EXISTS idx_spend_ledger_recorded_at ON unified_spend_ledger(recorded_at);"

# Bound the table (automaton prunes; keeps recent history only).
PRUNE_KEEP_ROWS = 10_000


def ensure_spend_schema(cursor=None) -> None:
    """Idempotently create the unified spend ledger table + indexes."""
    if cursor is not None:
        cursor.execute(_CREATE_TABLE)
        cursor.execute(_CREATE_INDEX)
        cursor.execute(_CREATE_TIME_INDEX)
        return
    with get_db() as conn:
        conn.execute(_CREATE_TABLE)
        conn.execute(_CREATE_INDEX)
        conn.execute(_CREATE_TIME_INDEX)
        conn.commit()


@dataclass
class SpendEntry:
    id: str
    task_id: str
    category: str
    amount_usd: float
    agent_id: str
    metadata: Dict[str, Any]
    recorded_at: float
    recorded: bool = True  # False when fail-closed (not persisted)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def record_spend(
    category: str,
    amount_usd: float,
    task_id: str = "",
    agent_id: str = "conway-01",
    metadata: Optional[Dict[str, Any]] = None,
) -> SpendEntry:
    """Append one spend row. Fail-closed: DB errors yield recorded=False."""
    if isinstance(amount_usd, bool):
        raise ValueError(f"Spend amount must be finite and positive, got {amount_usd!r}.")
    raw_amount = float(amount_usd)
    if not math.isfinite(raw_amount) or raw_amount <= 0:
        raise ValueError(f"Spend amount must be finite and positive, got {amount_usd!r}.")
    amount = round(raw_amount, 8)
    if amount <= 0:
        raise ValueError(f"Spend amount must be positive, got {amount_usd!r}.")
    if not isinstance(category, str) or not category.strip():
        raise ValueError("Spend category is required.")

    entry = SpendEntry(
        id=f"spend_{uuid.uuid4().hex[:12]}",
        task_id=task_id if isinstance(task_id, str) else "",
        category=category.strip(),
        amount_usd=amount,
        agent_id=agent_id if isinstance(agent_id, str) and agent_id else "conway-01",
        metadata=dict(metadata) if isinstance(metadata, dict) else {},
        recorded_at=time.time(),
        recorded=True,
    )
    try:
        with get_db() as conn:
            cur = conn.cursor()
            ensure_spend_schema(cur)
            cur.execute(
                "INSERT INTO unified_spend_ledger (id, task_id, category,"
                " amount_usd, agent_id, metadata, recorded_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    entry.id, entry.task_id, entry.category,
                    entry.amount_usd, entry.agent_id,
                    _json.dumps(entry.metadata, sort_keys=True),
                    entry.recorded_at,
                ),
            )
            cur.execute(
                "DELETE FROM unified_spend_ledger WHERE id IN ("
                " SELECT id FROM unified_spend_ledger"
                " ORDER BY recorded_at DESC LIMIT -1 OFFSET ?)",
                (PRUNE_KEEP_ROWS,),
            )
            conn.commit()
    except Exception as exc:  # noqa: BLE001 — fail-closed accounting
        _log.warning("spend.record_spend failed (fail-closed): %s", exc)
        entry.recorded = False
    return entry


def spend_since(
    category: str,
    window_seconds: float,
    agent_id: Optional[str] = None,
    *,
    raise_on_error: bool = False,
) -> float:
    """Total USD spent in a category over the trailing window.

    Returns 0.0 on DB error for read-only telemetry unless raise_on_error=True
    (used by check_limit so DB failures fail closed).
    """
    try:
        cutoff = time.time() - max(0.0, float(window_seconds))
        with get_db() as conn:
            ensure_spend_schema(conn.cursor())
            if agent_id:
                row = conn.execute(
                    "SELECT COALESCE(SUM(amount_usd), 0.0) AS t"
                    " FROM unified_spend_ledger"
                    " WHERE category = ? AND recorded_at >= ?"
                    " AND agent_id = ?",
                    (category, cutoff, agent_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COALESCE(SUM(amount_usd), 0.0) AS t"
                    " FROM unified_spend_ledger"
                    " WHERE category = ? AND recorded_at >= ?",
                    (category, cutoff),
                ).fetchone()
        return float((row["t"] if row else 0.0) or 0.0)
    except Exception as exc:  # noqa: BLE001 — fail-closed when gating
        _log.warning("spend.spend_since failed: %s", exc)
        if raise_on_error:
            raise
        return 0.0


def total_since(window_seconds: float, agent_id: Optional[str] = None) -> float:
    """Total USD spent across ALL categories over the trailing window."""
    try:
        cutoff = time.time() - max(0.0, float(window_seconds))
        with get_db() as conn:
            ensure_spend_schema(conn.cursor())
            if agent_id:
                row = conn.execute(
                    "SELECT COALESCE(SUM(amount_usd), 0.0) AS t"
                    " FROM unified_spend_ledger"
                    " WHERE recorded_at >= ? AND agent_id = ?",
                    (cutoff, agent_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COALESCE(SUM(amount_usd), 0.0) AS t"
                    " FROM unified_spend_ledger WHERE recorded_at >= ?",
                    (cutoff,),
                ).fetchone()
        return float((row["t"] if row else 0.0) or 0.0)
    except Exception as exc:  # noqa: BLE001 — fail-closed accounting
        _log.warning("spend.total_since failed (fail-closed): %s", exc)
        return 0.0


def spend_by_category(
    window_seconds: float,
    agent_id: Optional[str] = None,
) -> Dict[str, float]:
    """Per-category totals over the trailing window. Fail-closed {}."""
    try:
        cutoff = time.time() - max(0.0, float(window_seconds))
        with get_db() as conn:
            ensure_spend_schema(conn.cursor())
            if agent_id:
                rows = conn.execute(
                    "SELECT category, COALESCE(SUM(amount_usd), 0.0) AS t"
                    " FROM unified_spend_ledger"
                    " WHERE recorded_at >= ? AND agent_id = ?"
                    " GROUP BY category",
                    (cutoff, agent_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT category, COALESCE(SUM(amount_usd), 0.0) AS t"
                    " FROM unified_spend_ledger WHERE recorded_at >= ?"
                    " GROUP BY category",
                    (cutoff,),
                ).fetchall()
        return {str(r["category"]): float(r["t"] or 0.0) for r in rows}
    except Exception as exc:  # noqa: BLE001 — fail-closed accounting
        _log.warning("spend.spend_by_category failed (fail-closed): %s", exc)
        return {}


def _spend_caps_usd() -> Dict[str, float]:
    """Read hourly/daily/per-payment caps from config (hermetic fallback)."""
    try:
        from config import config as _cfg
    except Exception:  # noqa: BLE001
        _cfg = None  # type: ignore[assignment]

    def _f(name: str, default: float) -> float:
        try:
            return float(getattr(_cfg, name, default))
        except (TypeError, ValueError):
            return default

    per_tx = _f("PER_TX_LIMIT_USD", 5.00)
    hourly = _f("HOURLY_LIMIT_USD", 3.00)
    daily = _f("DAILY_LIMIT_USD", 10.00)
    quarantine = _f("AUTONOMOUS_QUARANTINE_USDC", 0.02)
    per_payment = min(per_tx, quarantine) if quarantine > 0 else per_tx
    return {
        "per_tx": per_tx, "hourly_transfer": hourly,
        "daily_transfer": daily, "per_payment": per_payment,
    }


def check_limit(
    amount_usd: float,
    category: str = CATEGORY_INFERENCE,
    agent_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Pre-spend gate (Automaton spend-tracker.ts checkLimit parity)."""
    try:
        raw_amount = float(amount_usd)
    except (TypeError, ValueError):
        return {"allowed": False, "reason": "invalid amount",
                "hourly_spent": 0.0, "daily_spent": 0.0,
                "limit_hourly": 0.0, "limit_daily": 0.0}
    if not math.isfinite(raw_amount) or raw_amount <= 0:
        return {"allowed": False, "reason": "invalid amount",
                "hourly_spent": 0.0, "daily_spent": 0.0,
                "limit_hourly": 0.0, "limit_daily": 0.0}
    amount = round(raw_amount, 8)
    cat = (category or "").strip()
    if amount <= 0 or cat not in KNOWN_CATEGORIES:
        return {"allowed": False, "reason": f"invalid {cat!r}/{amount_usd!r}",
                "hourly_spent": 0.0, "daily_spent": 0.0,
                "limit_hourly": 0.0, "limit_daily": 0.0}
    try:
        caps = _spend_caps_usd()
        if cat == CATEGORY_ONCHAIN_FEE:
            lh, ld = caps["hourly_transfer"], caps["daily_transfer"]
            pp = caps["per_payment"]
            if amount > pp:
                return {"allowed": False,
                        "reason": f"Per-payment cap {amount}>{pp} ({cat})",
                        "hourly_spent": spend_since(cat, 3600.0, agent_id),
                        "daily_spent": spend_since(cat, 86400.0, agent_id),
                        "limit_hourly": lh, "limit_daily": ld}
        elif cat in (CATEGORY_TOOL, CATEGORY_GAS_REFILL):
            pp = caps["per_payment"]
            lh, ld = pp * 10.0, pp * 50.0
        else:
            ld = caps["daily_transfer"]
            lh = round(ld / 6.0, 8)
        hs = spend_since(cat, 3600.0, agent_id, raise_on_error=True)
        ds = spend_since(cat, 86400.0, agent_id, raise_on_error=True)
        if hs + amount > lh:
            return {"allowed": False,
                    "reason": f"Hourly cap {hs}+{amount}>{lh} ({cat})",
                    "hourly_spent": hs, "daily_spent": ds,
                    "limit_hourly": lh, "limit_daily": ld}
        if ds + amount > ld:
            return {"allowed": False,
                    "reason": f"Daily cap {ds}+{amount}>{ld} ({cat})",
                    "hourly_spent": hs, "daily_spent": ds,
                    "limit_hourly": lh, "limit_daily": ld}
        return {"allowed": True, "reason": "within caps",
                "hourly_spent": hs, "daily_spent": ds,
                "limit_hourly": lh, "limit_daily": ld}
    except Exception as exc:  # noqa: BLE001 — gate never crashes
        _log.warning("spend.check_limit deny (fail-closed): %s", exc)
        return {"allowed": False, "reason": f"gate error: {exc}",
                "hourly_spent": 0.0, "daily_spent": 0.0,
                "limit_hourly": 0.0, "limit_daily": 0.0}


def recent_spends(
    limit: int = 50,
    category: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Most recent spend rows (audit visibility). Fail-closed []."""
    try:
        lim = max(1, min(int(limit), 500))
        with get_db() as conn:
            ensure_spend_schema(conn.cursor())
            if category:
                rows = conn.execute(
                    "SELECT * FROM unified_spend_ledger WHERE category = ?"
                    " ORDER BY recorded_at DESC LIMIT ?",
                    (category, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM unified_spend_ledger"
                    " ORDER BY recorded_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["metadata"] = _json.loads(d.get("metadata") or "{}")
            except Exception:  # noqa: BLE001 — never break audit reads
                d["metadata"] = {}
            out.append(d)
        return out
    except Exception as exc:  # noqa: BLE001 — fail-closed accounting
        _log.warning("spend.recent_spends failed (fail-closed): %s", exc)
        return []

