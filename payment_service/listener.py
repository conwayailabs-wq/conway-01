import asyncio
import time
import json
import logging
import os
import urllib.request
import urllib.error
from typing import Optional, List, Dict, Any

from config import config
from database import get_db
from payment_service.treasury_identity import get_treasury_identity
from payment_service.reconciliation import reconcile_payment, ReconciliationStatus
from payment_service.models import PaymentErrorCode
from security.network import urlopen_no_redirect  # L-7: RPC never follows redirects

# Phase 6C: RPC call metering — count only, no pricing
try:
    from metering.rpc_counter import get_global_rpc_counter as _get_rpc_counter
    _RPC_METER_AVAILABLE = True
except Exception:
    _RPC_METER_AVAILABLE = False
    _get_rpc_counter = lambda: None

logger = logging.getLogger(__name__)

LISTENER_CHECKPOINT_ID = "treasury_usdc"
_MAX_RPC_RESPONSE_BYTES = 4 * 1024 * 1024


def _read_bounded_json_response(resp: Any) -> Dict[str, Any]:
    """Read at most ``_MAX_RPC_RESPONSE_BYTES`` from an HTTP response and decode a JSON dict."""
    try:
        raw = resp.read(_MAX_RPC_RESPONSE_BYTES + 1)
    except TypeError:
        raw = resp.read()
    if len(raw) > _MAX_RPC_RESPONSE_BYTES:
        raise RuntimeError("RPC response exceeded 4 MB safety cap")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError("RPC response is not a JSON object")
    return data


def _safe_env_int(name: str, default: int, lo: int, hi: int) -> int:
    """Parse an integer environment variable safely and clamp to ``[lo, hi]``."""
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))


def _rpc_get_signatures_for_address(
    address: str, rpc_url: str, limit: int = 20, until: Optional[str] = None, timeout: int = 10,
    before: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch signatures for the given address."""
    limit = max(1, min(int(limit), 1000))
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getSignaturesForAddress",
        "params": [
            address,
            {
                "limit": limit,
                "commitment": "finalized"
            }
        ]
    }
    
    if until:
        payload["params"][1]["until"] = until
    if before:
        payload["params"][1]["before"] = before
        
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    
    try:
        t0 = time.monotonic()
        with urlopen_no_redirect(req, timeout=timeout) as resp:
            data = _read_bounded_json_response(resp)
        latency_ms = (time.monotonic() - t0) * 1000.0
        if _RPC_METER_AVAILABLE:
            _get_rpc_counter().record("getSignaturesForAddress", latency_ms=latency_ms)
    except Exception as exc:
        if _RPC_METER_AVAILABLE:
            _get_rpc_counter().record("getSignaturesForAddress", error=True)
        raise RuntimeError(f"RPC getSignaturesForAddress failed: {exc}") from exc

    if "error" in data:
        err_data = data["error"]
        if isinstance(err_data, dict) and err_data.get("code") == -32020 and until:
            if before:
                # P-1: the first page already fell back to the latest page; stop paging.
                return []
            logger.warning(f"Checkpoint transaction {until} not found on node. Falling back to latest page.")
            # Retry without 'until' to break out of the infinite crash loop
            payload["params"][1].pop("until", None)
            req = urllib.request.Request(
                rpc_url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                t1 = time.monotonic()
                with urlopen_no_redirect(req, timeout=timeout) as resp:
                    data = _read_bounded_json_response(resp)
                if _RPC_METER_AVAILABLE:
                    _get_rpc_counter().record("getSignaturesForAddress", latency_ms=(time.monotonic() - t1) * 1000.0)
            except Exception as exc:
                if _RPC_METER_AVAILABLE:
                    _get_rpc_counter().record("getSignaturesForAddress", error=True)
                raise RuntimeError(f"RPC getSignaturesForAddress fallback failed: {exc}") from exc
            if "error" in data:
                raise RuntimeError(f"RPC error (fallback): {data['error']}")
        else:
            raise RuntimeError(f"RPC error: {data['error']}")

    res = data.get("result", [])
    return res if isinstance(res, list) else []

def get_checkpoint() -> Optional[str]:
    """Load the last processed signature from the database."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT last_signature FROM listener_checkpoints WHERE id = ?",
            (LISTENER_CHECKPOINT_ID,)
        )
        row = cursor.fetchone()
        return row["last_signature"] if row else None

def save_checkpoint(signature: str):
    """Save the last processed signature to the database."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO listener_checkpoints (id, last_signature, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                last_signature = excluded.last_signature,
                updated_at = excluded.updated_at
            """,
            (LISTENER_CHECKPOINT_ID, signature, time.time())
        )
        conn.commit()

def _record_transient_failure(signature: str, error: Optional[str], max_retries: int) -> int:
    """P-3: durably count consecutive transient failures for a signature; return the count."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS listener_transient_failures (
                signature TEXT PRIMARY KEY,
                attempts INTEGER NOT NULL,
                last_error TEXT,
                pending_review INTEGER NOT NULL DEFAULT 0,
                updated_at REAL
            )
            """
        )
        cursor.execute(
            """
            INSERT INTO listener_transient_failures (signature, attempts, last_error, updated_at)
            VALUES (?, 1, ?, ?)
            ON CONFLICT(signature) DO UPDATE SET
                attempts = attempts + 1,
                last_error = excluded.last_error,
                updated_at = excluded.updated_at
            """,
            (signature, error, time.time())
        )
        cursor.execute(
            "UPDATE listener_transient_failures SET pending_review = (attempts >= ?) WHERE signature = ?",
            (max_retries, signature)
        )
        cursor.execute(
            "SELECT attempts FROM listener_transient_failures WHERE signature = ?", (signature,)
        )
        attempts = cursor.fetchone()["attempts"]
        conn.commit()
        return attempts

def process_batch():
    """Process a single batch of signatures."""
    if not config.TREASURY_OWNER_WALLET:
        logger.debug("TREASURY_OWNER_WALLET missing. Listener UNCONFIGURED.")
        return

    identity = get_treasury_identity()
    ata = identity.get("treasury_usdc_ata")
    
    if not ata:
        logger.debug("Treasury ATA not found. Listener IDLE.")
        return

    checkpoint = get_checkpoint()

    # --- Pagination: fetch bounded pages until batch is no longer full (C5 + S-06) ---
    all_signatures: List[Dict[str, Any]] = []
    before: Optional[str] = None
    max_pages = _safe_env_int("TREASURY_LISTENER_MAX_PAGES", 25, 1, 100)
    pages = 0
    last_batch_len = 0
    seen_before: set[str] = set()
    while pages < max_pages:
        pages += 1
        batch = _rpc_get_signatures_for_address(
            address=ata,
            rpc_url=config.SOLANA_RPC_URL,
            limit=config.TREASURY_LISTENER_BATCH_SIZE,
            until=checkpoint,
            timeout=config.TREASURY_LISTENER_RPC_TIMEOUT_SECONDS,
            **({"before": before} if before else {}),
        )
        last_batch_len = len(batch) if batch else 0
        if not batch:
            break
        all_signatures.extend(batch)
        if len(batch) < config.TREASURY_LISTENER_BATCH_SIZE:
            break
        # More pages exist — continue fetching before the oldest signature in this batch
        next_before = batch[-1].get("signature")
        if not next_before or next_before in seen_before:
            break
        seen_before.add(next_before)
        before = next_before
    if pages >= max_pages and last_batch_len >= config.TREASURY_LISTENER_BATCH_SIZE:
        logger.warning(
            "Treasury listener reached max_pages=%d cap (%d signatures); remaining pages deferred to next cycle.",
            max_pages,
            len(all_signatures),
        )

    if not all_signatures:
        return

    # Process chronologically: oldest to newest
    # API returns newest to oldest. Reverse it!
    all_signatures.reverse()
    signatures_data = all_signatures
    
    for sig_info in signatures_data:
        sig = sig_info.get("signature")
        if not sig:
            continue
            
        err = sig_info.get("err")
        if err:
            logger.info(f"Skipping failed transaction {sig}: {err}")
            save_checkpoint(sig)
            continue
            
        # Call reconcile_payment
        try:
            result = reconcile_payment(invoice_id=None, signature=sig)
            # P-2: transient (RPC failure / tx not yet found) — keep checkpoint, retry later
            if getattr(result, "error_code", None) in (
                PaymentErrorCode.RPC_FAILURE,
                PaymentErrorCode.INVALID_SIGNATURE_FORMAT,
                PaymentErrorCode.NOT_FINALIZED,
                PaymentErrorCode.TX_NOT_FINALIZED,
            ):
                # P-3: bound the stall — after N failures park it for manual review (NOT credited)
                max_retries = _safe_env_int("TREASURY_LISTENER_MAX_TRANSIENT_RETRIES", 20, 1, 200)
                attempts = _record_transient_failure(sig, result.error_message, max_retries)
                if attempts < max_retries:
                    raise RuntimeError(f"Transient reconciliation failure: {result.error_message}")
                logger.warning(f"Signature {sig} moved to PENDING REVIEW after {attempts} transient failures "
                               f"(not credited; reconcile explicitly). Advancing checkpoint.")
                save_checkpoint(sig)
                continue
            # Terminal states where we CAN advance the checkpoint safely
            if result.reconciliation_status in [
                ReconciliationStatus.RECONCILED,
                ReconciliationStatus.UNALLOCATED,
                ReconciliationStatus.ERROR
            ]:
                # It was handled (either matched, mismatched, or threw known terminal error like double processing)
                save_checkpoint(sig)
                logger.info(f"Checkpoint advanced to {sig} (status: {result.reconciliation_status})")
            else:
                # Should not reach here typically since errors map to ReconciliationStatus.ERROR
                raise RuntimeError(f"Unknown reconciliation status {result.reconciliation_status}")
        except Exception as e:
            logger.error(f"Failed to reconcile signature {sig}: {e}")
            raise # Re-raise to trigger backoff and prevent checkpoint advance

async def listener_loop():
    """Background task running the RPC polling loop with bounded backoff."""
    logger.info("Solana Read-Only Treasury Listener starting...")
    backoff = 1
    max_backoff = 60
    
    while True:
        try:
            if config.TREASURY_LISTENER_ENABLED:
                # Run the synchronous processing inside an executor to avoid blocking the event loop
                await asyncio.to_thread(process_batch)
            
            # Reset backoff on success
            backoff = 1
            await asyncio.sleep(config.TREASURY_LISTENER_INTERVAL_SECONDS)
            
        except asyncio.CancelledError:
            logger.info("Listener task cancelled. Shutting down gracefully.")
            break
        except Exception as e:
            logger.error(f"Listener cycle failed: {e}. Retrying in {backoff}s...")
            await asyncio.sleep(backoff)
            backoff = min(max_backoff, backoff * 2)
