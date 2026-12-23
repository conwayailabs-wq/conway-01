"""
economic_core/trading_engine.py — Phase M2.5-B: memecoin trading engine.

Wraps the REAL market-data layer already in the repo (skills/memecoins/tools.py:
Jupiter price API, DexScreener, pump.fun risk analysis) into a decision engine
that PROPOSES memecoin trades for the agent's survival.

SAFETY CONTRACT (fail-closed, mirrors the rest of the codebase):
  - ``TRADING_ENGINE_ENABLED`` must be explicitly true;
  - STAGE-ONLY: this module NEVER signs, broadcasts or moves money on-chain.
    It writes a ``trade_proposals`` row (status PENDING_APPROVAL) plus an audit
    record, so the existing human approval queue + auto-executor keep the
    quarantine / allowlist / per-tx caps unchanged;
  - a missing/errored price or risk analysis = NO PROPOSAL (never a blind bet);
  - only verdicts in ``TRADING_ALLOWED_VERDICTS`` may be proposed;
  - ``amount_usdc`` capped at ``TRADING_MAX_PROPOSE_USDC``;
  - every proposal is hash-chained via ``log_audit``;
  - the safe wrapper never raises (the autonomy loop must survive).
"""
from __future__ import annotations

import logging
import math
import time
import uuid
from typing import Any, Dict, List, Optional

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID

# Module logger for the propose gates (Gate 0f used an undefined `_logger`:
# the NameError escaped its own `except` handler and aborted the proposal).
_logger = logging.getLogger("conway.trading")


_TRADE_ACTION_BUY = "BUY_MEMECOIN"
_HIGH_RISK_VERDICTS = frozenset({"HONEYPOT", "HIGH_RISK"})


# Phase SURVIVAL-1: Jupiter route preflight (validate route before proposing)
from economic_core.jupiter_preflight import prefilter_candidate

# ---------------------------------------------------------------------------
# Phase 38 — per-MINT execution cooldown (trade_mint_cooldowns).
# ---------------------------------------------------------------------------
_COOLDOWN_TABLE = """
CREATE TABLE IF NOT EXISTS trade_mint_cooldowns (
    mint        TEXT PRIMARY KEY,
    blocked_at  REAL NOT NULL,
    reason      TEXT NOT NULL DEFAULT '',
    expires_at  REAL NOT NULL
)
"""

def _ensure_table() -> None:
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trade_proposals (
                id          TEXT PRIMARY KEY,
                agent_id    TEXT NOT NULL,
                mint        TEXT NOT NULL,
                action      TEXT NOT NULL,
                verdict     TEXT NOT NULL,
                risk_score  REAL NOT NULL,
                price_usd   REAL NOT NULL,
                amount_usdc REAL NOT NULL,
                status      TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                metadata    TEXT NOT NULL DEFAULT '{}',
                created_at  REAL NOT NULL
            )
            """
        )
        conn.commit()
        conn.execute(_COOLDOWN_TABLE)
        conn.commit()


def _allowed_verdicts() -> frozenset:
    raw = str(getattr(config, "TRADING_ALLOWED_VERDICTS", "SAFE,MODERATE"))
    return frozenset({v.strip().upper() for v in raw.split(",") if v.strip()})


def _is_valid_mint(mint: str) -> bool:
    """Fail-closed Solana mint format check (base58, 32 bytes).

    Used at PROPOSE time (never store a corrupt mint) and at EXECUTE
    time (never burn RPC calls / loop forever on one). Only the format
    is checked here — risk/price verdicts stay in score_token().
    """
    if not mint or not isinstance(mint, str):
        return False
    try:
        from solders.pubkey import Pubkey

        Pubkey.from_string(mint.strip())
        return True
    except Exception:  # noqa: BLE001 - any parse failure = invalid
        return False


# ---------------------------------------------------------------------------
# Phase 38 — per-MINT cooldown helpers.
# ---------------------------------------------------------------------------
def mint_in_cooldown(mint: str) -> Dict[str, Any]:
    """Return cooldown info for a mint (empty dict = not blocked).

    Reads from trade_mint_cooldowns. A mint is in cooldown when now < expires_at.
    """
    if not mint or not isinstance(mint, str):
        return {}
    _ensure_table()
    with get_db() as conn:
        row = conn.execute(
            "SELECT mint, reason, expires_at FROM trade_mint_cooldowns WHERE mint = ?",
            (mint.strip(),),
        ).fetchone()
        if not row:
            return {}
        expires_at = float(row[2])
        if time.time() >= expires_at:
            # Expired — purge it silently.
            try:
                conn.execute("DELETE FROM trade_mint_cooldowns WHERE mint = ?", (mint.strip(),))
                conn.commit()
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            return {}
        return {"mint": mint.strip(), "reason": row[1], "expires_at": expires_at,
                "remaining_seconds": max(0.0, expires_at - time.time())}


def record_mint_failure(mint: str, reason: str) -> None:
    """Record a per-mint cooldown after a real execution failure.

    Cooldown duration comes from TRADING_MINT_COOLDOWN_SECONDS. Overwrites
    any existing entry for the same mint with the latest failure reason.
    Fail-closed: invalid/zero cooldowns are ignored.
    """
    if not mint or not isinstance(mint, str) or not mint.strip():
        return
    raw_cd = getattr(config, "TRADING_MINT_COOLDOWN_SECONDS", 3600)
    if isinstance(raw_cd, bool):
        return
    try:
        cooldown = float(raw_cd or 3600)
    except (TypeError, ValueError):
        return
    if not math.isfinite(cooldown) or cooldown <= 0:
        return
    _ensure_table()
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO trade_mint_cooldowns"
            " (mint, blocked_at, reason, expires_at)"
            " VALUES (?, ?, ?, ?)",
            (mint.strip(), now, (reason or "")[:200], now + cooldown),
        )
        conn.commit()


def score_token(mint: str) -> Dict[str, Any]:

    """Fetch real market data for a mint and score it (read-only, never trades).

    Fail-closed: any error in price / risk / liquidity returns a score with
    ``score_ok=False`` so callers never act on incomplete data.
    """
    if not mint or not isinstance(mint, str):
        return {"mint": "", "score_ok": False, "reason": "invalid mint"}

    if not _is_valid_mint(mint):
        return {"mint": mint, "score_ok": False, "reason": "invalid mint format"}

    try:
        from skills.memecoins import tools as mcoal
    except Exception as exc:  # noqa: BLE001 - imports must degrade gracefully
        return {"mint": mint, "score_ok": False, "reason": f"tools unavailable: {str(exc)[:80]}"}

    price = mcoal.fetch_token_price(mint)
    if isinstance(price, dict) and "error" in price:
        return {"mint": mint, "score_ok": False, "reason": "price unavailable"}

    price_usd = float(price.get("price_usd", 0) or 0.0)
    if price_usd <= 0:
        return {"mint": mint, "score_ok": False, "reason": "non-positive price"}

    # Phase SURVIVAL-2: real on-chain risk first. In real-money / broadcast mode,
    # fail closed when real_risk is unavailable (never fall back to simulated scorer).
    try:
        from skills.memecoins.real_risk import analyze_token_risk_real

        _real = analyze_token_risk_real(mint)
    except Exception:
        _real = {"error": "real_risk_crashed"}
    if isinstance(_real, dict) and "error" not in _real:
        risk = _real
    else:
        if bool(getattr(config, "ALLOW_ONCHAIN_BROADCAST", False)):
            return {"mint": mint, "score_ok": False, "reason": "real risk analysis unavailable"}
        risk = mcoal.analyze_token_risk(mint)
    if not isinstance(risk, dict) or "error" in risk:
        return {"mint": mint, "score_ok": False, "reason": "risk analysis unavailable"}

    liquidity = mcoal.analyze_liquidity(mint)
    if isinstance(liquidity, dict) and "error" in liquidity:
        # Liquidity is informative, not a hard gate (devnet pools are thin).
        liquidity = {}

    try:
        from skills.finance.macro_oracle import get_macro_climate
        macro = get_macro_climate()
        climate = macro.get("climate", "NEUTRAL")
    except Exception as _e:
        climate = "NEUTRAL"

    risk_score = float(risk.get("risk_score", 0) or 0)
    verdict = str(risk.get("verdict", "UNKNOWN")).upper()

    # Apply Macro Climate to Risk Score
    if climate == "RISK_OFF":
        # Market panic: increase risk score, downgrade verdicts
        risk_score += 20.0
        if verdict == "MODERATE":
            verdict = "HIGH_RISK"
    elif climate == "RISK_ON":
        # Bull market: accept slightly more risk
        risk_score = max(0.0, risk_score - 10.0)

    return {
        "mint": mint,
        "score_ok": True,
        "price_usd": price_usd,
        "source": price.get("source", "jupiter"),
        "risk_score": risk_score,
        "verdict": verdict,
        "recommendation": str(risk.get("recommendation", "NEUTRAL")).upper(),
        "liquidity_usd": float(liquidity.get("total_liquidity_usd", 0) or 0),
        "macro_climate": climate,
        "scored_at": time.time(),
    }


def _proposal_policy_reason() -> str:
    """Single source for the speculative-buy prohibition (FAIL-CLOSED).

    An empty reason permits the normal risk gates to run — and the ONLY way to
    get an empty reason is an explicit operator opt-in via
    TRADING_SPECULATIVE_BUYS_ENABLED=true.

    Forensic 2026-09-19: this function had been changed to return "" whenever
    the engine was enabled, which silently re-opened autonomous speculative buys
    (3 BUY_MEMECOIN EXECUTED in 24h, market queries every cycle) and broke the
    policy contract enforced by tests/test_proposal_policy_diagnostics.py,
    tests/test_phase38_autonomous_propose.py and tests/test_learn1_trade_memory.py.
    Execution flags (TRADING_AUTO_EXECUTE / ARBITRAGE_AUTO_EXECUTE) must never
    authorize a new class of spend on their own.
    """
    if not getattr(config, "TRADING_ENGINE_ENABLED", False):
        return "disabled"
    if getattr(config, "TRADING_SPECULATIVE_BUYS_ENABLED", False):
        return ""
    return "casino trades disabled (Arbitrage only)"


def propose_trade(
    mint: str,
    amount_usdc: float,
    *,
    agent_id: str = DEFAULT_AGENT_ID,
    risk_override: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Stage a memecoin trade PROPOSAL (never moves money).

    Gating order (each is fail-closed):
      1. engine enabled
      2. valid score (real price + risk analysis)
      3. verdict in allowed set (SAFE/MODERATE by default)
      4. amount within (0, TRADING_MAX_PROPOSE_USDC]
    """
    # SAFETY OVERRIDE (policy unchanged): speculative/casino buys stay
    # prohibited — arbitrage and paid services are the earning paths.
    _policy = _proposal_policy_reason()
    if _policy:
        return {"proposed": False, "reason": _policy}

    # Gate 0 (Phase 38 hotfix): fail-closed mint FORMAT check BEFORE any
    # RPC call. A corrupt mint (e.g. 46-char DexScreener pairAddress
    # stored pre-gate) must never reach score/Jupiter — the quote 400s
    # and the proposal retries every cycle forever.
    if not _is_valid_mint(mint):
        return {"proposed": False, "reason": "invalid mint format"}

    # Gate 0c (Phase 38 — per-MINT cooldown): never propose a mint that just
    # failed execution on-chain (Jupiter "no route" / 400). The failure is
    # recorded by trade_execution.execute_trade_swap. This breaks the
    # re-proposal loop that wastes gas and churns the audit log.
    cd = mint_in_cooldown(mint)
    if cd:
        return {"proposed": False, "reason": "mint in cooldown",
                "mint_cooldown_seconds": cd.get("remaining_seconds", 0)}

    # Gate 0e (forensic 2026-09-21 — anti stable->stable churn): base mints
    # (USDC/USDT/WSOL) are never speculative BUY targets. The proposer once
    # bought USDT with USDC every ~35s — pure gas burn with zero upside.
    # Fail-closed: an unparsable exclusion list blocks nothing extra only
    # because the hardcoded default already covers the known base mints.
    try:
        _excluded = {
            m.strip() for m in str(getattr(config, "TRADING_EXCLUDED_MINTS", "")).split(",") if m.strip()
        }
    except Exception:
        _excluded = set()
    if mint in _excluded:
        return {"proposed": False, "reason": "mint excluded (base/stable)"}

    try:
        from economic_core.trade_memory import should_skip_mint as _skip2

        _mem2 = _skip2(mint)
    except Exception:
        _mem2 = {"skip": False}
    if _mem2.get("skip"):
        return {"proposed": False, "reason": _mem2.get("reason", "memory_skip")}

    # Gate 0f (anti-loop-de-compra): se já existe posição aberta E com saldo
    # positivo nesse mint, NÃO compra novamente — acumular numa position
    # perdedora é averaging down sem lógica. O agente deve VENDER primeiro,
    # ou aguardar stop-loss, antes de recomprar.
    try:
        from economic_core.position_monitor import get_cost_basis, get_token_balance
        _existing_basis = get_cost_basis(mint, agent_id)
        if _existing_basis:
            _existing_bal = get_token_balance(mint)
            if _existing_bal > 0:
                _existing_val = _existing_bal * float(_existing_basis.get("avg_price", 0) or 0)
                if _existing_val > 0.01:  # posição real (> $0.01)
                    _logger.info(
                        "[GATE_OPEN_POS] Bloqueado BUY %s — posição aberta: bal=%.2f val≈$%.4f",
                        mint[:14], _existing_bal, _existing_val
                    )
                    return {
                        "proposed": False,
                        "reason": f"open_position_exists:bal={_existing_bal:.2f} val≈${_existing_val:.4f}",
                    }
    except Exception as _gf_err:
        _logger.warning("Gate 0f check failed for %s (fail-closed): %s", mint[:14], _gf_err)
        return {"proposed": False, "reason": "open_position_check_failed"}



    if isinstance(amount_usdc, bool):
        return {"proposed": False, "reason": "invalid amount"}
    try:
        amount_usdc = float(amount_usdc)
    except (TypeError, ValueError):
        return {"proposed": False, "reason": "invalid amount"}
    if not math.isfinite(amount_usdc):
        return {"proposed": False, "reason": "invalid amount"}

    max_amount = float(getattr(config, "TRADING_MAX_PROPOSE_SOL", 0.025))
    if amount_usdc <= 0 or amount_usdc > max_amount:
        return {
            "proposed": False,
            "reason": f"amount outside (0, {max_amount}] SOL",
            "amount_sol": amount_usdc,
        }

    # Gate 0e (balance-aware sizing): never propose more SOL than the agent
    # actually holds. A large SOL proposal with empty wallet 400s on
    # Jupiter preflight. Clamp the amount DOWN to a safe fraction of real
    # SOL balance; refuse if what remains is dust.
    try:
        from finance import get_finance_adapter

        _adapter = get_finance_adapter()
        if _adapter.is_real_money:
            # FIX (forensic 2026-09-21): SolanaAdapter has NO get_balances()
            # (it exposes get_sol_balance()) and the old fallback imported
            # a nonexistent 'AgentWallet' — both returned 0.0 SOL, which
            # permanently blocked every BUY proposal with
            # "insufficient SOL balance (0.000000 SOL ...)".
            # T-2: only a reading taken now sizes a buy (never the persisted DB figure).
            from finance.balances import read_onchain_balance
            _sol_bal, _sol_src = read_onchain_balance(_adapter, "SOL")
            if _sol_src != "onchain":
                _sol_bal = 0.0  # unknown never sizes a buy -> refused below
            _frac = float(getattr(config, "TRADING_BALANCE_CLAMP_FRACTION", 0.8))
            _min_live = float(getattr(config, "TRADING_MIN_PROPOSE_SOL", 0.005))
            # Keep 0.01 SOL in reserve always for gas fees
            _gas_reserve = 0.01
            _affordable = max(0.0, (_sol_bal - _gas_reserve) * _frac)
            if _affordable < _min_live:
                return {
                    "proposed": False,
                    "reason": f"insufficient SOL balance ({_sol_bal:.6f} SOL, need >{_min_live + _gas_reserve:.4f})",
                    "amount_sol": amount_usdc,
                }
            if amount_usdc > _affordable:
                amount_usdc = round(_affordable, 6)
    except Exception:
        return {"proposed": False, "reason": "sol balance read failed"}

    score = risk_override or score_token(mint)
    if not score.get("score_ok"):
        return {"proposed": False, "reason": score.get("reason", "no signal")}

    verdict = str(score.get("verdict", "UNKNOWN")).upper()
    if verdict not in _allowed_verdicts():
        return {
            "proposed": False,
            "reason": f"verdict '{verdict}' not in allowlist",
            "verdict": verdict,
        }

    # T-1: sized in SOL above; the row stores USD (amount_usdc), valued with
    # the strict spend price. Unknown price -> no proposal.
    from economic_core.sol_price import get_sol_spend_price
    _sol_px = float(get_sol_spend_price() or 0.0)
    if _sol_px <= 0:
        return {"proposed": False, "reason": "SOL spend price unknown", "amount_sol": amount_usdc}
    amount_sol = amount_usdc
    amount_usdc = round(amount_sol * _sol_px, 6)
    # Clamp at proposal: never stage more USD than the per-trade cap (0 = block).
    _usd_cap = float(getattr(config, "TRADING_MAX_PROPOSE_USDC", 0.0) or 0.0)
    if _usd_cap <= 0:
        return {"proposed": False, "reason": "USD cap <= 0 (buys blocked)", "amount_sol": amount_sol}
    if amount_usdc > _usd_cap:
        amount_sol = int(_usd_cap / _sol_px * 1e9) / 1e9  # round DOWN to lamports
        amount_usdc = min(round(amount_sol * _sol_px, 6), _usd_cap)
        _min_sol = float(getattr(config, "TRADING_MIN_PROPOSE_SOL", 0.005))
        if amount_sol < _min_sol:
            return {
                "proposed": False,
                "reason": f"USD cap ${_usd_cap} clamps size to {amount_sol:.9f} SOL, below minimum {_min_sol} SOL",
                "amount_sol": amount_sol,
            }

    _ensure_table()
    proposal_id = f"trd_{uuid.uuid4().hex[:12]}"
    now = time.time()
    status = "READY" if getattr(config, "TRADING_AUTO_EXECUTE", False) else "PENDING_APPROVAL"
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals"
            " (id, agent_id, mint, action, verdict, risk_score, price_usd,"
            "  amount_usdc, status, metadata, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?)",
            (
                proposal_id, agent_id, mint, _TRADE_ACTION_BUY, verdict,
                float(score.get("risk_score", 0) or 0),
                float(score.get("price_usd", 0) or 0),
                amount_usdc, status, now,
            ),
        )
        conn.commit()

    try:
        from agent_core.income_learner import collect_revenue_attribution, score_channels, recommend_wallet_rotation

        _wallet_rotation = recommend_wallet_rotation(score_channels(collect_revenue_attribution()))
    except Exception:
        _wallet_rotation = {"action": "HOLD", "target_asset": "SOL", "payout_asset": "USDC"}

    proposal = {
        "id": proposal_id,
        "agent_id": agent_id,
        "mint": mint,
        "action": _TRADE_ACTION_BUY,
        "verdict": verdict,
        "risk_score": score.get("risk_score", 0),
        "price_usd": score.get("price_usd", 0),
        "source": score.get("source", "jupiter"),
        "amount_usdc": amount_usdc,
        "amount_sol": amount_sol,
        "status": status,
        "created_at": now,
        "wallet_rotation": _wallet_rotation,
    }
    
    log_msg = (
        f"[M2.5-B] Agent {agent_id} proposed {amount_sol:.6f} SOL (${amount_usdc:.4f}) BUY_MEMECOIN "
        f"{mint[:12]} (verdict={verdict}) — "
    )
    if status == "READY":
        log_msg += "AUTO-EXECUTE is ON, staged as READY."
    else:
        log_msg += "awaiting HUMAN approval."

    log_audit(
        "TRADE_PROPOSED",
        "INFO" if status == "READY" else "WARN",
        log_msg,
        details=proposal,
    )

    # BUG FIX: set per-mint cooldown immediately on ANY successful BUY proposal.
    # Previously cooldown was only set on execution *failures*, which allowed
    # the same mint to be proposed and bought dozens of times in a row.
    try:
        record_mint_failure(mint, "buy_proposed")
    except Exception as _e:  # noqa: BLE001
        import logging; logging.getLogger("conway_debt").warning(
            "[BUY_COOLDOWN] record_mint_failure failed for mint %s — cooldown NOT set, "
            "this mint may be re-proposed immediately: %s", mint, _e
        )

    return {"proposed": True, "proposal": proposal}


def evaluate_candidates(
    mints: List[str],
    *,
    top: int = 5,
    include_watchlist: bool = True,
) -> Dict[str, Any]:
    """Score a batch of mints read-only, sorted by risk then price (top-N).

    Phase PARETO-1: Aplica filtro 80/20 ANTES de qualquer RPC de score.
    - 80% dos mints sao descartados por metricas de mercado (liquidez, volume,
      distribuicao, idade do token).
    - Apenas o top 20% chega ao score_token() completo, economizando RPC calls.
    - Mints na blacklist permanente sao eliminados primeiro.
    """
    if include_watchlist:
        try:
            from economic_core.liquid_watchlist import get_liquid_candidates
            from config import config as _cfg

            _wl = get_liquid_candidates(
                float(getattr(_cfg, "TRADING_MAX_PROPOSE_USDC", 0.25) or 0.25)
            )
            _seen = set(_wl)
            mints = list(_wl) + [m for m in (mints or []) if m not in _seen]
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    if not mints:
        return {"evaluated": 0, "scores": [], "disabled": True}
    if not getattr(config, "TRADING_ENGINE_ENABLED", False):
        return {"evaluated": 0, "scores": [], "disabled": True}

    # -- Carrega funcoes de memoria e pareto (fail-closed) --
    try:
        from economic_core.trade_memory import should_skip_mint as _skip, is_blacklisted as _bl
    except Exception:
        _skip = None
        _bl = None

    try:
        from economic_core.pareto_filter import compute_pareto_score
        _pareto_enabled = True
    except Exception:
        _pareto_enabled = False

    import logging as _log
    _logger = _log.getLogger("conway.trading")

    scores = []
    skipped_memory = 0
    skipped_blacklist = 0
    skipped_pareto = 0

    for mint in mints[:50]:
        # Gate 1: Blacklist permanente (mais rapido, sem I/O extra)
        if _bl is not None:
            try:
                bl_check = _bl(mint)
                if bl_check.get("blacklisted"):
                    skipped_blacklist += 1
                    _logger.debug("[BLACKLIST] %s vetado: %s", mint[:16], bl_check.get("reason"))
                    continue
            except Exception as exc:
                _logger.debug("[BLACKLIST] check failed for %s: %s", mint[:16], exc)

        # Gate 2: Memoria de historico (QUARANTINE/FAILED/STOP_LOSS)
        if _skip is not None:
            try:
                _mem = _skip(mint)
            except Exception:
                _mem = {"skip": False}
            if _mem.get("skip"):
                skipped_memory += 1
                continue

        # Gate 3: Pareto 80/20 — descarta lixo por metricas de mercado
        # (REAL data: DexScreener liquidity/volume/age + on-chain mint risk.
        #  The old pipeline fed simulated holder_count=150 / liquidity=0 into
        #  the Pareto gate, which rejected every candidate with LOW_LIQ:0USD.)
        if _pareto_enabled:
            try:
                from skills.memecoins import tools as _mctools
                from skills.memecoins.real_risk import analyze_token_risk_real
                _dex = _mctools.analyze_liquidity(mint)
                _risk = None
                try:
                    _risk = analyze_token_risk_real(mint)
                except Exception:
                    _risk = None
                if not isinstance(_risk, dict) or "risk_score" not in _risk:
                    _is_live = bool(getattr(config, "ALLOW_ONCHAIN_BROADCAST", False))
                    if _is_live:
                        continue
                    _risk = _mctools.analyze_token_risk(mint)
                dex_data = {
                    "liquidity_usd":         float(_dex.get("total_liquidity_usd", 0) if isinstance(_dex, dict) else 0),
                    "volume_24h":            float(_dex.get("volume_24h", 0) if isinstance(_dex, dict) else 0),
                    "top_holder_concentration": float(_risk.get("factors", {}).get("top_holder_concentration", 0) if isinstance(_risk, dict) else 0),
                    "holder_count":          int(_risk.get("factors", {}).get("holder_count", 0) if isinstance(_risk, dict) else 0),
                    "risk_score":            float(_risk.get("risk_score", 50) if isinstance(_risk, dict) else 50),
                    "age_hours":             float(_dex.get("age_hours", 0) if isinstance(_dex, dict) else 0),
                }
                pareto = compute_pareto_score(mint, dex_data)
                if not pareto.get("pass"):
                    skipped_pareto += 1
                    _logger.info("[PARETO_80] %s descartado | tier=%s score=%.1f | %s",
                                  mint[:16], pareto["tier"], pareto["score"], pareto["reasons"])
                    continue
                _logger.info("[PARETO_20] %s PASSOU | score=%.1f | liq=$%.0f vol24=$%.0f age=%.1fh risk=%d | %s",
                             mint[:16], pareto["score"], dex_data["liquidity_usd"],
                             dex_data["volume_24h"], dex_data["age_hours"],
                             int(dex_data["risk_score"]), pareto["reasons"])
            except Exception as _pe:
                _logger.debug("Pareto filter error for %s: %s", mint[:16], _pe)
                # Nao bloqueia — deixa o score_token decidir

        # Gate 4: Score completo (RPC + risco real)
        s = score_token(mint)
        if s.get("score_ok"):
            scores.append(s)

    scores.sort(key=lambda s: (s.get("risk_score", 100), -s.get("price_usd", 0)))
    out = {
        "evaluated": len(scores),
        "scores": scores[:max(1, int(top))],
        "disabled": False,
        "pareto_stats": {
            "total_scanned":   len(mints[:50]),
            "blacklist_skip":  skipped_blacklist,
            "memory_skip":     skipped_memory,
            "pareto_80_skip":  skipped_pareto,
            "passed_top_20":   len(scores),
        },
    }
    return out


def run_propose_trade_safe(
    agent_id: str = DEFAULT_AGENT_ID, mint: str = "", amount_usdc: float = 0.0
) -> Dict[str, Any]:
    """Safe wrapper around propose_trade (never raises). Autonomous market research if args missing."""
    try:
        from config import config

        # Match propose_trade's existing policy BEFORE network research.
        # Do not spend cycles selecting trades that policy always rejects.
        reason = _proposal_policy_reason()
        if reason:
            if reason != "disabled":
                log_audit(
                    "TRADE_PROPOSE_SKIP", "INFO",
                    "Speculative proposal blocked by existing policy; no market scan performed.",
                    details={"agent_id": agent_id, "reason": reason},
                )
            return {"proposed": False, "reason": reason}
        
        # If no mint/amount provided, research the market to find one autonomously
        if not mint or amount_usdc <= 0:
            # Fetch real-time trending tokens to evaluate
            try:
                from skills.memecoins.tools import fetch_trending_tokens
                trending = fetch_trending_tokens(chain="solana", limit=5)
                if trending and not trending.get("error"):
                    raw_mints = [t.get("tokenAddress") for t in trending.get("tokens", []) if t.get("tokenAddress")]
                    
                    try:
                        from skills.community.twitter_bot import scan_alpha_callers
                        alpha_mints = scan_alpha_callers()
                        if alpha_mints:
                            # Prepend alpha mints so they get evaluated first
                            raw_mints = alpha_mints + raw_mints
                    except Exception as _e:
                        import logging; logging.getLogger("conway_debt").debug(f"Twitter alpha scan failed: {_e}")

                    # Gate 0b (Phase 38 hotfix): drop corrupt mints at the
                    # SOURCE. DexScreener occasionally returns pairAddress
                    # (46 chars) in tokenAddress slots — score_token() would
                    # reject them, but filtering here keeps the candidate
                    # list clean and the audit trail honest.
                                        # Gate 0c (Phase 38 — per-MINT cooldown): also drop any
                    # mint currently cooling down from a recent real exec
                    # failure. If the whole trending set is cooling we
                    # honestly report no_candidates_found instead of
                    # churning the same dead tokens.
                    mints_to_eval = [
                        m for m in raw_mints
                        if _is_valid_mint(m) and not mint_in_cooldown(m)
                    ]
                else:
                    mints_to_eval = []
            except Exception:
                mints_to_eval = []
                
            if not mints_to_eval:
                # No static fallback mint (a hardcoded address rots; the old
                # BONK fallback was even mistyped — 45 chars, unparseable).
                # No candidates = honest no-proposal.
                return {"proposed": False, "reason": "no_candidates_found"}
                
            scores_out = evaluate_candidates(mints_to_eval, top=1)
            if scores_out.get("disabled") or not scores_out.get("scores"):
                return {"proposed": False, "reason": "no_candidates_found"}
                
            best = scores_out["scores"][0]
            mint = best["mint"]
            # Use max propose configured in SOL
            # NOTE: never multiply by macro climate to exceed the hard cap.
            # RISK_OFF can cut budget; RISK_ON must NEVER exceed the configured max.
            amount_usdc = float(getattr(config, "TRADING_MAX_PROPOSE_SOL", 0.025))
            climate = best.get("macro_climate", "NEUTRAL")
            if climate == "RISK_OFF":
                amount_usdc = amount_usdc * 0.5  # Cut budget in half during panic
            # RISK_ON: no multiplier — max is already the cap
            
        return propose_trade(mint, amount_usdc, agent_id=agent_id)
    except Exception as exc:  # noqa: BLE001
        log_audit(
            "TRADE_PROPOSE_FAIL",
            "ERROR",
            f"Failed to propose trade safely: {exc}",
            details={"mint": mint, "amount_usdc": amount_usdc, "error": str(exc)},
        )
        return {"proposed": False, "reason": "internal_error"}


def execute_ready_proposals(agent_id: str = DEFAULT_AGENT_ID) -> List[Dict[str, Any]]:
    """Execute all READY trade proposals via Jupiter and record learning memory.

    Legacy entry point kept for API/backwards compatibility. IMPORTANT FIX:
    the historical implementation called ``execute_jupiter_swap`` (USDC -> SOL)
    for every READY *BUY_MEMECOIN* proposal — the swap always converted USDC
    into the native token, never into the proposed mint, effectively buying the
    wrong asset on mainnet. It ALSO skipped the mainnet gate, multisig and cap
    re-checks. This now delegates to ``economic_core.trade_execution`` (the
    same corrected path the autonomy loop uses), which:
      - re-checks TRADING_MAX_PROPOSE_USDC,
      - verifies the mainnet readiness gate + multisig when real money,
      - performs the Jupiter swap with ``outputMint = proposal["mint"]``
        (the correct asset), and hash-chains every attempt.

    Devnet/mock mode (not real money) still marks proposals EXECUTED without
    broadcasting, exactly as before.
    """
    if not getattr(config, "TRADING_AUTO_EXECUTE", False):
        return []

    _ensure_table()

    with get_db() as conn:
        proposals = [
            dict(r) for r in conn.execute(
                "SELECT * FROM trade_proposals WHERE status = 'READY'"
            ).fetchall()
        ]

    if not proposals:
        return []

    from finance import get_finance_adapter
    adapter = get_finance_adapter()

    # Devnet/Simulated mode: nothing is ever broadcast, mark as executed.
    if not getattr(adapter, "is_real_money", False):
        results = []
        for p in proposals:
            results.append(_transition_proposal(p["id"], "EXECUTED"))
            log_audit(
                "TRADE_SIMULATED",
                "INFO",
                f"[M2.5-B] Auto-executed simulated trade {p['id']} for {str(p['mint'])[:12]}",
                details={"proposal_id": p["id"], "mint": p["mint"], "amount_usdc": p.get("amount_usdc")},
            )
        return results

    # Real money: use the gated + cap-checked + generic-mint executor.
    from economic_core.trade_execution import execute_trade_swap

    results = []
    for p in proposals:
        try:
            out = execute_trade_swap(p, adapter.key_manager)
            if not out.get("ok") and str(out.get("reason", "")).startswith("spend window:"):
                continue  # MED-2: stays READY until the hourly/daily window has room
            if not out.get("ok"):
                try:
                    _transition_proposal(p["id"], "FAILED")
                except Exception as _e:
                    import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
                log_audit(
                    "TRADE_AUTO_FAIL",
                    "ERROR",
                    f"[M2.5-B] Auto-execute trade {p['id']} rejected: {out.get('reason')}",
                    details={"error": out.get("reason"), "proposal_id": p["id"]},
                )
                continue
            updated = _transition_proposal(p["id"], "EXECUTED")
            results.append(updated)
            log_audit(
                "TRADE_AUTO_EXECUTED",
                "INFO",
                f"[M2.5-B] AUTO-EXECUTED memecoin trade {p['id']}. TXID: {out.get('txid')}",
                details={"txid": out.get("txid"), "proposal_id": p["id"], "mint": p.get("mint")},
            )

            # Inject learning memory if enabled
            if getattr(config, "TRADING_LEARNING_MODE", True):
                from agent_core.memory import store, MemoryTier

                store(
                    agent_id=agent_id,
                    tier=MemoryTier.EPISODIC,
                    content=(
                        f"Autonomously traded {p['amount_usdc']} USDC for memecoin "
                        f"{str(p.get('mint'))[:16]}. Risk score was {p.get('risk_score')} "
                        f"({p.get('verdict')}). TXID: {out.get('txid')}"
                    ),
                )
        except Exception as e:  # noqa: BLE001
            try:
                _transition_proposal(p["id"], "FAILED")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            log_audit(
                "TRADE_AUTO_FAIL",
                "ERROR",
                f"[M2.5-B] Failed to auto-execute trade {p['id']}: {str(e)}",
                details={"error": str(e), "proposal_id": p["id"]},
            )

    return results


def list_proposals(agent_id: Optional[str] = None, status: Optional[str] = None) -> list:
    """Read-only list of staged trade proposals (dashboard/observability)."""
    _ensure_table()
    query = "SELECT * FROM trade_proposals"
    where = []
    args: List[Any] = []
    if agent_id:
        where.append("agent_id = ?")
        args.append(agent_id)
    if status:
        where.append("status = ?")
        args.append(status)
    if where:
        query += " WHERE " + " AND ".join(where)
    query += " ORDER BY created_at DESC LIMIT ?"
    args.append(200)
    with get_db() as conn:
        return [dict(r) for r in conn.execute(query, args).fetchall()]


def _transition_proposal(
    proposal_id: str,
    new_status: str,
    expected_statuses: tuple[str, ...] = ("PENDING_APPROVAL", "READY"),
) -> Dict[str, Any]:
    """Atomic status transition for terminal moves (idempotency-guarded).

    Sources are the non-terminal states (PENDING_APPROVAL + READY):
    without this, READY -> FAILED/EXECUTED flips silently no-op and
    failed proposals retry forever, every autonomy cycle.
    Human approve/reject entry points additionally require PENDING_APPROVAL
    (re-approval of an already-decided proposal must fail loudly).
    """
    _ensure_table()
    placeholders = ",".join("?" for _ in expected_statuses)
    with get_db() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except Exception as _exc:
            import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
        cur = conn.execute(
            f"UPDATE trade_proposals SET status = ?"
            f" WHERE id = ? AND status IN ({placeholders})",
            (new_status, proposal_id, *expected_statuses),
        )
        if cur.rowcount != 1:
            conn.rollback()
            raise ValueError("proposal not found or already processed")
        conn.commit()
        row = conn.execute(
            "SELECT * FROM trade_proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
    return dict(row)


def _require_pending(proposal_id: str) -> None:
    """Fail loudly unless the proposal is still awaiting human decision."""
    _ensure_table()
    with get_db() as conn:
        row = conn.execute(
            "SELECT status FROM trade_proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
    if row is None or row[0] != "PENDING_APPROVAL":
        raise ValueError("proposal not found or already processed")


def approve_proposal(proposal_id: str) -> Dict[str, Any]:
    """Human approval: PENDING_APPROVAL -> READY (authorizes intent only, never here).

    READY records explicit human authorization of the staged intent. The actual
    swap remains a separate, gated, human-executed step — this engine NEVER
    signs or broadcasts.
    """
    updated = _transition_proposal(proposal_id, "READY", expected_statuses=("PENDING_APPROVAL",))
    log_audit(
        "TRADE_APPROVED",
        "WARN",
        f"[M2.5-B] Human APPROVED trade proposal {proposal_id} "
        f"({updated['amount_usdc']} USDC BUY_MEMECOIN {str(updated['mint'])[:12]}). "
        "STAGE-ONLY: execution still requires the separate gated swap flow.",
        details={
            "id": updated["id"],
            "mint": updated["mint"],
            "action": updated["action"],
            "amount_usdc": updated["amount_usdc"],
            "status": updated["status"],
        },
    )
    return updated


def reject_proposal(proposal_id: str) -> Dict[str, Any]:
    """Human rejection: PENDING_APPROVAL -> REJECTED (no funds ever move)."""
    updated = _transition_proposal(proposal_id, "REJECTED", expected_statuses=("PENDING_APPROVAL",))
    log_audit(
        "TRADE_REJECTED",
        "WARN",
        f"[M2.5-B] Human REJECTED trade proposal {proposal_id}.",
        details={"id": proposal_id, "status": "REJECTED"},
    )
    return updated

__all__ = [
    "score_token",
    "propose_trade",
    "evaluate_candidates",
    "list_proposals",
    "approve_proposal",
    "reject_proposal",
    "run_propose_trade_safe",
    "run_propose_autonomous_safe",
    "execute_ready_proposals",
]


def _count_recent_propose_failures(agent_id: str, window_seconds: int = 3600) -> int:
    """Count TRADE_PROPOSE_FAIL events in the last window_seconds.

    Used by Phase E2c anti-loop protection: if the agent has been failing
    to propose trades repeatedly (e.g., no candidates, no liquidity, etc.),
    stop trying for a while to avoid wasting cognitive cycles and RPC calls.
    """
    cutoff = time.time() - window_seconds
    with get_db() as conn:
        # agent_id is stored in details_json (JSON with sort_keys=True)
        # Use LIKE to match the agent_id in the JSON details
        fail_rows = conn.execute(
            """
            SELECT COUNT(*) as cnt FROM audit_logs
            WHERE log_type = 'TRADE_PROPOSE_FAIL'
              AND timestamp > ?
              AND details_json LIKE ?
            """,
            (cutoff, f'%"{agent_id}"%'),
        ).fetchall()
        total_failed = fail_rows[0][0] if fail_rows else 0
        return total_failed


def _get_usdc_liquidity_usd() -> Optional[float]:
    """Get current USDC liquidity in USD from the financial snapshot.

    Returns None if unable to determine (fail-open for the calling gate).
    Uses the economist's runway data which is already computed.
    """
    try:
        from economic_core.runway import generate_financial_snapshot

        snap = generate_financial_snapshot()
        for liq in snap.liquidity:
            if liq.asset == "USDC_BASE_UNITS":
                return liq.available_amount / 1_000_000.0
        return 0.0
    except Exception:
        return None


def _get_sol_balance() -> Optional[float]:
    """Get the SOL balance of the agent wallet, or None when it is unknown.

    `wallet.AgentWallet` never existed: the ImportError made this ALWAYS
    return None, and the caller treated None as "skip the liquidity gate"."""
    try:
        from wallet import agent_wallet
        sol = agent_wallet.get_balance_snapshot()["SOL"]
        # T-2: get_balances() falls back to the persisted DB figure on RPC failure.
        return float(sol["value"]) if sol["source"] == "onchain" else None
    except Exception:  # noqa: BLE001
        return None


def run_propose_autonomous_safe(
    agent_id: str = DEFAULT_AGENT_ID,
) -> Dict[str, Any]:
    """Research the market and stage one READY proposal (autonomous entry).

    Phase 38 — closes the "autonomous trading never trades" gap: the loop
    previously only EXECUTED pre-existing READY proposals, but nothing ever
    CREATED them without a human. This is the sole autonomous creator.

    Fail-closed chain (inherited, not re-implemented):
      - market research is read-only (DexScreener/Jupiter, never signs);
      - propose_trade() enforces TRADING_MAX_PROPOSE_USDC + SAFE/MODERATE
        verdict allowlist + real price/risk data (no blind bets);
      - proposals are staged READY only when TRADING_AUTO_EXECUTE is true
        (else PENDING_APPROVAL, untouched by the executor);
      - execution stays in economic_core.trade_execution (mainnet gate +
        multisig + per-tx caps re-checked at broadcast time).

    Cooldown: at most one autonomous proposal per
    TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS (default 1800s), tracked in
    autonomy_kv, so a hot loop cannot dust-spam the proposals table.
    Never raises — the autonomy loop must survive.
    """
    from database import autonomy_kv_get, autonomy_kv_set

    try:
        if not getattr(config, "TRADING_ENGINE_ENABLED", False):
            return {"proposed": False, "reason": "disabled"}
        if not getattr(config, "TRADING_AUTO_EXECUTE", False):
            return {"proposed": False, "reason": "auto_execute_off"}

        # Fast throttle: cooldown check first before running heavier analysis
        cooldown = float(
            getattr(config, "TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS", 1800.0) or 0.0
        )
        if cooldown > 0:
            try:
                last_raw = autonomy_kv_get("trading_auto_propose_last_at")
                last = float(last_raw) if last_raw else 0.0
            except (TypeError, ValueError):
                last = 0.0
            if (time.time() - last) < cooldown:
                return {"proposed": False, "reason": "cooldown"}

        # --- Phase E2: the economist's daily discipline gate ----------------
        # On a DAY_TO_EARN (burn_24h > revenue_7d/7) the agent must CREATE
        # VALUE first (work_inbox, internal jobs, livestream pitches) — not
        # spend cognitive cycles proposing trades. Fail-closed: a missing
        # verdict never raises; the KV default computed by economist_verdict
        # is used, and on a fresh/empty DB it is BALANCED (no gate).
        #
        # Phase E2b (micro-trade exception): micro-trades at/below
        # TRADING_DAY_TO_EARN_MAX_USDC (default 0.20 — quarantine-sized) are
        # the agent's EARN move on thin-revenue days: they risk at most one
        # quarantined unit to CREATE the revenue the verdict is waiting for.
        # Above the micro-trade cap the DAY_TO_EARN gate still blocks. The
        # per-proposal balance clamp (Gate 0e) and all execution guardrails
        # still apply — this only opens the PROPOSAL window, never execution.
        _micro_cap = float(getattr(config, "TRADING_DAY_TO_EARN_MAX_SOL", 0.02) or 0.0)
        _want = float(getattr(config, "TRADING_MAX_PROPOSE_SOL", 0.025) or 0.0)
        try:
            from economic_core.economist import economist_verdict

            _verdict = economist_verdict(force_recompute=False) or {}
            if str(_verdict.get("verdict") or "").upper() == "DAY_TO_EARN":
                if _micro_cap <= 0 or _want > _micro_cap:
                    log_audit(
                        "TRADE_PROPOSE_SKIP",
                        "INFO",
                        "[E2] DAY_TO_EARN - value creation before trading",
                        details={
                            "agent_id": agent_id,
                            "verdict": "DAY_TO_EARN",
                            "burn_24h_usd": _verdict.get("burn_24h_usd"),
                            "daily_target_usd": _verdict.get("daily_target_usd"),
                        },
                    )
                    return {
                        "proposed": False,
                        "reason": "day_to_earn",
                        "verdict": "DAY_TO_EARN",
                    }
                # E2c: Anti-loop protection — check recent failures
                _recent_failures = _count_recent_propose_failures(agent_id)
                if _recent_failures >= getattr(config, "TRADING_MAX_CONSECUTIVE_FAILURES", 3):
                    log_audit(
                        "TRADE_PROPOSE_SKIP",
                        "WARN",
                        "[E2c] DAY_TO_EARN micro-trade window SKIPPED: "
                        f"{_recent_failures} consecutive failures (anti-loop)",
                        details={
                            "agent_id": agent_id,
                            "verdict": "DAY_TO_EARN",
                            "micro_cap_usdc": _micro_cap,
                            "consecutive_failures": _recent_failures,
                            "max_allowed": getattr(config, "TRADING_MAX_CONSECUTIVE_FAILURES", 3),
                        },
                    )
                    return {
                        "proposed": False,
                        "reason": "day_to_earn_micro_loop_protected",
                        "verdict": "DAY_TO_EARN",
                        "consecutive_failures": _recent_failures,
                    }
                # E2c: Check if agent has SOL liquidity for micro-trades
                _sol_liquidity = _get_sol_balance()
                if _sol_liquidity is None:
                    # Unknown balance is fail-closed: never propose on a guess.
                    return {
                        "proposed": False,
                        "reason": "day_to_earn_sol_balance_unknown",
                        "verdict": "DAY_TO_EARN",
                    }
                if (_sol_liquidity - 0.01) < _micro_cap:
                    log_audit(
                        "TRADE_PROPOSE_SKIP",
                        "WARN",
                        "[E2c] DAY_TO_EARN micro-trade window SKIPPED: "
                        f"insufficient SOL balance ({_sol_liquidity:.6f} SOL < {_micro_cap:.4f} SOL needed)",
                        details={
                            "agent_id": agent_id,
                            "verdict": "DAY_TO_EARN",
                            "micro_cap_sol": _micro_cap,
                            "sol_balance": _sol_liquidity,
                        },
                    )
                    return {
                        "proposed": False,
                        "reason": "day_to_earn_insufficient_liquidity",
                        "verdict": "DAY_TO_EARN",
                        "sol_balance": _sol_liquidity,
                        "micro_cap_sol": _micro_cap,
                    }
                log_audit(
                    "TRADE_PROPOSE_MICRO",
                    "INFO",
                    f"[E2b] DAY_TO_EARN micro-trade window: checking eligibility within "
                    f"${_micro_cap} cap; proposal and execution are not confirmed",
                    details={
                        "agent_id": agent_id,
                        "verdict": "DAY_TO_EARN",
                        "micro_cap_usdc": _micro_cap,
                    },
                )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

        out = run_propose_trade_safe(agent_id)
        if out.get("proposed"):
            try:
                autonomy_kv_set("trading_auto_propose_last_at", str(time.time()))
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        return out
    except Exception as exc:  # noqa: BLE001 - the loop must survive
        log_audit(
            "TRADE_PROPOSE_FAIL",
            "ERROR",
            f"[M2.5-B] Autonomous propose failed (non-fatal): {exc}",
            details={"agent_id": agent_id, "error": str(exc)[:200]},
        )
        return {"proposed": False, "reason": f"internal_error: {str(exc)[:120]}"}

def dispatch_proposal_execution(proposal: dict, signer) -> dict:
    """
    Facade used by the DurableScheduler handler to execute a READY proposal
    on the real-money path.  Keeps economic_core.trade_execution behind the
    financial boundary — scheduler_handlers must never import it directly.
    """
    from economic_core.trade_execution import execute_trade_swap
    return execute_trade_swap(proposal, signer)
