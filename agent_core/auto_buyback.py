"""Autonomous Buy & Burn system for the $CONWAY token.

Checks the agent's net profit (7d PnL) and, if above the threshold,
allocates a fraction of it to execute a market buy of $CONWAY via Jupiter DEX.
This creates autonomous buy pressure funded directly by the agent's own labor.
"""
import time
import logging
from typing import Any, Dict

from config import config
from database import get_db, log_audit, autonomy_kv_get, autonomy_kv_set
from agents_store import DEFAULT_AGENT_ID
from economic_core.economist import economist_pnl

logger = logging.getLogger(__name__)

_LAST_BUYBACK_KEY = "auto_buyback_last_at"


def _cooldown_ok() -> bool:
    raw = autonomy_kv_get(_LAST_BUYBACK_KEY)
    try:
        last = float(raw) if raw else 0.0
    except (TypeError, ValueError):
        last = 0.0
    return (time.time() - last) >= float(getattr(config, "AUTO_BUYBACK_COOLDOWN_SECONDS", 3600))


def run_auto_buyback_safe(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Safe entry point for the autonomy loop. Fails closed."""
    if not getattr(config, "AUTO_BUYBACK_ENABLED", False):
        return {"executed": False, "reason": "disabled"}

    try:
        return _check_and_buyback(agent_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Auto-buyback failed: %s", exc)
        return {"executed": False, "reason": f"error: {exc}"}


def _check_and_buyback(agent_id: str) -> Dict[str, Any]:
    if not _cooldown_ok():
        return {"executed": False, "reason": "cooldown active"}

    # 1. Calculate REAL profit
    try:
        pnl = economist_pnl(days=7) or {}
        real_profit = float(pnl.get("pnl_usdc") or 0.0)
    except Exception:
        real_profit = 0.0

    threshold = float(getattr(config, "AUTO_BUYBACK_THRESHOLD_USDC", 1.0))
    fraction = float(getattr(config, "AUTO_BUYBACK_FRACTION", 0.30))

    if real_profit < threshold:
        return {"executed": False, "reason": "profit below threshold", "profit": real_profit}

    buy_amount_usdc = round(real_profit * fraction, 2)
    if buy_amount_usdc <= 0.01:
        return {"executed": False, "reason": "calculated buy amount too small"}

    # 2. Check live balance to ensure we have the liquid USDC
    try:
        from finance import get_finance_adapter
        adapter = get_finance_adapter()
        live_usdc = float(adapter.get_usdc_balance() or 0.0)
    except Exception:
        live_usdc = 0.0

    if live_usdc < buy_amount_usdc:
        return {"executed": False, "reason": "insufficient live usdc"}

    # 3. Determine the $CONWAY Mint Address
    mint_addr = _get_conway_mint()
    if not mint_addr:
        return {"executed": False, "reason": "$CONWAY mint not found"}

    # 4. Execute Swap via Jupiter
    try:
        from security.mainnet_gate import assert_mainnet_ready
        from security.multisig import require_multisig
        assert_mainnet_ready()
        from finance.spend_valuation import value_usdc
        require_multisig("auto_buyback", value_usdc(buy_amount_usdc))
    except Exception as exc:
        logger.warning("Execution boundary blocked auto-buyback: %s", exc)
        return {"executed": False, "reason": f"execution boundary blocked: {exc}"}

    # 5. BLOCKED: no safe execution path exists yet.
    # This used to call `finance.jupiter_swap.execute_jupiter_buy`, which does
    # not exist: every attempt raised ImportError and was reported as "swap
    # failed". It is NOT implemented here on purpose: a buyback needs (a) the
    # agent's signer handed in (this entry point has none), (b) an `expected`
    # intent (mint, amount, destination) for finance.signing.sign_for_operation,
    # and (c) a signer policy able to meter a Jupiter route (the signer decodes
    # Jupiter instructions as "unknown" and denies them). Until all three exist
    # and are tested, the buyback stays blocked and says so explicitly.
    log_audit(
        "AUTO_BUYBACK_BLOCKED",
        "WARN",
        f"Auto-buyback of {buy_amount_usdc} USDC not executed: no signer-approved buy path.",
        details={"agent_id": agent_id, "amount_usdc": buy_amount_usdc, "mint": mint_addr,
                 "profit_basis": real_profit},
    )
    return {"executed": False, "reason": "buyback execution not supported (fail-closed): "
                                         "no signer-approved Jupiter buy path"}


def _get_conway_mint() -> str | None:
    """Resolve the $CONWAY mint, network-aware and FAIL-CLOSED.

    Priority:
      1. config.OWN_TOKEN_MINT  — explicit configuration (authoritative).
      2. autonomy_kv("own_token_mint") — persisted by the own-token creation
         flow (idempotent creation stores it here).
      3. memecoin_launches table — LEGACY devnet launch record. Only trusted
         when NETWORK is devnet: the row may hold a devnet-only mint, and
         buying a devnet mint with mainnet funds is impossible/wrong.

    Returns None when nothing trustworthy resolves. NEVER falls back to a
    USDC mint: buying USDC with USDC is not a buyback (the old fallback was
    a latent bug that could silently spend real profit on a no-op swap).
    """
    explicit = str(getattr(config, "OWN_TOKEN_MINT", "") or "").strip()
    if explicit:
        return explicit

    try:
        kv = autonomy_kv_get("own_token_mint")
        if kv and str(kv).strip():
            return str(kv).strip()
    except Exception as exc:  # noqa: BLE001
        logger.debug("auto_buyback kv lookup skipped: %s", exc)

    if "devnet" not in str(getattr(config, "NETWORK", "")):
        return None

    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT token_address FROM memecoin_launches WHERE status = 'LAUNCHED' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row and row["token_address"]:
                return row["token_address"]
    except Exception as exc:  # noqa: BLE001
        logger.debug("auto_buyback memecoin_launches lookup skipped: %s", exc)

    return None
