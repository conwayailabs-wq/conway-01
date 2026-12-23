"""
payment_service/x402_exact.py
=============================
Standard x402 `exact` payments on Solana (coinbase/x402
specs/schemes/exact/scheme_exact_svm.md), so any spec client can buy work
without Conway's custom X-Order-Key protocol.

The client sends a partially-signed USDC TransferChecked. A facilitator
co-signs it as fee payer and submits it. Conway NEVER signs or broadcasts:
  1. check_transaction: the transfer pays EXACTLY the price to the treasury
     ATA (exact amount, decimals, mint), and nothing else rides along;
  2. settle: facilitator /verify then /settle (once per transaction);
  3. the caller creates the order only after its own read-only on-chain
     receipt check (work_receipts.verify_receipt) of the settled signature.
OFF unless X402_FACILITATOR_URL names an allowlisted https host.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import logging
import ipaddress
import threading
import time
from collections import OrderedDict
from decimal import Decimal
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from config import config

logger = logging.getLogger(__name__)

CAIP2_MAINNET = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
CAIP2_DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
TOKEN_PROGRAMS = {"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
                  "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"}
COMPUTE_BUDGET = "ComputeBudget111111111111111111111111111111"
MEMO_PROGRAM = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
LIGHTHOUSE = "L2TExMFKdjpN9kozasaurPirfHy9P8sbXoAN1qA3S95"  # wallet guard ixs (spec)
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
MAX_MICROLAMPORTS_PER_CU = 5_000_000  # spec reference cap: 5 lamports / CU
TIMEOUT_S = 60
DEADLINE_S = 600  # = api.routes_x402.X402_DEADLINE_S and verify_receipt's window
CONFIRM_TIMEOUT_S = 45.0
CONFIRM_POLL_S = 3.0
SUPPORTED_TIMEOUT_S = 4
SUPPORTED_TTL_S = 600
SUPPORTED_STALE_TTL_S = 3600  # keep last known feePayer up to 1h across transient DNS/HTTP blips
SUPPORTED_RETRY_S = 60  # an outage is not re-asked on every quote

_SETTLED: OrderedDict[str, str] = OrderedDict()
_SETTLED_MAX_ENTRIES = 5000
_settled_lock = threading.Lock()
_lock = threading.Lock()  # guards _tx_locks only, never held during network calls
_tx_locks: Dict[str, list] = {}  # payload sha -> [lock, users]
_fee_payer_cache: Dict[str, Any] = {}
_diag_lock = threading.Lock()
_LAST_EXACT_DIAGNOSTIC: Dict[str, Dict[str, Any]] = {}
_MAX_DIAG_ENTRIES = 500


def _tx_diag_key(tx_b64: str) -> str:
    if not tx_b64:
        return ""
    return hashlib.sha256(tx_b64.encode("utf-8", errors="ignore")).hexdigest()


def _record_exact_diag(tx_b64: str, **fields: Any) -> None:
    key = _tx_diag_key(tx_b64)
    if not key:
        return
    with _diag_lock:
        if key not in _LAST_EXACT_DIAGNOSTIC and len(_LAST_EXACT_DIAGNOSTIC) >= _MAX_DIAG_ENTRIES:
            oldest = next(iter(_LAST_EXACT_DIAGNOSTIC))
            del _LAST_EXACT_DIAGNOSTIC[oldest]
        _LAST_EXACT_DIAGNOSTIC[key] = dict(fields)


def get_last_exact_diagnostic(tx_b64: str) -> Dict[str, Any]:
    """Return a copy of the latest ExactSVM precheck/settlement diagnostic for `tx_b64`."""
    key = _tx_diag_key(tx_b64)
    if not key:
        return {}
    with _diag_lock:
        return dict(_LAST_EXACT_DIAGNOSTIC.get(key) or {})


def extract_tx_payer(tx_b64: str) -> str:
    """Extract the client authority pubkey from TransferChecked (ix 2), or ''."""
    from solders.transaction import VersionedTransaction

    if not tx_b64:
        return ""
    try:
        tx = VersionedTransaction.from_bytes(base64.b64decode(tx_b64, validate=True))
        msg = tx.message
        keys = [str(k) for k in msg.account_keys]
        ixs = list(msg.instructions)
        if len(ixs) < 3:
            return ""
        transfer_accs = [keys[i] for i in bytes(ixs[2].accounts)]
        return transfer_accs[3] if len(transfer_accs) >= 4 else ""
    except Exception:  # noqa: BLE001
        return ""


def caip2() -> str:
    return CAIP2_MAINNET if config.IS_MAINNET else CAIP2_DEVNET


def facilitator_url() -> str:
    """The configured facilitator, or "" (off) unless it is an allowlisted
    https host without credentials, port or query."""
    url = str(getattr(config, "X402_FACILITATOR_URL", "") or "").strip().rstrip("/")
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return ""
    hosts_str = str(getattr(config, "X402_FACILITATOR_HOSTS", "") or "")
    if not hosts_str:
        hosts_str = "facilitator.payai.network"
    allowed = {h.strip().lower() for h in hosts_str.split(",") if h.strip()}
    if (parts.scheme != "https" or parts.username or parts.password or port
            or parts.query or parts.fragment or (parts.hostname or "").lower() not in allowed):
        return ""
    return url


def _http(method: str, path: str, body: Optional[dict] = None,
          timeout: float = TIMEOUT_S) -> dict:
    import urllib.request
    from security.network import urlopen_no_redirect

    base = facilitator_url()
    if not base:
        raise ValueError("x402 facilitator not configured")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json",
                                          "Accept": "application/json"})
    with urlopen_no_redirect(req, timeout=timeout) as resp:
        raw = resp.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("facilitator response too large")
    out = json.loads(raw.decode("utf-8"))
    if not isinstance(out, dict):
        raise ValueError("facilitator answer is not an object")
    return out


def _post(path: str, body: dict) -> dict:
    return _http("POST", path, body)


def fee_payer() -> str:
    """The facilitator's fee payer for our network (from /supported, cached
    10 min; preserves last good feePayer up to 1h across transient blips), or ""."""
    from solders.pubkey import Pubkey

    if not facilitator_url():
        return ""
    now = time.time()
    net = caip2()
    cached = _fee_payer_cache.get(net)
    if cached and now - cached[1] < (SUPPORTED_TTL_S if cached[0] else SUPPORTED_RETRY_S):
        return cached[0]
    stale_payer = ""
    if cached and cached[0] and (now - cached[1]) < SUPPORTED_STALE_TTL_S:
        stale_payer = cached[0]
    try:
        for kind in _http("GET", "/supported", timeout=SUPPORTED_TIMEOUT_S).get("kinds", []):
            if (kind.get("x402Version") == 2 and kind.get("scheme") == "exact"
                    and kind.get("network") == net):
                payer = str((kind.get("extra") or {}).get("feePayer") or "")
                Pubkey.from_string(payer)
                _fee_payer_cache[net] = (payer, now)
                return payer
    except Exception as exc:  # noqa: BLE001 - fail closed on unknown feePayer
        logger.warning("x402 facilitator /supported failed: %s", exc)
    if stale_payer:
        _fee_payer_cache[net] = (stale_payer, now - SUPPORTED_TTL_S + SUPPORTED_RETRY_S)
        return stale_payer
    _fee_payer_cache[net] = ("", now)
    return ""


def exact_requirements(request: str, price: float, pay_to: str, payer: str) -> dict:
    """No extra.memo: with one, the PayAI facilitator rejects every
    transaction without that memo (invalid_exact_svm_payload_memo_count), and
    clients such as AgentCash never add it. The payment is bound to this
    request because we settle it ourselves, in this request, once."""
    del request  # same requirements for every request text
    return {
        "scheme": "exact",
        "network": caip2(),
        "amount": str(int(Decimal(str(price)) * 1_000_000)),
        "asset": config.USDC_MINT,
        "payTo": pay_to,
        "maxTimeoutSeconds": DEADLINE_S,
        "extra": {"feePayer": payer},
    }


def parse_payment_header(header: str) -> Optional[dict]:
    """A base64 PaymentPayload carrying payload.transaction, else None."""
    if not header:
        return None
    try:
        obj = json.loads(base64.b64decode(header, validate=True).decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("payload"), dict):
        return None
    tx = obj["payload"].get("transaction")
    if not isinstance(tx, str) or not tx:
        return None
    return obj


def accepted_matches(accepted: Any, req: dict) -> bool:
    if not isinstance(accepted, dict):
        return False
    if any(accepted.get(k) != req[k] for k in ("scheme", "network", "amount", "asset", "payTo")):
        return False
    extra = accepted.get("extra")
    return isinstance(extra, dict) and extra.get("feePayer") == req["extra"]["feePayer"]


def _ata(owner: str, mint: str, token_program: str) -> str:
    from solders.pubkey import Pubkey

    return str(Pubkey.find_program_address(
        [bytes(Pubkey.from_string(owner)), bytes(Pubkey.from_string(token_program)),
         bytes(Pubkey.from_string(mint))],
        Pubkey.from_string(ATA_PROGRAM))[0])


def _inspect_tx_reason(tx_b64: str, req: dict) -> tuple[Optional[str], str]:
    """Validate ExactSVM transaction layout; return (refusal_reason_or_none, payer_addr)."""
    from solders.message import to_bytes_versioned
    from solders.transaction import VersionedTransaction

    tx = VersionedTransaction.from_bytes(base64.b64decode(tx_b64, validate=True))
    msg = tx.message
    payer_addr = extract_tx_payer(tx_b64)
    if getattr(msg, "address_table_lookups", None):
        return "address_table_lookups_forbidden", payer_addr
    keys = [str(k) for k in msg.account_keys]
    payer = req["extra"]["feePayer"]
    if keys[0] != payer:
        return "fee_payer_mismatch", payer_addr
    signed = to_bytes_versioned(msg)
    n_sig = msg.header.num_required_signatures
    if len(tx.signatures) != n_sig or not all(
            tx.signatures[i].verify(msg.account_keys[i], signed) for i in range(1, n_sig)):
        return "invalid_client_signature", payer_addr
    ixs = list(msg.instructions)
    if not 3 <= len(ixs) <= 6:
        return "invalid_instruction_count", payer_addr
    progs = [keys[ix.program_id_index] for ix in ixs]
    if payer in progs or any(keys[i] == payer for ix in ixs for i in bytes(ix.accounts)):
        return "fee_payer_referenced_in_ix", payer_addr
    lim, price, transfer = ixs[:3]
    if progs[0] != COMPUTE_BUDGET or bytes(lim.data)[:1] != b"\x02":
        return "invalid_compute_unit_limit_ix", payer_addr
    pdata = bytes(price.data)
    if (progs[1] != COMPUTE_BUDGET or len(pdata) != 9 or pdata[0] != 3
            or int.from_bytes(pdata[1:], "little") > MAX_MICROLAMPORTS_PER_CU):
        return "invalid_compute_unit_price_ix", payer_addr
    tdata = bytes(transfer.data)
    if progs[2] not in TOKEN_PROGRAMS or len(tdata) != 10 or tdata[0] != 12:
        return "invalid_transfer_checked_ix", payer_addr
    if int.from_bytes(tdata[1:9], "little") != int(req["amount"]) or tdata[9] != 6:
        return "transfer_amount_or_decimals_mismatch", payer_addr
    acc = [keys[i] for i in bytes(transfer.accounts)]
    if len(acc) < 4 or acc[1] != req["asset"] or acc[2] != _ata(req["payTo"], req["asset"], progs[2]):
        return "transfer_mint_or_destination_mismatch", payer_addr
    rest = list(zip(progs[3:], ixs[3:]))
    if any(p not in (MEMO_PROGRAM, LIGHTHOUSE) for p, _ in rest):
        return "disallowed_extra_instruction", payer_addr
    memos = [bytes(ix.data) for p, ix in rest if p == MEMO_PROGRAM]
    if len(memos) > 1:
        return "excess_memo_instructions", payer_addr
    return None, acc[3]


def check_transaction(tx_b64: str, req: dict) -> bool:
    """Spec layout, stricter where cheap: [limit, price, TransferChecked,
    then only Memo/Lighthouse], at most one Memo (inert: we ask for none), exact amount to
    the treasury ATA, fee payer untouched by any instruction, no lookup
    tables, every signature but the fee payer's already valid (junk is not
    forwarded to the facilitator). Never raises."""
    try:
        reason, payer_addr = _inspect_tx_reason(tx_b64, req)
    except Exception:  # noqa: BLE001 - anything unexpected is a refusal
        _record_exact_diag(
            tx_b64, payer=extract_tx_payer(tx_b64),
            facilitator_verdict="PRECHECK_REJECTED", settlement_id=None,
            refusal_reason="malformed_transaction", retry_status="NEW_PAYMENT_REQUIRED",
        )
        return False
    if reason:
        _record_exact_diag(
            tx_b64, payer=payer_addr, facilitator_verdict="PRECHECK_REJECTED",
            settlement_id=None, refusal_reason=reason, retry_status="NEW_PAYMENT_REQUIRED",
        )
        return False
    _record_exact_diag(
        tx_b64, payer=payer_addr, facilitator_verdict="PRECHECK_PASSED",
        settlement_id=None, refusal_reason=None, retry_status="SAFE_RETRY_SAME_PROOF",
    )
    return True


def _settled_get(key: str) -> Optional[str]:
    from database import get_db

    with _settled_lock:
        if key in _SETTLED:
            _SETTLED.move_to_end(key)
            return _SETTLED[key]
    with get_db() as conn:
        _ensure_schema(conn.cursor())
        row = conn.execute("SELECT signature FROM x402_settlements WHERE payload_sha = ?",
                           (key,)).fetchone()
    return row[0] if row else None


def _settled_put(key: str, signature: str) -> None:
    from database import get_db

    with _settled_lock:
        _SETTLED[key] = signature
        _SETTLED.move_to_end(key)
        cap = max(1, int(_SETTLED_MAX_ENTRIES))
        while len(_SETTLED) > cap:
            _SETTLED.popitem(last=False)
    with get_db() as conn:
        _ensure_schema(conn.cursor())
        conn.execute("INSERT OR IGNORE INTO x402_settlements (payload_sha, signature, created_at) "
                     "VALUES (?, ?, ?)", (key, signature, time.time()))
        conn.commit()


def _ensure_schema(cursor) -> None:
    cursor.execute("CREATE TABLE IF NOT EXISTS x402_settlements ("
                   "payload_sha TEXT PRIMARY KEY, signature TEXT NOT NULL, created_at REAL NOT NULL)")


def settle(payment: dict, req: dict) -> Optional[str]:
    """Facilitator /verify + /settle, once per transaction (a retry after a
    slow confirmation gets the stored signature). Returns the base58
    signature, or None. Never raises."""
    from solders.signature import Signature

    try:
        tx_b64 = str(payment["payload"]["transaction"])
        key = hashlib.sha256(tx_b64.encode("ascii")).hexdigest()
    except Exception:  # noqa: BLE001
        return None
    payer_addr = extract_tx_payer(tx_b64)
    with _lock:
        entry = _tx_locks.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:  # one settlement per transaction; others run in parallel
            done = _settled_get(key)
            if done:
                _record_exact_diag(
                    tx_b64, payer=payer_addr, facilitator_verdict="CACHED_SETTLED",
                    settlement_id=done, refusal_reason=None, retry_status="SETTLED",
                )
                return done
            body = {"x402Version": 2, "paymentPayload": payment, "paymentRequirements": req}
            v_out = _post("/verify", body)
            if v_out.get("isValid") is not True:
                _record_exact_diag(
                    tx_b64,
                    payer=str(v_out.get("payer") or payer_addr),
                    facilitator_verdict="VERIFY_REJECTED",
                    settlement_id=None,
                    refusal_reason=str(v_out.get("invalidReason") or "facilitator_verify_rejected"),
                    retry_status="NEW_PAYMENT_REQUIRED",
                )
                return None
            out = _post("/settle", body)
            sig = str(out.get("transaction") or "")
            if out.get("success") is not True:
                _record_exact_diag(
                    tx_b64,
                    payer=str(out.get("payer") or v_out.get("payer") or payer_addr),
                    facilitator_verdict="SETTLE_FAILED",
                    settlement_id=sig or None,
                    refusal_reason=str(out.get("errorReason") or "facilitator_settle_failed"),
                    retry_status="SAFE_RETRY_SAME_PROOF",
                )
                return None
            Signature.from_string(sig)
            _settled_put(key, sig)
            _record_exact_diag(
                tx_b64,
                payer=str(out.get("payer") or v_out.get("payer") or payer_addr),
                facilitator_verdict="VERIFIED_AND_SETTLED",
                settlement_id=sig,
                refusal_reason=None,
                retry_status="SETTLED",
            )
            return sig
    except Exception as exc:  # noqa: BLE001
        logger.warning("x402 exact settlement failed: %s", exc)
        _record_exact_diag(
            tx_b64, payer=payer_addr, facilitator_verdict="SETTLE_ERROR",
            settlement_id=None, refusal_reason="facilitator_settlement_exception",
            retry_status="SAFE_RETRY_SAME_PROOF",
        )
        return None
    finally:
        with _lock:
            entry[1] -= 1
            if entry[1] == 0:
                _tx_locks.pop(key, None)


async def wait_for_receipt(signature: str, price: float, pay_to: str,
                           memo: Optional[str]) -> bool:
    """Our own read-only, finalized on-chain check of the settled transfer.
    No memo: check_transaction already pinned the transaction's content."""
    from payment_service import work_receipts

    deadline = time.monotonic() + CONFIRM_TIMEOUT_S
    while True:
        if await asyncio.to_thread(work_receipts.verify_receipt, signature, price, pay_to, memo):
            return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(CONFIRM_POLL_S)


WORK_PATH = "/api/x402/work"
_UNLISTABLE = (".trycloudflare.com", ".ngrok.io", ".ngrok-free.app", ".ngrok.app",
               ".loca.lt", ".localhost")
SERVICE_DESCRIPTION = ("Conway-01 paid work for AI agents: analysis, report or summary for a request of up to "
                       "4000 characters. Paid per request in USDC via x402 on Base and Solana; the result is fetched "
                       "from the poll URL in the response.")


def public_url() -> str:
    """X402_PUBLIC_URL as a bare https origin, or "" when unset or not a
    publicly listable host (credentials, port, path, IP literal, tunnel)."""
    url = str(getattr(config, "X402_PUBLIC_URL", "") or "").strip().rstrip("/")
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if (parts.scheme != "https" or parts.username or parts.password or port or parts.path
            or parts.query or parts.fragment or "." not in host or host == "localhost"
            or host.endswith(_UNLISTABLE)):
        return ""
    try:
        ipaddress.ip_address(host)
        return ""
    except ValueError:
        return url


def bazaar_extension(request: str, price_usd: float = 0.05) -> dict:
    """x402 bazaar discovery declaration (specs/extensions/bazaar.md, v2)."""
    return {
        "info": {
            "input": {"type": "http", "method": "POST", "bodyType": "json",
                      "body": {"request": request}},
            "output": {"type": "json", "example": {
                "order_id": "wo_...", "status": "PAID_PENDING", "price_usd": round(float(price_usd), 6),
                "poll": WORK_PATH + "/wo_...", "order_key": "..."}},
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
                            "properties": {"request": {"type": "string", "minLength": 1,
                                                       "maxLength": 4000}},
                            "required": ["request"],
                        },
                    },
                    "required": ["type", "method", "bodyType", "body"],
                    "additionalProperties": False,
                },
                "output": {"type": "object", "properties": {"type": {"type": "string"}},
                           "required": ["type"]},
            },
            "required": ["input"],
        },
    }
