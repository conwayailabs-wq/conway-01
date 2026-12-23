"""Read-only, fail-closed verification for Bitcoin Lightning (SAT) receipts.

Under the Block / x402 Foundation specification:
- Asset: SAT (1 SAT = 0.00000001 BTC)
- Network: bitcoin/mainnet
- Settlement Proof: 32-byte cryptographic preimage where sha256(preimage) == payment_hash,
  verified against a persisted, non-expired, settled Lightning invoice covering the order's SAT amount.
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import logging
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

from config import config
from database import get_db

logger = logging.getLogger(__name__)

# A valid Lightning preimage or payment_hash is 32 raw bytes (64 hex characters)
_HEX_64_RE = re.compile(r"^[0-9a-fA-F]{64}$")

# Per-order Lightning receiving safety limits (configurable via env, fail-safe bounds)
LIGHTNING_MIN_SATS = max(1, int(os.getenv("LIGHTNING_MIN_SATS", "10")))
LIGHTNING_MAX_SATS = max(LIGHTNING_MIN_SATS, int(os.getenv("LIGHTNING_MAX_SATS", "500000")))
LIGHTNING_FEE_PCT = max(0.0, float(os.getenv("LIGHTNING_BRIDGE_FEE_PCT", "0.0")))
LIGHTNING_INVOICE_TTL_S = 600.0
LIGHTNING_PROVIDER_NAME = "Coinos LNURL-pay (LUD-16/LUD-21, receiving only, no client keys stored)"


def ensure_lightning_invoices_schema(cursor) -> None:
    """Ensure the lightning_invoices persistence table exists (with single-use consumed_at and LUD-21 metadata)."""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS lightning_invoices (
            payment_hash   TEXT PRIMARY KEY,
            amount_sats    INTEGER NOT NULL,
            settled        INTEGER NOT NULL DEFAULT 0,
            expires_at     REAL NOT NULL,
            created_at     REAL NOT NULL,
            consumed_at    REAL,
            bolt11         TEXT DEFAULT '',
            verify_url     TEXT DEFAULT '',
            order_key_hash TEXT DEFAULT '',
            price_usd      REAL DEFAULT 0.0,
            fee_sats       INTEGER DEFAULT 0,
            btc_usd_rate   REAL DEFAULT 0.0,
            rate_source    TEXT DEFAULT '',
            rate_ts_utc    TEXT DEFAULT '',
            preimage       TEXT DEFAULT '',
            settled_at     REAL,
            provider       TEXT DEFAULT ''
        )
        """
    )
    cols = {
        (row["name"] if hasattr(row, "keys") else row[1])
        for row in cursor.execute("PRAGMA table_info(lightning_invoices)").fetchall()
    }
    additions = [
        ("consumed_at", "REAL"),
        ("bolt11", "TEXT DEFAULT ''"),
        ("verify_url", "TEXT DEFAULT ''"),
        ("order_key_hash", "TEXT DEFAULT ''"),
        ("price_usd", "REAL DEFAULT 0.0"),
        ("fee_sats", "INTEGER DEFAULT 0"),
        ("btc_usd_rate", "REAL DEFAULT 0.0"),
        ("rate_source", "TEXT DEFAULT ''"),
        ("rate_ts_utc", "TEXT DEFAULT ''"),
        ("preimage", "TEXT DEFAULT ''"),
        ("settled_at", "REAL"),
        ("provider", "TEXT DEFAULT ''"),
    ]
    for col_name, col_type in additions:
        if col_name not in cols:
            cursor.execute(f"ALTER TABLE lightning_invoices ADD COLUMN {col_name} {col_type}")


_WBTC_MINT = "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh"
_btc_cache: dict[str, Any] = {"price": 0.0, "fetched_at": 0.0, "source": "config_fallback", "ts_utc": ""}
_BTC_CACHE_TTL_S = 60.0
_lnurl_meta_cache: dict[str, dict[str, Any]] = {}
_LNURL_META_TTL_S = 600.0


def _iso_utc(ts: float | None = None) -> str:
    return datetime.datetime.fromtimestamp(ts if ts is not None else time.time(), tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_btc_usd_quote() -> dict[str, Any]:
    """Return live BTC/USD quote with explicit source and UTC timestamp. Never promises a fixed rate."""
    fallback = float(getattr(config, "BTC_USD_PRICE_APPROX", 95_000.0) or 95_000.0)
    if not math.isfinite(fallback) or fallback <= 0:
        fallback = 95_000.0
    now = time.time()
    cached = float(_btc_cache.get("price") or 0.0)
    if cached > 0 and (now - float(_btc_cache.get("fetched_at") or 0.0)) < _BTC_CACHE_TTL_S:
        return {
            "btc_usd": cached,
            "source": str(_btc_cache.get("source") or "cache"),
            "timestamp_utc": str(_btc_cache.get("ts_utc") or _iso_utc(float(_btc_cache.get("fetched_at") or now))),
            "fixed_rate": False,
        }

    is_test = os.getenv("TEST_ENV", "").strip().lower() == "true"
    if not is_test:
        # 1. Coinbase spot BTC-USD (fast, no API key required)
        try:
            req = urllib.request.Request(
                "https://api.coinbase.com/v2/prices/BTC-USD/spot",
                headers={"User-Agent": "ConwayX402/1.0", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                body = json.loads(resp.read(8192).decode("utf-8"))
            raw = float(((body or {}).get("data") or {}).get("amount") or 0.0)
            if math.isfinite(raw) and 1_000.0 <= raw <= 10_000_000.0:
                ts_utc = _iso_utc(now)
                _btc_cache.update({"price": raw, "fetched_at": now, "source": "coinbase_spot", "ts_utc": ts_utc})
                return {"btc_usd": raw, "source": "coinbase_spot", "timestamp_utc": ts_utc, "fixed_rate": False}
        except Exception as exc:
            logger.debug("Lightning BTC Coinbase spot fallback (%s)", type(exc).__name__)

        # 2. Jupiter WBTC price fallback when SOL_PRICE_LIVE_ENABLED
        if getattr(config, "SOL_PRICE_LIVE_ENABLED", False):
            try:
                from skills.memecoins.tools import fetch_token_price
                data = fetch_token_price(_WBTC_MINT)
                raw = float(data.get("price_usd") or 0.0) if isinstance(data, dict) else 0.0
                if math.isfinite(raw) and 1_000.0 <= raw <= 10_000_000.0:
                    ts_utc = _iso_utc(now)
                    _btc_cache.update({"price": raw, "fetched_at": now, "source": "jupiter_wbtc", "ts_utc": ts_utc})
                    return {"btc_usd": raw, "source": "jupiter_wbtc", "timestamp_utc": ts_utc, "fixed_rate": False}
            except Exception as exc:
                logger.warning("Lightning BTC price fetch fallback (%s)", type(exc).__name__)

    use_price = cached if cached > 0 else fallback
    use_src = str(_btc_cache.get("source") or "config_fallback") if cached > 0 else "config_fallback"
    return {
        "btc_usd": use_price,
        "source": use_src,
        "timestamp_utc": _iso_utc(now),
        "fixed_rate": False,
    }


def _live_btc_usd_price() -> float:
    """Return live BTC/USD when available, else configured fallback."""
    return float(get_btc_usd_quote()["btc_usd"])


def required_sats_for_usd(price_usd: float, *, include_fee: bool = False) -> int:
    """Convert a USD tariff into required satoshis using live BTC/USD (or configured fallback)."""
    if isinstance(price_usd, bool) or not math.isfinite(float(price_usd)) or float(price_usd) <= 0:
        raise ValueError(f"price_usd must be finite and positive, got {price_usd!r}")
    btc_usd = _live_btc_usd_price()
    base_sats = max(1, int(round(float(price_usd) / btc_usd * 1e8)))
    if include_fee and LIGHTNING_FEE_PCT > 0.0:
        fee_sats = int(math.ceil(base_sats * (LIGHTNING_FEE_PCT / 100.0)))
        return base_sats + fee_sats
    return base_sats


def _is_safe_lnurl_host(url: str, expected_domain: str) -> bool:
    """SSRF guard: ensure LNURL callback/verify URLs stay on HTTPS under the Lightning Address domain."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            return False
        host = parsed.hostname.lower().rstrip(".")
        dom = expected_domain.lower().rstrip(".")
        return host == dom or host.endswith("." + dom)
    except Exception:
        return False


def _extract_hash_from_verify_url(verify_url: str) -> str:
    """Extract 64-hex payment_hash from a LUD-21 verify URL path."""
    try:
        path = urllib.parse.urlparse(verify_url).path.rstrip("/")
        last = path.rsplit("/", 1)[-1].strip().lower()
        if _HEX_64_RE.match(last):
            return last
    except Exception as exc:
        logger.debug("Failed to extract payment_hash from verify_url: %s", exc)
    return ""


def lookup_cached_lightning_invoice(
    order_key_hash: str,
    price_usd: float,
    *,
    memo: str = "",
) -> Optional[dict[str, Any]]:
    """Fast SQLite-only lookup (<1ms) of an active unconsumed BOLT11 invoice for order_key_hash."""
    clean_key_hash = str(order_key_hash or "").strip()
    if not clean_key_hash:
        return None
    ln_addr = str(getattr(config, "LIGHTNING_ADDRESS", "") or "").strip()
    now = time.time()
    try:
        with get_db() as conn:
            cur = conn.cursor()
            ensure_lightning_invoices_schema(cur)
            row = cur.execute(
                """
                SELECT payment_hash, amount_sats, expires_at, bolt11, verify_url,
                       fee_sats, btc_usd_rate, rate_source, rate_ts_utc, provider
                FROM lightning_invoices
                WHERE order_key_hash = ?
                  AND consumed_at IS NULL
                  AND expires_at > ?
                  AND ABS(price_usd - ?) < 0.0001
                  AND bolt11 != ''
                ORDER BY created_at DESC LIMIT 1
                """,
                (clean_key_hash, now + 30.0, float(price_usd)),
            ).fetchone()
            if row:
                return {
                    "payment_hash": str(row[0]),
                    "amount_sats": int(row[1]),
                    "expires_at": float(row[2]),
                    "expires_at_utc": _iso_utc(float(row[2])),
                    "bolt11": str(row[3]),
                    "verify_url": str(row[4]),
                    "fee_sats": int(row[5] or 0),
                    "fee_pct": LIGHTNING_FEE_PCT,
                    "btc_usd_rate": float(row[6] or 0.0),
                    "rate_source": str(row[7] or ""),
                    "rate_timestamp_utc": str(row[8] or ""),
                    "fixed_rate": False,
                    "provider": str(row[9] or LIGHTNING_PROVIDER_NAME),
                    "lightning_address": ln_addr,
                    "memo": memo[:200],
                }
    except Exception as exc:
        logger.debug("Lightning cache lookup skipped: %s", exc)
    return None


_PREWARM_TARGET_POOL_SIZE = 24
_PREWARM_MIN_REMAINING_TTL_S = 300.0  # >= 5 min remaining before expiry
_PREWARM_MAX_RATE_DRIFT_PCT = 3.0
_prewarm_lock = threading.Lock()
_prewarm_running = False
_prewarm_keeper_started = False


_prewarm_backoff_until = 0.0
_prewarm_fail_streak = 0


def count_prewarmed_lightning_invoices(price_usd: float = 0.05) -> int:
    """Count fresh unassigned BOLT11 invoices available in the pre-warmed SQLite pool."""
    now = time.time()
    try:
        with get_db() as conn:
            cur = conn.cursor()
            ensure_lightning_invoices_schema(cur)
            row = cur.execute(
                """
                SELECT COUNT(*)
                FROM lightning_invoices
                WHERE order_key_hash = ''
                  AND settled = 0
                  AND consumed_at IS NULL
                  AND ABS(price_usd - ?) < 0.0001
                  AND expires_at > ?
                  AND bolt11 != ''
                """,
                (float(price_usd), now + _PREWARM_MIN_REMAINING_TTL_S),
            ).fetchone()
            return int(row[0] or 0) if row else 0
    except Exception as exc:
        logger.debug("Prewarm count skipped: %s", exc)
        return 0


def trigger_prewarm_refill(price_usd: float = 0.05, target_size: int = _PREWARM_TARGET_POOL_SIZE) -> bool:
    """Non-blocking background refill of fresh Coinos BOLT11 invoices so external quotes finish <1s."""
    global _prewarm_running
    if time.time() < _prewarm_backoff_until:
        return False
    if os.getenv("TEST_ENV", "").strip().lower() == "true":
        return False
    ln_addr = str(getattr(config, "LIGHTNING_ADDRESS", "") or "").strip()
    if "@" not in ln_addr:
        return False
    with _prewarm_lock:
        if _prewarm_running:
            return False
        current = count_prewarmed_lightning_invoices(price_usd)
        needed = max(0, int(target_size) - current)
        if needed <= 0:
            return False
        _prewarm_running = True

    def _worker() -> None:
        global _prewarm_running, _prewarm_backoff_until, _prewarm_fail_streak
        import concurrent.futures

        try:
            # Prune stale/expired unassigned rows first
            now = time.time()
            try:
                with get_db() as conn:
                    cur = conn.cursor()
                    ensure_lightning_invoices_schema(cur)
                    cur.execute(
                        "DELETE FROM lightning_invoices WHERE order_key_hash = '' AND settled = 0 AND expires_at < ?",
                        (now + 60.0,),
                    )
                    conn.commit()
            except Exception as exc:
                logger.debug("Prewarm prune skipped: %s", exc)

            # Warm LNURLp metadata + BTC/USD spot quote once before fanning out
            try:
                get_btc_usd_quote()
            except Exception as exc:
                logger.debug("Prewarm BTC quote failed: %s", exc)

            missing = max(0, int(target_size) - count_prewarmed_lightning_invoices(price_usd))
            if missing <= 0:
                return
            batch = min(missing, 10)
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                futs = [
                    pool.submit(
                        issue_lightning_invoice,
                        float(price_usd),
                        memo="",
                        order_key_hash="",
                        ttl_seconds=LIGHTNING_INVOICE_TTL_S,
                        timeout_sec=12.0,
                    )
                    for _ in range(batch)
                ]
                ok_count = 0
                for f in futs:
                    try:
                        if f.result(timeout=15.0):
                            ok_count += 1
                    except Exception as exc:
                        logger.debug("Prewarm invoice worker failed: %s", exc)
                if ok_count < batch:
                    _prewarm_fail_streak += 1
                    delay = min(60 * 2 ** min(_prewarm_fail_streak - 1, 6), 3600)
                    _prewarm_backoff_until = time.time() + delay
                    logger.warning("Lightning prewarm backing off %ds", delay)
                else:
                    _prewarm_fail_streak = 0
                logger.info("Lightning BOLT11 prewarm batch finished: +%d/%d invoices (pool=%d)", ok_count, batch, count_prewarmed_lightning_invoices(price_usd))
        finally:
            with _prewarm_lock:
                _prewarm_running = False
            # If still below target, schedule one follow-up wave
            if count_prewarmed_lightning_invoices(price_usd) < int(target_size) - 4:
                try:
                    t2 = threading.Timer(1.0, trigger_prewarm_refill, args=(price_usd, target_size))
                    t2.daemon = True
                    t2.start()
                except Exception as exc:
                    logger.debug("Prewarm follow-up timer skipped: %s", exc)

    th = threading.Thread(target=_worker, name="lightning-bolt11-prewarm", daemon=True)
    th.start()
    _ensure_prewarm_keeper(price_usd, target_size)
    return True


def _ensure_prewarm_keeper(price_usd: float = 0.05, target_size: int = _PREWARM_TARGET_POOL_SIZE) -> None:
    """Periodic 45s daemon keeper so expired unassigned invoices are always replaced before traffic arrives."""
    global _prewarm_keeper_started
    if os.getenv("TEST_ENV", "").strip().lower() == "true":
        return
    with _prewarm_lock:
        if _prewarm_keeper_started:
            return
        _prewarm_keeper_started = True

    def _keeper() -> None:
        while True:
            time.sleep(45.0)
            try:
                if count_prewarmed_lightning_invoices(price_usd) < int(target_size) - 4:
                    trigger_prewarm_refill(price_usd, target_size)
            except Exception as exc:
                logger.debug("Prewarm keeper tick skipped: %s", exc)

    kt = threading.Thread(target=_keeper, name="lightning-bolt11-keeper", daemon=True)
    kt.start()


def claim_prewarmed_lightning_invoice(
    order_key_hash: str,
    price_usd: float,
    *,
    memo: str = "",
) -> Optional[dict[str, Any]]:
    """Atomically bind a fresh pre-warmed BOLT11 invoice to order_key_hash in <2ms (SQLite only)."""
    clean_key_hash = str(order_key_hash or "").strip()
    if not clean_key_hash:
        return None

    # 1. Idempotency: return already-bound active invoice if one exists
    existing = lookup_cached_lightning_invoice(clean_key_hash, price_usd, memo=memo)
    if existing:
        return existing

    ln_addr = str(getattr(config, "LIGHTNING_ADDRESS", "") or "").strip()
    now = time.time()
    quote = get_btc_usd_quote()
    cur_btc = float(quote["btc_usd"])

    claimed = None
    try:
        with get_db() as conn:
            cur = conn.cursor()
            ensure_lightning_invoices_schema(cur)
            conn.execute("BEGIN IMMEDIATE")
            row = cur.execute(
                """
                SELECT payment_hash, amount_sats, expires_at, bolt11, verify_url,
                       fee_sats, btc_usd_rate, rate_source, rate_ts_utc, provider
                FROM lightning_invoices
                WHERE order_key_hash = ''
                  AND settled = 0
                  AND consumed_at IS NULL
                  AND ABS(price_usd - ?) < 0.0001
                  AND expires_at > ?
                  AND bolt11 != ''
                ORDER BY expires_at DESC
                LIMIT 1
                """,
                (float(price_usd), now + _PREWARM_MIN_REMAINING_TTL_S),
            ).fetchone()
            if row:
                stored_btc = float(row[6] or cur_btc)
                drift_pct = abs(cur_btc - stored_btc) / max(cur_btc, 1.0) * 100.0
                if drift_pct <= _PREWARM_MAX_RATE_DRIFT_PCT:
                    ph = str(row[0])
                    cur.execute(
                        "UPDATE lightning_invoices SET order_key_hash = ? WHERE payment_hash = ? AND order_key_hash = ''",
                        (clean_key_hash, ph),
                    )
                    if cur.rowcount == 1:
                        conn.commit()
                        claimed = {
                            "payment_hash": ph,
                            "amount_sats": int(row[1]),
                            "expires_at": float(row[2]),
                            "expires_at_utc": _iso_utc(float(row[2])),
                            "bolt11": str(row[3]),
                            "verify_url": str(row[4]),
                            "fee_sats": int(row[5] or 0),
                            "fee_pct": LIGHTNING_FEE_PCT,
                            "btc_usd_rate": stored_btc,
                            "rate_source": str(row[7] or quote["source"]),
                            "rate_timestamp_utc": str(row[8] or quote["timestamp_utc"]),
                            "fixed_rate": False,
                            "provider": str(row[9] or LIGHTNING_PROVIDER_NAME),
                            "lightning_address": ln_addr,
                            "memo": memo[:200],
                        }
                    else:
                        conn.rollback()
                else:
                    # Rate drifted >3% — discard stale unassigned invoice
                    cur.execute("DELETE FROM lightning_invoices WHERE payment_hash = ? AND order_key_hash = ''", (str(row[0]),))
                    conn.commit()
            else:
                conn.rollback()
    except Exception as exc:
        logger.debug("Prewarm claim skipped: %s", exc)

    # Always keep the pool topped up asynchronously after a claim or miss
    if abs(float(price_usd) - 0.05) < 0.0001:
        trigger_prewarm_refill(0.05)
    return claimed


def issue_lightning_invoice(
    price_usd: float,
    *,
    memo: str = "",
    order_key_hash: str = "",
    ttl_seconds: float = LIGHTNING_INVOICE_TTL_S,
    timeout_sec: float = 10.0,
) -> Optional[dict[str, Any]]:
    """Dynamically issue a real BOLT11 invoice via LNURL-pay (LUD-16/LUD-21) and persist it in SQLite.

    Idempotent per (order_key_hash, price_usd) while an unconsumed, non-expired invoice exists.
    Never stores any client private keys. Enforces per-order [LIGHTNING_MIN_SATS, LIGHTNING_MAX_SATS].
    """
    ln_addr = str(getattr(config, "LIGHTNING_ADDRESS", "") or "").strip()
    if "@" not in ln_addr:
        return None
    user, domain = ln_addr.split("@", 1)
    user, domain = user.strip(), domain.strip().lower()
    if not user or not domain:
        return None

    quote = get_btc_usd_quote()
    btc_usd = float(quote["btc_usd"])
    base_sats = max(1, int(round(float(price_usd) / btc_usd * 1e8)))
    fee_sats = int(math.ceil(base_sats * (LIGHTNING_FEE_PCT / 100.0))) if LIGHTNING_FEE_PCT > 0.0 else 0
    total_sats = base_sats + fee_sats
    if total_sats < LIGHTNING_MIN_SATS or total_sats > LIGHTNING_MAX_SATS:
        logger.warning(
            "Lightning invoice refused: total_sats=%d outside [%d, %d]",
            total_sats, LIGHTNING_MIN_SATS, LIGHTNING_MAX_SATS,
        )
        return None

    now = time.time()
    clean_key_hash = str(order_key_hash or "").strip()
    if clean_key_hash:
        try:
            with get_db() as conn:
                cur = conn.cursor()
                ensure_lightning_invoices_schema(cur)
                row = cur.execute(
                    """
                    SELECT payment_hash, amount_sats, expires_at, bolt11, verify_url,
                           fee_sats, btc_usd_rate, rate_source, rate_ts_utc, provider
                    FROM lightning_invoices
                    WHERE order_key_hash = ?
                      AND consumed_at IS NULL
                      AND expires_at > ?
                      AND ABS(price_usd - ?) < 0.0001
                      AND bolt11 != ''
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (clean_key_hash, now + 30.0, float(price_usd)),
                ).fetchone()
                if row:
                    return {
                        "payment_hash": str(row[0]),
                        "amount_sats": int(row[1]),
                        "expires_at": float(row[2]),
                        "expires_at_utc": _iso_utc(float(row[2])),
                        "bolt11": str(row[3]),
                        "verify_url": str(row[4]),
                        "fee_sats": int(row[5] or 0),
                        "fee_pct": LIGHTNING_FEE_PCT,
                        "btc_usd_rate": float(row[6] or btc_usd),
                        "rate_source": str(row[7] or quote["source"]),
                        "rate_timestamp_utc": str(row[8] or quote["timestamp_utc"]),
                        "fixed_rate": False,
                        "provider": str(row[9] or LIGHTNING_PROVIDER_NAME),
                        "lightning_address": ln_addr,
                        "memo": memo[:200],
                    }
        except Exception as exc:
            logger.debug("Lightning idempotent lookup skipped: %s", exc)

    try:
        cache_key = f"{user}@{domain}"
        cached_meta = _lnurl_meta_cache.get(cache_key)
        if cached_meta and (now - float(cached_meta.get("_fetched_at") or 0.0)) < _LNURL_META_TTL_S:
            meta = cached_meta["meta"]
        else:
            meta_url = f"https://{domain}/.well-known/lnurlp/{urllib.parse.quote(user)}"
            req1 = urllib.request.Request(meta_url, headers={"User-Agent": "ConwayX402/1.0", "Accept": "application/json"})
            with urllib.request.urlopen(req1, timeout=min(5.0, float(timeout_sec))) as r1:
                meta = json.loads(r1.read(32768).decode("utf-8"))
            if isinstance(meta, dict) and meta.get("callback"):
                _lnurl_meta_cache[cache_key] = {"meta": meta, "_fetched_at": now}
        callback = str((meta or {}).get("callback") or "").strip()
        if not callback or not _is_safe_lnurl_host(callback, domain):
            logger.warning("Lightning LNURL-pay callback rejected by host policy: %s", callback)
            return None

        msats = total_sats * 1000
        min_msats = int(meta.get("minSendable") or 1000)
        max_msats = int(meta.get("maxSendable") or (LIGHTNING_MAX_SATS * 1000))
        if msats < min_msats or msats > max_msats:
            logger.warning("Lightning amount %d msats outside provider [%d, %d]", msats, min_msats, max_msats)
            return None

        params: dict[str, str] = {"amount": str(msats)}
        comment_allowed = int(meta.get("commentAllowed") or 0)
        clean_memo = str(memo or "").strip()
        if comment_allowed > 0 and clean_memo:
            params["comment"] = clean_memo[:comment_allowed]

        sep = "&" if "?" in callback else "?"
        cb_url = f"{callback}{sep}{urllib.parse.urlencode(params)}"
        req2 = urllib.request.Request(cb_url, headers={"User-Agent": "ConwayX402/1.0", "Accept": "application/json"})
        with urllib.request.urlopen(req2, timeout=float(timeout_sec)) as r2:
            inv_data = json.loads(r2.read(32768).decode("utf-8"))

        bolt11 = str((inv_data or {}).get("pr") or "").strip()
        verify_url = str((inv_data or {}).get("verify") or "").strip()
        if not bolt11.lower().startswith("lnbc"):
            logger.warning("Lightning provider returned invalid BOLT11 invoice")
            return None
        if verify_url and not _is_safe_lnurl_host(verify_url, domain):
            logger.warning("Lightning verify_url rejected by host policy: %s", verify_url)
            verify_url = ""

        payment_hash = _extract_hash_from_verify_url(verify_url)
        if not payment_hash:
            logger.warning("Lightning provider did not expose verifiable payment_hash")
            return None

        expires_at = now + float(ttl_seconds)
        with get_db() as conn:
            cur = conn.cursor()
            ensure_lightning_invoices_schema(cur)
            cur.execute(
                """
                INSERT INTO lightning_invoices (
                    payment_hash, amount_sats, settled, expires_at, created_at, consumed_at,
                    bolt11, verify_url, order_key_hash, price_usd, fee_sats,
                    btc_usd_rate, rate_source, rate_ts_utc, provider
                ) VALUES (?, ?, 0, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(payment_hash) DO NOTHING
                """,
                (
                    payment_hash,
                    total_sats,
                    expires_at,
                    now,
                    bolt11,
                    verify_url,
                    clean_key_hash,
                    float(price_usd),
                    fee_sats,
                    btc_usd,
                    str(quote["source"]),
                    str(quote["timestamp_utc"]),
                    LIGHTNING_PROVIDER_NAME,
                ),
            )
            conn.commit()

        return {
            "payment_hash": payment_hash,
            "amount_sats": total_sats,
            "expires_at": expires_at,
            "expires_at_utc": _iso_utc(expires_at),
            "bolt11": bolt11,
            "verify_url": verify_url,
            "fee_sats": fee_sats,
            "fee_pct": LIGHTNING_FEE_PCT,
            "btc_usd_rate": btc_usd,
            "rate_source": str(quote["source"]),
            "rate_timestamp_utc": str(quote["timestamp_utc"]),
            "fixed_rate": False,
            "provider": LIGHTNING_PROVIDER_NAME,
            "lightning_address": ln_addr,
            "memo": clean_memo[:200],
        }
    except Exception as exc:
        logger.warning("Lightning invoice issuance failed: %s", exc)
        return None


def _poll_lud21_verify(verify_url: str, expected_payment_hash: str) -> Optional[str]:
    """Query LUD-21 verify_url and return verified 64-hex preimage when settled, else None."""
    if not verify_url:
        return None
    ln_addr = str(getattr(config, "LIGHTNING_ADDRESS", "") or "").strip()
    domain = ln_addr.split("@", 1)[1].strip().lower() if "@" in ln_addr else ""
    if domain and not _is_safe_lnurl_host(verify_url, domain):
        return None
    try:
        req = urllib.request.Request(verify_url, headers={"User-Agent": "ConwayX402/1.0", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            data = json.loads(resp.read(16384).decode("utf-8"))
        if not isinstance(data, dict) or not data.get("settled"):
            return None
        preimage = str(data.get("preimage") or "").strip().lower()
        if preimage and verify_lightning_preimage(preimage, expected_payment_hash):
            return preimage
        return None
    except Exception as exc:
        logger.warning("Lightning LUD-21 verify check failed: %s", exc)
        return None


def get_public_lightning_ledger(limit: int = 50) -> dict[str, Any]:
    """Public privacy-safe ledger of settled Lightning x402 payments (no PII, no preimages, no order keys)."""
    rows_out: list[dict[str, Any]] = []
    total_sats = 0
    try:
        with get_db() as conn:
            cur = conn.cursor()
            ensure_lightning_invoices_schema(cur)
            rows = cur.execute(
                """
                SELECT payment_hash, amount_sats, fee_sats, settled_at, created_at, provider
                FROM lightning_invoices
                WHERE settled = 1 AND consumed_at IS NOT NULL
                ORDER BY COALESCE(settled_at, consumed_at, created_at) DESC
                LIMIT ?
                """,
                (max(1, min(int(limit), 200)),),
            ).fetchall()
            for r in rows:
                sats = int(r[1] or 0)
                total_sats += sats
                ts_val = float(r[3] or r[4] or 0.0)
                rows_out.append(
                    {
                        "payment_hash": str(r[0]),
                        "amount_sats": sats,
                        "fee_sats": int(r[2] or 0),
                        "settled_at_utc": _iso_utc(ts_val) if ts_val > 0 else None,
                        "provider": str(r[5] or LIGHTNING_PROVIDER_NAME),
                    }
                )
    except Exception as exc:
        logger.debug("Lightning ledger read failed: %s", exc)
    return {
        "ok": True,
        "verified_payments_count": len(rows_out),
        "total_settled_sats": total_sats,
        "payments": rows_out,
    }


def get_lightning_status_summary() -> dict[str, Any]:
    """Read-only status summary for /api/x402/lightning/status and /api/facts."""
    ln_addr = str(getattr(config, "LIGHTNING_ADDRESS", "") or "").strip()
    configured = "@" in ln_addr
    quote = get_btc_usd_quote()
    ledger = get_public_lightning_ledger(limit=100)
    verified_cnt = int(ledger.get("verified_payments_count") or 0)
    return {
        "configured": configured,
        "status": "BRIDGE_RECEIVING" if configured else "NOT_ACTIVE",
        "provider": LIGHTNING_PROVIDER_NAME if configured else None,
        "lightning_address": ln_addr if configured else None,
        "min_sats": LIGHTNING_MIN_SATS,
        "max_sats": LIGHTNING_MAX_SATS,
        "fee_pct": LIGHTNING_FEE_PCT,
        "invoice_expiry_seconds": int(LIGHTNING_INVOICE_TTL_S),
        "settlement_time": "instant (<5s after LN payment)",
        "btc_usd_rate": quote["btc_usd"],
        "rate_source": quote["source"],
        "rate_timestamp_utc": quote["timestamp_utc"],
        "fixed_rate": False,
        "verified_payments_count": verified_cnt,
        "total_settled_sats": int(ledger.get("total_settled_sats") or 0),
        "proof_endpoint": "https://conwayagent.net/api/x402/lightning/ledger",
        "status_endpoint": "https://conwayagent.net/api/x402/lightning/status",
    }


def register_lightning_invoice(
    payment_hash: str,
    amount_sats: int,
    *,
    settled: bool = True,
    ttl_seconds: float = 600.0,
) -> dict[str, Any]:
    """Persist or update a Lightning invoice record for fail-closed verification."""
    clean_hash = str(payment_hash or "").strip().lower()
    if not _HEX_64_RE.match(clean_hash):
        raise ValueError("payment_hash must be 64 hex characters")
    if isinstance(amount_sats, bool):
        raise ValueError("amount_sats must be an integer")
    sats = int(amount_sats)
    if sats <= 0:
        raise ValueError("amount_sats must be > 0")
    ttl = float(ttl_seconds)
    if not math.isfinite(ttl) or ttl <= 0:
        raise ValueError("ttl_seconds must be finite and > 0")
    now = time.time()
    expires_at = now + ttl
    with get_db() as conn:
        cur = conn.cursor()
        ensure_lightning_invoices_schema(cur)
        cur.execute(
            """
            INSERT INTO lightning_invoices
                (payment_hash, amount_sats, settled, expires_at, created_at, consumed_at)
            VALUES (?, ?, ?, ?, ?, NULL)
            ON CONFLICT(payment_hash) DO UPDATE SET
                amount_sats = excluded.amount_sats,
                settled = excluded.settled,
                expires_at = excluded.expires_at
            WHERE lightning_invoices.consumed_at IS NULL
            """,
            (clean_hash, sats, 1 if settled else 0, expires_at, now),
        )
        conn.commit()
    return {
        "payment_hash": clean_hash,
        "amount_sats": sats,
        "settled": bool(settled),
        "expires_at": expires_at,
    }


def is_valid_preimage_hex(preimage: str) -> bool:
    """Validate that a string is a non-trivial 64-hex character (32-byte) Lightning preimage."""
    if not isinstance(preimage, str):
        return False
    clean = preimage.strip().lower()
    if not _HEX_64_RE.match(clean):
        return False
    # Reject trivial uniform byte patterns (e.g. 00..00 or ff..ff)
    if len(set(clean)) < 2:
        return False
    return True


def verify_lightning_preimage(preimage: str, expected_payment_hash: Optional[str] = None) -> bool:
    """Constant-time cryptographic verification that SHA256(preimage) == expected_payment_hash.

    SEC-01: Strictly fail-closed when expected_payment_hash is None or invalid.
    """
    try:
        if expected_payment_hash is None:
            return False
        if not isinstance(preimage, str) or not isinstance(expected_payment_hash, str):
            return False
        clean_preimage = preimage.strip()
        clean_hash = expected_payment_hash.strip().lower()
        if not is_valid_preimage_hex(clean_preimage) or not _HEX_64_RE.match(clean_hash):
            return False
        computed = hashlib.sha256(bytes.fromhex(clean_preimage)).hexdigest().lower()
        return hmac.compare_digest(computed, clean_hash)
    except Exception:
        return False


def _verify_persisted_invoice(
    payment_hash: str,
    required_sats: int,
    *,
    consume: bool = True,
) -> bool:
    """Verify payment_hash is settled, non-expired, unconsumed, >= required_sats, and optionally consume atomically."""
    try:
        clean_hash = payment_hash.strip().lower()
        now = time.time()
        with get_db() as conn:
            cur = conn.cursor()
            ensure_lightning_invoices_schema(cur)
            if consume:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                cur.execute(
                    """
                    UPDATE lightning_invoices
                    SET consumed_at = ?
                    WHERE payment_hash = ?
                      AND settled = 1
                      AND expires_at >= ?
                      AND amount_sats >= ?
                      AND consumed_at IS NULL
                    """,
                    (now, clean_hash, now, int(required_sats)),
                )
                ok = cur.rowcount == 1
                conn.commit()
                return ok
            row = cur.execute(
                """
                SELECT 1 FROM lightning_invoices
                WHERE payment_hash = ?
                  AND settled = 1
                  AND expires_at >= ?
                  AND amount_sats >= ?
                  AND consumed_at IS NULL
                """,
                (clean_hash, now, int(required_sats)),
            ).fetchone()
            return row is not None
    except Exception:
        return False


def verify_lightning_receipt(
    proof: Any,
    price_usd: float,
    *,
    consume: bool = True,
    order_key_hash: str = "",
) -> bool:
    """Verify a Lightning settlement proof provided in the x402 payment header.

    Supports two proof modes (both fail-closed, anti-replay, and single-use atomic):
      1. Preimage mode (`X-Payment: <64-hex preimage>` or dict with `preimage`):
         verifies SHA256(preimage) == payment_hash against a persisted, non-expired,
         unconsumed invoice with amount_sats >= required_sats_for_usd(price_usd).
         If the invoice was issued dynamically (settled=0) and preimage hashes to its
         payment_hash, the valid HTLC preimage itself cryptographically proves settlement.
      2. Payment-hash mode (`X-Payment: <64-hex payment_hash>`):
         looks up the persisted invoice by payment_hash, checks order_key_hash binding
         (when present), polls its LUD-21 `verify_url` to confirm `settled=true` +
         cryptographically valid `preimage` (`SHA256(preimage) == payment_hash`),
         then marks settled and consumes atomically.
    """
    try:
        price_val = float(price_usd)
    except (TypeError, ValueError):
        return False

    if not math.isfinite(price_val) or price_val <= 0:
        return False

    req_sats = required_sats_for_usd(price_val, include_fee=True)
    clean_key_hash = str(order_key_hash or "").strip()

    raw_token = ""
    provided_hash: Optional[str] = None
    if isinstance(proof, dict):
        raw_token = str(proof.get("preimage") or proof.get("secret") or "").strip()
        rh = str(proof.get("payment_hash") or proof.get("hash") or "").strip()
        provided_hash = rh.lower() if rh else None
    elif isinstance(proof, str):
        raw_token = proof.strip()
    else:
        return False

    # Case A: payment_hash lookup (re-POST with X-Payment: <payment_hash>)
    if raw_token and _HEX_64_RE.match(raw_token) and provided_hash is None:
        candidate_hash = raw_token.lower()
        now = time.time()
        try:
            with get_db() as conn:
                cur = conn.cursor()
                ensure_lightning_invoices_schema(cur)
                inv = cur.execute(
                    """
                    SELECT payment_hash, amount_sats, settled, expires_at, consumed_at, verify_url, order_key_hash
                    FROM lightning_invoices
                    WHERE payment_hash = ?
                    """,
                    (candidate_hash,),
                ).fetchone()
        except Exception:
            inv = None

        if inv is not None:
            inv_sats = int(inv[1] or 0)
            inv_settled = int(inv[2] or 0)
            inv_exp = float(inv[3] or 0.0)
            inv_consumed = inv[4]
            inv_verify_url = str(inv[5] or "").strip()
            inv_key_hash = str(inv[6] or "").strip()

            if inv_consumed is not None or inv_exp < now or inv_sats < req_sats:
                return False
            if inv_key_hash and clean_key_hash and not hmac.compare_digest(inv_key_hash, clean_key_hash):
                return False

            if inv_settled == 0 and inv_verify_url:
                preimage_from_lud21 = _poll_lud21_verify(inv_verify_url, candidate_hash)
                if not preimage_from_lud21:
                    return False
                with get_db() as conn:
                    cur = conn.cursor()
                    ensure_lightning_invoices_schema(cur)
                    cur.execute(
                        """
                        UPDATE lightning_invoices
                        SET settled = 1, preimage = ?, settled_at = ?
                        WHERE payment_hash = ? AND consumed_at IS NULL
                        """,
                        (preimage_from_lud21, time.time(), candidate_hash),
                    )
                    conn.commit()
            elif inv_settled == 0:
                return False

            return _verify_persisted_invoice(candidate_hash, req_sats, consume=consume)

    # Case B: cryptographic preimage proof (SHA256(preimage) == payment_hash)
    if not is_valid_preimage_hex(raw_token):
        return False

    computed_hash = hashlib.sha256(bytes.fromhex(raw_token)).hexdigest().lower()
    expected_hash = provided_hash if provided_hash is not None else computed_hash

    if not verify_lightning_preimage(raw_token, expected_hash):
        return False

    # Check order_key_hash binding and settle dynamic invoice if preimage cryptographically matches
    try:
        now = time.time()
        with get_db() as conn:
            cur = conn.cursor()
            ensure_lightning_invoices_schema(cur)
            inv = cur.execute(
                "SELECT settled, expires_at, consumed_at, order_key_hash, verify_url FROM lightning_invoices WHERE payment_hash = ?",
                (expected_hash,),
            ).fetchone()
            if not inv:
                return False
            inv_settled, inv_exp, inv_consumed, inv_key_hash, inv_verify_url = inv
            if inv_consumed is not None or float(inv_exp or 0.0) < now:
                return False
            if inv_key_hash and clean_key_hash and not hmac.compare_digest(str(inv_key_hash), clean_key_hash):
                return False
            if int(inv_settled or 0) == 0 and str(inv_verify_url or "").strip():
                cur.execute(
                    """
                    UPDATE lightning_invoices
                    SET settled = 1, preimage = ?, settled_at = ?
                    WHERE payment_hash = ? AND consumed_at IS NULL
                    """,
                    (raw_token.lower(), now, expected_hash),
                )
                conn.commit()
    except Exception:
        return False

    return _verify_persisted_invoice(expected_hash, req_sats, consume=consume)
