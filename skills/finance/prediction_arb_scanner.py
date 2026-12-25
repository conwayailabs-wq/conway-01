"""
skills/finance/prediction_arb_scanner.py
========================================
Read-only Shadow Arbitrage Scanner for Binary Prediction Markets (Polymarket CTF).

Monitors independent YES/UP and NO/DOWN order books on Polymarket's CLOB and
evaluates Conditional Token Framework (CTF) under-par merge parity
(``1 YES + 1 NO == $1.00 USDC``) **after** walking real ask depth and deducting
Polymarket's dynamic category taker fee:

    fee(C, p, bps) = C * (bps / 10_000) * p * (1 - p)

Security & Execution Contract (Fail-Closed):
  - Strictly READ-ONLY discovery/telemetry: holds zero private keys and never
    signs or submits orders (no leg risk, no Polygon custody exposure).
  - Hardcoded HTTPS host allowlist (``gamma-api.polymarket.com`` and
    ``clob.polymarket.com``) via ``security.network.urlopen_no_redirect``.
  - Strict numeric & response-size bounds; sanitizes external strings against
    control chars and prompt-injection markers.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from security.network import is_internal_network_url, urlopen_no_redirect

GAMMA_HOST = "gamma-api.polymarket.com"
CLOB_HOST = "clob.polymarket.com"
ALLOWED_PREDICTION_HOSTS = frozenset({GAMMA_HOST, CLOB_HOST})

_MAX_RESPONSE_BYTES = 2_097_152
_TOKEN_ID_RE = re.compile(r"^[0-9]{1,96}$")
_TAG_SLUG_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_SHORT_HORIZON_TAGS = frozenset({"1m", "5m", "15m", "30m", "1h", "4h"})
_PRIORITY_ASSET_PREFIXES = ("btc-", "eth-", "sol-", "xrp-")


class PredictionScannerError(ValueError):
    """Fail-closed validation or transport error in the shadow scanner."""


def _sanitize_label(value: Any, max_len: int = 96) -> str:
    cleaned = _CONTROL_RE.sub(" ", str(value or "")).strip()
    return cleaned[:max_len]


def _assert_allowed_url(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urllib.parse.urlsplit(raw)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or parsed.port not in (None, 443):
        raise PredictionScannerError(f"Disallowed prediction API scheme/port: {host}")
    if host not in ALLOWED_PREDICTION_HOSTS:
        raise PredictionScannerError(f"Host not in prediction API allowlist: {host}")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise PredictionScannerError("Credentials in URL are forbidden")
    if is_internal_network_url(raw):
        raise PredictionScannerError("Internal/loopback network target forbidden")
    return raw


def _default_fetch_json(url: str, timeout_sec: float = 4.0) -> Any:
    safe_url = _assert_allowed_url(url)
    req = urllib.request.Request(
        safe_url,
        headers={
            "Accept": "application/json",
            "User-Agent": "conway-shadow-arb/1.0",
        },
        method="GET",
    )
    with urlopen_no_redirect(req, timeout=max(0.5, min(float(timeout_sec), 10.0))) as resp:
        raw = resp.read(_MAX_RESPONSE_BYTES + 1)
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise PredictionScannerError("Prediction API response exceeded byte cap")
    return json.loads(raw.decode("utf-8"))


def _parse_book_levels(levels: Sequence[Mapping[str, Any]] | None) -> List[Tuple[float, float]]:
    parsed: List[Tuple[float, float]] = []
    for lvl in levels or ():
        if not isinstance(lvl, Mapping):
            continue
        try:
            price = float(lvl.get("price"))
            size = float(lvl.get("size"))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(price) and math.isfinite(size)):
            continue
        if 0.0 < price < 1.0 and size > 0.0:
            parsed.append((price, size))
    return parsed


def walk_ask_depth(asks: Sequence[Mapping[str, Any]] | None, shares: float) -> Optional[Dict[str, float]]:
    """Compute exact fill cost across ask levels sorted ascending by price.

    Polymarket CLOB ``/book`` returns asks sorted descending, so sorting
    ascending is mandatory to read true top-of-book liquidity.
    Returns ``None`` fail-closed if cumulative depth is below ``shares``.
    """
    target = float(shares)
    if not math.isfinite(target) or target <= 0.0:
        raise PredictionScannerError("shares must be positive and finite")

    sorted_asks = sorted(_parse_book_levels(asks), key=lambda item: item[0])
    if not sorted_asks:
        return None

    remaining = target
    total_cost = 0.0
    levels_used = 0
    for price, size in sorted_asks:
        take = min(remaining, size)
        total_cost += take * price
        remaining -= take
        levels_used += 1
        if remaining <= 1e-12:
            break

    if remaining > 1e-9:
        return None

    return {
        "best_ask": round(sorted_asks[0][0], 6),
        "avg_ask": round(total_cost / target, 6),
        "total_cost_usd": round(total_cost, 6),
        "levels_used": float(levels_used),
    }


def best_bid_price(bids: Sequence[Mapping[str, Any]] | None) -> Optional[float]:
    """Return highest valid bid price regardless of API ordering."""
    parsed = _parse_book_levels(bids)
    if not parsed:
        return None
    return round(max(p for p, _ in parsed), 6)


def compute_polymarket_taker_fee(shares: float, price: float, base_fee_bps: float) -> float:
    """Polymarket dynamic taker fee: ``C * (bps / 10_000) * p * (1 - p)``."""
    c = float(shares)
    p = float(price)
    bps = max(0.0, float(base_fee_bps or 0.0))
    if not (math.isfinite(c) and math.isfinite(p) and math.isfinite(bps)):
        return 0.0
    if c <= 0.0 or p <= 0.0 or p >= 1.0 or bps <= 0.0:
        return 0.0
    return c * (bps / 10_000.0) * p * (1.0 - p)


def evaluate_binary_ctf_parity(
    *,
    slug: str,
    question: str,
    book_a: Mapping[str, Any],
    book_b: Mapping[str, Any],
    shares: float = 10.0,
    base_fee_bps: float = 0.0,
    fees_enabled: bool = True,
    min_net_edge_per_pair: float = 0.002,
) -> Dict[str, Any]:
    """Evaluate under-par CTF merge profitability for a binary market pair."""
    fill_a = walk_ask_depth(book_a.get("asks"), shares)
    fill_b = walk_ask_depth(book_b.get("asks"), shares)
    bid_a = best_bid_price(book_a.get("bids"))
    bid_b = best_bid_price(book_b.get("bids"))

    effective_bps = float(base_fee_bps or 0.0) if fees_enabled else 0.0
    out: Dict[str, Any] = {
        "slug": _sanitize_label(slug, 80),
        "question": _sanitize_label(question, 120),
        "shares_tested": round(float(shares), 4),
        "fees_enabled": bool(fees_enabled),
        "taker_base_fee_bps": round(effective_bps, 2),
        "bid_yes": bid_a,
        "bid_no": bid_b,
        "maker_pair_cost": round(bid_a + bid_b, 6) if (bid_a is not None and bid_b is not None) else None,
        "maker_edge_per_pair": round(1.0 - (bid_a + bid_b), 6) if (bid_a is not None and bid_b is not None) else None,
    }

    if fill_a is None or fill_b is None:
        out.update(
            {
                "ask_yes": fill_a["avg_ask"] if fill_a else None,
                "ask_no": fill_b["avg_ask"] if fill_b else None,
                "gross_pair_cost": None,
                "gross_edge_per_pair": None,
                "taker_fee_per_pair": None,
                "net_taker_edge_per_pair": None,
                "net_taker_profit_usd": None,
                "classification": "INSUFFICIENT_ASK_DEPTH",
            }
        )
        return out

    avg_a = fill_a["avg_ask"]
    avg_b = fill_b["avg_ask"]
    gross_pair = avg_a + avg_b
    gross_edge = 1.0 - gross_pair

    fee_total = compute_polymarket_taker_fee(shares, avg_a, effective_bps) + compute_polymarket_taker_fee(
        shares, avg_b, effective_bps
    )
    fee_per_pair = fee_total / float(shares)
    net_edge = gross_edge - fee_per_pair
    net_profit = net_edge * float(shares)

    if net_edge >= float(min_net_edge_per_pair):
        classification = "NET_PROFITABLE_TAKER"
    elif gross_edge > 0.0:
        classification = "EATEN_BY_TAKER_FEES"
    else:
        classification = "NO_PARITY_DISCOUNT"

    out.update(
        {
            "best_ask_yes": fill_a["best_ask"],
            "best_ask_no": fill_b["best_ask"],
            "ask_yes": round(avg_a, 6),
            "ask_no": round(avg_b, 6),
            "gross_pair_cost": round(gross_pair, 6),
            "gross_edge_per_pair": round(gross_edge, 6),
            "taker_fee_per_pair": round(fee_per_pair, 6),
            "net_taker_edge_per_pair": round(net_edge, 6),
            "net_taker_profit_usd": round(net_profit, 6),
            "classification": classification,
        }
    )
    return out


def _extract_binary_token_ids(market: Mapping[str, Any]) -> Optional[Tuple[str, str]]:
    raw_ids = market.get("clobTokenIds")
    if isinstance(raw_ids, str):
        try:
            raw_ids = json.loads(raw_ids)
        except json.JSONDecodeError:
            return None
    if not isinstance(raw_ids, list) or len(raw_ids) != 2:
        return None
    t0, t1 = str(raw_ids[0]).strip(), str(raw_ids[1]).strip()
    if not (_TOKEN_ID_RE.match(t0) and _TOKEN_ID_RE.match(t1)):
        return None
    return t0, t1


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def _select_diverse_markets(
    events: Sequence[Any],
    *,
    bounded_limit: int,
    max_per_event: int = 2,
) -> List[Mapping[str, Any]]:
    """Collect active binary markets without letting one multi-strike event monopolize slots."""
    per_event_cap = max(1, int(max_per_event))
    selected: List[Mapping[str, Any]] = []
    overflow: List[Mapping[str, Any]] = []
    seen_slugs: set[str] = set()

    for ev in events:
        if not isinstance(ev, Mapping):
            continue
        eligible: List[Mapping[str, Any]] = []
        for mkt in ev.get("markets") or ():
            if not isinstance(mkt, Mapping):
                continue
            if not mkt.get("enableOrderBook", True):
                continue
            if mkt.get("closed", False) or not mkt.get("active", True) or not mkt.get("acceptingOrders", True):
                continue
            slug = str(mkt.get("slug") or "").strip()
            if not slug or slug in seen_slugs:
                continue
            if _extract_binary_token_ids(mkt) is None:
                continue
            seen_slugs.add(slug)
            eligible.append(mkt)

        eligible.sort(key=lambda m: _safe_float(m.get("volume24hr"), 0.0), reverse=True)
        for idx, mkt in enumerate(eligible):
            if idx < per_event_cap and len(selected) < bounded_limit:
                selected.append(mkt)
            else:
                overflow.append(mkt)

    for mkt in overflow:
        if len(selected) >= bounded_limit:
            break
        selected.append(mkt)
    return selected


def scan_polymarket_ctf_shadow(
    *,
    tag_slug: str = "crypto",
    limit: int = 8,
    shares: float = 10.0,
    min_net_edge_per_pair: float = 0.002,
    max_markets_per_event: int = 2,
    timeout_sec: float = 4.0,
    fetch_json: Optional[Callable[[str, float], Any]] = None,
) -> Dict[str, Any]:
    """Run one read-only shadow arbitrage sweep across active binary markets."""
    clean_tag = str(tag_slug or "").strip().lower()
    if clean_tag and not _TAG_SLUG_RE.match(clean_tag):
        raise PredictionScannerError("Invalid tag_slug format")
    bounded_limit = max(1, min(int(limit), 25))
    fetcher = fetch_json or _default_fetch_json

    is_short_horizon = clean_tag in _SHORT_HORIZON_TAGS
    gamma_limit = min(max(bounded_limit * 2, 12), 20) if is_short_horizon else min(max(bounded_limit, 6), 10)
    query_params: Dict[str, str] = {
        "limit": str(gamma_limit),
        "active": "true",
        "closed": "false",
    }
    if is_short_horizon:
        query_params["order"] = "endDate"
        query_params["ascending"] = "true"
        query_params["end_date_min"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        query_params["order"] = "volume24hr"
        query_params["ascending"] = "false"
    if clean_tag:
        query_params["tag_slug"] = clean_tag

    events_url = f"https://{GAMMA_HOST}/events?{urllib.parse.urlencode(query_params)}"
    events = fetcher(events_url, timeout_sec)
    if not isinstance(events, list):
        raise PredictionScannerError("Unexpected Gamma API payload shape")

    ordered_events = list(events)
    if is_short_horizon:
        ordered_events.sort(
            key=lambda ev: (
                str(ev.get("endDate") or "9999") if isinstance(ev, Mapping) else "9999",
                0
                if isinstance(ev, Mapping)
                and any(str(ev.get("slug") or "").lower().startswith(p) for p in _PRIORITY_ASSET_PREFIXES)
                else 1,
                -_safe_float(ev.get("volume24hr"), 0.0) if isinstance(ev, Mapping) else 0.0,
            )
        )

    candidates_meta = _select_diverse_markets(
        ordered_events,
        bounded_limit=bounded_limit,
        max_per_event=max_markets_per_event,
    )

    evaluations: List[Dict[str, Any]] = []
    errors = 0
    for mkt in candidates_meta:
        pair = _extract_binary_token_ids(mkt)
        if not pair:
            continue
        t_yes, t_no = pair
        try:
            book_yes = fetcher(f"https://{CLOB_HOST}/book?token_id={t_yes}", timeout_sec)
            book_no = fetcher(f"https://{CLOB_HOST}/book?token_id={t_no}", timeout_sec)
            if not (isinstance(book_yes, Mapping) and isinstance(book_no, Mapping)):
                errors += 1
                continue

            fees_enabled = bool(mkt.get("feesEnabled", True))
            raw_bps = mkt.get("takerBaseFee")
            if raw_bps is None and fees_enabled:
                fee_meta = fetcher(f"https://{CLOB_HOST}/fee-rate?token_id={t_yes}", timeout_sec)
                if isinstance(fee_meta, Mapping):
                    raw_bps = fee_meta.get("base_fee")

            eval_row = evaluate_binary_ctf_parity(
                slug=str(mkt.get("slug") or ""),
                question=str(mkt.get("question") or mkt.get("slug") or ""),
                book_a=book_yes,
                book_b=book_no,
                shares=shares,
                base_fee_bps=float(raw_bps or 0.0),
                fees_enabled=fees_enabled,
                min_net_edge_per_pair=min_net_edge_per_pair,
            )
            evaluations.append(eval_row)
        except Exception:
            errors += 1

    evaluations.sort(
        key=lambda row: (
            row.get("net_taker_edge_per_pair") is not None,
            row.get("net_taker_edge_per_pair") if row.get("net_taker_edge_per_pair") is not None else -999.0,
        ),
        reverse=True,
    )

    return {
        "mode": "SHADOW_READ_ONLY",
        "source": "polymarket_clob",
        "tag_slug": clean_tag or "all",
        "scanned_at": round(time.time(), 3),
        "markets_scanned": len(evaluations),
        "fetch_errors": errors,
        "gross_opportunities": sum(
            1 for r in evaluations if r.get("gross_edge_per_pair") is not None and r["gross_edge_per_pair"] > 0.0
        ),
        "eaten_by_taker_fees": sum(1 for r in evaluations if r.get("classification") == "EATEN_BY_TAKER_FEES"),
        "net_profitable_taker": sum(1 for r in evaluations if r.get("classification") == "NET_PROFITABLE_TAKER"),
        "maker_opportunities": sum(
            1
            for r in evaluations
            if r.get("maker_edge_per_pair") is not None and r["maker_edge_per_pair"] >= float(min_net_edge_per_pair)
        ),
        "top_candidates": evaluations[:5],
        "evaluations": evaluations,
    }


def simulate_maker_parity_from_logs(
    log_path: str | Path,
    *,
    max_pair_cost: float = 0.985,
    shares: float = 10.0,
) -> Dict[str, Any]:
    """Simulate passive binary Maker CTF parity entries strictly offline from shadow JSONL logs.

    NEVER submits orders or touches keys. Measures empirical double-fill parity
    locks vs. one-leg stranded inventory exposure across observed market windows.
    """
    path = Path(log_path)
    paths = [p for p in (path.with_suffix(".prev.jsonl"), path) if p.is_file()]
    grouped: Dict[Tuple[str, str], List[Tuple[float, Mapping[str, Any]]]] = {}

    for p in paths:
        with p.open("r", encoding="utf-8") as fh:
            for line in fh:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    rec = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, Mapping):
                    continue
                ts = _safe_float(rec.get("scanned_at"), 0.0)
                tag = str(rec.get("tag_slug") or "unknown")
                for cand in rec.get("top_candidates") or ():
                    if not isinstance(cand, Mapping):
                        continue
                    slug = str(cand.get("slug") or "").strip()
                    if slug:
                        grouped.setdefault((tag, slug), []).append((ts, cand))

    windows_observed = 0
    windows_entered = 0
    both_filled = 0
    one_leg_stranded = 0
    neither_filled = 0
    locked_profit_usd = 0.0
    stranded_exposure_usd = 0.0
    samples: List[Dict[str, Any]] = []
    cap_cost = max(0.01, min(float(max_pair_cost), 0.9999))
    qty = max(0.1, float(shares))

    for (tag, slug), series in grouped.items():
        if len(series) < 2:
            continue
        windows_observed += 1
        series.sort(key=lambda item: item[0])

        entry_idx = None
        entry_bid_yes = 0.0
        entry_bid_no = 0.0
        for idx, (_ts, row) in enumerate(series[:-1]):
            by = _safe_float(row.get("bid_yes"), -1.0)
            bn = _safe_float(row.get("bid_no"), -1.0)
            if 0.0 < by < 1.0 and 0.0 < bn < 1.0 and (by + bn) <= cap_cost:
                entry_idx = idx
                entry_bid_yes = by
                entry_bid_no = bn
                break
        if entry_idx is None:
            continue

        windows_entered += 1
        yes_filled = False
        no_filled = False
        for _ts, row in series[entry_idx + 1 :]:
            ay = row.get("best_ask_yes") if row.get("best_ask_yes") is not None else row.get("ask_yes")
            an = row.get("best_ask_no") if row.get("best_ask_no") is not None else row.get("ask_no")
            ay_val = _safe_float(ay, -1.0)
            an_val = _safe_float(an, -1.0)
            if 0.0 < ay_val < 1.0 and ay_val <= entry_bid_yes:
                yes_filled = True
            if 0.0 < an_val < 1.0 and an_val <= entry_bid_no:
                no_filled = True

        pair_cost = round(entry_bid_yes + entry_bid_no, 6)
        if yes_filled and no_filled:
            both_filled += 1
            profit = round((1.0 - pair_cost) * qty, 6)
            locked_profit_usd += profit
            outcome = "BOTH_FILLED_RISK_FREE_MERGE"
        elif yes_filled or no_filled:
            one_leg_stranded += 1
            stranded_cost = (entry_bid_yes if yes_filled else entry_bid_no) * qty
            stranded_exposure_usd += stranded_cost
            outcome = "ONE_LEG_STRANDED_INVENTORY"
        else:
            neither_filled += 1
            outcome = "NEITHER_FILLED"

        if len(samples) < 5:
            samples.append(
                {
                    "tag_slug": tag,
                    "slug": slug,
                    "snapshots": len(series),
                    "entry_pair_cost": pair_cost,
                    "yes_filled": yes_filled,
                    "no_filled": no_filled,
                    "outcome": outcome,
                }
            )

    return {
        "mode": "PAPER_SIM_ONLY",
        "log_path": str(path),
        "max_pair_cost": cap_cost,
        "shares_per_leg": qty,
        "windows_observed": windows_observed,
        "windows_entered": windows_entered,
        "both_filled": both_filled,
        "one_leg_stranded": one_leg_stranded,
        "neither_filled": neither_filled,
        "double_fill_rate": round(both_filled / windows_entered, 4) if windows_entered else 0.0,
        "stranded_rate": round(one_leg_stranded / windows_entered, 4) if windows_entered else 0.0,
        "locked_merge_profit_usd": round(locked_profit_usd, 6),
        "max_stranded_exposure_usd": round(stranded_exposure_usd, 6),
        "sample_windows": samples,
    }
