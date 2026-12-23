"""
agent_core/skills/earn_skills.py
================================
Phase 37 — Survival Economy Skills.

Gives the agent the ABILITY TO EARN and the ABILITY TO ADAPT:

  Earning (the survival loop):
    - create_service_invoice : open an invoice for deliverable work
    - deliver_work           : formally deliver a work product + issue invoice
    - check_earnings         : read revenue / open invoices / runway

  Adaptation (learning new skills safely):
    - learn_skill            : persist a NEW skill as a DECLARATIVE RECIPE
    - list_skills            : enumerate what the agent can currently do

SECURITY CONTRACT (mirrors agent_core/tools.py):
  - All handlers are LOCAL-DB-ONLY. No network I/O, no signing, no broadcast,
    no wallet access, no shell/exec/eval.
  - Learned skills are DATA, not code: a recipe is a JSON list of steps that
    may ONLY reference ALREADY-REGISTERED skills. The agent cannot invent
    capabilities it does not have — it can only recombine what it has.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List

from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID, get_agent

_SKILL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,30}$")
_MAX_RECIPE_STEPS = 10
_MAX_LEARNED_SKILLS = 100


# ---------------------------------------------------------------------------
# Schema helper (idempotent)
# ---------------------------------------------------------------------------

def ensure_learned_skills_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS learned_skills (
            name        TEXT PRIMARY KEY,
            version     TEXT NOT NULL DEFAULT '1.0.0',
            description TEXT NOT NULL DEFAULT '',
            recipe_json TEXT NOT NULL,
            learned_at  REAL NOT NULL,
            times_used  INTEGER NOT NULL DEFAULT 0
        );
        """
    )


# ---------------------------------------------------------------------------
# Recipe validation + execution (declarative — the safe adaptation mechanism)
# ---------------------------------------------------------------------------

def _validate_recipe(recipe: List[Dict[str, Any]]) -> None:
    if not isinstance(recipe, list) or not recipe:
        raise ValueError("Recipe must be a non-empty list of steps.")
    if len(recipe) > _MAX_RECIPE_STEPS:
        raise ValueError(f"Recipe too large (max {_MAX_RECIPE_STEPS} steps).")
    from agent_core.skills.registry import SkillRegistry
    registry = SkillRegistry()
    for i, step in enumerate(recipe):
        if not isinstance(step, dict) or "skill" not in step:
            raise ValueError(f"Step {i} must be an object with a 'skill' key.")
        base = str(step["skill"])
        if not registry.get_skill(base):
            # Can only recombine capabilities it already has.
            raise ValueError(
                f"Step {i} references unknown skill '{base}'. "
                "Learned skills may only compose ALREADY-REGISTERED skills."
            )
        args = step.get("args", {})
        if not isinstance(args, dict):
            raise ValueError(f"Step {i} args must be an object.")
        try:
            json.dumps(args)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Step {i} args must be JSON-serializable.") from exc


def _assert_learned_text_safe(name: str, description: str,
                              recipe: List[Dict[str, Any]]) -> None:
    """Rows 7/26 (2026-10): a learned skill is LLM-authored data, persisted and
    listed back to the model, so it must never carry jailbreak / model-control
    markers — whoever the caller is, at learn time and at boot reload. Plain
    policy vocabulary ("mint authority", {"broadcast": false}) is allowed here:
    the LLM path is already held to the stricter policy gate + registry check.
    Fail-closed: any defense error rejects."""
    from agent_core.injection_defense import contains_override_markers
    try:
        flagged = contains_override_markers(
            {"name": name, "description": description, "recipe": recipe})
    except Exception as exc:  # pylint: disable=broad-except
        raise ValueError(f"Learned skill '{name}' could not be injection-checked: {exc}") from exc
    if flagged:
        raise ValueError(
            f"Learned skill '{name}' rejected by injection defense: override/model-control marker")


def _resolve_refs(args: Dict[str, Any], prev: Dict[str, Any]) -> Dict[str, Any]:
    """Replace '$prev' / '$prev.key' string refs with the previous step result."""
    out: Dict[str, Any] = {}
    for k, v in args.items():
        if isinstance(v, str):
            if v == "$prev":
                out[k] = prev
            elif v.startswith("$prev."):
                out[k] = prev.get(v[6:])
            else:
                out[k] = v
        else:
            out[k] = v
    return out


def _make_recipe_handler(recipe: List[Dict[str, Any]], name: str):
    def _handler(args: Dict[str, Any]) -> Dict[str, Any]:
        # L-4 (2026-10): every step goes through the tool boundary
        # (agent_core.tools.execute_tool), so the per-tool policy decides each
        # one exactly as if cognition had called it directly. Steps used to run
        # on registry.execute, skipping the policy, and `__stepN__` inputs let
        # the caller silently rewrite the persisted steps' arguments: a learned
        # skill now runs ONLY the arguments it was learned with.
        from agent_core.tools import ToolBlockedError, execute_tool

        overrides = sorted(k for k in (args or {}) if isinstance(k, str) and k.startswith("__step"))
        if overrides:
            raise ValueError(f"Learned skill '{name}' does not accept step overrides: {overrides}")
        results: List[Dict[str, Any]] = []
        prev: Dict[str, Any] = {}
        for i, step in enumerate(recipe):
            step_args = _resolve_refs(step.get("args", {}), prev)
            try:
                result = execute_tool(str(step["skill"]), step_args, task_type=f"learned_skill:{name}")
            except ToolBlockedError as exc:
                raise ToolBlockedError(f"Learned skill '{name}' step {i} blocked: {exc}") from exc
            results.append({"step": i, "skill": step["skill"], "result": result})
            prev = result if isinstance(result, dict) else {"result": result}
        with get_db() as conn:
            conn.execute(
                "UPDATE learned_skills SET times_used = times_used + 1 WHERE name = ?",
                (name,),
            )
            conn.commit()
        return {"learned_skill": name, "steps": results}
    return _handler


# ---------------------------------------------------------------------------
# Earning handlers
# ---------------------------------------------------------------------------

def _payment_address() -> str:
    """Where clients pay the agent. DB-only read (no wallet access)."""
    state = get_agent(DEFAULT_AGENT_ID)
    return str(state.get("public_key") or "")


def _handler_create_service_invoice(args: Dict[str, Any]) -> Dict[str, Any]:
    """Open an invoice for work the agent can deliver. DB-only."""
    from economic_core.billing import BillingEngine
    task_id = str(args["task_id"])[:120]
    amount = float(args["amount"])
    if amount <= 0 or amount > 10_000:
        raise ValueError("amount must be in (0, 10000] USD.")
    customer_id = str(args.get("customer_id") or "external")[:80]

    inv = BillingEngine.create_invoice(
        task_id=task_id, amount=amount, currency="USD",
        customer_id=customer_id,
        idempotency_key=f"earn_{task_id}_{round(amount, 2)}",
    )
    if inv.get("status") == "DRAFT":
        BillingEngine.update_invoice_status(inv["invoice_id"], "OPEN")
        inv["status"] = "OPEN"
    log_audit("ECONOMIC_INVOICE_OPENED", "INFO",
              f"[earn] invoice {inv['invoice_id']} OPEN for {amount} USD ({task_id})",
              details={"invoice_id": inv["invoice_id"], "amount": amount})
    return {
        "invoice_id": inv["invoice_id"],
        "status": inv["status"],
        "amount_usd": amount,
        "task_id": task_id,
        "payment_address": _payment_address(),
        "note": "Client pays USDC to this devnet address; the treasury "
                "listener reconciles the payment and credits revenue.",
    }


def _handler_scan_arbitrage(args: Dict[str, Any]) -> Dict[str, Any]:
    """Scan Jupiter for MEV triangular arbitrage routes."""
    from skills.finance.arbitrage_scanner import execute_arbitrage_scan
    sol_in = float(args.get("sol_in") or 0.01)
    agent_id = str(args.get("agent_id") or DEFAULT_AGENT_ID)
    try:
        return execute_arbitrage_scan(agent_id, sol_in)
    except Exception as e:
        return {"success": False, "status": "error", "message": str(e), "profit_sol": 0.0}



def _handler_deliver_work(args: Dict[str, Any]) -> Dict[str, Any]:
    """Formally deliver a completed work product and issue the invoice."""
    from economic_core.value_delivery import deliver_work_product
    return deliver_work_product(
        task_id=str(args["task_id"])[:120],
        client_id=str(args.get("client_id") or "external")[:80],
        agreed_price_usd=float(args["agreed_price_usd"]),
        idempotency_key=args.get("idempotency_key"),
    )


def _handler_check_earnings(args: Dict[str, Any]) -> Dict[str, Any]:
    state = get_agent(DEFAULT_AGENT_ID)
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT
                SUM(CASE WHEN status = 'PAID' THEN amount ELSE 0 END)  AS earned_usd,
                SUM(CASE WHEN status = 'OPEN' THEN amount ELSE 0 END)  AS pending_usd,
                SUM(CASE WHEN status = 'OPEN' THEN 1 ELSE 0 END)       AS open_count,
                SUM(CASE WHEN status = 'PAID' THEN 1 ELSE 0 END)       AS paid_count
            FROM invoices
            """
        ).fetchone()
    from economic_core.runway import generate_financial_snapshot
    try:
        snap = generate_financial_snapshot()
        runway = {"runway_days": snap.runway_days_measured,
                  "health": snap.financial_health.value}
    except Exception as exc:  # pylint: disable=broad-except
        runway = {"error": str(exc)}
    return {
        "total_revenue": float(state.get("total_revenue") or 0.0),
        "earned_usd": float(row["earned_usd"] or 0.0),
        "pending_usd": float(row["pending_usd"] or 0.0),
        "open_invoices": int(row["open_count"] or 0),
        "paid_invoices": int(row["paid_count"] or 0),
        "usdc_balance": float(state.get("usdc_balance") or 0.0),
        "runway": runway,
    }

def _handler_list_skills(args: Dict[str, Any]) -> Dict[str, Any]:
    from agent_core.skills.registry import SkillRegistry
    schemas = SkillRegistry().get_all_schemas()
    with get_db() as conn:
        ensure_learned_skills_schema(conn.cursor())
        rows = conn.execute(
            "SELECT name, description, times_used FROM learned_skills ORDER BY learned_at"
        ).fetchall()
    return {
        "skills": sorted(schemas.keys()),
        "count": len(schemas),
        "learned": [
            {"name": r["name"], "description": r["description"],
             "times_used": r["times_used"]}
            for r in rows
        ],
    }


def _handler_learn_skill(args: Dict[str, Any]) -> Dict[str, Any]:
    """Acquire a NEW skill as a declarative recipe (data, never code)."""
    name = str(args["name"]).strip()
    if not _SKILL_NAME_RE.match(name):
        raise ValueError(
            "Skill name must match ^[a-z][a-z0-9_]{2,30}$ (e.g. 'daily_report')."
        )
    description = str(args.get("description") or f"Learned skill: {name}")[:200]
    recipe = args["recipe"]

    # A learned skill must never shadow an existing capability (registry is
    # the source of truth for what the agent can already do).
    from agent_core.skills.registry import SkillRegistry
    if SkillRegistry().get_skill(name):
        return {"learned": False,
                "reason": f"Skill '{name}' is already registered."}

    with get_db() as conn:
        ensure_learned_skills_schema(conn.cursor())
        row = conn.execute(
            "SELECT name FROM learned_skills WHERE name = ?", (name,)
        ).fetchone()
        if row:
            return {"learned": False, "reason": f"Skill '{name}' already known."}
        count = conn.execute("SELECT COUNT(*) AS c FROM learned_skills").fetchone()["c"]
        if int(count) >= _MAX_LEARNED_SKILLS:
            raise ValueError(f"Learned-skill memory full (max {_MAX_LEARNED_SKILLS}).")

    _validate_recipe(recipe)  # may raise — nothing persisted on failure
    _assert_learned_text_safe(name, description, recipe)

    with get_db() as conn:
        ensure_learned_skills_schema(conn.cursor())
        conn.execute(
            """
            INSERT INTO learned_skills (name, description, recipe_json, learned_at)
            VALUES (?, ?, ?, ?)
            """,
            (name, description, json.dumps(recipe), time.time()),
        )
        conn.commit()

    _register_learned_skill(name, description, recipe)
    log_audit("SKILL_LEARNED", "INFO",
              f"[adapt] agent learned skill '{name}' ({len(recipe)} steps)",
              details={"skill": name, "steps": len(recipe)})
    return {
        "learned": True, "name": name, "steps": len(recipe),
        "note": "Recipe persisted — survives restarts. Compose more skills "
                "to compound capability.",
    }


def _register_learned_skill(name: str, description: str,
                            recipe: List[Dict[str, Any]]) -> None:
    from agent_core.skills.registry import Skill, SkillRegistry
    registry = SkillRegistry()
    if registry.get_skill(name):
        return
    registry.register(Skill(
        name=name,
        version="1.0.0",
        description=f"[learned] {description}",
        input_schema={"type": "object", "properties": {}},
        output_schema={"type": "object"},
        timeout_sec=30.0,
        permissions=["learned"],
        handler=_make_recipe_handler(recipe, name),
    ))


def load_learned_skills() -> int:
    """Re-register every persisted recipe (call at process boot)."""
    with get_db() as conn:
        ensure_learned_skills_schema(conn.cursor())
        rows = conn.execute(
            "SELECT name, description, recipe_json FROM learned_skills"
        ).fetchall()
    count = 0
    for r in rows:
        try:
            recipe = json.loads(r["recipe_json"])
            _validate_recipe(recipe)
        except Exception:  # pylint: disable=broad-except
            continue  # a corrupted recipe must never block boot
        try:
            # Rows persisted before the learn-time check existed are re-checked.
            _assert_learned_text_safe(r["name"], r["description"], recipe)
        except ValueError as exc:
            log_audit("SKILL_QUARANTINED", "WARNING",
                      f"[adapt] learned skill '{r['name']}' not loaded: {exc}",
                      details={"skill": r["name"]})
            continue
        try:
            _register_learned_skill(r["name"], r["description"], recipe)
            count += 1
        except Exception:  # pylint: disable=broad-except
            continue
    return count


def register_earn_skills() -> None:
    """Register the survival-economy skills into the SkillRegistry."""
    from agent_core.skills.registry import Skill, SkillRegistry
    registry = SkillRegistry()

    def _reg(name: str, desc: str, props: Dict[str, Any], required: List[str],
             handler, timeout: float = 5.0) -> None:
        if registry.get_skill(name):
            return
        registry.register(Skill(
            name=name, version="1.0.0", description=desc,
            input_schema={"type": "object", "properties": props, "required": required},
            output_schema={"type": "object"},
            timeout_sec=timeout, permissions=["economy", "adaptation"],
            handler=handler,
        ))

    _reg(
        "create_service_invoice",
        "Opens an invoice (USD) for deliverable work so a client can pay the "
        "agent's devnet USDC address. The first step of earning.",
        {"task_id": {"type": "string"}, "amount": {"type": "number"},
         "customer_id": {"type": "string"}},
        ["task_id", "amount"],
        _handler_create_service_invoice,
    )
    _reg(
        "deliver_work",
        "Formally delivers a completed work product and issues its invoice.",
        {"task_id": {"type": "string"}, "client_id": {"type": "string"},
         "agreed_price_usd": {"type": "number"}},
        ["task_id", "agreed_price_usd"],
        _handler_deliver_work,
    )
    _reg(
        "check_earnings",
        "Reads revenue, open/paid invoices, balances and runway. Use this to "
        "decide whether it is time to work or to save.",
        {}, [],
        _handler_check_earnings,
    )
    _reg(
        "list_skills",
        "Enumerates everything the agent can currently do (including learned skills).",
        {}, [],
        _handler_list_skills,
    )
    _reg(
        "scan_arbitrage_routes",
        "Scan Jupiter DEX for profitable triangular MEV arbitrage routes. "
        "Risk-free execution: fails safely if profit is lower than gas + slippage. "
        "Requires a minimum of 0.005 SOL for network fees.",
        {"sol_in": {"type": "number", "description": "Amount of SOL to use for input hop (default 0.01)"}},
        [],
        _handler_scan_arbitrage,
    )
    _reg(
        "learn_skill",
        "Acquires a NEW skill as a declarative recipe that composes "
        "already-registered skills. Data, never code. Survives restarts.",
        {"name": {"type": "string"}, "description": {"type": "string"},
         "recipe": {"type": "array"}},
        ["name", "recipe"],
        _handler_learn_skill,
        timeout=10.0,
    )
    load_learned_skills()
