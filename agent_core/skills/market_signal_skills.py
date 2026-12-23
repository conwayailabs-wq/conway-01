"""
agent_core/skills/market_signal_skills.py
=========================================
Advisory market signals (e.g. from TauricResearch/TradingAgents).

TradingAgents runs OUTSIDE the agent (its own venv, operator-scheduled; see
scripts/tradingagents_signal_runner.py). Only its final rating plus a short
summary reach this DB, through the operator-side `record_market_signal`
(scripts/import_market_signal.py). The agent gets ONE read-only tool:

  read_market_signal — latest stored signal for an asset. No network, no LLM,
  no wallet. The result is advice for observations/briefings, never a trade
  instruction: nothing in the codebase maps a rating to an order.

The summary is derived from external content (news, Reddit, StockTwits), so it
is checked against the full injection pattern set on import AND on read.
"""
from __future__ import annotations

import datetime as _dt
import re
import time
from typing import Any, Dict, Optional

from database import get_db
from agent_core.injection_defense import OVERRIDE_PATTERNS
from agent_core.skills.registry import Skill, SkillRegistry

RATINGS = frozenset({"BUY", "OVERWEIGHT", "HOLD", "UNDERWEIGHT", "SELL", "REVIEW"})
DEFAULT_ASSET = "SOL-USD"
SUMMARY_MAX_CHARS = 500
STALE_AFTER_DAYS = 3
ADVISORY_NOTE = "Advisory research signal only; never a trade instruction."

_ASSET_RE = re.compile(r"^[A-Z0-9]{1,10}(-[A-Z]{3,4})?$")
_SOURCE_RE = re.compile(r"^[a-z0-9_.-]{1,40}$")
# Control characters except tab/newline; invisible format characters are
# already caught by the injection patterns (they refuse the summary).
_CONTROL_RE = re.compile(r"[\x01-\x08\x0b-\x1f\x7f]")


class MarketSignalError(ValueError):
    """An operator-supplied signal failed validation (nothing was stored)."""


def ensure_market_signals_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS market_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset TEXT NOT NULL,
            as_of TEXT NOT NULL,
            rating TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '',
            duration_s REAL,
            imported_at REAL NOT NULL,
            UNIQUE(asset, as_of, source)
        )
        """
    )


def _has_injection(text: str) -> bool:
    return any(p.search(text) for p in OVERRIDE_PATTERNS)


def _normalize_asset(asset: Any) -> str:
    value = str(asset or "").strip().upper()
    if not _ASSET_RE.match(value):
        raise MarketSignalError(f"invalid asset symbol: {value[:20]!r}")
    return value


def record_market_signal(
    *,
    asset: str,
    as_of: str,
    rating: str,
    summary: str = "",
    source: str = "tradingagents",
    model: str = "",
    duration_s: Optional[float] = None,
) -> Dict[str, Any]:
    """Operator-side writer (NOT an agent tool). Validates everything and
    stores one row per (asset, as_of, source); a re-import replaces it.
    Raises MarketSignalError and stores nothing on any invalid field."""
    asset = _normalize_asset(asset)
    try:
        day = _dt.date.fromisoformat(str(as_of).strip())
    except ValueError as exc:
        raise MarketSignalError(f"as_of must be YYYY-MM-DD: {str(as_of)[:20]!r}") from exc
    if day > _dt.datetime.now(_dt.timezone.utc).date() + _dt.timedelta(days=1):
        raise MarketSignalError("as_of is in the future")
    rating_n = str(rating or "").strip().upper()
    if rating_n not in RATINGS:
        raise MarketSignalError(f"rating must be one of {sorted(RATINGS)}")
    source = str(source or "").strip().lower()
    if not _SOURCE_RE.match(source):
        raise MarketSignalError("invalid source label")
    if not isinstance(summary, str):
        raise MarketSignalError("summary must be a string")
    summary = _CONTROL_RE.sub(" ", summary).strip()[:SUMMARY_MAX_CHARS]
    model = _CONTROL_RE.sub(" ", str(model or "")).strip()[:80]
    if _has_injection(summary) or _has_injection(model):
        raise MarketSignalError("summary/model contains prompt-injection markers; refused")
    if duration_s is not None:
        duration_s = float(duration_s)
        if not duration_s >= 0:  # also rejects NaN
            raise MarketSignalError("duration_s must be >= 0")

    with get_db() as conn:
        cur = conn.cursor()
        ensure_market_signals_schema(cur)
        cur.execute(
            """
            INSERT INTO market_signals (asset, as_of, rating, summary, source, model, duration_s, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(asset, as_of, source) DO UPDATE SET
                rating = excluded.rating, summary = excluded.summary, model = excluded.model,
                duration_s = excluded.duration_s, imported_at = excluded.imported_at
            """,
            (asset, day.isoformat(), rating_n, summary, source, model, duration_s, time.time()),
        )
        conn.commit()
    return {"status": "STORED", "asset": asset, "as_of": day.isoformat(), "rating": rating_n,
            "source": source}


def _handler_read_market_signal(args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        asset = _normalize_asset(args.get("asset") or DEFAULT_ASSET)
    except MarketSignalError as exc:
        return {"error": str(exc)}

    with get_db() as conn:
        cur = conn.cursor()
        ensure_market_signals_schema(cur)
        row = cur.execute(
            "SELECT asset, as_of, rating, summary, source, model FROM market_signals "
            "WHERE asset = ? ORDER BY as_of DESC, imported_at DESC LIMIT 1",
            (asset,),
        ).fetchone()
    if not row:
        # Not an error: the task should not fail because no signal exists yet.
        return {"status": "NO_SIGNAL", "asset": asset, "note": ADVISORY_NOTE}

    summary = row["summary"] or ""
    hidden = _has_injection(summary)  # rows written before/around the import check
    try:
        age_days = (_dt.datetime.now(_dt.timezone.utc).date() - _dt.date.fromisoformat(row["as_of"])).days
    except ValueError:
        age_days = None
    return {
        "status": "OK",
        "asset": row["asset"],
        "as_of": row["as_of"],
        "rating": row["rating"],
        "summary": "" if hidden else summary,
        "summary_hidden": hidden,
        "source": row["source"],
        "model": row["model"],
        "age_days": age_days,
        "stale": age_days is None or age_days > STALE_AFTER_DAYS,
        "note": ADVISORY_NOTE,
    }


def register_market_signal_skills() -> None:
    """Register read_market_signal into the global registry (idempotent)."""
    registry = SkillRegistry()
    if registry.get_skill("read_market_signal"):
        return
    registry.register(Skill(
        name="read_market_signal",
        version="1.0.0",
        description="Reads the latest stored advisory market rating (BUY..SELL) "
                    "for an asset, default SOL-USD. Read-only; not a trade order.",
        input_schema={
            "type": "object",
            "properties": {"asset": {"type": "string"}},
            "required": [],
        },
        output_schema={"type": "object"},
        timeout_sec=5.0,
        permissions=["db_read"],
        handler=_handler_read_market_signal,
    ))
