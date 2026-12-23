"""
economic_core/self_improve.py — Phase SI-1: LLM-driven self-improvement.

The agent uses its local LLM (Ollama, loopback-only) to REFLECT on its own
trading performance and propose tuning changes to its own parameters —
automaton-style self-improvement, but under a HARD policy gate:

Safety contract (fail-closed):
  1. Only the whitelisted tunables declared in TUNABLE_BOUNDS may change,
     each with hard numeric bounds (the LLM can NEVER raise risk beyond
     those hard bounds, e.g. it can never push TRADING_MAX_PROPOSE_USDC
     above the 2.00 USDC ceiling declared there — Phase 2A-C05).
  2. Any unknown key, non-numeric value, or out-of-bounds value -> that
     change is rejected; if ALL changes are rejected, nothing is applied.
  3. The LLM call never moves money, never sees private keys, and runs
     against loopback Ollama only (same constraint as llm_adapter).
  4. Runs at most once per SELF_IMPROVE_INTERVAL_SECONDS and is wrapped in
     run_self_improve_safe(): never raises into the autonomy loop.
  5. Every applied change is written to the hash-chained audit log with the
     LLM's reason, so the operator can always answer "why did behavior
     change?".
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
import urllib.request
from typing import Any, Dict, List, Tuple

from config import config
from database import get_db, log_audit

logger = logging.getLogger("economic_core.self_improve")

# ─── Policy gate: the ONLY tunables the LLM may touch, with hard bounds ───
TUNABLE_BOUNDS: Dict[str, Tuple[float, float]] = {
    # per-proposal size: bounded by the boot cap (2.00) for aggressive scalping
    "TRADING_MAX_PROPOSE_USDC": (0.05, 2.00),
    # exit discipline: TP between 2% and 50%, SL between -50% and -5%.
    "TAKE_PROFIT_PCT": (2.0, 50.0),
    "STOP_LOSS_PCT": (-50.0, -5.0),
    # Absolute TP in USD for micro-scalping
    "TAKE_PROFIT_MIN_USD": (0.10, 5.00),
    # per-mint cooldown: between 2 min and 2 h for fast scalping.
    "TRADING_MINT_COOLDOWN_SECONDS": (120.0, 7200.0),
}

# SI-1: risk tunables may only move in the conservative direction relative
# to the operator baseline snapshotted once at import (no upward ratchet).
# +1 = value may not exceed baseline; -1 = value may not go below baseline.
_RISK_DIRECTION: Dict[str, int] = {
    "TRADING_MAX_PROPOSE_USDC": +1,
    "STOP_LOSS_PCT": -1,
    "TRADING_MINT_COOLDOWN_SECONDS": -1,
}
_OPERATOR_BASELINE: Dict[str, float] = {
    k: float(getattr(config, k)) for k in _RISK_DIRECTION if hasattr(config, k)
}

_STATE_TABLE = """
CREATE TABLE IF NOT EXISTS self_improve_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL
)
"""


def _state_get(key: str, default: str = "") -> str:
    try:
        with get_db() as conn:
            conn.execute(_STATE_TABLE)
            row = conn.execute(
                "SELECT value FROM self_improve_state WHERE key = ?", (key,)
            ).fetchone()
        return row[0] if row else default
    except Exception:
        return default


def _state_set(key: str, value: str) -> None:
    try:
        with get_db() as conn:
            conn.execute(_STATE_TABLE)
            conn.execute(
                "INSERT INTO self_improve_state (key, value, updated_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, value, time.time()),
            )
            conn.commit()
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


# ─── 1. Performance digest: what actually happened (read-only) ────────────


def collect_performance_digest(agent_id: str = "conway-01",
                               limit: int = 50) -> Dict[str, Any]:
    """Aggregate recent trading performance for reflection. Never raises."""
    digest: Dict[str, Any] = {
        "proposals": 0, "executed": 0, "failed": 0, "quarantined": 0,
        "exits": [], "win_loss": None, "top_failed_mints": [],
        "window_hours": 48,
    }
    try:
        since = time.time() - 48 * 3600.0
        with get_db() as conn:
            rows = conn.execute(
                "SELECT status, mint, verdict FROM trade_proposals "
                "WHERE agent_id = ? AND created_at >= ? "
                "ORDER BY created_at DESC LIMIT ?",
                (agent_id, since, max(1, int(limit))),
            ).fetchall()
        counts: Dict[str, int] = {}
        fail_mints: Dict[str, int] = {}
        for status, mint, _verdict in rows:
            counts[status] = counts.get(status, 0) + 1
            if status in ("FAILED", "QUARANTINED"):
                fail_mints[mint[:12]] = fail_mints.get(mint[:12], 0) + 1
        digest.update({
            "proposals": len(rows),
            "executed": counts.get("EXECUTED", 0),
            "failed": counts.get("FAILED", 0),
            "quarantined": counts.get("QUARANTINED", 0),
            "top_failed_mints": sorted(
                fail_mints.items(), key=lambda kv: -kv[1])[:5],
        })
        # Position exits are optional: the table may not exist yet. A missing
        # table must NEVER poison the proposals digest above (isolated block).
        try:
            with get_db() as conn:
                exits = conn.execute(
                    "SELECT reason, pnl_pct, mint FROM position_exits "
                    "WHERE created_at >= ? ORDER BY created_at DESC LIMIT 10",
                    (since,),
                ).fetchall()
            digest["exits"] = [
                {"reason": r[0], "pnl_pct": r[1], "mint": (r[2] or "")[:12]}
                for r in exits
            ]
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        wins = sum(1 for e in digest["exits"]
                   if isinstance(e["pnl_pct"], (int, float)) and e["pnl_pct"] > 0)
        losses = sum(1 for e in digest["exits"]
                     if isinstance(e["pnl_pct"], (int, float)) and e["pnl_pct"] <= 0)
        if wins + losses > 0:
            digest["win_loss"] = f"{wins}W/{losses}L"
    except Exception as exc:  # noqa: BLE001 — fail-closed, but never silent
        logger.warning("performance digest query failed: %s", exc)
    return digest


# ─── 2. LLM reflection: propose tuning (loopback-only, zero-cost) ─────────


def ask_llm_for_tuning(digest: Dict[str, Any],
                       timeout: float = 60.0) -> Dict[str, Any]:
    """Ask the local LLM for tuning proposals. Fail-closed: returns {} on
    any error/garbage. Output shape:
      {"changes": {"KEY": value, ...}, "reason": "<brief>"}
    """
    from llm.local_llm_gate import local_llm_endpoint, local_llm_model

    # Project LLM policy: explicit Ollama only (gate); no hardcoded model/URL.
    chat_url = local_llm_endpoint()
    if not chat_url:
        return {}
    model = local_llm_model()
    bounds_desc = "\n".join(
        f"- {k}: allowed range [{lo}, {hi}] (current: {getattr(config, k, '?')})"
        for k, (lo, hi) in TUNABLE_BOUNDS.items()
    )
    system = (
        "You are the self-improvement module of an autonomous Solana trading agent.\n"
        "Based on the performance digest, propose parameter changes to improve survival.\n"
        'Reply ONLY with JSON: {"changes": {"KEY": number}, "reason": "brief"}\n'
        "Only these keys are accepted:\n" + bounds_desc +
        "\nRules: propose NOTHING (empty changes) if performance is fine. "
        "Be conservative: more failures -> smaller size + longer cooldown; "
        "stop-losses hit -> reduce size or widen SL toward -10. "
        "Never exceed allowed ranges."
    )
    user = "Performance digest (last 48h):\n" + json.dumps(digest, default=str)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user[:4000]},
        ],
        "max_tokens": 120,
        "temperature": 0.1,
        "stream": False,
    }
    try:
        req = urllib.request.Request(
            chat_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer ollama"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        start, end = content.find("{"), content.rfind("}")
        if start < 0 or end <= start:
            return {}
        parsed = json.loads(content[start:end + 1])
        if not isinstance(parsed.get("changes"), dict):
            return {}
        # Normalize LLM output shapes: some models emit {"KEY": 0.1}, others
        # {"KEY": {"value": 0.1}}. Flatten to the numeric form; anything that
        # is not resolvable to a number is dropped (the policy gate would
        # reject it anyway).
        flat: Dict[str, Any] = {}
        for key, val in parsed["changes"].items():
            if isinstance(val, dict):
                val = val.get("value")
            if isinstance(val, bool):
                continue
            if isinstance(val, (int, float)):
                flat[str(key)] = val
        if not flat:
            return {}
        parsed["changes"] = flat
        return parsed
    except Exception as exc:  # noqa: BLE001 — fail-closed
        logger.warning("self-improve LLM call failed (non-fatal): %s", exc)
        return {}


# ─── 3. Policy gate: validate every change against hard bounds ────────────


def validate_tunables(changes: Dict[str, Any]) -> Tuple[Dict[str, float],
                                                        List[str]]:
    """Returns (accepted: {key: value}, rejected: [reasons]).
    Fail-closed: unknown keys, non-numeric and out-of-range values are
    rejected (never silently clamped into range)."""
    accepted: Dict[str, float] = {}
    rejected: List[str] = []
    for key, val in (changes or {}).items():
        if key not in TUNABLE_BOUNDS:
            rejected.append(f"{key}: not whitelisted")
            continue
        if isinstance(val, bool):
            rejected.append(f"{key}: boolean value {val!r}")
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            rejected.append(f"{key}: non-numeric value {val!r}")
            continue
        if not math.isfinite(num):
            rejected.append(f"{key}: non-finite value {val!r}")
            continue
        lo, hi = TUNABLE_BOUNDS[key]
        if not (lo <= num <= hi):
            rejected.append(f"{key}: {num} outside [{lo}, {hi}]")
            continue
        if key in _RISK_DIRECTION:
            base = _OPERATOR_BASELINE.get(key)
            if base is None or not (
                    (num <= base) if _RISK_DIRECTION[key] > 0 else (num >= base)):
                rejected.append(f"{key}: {num} looser than operator baseline {base}")
                continue
        accepted[key] = num
    return accepted, rejected


def apply_tunables(accepted: Dict[str, float], reason: str,
                   agent_id: str = "conway-01") -> List[str]:
    """Apply validated changes to the live config singleton + audit."""
    applied: List[str] = []
    for key, num in (accepted or {}).items():
        try:
            old = getattr(config, key)
            setattr(config, key, num)
            applied.append(f"{key}: {old} -> {num}")
            _state_set(f"tunable.{key}", json.dumps(num))
        except Exception:
            continue
    if applied:
        try:
            log_audit(
                "SELF_IMPROVE", "INFO",
                f"Applied {len(applied)} tuning change(s)",
                {"changes": applied, "llm_reason": str(reason)[:300],
                 "agent_id": agent_id},
            )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return applied


# ─── 4. Safe entry point: interval-gated, never raises ─────────────────────


def run_self_improve_safe(agent_id: str = "conway-01") -> Dict[str, Any]:
    """Full pipeline, fail-closed end to end. Never raises.

    Interval gate: at most one LLM reflection per
    SELF_IMPROVE_INTERVAL_SECONDS (persisted in DB so restarts respect it).
    """
    out: Dict[str, Any] = {
        "skipped": None, "applied": [], "rejected": [], "reason": "",
    }
    try:
        if not config.SELF_IMPROVE_ENABLED:
            out["skipped"] = "disabled"
            return out

        interval = max(60.0, float(getattr(
            config, "SELF_IMPROVE_INTERVAL_SECONDS", 21600.0)))
        last = float(_state_get("last_run_ts", "0") or 0)
        now = time.time()
        if now - last < interval:
            out["skipped"] = f"cooldown ({int(interval - (now - last))}s left)"
            return out

        # 1. What actually happened (read-only)
        digest = collect_performance_digest(agent_id)
        if digest.get("proposals", 0) == 0:
            out["skipped"] = "no recent trading activity to reflect on"
            _state_set("last_run_ts", str(now))
            return out

        # 2. What the LLM proposes (loopback only)
        proposal = ask_llm_for_tuning(digest)
        changes = proposal.get("changes") if isinstance(proposal, dict) else {}
        if not changes:
            out["skipped"] = "LLM proposed nothing (performance fine)"
            _state_set("last_run_ts", str(now))
            return out

        # 3. Hard policy gate
        accepted, rejected = validate_tunables(changes)
        if not accepted:
            out["skipped"] = "all LLM changes rejected by policy gate"
            out["rejected"] = rejected
            _state_set("last_run_ts", str(now))
            try:
                log_audit("SELF_IMPROVE", "WARN",
                          "All tuning changes rejected by policy gate",
                          {"rejected": rejected, "agent_id": agent_id})
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            return out

        # 4. Apply + audit
        out["applied"] = apply_tunables(
            accepted, proposal.get("reason", ""), agent_id)
        out["rejected"] = rejected
        out["reason"] = str(proposal.get("reason", ""))[:300]
        _state_set("last_run_ts", str(now))
        return out
    except Exception as exc:  # noqa: BLE001 — never crash the autonomy loop
        logger.warning("self-improve pipeline failed (non-fatal): %s", exc)
        out["skipped"] = f"error: {exc}"
        return out
