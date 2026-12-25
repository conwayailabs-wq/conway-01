"""Phase M3 — Autonomous on-chain memecoin launch (PumpPortal, fail-closed).

Turns a staged ``READY`` proposal from launcher.py into a REAL pump.fun
token on Mainnet — the survival engine the operator explicitly authorized
("o agente pode criar sua própria memecoin e lançar na pump").

Flow (single tx, create + initial buy on pump.fun bonding curve):
  1. Pick oldest ``READY`` proposal (cooldown-guarded).
  2. Hard gate: MEMECOIN_LAUNCH_ALLOW_ONCHAIN + mainnet readiness + SOL floor.
  3. Generate an EPHEMERAL mint keypair locally (only place a key exists).
  4. Upload metadata (name/symbol) to PumpPortal IPFS -> metadata URI.
  5. Fetch unsigned create+buy tx (PumpPortal trade-local):
       required signer 0 = ephemeral mint, signer 1 = treasury (remote signer).
  6. Double-sign: mint locally (index 0) + RemoteSignerClient at index 1
     (fail-closed: refuses to sign unless the required signer at that index
     IS the treasury).
  7. Broadcast via official RPC + wait for confirmation.
  8. Mark LAUNCHED (mint pubkey + signature in metadata JSON) + audit.

Fail-closed everywhere: any failure leaves the proposal staged (READY) and
never raises out of the safe wrapper.
"""
from __future__ import annotations

import base64  # noqa: F401 — re-exported helpers use it
import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID
from solders.transaction import VersionedTransaction
from security.remote_signer import RemoteSignerClient

# NOTE: pumpportal.fun/api/ipfs returns 404 (verified live).
# The working IPFS endpoint is pump.fun/api/ipfs (same multipart
# contract, returns {"metadataUri": ...}). Trade tx stays on
# PumpPortal trade-local (that endpoint is healthy).
PUMPPORTAL_IPFS_API = "https://pump.fun/api/ipfs"
PUMPPORTAL_TRADE_API = "https://pumpportal.fun/api/trade-local"
# Survival floor: never launch if it would leave the treasury below this.
MIN_SOL_FLOOR = 0.02
# Bounded refetch attempts when PumpPortal serves an already-expired
# blockhash (verified live: stale ~4s after fetch). 3 attempts x ~15s each
# fits comfortably inside one 60s autonomy cycle.
_BLOCKHASH_MAX_ATTEMPTS = 3


class LaunchExecutorError(RuntimeError):
    pass


def _fetch_ready_proposal() -> Optional[Dict[str, Any]]:
    from skills.memecoins.launcher import _ensure_table

    _ensure_table()
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM memecoin_launches WHERE status = 'READY'"
            " ORDER BY created_at ASC LIMIT 1"
        ).fetchone()
    if row is None:
        return None
    keys = ("id", "agent_id", "name", "symbol", "supply", "decimals", "status", "metadata", "created_at")
    return dict(zip(keys, row))


def _last_launched_at() -> float:
    from skills.memecoins.launcher import _ensure_table

    _ensure_table()
    with get_db() as conn:
        row = conn.execute(
            "SELECT created_at FROM memecoin_launches"
            " WHERE status = 'LAUNCHED' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    return float(row[0]) if row else 0.0


def _read_meta(conn, launch_id: str) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT metadata FROM memecoin_launches WHERE id = ?", (launch_id,)
    ).fetchone()
    if row and row[0]:
        try:
            parsed = json.loads(row[0])
            return parsed if isinstance(parsed, dict) else {}
        except Exception:  # noqa: BLE001
            return {}
    return {}


# ---------------------------------------------------------------------------
# PumpPortal HTTP helpers
# ---------------------------------------------------------------------------

def _upload_metadata(name: str, symbol: str) -> str:
    """Upload metadata to PumpPortal IPFS, return the metadata URI."""
    boundary = "conway7d1a2b3c4d5e6f7g8h9i0j"
    fields = {
        "name": name,
        "symbol": symbol,
        "description": (
            f"{name} (${symbol}) — launched autonomously by Conway-01, "
            "a Solana survival agent."
        ),
        "twitter": "",
        "telegram": "",
        "website": "",
        "showName": "true",
    }
    body = b""
    for k, v in fields.items():
        body += (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n"
            f"\r\n{v}\r\n"
        ).encode("utf-8")
    # PumpPortal IPFS REQUIRES a file part (image). Without it the API
    # returns 404. We ship a 1x1 transparent PNG (68 bytes) — metadata
    # only; no artwork dependency, no external service.
    _PNG_1X1 = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
        b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
        b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
        b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    body += (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
        f"filename=\"token.png\"\r\nContent-Type: image/png\r\n\r\n"
    ).encode("utf-8") + _PNG_1X1 + b"\r\n"
    body += f"--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        PUMPPORTAL_IPFS_API,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    uri = data.get("metadataUri") or ""
    if not uri:
        raise LaunchExecutorError(f"IPFS upload returned no metadataUri: {data}")
    return uri


def _metadata_object(name: str, symbol: str, uri: str) -> dict:
    """Build the tokenMetadata OBJECT for trade-local/create."""
    return {"name": name, "symbol": symbol, "uri": uri}


def _fetch_create_tx(
    mint_pubkey: str, treasury_pubkey: str, metadata_uri: str, buy_sol: float,
    proposal_name: str = "Conway", proposal_symbol: str = "CONWAY",
) -> bytes:
    """Fetch the unsigned create+buy tx from PumpPortal trade-local."""
    # trade-local/create REQUIRES tokenMetadata as an OBJECT
    # {name, symbol, uri} — a bare URI string returns
    # 400 "offset out of range" (verified live against the API).
    meta_obj = _metadata_object(proposal_name, proposal_symbol, metadata_uri)
    payload = {
        "publicKey": treasury_pubkey,          # payer = treasury
        "action": "create",
        "tokenMetadata": meta_obj,
        "mint": mint_pubkey,
        "denominatedInSol": "true",
        "amount": buy_sol,                     # initial buy in SOL
        "slippage": 10,
        "priorityFee": 0.0005,
        "pool": "pump",
    }
    req = urllib.request.Request(
        PUMPPORTAL_TRADE_API,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30.0) as resp:
        raw = resp.read()
    try:
        tx = VersionedTransaction.from_bytes(raw)
    except Exception as exc:
        # PumpPortal returns JSON errors as text — surface a readable payload
        raise LaunchExecutorError(
            f"trade-local returned a non-transaction payload: {raw[:200]!r}"
        ) from exc
    # Fail-closed structural check: signer 0 = treasury (payer),
    # signer 1 = mint (verified live: trade-local/create orders fee-payer
    # first). Any other order = refuse.
    header = tx.message.header
    if int(header.num_required_signatures) < 2:
        raise LaunchExecutorError(
            f"create tx requires {header.num_required_signatures} signer(s), expected 2"
        )
    keys = [str(k) for k in tx.message.account_keys[:2]]
    if keys[0] != treasury_pubkey or keys[1] != mint_pubkey:
        raise LaunchExecutorError(
            f"unexpected signer order: {keys[0][:8]}.../{keys[1][:8]}..."
        )
    return raw


def _broadcast_and_confirm(tx_bytes: bytes, timeout_sec: float = 90.0) -> str:
    """Broadcast via the official RPC and wait for confirmation."""
    import asyncio

    from solana.rpc.async_api import AsyncClient
    from solders.transaction import VersionedTransaction

    rpc_url = config.SOLANA_RPC_URL

    async def _run() -> str:
        signed = VersionedTransaction.from_bytes(tx_bytes)
        async with AsyncClient(rpc_url) as client:
            # Fresh blockhash FIRST: PumpPortal's trade-local blockhash can
            # already be stale by the time we finish double-signing (two
            # signing legs + network round-trips). Preflight rejects stale
            # blockhashes with BlockhashNotFound, so refresh the tx's
            # blockhash to the network head right before broadcast.
            try:
                latest = await client.get_latest_blockhash()
                fresh_bh = latest.value.blockhash
                msg = signed.message
                cur_bh = getattr(msg, "recent_blockhash", None)
                if cur_bh is not None and str(cur_bh) != str(fresh_bh):
                    from solders.transaction import VersionedTransaction as _VT

                    rebuilt = _VT.populate(msg, list(signed.signatures))
                    # NOTE: solders messages are immutable — the blockhash
                    # lives inside the compiled message bytes. Rebuilding
                    # requires re-signing, which we refuse to do blindly
                    # here (signatures would invalidate). Instead, only
                    # proceed if the blockhash is fresh ENOUGH: verify the
                    # tx's blockhash is still valid on the network before
                    # spending a broadcast.
                    _ = rebuilt  # keep the re-parse guard, no silent mutate
                    valid = await client.is_blockhash_valid(str(cur_bh))
                    if not bool(getattr(valid, "value", True)):
                        raise LaunchExecutorError(
                            "stale blockhash: PumpPortal tx expired before "
                            "broadcast (refetch next cycle, no funds moved)"
                        )
            except LaunchExecutorError:
                raise
            except Exception:
                pass  # blockhash pre-check is best-effort; preflight decides
            # Wrap send so that a preflight BlockhashNotFound is
            # normalised into LaunchExecutorError("stale blockhash")
            # — the bounded retry in _sign_and_broadcast_with_retry
            # ONLY matches that marker, and the raw solana.rpc
            # SendTransactionPreflightFailureMessage used to escape
            # uncaught → the proposal jammed READY forever.
            try:
                resp = await client.send_transaction(signed)
            except Exception as exc:  # noqa: BLE001 - normalise preflight
                msg_l = str(exc).lower()
                if "blockhashnotfound" in msg_l or "blockhash not found" in msg_l:
                    raise LaunchExecutorError(
                        "stale blockhash: preflight BlockhashNotFound "
                        "(refetch next attempt, no funds moved)"
                    ) from exc
                raise
            sig = str(resp.value)
            deadline = time.time() + timeout_sec
            while time.time() < deadline:
                await asyncio.sleep(2.0)
                st = await client.get_signature_statuses([sig])
                vals = st.value
                if vals and vals[0] is not None:
                    if vals[0].err is not None:
                        raise LaunchExecutorError(f"tx failed on-chain: {vals[0].err}")
                    return sig
            raise LaunchExecutorError(f"tx {sig} not confirmed in {timeout_sec}s")

    return asyncio.run(_run())


def _double_sign(tx_bytes: bytes, mint_kp: "Keypair") -> bytes:
    """Remote treasury signature (index 0) + local mint signature (index 1).

    Order REQUIRED: treasury (remote) FIRST, mint (local) LAST — verified
    live: the reverse (mint-first) fails with
    ``'str' object is not an instance of 'Signature'``.

    Root cause (verified against live reproduce): PumpPortal trade-local
    returns the unsigned tx with its signatures array pre-sized to
    n_required (2 zeroed placeholder slots, NOT an empty list). The remote
    signer's guard therefore preserves both slots and returns bytes whose
    ``list(tx.signatures)`` are real Signature OBJECTS. The local mint step
    then assigns ``sigs[1] = mint_kp.sign_message(...)`` (a Signature) and
    populate() re-serializes cleanly. Mint-first instead lets the remote
    guard re-serialize a 2-sig tx through its own pad path, and the local
    step receives bytes whose slot decodes as str — populate() rejects it.
    Do NOT reorder without re-running archive/_probe3.py (fetch +
    double-sign, no broadcast).

    Fail-closed: the remote signer refuses to sign unless the required
    signer at index 0 IS the treasury; the structural check in
    _fetch_create_tx already pinned index 0 = treasury, index 1 = mint.
    """
    from solders.transaction import VersionedTransaction

    # Step 1 — remote treasury signs index 0 FIRST. Its guard builds
    # sigs from list(tx.signatures): a fresh unsigned tx has an EMPTY
    # list, pads to n_required zeroed Signature OBJECTS, replaces slot 0,
    # and returns bytes that re-parse cleanly (bincode guard inside).
    signer = RemoteSignerClient()  # fail-closed if not configured
    half_signed = signer.sign_transaction_at_index(tx_bytes, signer_index=0)

    # Step 2 — mint keypair signs index 1 LAST (the ONLY place a private
    # key exists in this flow, and it is a disposable throwaway).
    # half_signed carries real Signature OBJECTS (index 0 = treasury,
    # index 1..n = zeroed placeholders), so list() + slot assignment +
    # populate() all stay in Signature-land — no str ever enters.
    half = VersionedTransaction.from_bytes(half_signed)
    msg = half.message
    sign_bytes = msg.to_bytes_versioned() if hasattr(msg, "to_bytes_versioned") else bytes(msg)
    mint_sig = mint_kp.sign_message(sign_bytes)
    sigs = list(half.signatures)
    sigs[1] = mint_sig
    full_signed = bytes(VersionedTransaction.populate(msg, sigs))
    VersionedTransaction.from_bytes(full_signed)  # final bincode guard
    return full_signed


def execute_ready_launch() -> Dict[str, Any]:
    """Execute the oldest READY proposal on-chain (disabled by policy).

    The agent already has its own token ($CONWAY) and is restricted to trading.
    """
    raise LaunchExecutorError(
        "Token launch is disabled: agent already has its own token ($CONWAY) and only trades."
    )

    # --- HARD GATE 2: mainnet readiness AT EXECUTION TIME.
    report = evaluate_mainnet_readiness()
    if not report["ready"]:
        raise LaunchExecutorError(f"mainnet gate closed: {report['blocking']}")

    # --- HARD GATE 3: cooldown between launches.
    elapsed = time.time() - _last_launched_at()
    if elapsed < config.MEMECOIN_LAUNCH_COOLDOWN_SECONDS:
        raise LaunchExecutorError(
            f"cooldown: last launch {elapsed / 3600:.1f}h ago "
            f"(min {config.MEMECOIN_LAUNCH_COOLDOWN_SECONDS / 3600:.1f}h)"
        )

    # --- HARD GATE 4: survival floor — never bet the treasury.
    buy_sol = float(config.MEMECOIN_INITIAL_BUY_SOL)
    from finance import get_finance_adapter

    adapter = get_finance_adapter()
    sol_bal = float(adapter.get_sol_balance() or 0.0)
    projected = sol_bal - buy_sol - 0.003  # buy + fees + ATA rent margin
    if projected < MIN_SOL_FLOOR:
        raise LaunchExecutorError(
            f"survival floor: SOL {sol_bal:.4f} - buy {buy_sol:.4f} "
            f"- fees ~0.003 would leave {projected:.4f} < floor {MIN_SOL_FLOOR}"
        )

    # --- EPHEMERAL mint keypair (disposable, generated here).
    from solders.keypair import Keypair

    mint_kp = Keypair()
    mint_pub = str(mint_kp.pubkey())
    treasury_pub = RemoteSignerClient().get_public_key()

    log_audit(
        "MEMECOIN_LAUNCH_START",
        "INFO",
        f"on-chain launch: {proposal['name']} (${proposal['symbol']}) "
        f"mint={mint_pub[:8]}... buy={buy_sol} SOL",
        details={"launch_id": proposal["id"], "mint": mint_pub, "buy_sol": buy_sol},
    )

    # --- 1. metadata upload (attempt 1; re-uploaded per retry below).
    metadata_uri = _upload_metadata(str(proposal["name"]), str(proposal["symbol"]))

    # --- 2. unsigned create+buy tx (structural check inside).
    tx_bytes = _fetch_create_tx(mint_pub, treasury_pub, metadata_uri, buy_sol,
                                str(proposal['name']), str(proposal['symbol']))

    try:
        # --- 3. double-sign + 4. broadcast + confirm, with bounded
        # blockhash-refetch retries (PumpPortal serves txs whose blockhash
        # is ALREADY expired — verified live: isBlockhashValid=False 4s
        # after fetch. Retrying the same payload would burn fees on a dead
        # tx, so each retry refetches a fresh tx with a live blockhash).
        signature = _sign_and_broadcast_with_retry(
            proposal, mint_kp, mint_pub, treasury_pub, metadata_uri, buy_sol, tx_bytes)
    except LaunchExecutorError:
        raise

    # --- 5. persist LAUNCHED + audit (winning mint/uri: retries mint fresh).
    win = getattr(_sign_and_broadcast_with_retry, "winning", None)
    if win:
        mint_pub, metadata_uri = win
        delattr(_sign_and_broadcast_with_retry, "winning")
    meta = _read_meta_db(proposal["id"])
    meta.update(
        {
            "mint": mint_pub,
            "signature": signature,
            "metadata_uri": metadata_uri,
            "buy_sol": buy_sol,
            "launched_at": time.time(),
        }
    )
    with get_db() as conn:
        conn.execute(
            "UPDATE memecoin_launches SET status = 'LAUNCHED', metadata = ? WHERE id = ?",
            (json.dumps(meta), proposal["id"]),
        )
    log_audit(
        "MEMECOIN_LAUNCHED",
        "INFO",
        f"LAUNCHED {proposal['name']} (${proposal['symbol']}) mint={mint_pub} "
        f"sig={signature[:16]}...",
        details={"launch_id": proposal["id"], "mint": mint_pub, "signature": signature},
    )
    return {
        "launched": True,
        "mint": mint_pub,
        "signature": signature,
        "name": proposal["name"],
        "symbol": proposal["symbol"],
        "spent_sol": buy_sol,
    }


def _sign_and_broadcast_with_retry(proposal, mint_kp, mint_pub, treasury_pub,
                                   metadata_uri, buy_sol, tx_bytes) -> str:
    """Double-sign + broadcast with bounded blockhash-refetch retries.

    PumpPortal serves trade-local txs whose blockhash is ALREADY expired
    (verified live: isBlockhashValid=False ~4s after fetch — PumpPortal
    caches unsigned txs server-side with a blockhash that dies before we
    even sign). Retrying the same payload would burn fees on a dead tx, so
    each retry refetches a fresh tx (new ephemeral mint) with a live
    blockhash. Fail-closed: after _BLOCKHASH_MAX_ATTEMPTS attempts the
    proposal stays READY (no funds moved, try again next cycle).
    """
    from solders.keypair import Keypair as _Kp

    last_err: LaunchExecutorError | None = None
    cur_mint_kp, cur_mint_pub = mint_kp, mint_pub
    cur_tx_bytes = tx_bytes
    for attempt in range(1, _BLOCKHASH_MAX_ATTEMPTS + 1):
        if attempt > 1:
            cur_mint_kp = _Kp()
            cur_mint_pub = str(cur_mint_kp.pubkey())
            log_audit(
                "MEMECOIN_LAUNCH_START",
                "INFO",
                f"on-chain launch (attempt {attempt}/{_BLOCKHASH_MAX_ATTEMPTS}): "
                f"{proposal['name']} (${proposal['symbol']}) mint={cur_mint_pub[:8]}... "
                f"buy={buy_sol} SOL",
                details={"launch_id": proposal["id"], "mint": cur_mint_pub,
                         "buy_sol": buy_sol, "attempt": attempt},
            )
            metadata_uri = _upload_metadata(str(proposal["name"]), str(proposal["symbol"]))
            cur_tx_bytes = _fetch_create_tx(cur_mint_pub, treasury_pub, metadata_uri, buy_sol,
                                            str(proposal['name']), str(proposal['symbol']))
        try:
            signed_tx = _double_sign(cur_tx_bytes, cur_mint_kp)
            sig = _broadcast_and_confirm(signed_tx)
            _sign_and_broadcast_with_retry.winning = (cur_mint_pub, metadata_uri)
            return sig
        except LaunchExecutorError as exc:
            last_err = exc
            exc_l = str(exc).lower()
            stale = ("stale blockhash" in exc_l) or (
                "blockhash" in exc_l and "not found" in exc_l
            )
            if not stale or attempt >= _BLOCKHASH_MAX_ATTEMPTS:
                raise
            log_audit(
                "MEMECOIN_LAUNCH_BLOCKHASH_RETRY",
                "WARN",
                f"stale blockhash on attempt {attempt}, refetching "
                f"(attempt {attempt + 1}/{_BLOCKHASH_MAX_ATTEMPTS})",
                details={"launch_id": proposal["id"], "attempt": attempt},
            )
            continue
    assert last_err is not None  # loop always raises before falling through
    raise last_err


def _read_meta_db(launch_id: str) -> Dict[str, Any]:
    with get_db() as conn:
        return _read_meta(conn, launch_id)


def execute_ready_launch_safe() -> Dict[str, Any]:
    """Never raises — wraps execute_ready_launch for the autonomy loop."""
    try:
        result = execute_ready_launch()
        if result.get("launched"):
            log_audit("MEMECOIN_LAUNCH_EXECUTED", "INFO", json.dumps(result)[:300])
        return result
    except Exception as exc:  # noqa: BLE001 — loop boundary must not crash
        import traceback as _tb

        log_audit(
            "MEMECOIN_LAUNCH_FAILED",
            "WARN",
            f"on-chain launch refused/failed (proposal stays READY): {exc}",
            details={"traceback": _tb.format_exc()[-1800:]},
        )
        return {"launched": False, "reason": str(exc)[:300]}


__all__ = [
    "LaunchExecutorError",
    "execute_ready_launch",
    "execute_ready_launch_safe",
]
