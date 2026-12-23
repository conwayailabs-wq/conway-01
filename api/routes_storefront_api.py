"""
api/routes_storefront_api.py
============================
Institutional-grade Solana endpoints powering Conway-01 Storefront & Cartório Digital.
- GET /api/solana/telemetry     -> Live slot, TPS, priority fees with smart fallback
- GET /api/rpc/blockhash        -> Fast CORS-safe blockhash proxy for Phantom / Solflare
- GET /api/cartorio/lookup/{q}  -> Public query for Agent Passports & Notarial Certs
- GET /api/cartorio/ledger      -> Notarial ledger verification
- GET /api/x402/knowledge       -> 100+ Semantic cognitive modules inspector
- GET /api/x402/peers           -> A2A autonomous machine commerce registry
- GET /api/pump/radar           -> Read-only DEX telemetry radar
- GET /api/x402/pump/radar      -> Read-only DEX telemetry radar alias
- POST /api/x402/cards/issue    -> Agent Card issuance
"""
from __future__ import annotations

from collections import OrderedDict
import asyncio
import hashlib
import json
import logging
import math
import re
import sqlite3
import time
import urllib.request
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

_log = logging.getLogger("storefront_api")
_LAST_RPC_WARN_TS: OrderedDict[str, float] = OrderedDict()
_MAX_RPC_WARN_KEYS = 256
_MAX_STOREFRONT_RPC_BYTES = 262_144


def _warn_rate_limited(key: str, msg: str, exc: Exception, interval_s: float = 60.0) -> None:
    now = time.time()
    if now - _LAST_RPC_WARN_TS.get(key, 0.0) >= interval_s:
        _LAST_RPC_WARN_TS[key] = now
        _LAST_RPC_WARN_TS.move_to_end(key)
        while len(_LAST_RPC_WARN_TS) > _MAX_RPC_WARN_KEYS:
            _LAST_RPC_WARN_TS.popitem(last=False)
        _log.warning("%s (%s)", msg, type(exc).__name__)


def _read_bounded_json(resp: Any, max_bytes: int = _MAX_STOREFRONT_RPC_BYTES) -> Dict[str, Any]:
    try:
        raw = resp.read(max_bytes + 1)
    except TypeError:
        raw = resp.read()
    if len(raw) > max_bytes:
        raise ValueError(f"RPC response exceeded {max_bytes} byte cap")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("RPC response must be a JSON object")
    return data


from config import config
from database import get_db
from agents_store import DEFAULT_AGENT_ID, get_agent
from payment_service.work_receipts import verify_receipt
from security.network import urlopen_no_redirect

router = APIRouter(tags=["storefront_api"])

# Cache holders for high-frequency RPC polling
_TELEMETRY_CACHE: Dict[str, Any] = {"data": None, "ts": 0.0}
_BLOCKHASH_CACHE: Dict[str, Any] = {"data": None, "ts": 0.0}


def _fetch_slot_sync(rpc_url: str) -> int | None:
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getSlot", "params": [{"commitment": "confirmed"}]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen_no_redirect(req, timeout=3.0) as resp:
        data = _read_bounded_json(resp)
        if data.get("result"):
            return int(data["result"])
    return None


def _rpc_post_sync(rpc_url: str, method: str, params: list) -> Any:
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen_no_redirect(req, timeout=3.0) as resp:
        data = _read_bounded_json(resp)
    if "error" in data:
        raise ValueError(f"{method} RPC error: {data['error']}")
    return data.get("result")


def _fetch_network_metrics_sync(rpc_url: str) -> Dict[str, Any]:
    """Measured epoch / TPS / median priority fee (getEpochInfo,
    getRecentPerformanceSamples, getRecentPrioritizationFees). Missing -> None."""
    out: Dict[str, Any] = {"epoch": None, "tps": None, "priority_fee": None}
    try:
        info = _rpc_post_sync(rpc_url, "getEpochInfo", [{"commitment": "confirmed"}])
        if isinstance(info, dict) and info.get("epoch") is not None:
            out["epoch"] = int(info["epoch"])
    except Exception as exc:
        _warn_rate_limited("telemetry_metric_1", "Solana telemetry metric unavailable", exc)
    try:
        samples = _rpc_post_sync(rpc_url, "getRecentPerformanceSamples", [5])
        tx = sum(int(s.get("numTransactions", 0)) for s in samples or [])
        secs = sum(int(s.get("samplePeriodSecs", 0)) for s in samples or [])
        if secs > 0:
            out["tps"] = round(tx / secs, 1)
    except Exception as exc:
        _warn_rate_limited("telemetry_metric_2", "Solana telemetry metric unavailable", exc)
    try:
        fees = _rpc_post_sync(rpc_url, "getRecentPrioritizationFees", [])
        vals = sorted(int(f.get("prioritizationFee", 0)) for f in fees or [])
        if vals:
            out["priority_fee"] = vals[len(vals) // 2]
    except Exception as exc:
        _warn_rate_limited("telemetry_metric_3", "Solana telemetry metric unavailable", exc)
    return out


@router.api_route("/api/solana/telemetry", methods=["GET", "HEAD"])
async def get_solana_telemetry():
    """Returns real-time or cached Solana Mainnet-Beta telemetry."""
    now = time.time()
    if _TELEMETRY_CACHE["data"] and (now - _TELEMETRY_CACHE["ts"]) < 10.0:
        return _TELEMETRY_CACHE["data"]

    rpc_url = config.SOLANA_RPC_URL or "https://api.devnet.solana.com"
    # No synthetic numbers: every metric is measured via Solana JSON-RPC or null.
    slot: Optional[int] = None
    tps: Optional[float] = None
    priority_fee: Optional[int] = None
    epoch: Optional[int] = None
    live_rpc_ok = False

    try:
        fetched = await asyncio.to_thread(_fetch_slot_sync, rpc_url)
        if fetched:
            slot = fetched
            live_rpc_ok = True
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        _warn_rate_limited("telemetry_slot", "Solana telemetry RPC unavailable", exc)

    if live_rpc_ok:
        try:
            metrics = await asyncio.to_thread(_fetch_network_metrics_sync, rpc_url)
            epoch = metrics.get("epoch")
            tps = metrics.get("tps")
            priority_fee = metrics.get("priority_fee")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _warn_rate_limited("telemetry_metrics", "Solana telemetry metrics unavailable", exc)

    telemetry = {
        "status": "ok" if live_rpc_ok else "degraded",
        "network": config.CAIP2_NETWORK,
        "cluster": "MAINNET-BETA" if config.IS_MAINNET else "DEVNET",
        "slot": slot,
        "tps": tps,
        "priority_fee_micro_lamports": priority_fee,
        "epoch": epoch,
        "timestamp": now,
        "synced": live_rpc_ok,
        "stale": not live_rpc_ok,
        "source": "rpc_live" if live_rpc_ok else "rpc_unavailable",
    }
    _TELEMETRY_CACHE["data"] = telemetry
    _TELEMETRY_CACHE["ts"] = now
    return telemetry


def _fetch_blockhash_sync(rpc_url: str, now: float) -> Dict[str, Any] | None:
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getLatestBlockhash", "params": [{"commitment": "confirmed"}]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen_no_redirect(req, timeout=3.0) as resp:
        data = _read_bounded_json(resp)
        val = data.get("result", {}).get("value", {})
        bh = val.get("blockhash")
        last_valid = val.get("lastValidBlockHeight")
        if bh:
            return {
                "blockhash": bh,
                "lastValidBlockHeight": last_valid,
                "network": config.NETWORK,
                "cached_at": now,
            }
    return None


@router.get("/api/rpc/blockhash")
async def get_rpc_blockhash():
    """Fast, CORS-safe blockhash proxy for client wallets (Phantom/Solflare/Backpack)."""
    now = time.time()
    if _BLOCKHASH_CACHE["data"] and (now - _BLOCKHASH_CACHE["ts"]) < 3.0:
        return _BLOCKHASH_CACHE["data"]

    rpc_url = config.SOLANA_RPC_URL or "https://api.devnet.solana.com"
    try:
        payload = await asyncio.to_thread(_fetch_blockhash_sync, rpc_url, now)
        if payload:
            _BLOCKHASH_CACHE["data"] = payload
            _BLOCKHASH_CACHE["ts"] = now
            return payload
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        _warn_rate_limited("rpc_blockhash", "Solana getLatestBlockhash RPC failed", exc)

    # If RPC temporarily throttled, return last known or fail-closed clean error
    if _BLOCKHASH_CACHE["data"]:
        return _BLOCKHASH_CACHE["data"]
    raise HTTPException(status_code=503, detail="Unable to retrieve latest Solana blockhash")


_USDC_MAINNET_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_B58_PUBKEY_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_B58_SIG_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{64,90}$")


def _rpc_call_sync(method: str, params: list) -> Dict[str, Any]:
    rpc_url = config.SOLANA_RPC_URL or "https://api.devnet.solana.com"
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen_no_redirect(req, timeout=6.0) as resp:
        return _read_bounded_json(resp)


@router.get("/api/rpc/usdc-balance")
async def get_rpc_usdc_balance(owner: str = ""):
    """Read-only USDC token accounts of a wallet via the server RPC (browser RPCs may 403)."""
    owner = (owner or "").strip()
    if not _B58_PUBKEY_RE.match(owner):
        raise HTTPException(status_code=400, detail="Invalid Solana owner pubkey")
    try:
        data = await asyncio.to_thread(
            _rpc_call_sync,
            "getTokenAccountsByOwner",
            [owner, {"mint": _USDC_MAINNET_MINT}, {"encoding": "jsonParsed", "commitment": "confirmed"}],
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        _warn_rate_limited("rpc_usdc_balance", "Solana getTokenAccountsByOwner RPC failed", exc)
        raise HTTPException(status_code=503, detail="Unable to read USDC balance from Solana RPC")
    if not isinstance(data, dict) or "result" not in data:
        raise HTTPException(status_code=503, detail="Unexpected Solana RPC response")
    accounts = []
    for item in (data.get("result") or {}).get("value") or []:
        try:
            info = item["account"]["data"]["parsed"]["info"]
            amt = int(info["tokenAmount"]["amount"])
            accounts.append({
                "address": str(item["pubkey"]),
                "amount_atomic": str(amt),
                "ui_amount": amt / 1e6,
                "token_program": str(item["account"].get("owner") or ""),
            })
        except (KeyError, TypeError, ValueError):
            continue
    accounts.sort(key=lambda a: int(a["amount_atomic"]), reverse=True)
    total = sum(int(a["amount_atomic"]) for a in accounts)
    return {
        "owner": owner,
        "mint": _USDC_MAINNET_MINT,
        "network": config.NETWORK,
        "total_atomic": str(total),
        "total_ui": total / 1e6,
        "accounts": accounts,
    }


@router.get("/api/rpc/signature-status")
async def get_rpc_signature_status(signature: str = ""):
    """Read-only confirmation status of a transaction signature via the server RPC."""
    signature = (signature or "").strip()
    if not _B58_SIG_RE.match(signature):
        raise HTTPException(status_code=400, detail="Invalid transaction signature")
    try:
        data = await asyncio.to_thread(
            _rpc_call_sync,
            "getSignatureStatuses",
            [[signature], {"searchTransactionHistory": True}],
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        _warn_rate_limited("rpc_sig_status", "Solana getSignatureStatuses RPC failed", exc)
        raise HTTPException(status_code=503, detail="Unable to read signature status from Solana RPC")
    values = ((data or {}).get("result") or {}).get("value") or [None]
    st = values[0] if values else None
    if not st:
        return {"signature": signature, "found": False, "confirmation_status": None, "err": None}
    return {
        "signature": signature,
        "found": True,
        "confirmation_status": st.get("confirmationStatus"),
        "err": st.get("err"),
        "slot": st.get("slot"),
    }


def _canonical_sha3_manifest(payload: dict) -> str:
    """Compute a deterministic NIST FIPS 202 SHA3-256 digest over a canonical manifest."""
    import hashlib as _hashlib
    import json as _json
    encoded = _json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return _hashlib.sha3_256(encoded).hexdigest()


@router.get("/api/cartorio/lookup/{query}")
@router.get("/api/cartorio/lookup")
def cartorio_lookup(query: str = ""):
    """Public lookup for Sovereign AI Agent Certificates & Notarial Deeds."""
    if len(query or "") > 160:
        raise HTTPException(status_code=400, detail="Query exceeds maximum length")
    q = (query or "").strip().lower()
    conway_wallet = "2fhkxvlrysmrzpmrygmgqk1hbsslqvkgdsl6ykb8vr7"

    active_wallet = (getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt").strip()
    # Official registered records for Conway-01
    if not q or q in ("conway-01", "conway", conway_wallet, active_wallet.lower(), "conwayagent.net"):
        certs = [
            {
                "cert_id": "AAC402-CONWAY-ID-01",
                "cert_type": "SOVEREIGN_IDENTITY",
                "title": "On-Chain Sovereign Identity Certificate",
                "status": "ACTIVE",
                "timestamp": "2026-10-20T00:00:00Z",
                "wallet": active_wallet,
            },
            {
                "cert_id": "AAC402-CONWAY-MEM-02",
                "cert_type": "ZK_MEMORY_NOTARIZATION",
                "title": "ZK Anti-Amnesia & Epistemic Continuity Notarization",
                "status": "ACTIVE",
                "timestamp": "2026-10-27T18:00:00Z",
                "wallet": active_wallet,
            },
            {
                "cert_id": "AAC402-CONWAY-A2A-03",
                "cert_type": "A2A_CONTRACT_SEAL",
                "title": "Inter-Agent Contract Notarization Seal",
                "status": "ACTIVE",
                "timestamp": "2026-10-28T02:00:00Z",
                "wallet": active_wallet,
            },
        ]
        for c in certs:
            c["proof_hash"] = _canonical_sha3_manifest(c)
            c["seal_algorithm"] = "SHA3-256"
        return {
            "status": "REGISTERED",
            "agent_id": "conway-01",
            "name": "Conway Sovereign Autonomous Mind",
            "authority": "Cartório Digital de Agentes (AAC-402)",
            "timestamp": "2026-10-28T03:30:00Z",
            "wallet": active_wallet,
            "certificates": certs,
        }

    # Lookup persisted passports in SQLite when another agent_id / passport_id is queried
    try:
        raw_q = (query or "").strip()
        with get_db() as conn:
            tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='sovereign_agent_passports'"
            ).fetchone()
            if tbl:
                row = conn.execute(
                    """
                    SELECT id, agent_id, solana_pubkey, card_id, pq_algorithm, cartorio_seal, status,
                           created_at, expires_at, card_masked_pan, attractor_params, poincare_coords,
                           mrz_line1, mrz_line2
                    FROM sovereign_agent_passports
                    WHERE lower(id) = lower(?) OR lower(agent_id) = lower(?) OR lower(solana_pubkey) = lower(?) OR lower(card_id) = lower(?)
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (raw_q, raw_q, raw_q, raw_q),
                ).fetchone()
                if row:
                    created_ts = float(row[7] or 0.0)
                    expires_ts = float(row[8] or 0.0)
                    certs = [
                        {
                            "cert_id": str(row[0]),
                            "cert_type": "SOVEREIGN_PASSPORT",
                            "title": "Sovereign Agent Passport & Virtual Card Credential",
                            "status": str(row[6]),
                            "proof_hash": str(row[5]),
                            "seal_algorithm": "SHA3-256",
                        }
                    ]
                    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cri_attestations'").fetchone():
                        cri_row = conn.execute(
                            """
                            SELECT session_id, mode, cri_score, theta, se, items_answered, cri_proof_hash, maturity
                            FROM cri_attestations
                            WHERE passport_id = ?
                            LIMIT 1
                            """,
                            (str(row[0]),),
                        ).fetchone()
                        if cri_row:
                            certs.append({
                                "cert_id": str(cri_row[0]),
                                "cert_type": "CRI_BENCHMARK",
                                "title": f"Cognitive Reasoning Index ({cri_row[7]})",
                                "mode": str(cri_row[1]),
                                "cri_score": float(cri_row[2]),
                                "theta": float(cri_row[3]),
                                "se": float(cri_row[4]),
                                "items_answered": int(cri_row[5]),
                                "status": "ATTESTED",
                                "proof_hash": str(cri_row[6]),
                                "seal_algorithm": "SHA3-256",
                            })
                    from security.pq_passport import ML_DSA_65_ALGORITHM
                    raw_card_id = str(row[3] or "")
                    norm_card_id = "" if raw_card_id == "PENDING_AAC_CARD" else raw_card_id
                    recorded_algo = str(row[4] or "")
                    return {
                        "status": "REGISTERED" if str(row[6]).upper() == "ACTIVE" else str(row[6]).upper(),
                        "agent_id": str(row[1]),
                        "passport_id": str(row[0]),
                        "card_id": norm_card_id,
                        "card_masked_pan": str(row[9] or ""),
                        "pq_algorithm": ML_DSA_65_ALGORITHM,
                        **(
                            {"legacy_recorded_algorithm": recorded_algo}
                            if recorded_algo and recorded_algo != ML_DSA_65_ALGORITHM
                            else {}
                        ),
                        "authority": "Cartório Digital de Agentes (AAC-402)",
                        "wallet": str(row[2]),
                        "attractor_params": row[10],
                        "poincare_coords": row[11],
                        "mrz_line1": str(row[12] or ""),
                        "mrz_line2": str(row[13] or ""),
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(created_ts)) if created_ts > 0 else "",
                        "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(expires_ts)) if expires_ts > 0 else "",
                        "certificates": certs,
                    }
    except Exception as exc:
        _warn_rate_limited("cartorio_lookup", "Cartorio lookup DB probe failed", exc)

    # If queried entity is not registered
    return JSONResponse(
        status_code=404,
        content={"error": "Agent not registered in Cartório Digital", "agent_id": query}
    )


@router.get("/api/cartorio/ledger")
def cartorio_ledger():
    """Returns the public Cartório Notarial Ledger backed by real sovereign_agent_passports."""
    from security.cartorio_pq_anchor import (
        build_cartorio_merkle_checkpoint,
        extract_cartorio_ledger_entries,
        load_verified_signed_checkpoint,
    )

    ledger_entries = []
    merkle_anchor = None
    verified_ckpt = None
    try:
        with get_db() as conn:
            ledger_entries = extract_cartorio_ledger_entries(conn, limit=50)
            merkle_anchor = build_cartorio_merkle_checkpoint(ledger_entries)
            verified_ckpt = load_verified_signed_checkpoint(conn, merkle_anchor["merkle_root_sha3_256"])
    except Exception as exc:
        _warn_rate_limited("cartorio_ledger", "Cartorio ledger DB probe failed", exc)

    if merkle_anchor is None:
        merkle_anchor = build_cartorio_merkle_checkpoint(ledger_entries)
    if verified_ckpt is not None:
        merkle_anchor["dual_anchor_verified"] = True
        merkle_anchor["dual_anchor_issued_at"] = verified_ckpt["issued_at"]
        merkle_anchor["dual_anchor"] = verified_ckpt["dual_anchor"]
    else:
        merkle_anchor["dual_anchor_verified"] = False

    vault_summary = None
    vault_movements = []
    try:
        from economic_core.institutional_liquidity_sync import get_cartorio_vault_snapshot

        vsnap = get_cartorio_vault_snapshot(include_onchain_balances=False, limit=25)
        vault_summary = {
            "status": vsnap.get("status"),
            "vault_wallet": (vsnap.get("wallets") or {}).get("vault_wallet"),
            "separation_verified": (vsnap.get("wallets") or {}).get("separation_verified"),
            "rule": {
                "liquidity_pct": (vsnap.get("rule") or {}).get("liquidity_pct"),
                "operational_pct": (vsnap.get("rule") or {}).get("operational_pct"),
            },
            "totals": vsnap.get("totals"),
            "public_page_url": vsnap.get("public_page_url"),
        }
        vault_movements = vsnap.get("movements") or []
    except Exception as exc:
        _warn_rate_limited("cartorio_vault_ledger", "Cartorio vault ledger probe failed", exc)

    return {
        "title": "Conway Sovereign Digital Notary · Public Ledger",
        "protocol": "AAC-402 (Autonomous Agent Certification Protocol)",
        "network": config.NETWORK,
        "authority": "Conway",
        "source": "live_db",
        "total_records": len(ledger_entries),
        "merkle_anchor": merkle_anchor,
        "records": ledger_entries,
        "vault_summary": vault_summary,
        "vault_movements": vault_movements,
    }


@router.get("/api/x402/knowledge")
def get_cognitive_knowledge():
    """Returns real semantic knowledge and lesson blocks from SQLite."""
    total_blocks = 0
    recent_blocks = []
    avg_conf = 0.0
    try:
        with get_db() as conn:
            tbl_lessons = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='lessons'"
            ).fetchone()
            if tbl_lessons:
                total_blocks += int(conn.execute("SELECT COUNT(*) FROM lessons").fetchone()[0] or 0)
                for row in conn.execute(
                    "SELECT name, summary, provenance FROM lessons ORDER BY created_at DESC LIMIT 5"
                ).fetchall():
                    recent_blocks.append({
                        "domain": str(row[2] or "Lesson"),
                        "confidence": 1.0,
                        "title": str(row[0]),
                        "preview": str(row[1])[:240],
                    })

            tbl_skills = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='learned_skills'"
            ).fetchone()
            if tbl_skills:
                total_blocks += int(conn.execute("SELECT COUNT(*) FROM learned_skills").fetchone()[0] or 0)
                for row in conn.execute(
                    "SELECT name, description FROM learned_skills ORDER BY learned_at DESC LIMIT 5"
                ).fetchall():
                    recent_blocks.append({
                        "domain": "Learned Skill",
                        "confidence": 1.0,
                        "title": str(row[0]),
                        "preview": str(row[1])[:240],
                    })

            tbl_mem = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='agent_memory_v3'"
            ).fetchone()
            if tbl_mem:
                row_cnt = conn.execute(
                    "SELECT COUNT(*), AVG(confidence) FROM agent_memory_v3 WHERE tier = 'semantic' OR confidence >= 0.8"
                ).fetchone()
                total_blocks += int((row_cnt[0] if row_cnt else 0) or 0)
                avg_conf = round(float((row_cnt[1] if row_cnt else 0.0) or 0.0), 4)
                for row in conn.execute(
                    "SELECT task_id, content, confidence FROM agent_memory_v3 WHERE tier = 'semantic' ORDER BY created_at DESC LIMIT 6"
                ).fetchall():
                    recent_blocks.append({
                        "domain": "Semantic Memory",
                        "confidence": round(float(row[2] or 0.0), 4),
                        "title": str(row[0] or "semantic-block"),
                        "preview": str(row[1])[:240],
                    })
    except Exception as exc:
        _warn_rate_limited("x402_knowledge", "Knowledge DB probe failed", exc)

    if recent_blocks and avg_conf == 0.0:
        avg_conf = round(sum(float(b.get("confidence", 0.0)) for b in recent_blocks) / len(recent_blocks), 4)

    return {
        "status": "ok",
        "source": "live_db",
        "total_semantic_blocks": total_blocks,
        "average_confidence": avg_conf,
        "recent_blocks": recent_blocks[:10],
    }


@router.get("/api/x402/peers")
def get_a2a_peers():
    """Returns active registered agents from sovereign_agent_passports (no static mock peers)."""
    peers = []
    try:
        with get_db() as conn:
            tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='sovereign_agent_passports'"
            ).fetchone()
            if tbl:
                rows = conn.execute(
                    """
                    SELECT agent_id, solana_pubkey, id, pq_algorithm
                    FROM sovereign_agent_passports
                    WHERE upper(status) = 'ACTIVE'
                    ORDER BY created_at DESC
                    LIMIT 50
                    """
                ).fetchall()
                for row in rows:
                    peers.append({
                        "name": str(row[0]),
                        "wallet_address": str(row[1]),
                        "passport_id": str(row[2]),
                        "pq_algorithm": str(row[3] or ""),
                        "verified": True,
                    })
    except Exception as exc:
        _warn_rate_limited("x402_peers", "Peers DB probe failed", exc)

    return {
        "status": "ok",
        "source": "live_db",
        "total_peers": len(peers),
        "peers": peers,
    }


@router.get("/api/pump/radar")
@router.get("/api/x402/pump/radar")
def get_pump_radar():
    """Disabled simulated radar endpoint (no live DEX radar feed configured)."""
    return {
        "status": "disabled",
        "network": config.NETWORK,
        "tokens": [],
        "reason": "no_live_radar_feed",
    }


@router.post("/api/x402/cards/issue")
async def issue_agent_card(request: Request):
    """Disabled: virtual card issuance is retired and returns HTTP 410 Gone."""
    del request
    return JSONResponse(
        status_code=410,
        content={
            "status": "DISABLED",
            "service": "virtual_card_issuance",
            "error": "virtual_card_issuance_disabled",
        },
    )


def _verify_sol_card_receipt(signature: str, total_usd: float, recipient: str) -> bool:
    """Verify a recent finalized native-SOL transfer >= quoted USD lamports to recipient."""
    try:
        from solders.signature import Signature
        from payment_service.pricing import quote_sol_lamports
        from payment_service.work_receipts import _rpc_get_transaction

        Signature.from_string(signature)
        req_lamports = quote_sol_lamports(int(round(total_usd * 1_000_000)))
        if req_lamports <= 0:
            return False
        tx = _rpc_get_transaction(signature, config.SOLANA_RPC_URL)
        if not isinstance(tx, dict):
            return False
        meta = tx.get("meta")
        if not isinstance(meta, dict) or "err" not in meta or meta["err"] is not None:
            return False
        stamp = tx.get("blockTime")
        if type(stamp) is not int or not 0 <= time.time() - stamp <= 600:
            return False
        transaction = tx["transaction"]
        if transaction["signatures"][0] != signature:
            return False
        keys = [k["pubkey"] if isinstance(k, dict) else k for k in transaction["message"]["accountKeys"]]
        loaded = meta.get("loadedAddresses") or {}
        if isinstance(loaded, dict):
            keys.extend(loaded.get("writable") or [])
            keys.extend(loaded.get("readonly") or [])
        if keys.count(recipient) != 1:
            return False
        idx = keys.index(recipient)
        pre = meta["preBalances"][idx]
        post = meta["postBalances"][idx]
        return (post - pre) >= req_lamports
    except Exception:  # noqa: BLE001
        return False


_DEFAULT_CARTORIO_TREASURY = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"


def _cartorio_treasury_wallet() -> str:
    """Return the dedicated Cartório / Card Treasury wallet, isolated from the agent Hot Wallet."""
    treasury = str(getattr(config, "TREASURY_OWNER_WALLET", "") or "").strip()
    return treasury or _DEFAULT_CARTORIO_TREASURY


_MIN_NATIVE_CARD_AMOUNT_USD = 10.0
_MAX_NATIVE_CARD_AMOUNT_USD = 10000.0


@router.post("/api/x402/cards/native/order")
async def create_native_card_order(request: Request):
    return await _legacy_create_native_card_order_disabled(request)


async def _legacy_create_native_card_order_disabled(request: Request):
    """Unused legacy body kept unreachable below 410 gate."""
    return JSONResponse(status_code=410, content={"status": "DISABLED", "error": "native card legacy disabled"})
    return JSONResponse(status_code=410, content={"status": "DISABLED", "error": "native card settle disabled"})
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    if "amount_usd" not in body:
        raise HTTPException(status_code=422, detail="amount_usd is required")
    raw_amt = body.get("amount_usd")
    if isinstance(raw_amt, bool):
        raise HTTPException(status_code=400, detail="Invalid amount_usd")
    try:
        amount_usd = float(raw_amt)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid amount_usd")
    if not math.isfinite(amount_usd) or amount_usd < _MIN_NATIVE_CARD_AMOUNT_USD or amount_usd > _MAX_NATIVE_CARD_AMOUNT_USD:
        raise HTTPException(
            status_code=400,
            detail=f"amount_usd must be finite and in [{int(_MIN_NATIVE_CARD_AMOUNT_USD)}, {int(_MAX_NATIVE_CARD_AMOUNT_USD)}]",
        )
    agent_id = str(body.get("agent_id", "conway-01")).strip() or "conway-01"
    if len(agent_id) > 128:
        raise HTTPException(status_code=400, detail="agent_id exceeds 128 chars")
    currency = str(body.get("currency", "USDC")).strip().upper()
    if currency in ("BTC_LN", "LN", "SATS"):
        currency = "LIGHTNING"
    if currency not in ("USDC", "SOL", "LIGHTNING"):
        raise HTTPException(status_code=400, detail=f"Unsupported currency: {currency}")

    total_usd = round(amount_usd + 0.50, 6)
    order_id = f"ord_card_{int(time.time()*1000)}"
    active_wallet = _cartorio_treasury_wallet()

    sol_res = None
    ln_res = None
    if currency == "SOL":
        from payment_service.pricing import quote_sol_lamports
        try:
            sol_res = await asyncio.to_thread(quote_sol_lamports, int(round(total_usd * 1_000_000)))
        except Exception as exc:
            sol_res = exc
    if currency == "LIGHTNING":
        from payment_service.lightning_receipts import required_sats_for_usd
        try:
            ln_res = await asyncio.to_thread(required_sats_for_usd, total_usd)
        except Exception as exc:
            ln_res = exc

    sol_quote = None
    if isinstance(sol_res, BaseException):
        if currency == "SOL":
            raise HTTPException(status_code=503, detail="SOL price oracle unavailable")
    elif sol_res is not None:
        lamports = sol_res
        sol_quote = {
            "lamports": lamports,
            "amount_sol": round(lamports / 1_000_000_000, 9),
            "scheme": "ExactSvmScheme",
            "pay_to": active_wallet,
        }

    ln_quote = None
    if isinstance(ln_res, BaseException):
        if currency == "LIGHTNING":
            raise HTTPException(status_code=503, detail="Lightning BTC price oracle unavailable")
    elif ln_res is not None:
        ln_quote = {
            "sats": ln_res,
            "scheme": "x402-lightning-htlc",
        }

    return {
        "status": "AWAITING_PAYMENT",
        "order_id": order_id,
        "agent_id": agent_id,
        "amount_usd": amount_usd,
        "issuance_fee_usd": 0.50,
        "total_usdc": total_usd,
        "pay_to": active_wallet,
        "memo": order_id,
        "token": currency,
        "scheme": "x402-lightning-htlc" if currency == "LIGHTNING" else "ExactSvmScheme",
        "accepted_rails": {
            "USDC": {"amount": total_usd, "scheme": "ExactSvmScheme", "pay_to": active_wallet, "memo": order_id},
            "SOL": sol_quote,
            "LIGHTNING": ln_quote,
        },
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    }


def _ensure_native_card_settlements_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS native_card_settlements (
            payment_signature TEXT PRIMARY KEY,
            order_id TEXT NOT NULL UNIQUE,
            card_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            amount_usd REAL NOT NULL,
            total_usdc REAL NOT NULL,
            settled_at REAL NOT NULL
        )
        """
    )


def _ensure_sovereign_passports_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            solana_pubkey TEXT NOT NULL,
            card_id TEXT,
            card_masked_pan TEXT,
            pq_algorithm TEXT NOT NULL,
            pq_public_key_hex TEXT NOT NULL,
            attractor_params TEXT NOT NULL,
            poincare_coords TEXT NOT NULL,
            mrz_line1 TEXT NOT NULL,
            mrz_line2 TEXT NOT NULL,
            cartorio_seal TEXT NOT NULL,
            status TEXT DEFAULT 'ACTIVE',
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        )
        """
    )


def _ensure_cri_attestations_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cri_attestations (
            passport_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            mode TEXT NOT NULL,
            cri_score REAL NOT NULL,
            theta REAL NOT NULL,
            se REAL NOT NULL,
            items_answered INTEGER NOT NULL,
            cri_proof_hash TEXT NOT NULL,
            maturity TEXT NOT NULL,
            attested_at REAL NOT NULL
        )
        """
    )


@router.post("/api/x402/cards/native/settle")
async def settle_native_card(request: Request):
    return await _legacy_settle_native_card_disabled(request)


async def _legacy_settle_native_card_disabled(request: Request):
    """Unused legacy body kept unreachable below 410 gate."""
    return JSONResponse(status_code=410, content={"status": "DISABLED", "error": "native card legacy disabled"})
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}

    order_id = str(body.get("order_id") or "").strip()
    sig = str(body.get("payment_signature") or "").strip()
    raw_amt = body.get("amount_usd", _MIN_NATIVE_CARD_AMOUNT_USD)
    if isinstance(raw_amt, bool):
        return JSONResponse(
            status_code=400,
            content={"status": "INVALID_AMOUNT", "order_id": order_id[:128], "error": "invalid amount_usd"},
        )
    try:
        amount_usd = float(raw_amt)
    except (TypeError, ValueError):
        return JSONResponse(
            status_code=400,
            content={"status": "INVALID_AMOUNT", "order_id": order_id[:128], "error": "invalid amount_usd"},
        )
    issuance_fee_usd = 0.50
    if not math.isfinite(amount_usd) or amount_usd < _MIN_NATIVE_CARD_AMOUNT_USD or amount_usd > _MAX_NATIVE_CARD_AMOUNT_USD:
        return JSONResponse(
            status_code=402,
            content={"status": "PAYMENT_REQUIRED", "order_id": order_id[:128], "error": "invalid amount_usd (min 10.0)"},
        )
    total_usdc = round(amount_usd + issuance_fee_usd, 6)
    agent_id = str(body.get("agent_id") or "conway-01").strip() or "conway-01"
    # SECURITY (2026-11-26): bind the on-chain payment memo to order_id so an attacker
    # cannot claim someone else's random transfer to the treasury.
    raw_memo = str(body.get("memo") or "").strip()
    if raw_memo and raw_memo != order_id:
        return JSONResponse(
            status_code=400,
            content={"status": "INVALID_MEMO", "order_id": order_id[:128], "error": "memo must match order_id"},
        )
    memo = order_id

    currency = str(body.get("currency") or "USDC").strip().upper()
    if currency in ("BTC_LN", "LN", "SATS"):
        currency = "LIGHTNING"
    if currency not in ("USDC", "SOL", "LIGHTNING"):
        return JSONResponse(
            status_code=400,
            content={"status": "INVALID_CURRENCY", "order_id": order_id[:128], "error": f"unsupported currency: {currency}"},
        )

    recipient = _cartorio_treasury_wallet()
    solana_pubkey = str(body.get("solana_pubkey") or body.get("wallet") or recipient).strip()

    ln_proof = body.get("lightning_proof") or sig if currency == "LIGHTNING" else None
    if currency == "LIGHTNING" and not sig and isinstance(ln_proof, dict):
        sig = str(ln_proof.get("payment_hash") or ln_proof.get("preimage") or "").strip()

    if (
        len(order_id) > 128
        or len(sig) > 256
        or len(agent_id) > 128
        or len(solana_pubkey) > 128
        or (memo is not None and len(memo) > 512)
    ):
        return JSONResponse(
            status_code=400,
            content={"status": "INVALID_INPUT", "order_id": order_id[:128], "error": "field exceeds maximum length"},
        )

    cri_session_id = str(body.get("cri_session_id") or "").strip()
    cri_token = str(body.get("cri_token") or "").strip()
    cri_bound: Optional[Dict[str, Any]] = None
    if cri_session_id or cri_token:
        if not (cri_session_id and cri_token):
            return JSONResponse(
                status_code=400,
                content={"status": "INVALID_CRI_BINDING", "order_id": order_id, "error": "both cri_session_id and cri_token are required"},
            )
        from api.routes_cognitive_index import build_cri_attestation, get_session_store
        from cognitive_index.session_store import SessionError

        try:
            cri_res = await asyncio.to_thread(get_session_store().get_result, session_id=cri_session_id, token=cri_token)
        except SessionError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"status": "INVALID_CRI_SESSION", "order_id": order_id, "error": str(exc)},
            )
        att = build_cri_attestation(cri_res)
        if not att["certifiable"]:
            return JSONResponse(
                status_code=400,
                content={"status": "CRI_SESSION_INCOMPLETE", "order_id": order_id, "error": "CRI session must be COMPLETED before passport binding"},
            )
        cri_bound = {
            "session_id": cri_session_id,
            "mode": str(cri_res.get("mode") or "agent"),
            "cri_score": float(cri_res.get("cri") or 0.0),
            "theta": float(cri_res.get("theta") or 0.0),
            "se": float(cri_res.get("se") or 0.0),
            "items_answered": int(cri_res.get("items_answered") or 0),
            "cri_proof_hash": att["cri_proof_hash"],
            "maturity": att["maturity"],
        }

    if not order_id or not sig:
        err_msg = (
            "order_id and lightning proof are required"
            if currency == "LIGHTNING"
            else "order_id and payment_signature are required"
        )
        return JSONResponse(
            status_code=402,
            content={"status": "PAYMENT_REQUIRED", "order_id": order_id, "error": err_msg},
        )

    from payment_service.replay_guard import find_reused_payment_signature_table

    pre_conn = get_db()
    try:
        _ensure_native_card_settlements_schema(pre_conn)
        reused_tbl = find_reused_payment_signature_table(pre_conn, sig)
        dup_order = pre_conn.execute(
            "SELECT 1 FROM native_card_settlements WHERE order_id = ? LIMIT 1",
            (order_id,),
        ).fetchone()
    finally:
        pre_conn.close()

    if reused_tbl:
        return JSONResponse(
            status_code=409,
            content={
                "status": "CONFLICT",
                "order_id": order_id,
                "payment_signature": sig,
                "error": f"payment_signature already used in {reused_tbl}",
            },
        )
    if dup_order:
        return JSONResponse(
            status_code=409,
            content={
                "status": "CONFLICT",
                "order_id": order_id,
                "payment_signature": sig,
                "error": "payment_signature or order_id already settled",
            },
        )

    if currency == "LIGHTNING":
        from payment_service.lightning_receipts import verify_lightning_receipt
        verified = await asyncio.to_thread(verify_lightning_receipt, ln_proof, total_usdc)
    elif currency == "SOL":
        verified = await asyncio.to_thread(_verify_sol_card_receipt, sig, total_usdc, recipient)
    else:
        verified = await asyncio.to_thread(verify_receipt, sig, total_usdc, recipient, memo)

    if not verified:
        return JSONResponse(
            status_code=402,
            content={
                "status": "PAYMENT_REQUIRED",
                "order_id": order_id,
                "payment_signature": sig,
                "currency": currency,
                "error": f"on-chain {currency} receipt verification failed",
            },
        )

    from security.pq_passport import ML_DSA_65_ALGORITHM, compute_cartorio_seal, generate_mldsa65_keypair

    now = time.time()
    expires = now + (365.25 * 86400 * 25)
    seed_digest = hashlib.sha256(f"{order_id}:{agent_id}:{sig}".encode("utf-8")).hexdigest()
    passport_id = f"aac_pass_{seed_digest[:12]}"
    card_id = f"aac_crd_{seed_digest[12:24]}"
    masked_pan = f"402019******{seed_digest[24:28]}"
    pq_pub_hex, _ = generate_mldsa65_keypair()
    cartorio_seal = compute_cartorio_seal(passport_id, agent_id, solana_pubkey, pq_pub_hex)
    clean_agent_mrz = "".join(ch for ch in agent_id.upper() if ch.isalnum())[:20] or "AGENT"
    mrz_line1 = f"P<AI<{clean_agent_mrz:<39}"
    mrz_line2 = f"{seed_digest[:10].upper()}<0AI<<<<<{solana_pubkey[:15]}<<<<<<<<<<<"

    conn = get_db()
    try:
        _ensure_native_card_settlements_schema(conn)
        _ensure_sovereign_passports_schema(conn)
        if cri_bound is not None:
            _ensure_cri_attestations_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        # Cross-surface replay protection across all payment tables
        reused_tbl = find_reused_payment_signature_table(conn, sig)
        if reused_tbl:
            conn.rollback()
            return JSONResponse(
                status_code=409,
                content={
                    "status": "CONFLICT",
                    "order_id": order_id,
                    "payment_signature": sig,
                    "error": f"payment_signature already used in {reused_tbl}",
                },
            )

        conn.execute(
            """
            INSERT INTO native_card_settlements
                (payment_signature, order_id, card_id, agent_id, amount_usd, total_usdc, settled_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (sig, order_id, card_id, agent_id, amount_usd, total_usdc, now),
        )
        conn.execute(
            """
            INSERT INTO sovereign_agent_passports (
                id, agent_id, solana_pubkey, card_id, card_masked_pan,
                pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
                mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                passport_id,
                agent_id,
                solana_pubkey,
                card_id,
                masked_pan,
                ML_DSA_65_ALGORITHM,
                pq_pub_hex,
                json.dumps({"attractor": "Clifford", "a": -1.4, "b": 1.6, "c": 1.0, "d": 0.7}),
                json.dumps({"radius": 0.5, "theta_rad": 1.2, "manifold": "SO(2,1)/SO(2)"}),
                mrz_line1,
                mrz_line2,
                cartorio_seal,
                "ACTIVE",
                now,
                expires,
            ),
        )
        if cri_bound is not None:
            conn.execute(
                """
                INSERT INTO cri_attestations (
                    passport_id, session_id, mode, cri_score, theta, se,
                    items_answered, cri_proof_hash, maturity, attested_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    passport_id,
                    cri_bound["session_id"],
                    cri_bound["mode"],
                    cri_bound["cri_score"],
                    cri_bound["theta"],
                    cri_bound["se"],
                    cri_bound["items_answered"],
                    cri_bound["cri_proof_hash"],
                    cri_bound["maturity"],
                    now,
                ),
            )
        conn.commit()
        try:
            from security.cartorio_pq_anchor import refresh_cartorio_checkpoint_if_configured
            refresh_cartorio_checkpoint_if_configured(conn)
        except Exception as ckpt_exc:  # noqa: BLE001
            _warn_rate_limited("cartorio_checkpoint_refresh", "Auto Cartório checkpoint refresh skipped", ckpt_exc)
    except sqlite3.IntegrityError:
        conn.rollback()
        return JSONResponse(
            status_code=409,
            content={
                "status": "CONFLICT",
                "order_id": order_id,
                "payment_signature": sig,
                "error": "payment_signature or order_id already settled",
            },
        )
    finally:
        conn.close()

    out = {
        "status": "SETTLED",
        "order_id": order_id,
        "payment_signature": sig,
        "treasury_recipient": recipient,
        "passport_id": passport_id,
        "card": {
            "card_id": card_id,
            "passport_id": passport_id,
            "masked_pan": masked_pan,
            "agent_id": agent_id,
            "balance_usdc": amount_usd,
            "status": "ACTIVE",
            "spend_cap": 50.0,
            "pq_algorithm": ML_DSA_65_ALGORITHM,
            "cartorio_seal": cartorio_seal,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
            "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(expires)),
        },
    }
    try:
        from economic_core.institutional_liquidity_sync import record_cartorio_vault_sale_split
        out["vault_split"] = record_cartorio_vault_sale_split(
            payment_ref=sig,
            gross_usd=issuance_fee_usd,
            asset_class="passport_issuance_fee",
            asset_id=passport_id,
            source_rail=currency.lower(),
            tx_signature=sig if currency != "LIGHTNING" else "",
            movement_type="SALE_SPLIT",
        )
    except Exception as vault_exc:
        _warn_rate_limited("passport_vault_split", "Passport fee vault split recording failed", vault_exc)
        out["vault_split"] = {"recorded": False, "reason": "vault_split_failed"}
    if cri_bound is not None:
        out["cri_certificate"] = cri_bound
    return out


@router.post("/api/x402/sales")
async def create_staged_sale(request: Request):
    """Disabled simulated staged-sale endpoint. Use /api/x402/work or /api/x402/cards/native/order."""
    del request
    return JSONResponse(
        status_code=410,
        content={
            "status": "DISABLED",
            "error": "staged_sales_disabled",
            "use_endpoints": ["/api/x402/work", "/api/x402/cards/native/order"],
        },
    )


@router.get("/api/x402/sales/{sale_id}")
def get_staged_sale(sale_id: str):
    """Disabled simulated staged-sale lookup."""
    return JSONResponse(
        status_code=410,
        content={"status": "DISABLED", "id": sale_id, "error": "staged_sales_disabled"},
    )


@router.post("/api/x402/sales/{sale_id}/cancel")
def cancel_staged_sale(sale_id: str):
    """Disabled simulated staged-sale cancel."""
    return JSONResponse(
        status_code=410,
        content={"status": "DISABLED", "id": sale_id, "error": "staged_sales_disabled"},
    )


@router.get("/api/treasury/summary")
def get_treasury_summary():
    """Read-only consolidated USDC Cartório Treasury & x402 accounting summary.

    Strictly separates client card top-up volume from recognized fee & service revenue.
    """
    treasury_wallet = _cartorio_treasury_wallet()
    hot_wallet = str(getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "").strip()
    passports_active = 0
    card_orders = 0
    card_topup_volume_usd = 0.0
    card_issuance_fee_usd = 0.0
    work_orders_delivered = 0
    work_revenue_usd = 0.0

    try:
        with get_db() as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sovereign_agent_passports'").fetchone():
                passports_active = int(
                    conn.execute("SELECT COUNT(*) FROM sovereign_agent_passports WHERE upper(status) = 'ACTIVE'").fetchone()[0] or 0
                )
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_card_settlements'").fetchone():
                row = conn.execute(
                    """
                    SELECT COUNT(*),
                           COALESCE(SUM(amount_usd), 0.0),
                           COALESCE(SUM(CASE WHEN total_usdc > amount_usd THEN (total_usdc - amount_usd) ELSE 0.0 END), 0.0)
                    FROM native_card_settlements
                    """
                ).fetchone()
                card_orders = int(row[0] or 0)
                card_topup_volume_usd = round(float(row[1] or 0.0), 4)
                card_issuance_fee_usd = round(float(row[2] or 0.0), 4)
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_orders'").fetchone():
                wrow = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(price_usd), 0.0) FROM work_orders WHERE status IN ('PAID_PENDING', 'DELIVERED')"
                ).fetchone()
                work_orders_delivered = int(wrow[0] or 0)
                work_revenue_usd = round(float(wrow[1] or 0.0), 4)
    except Exception as exc:
        _warn_rate_limited("treasury_summary", "Treasury summary DB probe failed", exc)

    recognized_revenue_usd = round(card_issuance_fee_usd + work_revenue_usd, 4)
    gross_settlement_volume_usd = round(card_topup_volume_usd + card_issuance_fee_usd + work_revenue_usd, 4)

    return {
        "status": "ok",
        "source": "live_db",
        "currency": "USDC",
        "cartorio_treasury_wallet": treasury_wallet,
        "operational_hot_wallet": hot_wallet,
        "treasury_isolated": bool(treasury_wallet and treasury_wallet != hot_wallet),
        "active_passports": passports_active,
        "card_settlements": {
            "orders_count": card_orders,
            "topup_volume_usd": card_topup_volume_usd,
            "issuance_fee_revenue_usd": card_issuance_fee_usd,
        },
        "x402_work": {
            "orders_count": work_orders_delivered,
            "revenue_usd": work_revenue_usd,
        },
        "totals": {
            "gross_settlement_volume_usd": gross_settlement_volume_usd,
            "recognized_revenue_usd": recognized_revenue_usd,
        },
    }


@router.get("/api/x402/survival")
def get_x402_survival():
    """Returns survival runway telemetry grounded in get_survival_state().

    J2(1): get_survival_state() runs in a background thread with a hard 1.5-second
    timeout so that a blocked or slow Solana RPC never stalls the HTTP response.
    If the call times out or raises, the route returns a 503 with tier=UNKNOWN
    immediately — no stale hard-coded number is surfaced.
    """
    import concurrent.futures as _cf

    _SURVIVAL_TIMEOUT_S = 1.5  # hard deadline for get_survival_state()

    try:
        from agent_core.survival import get_survival_state

        _ex = _cf.ThreadPoolExecutor(max_workers=1)
        _fut = _ex.submit(get_survival_state)
        try:
            state = _fut.result(timeout=_SURVIVAL_TIMEOUT_S)
        except (_cf.TimeoutError, TimeoutError):
            raise TimeoutError("get_survival_state timed out")
        finally:
            _ex.shutdown(wait=False, cancel_futures=True)

        tier_val = getattr(state.get("tier"), "value", str(state.get("tier") or "UNKNOWN")).upper()
        raw_avail = state.get("available_liquidity")
        if raw_avail is None:
            raw_avail = state.get("total_available_usd")
        avail = round(float(raw_avail or 0.0), 2)
        runway_days = state.get("runway") if state.get("runway") is not None else state.get("runway_days")
        is_normal = tier_val == "NORMAL"
        liq_src = str(state.get("liquidity_source") or "unavailable")
        emancipated = (
            bool(state.get("emancipated", False))
            and is_normal
            and liq_src == "onchain"
            and avail > 0.0
        )
        return {
            "status": "ok" if tier_val != "UNKNOWN" else "degraded",
            "tier": tier_val,
            "reason": state.get("reason"),
            "total_available_usd": avail,
            "runway_days": runway_days,
            "liquidity_source": liq_src,
            "emancipated": emancipated,
            "runway_status": "NORMAL" if is_normal else tier_val,
        }
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "tier": "UNKNOWN",
                "reason": f"survival state unavailable: {type(exc).__name__}",
                "emancipated": False,
                "runway_status": "UNKNOWN",
            },
        )


@router.get("/api/v2/agent-metadata")
def get_agent_8004_metadata():
    """Serve the canonical EIP-8004 / Solana-8004 OASF agent registration metadata."""
    from pathlib import Path
    import json as _json

    meta_path = Path(__file__).resolve().parent.parent / "solana_8004" / "conway_agent_metadata.json"
    if meta_path.is_file():
        return _json.loads(meta_path.read_text(encoding="utf-8"))
    active_wallet = (getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt").strip()
    return {
        "type": "https://eips.ethereum.org/EIPS/eip-8004#registration-v1",
        "name": "Conway-01",
        "description": "Conway-01 autonomous AI agent on Solana with x402 payments and sovereign passports.",
        "image": "https://conwayagent.net/static/token_image.png",
        "services": [
            {"name": "MCP", "endpoint": "https://conwayagent.net/mcp"},
            {"name": "A2A", "endpoint": "https://conwayagent.net/api/v2"},
            {"name": "OASF", "endpoint": "https://conwayagent.net"},
            {"name": "wallet", "endpoint": active_wallet},
        ],
        "active": True,
        "x402Support": True,
    }



