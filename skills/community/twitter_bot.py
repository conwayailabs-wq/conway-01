"""Twitter/X bot for the Conway-100 community.

Uses tweepy with the free Twitter API v2 tier:
- Post tweets (text-only, up to 280 chars)
- Read mentions timeline (replies to the bot)
- Reply to mentions with LLM-generated responses

All fail-closed: import tweepy errors, missing creds, and rate-limits
are swallowed — the autonomy loop never dies because of Twitter.

Env vars expected:
    TWITTER_ENABLED=true
    TWITTER_API_KEY=...
    TWITTER_API_SECRET=...
    TWITTER_ACCESS_TOKEN=...    (needs Read+Write permission)
    TWITTER_ACCESS_SECRET=...
    TWITTER_BEARER_TOKEN=...    (optional)
    TWITTER_CLIENT_ID=...       (OAuth 2.0)
    TWITTER_CLIENT_SECRET=...   (OAuth 2.0)
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional

from config import config
from database import log_audit, autonomy_kv_get, autonomy_kv_set

log = logging.getLogger(__name__)

# Circuit breaker: after this many consecutive 401s, stop trying Twitter reads
_ALPHA_CB_MAX_FAILS = 3
_ALPHA_CB_COOLDOWN = 6 * 3600  # 6h backoff after circuit opens
_ALPHA_CB_KEY = "twitter_alpha_circuit_fails"
_ALPHA_CB_OPEN_AT_KEY = "twitter_alpha_circuit_open_at"

_twitter_client: Any = None


def _enabled() -> bool:
    return str(getattr(config, "TWITTER_ENABLED", "false")).lower() == "true"


def _client() -> Any:
    global _twitter_client
    if _twitter_client is not None:
        return _twitter_client
    if not _enabled():
        return None
    try:
        import tweepy
        bearer  = getattr(config, "TWITTER_BEARER_TOKEN", "") or ""
        api_key = getattr(config, "TWITTER_API_KEY", "") or ""
        api_sec = getattr(config, "TWITTER_API_SECRET", "") or ""
        acc_tok = getattr(config, "TWITTER_ACCESS_TOKEN", "") or ""
        acc_sec = getattr(config, "TWITTER_ACCESS_SECRET", "") or ""

        if all([api_key, api_sec, acc_tok, acc_sec]):
            _twitter_client = tweepy.Client(
                bearer_token=bearer or None,
                consumer_key=api_key,
                consumer_secret=api_sec,
                access_token=acc_tok,
                access_token_secret=acc_sec,
                wait_on_rate_limit=True,
            )
            log.info("Twitter: OAuth 1.0a client initialized (@Conway_IA)")
            return _twitter_client

        if bearer:
            _twitter_client = tweepy.Client(bearer_token=bearer, wait_on_rate_limit=True)
            log.info("Twitter: Bearer-only client (read-only)")
            return _twitter_client

        log.warning("Twitter: missing credentials — bot disabled")
        return None
    except ImportError:
        log.warning("tweepy not installed — Twitter bot disabled")
        return None
    except Exception as exc:
        log.warning("Twitter init failed: %s", exc)
        return None


def post_tweet(text: str) -> Optional[str]:
    if not text or not _enabled() or _alpha_circuit_is_open():
        return None
    c = _client()
    if c is None:
        return None
    try:
        text = text[:280]
        resp = c.create_tweet(text=text)
        tid = resp.data["id"] if resp and resp.data else None
        if tid:
            log_audit("TWITTER_POST", "INFO", f"tweet {tid}: {text[:60]}...")
        return tid
    except Exception as exc:
        err = str(exc)
        if "401" in err or "403" in err or "Unauthorized" in err:
            _alpha_record_failure()
        log.warning("post_tweet failed: %s", exc)
        return None


def get_mentions(limit: int = 5) -> List[Dict[str, Any]]:
    if not _enabled() or _alpha_circuit_is_open():
        return []
    c = _client()
    if c is None:
        return []
    try:
        me = c.get_me()
        if not me or not me.data:
            return []
        uid = me.data.id
        resp = c.get_users_mentions(id=uid, max_results=min(limit, 10))
        if not resp or not resp.data:
            return []
        return [{"id": str(t.id), "text": t.text, "author": str(t.author_id)} for t in resp.data]
    except Exception as exc:
        err = str(exc)
        if "401" in err or "403" in err or "Unauthorized" in err:
            _alpha_record_failure()
        log.warning("get_mentions failed: %s", exc)
        return []


def reply_to_tweet(tweet_id: str, text: str) -> bool:
    if not _enabled() or _alpha_circuit_is_open():
        return False
    c = _client()
    if c is None:
        return False
    try:
        text = text[:280]
        c.create_tweet(text=text, in_reply_to_tweet_id=tweet_id)
        log_audit("TWITTER_REPLY", "INFO", f"reply {tweet_id}: {text[:60]}...")
        return True
    except Exception as exc:
        err = str(exc)
        if "401" in err or "403" in err or "Unauthorized" in err:
            _alpha_record_failure()
        log.warning("reply_to_tweet failed: %s", exc)
        return False


_SOLANA_MINT_RE = re.compile(r'\b[1-9A-HJ-NP-Za-km-z]{32,44}\b')


def _alpha_circuit_is_open() -> bool:
    """Check if the Twitter read circuit breaker is open (too many 401s)."""
    try:
        open_at = float(autonomy_kv_get(_ALPHA_CB_OPEN_AT_KEY) or 0)
        if open_at > 0 and (time.time() - open_at) < _ALPHA_CB_COOLDOWN:
            return True  # still in cooldown, skip Twitter
        if open_at > 0:
            # Cooldown expired — reset and try again
            autonomy_kv_set(_ALPHA_CB_KEY, "0")
            autonomy_kv_set(_ALPHA_CB_OPEN_AT_KEY, "0")
    except Exception:
        pass
    return False


def _alpha_record_failure() -> None:
    """Record a Twitter read failure and open the circuit after max fails."""
    try:
        fails = int(autonomy_kv_get(_ALPHA_CB_KEY) or 0) + 1
        autonomy_kv_set(_ALPHA_CB_KEY, str(fails))
        if fails >= _ALPHA_CB_MAX_FAILS:
            autonomy_kv_set(_ALPHA_CB_OPEN_AT_KEY, str(time.time()))
            log.warning(
                "[alpha_scan] circuit OPEN after %d consecutive failures — "
                "pausing Twitter reads for %dh", fails, _ALPHA_CB_COOLDOWN // 3600
            )
    except Exception:
        pass


def _scan_alpha_dexscreener_fallback(limit: int = 5) -> List[str]:
    """Free fallback: pull boosted/trending tokens from DexScreener public API.

    No auth required. Returns mint addresses on Solana only.
    Used when Twitter read is unavailable (401, circuit open, or disabled).
    """
    safe_limit = 5 if isinstance(limit, bool) else max(1, min(int(limit or 5), 20))
    mints: List[str] = []
    try:
        import urllib.request, json as _json
        url = "https://api.dexscreener.com/token-boosts/latest/v1"
        req = urllib.request.Request(url, headers={"User-Agent": "Conway-Agent/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = _json.loads(resp.read(2 * 1024 * 1024).decode())
        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    continue
                if str(item.get("chainId", "")).lower() == "solana":
                    addr = item.get("tokenAddress", "")
                    if addr and _SOLANA_MINT_RE.match(addr):
                        mints.append(addr)
                    if len(mints) >= safe_limit:
                        break
    except Exception as exc:
        log.debug("[alpha_scan] dexscreener fallback failed: %s", exc)
    return mints


def scan_alpha_callers(usernames: Optional[List[str]] = None, limit: int = 5) -> List[str]:
    """Scan for alpha mint addresses from community sources.

    Strategy (in order, fail-closed at every step):
      1. If Twitter read is enabled AND circuit is closed → try Twitter API
      2. If Twitter fails with 401/403 → record failure, may open circuit
      3. Always fall back to DexScreener boosted tokens (free, no auth)

    The circuit breaker prevents 401 spam on every autonomy loop cycle.
    """
    mints: set = set()

    # --- Source 1: Twitter (only if available and circuit is closed) ---
    if _enabled() and not _alpha_circuit_is_open():
        c = _client()
        if c is not None:
            if not usernames:
                usernames = ["solana_daily", "SolanaFloor", "DeFiSquared"]
            try:
                for username in usernames:
                    user = c.get_user(username=username)
                    if not user or not user.data:
                        continue
                    uid = user.data.id
                    tweets = c.get_users_tweets(id=uid, max_results=min(limit, 10))
                    if not tweets or not tweets.data:
                        continue
                    for t in tweets.data:
                        for m in _SOLANA_MINT_RE.findall(t.text):
                            mints.add(m)
                # Success — reset failure count
                autonomy_kv_set(_ALPHA_CB_KEY, "0")
                if mints:
                    log_audit("TWITTER_ALPHA_SCAN", "INFO",
                              f"Found {len(mints)} mints from Twitter alpha callers")
            except Exception as exc:
                err = str(exc)
                if "401" in err or "403" in err or "Unauthorized" in err or "credits" in err.lower():
                    _alpha_record_failure()
                    log.debug("[alpha_scan] Twitter read blocked (%s) — using fallback", err[:80])
                else:
                    log.warning("[alpha_scan] Twitter scan failed: %s", err[:120])

    # --- Source 2: DexScreener boosted (always runs as supplement/fallback) ---
    fallback = _scan_alpha_dexscreener_fallback(limit=limit)
    mints.update(fallback)

    mints_list = list(mints)
    if mints_list:
        log.debug("[alpha_scan] returning %d mint candidates", len(mints_list))
    return mints_list
