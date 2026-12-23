"""
agent_core/colony_governance.py
===============================
Phase R2B — governance decisions executed inside the parent autonomy loop.

Design (maximum caution):
  - DOUBLE-GATED: run_colony_governance_cycle() is a NO-OP unless BOTH
    ``config.COLONY_GOVERNANCE_ENABLED`` and ``config.DEVNET_AUTONOMOUS_EXECUTION``
    are true. A single mis-flag can never activate an absent feature.
  - READS + STAGING ONLY: opening a branch spawns a LOGICAL child row (no money)
    and stages parent→child funding as a FUND_CHILD transaction in the standard
    PENDING_APPROVAL queue. Money moves ONLY when a human approves the queued tx
    (existing human-approval + guardrail path).
  - NEVER auto-prunes: destroying an agent row is a human decision. The cycle
    only records (and WARN-audits) a recommendation.
  - FAIL-SAFE: every sub-step is guarded; a governance failure is logged and
    NEVER crashes the autonomy loop.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Tuple

from agents_store import DEFAULT_AGENT_ID
from config import config
from database import autonomy_kv_get, autonomy_kv_set, log_audit

DEFAULT_GENESIS_PROMPT = (
    "Colony child of {parent_id}. Operate inside your inherited budgets, learn "
    "independently, keep a safety reserve and remit profit to the progenitor. "
    "Survival first: never spend outside whitelist/limits, never request funds "
    "while the family runway is degraded."
)


def _last_spawn_ts(parent_id: str) -> float:
    try:
        raw = autonomy_kv_get(f"colony_spawn_last_{parent_id}")
        return float(raw or 0.0)
    except Exception:
        return 0.0


def _cooldown_ok(parent_id: str) -> Tuple[bool, str]:
    cd = float(getattr(config, "COLONY_SPAWN_COOLDOWN_SECONDS", 86400.0) or 86400.0)
    elapsed = time.time() - _last_spawn_ts(parent_id)
    if elapsed < cd:
        return False, f"spawn cooldown ({cd:.0f}s) not elapsed ({elapsed:.0f}s)"
    return True, ""


def run_colony_governance_cycle(parent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """One governance pass for the parent agent (see module docstring).

    Returns a structured outcome; it never raises and moves no money by itself.
    """
    outcome: Dict[str, Any] = {
        "enabled": False,
        "parent_id": parent_id,
        "at": time.time(),
        "actions": [],
        "skipped": [],
        "colony": None,
        "spawn_decision": None,
    }
    if not (
        getattr(config, "COLONY_GOVERNANCE_ENABLED", False)
        and getattr(config, "DEVNET_AUTONOMOUS_EXECUTION", False)
    ):
        outcome["skipped"].append("colony governance disabled (fail-closed double gate)")
        return outcome

    outcome["enabled"] = True
    from economic_core.business import (
        colony_financial_state,
        should_create_child,
        should_prune_child,
    )
    from replication import fund_child, health_check_child, list_children, spawn_child

    outcome["colony"] = colony_financial_state(parent_id)

    spawn_decision = None
    try:
        spawn_decision = should_create_child(parent_id)
        if not spawn_decision["decision"]:
            outcome["skipped"].append(f"spawn: {spawn_decision['reason']}")
        else:
            ok, why = _cooldown_ok(parent_id)
            if not ok:
                outcome["skipped"].append(f"spawn: {why}")
            else:
                child = spawn_child(
                    name=f"branch-{int(time.time())}",
                    genesis_prompt=DEFAULT_GENESIS_PROMPT.format(parent_id=parent_id),
                    parent_id=parent_id,
                    enforce_business_gate=True,
                )
                seed = float(getattr(config, "REPLICATION_DEFAULT_INITIAL_USDC", 0.0) or 0.0)
                cid = child["agent_id"]  # spawn_child returns the agent dict
                try:
                    staged = fund_child(parent_id=parent_id, child_id=cid, amount=seed)
                    try:
                        autonomy_kv_set(f"colony_spawn_last_{parent_id}", str(time.time()))
                    except Exception as _e:
                        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
                    outcome["actions"].append(
                        {
                            "kind": "SPAWN_STAGED",
                            "child_id": cid,
                            "funding_tx": staged.get("id"),
                            "amount_usd": seed,
                            "status": "AWAITING_HUMAN_APPROVAL",
                        }
                    )
                except Exception as exc:
                    outcome["actions"].append(
                        {
                            "kind": "FUND_STAGING_DENIED",
                            "child_id": cid,
                            "reason": str(exc)[:200],
                        }
                    )
    except Exception as exc:
        outcome["skipped"].append(f"spawn failed (guarded): {str(exc)[:200]}")
    outcome["spawn_decision"] = spawn_decision

    # Never auto-prunes: only health checks + recommendations (destroying an
    # agent row is a human decision).
    try:
        for child in list_children(parent_id=parent_id, only_active=True):
            cid = child["child_id"]
            try:
                health = health_check_child(cid)
                outcome["actions"].append(
                    {"kind": "HEALTH_CHECK", "child_id": cid, "status": health["lifecycle_status"]}
                )
            except Exception as exc:
                outcome["actions"].append(
                    {"kind": "HEALTH_ERROR", "child_id": cid, "detail": str(exc)[:120]}
                )
            try:
                prune = should_prune_child(cid)
                if prune.get("decision"):
                    outcome["actions"].append(
                        {
                            "kind": "PRUNE_RECOMMENDED",
                            "child_id": cid,
                            "reasons": prune.get("reasons", []),
                        }
                    )
                    log_audit(
                        "COLONY_PRUNE_RECOMMENDED",
                        "WARN",
                        f"Recommended pruning {cid}: {prune.get('reasons', [])}",
                        details={"child_id": cid, "prune": prune},
                    )
            except Exception as exc:
                outcome["actions"].append(
                    {"kind": "PRUNE_ERROR", "child_id": cid, "detail": str(exc)[:120]}
                )
    except Exception as exc:
        outcome["skipped"].append(f"stewardship failed (guarded): {str(exc)[:120]}")

    try:
        autonomy_kv_set(
            "colony_reserves",
            json.dumps(
                {
                    "liquid_usdc": (outcome["colony"] or {}).get("liquid_usdc"),
                    "sol_balance": (outcome["colony"] or {}).get("sol_balance"),
                    "members": len((outcome["colony"] or {}).get("members", [])),
                    "governance_at": outcome["at"],
                }
            ),
        )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    log_audit(
        "COLONY_GOVERNANCE",
        "WARN"
        if any(
            a["kind"].startswith(("SPAWN", "PRUNE_REC", "FUND_STAGING_DENIED"))
            for a in outcome["actions"]
        )
        else "INFO",
        f"[R2B] Governance pass: {len(outcome['actions'])} action(s), {len(outcome['skipped'])} skipped.",
        details={
            "parent_id": parent_id,
            "actions": outcome["actions"],
            "skipped": outcome["skipped"],
            "colony_liquid_usdc": (outcome["colony"] or {}).get("liquid_usdc"),
        },
    )
    return outcome


def run_colony_governance_safe(parent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Guarded wrapper for the autonomy loop — never raises, never crashes it."""
    try:
        return run_colony_governance_cycle(parent_id)
    except Exception as exc:  # noqa: BLE001 - the loop must survive any governance bug
        log_audit(
            "COLONY_GOVERNANCE_ERROR",
            "ERROR",
            f"Governance pass crashed (guarded): {exc}",
            details={"parent_id": parent_id},
        )
        return {
            "enabled": False,
            "parent_id": parent_id,
            "at": time.time(),
            "actions": [],
            "skipped": [f"crashed (guarded): {str(exc)[:200]}"],
        }


__all__ = ["run_colony_governance_cycle", "run_colony_governance_safe", "DEFAULT_GENESIS_PROMPT"]