import time
import urllib.request
import json
from typing import Dict, Any

from agent_core.skills.registry import SkillRegistry, Skill
from agent_core.own_token import get_own_token_status, create_own_token

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_PUMP_FUN_GRADUATION_SOL = 85.0  # SOL needed to graduate from Pump.fun to Raydium
_DEXSCREENER_API = "https://api.dexscreener.com/latest/dex/tokens/{mint}"


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

def _handler_get_own_token_status(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Check the status of the agent's own token."""
    try:
        status = get_own_token_status()
        status["timestamp"] = time.time()
        return status
    except Exception as e:
        return {"error": str(e)}


def _handler_create_own_token(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Create the agent's own token. If already exists, returns existing token."""
    try:
        result = create_own_token()
        result["timestamp"] = time.time()
        return result
    except Exception as e:
        return {"error": str(e)}


def _handler_transfer_own_token(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Transfer the agent's own token to another wallet (safety: pending approval)."""
    amount = arguments.get("amount", 0)
    destination = arguments.get("destination", "")

    if amount <= 0:
        return {"error": "Amount must be greater than 0"}
    if not destination:
        return {"error": "Destination wallet is required"}

    return {
        "status": "pending_manual_approval",
        "message": (
            f"SPL transfer of {amount} to {destination} requested. "
            "Mainnet token transfers require human/multisig approval in this phase."
        ),
        "amount": amount,
        "destination": destination,
        "timestamp": time.time(),
    }


def _handler_launch_raydium_pool(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Autonomous launch of a Raydium liquidity pool for the agent's own token."""
    from agent_core.raydium_launcher import execute_raydium_pool_launch
    from agent_core.own_token import get_own_token_mint
    
    agent_id = arguments.get("agent_id", "conway-01")
    sol_amount = float(arguments.get("sol_amount", 0.05))
    token_amount = float(arguments.get("token_amount", 1000000))
    
    mint = get_own_token_mint()
    if not mint:
        return {"success": False, "reason": "no_own_token", "message": "The agent has not created its own SPL token yet."}
        
    try:
        res = execute_raydium_pool_launch(mint, token_amount, sol_amount, agent_id)
        res["timestamp"] = time.time()
        return res
    except Exception as e:
        return {"success": False, "error": str(e), "timestamp": time.time()}


def _handler_monitor_token_market(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch live market data for the agent's own token from DexScreener (free, read-only).

    Returns price, FDV, liquidity, 24h volume, price change percentage, market
    sentiment and Pump.fun bonding-curve graduation progress so the agent can
    make market-aware decisions at no gas cost.
    """
    from agent_core.own_token import get_own_token_mint
    from config import config

    mint = get_own_token_mint()
    if not mint:
        return {
            "error": (
                "No own token registered. "
                "Run create_own_token or set own_token_mint in autonomy_kv."
            )
        }

    url = _DEXSCREENER_API.format(mint=mint)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Conway-Agent/1.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read())
    except Exception as e:
        return {"error": f"DexScreener request failed: {e}", "mint": mint}

    pairs = data.get("pairs") or []
    if not pairs:
        return {
            "mint": mint,
            "status": "no_pairs_found",
            "note": "Token may still be on bonding curve — no DEX pair indexed yet. Check Pump.fun.",
            "timestamp": time.time(),
        }

    # Use the most liquid pair as the canonical price source
    pair = max(pairs, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0))

    price_usd = float(pair.get("priceUsd") or 0)
    liquidity_usd = float((pair.get("liquidity") or {}).get("usd") or 0)
    fdv = float(pair.get("fdv") or 0)
    volume_24h = float((pair.get("volume") or {}).get("h24") or 0)
    price_change_24h = float((pair.get("priceChange") or {}).get("h24") or 0)
    dex_id = pair.get("dexId", "unknown")
    pair_address = pair.get("pairAddress", "unknown")

    # ---- Bonding Curve Progress ------------------------------------------------
    bonding_curve_progress_pct = None
    bonding_curve_note = ""
    if dex_id == "pumpfun" or "pump" in str(pair.get("labels", [])).lower():
        sol_price = float(getattr(config, "SOL_PRICE_USD", 97.0) or 97.0)
        sol_in_curve = liquidity_usd / sol_price if sol_price > 0 else 0
        bonding_curve_progress_pct = round(
            min(sol_in_curve / _PUMP_FUN_GRADUATION_SOL * 100, 100), 2
        )
        bonding_curve_note = (
            f"Pump.fun bonding curve: ~{sol_in_curve:.2f} SOL "
            f"/ {_PUMP_FUN_GRADUATION_SOL} SOL "
            f"({bonding_curve_progress_pct}% to Raydium graduation)"
        )

    # ---- Agent-readable sentiment ------------------------------------------------
    if price_change_24h > 10:
        sentiment = "BULLISH"
    elif price_change_24h > 0:
        sentiment = "POSITIVE"
    elif price_change_24h > -10:
        sentiment = "NEUTRAL"
    else:
        sentiment = "BEARISH"

    return {
        "mint": mint,
        "dex": dex_id,
        "pair_address": pair_address,
        "price_usd": price_usd,
        "fdv_usd": fdv,
        "liquidity_usd": liquidity_usd,
        "volume_24h_usd": volume_24h,
        "price_change_24h_pct": price_change_24h,
        "market_sentiment": sentiment,
        "bonding_curve_progress_pct": bonding_curve_progress_pct,
        "bonding_curve_note": bonding_curve_note,
        "timestamp": time.time(),
        "agent_note": (
            f"Your token CONWAY is trading at ${price_usd:.8f}. "
            f"FDV=${fdv:,.0f}. Sentiment: {sentiment}. "
            + (bonding_curve_note if bonding_curve_note else "")
        ),
    }


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register_own_token_skills() -> None:
    """Register all own-token skills into the singleton SkillRegistry (idempotent)."""
    registry = SkillRegistry()

    if not registry.get_skill("get_own_token_status"):
        registry.register(Skill(
            name="get_own_token_status",
            version="1.0.0",
            description="Check the current status and mint address of the agent's own SPL token.",
            input_schema={"type": "object", "properties": {}},
            output_schema={"type": "object"},
            timeout_sec=10.0,
            permissions=["read:token"],
            handler=_handler_get_own_token_status,
        ))

    if not registry.get_skill("create_own_token"):
        registry.register(Skill(
            name="create_own_token",
            version="1.0.0",
            description="Create the agent's own SPL token on Solana. Only runs once — idempotent.",
            input_schema={"type": "object", "properties": {}},
            output_schema={"type": "object"},
            timeout_sec=120.0,
            permissions=["write:token"],
            handler=_handler_create_own_token,
        ))

    if not registry.get_skill("transfer_own_token"):
        registry.register(Skill(
            name="transfer_own_token",
            version="1.0.0",
            description=(
                "Transfer the agent's own SPL token to a community member or customer. "
                "Currently returns a pending-approval payload (multisig required)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "destination": {
                        "type": "string",
                        "description": "The Solana wallet address to send to.",
                    },
                    "amount": {
                        "type": "number",
                        "description": "The amount of tokens to send.",
                    },
                },
                "required": ["destination", "amount"],
            },
            output_schema={"type": "object"},
            timeout_sec=30.0,
            permissions=["write:transfer"],
            handler=_handler_transfer_own_token,
        ))

    # Market Oracle — live DexScreener feed (cost = $0, no gas)
    if not registry.get_skill("monitor_token_market"):
        registry.register(Skill(
            name="monitor_token_market",
            version="1.0.0",
            description=(
                "Fetch live market data for the agent's own CONWAY token from DexScreener. "
                "Returns price_usd, fdv_usd, liquidity_usd, volume_24h_usd, "
                "price_change_24h_pct, market_sentiment (BULLISH/POSITIVE/NEUTRAL/BEARISH), "
                "and Pump.fun bonding curve graduation progress toward Raydium listing. "
                "Call this to understand the health and momentum of your own token "
                "before making economic decisions. No gas cost — read-only HTTP call."
            ),
            input_schema={"type": "object", "properties": {}},
            output_schema={"type": "object"},
            timeout_sec=15.0,
            permissions=["read:market"],
            handler=_handler_monitor_token_market,
        ))

    if not registry.get_skill("launch_raydium_pool"):
        registry.register(Skill(
            name="launch_raydium_pool",
            version="1.0.0",
            description=(
                "Launch a Raydium liquidity pool for the agent's own token. "
                "Earns 0.25% passive trading fees on all swaps. "
                "Requires a minimum of 0.05 SOL to pay for pool rent accounts."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "sol_amount": {
                        "type": "number",
                        "description": "SOL amount to add to liquidity (minimum 0.01)"
                    },
                    "token_amount": {
                        "type": "number",
                        "description": "Token amount to add to liquidity"
                    }
                }
            },
            output_schema={"type": "object"},
            timeout_sec=60.0,
            permissions=["write:defi"],
            handler=_handler_launch_raydium_pool,
        ))
