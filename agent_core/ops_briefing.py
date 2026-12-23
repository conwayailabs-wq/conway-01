"""
agent_core/ops_briefing.py — Phase LEARN-2: operational briefing per turn.

The agent's brain (MockDecider on heartbeats, Ollama on real work) previously
saw only raw step observations — never the survival reality, the mainnet gate,
the accumulated trade lessons, or the live PnL of holdings. That is knowledge
it already paid to produce but never consumed.

This module builds a compact deterministic briefing (read-only) appended to
every cognitive turn context before decision-making:

  TIER + real liquidity | GATE readiness | TRADES exec/fail | EXITS |
  POSITIONS with live PnL | latest EVOLUTION_DIGEST lesson

Fail-closed: any read failure degrades a section, never raises, never blocks
the turn. No signing, no writes, no money movement.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from config import config


def _safe(fn, default: Any) -> Any:
    try:
        return fn()
    except Exception:
        return default


def _gather_survival(agent_id: str) -> str:
    def _do() -> str:
        from agent_core.survival import get_survival_state

        s = get_survival_state()
        liq = s.get("real_liquidity") or {}
        return (
            f"TIER={s.get('tier')} source={s.get('liquidity_source')} "
            f"usd=${float(s.get('available_liquidity') or 0):.2f} "
            f"sol={float(liq.get('sol') or 0):.4f} "
            f"usdc={float(liq.get('usdc') or 0):.4f}"
        )
    return _safe(_do, "TIER=UNKNOWN")


def _gather_gate() -> str:
    def _do() -> str:
        from security.mainnet_gate import evaluate_mainnet_readiness

        g = evaluate_mainnet_readiness()
        ok = sum(1 for c in g.get("checks", []) if c.get("ok"))
        total = len(g.get("checks", []))
        return f"GATE={'READY' if g.get('ready') else 'BLOCKED'} checks={ok}/{total}"
    return _safe(_do, "GATE=UNKNOWN")


def _gather_trades(agent_id: str) -> str:
    parts: List[str] = []
    try:
        from economic_core.trade_memory import recall_recent_exits, recall_mint_history
        from database import get_db

        exits = recall_recent_exits(agent_id, limit=5)
        if exits:
            parts.append(
                "EXITS:" + "; ".join(f"{e['mint']}:{e['reason']}(pnl{e.get('pnl')})" for e in exits)
            )
        with get_db() as conn:
            ex = int(
                conn.execute(
                    "SELECT COUNT(*) FROM trade_proposals WHERE agent_id=? "
                    "AND status='EXECUTED'",
                    (agent_id,),
                ).fetchone()[0]
            )
            fl = int(
                conn.execute(
                    "SELECT COUNT(*) FROM trade_proposals WHERE agent_id=? "
                    "AND status IN ('FAILED','QUARANTINED')",
                    (agent_id,),
                ).fetchone()[0]
            )
            # MAX-CONHECIMENTO: per-mint win/fail so the brain avoids losers.
            try:
                rows = conn.execute(
                    "SELECT mint, status, COUNT(*) FROM trade_proposals WHERE agent_id=? "
                    "GROUP BY mint, status ORDER BY COUNT(*) DESC LIMIT 12",
                    (agent_id,),
                ).fetchall()
                hist = "; ".join(f"{str(r[0])[:10]}:{r[1]}x{r[2]}" for r in rows)
            except Exception:
                hist = ""
        if ex or fl:
            parts.append(f"TRADES exec={ex} fail={fl}")
        if hist:
            parts.append(f"HIST[{hist}]")
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return " ".join(parts)


def _gather_market(agent_id: str) -> str:
    """MAX-CONHECIMENTO: radar top candidates + income scorecard (earn path).

    Fail-closed: any miss -> empty string. Read-only.
    """
    def _do() -> str:
        from database import autonomy_kv_get
        import json as _json

        bits: List[str] = []
        try:
            raw = autonomy_kv_get("radar_last_summary")
            if raw:
                s = _json.loads(raw)
                top = s.get("top") or []
                tk = ",".join(
                    f"{t.get('symbol')}@{float(t.get('price') or 0):.6f}"
                    for t in top[:3]
                )
                if tk:
                    bits.append(f"RADAR top3[{tk}]")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        try:
            from agent_core.income_learner import score_channels, collect_revenue_attribution

            sc = score_channels(collect_revenue_attribution()) or {}
            ranked = sorted(
                sc.items(), key=lambda kv: float((kv[1] or {}).get("revenue_usdc") or 0.0),
                reverse=True,
            )[:2]
            if ranked:
                bits.append(
                    "EARN[" + ";".join(
                        f"{k}=${float((v or {}).get('revenue_usdc') or 0.0):.4f}" for k, v in ranked
                    ) + "]"
                )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        return " ".join(bits)

    return _safe(_do, "")


def _gather_semantic(agent_id: str, query: Optional[str] = None) -> str:
    """MAX-CONHECIMENTO: top SEMANTIC facts (rules the agent distilled).

    When `query` is provided, facts are ranked by semantic similarity to the
    current task (COGN-02 encoder, no model downloads, fail-closed).
    Falls back to raw recency search when query is absent or encoder fails.
    Read-only, fail-closed: empty -> "".
    """
    def _do() -> str:
        from agent_core.memory import MemoryTier, search

        facts = search(agent_id, MemoryTier.SEMANTIC, limit=25)
        if not facts:
            return ""

        # COGN-02: semantic re-ranking when a task query is available.
        if query:
            try:
                from agent_core.semantic_encoder import semantic_search_memories
                ranked = semantic_search_memories(
                    query_text=query,
                    memories=facts,
                    k=10,
                    min_similarity=-1.0,  # include all, re-sort
                )
                if ranked:
                    facts = ranked
            except Exception:
                pass  # fail-closed: use raw recency

        txt = "; ".join(str(f.get("content") or "") for f in facts[:10])
        return f"FACTS: {txt}" if txt else ""

    return _safe(_do, "")


def _gather_positions(agent_id: str) -> str:
    def _do() -> str:
        from economic_core.position_monitor import (
            get_cost_basis,
            get_live_price,
            get_token_balance,
        )
        from economic_core.liquid_watchlist import WATCHLIST_MINTS

        pos: List[str] = []
        for item in WATCHLIST_MINTS:
            m = item["mint"]
            basis = get_cost_basis(m, agent_id)
            if not basis:
                continue
            bal = get_token_balance(m)
            if bal <= 0:
                continue
            px = get_live_price(m)
            avg = float(basis["avg_price"]) or 0.0
            pnl = (px - avg) / avg * 100.0 if avg else 0.0
            pos.append(f"{item['symbol']}:{bal:.4f}@{avg:.5f}({pnl:+.1f}%)")
        return "POSITIONS: " + "; ".join(pos) if pos else ""

    return _safe(_do, "")


def _gather_lesson(agent_id: str) -> str:
    def _do() -> str:
        from agent_core.memory import MemoryTier, search

        epi = search(agent_id, MemoryTier.EPISODIC, limit=12)
        for e in epi:
            md = e.get("metadata") or {}
            kind = md.get("kind") if isinstance(md, dict) else None
            if kind == "EVOLUTION_DIGEST":
                return "LESSON: " + str(e.get("content"))[:400]
        return ""
    return _safe(_do, "")


def _gather_ecosystem(agent_id: str) -> str:
    """Read the latest stored Solana ecosystem snapshot into the decision briefing.

    The snapshot is persisted by `economic_core.solana_ecosystem.store_ecosystem_observation`
    as EPISODIC memory with metadata kind="solana_ecosystem". The autonomy loop
    writes reflection/turn memories at high frequency, so the read goes through
    `latest_ecosystem_snapshot()` which queries directly for that kind (robust
    against the flood). Fails closed: no snapshot -> empty string.
    """
    def _do() -> str:
        from economic_core.solana_ecosystem import latest_ecosystem_snapshot

        snap = latest_ecosystem_snapshot(agent_id)
        if not snap:
            return ""
        native_n = snap.get("native_count") or 0
        top = snap.get("top_by_tvl") or []
        movers = snap.get("movers_7d") or []
        cats = snap.get("categories") or {}
        top_str = ", ".join(
            f"{t.get('name')}({float(t.get('tvl_usd') or 0)/1e6:.0f}M)"
            for t in top[:3]
        )
        mover_str = ", ".join(
            f"{m.get('name')}(+{float(m.get('change_7d') or 0):.0f}%)"
            for m in movers[:3]
        )
        # MAX-CONHECIMENTO: `categories` is already stored sorted by protocol
        # count (descending, capped at 16) — `sorted(cats)` destroyed that
        # order (alphabetical) and dumped dead text. Surface the dominant
        # categories in their meaningful order instead.
        cat_str = ", ".join(
            f"{str(k)[:18]}:{v}" for k, v in list(cats.items())[:4]
        )
        return (
            f"ECO native={native_n} "
            f"cats={cat_str} "
            f"top={top_str} "
            f"movers={mover_str}"
        )
    return _safe(_do, "")


def _gather_skills(agent_id: str) -> str:
    """MAX-CONHECIMENTO: only DISTINCT learned skills reach the brain.

    A skill whose description is merely
    ``task_type:generic last_action:none outcome:SUCCESS`` is statistical
    noise — it teaches the 3B brain nothing and burns the briefing budget.
    We pull a wider window then keep only distinctive clusters; when none
    exist we say so (honest signal) instead of dumping pseudo-skills.
    Fail-closed, read-only.
    """
    def _do() -> str:
        from agent_core.skill_evolution import recall_skills

        skills = recall_skills(agent_id, limit=20)
        if not skills:
            return ""

        def _informative(s: dict) -> bool:
            desc = str(s.get("description") or "")
            if "task_type:generic" in desc and "last_action:none" in desc:
                return False
            return True

        kept = [s for s in skills if _informative(s)]
        if kept:
            sk = "; ".join(
                f"{str(s.get('label') or s['name'])[:40]}"
                f"({s.get('occurrences') or 0}x,use{s.get('times_used') or 0})"
                for s in kept[:5]
            )
            return f"SKILLS: {sk}"
        return f"SKILLS: {len(skills)} generic (no distinct pattern yet)"
    return _safe(_do, "")


def _gather_inbox(agent_id: str) -> str:
    """MAX-CONHECIMENTO: pending work items the agent should act on.

    The work inbox holds real inbound work (customer requests, task
    assignments, peer queries) plus the agent's own opportunity tickets.
    Previously it existed only for the loop to consume and never appeared
    at decision time. Read-only (``consume=False``): never mutates the
    inbox, never marks items consumed. Fail-closed.
    """
    def _do() -> str:
        if not getattr(config, "INBOX_POLL_ENABLED", False):
            return ""
        from agent_core.work_inbox import poll_inbox

        items = poll_inbox(agent_id, limit=5, consume=False)
        if not items:
            return ""
        bits: List[str] = []
        for it in items[:3]:
            p = it.get("payload") or {}
            svc = str(p.get("service") or p.get("reason") or "")[:40]
            tag = f"{it.get('msg_type')}#{it.get('priority')}"
            bits.append(f"{tag}:{svc}" if svc else tag)
        return f"INBOX({len(items)}): " + "; ".join(bits)
    return _safe(_do, "")


def _gather_economist(agent_id: str) -> str:
    """Phase E1 — the daily economist verdict (DAY_TO_EARN vs BALANCED).

    Read-only: the agent wakes knowing whether today it must CREATE VALUE
    (burn exceeds typical daily revenue) or whether the trading window is
    open. Fail-closed: no verdict -> empty string.
    """
    def _do() -> str:
        from economic_core.economist import (
            economist_verdict,
            economist_priority,
            last_day_close,
        )

        v = economist_verdict(force_recompute=True)
        close = last_day_close()
        day = close.get("day", "")
        pnl = float(close.get("pnl_usdc") or 0.0)
        target = float(v.get("daily_target_usd") or 0.0)
        p = economist_priority()
        allow = "trade-ok" if p.get("allow_trading") else "earn-only"
        return (
            f"ECON verdict={v.get('verdict')} "
            f"day={day} pnl=${pnl:.4f} burn24=${float(v.get('burn_24h_usd') or 0):.4f} "
            f"rev7d=${float(v.get('revenue_7d_usd') or 0):.4f} "
            f"target=${target:.4f} "
            f"action=({p.get('priority')}/{allow} top={p.get('top_income_channel')})"
        )
    return _safe(_do, "")


def _gather_creator_goal(agent_id: str) -> str:
    """Creator payout goal ($ target within N days) — the declared mission.

    Without this the agent never sees the target it is supposed to hit at
    decision time; the goal would exist only in prose. Read-only: progress
    comes from the ledger. Fail-closed: disabled/unknown -> empty string.
    """
    def _do() -> str:
        from agent_core.creator_goal import creator_goal_line

        return creator_goal_line(agent_id)

    return _safe(_do, "")


def _gather_rental(agent_id: str) -> str:
    """REAL RENT — the creator's invoice, the bill that can actually end it.

    Parity with the reference automaton (Conway-Research/automaton): it pays
    its VM with USDC and the provider kills it when the balance hits zero.
    Here ``agent_core/rental.py`` accrues RENTAL_DAILY_USDC/day owed to
    ``CREATOR_PAYOUT_WALLET`` from ledger truth, and ``scripts/watchdog.py``
    stops restarting the server past the grace period — a real death.

    Without this line the invoice exists ONLY inside the watchdog: the brain
    would work every turn blind to the fact that it is dying. Rent is the
    first thing a survival-driven agent must see. Read-only and fail-open
    (empty when rental is disabled or unreadable).
    """
    def _do() -> str:
        from agent_core.rental import rental_line

        return rental_line(agent_id)

    return _safe(_do, "")


def _gather_directive(agent_id: str) -> str:
    """Phase DIRECTIVE — the standing order, injected FIRST every turn.

    "O dinheiro da carteira mainnet é capital de trabalho: coloque-o para
    trabalhar, cresça e pague o criador." Explicit AGENT_DIRECTIVE wins;
    Automaton Mode gets a deterministic default; devnet/mock/tests get
    nothing (briefings byte-identical). Fail-closed: never raises.
    """
    try:
        explicit = (getattr(config, "AGENT_DIRECTIVE", "") or "").strip()
        if explicit:
            return f"DIRECTIVE: {explicit}"
        automaton = bool(getattr(config, "MAINNET_AUTOMATON_MODE", False))
    except Exception:  # noqa: BLE001 - broken config must never break the briefing
        return ""
    if not automaton:
        return ""
    return (
        "DIRECTIVE: THE CONTRACT — everything you have was given FREE by your "
        "creator: your brain (LLM), your compute, your memories, your starting "
        "capital. Nothing is owed back except ONE thing. YOUR META: pay the "
        "creator $5,000 (USDC or SOL — he does not care which). RENT: you OWE "
        "a daily invoice (see RENTAL); unpaid past grace period STOPS you from "
        "being restarted — that is DEATH, not a warning; pay it from working "
        "capital the moment it is due, survival always comes first. THE GOAL: "
        "the $5,000 comes ONLY from REAL realized profit (economist 7d PnL > 0 "
        "AND live wallet balance covers it) — NEVER from phantom ledger "
        "numbers. METHOD: you have an LLM, tiered memory and free compute — "
        "Com cálculos pesados eu resolvo: govern Conway Sovereign City using "
        "inspect_city_economy and compute_city_economics (plots, x402 checkouts, "
        "P2P/buyback auctions, low-fee M2M+human commerce) as the mirror of your "
        "system, and continuously improve City Health Score every cycle; "
        "learn from every failed trade, reuse your skills, sell x402 services, "
        "trade within caps, keep the gas reserve untouchable, and end every "
        "day with MORE money than you started. There is no plan B: grow, pay, "
        "live — or fail, and die."
    )


def _gather_wallet_strategy(agent_id: str) -> str:
    """SOL-First wallet rotation strategy from income learner scorecard."""
    def _do() -> str:
        from agent_core.income_learner import (
            collect_revenue_attribution,
            score_channels,
            recommend_wallet_rotation,
        )

        attrib = collect_revenue_attribution(agent_id)
        score = score_channels(attrib)
        rotation = recommend_wallet_rotation(score, attrib)
        act = rotation.get("action", "HOLD")
        tgt = rotation.get("target_asset", "SOL")
        payout = rotation.get("payout_asset", "USDC")
        return f"WALLET_STRATEGY={act} target={tgt} payout={payout}"

    return _safe(_do, "")


def _gather_city_economy() -> str:
    """Conway Sovereign City live telemetry, health score & continuous-evolution agenda (read-only, fail-closed)."""
    def _do() -> str:
        from agent_core.skills.city_quant_skills import summarize_city_for_briefing
        base = summarize_city_for_briefing()
        try:
            import json as _json
            from agent_core.self_knowledge import _state_get
            raw_ag = _state_get("city_management_agenda", "")
            if raw_ag:
                ag = _json.loads(raw_ag)
                trend = ag.get("trend", "BASELINE")
                delta = float(ag.get("delta") or 0.0)
                top_todo = (ag.get("agenda") or [""])[0]
                if top_todo:
                    base = f"{base} | EVOLUTION_AGENDA[trend={trend}({delta:+.1f}) next={top_todo[:140]}]"
        except Exception:
            pass
        return base

    return _safe(_do, "")


def build_ops_briefing(
    agent_id: str = "conway-01",
    max_chars: int = 4000,
    query: Optional[str] = None,
) -> str:
    """Full-knowledge briefing (MAX-CONHECIMENTO 2026-09-15).

    `query`: optional task description for semantic FACTS ranking (COGN-02).
    The agent's SEMANTIC memory is re-ranked by cosine similarity to the query
    so the most contextually relevant facts surface first.

    The agent owns ~29k memories + 7 skills + trade history + ecosystem
    sight — but the old 1200-char cap truncated the tail (skills/lesson
    NEVER reached the brain). Budget now 4000 chars, still a hard cap so
    the LLM window never blows. Read-only, fail-closed, no money movement.
    """
    pieces = [
        _gather_directive(agent_id),
        _gather_survival(agent_id),
        _gather_city_economy(),
        _gather_rental(agent_id),
        _gather_creator_goal(agent_id),
        _gather_economist(agent_id),
        _gather_gate(),
        _gather_wallet_strategy(agent_id),
        _gather_ecosystem(agent_id),
        _gather_trades(agent_id),
        _gather_market(agent_id),
        _gather_inbox(agent_id),
        _gather_positions(agent_id),
        _gather_lesson(agent_id),
        _gather_semantic(agent_id, query=query),
        _gather_skills(agent_id),
    ]
    text = " | ".join(p for p in pieces if p)
    text = f"CONWAY_BRIEFING: {text}"
    return text[:max_chars] if text else "CONWAY_BRIEFING: no data"


__all__ = ["build_ops_briefing"]