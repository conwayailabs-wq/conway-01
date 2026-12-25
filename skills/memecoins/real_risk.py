"""Real on-chain risk analysis for SPL mints (replaces simulated factors).

Reads the mint account directly from Solana RPC:
  - mint authority: none (renounced) vs SET (can inflate supply)
  - freeze authority: none vs SET (can freeze holder accounts)
  - supply: total issued units

Bluechips (JUP/USDT/WSOL/USDC) are whitelisted to SAFE — they are the
highest-liquidity, most-audited mints on Solana and the simulated scorer
can never rate them below MODERATE (mint_authority 25 + lp_burned 15 = 40).
"""
from __future__ import annotations

import base64
import json
import math
import time
import urllib.request
from collections import OrderedDict
from typing import Any, Dict, Optional

from security.network import assert_readonly_rpc_allowed, urlopen_no_redirect

_MAX_RPC_RESPONSE_BYTES = 262_144  # 256 KiB cap for RPC responses

# Bluechip mints verified on-chain (getAccountInfo, 2026-09-11):
# JUP mintAuth=none | USDT mintAuth=SET+freezeAuth=SET (Tether) |
# WSOL mintAuth=none (supply 0) | USDC mintAuth=SET+freezeAuth=SET (Circle)
BLUECHIP_MINTS = frozenset({
    "So11111111111111111111111111111111111111112",  # WSOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",  # JUP
})

_MINT_FACTS_CACHE: OrderedDict[str, dict] = OrderedDict()
_MINT_FACTS_MAX_ENTRIES = 2000
_MINT_FACTS_TTL = 86400.0  # 24h — mint authorities rarely change


def _store_mint_facts(mint: str, facts: Dict[str, Any], now: float) -> None:
    expired = [k for k, v in _MINT_FACTS_CACHE.items() if float(v.get("expires", 0.0)) <= now]
    for k in expired:
        _MINT_FACTS_CACHE.pop(k, None)
    _MINT_FACTS_CACHE[mint] = {"facts": facts, "expires": now + _MINT_FACTS_TTL}
    _MINT_FACTS_CACHE.move_to_end(mint)
    cap = max(1, int(_MINT_FACTS_MAX_ENTRIES))
    while len(_MINT_FACTS_CACHE) > cap:
        _MINT_FACTS_CACHE.popitem(last=False)


def _rpc(config_rpc: str, method: str, params: list, timeout: float = 12.0) -> Optional[dict]:
    try:
        assert_readonly_rpc_allowed(config_rpc)
        t = float(timeout)
        if not math.isfinite(t) or t <= 0:
            return None
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        req = urllib.request.Request(
            config_rpc, data=body, headers={"Content-Type": "application/json"}
        )
        with urlopen_no_redirect(req, timeout=t) as resp:
            raw = resp.read(_MAX_RPC_RESPONSE_BYTES + 1)
        if len(raw) > _MAX_RPC_RESPONSE_BYTES:
            return None
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def fetch_mint_facts(mint: str) -> Dict[str, Any]:
    """Read real mint authorities + supply from Solana RPC.

    Returns {"ok": True, "mint_authority": bool, "freeze_authority": bool,
             "supply": int, ...} or {"ok": False, "reason": str}.
    Fail-closed: RPC failure = ok False (caller falls back to simulation).
    """
    if not mint or not isinstance(mint, str) or not mint.strip():
        return {"ok": False, "reason": "invalid_mint"}
    now = time.time()
    cached = _MINT_FACTS_CACHE.get(mint)
    if cached and cached.get("expires", 0) > now:
        return cached["facts"]

    try:
        from config import config as _cfg

        rpc_url = str(getattr(_cfg, "SOLANA_RPC_URL", "") or "")
    except Exception:
        return {"ok": False, "reason": "no_rpc_configured"}
    if not rpc_url:
        return {"ok": False, "reason": "no_rpc_configured"}

    data = _rpc(rpc_url, "getAccountInfo", [mint, {"encoding": "base64"}])
    if not data or not isinstance(data, dict):
        return {"ok": False, "reason": "rpc_unreachable"}
    val = (data.get("result") or {}).get("value")
    if not val:
        return {"ok": False, "reason": "mint_account_not_found"}
    try:
        raw = base64.b64decode(val["data"][0])
    except Exception:
        return {"ok": False, "reason": "decode_error"}
    
    valid_owners = (
        "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",  # Standard Token Program
        "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",  # Token-2022 Program
    )
    if len(raw) < 82 or val.get("owner") not in valid_owners:
        return {"ok": False, "reason": "not_a_token_mint"}

    facts: Dict[str, Any] = {
        "ok": True,
        "mint_authority_active": raw[0] != 0,
        "freeze_authority_active": raw[45] != 0,
        "supply": int.from_bytes(raw[36:44], "little"),
        "decimals": raw[44],
    }
    _store_mint_facts(mint, facts, now)
    return facts


def analyze_token_risk_real(mint: str) -> Dict[str, Any]:
    """Risk verdict from REAL on-chain mint facts + bluechip whitelist.

    Scoring (conservative, fail-closed):
      mint authority SET   -> +25 (can inflate)
      freeze authority SET -> +10 (bluechips carry this; Tether/Circle legal
                             requirement — NOT a rug signal at their scale)
      supply == 0 (WSOL)   -> -10 (native wrapper, no issuer risk)
    Bluechips bypass scoring -> SAFE/10 (audited, deep liquidity, routable).

    Unknown mints (RPC down / not a mint) return {"error": ...} so the
    caller falls back to the simulated scorer — never a blind SAFE.
    """
    if not mint or not isinstance(mint, str):
        return {"error": "Invalid mint"}
    if mint in BLUECHIP_MINTS:
        return {
            "mint": mint,
            "risk_score": 10,
            "verdict": "SAFE",
            "factors": {"bluechip_whitelisted": True},
            "analyzed_at": time.time(),
            "recommendation": "RESEARCH",
            "source": "onchain_bluechip",
        }
    facts = fetch_mint_facts(mint)
    if not facts.get("ok"):
        return {"error": facts.get("reason", "mint_facts_unavailable"), "mint": mint}
    score = 15  # base: unknown SPL mint starts at lp-unverified level
    if facts["mint_authority_active"]:
        score += 25
    if facts["freeze_authority_active"]:
        score += 10
    if facts.get("supply", 0) == 0:
        score -= 10
    score = max(0, min(score, 100))
    if score >= 70:
        verdict = "HONEYPOT"
    elif score >= 60:
        verdict = "HIGH_RISK"
    elif score <= 30:
        verdict = "SAFE"
    else:
        verdict = "MODERATE"
    return {
        "mint": mint,
        "risk_score": score,
        "verdict": verdict,
        "factors": {
            "mint_authority_active": facts["mint_authority_active"],
            "freeze_authority_active": facts["freeze_authority_active"],
            "supply": facts["supply"],
            "decimals": facts["decimals"],
        },
        "analyzed_at": time.time(),
        "recommendation": (
            "AVOID" if verdict in ("HONEYPOT", "HIGH_RISK")
            else "NEUTRAL" if verdict == "MODERATE" else "RESEARCH"
        ),
        "source": "onchain",
    }


__all__ = ["BLUECHIP_MINTS", "fetch_mint_facts", "analyze_token_risk_real"]
