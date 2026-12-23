"""economic_core/solana_radar.py - Solana-wide opportunity radar (intelligence only).

Previously the agent watched a FIXED 3-coin watchlist (WSOL/JUP/USDT). This
module turns perception into a NETWORK-WIDE monitor: every sweep it reads
MULTIPLE live Solana sources, aggregates candidates, and when
SOLANA_RADAR_USE_LLM is true asks the local Ollama model to pick the best
opportunities given the agent's real wallet.

Sources (fail-closed independently): trending (DexScreener search), boosts
(DexScreener token-boosts), launches (pump.fun), watchlist (live-verified).

SAFETY: NEVER signs/broadcasts/moves money - read + persist only. Any collector
or LLM failure degrades that source, never the loop (deterministic fallback).
"""
from __future__ import annotations

import json
import math
import time
import urllib.request
import uuid
from typing import Any, Dict, List

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

SWEEPS_TABLE = """
CREATE TABLE IF NOT EXISTS radar_sweeps (
    id             TEXT PRIMARY KEY,
    agent_id       TEXT NOT NULL,
    swept_at       REAL NOT NULL,
    source         TEXT NOT NULL,
    symbol         TEXT,
    mint           TEXT NOT NULL,
    price_usd      REAL,
    change_24h     REAL,
    volume_24h     REAL,
    liquidity_usd  REAL,
    risk_score     REAL,
    verdict        TEXT,
    llm_rank       INTEGER,
    llm_note       TEXT,
    metadata       TEXT NOT NULL DEFAULT '{}'
)
"""

WATCHLIST_TABLE = """
CREATE TABLE IF NOT EXISTS radar_watchlist (
    mint        TEXT PRIMARY KEY,
    symbol      TEXT,
    source      TEXT,
    first_seen  REAL NOT NULL,
    last_seen   REAL NOT NULL,
    best_rank   INTEGER NOT NULL DEFAULT 99
)
"""

_LAST_SWEEP_KEY = "radar_last_at"
_LAST_SUMMARY_KEY = "radar_last_summary"
MAX_LLM_CANDIDATES = 12


def ensure_radar_schema() -> None:
    with get_db() as conn:
        conn.execute(SWEEPS_TABLE)
        conn.execute(WATCHLIST_TABLE)
        conn.commit()
# ---------------------------------------------------------------------------
# Fail-closed source collectors (LIVE network reads, read-only)
# ---------------------------------------------------------------------------

def _sources_enabled() -> List[str]:
    raw = str(getattr(config, "SOLANA_RADAR_SOURCES", "trending,boosts,launches,watchlist,x_alpha"))
    return [s.strip().lower() for s in raw.split(",") if s.strip()]


def _valid_mint(mint: str) -> bool:
    """Gate-0 format check (base58, 32 bytes) - never store a corrupt mint."""
    if not mint or not isinstance(mint, str):
        return False
    try:
        from solders.pubkey import Pubkey

        Pubkey.from_string(mint.strip())
        return True
    except Exception:
        return False


def _memory_skips(mint: str, agent_id: str) -> bool:
    """A mint that burned us before is never surfaced by the radar."""
    try:
        from economic_core.trade_memory import should_skip_mint

        return bool(should_skip_mint(mint, agent_id).get("skip"))
    except Exception:
        return False


def _number(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _collect_trending() -> List[Dict[str, Any]]:
    try:
        from skills.memecoins.tools import fetch_trending_tokens

        data = fetch_trending_tokens(chain="solana", limit=40)
    except Exception:
        return []
    if not isinstance(data, dict) or "error" in data:
        return []
    out: List[Dict[str, Any]] = []
    for t in data.get("tokens", []) or []:
        mint = (t.get("tokenAddress") or "").strip()
        if not _valid_mint(mint):
            continue
        out.append({
            "mint": mint,
            "symbol": str(t.get("symbol") or "")[:16],
            "source": "trending",
            "price_usd": _number(t.get("priceUsd")),
            "change_24h": _number(t.get("priceChange24h") or t.get("priceChange", {}).get("h24")),
            "volume_24h": _number(t.get("volume24h")),
            "liquidity_usd": _number(t.get("liquidityUsd")),
            "age_seconds": None,
            "risk_score": None,
            "verdict": None,
        })
    return out


def _collect_boosts() -> List[Dict[str, Any]]:
    """DexScreener token-boosts/latest (free, no key). Price joined via Jupiter."""
    url = "https://api.dexscreener.com/token-boosts/latest/v1"
    try:
        from skills.memecoins.tools import HTTP_UA

        req = urllib.request.Request(
            url, headers={"Accept": "application/json", "User-Agent": HTTP_UA}
        )
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for b in raw[:20]:
        mint = (b.get("tokenAddress") or "").strip() if isinstance(b, dict) else ""
        if not _valid_mint(mint):
            continue
        symbol = str((b.get("symbol") or b.get("mintSymbol") or "")[:16]) or mint[:6]
        px = 0.0
        try:
            from skills.memecoins.tools import fetch_token_price

            p = fetch_token_price(mint)
            if isinstance(p, dict) and "error" not in p:
                px = _number(p.get("price_usd"))
        except Exception:
            px = 0.0
        out.append({
            "mint": mint, "symbol": symbol, "source": "boosts",
            "price_usd": px, "change_24h": None, "volume_24h": None,
            "liquidity_usd": None, "age_seconds": None,
            "risk_score": None, "verdict": None,
        })
    return out
def _collect_launches() -> List[Dict[str, Any]]:
    try:
        from skills.memecoins.tools import detect_new_launches

        data = detect_new_launches(minutes_old=60)
    except Exception:
        return []
    if not isinstance(data, dict) or "error" in data:
        return []
    out: List[Dict[str, Any]] = []
    for t in data.get("tokens", []) or []:
        mint = (t.get("mint") or "").strip()
        if not _valid_mint(mint):
            continue
        risk = (t.get("risk") or {}) if isinstance(t.get("risk"), dict) else {}
        if risk.get("verdict") == "HONEYPOT":
            continue
        out.append({
            "mint": mint,
            "symbol": str(t.get("symbol") or t.get("name") or "")[:16],
            "source": "launches",
            "price_usd": None,
            "change_24h": None,
            "volume_24h": _number(t.get("volume_24h_usd") or t.get("volume24h")) or None,
            "liquidity_usd": None,
            "age_seconds": (_number(t.get("age_minutes")) * 60.0) if t.get("age_minutes") else None,
            "risk_score": risk.get("risk_score"),
            "verdict": risk.get("verdict"),
        })
    return out


def _collect_watchlist() -> List[Dict[str, Any]]:
    try:
        from economic_core.liquid_watchlist import WATCHLIST_MINTS

        candidates = []
        for item in WATCHLIST_MINTS:
            candidates.append({
                "mint": item["mint"],
                "symbol": str(item.get("symbol") or "")[:16],
                "source": "watchlist",
                "price_usd": 0.0,
                "change_24h": None,
                "volume_24h": None,
                "liquidity_usd": None,
                "age_seconds": None,
                "risk_score": 10.0,
                "verdict": "SAFE",
            })
        return candidates
    except Exception:
        return []


def _collect_x_alpha() -> List[Dict[str, Any]]:
    try:
        from skills.memecoins.x_scraper import collect_x_alpha_candidates
        return collect_x_alpha_candidates()
    except Exception:
        return []

_COLLECTORS = {
    "trending": _collect_trending,
    "boosts": _collect_boosts,
    "launches": _collect_launches,
    "watchlist": _collect_watchlist,
    "x_alpha": _collect_x_alpha,
}
# ---------------------------------------------------------------------------
# Brand guard — protect the agent's own token name from impersonators
# ---------------------------------------------------------------------------

def _norm_brand(value: Any) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def _brand_terms() -> set:
    raw = str(getattr(config, "AGENT_BRAND_SYMBOLS", "conway,cway") or "")
    return {_norm_brand(t) for t in raw.split(",") if t.strip()}


def _apply_brand_guard(candidates: List[Dict[str, Any]], agent_id: str) -> List[Dict[str, Any]]:
    """Exclude brand impersonators and tag same-name multi-mint clashes.

    Fail-closed brand protection: a candidate whose symbol/name uses a
    protected brand term (``AGENT_BRAND_SYMBOLS``) is only allowed through
    if its mint equals ``AGENT_BRAND_MINT``. With the official mint unset,
    EVERY brand-named candidate is excluded — the radar never surfaces a
    fake ``$CONWAY``. Also tags ``name_clash`` when the same normalized
    symbol appears on multiple mints in one sweep (copycat pattern).
    """
    brands = _brand_terms()
    if not brands:
        return candidates
    official = str(getattr(config, "AGENT_BRAND_MINT", "") or "").strip()

    kept: List[Dict[str, Any]] = []
    flagged: List[Dict[str, Any]] = []
    for cand in candidates:
        sym = _norm_brand(cand.get("symbol"))
        name = _norm_brand(cand.get("name") or "")
        # Exact brand match OR brand as symbol prefix (impersonators append
        # suffixes like "2.0" / "INULIVE") OR brand inside the full name.
        is_brand = (
            sym in brands
            or any(b and sym.startswith(b) for b in brands)
            or any(b and b in name for b in brands)
        )
        if is_brand and cand.get("mint") != official:
            cand["verdict"] = "IMPERSONATION"
            cand["risk_score"] = 100.0
            flagged.append(cand)
            continue
        kept.append(cand)

    # Copycat tagging: same symbol, different mints in the same sweep.
    by_sym: Dict[str, List[Dict[str, Any]]] = {}
    for cand in kept:
        by_sym.setdefault(_norm_brand(cand.get("symbol")), []).append(cand)
    for group in by_sym.values():
        if _norm_brand(group[0].get("symbol")) and len(group) > 1:
            for cand in group:
                cand["name_clash"] = True

    if flagged:
        try:
            log_audit(
                "BRAND_IMPERSONATION",
                "WARN",
                f"[BRAND] {len(flagged)} radar candidate(s) using protected brand "
                f"names excluded ({', '.join((c.get('symbol') or '?') + ':' + c['mint'][:8] for c in flagged[:3])}).",
                details={
                    "agent_id": agent_id,
                    "flagged": [
                        {"symbol": c.get("symbol"), "mint": c.get("mint"),
                         "source": c.get("source")}
                        for c in flagged[:10]
                    ],
                },
            )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return kept

# ---------------------------------------------------------------------------
# Candidate aggregation (dedupe + learn-history filter)
# ---------------------------------------------------------------------------

def collect_candidates(agent_id: str = DEFAULT_AGENT_ID) -> List[Dict[str, Any]]:
    """Sweep every enabled source and merge into one deduped candidate list."""
    merged: Dict[str, Dict[str, Any]] = {}
    for name in _COLLECTORS:
        # Resolve at CALL time (not import time) so tests/overrides can
        # monkeypatch module-level collectors safely.
        collector = globals().get(f"_collect_{name}")
        if collector is None or name not in _sources_enabled():
            continue
        try:
            found = collector()
        except Exception:
            found = []
        for cand in found:
            mint = cand.get("mint", "").strip()
            if not mint or not _valid_mint(mint):
                # Gate-0 (defense in depth): collectors already filter, but a
                # corrupt mint NEVER enters the pool regardless of the source.
                continue
            if _memory_skips(mint, agent_id):
                continue
            prev = merged.get(mint)
            if prev is None:
                merged[mint] = cand
            else:
                prev.setdefault("seen_sources", []).append(name)
                for k in ("liquidity_usd", "volume_24h", "price_usd"):
                    if not prev.get(k) and cand.get(k):
                        prev[k] = cand[k]
                if not prev.get("symbol"):
                    prev["symbol"] = cand.get("symbol")
    out = [
        c for c in merged.values()
        if c.get("price_usd") or c.get("volume_24h")
        or c.get("age_seconds") is not None
        or c.get("source") in ("boosts", "launches")
    ]
    # The agent's own token is never injected as a trade candidate: doing so
    # required a fabricated liquidity figure to pass the filters (UNKNOWN must
    # never be promoted to a number) and would let the agent trade its own mint.
    out.sort(key=lambda c: _number(c.get("liquidity_usd")), reverse=True)
    out = _apply_brand_guard(out, agent_id)
    return _mix_pool(out)


def _mix_pool(out: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Balance the capped candidate pool across sources.

    Trending tokens carry real liquidity and would otherwise fill every
    slot of ``MAX_LLM_CANDIDATES``, silently hiding brand-new launches and
    boosts (which have no market depth yet). We reserve a minority of slots
    for those discovery sources so the radar still sees what is being
    launched/bursting, while keeping the pool size (and thus LLM/CPU cost)
    unchanged.
    """
    if len(out) <= MAX_LLM_CANDIDATES:
        return out
    reserved = max(2, min(6, int(MAX_LLM_CANDIDATES * 0.35)))
    discovery = [c for c in out if c.get("source") in ("boosts", "launches")]
    core = [c for c in out if c.get("source") not in ("boosts", "launches")]
    if not discovery or not core:
        return out[:MAX_LLM_CANDIDATES]
    pool: List[Dict[str, Any]] = []
    seen: set = set()
    for c in discovery[:reserved]:
        pool.append(c)
        seen.add(c["mint"])
    for c in core:
        if len(pool) >= MAX_LLM_CANDIDATES:
            break
        if c["mint"] not in seen:
            pool.append(c)
            seen.add(c["mint"])
    return pool


# ---------------------------------------------------------------------------
# Ranking: deterministic heuristic (fallback) + LLM (conscious priority)
# ---------------------------------------------------------------------------

def _deterministic_score(cand: Dict[str, Any]) -> float:
    liq = min(_number(cand.get("liquidity_usd")), 1_000_000.0) / 1_000_000.0 * 100.0
    vol = min(_number(cand.get("volume_24h")), 500_000.0) / 500_000.0 * 50.0
    risk = _number(cand.get("risk_score"))
    risk_penalty = risk if risk > 0 else 10.0
    freshness = 10.0 if cand.get("source") in ("boosts", "launches") else 5.0
    return round(liq + vol + freshness - risk_penalty, 2)


def _deterministic_rank(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ranked = sorted(candidates, key=_deterministic_score, reverse=True)
    for i, cand in enumerate(ranked, 1):
        cand["llm_rank"] = i
        cand["llm_note"] = "deterministic"
    return ranked


def _ollama_rank(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Local Ollama ranks candidates for THIS wallet. Fallback: deterministic."""
    from llm.local_llm_gate import local_llm_endpoint, local_llm_model

    # Project LLM policy: explicit Ollama only (gate); no hardcoded model/URL.
    endpoint = local_llm_endpoint()
    if not endpoint:
        return _deterministic_rank(candidates)
    model = local_llm_model()
    timeout = float(getattr(config, "OLLAMA_TIMEOUT_SEC", "60.0"))

    wallet_line = "unknown"
    try:
        from agent_core.survival import get_survival_state

        s = get_survival_state()
        liq = s.get("real_liquidity") or {}
        wallet_line = (
            f"tier={s.get('tier')} usdc={float(liq.get('usdc') or 0):.4f} "
            f"sol={float(liq.get('sol') or 0):.4f} runway={s.get('runway')}d"
        )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    lines = []
    for i, c in enumerate(candidates, 1):
        px = c.get("price_usd")
        px_s = f"${float(px or 0):.8g}" if px else "?"
        chg = c.get("change_24h")
        chg_s = f"{float(chg or 0):+.1f}%" if chg is not None else "?"
        vol_s = f"${float(c.get('volume_24h') or 0):,.0f}" if c.get("volume_24h") else "?"
        liq_s = f"${float(c.get('liquidity_usd') or 0):,.0f}" if c.get("liquidity_usd") else "?"
        lines.append(
            f"{i}. {c['symbol'] or '?'} [{c['source']}] {c['mint'][:12]}... "
            f"px={px_s} chg={chg_s} vol={vol_s} liq={liq_s} risk={c.get('verdict') or c.get('risk_score') or '?'}"
        )
    system = (
        "You are the trading brain of a small self-funding Solana agent with a few "
        "USD. Pick the 4 BEST opportunities this wallet could realistically act on: "
        "prefer liquid assets with a Jupiter route and sane risk; avoid honeypots. "
        "Reply ONLY with a JSON array of the 4 best candidate numbers, e.g. "
        '[{"n": 2, "note": "high liquidity"}, {"n": 7, "note": "fresh launch, low risk"}].'
    )
    user = f"WALLET: {wallet_line}\n\nCANDIDATES:\n" + "\n".join(lines) + "\n\nTop 4 (JSON only):"

    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_tokens": 120,
        "temperature": 0.1,
        "stream": False,
    }
    try:
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer ollama"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    except Exception:
        return _deterministic_rank(candidates)

    picks = []
    try:
        picks = json.loads(content)
    except Exception:
        start, end = content.find("["), content.rfind("]")
        if start != -1 and end != -1:
            try:
                picks = json.loads(content[start:end + 1])
            except Exception:
                picks = []
    if not isinstance(picks, list) or not picks:
        return _deterministic_rank(candidates)

    valid_idx = [int(p.get("n")) - 1 for p in picks if isinstance(p, dict) and p.get("n")]
    valid_idx = [i for i in valid_idx if 0 <= i < len(candidates)]
    if not valid_idx:
        return _deterministic_rank(candidates)
    notes = {int(p.get("n")) - 1: str(p.get("note") or "")[:80] for p in picks if isinstance(p, dict)}
    seen = set(valid_idx)
    ranked = [candidates[i] for i in valid_idx] + \
        [c for i, c in enumerate(candidates) if i not in seen]
    for i, cand in enumerate(ranked, 1):
        cand["llm_rank"] = i
        cand["llm_note"] = notes.get(candidates.index(cand)) or "llm"
    return ranked


def rank_candidates(
    candidates: List[Dict[str, Any]], agent_id: str = DEFAULT_AGENT_ID
) -> List[Dict[str, Any]]:
    """LLM-first ranking with deterministic fallback. Never raises, never moves money."""
    if not candidates:
        return []
    if getattr(config, "SOLANA_RADAR_USE_LLM", True):
        try:
            return _ollama_rank(candidates)
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return _deterministic_rank(candidates)
# ---------------------------------------------------------------------------
# Sweep orchestration (read + persist; NEVER moves money)
# ---------------------------------------------------------------------------

def _upsert_watchlist(candidates: List[Dict[str, Any]]) -> None:
    now = time.time()
    with get_db() as conn:
        for cand in candidates:
            rank = int(_number(cand.get("llm_rank"), 99))
            conn.execute(
                "INSERT INTO radar_watchlist (mint, symbol, source, first_seen, last_seen, best_rank) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(mint) DO UPDATE SET last_seen = excluded.last_seen, "
                "source = excluded.source, best_rank = MIN(best_rank, excluded.best_rank)",
                (cand["mint"], str(cand.get("symbol") or "")[:16],
                 str(cand.get("source") or "radar"), now, now, rank),
            )
        conn.commit()


def run_radar_sweep(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Full sweep: collect -> rank -> persist. Never raises, never moves money."""
    if not getattr(config, "SOLANA_RADAR_ENABLED", False):
        return {"swept": False, "reason": "disabled"}

    ensure_radar_schema()
    try:
        from database import autonomy_kv_get, autonomy_kv_set

        last_raw = autonomy_kv_get(_LAST_SWEEP_KEY)
        try:
            last = float(last_raw) if last_raw else 0.0
        except (TypeError, ValueError):
            last = 0.0
        cooldown = float(getattr(config, "SOLANA_RADAR_COOLDOWN_SECONDS", 1800.0) or 0.0)
        if cooldown > 0 and (time.time() - last) < cooldown:
            return {"swept": False, "reason": "cooldown"}
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    candidates = collect_candidates(agent_id)
    if not candidates:
        log_audit("RADAR_SWEEP", "INFO", "[RADAR] Sweep found no candidates (all sources down/empty).")
        try:
            from database import autonomy_kv_set

            autonomy_kv_set(_LAST_SWEEP_KEY, str(time.time()))
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        return {"swept": False, "reason": "no candidates"}

    ranked = rank_candidates(candidates, agent_id)
    _upsert_watchlist(ranked)

    now = time.time()
    with get_db() as conn:
        for cand in ranked:
            conn.execute(
                "INSERT OR REPLACE INTO radar_sweeps "
                "(id, agent_id, swept_at, source, symbol, mint, price_usd, change_24h, "
                " volume_24h, liquidity_usd, risk_score, verdict, llm_rank, llm_note, metadata) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}')",
                (f"radar_{uuid.uuid4().hex[:12]}", agent_id, now,
                 str(cand.get("source") or "radar"), str(cand.get("symbol") or "")[:16],
                 cand["mint"], _number(cand.get("price_usd")) or None,
                 _number(cand.get("change_24h")) if cand.get("change_24h") is not None else None,
                 _number(cand.get("volume_24h")) or None,
                 _number(cand.get("liquidity_usd")) or None,
                 _number(cand.get("risk_score")) if cand.get("risk_score") is not None else None,
                 str(cand.get("verdict") or ""),
                 int(_number(cand.get("llm_rank"), 99)),
                 str(cand.get("llm_note") or "")[:120]),
            )
        conn.commit()

    top = [
        {
            "rank": i + 1,
            "symbol": c.get("symbol"),
            "mint": c["mint"][:12],
            "source": c.get("source"),
            "price": round(_number(c.get("price_usd")), 8) or None,
            "note": c.get("llm_note"),
        }
        for i, c in enumerate(ranked[:5])
    ]
    summary = {
        "swept": True,
        "candidates": len(candidates),
        "sources": _sources_enabled(),
        "llm": bool(getattr(config, "SOLANA_RADAR_USE_LLM", True)),
        "top": top,
        "at": now,
    }
    try:
        from database import autonomy_kv_set

        autonomy_kv_set(_LAST_SWEEP_KEY, str(now))
        autonomy_kv_set(_LAST_SUMMARY_KEY, json.dumps(summary))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    log_audit(
        "RADAR_SWEEP",
        "INFO",
        f"[RADAR] Swept {len(candidates)} candidates across {len(_sources_enabled())} "
        f"sources; top pick: {ranked[0].get('symbol') or '?'} ({ranked[0]['mint'][:12]}...).",
        details=summary,
    )
    return summary


def run_radar_safe(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Guarded wrapper - the autonomy loop must survive any radar failure."""
    try:
        return run_radar_sweep(agent_id)
    except Exception as exc:  # pylint: disable=broad-except
        log_audit("RADAR_SWEEP", "WARN", f"[RADAR] Sweep failed (non-fatal): {exc}")
        return {"swept": False, "reason": f"error: {str(exc)[:120]}"}


def dynamic_watchlist_mints(top: int = 5) -> List[str]:
    """Current radar-learned mints (for future engine evaluation). Read-only."""
    try:
        ensure_radar_schema()
        with get_db() as conn:
            rows = conn.execute(
                "SELECT mint FROM radar_watchlist ORDER BY best_rank ASC, last_seen DESC LIMIT ?",
                (max(1, int(top)),),
            ).fetchall()
        return [r[0] for r in rows]
    except Exception:
        return []


def radar_summary() -> Dict[str, Any]:
    """Read-only snapshot for the dashboard/ops briefing."""
    try:
        from database import autonomy_kv_get

        raw = autonomy_kv_get(_LAST_SUMMARY_KEY) or ""
        return json.loads(raw) if raw else {"swept": False}
    except Exception:
        return {"swept": False}


__all__ = [
    "run_radar_sweep",
    "run_radar_safe",
    "collect_candidates",
    "rank_candidates",
    "dynamic_watchlist_mints",
    "radar_summary",
    "ensure_radar_schema",
]
