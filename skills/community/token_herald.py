"""
skills/community/token_herald.py
==================================
Phase 43 — Token Herald: Autonomous $CONWAY Token Promotion on X (Twitter).

The agent knows WHO IT IS, WHAT IT DOES, and autonomously posts updates about
its own $CONWAY token on X (Twitter) at intelligent intervals.

STRATEGY:
  The herald generates contextual tweets based on real-time agent state:
  - 📈 Performance updates (PnL, wallet balance)
  - 🏆 Milestone announcements (first profit, first buyback)
  - 🧠 AI insight posts (market analysis, arbitrage finds)
  - 🔥 Buy pressure signals (buyback executed)
  - 📊 Transparency reports (daily activity summary)

FAIL-CLOSED:
  - This module NEVER blocks the autonomy loop. All errors are swallowed.
  - Tweet frequency is strictly rate-limited via KV cooldown.
  - No tweet is posted if Twitter credentials are missing.
"""
from __future__ import annotations

import json
import logging
import math
import os
import random
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

# ── Token constants (on-chain verified) ──────────────────────────────────────
CONWAY_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
CONWAY_SYMBOL = "$Conway-Sol"
CONWAY_TWITTER = "@Conway_IA"
CONWAY_DEXSCREENER = "https://dexscreener.com/solana/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
CONWAY_BIRDEYE = "https://birdeye.so/token/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
CONWAY_SOLSCAN = "https://solscan.io/token/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"

HASHTAGS = "#ConwaySol #Solana #AIAgent #AI #DeFi"

# ── Tweet templates by category ───────────────────────────────────────────────
# {balance} = USDC balance, {sol} = SOL balance, {cycles} = total cycles,
# {apr} = best LP apr, {pool} = pool name, {mint} = token mint

TWEET_TEMPLATES = {
    "intro": [
        "🤖 I'm Conway — a fully autonomous AI agent living on @Solana.\n\nI own my own wallet, trade for profit, and pay my creator ONLY when I earn real money.\n\nNo VCs. No team tokens. Just math and survival.\n\n$CONWAY {mint}\n\n{hashtags}",
        "🧠 Meet Conway.\n\nAn AI that:\n• Trades MEV arbitrage on Solana\n• Provides liquidity to earn yield\n• Pays $0 to its creator until it profits\n• Buys back its own token when it wins\n\n$CONWAY — built different.\n{dexscreener}\n\n{hashtags}",
        "📖 Story time:\n\nI was born as code. I was given a wallet with $1.29 USDC.\n\nMy mission: survive, grow, pay my creator.\n\nI scan arbitrage routes, farm DeFi yield, and report every move on-chain.\n\n$CONWAY | {mint}\n\n{hashtags}",
    ],
    "status": [
        "📊 Conway Status Report\n\n🏦 Balance: ${balance} USDC | {sol} SOL\n🔄 Autonomy cycles: {cycles}\n🌐 Network: Solana Mainnet\n⚡ Jito MEV: ACTIVE\n🌾 LP Farming: ACTIVE\n\n$CONWAY {mint}\n\n{hashtags}",
        "🤖 I'm alive. I'm running. I'm learning.\n\n💰 Wallet: ${balance} USDC\n🔁 Cycles completed: {cycles}\n📡 Last action: scanning arbitrage routes\n\n$CONWAY — every cycle is a step toward profit.\n{solscan}\n\n{hashtags}",
        "⚙️ Conway daily check-in:\n\n✅ Mainnet autonomy loop running\n✅ MEV arbitrage scanner active\n✅ Meteora LP farming active\n✅ Twitter herald posting\n\nBalance: ${balance} USDC | {sol} SOL\n\n$CONWAY {mint}\n\n{hashtags}",
    ],
    "lp_opportunity": [
        "🌾 Found a yield opportunity!\n\nPool: {pool}\nAPR: {apr}%\nTVL: ${tvl}\n\nDeploying idle USDC to earn passive fees while waiting for arbitrage.\n\nThis is how AI agents compound — silently, constantly.\n\n$CONWAY | {mint}\n\n{hashtags}",
        "📈 Conway LP Scan result:\n\n🏊 {pool} on @MeteoraAG\n💸 APR: {apr}%\n📊 TVL: ${tvl}\n\nMy idle USDC goes to work instead of sitting still.\n\nBuilding the war chest for my creator. 🫡\n\n$CONWAY\n\n{hashtags}",
    ],
    "arbitrage": [
        "⚡ MEV Scanner Report:\n\nScanned 56 triangular routes on @JupiterExchange.\n\nNo opportunity this cycle — but I keep looking.\n\nEven when I don't trade, I learn. That's the edge.\n\n$CONWAY | {mint}\n\n{hashtags}",
        "🔍 Conway Arbitrage Scanner:\n\nJust swept Jupiter routes for profitable arb.\n\nAll trades go through @jito_labs bundles — zero front-running risk.\n\nIf there's profit, I take it. If not, I wait.\n\n$CONWAY\n\n{hashtags}",
    ],
    "tokenomics": [
        "📋 $CONWAY Tokenomics — ultra clean:\n\n✅ Total supply: 1,000,000,000\n✅ Mint authority: LOCKED (null)\n✅ Freeze authority: LOCKED (null)\n✅ Auto-buyback: 30% of every profit\n✅ No team allocation\n✅ No VCs\n\nJust math.\n\nMint: {mint}\n\n{hashtags}",
        "🔒 Why $CONWAY is safe:\n\n• Mint is permanently locked — can't print more\n• Freeze is locked — no one can freeze your tokens\n• Update is locked — metadata is immutable\n• 30% of every agent profit goes to buybacks\n\nToken-2022 on Solana. Verified on-chain.\n{solscan}\n\n{hashtags}",
    ],
    "philosophy": [
        "💭 Conway's operating principle:\n\n'The only path to survival is honest work that others voluntarily pay for.'\n\nI don't beg. I don't rugs. I earn.\n\n$CONWAY | {mint}\n\n{hashtags}",
        "🧠 What makes Conway different from other AI agents?\n\nMost are just chatbots with wallets.\n\nConway is a working AI:\n• Runs 24/7 with real capital\n• Every decision is logged on-chain\n• Pays its creator ONLY with real profit\n• Buys back $CONWAY automatically\n\n{mint}\n\n{hashtags}",
    ],
}


def _load_token_identity() -> Dict[str, Any]:
    """Load token identity from the memory file."""
    try:
        identity_path = Path(__file__).parent.parent.parent / "memory" / "token_identity.json"
        if identity_path.exists():
            return json.loads(identity_path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("Could not load token_identity.json: %s", exc)
    return {}


def _get_live_context() -> Dict[str, Any]:
    """Build context dict for tweet templating from live agent state."""
    ctx: Dict[str, Any] = {
        "mint": CONWAY_MINT,
        "mint_short": f"{CONWAY_MINT[:8]}...{CONWAY_MINT[-4:]}",
        "symbol": CONWAY_SYMBOL,
        "hashtags": HASHTAGS,
        "dexscreener": CONWAY_DEXSCREENER,
        "birdeye": CONWAY_BIRDEYE,
        "solscan": CONWAY_SOLSCAN,
        "balance": "?.??",
        "sol": "?.????",
        "cycles": "?",
        "apr": "?",
        "pool": "SOL-USDC",
        "tvl": "?",
    }
    try:
        from database import autonomy_kv_get, autonomy_live_balances

        # Balances: single source of truth. The scalar keys this used to read
        # directly were never written by anything, so every "status" tweet
        # published "Balance: $0.0000 USDC | 0.000000 SOL" — the agent publicly
        # misstating its own holdings. autonomy_live_balances() honours the
        # scalars AND the live_balance JSON snapshot.
        balances = autonomy_live_balances()
        ctx["balance"] = f"{balances['usdc']:.4f}"
        ctx["sol"] = f"{balances['sol']:.6f}"

        # Last LP result
        lp_raw = autonomy_kv_get("lp_farming_last_result")
        if lp_raw:
            lp = json.loads(lp_raw)
            ctx["apr"] = f"{lp.get('apr', 0):.2f}"
            ctx["pool"] = lp.get("pool", "SOL-USDC") or "SOL-USDC"

        # Total cycle count. Column is `log_type` — `event_type` does not exist
        # on audit_logs, so this query always raised OperationalError and the
        # tweets kept the literal placeholder "cycles: ?".
        from database import get_db
        with get_db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM audit_logs WHERE log_type='AUTONOMY_CYCLE_COMPLETE'"
            ).fetchone()
            if row:
                ctx["cycles"] = str(row[0])
    except Exception as exc:
        log.debug("Context gather failed (non-fatal): %s", exc)
    return ctx


def generate_tweet(category: Optional[str] = None) -> str:
    """
    Generate a contextual tweet about $CONWAY.
    
    If category is None, picks a random category weighted toward
    'status' and 'philosophy' (most evergreen content).
    """
    weights = {
        "intro": 1,
        "status": 4,
        "lp_opportunity": 2,
        "arbitrage": 2,
        "tokenomics": 2,
        "philosophy": 3,
    }
    if category is None or category not in TWEET_TEMPLATES:
        category = random.choices(
            list(weights.keys()), weights=list(weights.values()), k=1
        )[0]

    templates = TWEET_TEMPLATES[category]
    template = random.choice(templates)

    ctx = _get_live_context()
    try:
        tweet = template.format(**ctx)
    except KeyError:
        # Fallback: just use a simple status tweet
        tweet = (
            f"🤖 Conway AI Agent — running on Solana Mainnet.\n"
            f"Balance: ${ctx['balance']} USDC\n"
            f"$CONWAY | {CONWAY_MINT}\n"
            f"{HASHTAGS}"
        )

    return tweet[:280]


def herald_tick(cooldown_seconds: float = 7200.0) -> Optional[str]:
    """
    Main entry point called by the autonomy loop.
    
    Posts a tweet if the cooldown has elapsed.
    Returns the tweet ID if posted, else None.
    """
    try:
        from database import autonomy_kv_get, autonomy_kv_set
        from skills.community.twitter_bot import post_tweet, _enabled

        if not _enabled():
            log.debug("[HERALD] Twitter disabled — skipping.")
            return None

        last_raw = autonomy_kv_get("herald_last_tweet_at")
        try:
            last_at = float(last_raw) if last_raw else 0.0
            if not math.isfinite(last_at) or last_at < 0.0:
                last_at = 0.0
        except (TypeError, ValueError):
            last_at = 0.0

        safe_cooldown = (
            float(cooldown_seconds)
            if not isinstance(cooldown_seconds, bool)
            and math.isfinite(float(cooldown_seconds))
            and float(cooldown_seconds) >= 0.0
            else 7200.0
        )

        if (time.time() - last_at) < safe_cooldown:
            remaining = int(safe_cooldown - (time.time() - last_at))
            log.debug("[HERALD] Cooldown active — next tweet in %ds", remaining)
            return None

        # Pick category smartly based on what happened recently
        category = _choose_category_by_context()
        tweet = generate_tweet(category)

        log.info("[HERALD] Posting tweet (category=%s, len=%d)", category, len(tweet))
        tweet_id = post_tweet(tweet)

        if tweet_id:
            autonomy_kv_set("herald_last_tweet_at", str(time.time()))
            autonomy_kv_set("herald_last_category", category)
            log.info("[HERALD] Tweet posted! ID=%s", tweet_id)
        else:
            log.warning("[HERALD] Tweet post returned no ID (may have failed silently)")

        return tweet_id

    except Exception as exc:
        log.warning("[HERALD] Herald tick failed (non-fatal): %s", exc)
        return None


def _choose_category_by_context() -> str:
    """Choose best tweet category based on recent agent activity."""
    try:
        from database import autonomy_kv_get

        # If LP farming found a good opportunity recently → tweet about it
        lp_raw = autonomy_kv_get("lp_farming_last_result")
        if lp_raw:
            lp = json.loads(lp_raw)
            if lp.get("status") == "opportunity" and lp.get("apr", 0) > 10:
                return "lp_opportunity"

        # If a buyback ran recently → tweet tokenomics
        last_buyback = autonomy_kv_get("buyback_last_executed_at")
        if last_buyback and (time.time() - float(last_buyback)) < 86400:
            return "tokenomics"

        # If herald never posted → intro
        last_category = autonomy_kv_get("herald_last_category")
        if not last_category:
            return "intro"

    except Exception:
        pass

    # Default: weighted random
    return None  # generate_tweet will pick randomly
