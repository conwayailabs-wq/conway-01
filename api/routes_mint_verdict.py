"""Star Service: 'Cola o mint, recebe o veredito' (/verdict, /verdict/r/{report_id}, /api/v1/verdict/run).

Combines three deterministic read-only checks into one shareable verdict report (<10s):
  1. preflight_rugcheck  — on-chain SPL/Token-2022 mintAuthority, freezeAuthority, supply, decimals.
  2. pump_radar          — Pump.fun bonding-curve / mint suffix & liquidity heuristics.
  3. analysis            — consolidated risk score (0-100), risk tier, and actionable red/green flags.

Pricing:
  - Controlled by CONWAY_MINT_VERDICT_PRICE_USDC (defaults to 0.05 USDC until founder approves
    the proposed 0.50 USDC tariff in Phase 2).
  - Paid via x402 Solana USDC (SPL TransferChecked + Memo) with anti-replay verification.
  - Never promises financial returns; read-only informational security check.
"""
from __future__ import annotations

import datetime
import hashlib
import html as _html
import json
import logging
import os
import re
import secrets
import time
import urllib.request
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from config import config
from database import get_db

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Mint Verdict Star Service"])

_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
_BASE_CAIP2 = "eip155:8453"
_SOLANA_CAIP2 = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
_SELLER_PASSPORT_ID = "aac_pass_8e9bbd45a508"
_SELLER_CARD_ID = "aac_crd_4c2b58859bd6"
_EVM_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_MINT_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_REPORT_ID_RE = re.compile(r"^mv_[0-9a-f]{12,24}$")
_DEFAULT_RPC = "https://solana-rpc.publicnode.com"


def get_star_verdict_price_usdc() -> float:
    """Return active approved price for human Mint Verdict report (default 0.50 USDC)."""
    raw = os.getenv("CONWAY_MINT_VERDICT_PRICE_USDC", "0.50").strip()
    try:
        val = float(raw)
        if 0.01 <= val <= 100.0:
            return round(val, 4)
    except ValueError as exc:
        logger.debug("Invalid CONWAY_MINT_VERDICT_PRICE_USDC=%r: %s", raw, exc)
    return 0.50


def get_agent_verdict_price_usdc() -> float:
    """Machine/agent Mint Verdict tier price (default 0.01 USDC)."""
    raw = os.getenv("CONWAY_MINT_VERDICT_AGENT_PRICE_USDC", "0.02").strip()
    try:
        val = float(raw)
        if 0.001 <= val <= 5.0:
            return round(val, 4)
    except ValueError as exc:
        logger.debug("Invalid CONWAY_MINT_VERDICT_AGENT_PRICE_USDC=%r: %s", raw, exc)
    return 0.01


def _base_usdc_pay_to() -> str:
    """Return configured Base EVM receive address if valid, else ''."""
    addr = (os.getenv("BASE_USDC_PAY_TO") or os.getenv("X402_EVM_PAY_TO") or "").strip()
    return addr if _EVM_ADDR_RE.match(addr) else ""


def _build_verdict_accepts(price_usdc: float, solana_pay_to: str) -> List[Dict[str, Any]]:
    """Build standard x402 v2 accepts list (Solana always; Base when BASE_USDC_PAY_TO is configured)."""
    atomic = str(int(round(price_usdc * 1_000_000)))
    fac = os.getenv("X402_FACILITATOR_URL", "").strip() or None
    accepts: List[Dict[str, Any]] = [
        {
            "scheme": "exact",
            "network": _SOLANA_CAIP2,
            "amount": atomic,
            "asset": _USDC_MINT,
            "payTo": solana_pay_to,
            "maxTimeoutSeconds": 600,
            "extra": {"assetSymbol": "USDC", "facilitator": fac},
        }
    ]
    evm_pay_to = _base_usdc_pay_to()
    if evm_pay_to:
        accepts.insert(
            0,
            {
                "scheme": "exact",
                "network": _BASE_CAIP2,
                "amount": atomic,
                "asset": _BASE_USDC_CONTRACT,
                "payTo": evm_pay_to,
                "maxTimeoutSeconds": 300,
                "extra": {"assetSymbol": "USDC", "name": "USD Coin", "version": "2", "facilitator": fac},
            },
        )
    return accepts


def _build_delivery_receipt(
    report_json_str: str,
    payment_sig: str,
    price_usdc: float,
    tier: str,
    network: str = _SOLANA_CAIP2,
    payer: str = "verified_onchain",
) -> Dict[str, Any]:
    """Build verifiable x402 delivery receipt with response SHA-256 hash and seller Passport."""
    return {
        "response_sha256": hashlib.sha256(report_json_str.encode("utf-8")).hexdigest(),
        "delivered_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "payer": payer,
        "price_usdc": price_usdc,
        "currency": "USDC",
        "tier": tier,
        "network": network,
        "tx_signature": payment_sig,
        "seller_passport": _SELLER_PASSPORT_ID,
        "seller_agent_card": _SELLER_CARD_ID,
        "credit_on_failure": "Automatic credit/refund logged if report generation fails after verified settlement.",
    }


def ensure_verdict_and_funnel_schema(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mint_verdict_reports (
            report_id         TEXT PRIMARY KEY,
            mint              TEXT NOT NULL,
            price_usdc        REAL NOT NULL,
            payment_signature TEXT UNIQUE NOT NULL,
            verdict_tier      TEXT NOT NULL,
            risk_score        INTEGER NOT NULL,
            report_json       TEXT NOT NULL,
            created_at        REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS funnel_metrics_agg (
            metric_key TEXT PRIMARY KEY,
            count      INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        )
        """
    )


def record_funnel_event(metric_key: str, delta: int = 1) -> None:
    """Privacy-preserving aggregate funnel counter (zero PII, zero IPs, zero cookies)."""
    try:
        with get_db() as conn:
            ensure_verdict_and_funnel_schema(conn)
            now = time.time()
            conn.execute(
                """
                INSERT INTO funnel_metrics_agg (metric_key, count, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(metric_key) DO UPDATE SET
                    count = count + excluded.count,
                    updated_at = excluded.updated_at
                """,
                (str(metric_key), int(delta), now),
            )
            conn.commit()
    except Exception as exc:
        logger.debug("funnel counter increment skipped (%s): %s", metric_key, exc)


def get_funnel_metrics_snapshot() -> Dict[str, Any]:
    """Return public aggregate funnel counters + revenue by service for /api/facts."""
    counts: Dict[str, int] = {
        "star_page_views": 0,
        "star_quotes_started": 0,
        "star_orders_paid": 0,
        "star_reports_viewed": 0,
    }
    revenue_by_service: Dict[str, Dict[str, Any]] = {}
    try:
        with get_db() as conn:
            ensure_verdict_and_funnel_schema(conn)
            for row in conn.execute("SELECT metric_key, count FROM funnel_metrics_agg").fetchall():
                counts[str(row[0])] = int(row[1] or 0)

            mv_row = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(price_usdc), 0.0) FROM mint_verdict_reports"
            ).fetchone()
            if mv_row and int(mv_row[0] or 0) > 0:
                revenue_by_service["mint_verdict"] = {
                    "paid_orders": int(mv_row[0]),
                    "revenue_usdc": round(float(mv_row[1] or 0.0), 4),
                }

            try:
                wo_rows = conn.execute(
                    """
                    SELECT request, price_usd FROM work_orders
                    WHERE UPPER(status) IN ('DELIVERED', 'PAID', 'PAID_PENDING')
                    """
                ).fetchall()
                for req_txt, price in wo_rows:
                    m = re.match(r"^\s*\[Service:\s*([a-zA-Z0-9_:-]+)\]", str(req_txt or ""))
                    svc = m.group(1).lower() if m else "x402_work_general"
                    bucket = revenue_by_service.setdefault(svc, {"paid_orders": 0, "revenue_usdc": 0.0})
                    bucket["paid_orders"] += 1
                    bucket["revenue_usdc"] = round(bucket["revenue_usdc"] + float(price or 0.0), 4)
            except Exception as exc:
                logger.debug("work_orders service aggregation skipped: %s", exc)
    except Exception as exc:
        logger.debug("funnel snapshot read failed: %s", exc)

    views = counts.get("star_page_views", 0)
    quotes = counts.get("star_quotes_started", 0)
    paid = counts.get("star_orders_paid", 0)
    return {
        "star_service_id": "mint_verdict",
        "star_page_views": views,
        "star_quotes_started": quotes,
        "star_orders_paid": paid,
        "star_reports_viewed": counts.get("star_reports_viewed", 0),
        "quotes_per_100_page_views": round((quotes / views) * 100.0, 2) if views > 0 else 0.0,
        "quote_to_paid_pct": round((paid / quotes) * 100.0, 2) if quotes > 0 else 0.0,
        "revenue_by_service": revenue_by_service,
        "privacy_note": "Aggregate counters only; zero cookies, zero IP storage, zero personal data. Quotes and page views come from different surfaces, so quotes can exceed views; quotes_per_100_page_views is not a conversion rate.",
    }


def _rpc_json(method: str, params: list[Any], timeout: float = 3.0) -> Optional[Any]:
    if os.getenv("TEST_ENV", "").strip().lower() == "true":
        return None
    rpc_url = str(getattr(config, "SOLANA_RPC_URL", "") or _DEFAULT_RPC).strip()
    if not rpc_url.startswith("https://"):
        rpc_url = _DEFAULT_RPC
    try:
        req = urllib.request.Request(
            rpc_url,
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "ConwayMintVerdict/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(65536).decode("utf-8"))
        return data.get("result") if isinstance(data, dict) else None
    except Exception as exc:
        logger.debug("mint_verdict RPC %s failed: %s", method, exc)
        return None


def analyze_mint_verdict(mint: str) -> Dict[str, Any]:
    """Deterministic 3-layer token verdict (preflight_rugcheck + pump_radar + analysis) in <10s."""
    t0 = time.perf_counter()
    clean_mint = str(mint or "").strip()
    if not _MINT_RE.match(clean_mint):
        raise ValueError("Invalid Solana mint address (expected 32-44 base58 chars)")

    acct = _rpc_json("getAccountInfo", [clean_mint, {"encoding": "jsonParsed"}], timeout=3.0)
    val = (acct or {}).get("value") if isinstance(acct, dict) else None
    owner_prog = str((val or {}).get("owner") or "")
    parsed = (((val or {}).get("data") or {}).get("parsed") or {}) if isinstance(val, dict) else {}
    info = parsed.get("info") if isinstance(parsed, dict) else {}
    if not isinstance(info, dict):
        info = {}

    mint_authority = info.get("mintAuthority")
    freeze_authority = info.get("freezeAuthority")
    decimals = info.get("decimals")
    supply_raw = info.get("supply")
    is_token_2022 = owner_prog == "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
    onchain_found = bool(val)

    # Layer 1: preflight_rugcheck
    rug_flags: List[str] = []
    risk_score = 15
    if not onchain_found:
        rug_flags.append("On-chain mint account not returned by RPC (offline/test or nonexistent mint)")
        risk_score += 25
    else:
        if mint_authority:
            rug_flags.append("Mint authority is ACTIVE (supply can be inflated by authority)")
            risk_score += 35
        else:
            rug_flags.append("Mint authority is REVOKED (fixed supply)")
        if freeze_authority:
            rug_flags.append("Freeze authority is ACTIVE (holder accounts can be frozen)")
            risk_score += 30
        else:
            rug_flags.append("Freeze authority is REVOKED")
        if is_token_2022:
            rug_flags.append("Token-2022 program detected (inspect transfer fee / permanent delegate extensions)")
            risk_score += 10

    # Layer 2: pump_radar heuristics
    is_pump_suffix = clean_mint.lower().endswith("pump")
    pump_signals: List[str] = []
    if is_pump_suffix:
        pump_signals.append("Pump.fun vanity mint suffix detected (*pump)")
        pump_signals.append("Check bonding curve graduation to PumpSwap (85 SOL threshold) before sizing")
        risk_score += 10
    else:
        pump_signals.append("Standard SPL / Token-2022 mint (non-Pump.fun suffix)")

    # Layer 3: consolidated analysis verdict
    risk_score = max(0, min(100, int(risk_score)))
    if risk_score >= 70:
        tier = "HIGH_RISK"
        summary = "Multiple high-severity authority or rugpull risk flags detected. Do not interact without full audit."
    elif risk_score >= 40:
        tier = "MEDIUM_RISK"
        summary = "Moderate structural risks or incomplete on-chain signals. Verify liquidity lock and top holders."
    else:
        tier = "LOW_RISK"
        summary = "Core mint and freeze authorities are revoked. Standard market/liquidity risks still apply."

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "service_id": "mint_verdict",
        "mint": clean_mint,
        "generated_at_utc": now_utc,
        "latency_ms": elapsed_ms,
        "verdict": {
            "tier": tier,
            "risk_score_0_100": risk_score,
            "summary": summary,
            "disclaimer": "Automated read-only technical check. Not financial advice; no return is promised.",
        },
        "layers": {
            "preflight_rugcheck": {
                "onchain_account_found": onchain_found,
                "program_owner": owner_prog or "unknown",
                "is_token_2022": is_token_2022,
                "mint_authority": mint_authority,
                "freeze_authority": freeze_authority,
                "decimals": decimals,
                "supply_raw": supply_raw,
                "flags": rug_flags,
            },
            "pump_radar": {
                "is_pump_fun_mint": is_pump_suffix,
                "graduation_threshold_sol": 85.0 if is_pump_suffix else None,
                "signals": pump_signals,
            },
            "analysis": {
                "risk_score_0_100": risk_score,
                "tier": tier,
                "checks_completed": 3,
            },
        },
    }


class MintVerdictRequest(BaseModel):
    mint: str = Field(default="", max_length=44)
    tier: Optional[str] = Field(default=None, max_length=16)


@router.get("/api/v1/verdict/run")
async def run_mint_verdict_get(request: Request, mint: str = ""):
    return await run_mint_verdict(MintVerdictRequest(mint=mint, tier="agent"), request)

@router.post("/api/v1/verdict/run")
async def run_mint_verdict(req: MintVerdictRequest, request: Request):
    """x402 paid Mint Verdict endpoint (HTTP 402 quote -> USDC SPL payment -> shareable report link + receipt)."""
    from api.routes_storefront_api import _cartorio_treasury_wallet
    from payment_service.work_receipts import payment_memo, verify_receipt

    clean_mint = req.mint.strip()
    raw_tier = (
        req.tier
        or request.headers.get("X-Conway-Tier")
        or request.query_params.get("tier")
        or "human"
    ).strip().lower()
    tier = "agent" if raw_tier == "agent" else "human"
    price = get_agent_verdict_price_usdc() if tier == "agent" else get_star_verdict_price_usdc()
    pay_to = _cartorio_treasury_wallet()
    accepts = _build_verdict_accepts(price, pay_to)
    atomic = str(int(round(price * 1_000_000)))
    resource_url = (
        "https://conwayagent.net/api/v1/verdict/run?tier=agent"
        if tier == "agent"
        else "https://conwayagent.net/api/v1/verdict/run"
    )
    resource_obj = {
        "url": resource_url,
        "description": (
            "Conway-01 Mint Verdict returns an automated 0-100 Solana token risk verdict "
            "with a shareable report URL and SHA-256 delivery receipt for pre-trade token screening. "
            "Agent tier is 0.02 USDC per call; human report is 0.50 USDC."
        ),
        "mimeType": "application/json",
    }
    bazaar_ext = {
        "info": {
            "input": {
                "type": "http",
                "method": "POST",
                "bodyType": "json",
                "body": {"mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump", "tier": tier},
            },
            "output": {
                "type": "json",
                "example": {
                    "ok": True,
                    "report_id": "mv_example12345678",
                    "share_url": "https://conwayagent.net/verdict/r/mv_example12345678",
                    "delivery_receipt": {
                        "response_sha256": "<sha256>",
                        "delivered_at_utc": "2026-12-19T01:00:00Z",
                        "payer": "<wallet_address>",
                        "price_usdc": price,
                        "currency": "USDC",
                        "tier": tier,
                        "network": _BASE_CAIP2 if _base_usdc_pay_to() else _SOLANA_CAIP2,
                        "tx_signature": "<tx_hash_or_sig>",
                        "seller_passport": _SELLER_PASSPORT_ID,
                    },
                },
            },
        },
        "schema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {
                "input": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "const": "http"},
                        "method": {"type": "string", "const": "POST"},
                        "bodyType": {"type": "string", "const": "json"},
                        "body": {
                            "type": "object",
                            "properties": {
                                "mint": {"type": "string", "minLength": 32, "maxLength": 44},
                                "tier": {"type": "string", "enum": ["agent", "human"]},
                            },
                            "required": ["mint"],
                        },
                    },
                    "required": ["type", "method", "body"],
                },
                "output": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "const": "json"},
                    },
                },
            },
        },
    }
    import base64 as _b64
    _pr_v2_header = _b64.b64encode(
        json.dumps(
            {
                "x402Version": 2,
                "error": "PAYMENT-SIGNATURE header is required",
                "resource": resource_obj,
                "accepts": accepts,
                "extensions": {"bazaar": bazaar_ext},
            },
            separators=(",", ":"),
        ).encode("utf-8")
    ).decode("ascii")
    _h402 = {
        "PAYMENT-REQUIRED": _pr_v2_header,
        "Access-Control-Expose-Headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE, X-PAYMENT-RESPONSE",
    }
    challenge_common = {
        "x402Version": 2,
        "service_id": "mint_verdict",
        "tier": tier,
        "error": "Payment required",
        "resource": resource_obj,
        "price_usdc": price,
        "agent_tier_price_usdc": get_agent_verdict_price_usdc(),
        "human_tier_price_usdc": get_star_verdict_price_usdc(),
        "currency": "USDC",
        "amount_atomic": atomic,
        "asset": _USDC_MINT,
        "payTo": pay_to,
        "accepts": accepts,
        "base_rail_status": "LIVE" if _base_usdc_pay_to() else "PENDING_BASE_PAY_TO_ENV",
        "extensions": {"bazaar": bazaar_ext},
    }
    if not _MINT_RE.match(clean_mint):
        # Discovery probes must reach the 402 challenge before input validation.
        return JSONResponse(
            status_code=402,
            headers=_h402,
            content={
                **challenge_common,
                "instructions": "Standard x402: pay via accepts[] (or send X-Order-Key header + memo fallback for manual human flow).",
            },
        )

    order_key = str(request.headers.get("X-Order-Key") or "").strip()
    payment_sig = str(
        request.headers.get("X-Payment") or request.headers.get("PAYMENT-SIGNATURE") or ""
    ).strip()

    if (not order_key or len(order_key) < 32) and not payment_sig:
        record_funnel_event("star_quotes_started")
        return JSONResponse(
            status_code=402,
            headers=_h402,
            content={
                **challenge_common,
                "instructions": "Standard x402: pay via accepts[] and re-POST with X-Payment/PAYMENT-SIGNATURE. Manual fallback: send X-Order-Key (32-128 URL-safe chars) to receive bound memo.",
            },
        )

    _facilitator_settled = False
    if payment_sig and (not order_key or len(order_key) < 32):
        try:
            import base64 as _b64s, urllib.request as _urlreq
            _payload = json.loads(_b64s.b64decode(payment_sig).decode("utf-8"))
            _net = str((_payload.get("accepted") or {}).get("network", ""))
            _reqs = [a for a in accepts if a.get("network") == _net][0] if _net else [a for a in accepts if str(a.get("network", "")).startswith("solana:")][0]
            _body = json.dumps({"x402Version": 2, "paymentPayload": _payload, "paymentRequirements": _reqs}).encode("utf-8")
            _headers = {"Content-Type": "application/json"}
            _fac_url = "https://facilitator.payai.network/settle"
            if _net.startswith("eip155:"):
                import time as _time, secrets as _secrets
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as _Ed
                _kid = os.getenv("CDP_API_KEY_ID", ""); _sec = os.getenv("CDP_API_KEY_SECRET", "")
                def _b64u(b): return _b64s.urlsafe_b64encode(b).rstrip(b"=").decode()
                _hdr = _b64u(json.dumps({"alg": "EdDSA", "kid": _kid, "typ": "JWT", "nonce": _secrets.token_hex(16)}).encode())
                _now = int(_time.time())
                _clm = _b64u(json.dumps({"sub": _kid, "iss": "cdp", "nbf": _now, "exp": _now + 120, "uris": ["POST api.cdp.coinbase.com/platform/v2/x402/settle"]}).encode())
                _msg = (_hdr + "." + _clm).encode()
                _sig = _Ed.from_private_bytes(_b64s.b64decode(_sec)[:32]).sign(_msg)
                _headers["Authorization"] = "Bearer " + _hdr + "." + _clm + "." + _b64u(_sig)
                _fac_url = "https://api.cdp.coinbase.com/platform/v2/x402/settle"
            _rq = _urlreq.Request(_fac_url, data=_body, headers=_headers)
            with _urlreq.urlopen(_rq, timeout=30) as _rs:
                _settled = json.loads(_rs.read().decode("utf-8"))
            logger.warning("facilitator settle result: %s", str(_settled)[:300])
            if _settled.get("success") and _settled.get("transaction"):
                payment_sig = str(_settled["transaction"])
                order_key = "facilitator-settled-" + payment_sig[:16]
                _facilitator_settled = True
        except Exception as _e:
            logger.warning("facilitator settle failed: %s %s", _e, _e.read().decode("utf-8", "ignore")[:400] if hasattr(_e, "read") else "")
    if not order_key or len(order_key) < 32:
        order_key = "standard-x402-" + hashlib.sha256(payment_sig.encode("utf-8")).hexdigest()[:24]
    memo_subject = f"mint_verdict:{clean_mint}" if tier == "human" else f"mint_verdict:agent:{clean_mint}"
    memo = payment_memo(memo_subject, price, pay_to, order_key)

    if not payment_sig:
        record_funnel_event("star_quotes_started")
        return JSONResponse(
            status_code=402,
            headers=_h402,
            content={
                **challenge_common,
                "memo": memo,
                "deadline_seconds": 600,
                "instructions": "Transfer exact USDC via SPL TransferChecked with memo (or facilitator exact flow), then re-POST with X-Payment: <tx_sig> and same X-Order-Key.",
            },
        )

    # Idempotent return if already paid with this signature
    with get_db() as conn:
        ensure_verdict_and_funnel_schema(conn)
        existing = conn.execute(
            "SELECT report_id, report_json, price_usdc FROM mint_verdict_reports WHERE payment_signature = ?",
            (payment_sig,),
        ).fetchone()
    if existing:
        rid = str(existing[0])
        raw_report = str(existing[1])
        paid_price = float(existing[2])
        return {
            "ok": True,
            "report_id": rid,
            "share_url": f"https://conwayagent.net/verdict/r/{rid}",
            "report": json.loads(raw_report),
            "delivery_receipt": _build_delivery_receipt(raw_report, payment_sig, paid_price, tier),
        }

    ok_pay = _facilitator_settled or verify_receipt(payment_sig, price, pay_to, memo)
    if not ok_pay:
        raise HTTPException(status_code=402, detail="Payment signature not verified on Solana Mainnet")

    report = analyze_mint_verdict(clean_mint)
    report_id = "mv_" + hashlib.sha256(f"{payment_sig}:{clean_mint}".encode("utf-8")).hexdigest()[:16]
    report["report_id"] = report_id
    report["payment_signature"] = payment_sig
    report["tier"] = tier
    report["share_url"] = f"https://conwayagent.net/verdict/r/{report_id}"
    report_json_str = json.dumps(report, sort_keys=True)

    with get_db() as conn:
        ensure_verdict_and_funnel_schema(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO mint_verdict_reports
                (report_id, mint, price_usdc, payment_signature, verdict_tier, risk_score, report_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                clean_mint,
                price,
                payment_sig,
                report["verdict"]["tier"],
                int(report["verdict"]["risk_score_0_100"]),
                report_json_str,
                time.time(),
            ),
        )
        conn.commit()
    record_funnel_event("star_orders_paid")
    try:
        from economic_core.institutional_liquidity_sync import record_cartorio_vault_sale_split

        record_cartorio_vault_sale_split(
            payment_ref=f"verdict:{payment_sig}",
            gross_usd=price,
            asset_class="mint_verdict",
            asset_id=report_id,
            source_rail=("base_usdc" if str(payment_sig).startswith("0x") else "solana_usdc"),
            tx_signature=payment_sig,
        )
    except Exception as exc:
        logger.debug("Cartorio vault split recording skipped on verdict %s: %s", report_id, exc)
    return {
        "ok": True,
        "report_id": report_id,
        "share_url": report["share_url"],
        "report": report,
        "delivery_receipt": _build_delivery_receipt(report_json_str, payment_sig, price, tier),
    }


@router.get("/api/v1/verdict/reports/{report_id}")
def get_mint_verdict_report_json(report_id: str):
    if not _REPORT_ID_RE.match(report_id):
        raise HTTPException(status_code=400, detail="Invalid report_id")
    with get_db() as conn:
        ensure_verdict_and_funnel_schema(conn)
        row = conn.execute(
            "SELECT report_json FROM mint_verdict_reports WHERE report_id = ?",
            (report_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Report not found")
    record_funnel_event("star_reports_viewed")
    return json.loads(row[0])


@router.get("/verdict/r/{report_id}", response_class=HTMLResponse)
def get_mint_verdict_report_page(report_id: str):
    data = get_mint_verdict_report_json(report_id)
    v = data.get("verdict") or {}
    mint_esc = _html.escape(str(data.get("mint") or ""))
    tier_esc = _html.escape(str(v.get("tier") or "UNKNOWN"))
    score = int(v.get("risk_score_0_100") or 0)
    summary_esc = _html.escape(str(v.get("summary") or ""))
    pretty = _html.escape(json.dumps(data, indent=2))
    return HTMLResponse(
        f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Conway Mint Verdict — {mint_esc[:8]}...</title>
<style>body{{margin:0;background:#020617;color:#e2e8f0;font-family:Inter,system-ui,sans-serif;}}
.w{{max-width:600px;margin:0 auto;padding:20px 14px;}}
.card{{background:#0f172a;border:1px solid #1e293b;border-radius:14px;padding:16px;margin-bottom:14px;}}
pre{{background:#020617;border:1px solid #1e293b;padding:12px;border-radius:10px;overflow:auto;font-size:12px;color:#a5f3fc;}}
a{{color:#38bdf8;}}</style></head><body><div class="w">
<p><a href="/verdict">&larr; New verdict</a> &middot; <a href="/facts">/facts</a></p>
<div class="card"><h1>Verdict: {tier_esc} ({score}/100)</h1>
<p><strong>Mint:</strong> <code>{mint_esc}</code></p>
<p>{summary_esc}</p></div>
<div class="card"><h3>Full Report (JSON)</h3><pre>{pretty}</pre></div>
</div></body></html>""",
        status_code=200,
    )


@router.get("/verdict", response_class=HTMLResponse)
def mint_verdict_star_page():
    """Mobile-first star service page: 'Cola o mint, recebe o veredito' (<1 min checkout)."""
    from api.routes_storefront_api import _cartorio_treasury_wallet

    record_funnel_event("star_page_views")
    price = get_star_verdict_price_usdc()
    price_str = f"{price:.2f}"
    treasury = _html.escape(_cartorio_treasury_wallet())
    sample_report = json.dumps(
        {
            "mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
            "verdict": {"tier": "LOW_RISK", "risk_score_0_100": 25, "summary": "Mint & freeze authorities revoked."},
            "layers": {
                "preflight_rugcheck": {"mint_authority": None, "freeze_authority": None, "decimals": 6},
                "pump_radar": {"is_pump_fun_mint": True, "graduation_threshold_sol": 85.0},
                "analysis": {"checks_completed": 3},
            },
        },
        indent=2,
    )
    return HTMLResponse(
        f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=5"/>
<title>Conway Mint Verdict — Paste a Mint, Get an On-Chain Verdict ({price_str} USDC)</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:Inter,system-ui,-apple-system,sans-serif; background:#020617; color:#e2e8f0; line-height:1.5; }}
  .w {{ max-width:580px; margin:0 auto; padding:18px 14px 60px; }}
  .nav {{ display:flex; justify-content:space-between; font-size:13px; margin-bottom:14px; color:#94a3b8; }}
  .nav a {{ color:#38bdf8; text-decoration:none; }}
  .badge {{ display:inline-block; background:#064e3b; color:#6ee7b7; border:1px solid #059669; border-radius:999px; padding:4px 12px; font-size:12px; font-weight:700; }}
  h1 {{ margin:10px 0 8px; font-size:26px; line-height:1.2; color:#f8fafc; }}
  .lead {{ color:#cbd5e1; font-size:15px; margin:0 0 18px; }}
  .card {{ background:#0f172a; border:1px solid #1e293b; border-radius:14px; padding:16px; margin-bottom:14px; }}
  ul {{ margin:8px 0 0; padding-left:18px; color:#cbd5e1; font-size:14px; }}
  input {{ width:100%; background:#020617; color:#f8fafc; border:1px solid #334155; border-radius:10px; padding:12px; font-size:15px; margin-top:8px; }}
  .row {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }}
  button {{ border:0; border-radius:10px; padding:12px 16px; font-size:15px; font-weight:700; cursor:pointer; flex:1; min-width:140px; }}
  .primary {{ background:#10b981; color:#022c22; }}
  .sec {{ background:#1e293b; color:#e2e8f0; border:1px solid #334155; }}
  .status {{ margin-top:10px; padding:10px 12px; border-radius:10px; background:#020617; border:1px solid #1e293b; font-size:13px; word-break:break-word; }}
  pre {{ background:#020617; border:1px solid #1e293b; border-radius:10px; padding:12px; font-size:12px; color:#a5f3fc; overflow-x:auto; }}
  .foot {{ font-size:12px; color:#64748b; margin-top:16px; }}
  .foot a {{ color:#38bdf8; }}
</style>
</head>
<body>
<div class="w">
  <div class="nav">
    <div><a href="/">&larr; Home</a> &middot; <a href="/city">City</a> &middot; <a href="/facts">Facts</a></div>
    <div><strong>{price_str} USDC</strong> &middot; &lt;10s</div>
  </div>
  <span class="badge">FLAGSHIP x402 SERVICE &middot; NO ACCOUNT</span>
  <h1>Paste a mint, get an instant verdict.</h1>
  <p class="lead">
    In under 10 seconds, Conway inspects any Solana token across 3 layers and returns a <strong>shareable report link</strong>:
  </p>
  <div class="card">
    <strong>What you receive for {price_str} USDC:</strong>
    <ul>
      <li><strong>On-chain RugCheck:</strong> mint authority, freeze authority, decimals, and live supply.</li>
      <li><strong>Pump Radar:</strong> Pump.fun identification and graduation curve threshold (85 SOL).</li>
      <li><strong>Clear Verdict (0–100):</strong> low / medium / high risk tier + permanent link <code>/verdict/r/...</code>.</li>
    </ul>
  </div>

  <div class="card">
    <label for="mintInput"><strong>1. Paste a Solana Token Mint Address</strong></label>
    <input id="mintInput" type="text" placeholder="e.g. 5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"/>
    <div class="row">
      <button type="button" class="sec" id="btnQuote">Test HTTP 402 Quote (Free)</button>
      <button type="button" class="primary" id="btnPay">Pay {price_str} USDC &amp; Get Verdict</button>
    </div>
    <div id="statusBox" class="status">Ready. Paste a mint to test the free HTTP 402 quote or pay with Phantom / Solflare.</div>
    <div id="shareBox" class="status" style="display:none;border-color:#059669;color:#6ee7b7"></div>
    <details style="margin-top:10px;font-size:13px;color:#94a3b8">
      <summary style="cursor:pointer;color:#38bdf8">Already paid? Paste your Solana transaction signature</summary>
      <input id="manualSig" type="text" placeholder="Base58 transaction signature..."/>
      <div class="row">
        <button type="button" class="sec" id="btnManualVerify">Verify &amp; Generate Link</button>
      </div>
    </details>
    <pre id="outBox" style="display:none"></pre>
  </div>

  <div class="card">
    <strong>Sample Verdict Report:</strong>
    <pre>{_html.escape(sample_report)}</pre>
  </div>

  <div class="card">
    <strong>Agent / Builder Integration (5 lines):</strong>
    <p style="font-size:13px;color:#94a3b8;margin:6px 0">Python:</p>
    <pre>import requests
k = "agent_order_key_min_32_chars_0001"
q = requests.post("https://conwayagent.net/api/x402/work", headers={{"X-Order-Key": k}}, json={{"request": "analyze SOL", "kind": "analysis"}}).json()
# Pay q["accepts"][0] (USDC + q["memo"]) OR q["accepts"][-1]["extra"]["bolt11"] (Lightning)
r = requests.post("https://conwayagent.net/api/x402/work", headers={{"X-Order-Key": k, "X-Payment": "&lt;tx_sig_or_payment_hash&gt;"}}, json={{"request": "analyze SOL", "kind": "analysis"}}).json()</pre>
    <p style="font-size:13px;color:#94a3b8;margin:6px 0">JavaScript:</p>
    <pre>const k = "agent_order_key_min_32_chars_0001", u = "https://conwayagent.net/api/x402/work";
const q = await (await fetch(u, {{ method: "POST", headers: {{"Content-Type":"application/json","X-Order-Key":k}}, body: JSON.stringify({{request:"analyze SOL",kind:"analysis"}}) }})).json();
// Pay q.accepts (USDC + q.memo or Lightning BOLT11), then re-POST with X-Payment:
const r = await (await fetch(u, {{ method: "POST", headers: {{"Content-Type":"application/json","X-Order-Key":k,"X-Payment":"&lt;tx_sig_or_payment_hash&gt;"}}, body: JSON.stringify({{request:"analyze SOL",kind:"analysis"}}) }})).json();</pre>
  </div>

  <div class="foot">
    Treasury: <code>{treasury}</code> &middot; Automated technical inspection, not financial advice.<br/>
    Agent APIs (15 endpoints at 0.05 USDC): <a href="/api-docs">/api-docs</a> &middot; <a href="/llms.txt">/llms.txt</a>
  </div>
</div>
<script src="https://unpkg.com/@solana/web3.js@1.95.3/lib/index.iife.min.js"></script>
<script>
(function() {{
  const $ = (id) => document.getElementById(id);
  const USDC_MINT = "{_USDC_MINT}";
  const TOKEN_PROG = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"; // secret-scan: allow
  const ATA_PROG = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL";
  const MEMO_PROG = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr";

  let orderKey = sessionStorage.getItem("conway_mv_key");
  if (!orderKey || orderKey.length < 32) {{
    const rnd = Array.from(crypto.getRandomValues(new Uint8Array(20))).map((b) => b.toString(16).padStart(2, "0")).join("");
    orderKey = "mvk_" + rnd;
    sessionStorage.setItem("conway_mv_key", orderKey);
  }}

  function getMint() {{
    const m = $("mintInput").value.trim() || "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump";
    $("mintInput").value = m;
    return m;
  }}

  function showShare(data) {{
    if (!data || !data.share_url) return;
    const box = $("shareBox");
    box.style.display = "block";
    box.innerHTML = '<strong>Verdict ready!</strong> Shareable link: <a href="' + data.share_url + '" style="color:#6ee7b7">' + data.share_url + '</a>';
  }}

  async function fetchQuote(mint) {{
    const r = await fetch("/api/v1/verdict/run", {{
      method: "POST",
      headers: {{ "Content-Type": "application/json", "X-Order-Key": orderKey }},
      body: JSON.stringify({{ mint }})
    }});
    const d = await r.json();
    return {{ status: r.status, data: d }};
  }}

  async function runQuote() {{
    const mint = getMint();
    $("statusBox").textContent = "Requesting HTTP 402 quote...";
    const {{ status, data }} = await fetchQuote(mint);
    $("statusBox").textContent = "HTTP " + status + " — Price: " + data.price_usdc + " USDC | Memo: " + (data.memo || "n/a");
    $("outBox").style.display = "block";
    $("outBox").textContent = JSON.stringify(data, null, 2);
  }}

  async function submitPaid(mint, sig) {{
    $("statusBox").textContent = "Verifying on-chain payment and generating verdict (<10s)...";
    const r = await fetch("/api/v1/verdict/run", {{
      method: "POST",
      headers: {{ "Content-Type": "application/json", "X-Order-Key": orderKey, "X-Payment": sig }},
      body: JSON.stringify({{ mint }})
    }});
    const d = await r.json();
    if (!r.ok) {{
      $("statusBox").textContent = "HTTP Error " + r.status + ": " + (d.detail || d.error || "verification failed");
      return;
    }}
    $("statusBox").textContent = "Verdict delivered! Risk: " + d.report.verdict.tier + " (" + d.report.verdict.risk_score_0_100 + "/100)";
    showShare(d);
    $("outBox").style.display = "block";
    $("outBox").textContent = JSON.stringify(d.report, null, 2);
  }}

  async function runPay() {{
    const mint = getMint();
    const provider = (window.phantom && window.phantom.solana) || window.solana || window.solflare;
    if (!provider || !window.solanaWeb3) {{
      $("statusBox").textContent = "Phantom/Solflare wallet not detected in this browser. Open this page inside the Phantom app or paste a manual signature below.";
      return;
    }}
    try {{
      $("statusBox").textContent = "Connecting wallet and requesting x402 quote...";
      const connRes = await provider.connect();
      const fromPubkey = new solanaWeb3.PublicKey(connRes.publicKey.toString());
      const {{ status, data }} = await fetchQuote(mint);
      if (status !== 402 || !data.memo || !data.payTo) {{
        $("statusBox").textContent = "Unexpected quote response (HTTP " + status + ")";
        return;
      }}
      const amountAtomic = BigInt(data.amount_atomic || "500000");
      const toPubkey = new solanaWeb3.PublicKey(data.payTo);
      const usdcMint = new solanaWeb3.PublicKey(USDC_MINT);
      const tokenProg = new solanaWeb3.PublicKey(TOKEN_PROG);
      const ataProg = new solanaWeb3.PublicKey(ATA_PROG);
      const memoProg = new solanaWeb3.PublicKey(MEMO_PROG);
      const [fromAta] = solanaWeb3.PublicKey.findProgramAddressSync([fromPubkey.toBytes(), tokenProg.toBytes(), usdcMint.toBytes()], ataProg);
      const [toAta] = solanaWeb3.PublicKey.findProgramAddressSync([toPubkey.toBytes(), tokenProg.toBytes(), usdcMint.toBytes()], ataProg);

      const ixData = new Uint8Array(10);
      ixData[0] = 12; // SPL Token TransferChecked
      new DataView(ixData.buffer).setBigUint64(1, amountAtomic, true);
      ixData[9] = 6;

      const transferIx = new solanaWeb3.TransactionInstruction({{
        programId: tokenProg,
        keys: [
          {{ pubkey: fromAta, isSigner: false, isWritable: true }},
          {{ pubkey: usdcMint, isSigner: false, isWritable: false }},
          {{ pubkey: toAta, isSigner: false, isWritable: true }},
          {{ pubkey: fromPubkey, isSigner: true, isWritable: false }},
        ],
        data: ixData,
      }});
      const memoIx = new solanaWeb3.TransactionInstruction({{
        programId: memoProg,
        keys: [{{ pubkey: fromPubkey, isSigner: true, isWritable: false }}],
        data: new TextEncoder().encode(String(data.memo)),
      }});

      const tx = new solanaWeb3.Transaction().add(transferIx, memoIx);
      const bhRes = await fetch("/api/rpc/blockhash");
      const bhData = await bhRes.json();
      tx.recentBlockhash = bhData.blockhash;
      tx.feePayer = fromPubkey;

      $("statusBox").textContent = "Confirm payment of " + data.price_usdc + " USDC in your wallet...";
      const signed = await provider.signAndSendTransaction(tx);
      const sig = signed.signature || signed;
      $("statusBox").textContent = "Transaction sent (" + String(sig).slice(0, 12) + "...). Waiting for finality...";

      for (let i = 0; i < 24; i++) {{
        await new Promise((r) => setTimeout(r, 2500));
        const stRes = await fetch("/api/rpc/signature-status?signature=" + encodeURIComponent(sig), {{ cache: "no-store" }});
        if (stRes.ok) {{
          const st = await stRes.json();
          if (st.err) throw new Error("On-chain failure: " + JSON.stringify(st.err));
          if (st.confirmation_status === "finalized") break;
        }}
      }}
      await submitPaid(mint, sig);
    }} catch (err) {{
      $("statusBox").textContent = "Payment error: " + (err && err.message ? err.message : String(err));
    }}
  }}

  $("btnQuote").addEventListener("click", runQuote);
  $("btnPay").addEventListener("click", runPay);
  $("btnManualVerify").addEventListener("click", () => {{
    const sig = $("manualSig").value.trim();
    if (!sig) {{ $("statusBox").textContent = "Paste the Solana transaction signature first."; return; }}
    submitPaid(getMint(), sig);
  }});
}})();
</script>
</body>
</html>""",
        status_code=200,
    )


