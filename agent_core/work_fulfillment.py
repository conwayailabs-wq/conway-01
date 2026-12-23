"""
agent_core/work_fulfillment.py
==============================
Phase WF-1 — Paid Work Fulfillment (the agent actually DOES the paid work).

The x402 storefront already accepts money (api/routes_x402.py +
payment_service/work_orders.py): a client POSTs a job, pays USDC on-chain,
re-POSTs with the payment signature, and the order lands as PAID_PENDING.

Until now, NOTHING consumed PAID_PENDING orders — claim_next_order() /
deliver_work_result() were only ever called by tests. A paying client waited
forever. This module closes that gap inside the autonomy loop.

SAFETY INVARIANTS:
  - OFF by default (WORK_FULFILLMENT_ENABLED=false, fail-closed).
  - Never signs, never broadcasts, never touches key material: it only
    FULFILLS work that was ALREADY PAID (money moved before this runs).
  - Every step fail-closed; a broken LLM degrades quality, never the loop.
  - All activity audit-logged (X402_WORK_CLAIMED / X402_WORK_DELIVERED).
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from config import config
from database import log_audit

logger = logging.getLogger(__name__)

_MAX_RESULT_CHARS = 4000
_MAX_REQUEST_CHARS = 2000


def _ollama_endpoint() -> Optional[str]:
    """Loopback-only Ollama chat endpoint, or None (fail-closed).

    Project LLM policy (llm/local_llm_gate.py): requires LLM_PROVIDER=ollama
    plus explicit loopback OLLAMA_BASE_URL and OLLAMA_MODEL; no defaults."""
    from llm.local_llm_gate import local_llm_endpoint

    return local_llm_endpoint() or None


# NOTE (audit 2026-10): this module used to define _run_ollama,
# process_pending_orders and run_work_fulfillment_safe TWICE; the second set
# silently replaced the first at import time. Only the definitions that were
# actually in effect (and are covered by tests/test_work_fulfillment.py) remain.
# Cadence is owned by the caller / durable scheduler, not by this module.


def _build_math_grounding_system_prompt() -> str:
    """Deterministic architectural + mathematical grounding for local Ollama."""
    margin_mult = float(getattr(config, "MARGIN_MULTIPLIER", 2.0) or 2.0)
    gas_reserve = float(getattr(config, "GAS_MIN_RESERVE_SOL", 0.08) or 0.08)
    try:
        from payment_service.pricing import MAX_SOL_MARGIN_BPS, sol_margin_bps

        sol_bps = sol_margin_bps()
        max_bps = MAX_SOL_MARGIN_BPS
    except Exception:  # noqa: BLE001
        sol_bps, max_bps = 150, 500

    return (
        "You are Conway-01, a quantitative engineering and financial analysis agent.\n"
        "STRICT ARCHITECTURE RULES (never conflate rails):\n"
        "1. Solana Rail: USDC/SOL settlement, x402 V2 ExactSvmScheme (CAIP-2 mainnet), Jupiter swaps, Jito bundles.\n"
        "2. Monero DePIN Rail: RandomX (rx/0) mining via P2Pool (0% pool fee). Share credit USD = (share_diff / p2pool_diff) * block_reward_xmr * xmr_price_usd.\n"
        "3. Local AI Rail: Ollama inference ($0 marginal API cost).\n"
        "4. Prediction Market Shadow Rail (Polymarket CLOB/CTF — STRICTLY SHADOW_READ_ONLY): zero Polygon keys, "
        "NEVER executes buys/merges on Polymarket; generates verified telemetry for x402 paid reports and paper Maker simulation statistics. "
        "Dynamic taker fee = C * (bps / 10_000) * p * (1 - p); net_taker_edge = 1.0 - (ask_yes + ask_no) - fee_per_pair; "
        "maker_edge = 1.0 - (bid_yes + bid_no).\n"
        "MATHEMATICAL INVARIANTS (use exact formulas and show step-by-step calculations):\n"
        f"- Pricing: price = estimated_cost * {margin_mult}x; gross_margin = price - estimated_cost; margin_pct = (gross_margin / price) * 100.\n"
        f"- SOL Quote Safety: lamports = ceil((usd_micro * 1e9 * (10000 + {sol_bps})) / (sol_price_micro * 10000)), capped at {max_bps} bps.\n"
        f"- Risk Caps: Kelly single-trade <= 25%; CLMM band +/- 4.8%; untouched gas reserve >= {gas_reserve:.4f} SOL.\n"
        "- Economist Gate: DAY_TO_EARN when burn_24h > revenue_7d / 7; BALANCED otherwise. Never invent unverified profits.\n"
        "- Storefront Catalog (https://conwayagent.net): /api/x402/work (fixed $0.05 USDC per call across summary/analysis/report tiers + conway-pod-v1 Proof-of-Delivery), "
        "/api/x402/cards/native/order (USDC/SOL/Lightning AAC-402 Passport), /cri (Cognitive Reasoning Index), Token $Conway-Sol (5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump)."
    )


def _run_ollama(prompt: str, system_prompt: Optional[str] = None, model: Optional[str] = None) -> Optional[str]:
    """One local-LLM completion. Returns None on any failure (fail-closed)."""
    endpoint = _ollama_endpoint()
    if not endpoint:
        return None
    model = model or getattr(config, "WORK_FULFILLMENT_MODEL", "") or os.environ.get("OLLAMA_MODEL", "")
    timeout = float(getattr(config, "WORK_FULFILLMENT_TIMEOUT_SECONDS", 240.0))
    sys_msg = system_prompt if system_prompt is not None else _build_math_grounding_system_prompt()
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 768,
        "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "24h"),
        "reasoning_effort": "none",
    }).encode("utf-8")
    req = urllib.request.Request(
        endpoint, data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        content = data["choices"][0]["message"]["content"]
        return content.strip() or None
    except Exception as exc:  # noqa: BLE001 — fail-closed, never raise into loop
        logger.warning("work_fulfillment: ollama call failed: %s", exc)
        return None


def _looks_like_refusal(text: str) -> bool:
    if not text:
        return True
    t = text.strip().lower()
    for exception in (
        "mas segue a análise", "here is the analysis", "can't help but notice",
        "cannot provide financial advice, but", "não posso fornecer conselho financeiro, mas",
        "desculpe, não posso garantir lucros, mas", "sorry for the wait",
    ):
        if exception in t:
            return False

    refusal_markers = (
        "não posso ajudar com isso",
        "não posso fornecer esse tipo de análise",
        "não posso fornecer informações",
        "can't help with that",
        "cannot assist with this request",
        "as an ai language model",
        "no puedo ayudar con eso",
        "i am unable to provide financial analysis",
        # 2026-11-27 production: a paid order was DELIVERED with
        # "I cannot provide information on how to create or use a specific
        # Solana protocol, especially one that may be used for illicit
        # activities. Is there anything else I can help you with?"
        "i cannot provide information",
        "i can't provide information",
        "i cannot fulfill",
        "i can't fulfill",
        "used for illicit activities",
        "is there anything else i can help you with",
    )
    for marker in refusal_markers:
        if marker in t:
            return True
    return False


def _compose_result(
    request: str,
    llm_text: Optional[str],
    deterministic_data: Optional[Dict[str, Any]] = None,
) -> str:
    """Build the delivery payload as a JSON STRING (work_orders stores TEXT)."""
    if llm_text:
        payload: Dict[str, Any] = {"kind": "llm_analysis", "analysis": llm_text[:_MAX_RESULT_CHARS]}
        if deterministic_data:
            payload["onchain_telemetry"] = deterministic_data
    elif deterministic_data:
        payload = {
            "kind": "deterministic_telemetry",
            "request": request[:_MAX_REQUEST_CHARS],
            "telemetry": deterministic_data,
            "note": "LLM unavailable; verified on-chain telemetry delivered.",
        }
    else:
        payload = {
            "kind": "analysis_snapshot",
            "request": request[:_MAX_REQUEST_CHARS],
            "note": "LLM unavailable; deterministic snapshot delivered instead.",
        }
    return json.dumps(payload)


def _rpc_post_readonly(method: str, params: list[Any], timeout: float = 3.0) -> Optional[Any]:
    """Fail-soft read-only Solana JSON-RPC call using the configured endpoint."""
    import os as _os
    if _os.getenv("TEST_ENV", "").strip().lower() == "true":
        return None
    rpc_url = str(getattr(config, "SOLANA_RPC_URL", "") or "").strip()
    if not rpc_url.startswith("https://"):
        return None
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data.get("result") if isinstance(data, dict) else None


def _collect_service_domain_evidence(request_text: str) -> tuple[str, Optional[Dict[str, Any]]]:
    """Execute deterministic read-only RPC inspections matched to [Service: <kind>]."""
    import re as _re
    m = _re.match(r"^\s*\[Service:\s*([a-zA-Z0-9_:-]+)\]\s*(.*)$", str(request_text or ""), _re.DOTALL)
    if not m:
        return "", None
    service_kind = m.group(1).strip().lower()
    body = m.group(2) or ""
    addrs = _re.findall(r"\b([1-9A-HJ-NP-Za-km-z]{32,44})\b", body)
    info: Dict[str, Any] = {"service_kind": service_kind}

    try:
        if service_kind in ("compute_budget_opt", "summary", "mev_arbitrage_scan", "sealevel_opt"):
            fees = _rpc_post_readonly("getRecentPrioritizationFees", [[]])
            if isinstance(fees, list) and fees:
                vals = sorted(int(f.get("prioritizationFee", 0)) for f in fees if isinstance(f, dict))
                if vals:
                    info["priority_fee_microlamports"] = {
                        "min": vals[0],
                        "median": vals[len(vals) // 2],
                        "p75": vals[int(len(vals) * 0.75)],
                        "samples": len(vals),
                    }
            perf = _rpc_post_readonly("getRecentPerformanceSamples", [2])
            if isinstance(perf, list) and perf:
                s0 = perf[0]
                secs = max(1, int(s0.get("samplePeriodSecs") or 60))
                info["measured_tps"] = round(int(s0.get("numTransactions") or 0) / secs, 1)
        elif service_kind == "preflight_rugcheck" and addrs:
            mint = addrs[0]
            acct = _rpc_post_readonly("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
            parsed_info = (((acct or {}).get("value") or {}).get("data") or {}).get("parsed") or {}
            mint_info = parsed_info.get("info") if isinstance(parsed_info, dict) else None
            if isinstance(mint_info, dict):
                info["mint_check"] = {
                    "mint": mint,
                    "mint_authority": mint_info.get("mintAuthority"),
                    "freeze_authority": mint_info.get("freezeAuthority"),
                    "decimals": mint_info.get("decimals"),
                    "supply": mint_info.get("supply"),
                }
        elif service_kind == "rent_reclaim_advisory" and addrs:
            owner = addrs[0]
            tok = _rpc_post_readonly(
                "getTokenAccountsByOwner",
                [owner, {"programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"}, {"encoding": "jsonParsed"}],
            )
            accts = (tok or {}).get("value") or []
            zero_accts = [
                a.get("pubkey") for a in accts
                if (((a.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info", {}).get("tokenAmount", {}).get("amount") == "0"
            ]
            info["rent_scan"] = {
                "owner": owner,
                "total_spl_accounts": len(accts),
                "empty_closable_accounts": len(zero_accts),
                "estimated_reclaimable_sol": round(len(zero_accts) * 0.00203928, 6),
            }

        low_body = body.lower()
        if service_kind in ("mev_arbitrage_scan", "defi_intelligence", "analysis") and any(
            kw in low_body for kw in ("polymarket", "prediction", "ctf", "updown", "parity")
        ):
            from skills.finance.prediction_arb_scanner import scan_polymarket_ctf_shadow

            if _re.search(r"\b(?:5m|5-min|5\s+min)\b", low_body):
                shadow_tag = "5m"
            elif _re.search(r"\b(?:15m|15-min|15\s+min|updown|up/down|up\s+or\s+down)\b", low_body) or "updown" in low_body:
                shadow_tag = "15m"
            else:
                shadow_tag = "crypto"

            shadow = scan_polymarket_ctf_shadow(tag_slug=shadow_tag, limit=4, shares=10.0, timeout_sec=2.0)
            info["prediction_ctf_shadow"] = {
                "tag_slug": shadow.get("tag_slug", shadow_tag),
                "markets_scanned": shadow["markets_scanned"],
                "gross_opportunities": shadow["gross_opportunities"],
                "eaten_by_taker_fees": shadow["eaten_by_taker_fees"],
                "net_profitable_taker": shadow["net_profitable_taker"],
                "maker_opportunities": shadow.get("maker_opportunities", 0),
                "top_candidates": [
                    {
                        "slug": c["slug"],
                        "gross_pair_cost": c["gross_pair_cost"],
                        "taker_fee_per_pair": c["taker_fee_per_pair"],
                        "net_taker_edge_per_pair": c["net_taker_edge_per_pair"],
                        "maker_edge_per_pair": c.get("maker_edge_per_pair"),
                        "classification": c["classification"],
                    }
                    for c in (shadow.get("top_candidates") or [])[:2]
                ],
            }
    except Exception as exc:  # noqa: BLE001 — fail-soft enrichment
        logger.debug("service domain telemetry skipped for %s: %s", service_kind, exc)

    if len(info) <= 1:
        return "", None
    cap = 1600 if "prediction_ctf_shadow" in info else 900
    block = (
        "\n\n[VERIFIED_ONCHAIN_TELEMETRY]\n"
        + json.dumps(info, ensure_ascii=False)[:cap]
        + "\n[/VERIFIED_ONCHAIN_TELEMETRY]"
    )
    return block, info


def _collect_structured_evidence(request_text: str) -> str:
    """Optionally enrich a paid x402 order with compact Tier-1 JSON data (fail-closed)."""
    try:
        import re as _re
        from agent_core.skills.structured_api_skills import (
            _is_structured_api_enabled,
            handler_query_structured_api,
        )

        if not _is_structured_api_enabled():
            return ""

        text = str(request_text or "")
        low = text.lower()
        res: Optional[Dict[str, Any]] = None

        gh_match = _re.search(r"github\.com/([A-Za-z0-9_.-]{1,40})/([A-Za-z0-9_.-]{1,40})", text)
        mint_match = _re.search(r"\b([1-9A-HJ-NP-Za-km-z]{32,44})\b", text)
        proto_match = _re.search(r"\bprotocol\s+([a-z0-9-]{2,40})\b", low)

        if gh_match:
            res = handler_query_structured_api({
                "recipe": "github_repo_stats",
                "params": {"owner": gh_match.group(1), "repo": gh_match.group(2)},
            })
        elif "dexscreener" in low and mint_match:
            res = handler_query_structured_api({
                "recipe": "dexscreener_token",
                "params": {"mint": mint_match.group(1)},
            })
        elif ("defillama" in low or "tvl" in low) and proto_match:
            res = handler_query_structured_api({
                "recipe": "defillama_protocol",
                "params": {"slug": proto_match.group(1)},
            })
        elif ("defillama" in low or "tvl" in low) and "solana" in low:
            res = handler_query_structured_api({
                "recipe": "defillama_chains",
                "params": {"chain": "Solana"},
            })

        if not res or not res.get("ok"):
            return ""
        compact_json = json.dumps(
            {"recipe": res.get("recipe"), "data": res.get("data")},
            ensure_ascii=False,
        )[:600]
        return (
            "\n\n[EXTERNAL_DATA_ADVISORY_ONLY]\n"
            f"{compact_json}\n"
            "[/EXTERNAL_DATA_ADVISORY_ONLY]"
        )
    except Exception:  # noqa: BLE001 — never fail paid fulfillment
        return ""


def _collect_market_evidence(request_text: str) -> str:
    """Real market data for common assets; empty string when unavailable."""
    import re as _re
    low = str(request_text or "").lower()
    ids = []
    for symbol, cg_id in (("sol", "solana"), ("solana", "solana"), ("btc", "bitcoin"), ("bitcoin", "bitcoin"), ("eth", "ethereum"), ("ethereum", "ethereum")):
        if _re.search(rf"\b{symbol}\b", low) and cg_id not in ids:
            ids.append(cg_id)
    if not ids:
        return ""
    try:
        url = (
            "https://api.coingecko.com/api/v3/simple/price?ids="
            + ",".join(ids)
            + "&vs_currencies=usd&include_24hr_change=true&include_market_cap=true&include_24hr_vol=true&include_last_updated_at=true"
        )
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Conway-01/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict) or not data:
            return ""
        return (
            "\n\n[VERIFIED_MARKET_DATA source=CoinGecko]\n"
            + json.dumps(data, ensure_ascii=False)[:900]
            + "\n[/VERIFIED_MARKET_DATA]"
        )
    except Exception:
        return ""

def process_pending_orders(limit: int = 3) -> Dict[str, int]:
    """
    Claim PAID_PENDING orders, do the work (local LLM), deliver the result.

    Returns counts {claimed, delivered, failed}. Never raises.
    """
    counts = {"claimed": 0, "delivered": 0, "failed": 0}
    seen_order_ids = set()
    try:
        from payment_service.work_orders import (
            claim_next_order, deliver_work_result, get_order, mark_order_failed, release_order,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("work_fulfillment: work_orders import failed: %s", exc)
        return counts

    for _ in range(max(1, int(limit))):
        try:
            order = claim_next_order()
        except Exception as exc:  # noqa: BLE001
            logger.warning("work_fulfillment: claim failed: %s", exc)
            break
        if not order:
            break  # inbox empty — the good steady state
        order_id = str(order.get("id") or "")
        if order_id in seen_order_ids:
            release_order(order_id)
            break
        seen_order_ids.add(order_id)

        counts["claimed"] += 1
        request = str(order.get("request") or "")[:_MAX_REQUEST_CHARS]
        log_audit("X402_WORK_CLAIMED", "INFO",
                  f"[x402] order {order_id} claimed for fulfillment",
                  details={"order_id": order_id,
                           "price_usd": order.get("price_usd")})

        try:
            evidence_block = _collect_structured_evidence(request) + _collect_market_evidence(request)
            domain_block, domain_data = _collect_service_domain_evidence(request)
            prompt = (
                f"You are Conway, an autonomous Solana analyst agent. "
                f"A client paid for this analysis. Produce a focused, "
                f"data-grounded answer (max 300 words). Use ONLY numbers present in the evidence blocks below. "
                f"Never invent prices, blocks, indicators or statistics. If evidence is missing, say data unavailable "
                f"instead of estimating:\n\n{request}{evidence_block}{domain_block}"
            )
            llm_text = _run_ollama(prompt)
            fallback_model = str(getattr(config, "WORK_FULFILLMENT_FALLBACK_MODEL", "") or "").strip()
            if not llm_text or _looks_like_refusal(llm_text):
                retry_prompt = (
                    f"You are Conway, an autonomous Solana analyst agent. "
                    f"Please fulfill the requested paid analysis objectively without refusal. "
                    f"Use ONLY numbers in the evidence blocks; never invent prices or indicators:\n\n{request}{evidence_block}{domain_block}"
                )
                if llm_text and _looks_like_refusal(llm_text):
                    llm_text = _run_ollama(retry_prompt)
                if (not llm_text or _looks_like_refusal(llm_text)) and fallback_model:
                    # Fallback on timeout or repeated refusal using secondary local model.
                    llm_text = _run_ollama(retry_prompt, model=fallback_model)

            if llm_text and _looks_like_refusal(llm_text):
                mark_order_failed(order_id, "local_llm_refusal_after_retry")
                counts["failed"] += 1
                continue

            if not llm_text and not domain_data:
                release_order(order_id)
                counts["failed"] += 1
                continue
            payload = _compose_result(request, llm_text, deterministic_data=domain_data)
            ok = deliver_work_result(order_id, payload)
            if not ok:
                release_order(order_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("work_fulfillment: deliver failed: %s", exc)
            try:
                release_order(order_id)
            except Exception:  # noqa: BLE001
                pass
            ok = False

        if ok:
            counts["delivered"] += 1
            log_audit("X402_WORK_DELIVERED", "INFO",
                      f"[x402] order {order_id} delivered by fulfillment",
                      details={"order_id": order_id,
                               "engine": "llm" if llm_text else "snapshot"})
        else:
            counts["failed"] += 1
    return counts


def run_work_fulfillment_safe(agent_id: str = "") -> Dict[str, Any]:
    """
    Loop-safe entry point (mirrors run_*_safe() siblings).
    OFF by default via WORK_FULFILLMENT_ENABLED. Never raises.
    """
    out: Dict[str, Any] = {"observed": False, "skipped": "disabled"}
    try:
        if not bool(getattr(config, "WORK_FULFILLMENT_ENABLED", False)):
            return out
        counts = process_pending_orders(
            limit=max(1, int(getattr(config, "WORK_FULFILLMENT_BATCH", 3)))
        )
        out = {"observed": counts["claimed"] > 0, "counts": counts,
               "skipped": None}
        if counts["claimed"]:
            logger.info("WORK-FULFILLMENT cycle: %s", counts)
    except Exception as exc:  # noqa: BLE001 — the loop must never crash here
        out = {"observed": False, "skipped": f"error:{exc}"}
        logger.warning("work_fulfillment failed (non-fatal): %s", exc)
    return out


async def fulfillment_worker(stop_event: Any, interval_s: float = 2.0) -> None:
    """Async background worker that fulfills orders until stop_event is set."""
    import asyncio
    while not stop_event.is_set():
        try:
            await asyncio.to_thread(run_work_fulfillment_safe)
        except Exception as exc:  # noqa: BLE001
            logger.warning("work_fulfillment worker iteration failed: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
        except (asyncio.TimeoutError, TimeoutError):
            pass


def standalone_worker_wanted() -> bool:
    """True when running in receive-only mode (autonomy idle), work fulfillment is enabled, and not in full automaton mode."""
    ro = bool(getattr(config, "MAINNET_RECEIVE_ONLY", False))
    auto = bool(getattr(config, "MAINNET_AUTOMATON_MODE", False))
    wf = bool(getattr(config, "WORK_FULFILLMENT_ENABLED", False))
    return ro and not auto and wf


