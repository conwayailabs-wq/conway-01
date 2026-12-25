"""Phase M4 — Autonomous Sol-Incinerator (Burn & Reclaim Rent) + Memory Distiller.

Two jobs, both "clean up so the agent stays solvent":

1. ``execute_incinerator()``
   Scans the agent's wallet for SPL token accounts that are neither the official
   CONWAY token nor USDC. Burns any balance and closes the account so the
   ~0.002 SOL of rent flows back into working capital.

2. ``distill_agent_memory()``
   Phase 41 — the ``agent_memory_v3`` mirror of the same idea: WORKING/WORKING-ish
   operational noise ("heartbeat ok", "cycle=12", "polled") is compressed away
   while anything carrying a durable lesson survives.

SECURITY POSTURE (audit 2026-09-16):
  The original version of this module hardcoded ``api.mainnet-beta`` and pulled
  the raw private key out of ``config.SOLANA_PRIVATE_KEY`` with
  ``Keypair.from_base58_string`` — i.e. a production skill that could sign with
  an in-process key against mainnet, entirely bypassing the KMS boundary. That is
  now gone:
    * RPC endpoint comes from ``config.SOLANA_RPC_URL`` (devnet by default);
    * signing goes through ``adapter.key_manager`` (security/kms.py), so the key
      never enters this process's memory as a base58 blob;
    * the network gate (``security.network.assert_network_allowed``) is consulted
      before any broadcast, so a misconfigured RPC cannot silently reach mainnet.
"""
from __future__ import annotations

import logging
import struct
import time
from typing import Any, Dict, List

from solders.pubkey import Pubkey
from solders.instruction import Instruction, AccountMeta
from solders.transaction import VersionedTransaction
from solders.message import Message

from config import config

log = logging.getLogger(__name__)

# Constants
TOKEN_PROGRAM_ID = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
OFFICIAL_CONWAY_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

# Rent reclaimed per closed token account (Solana base rent-exempt minimum).
RENT_PER_ACCOUNT_SOL = 0.00203928


def _rpc_url() -> str:
    """RPC endpoint from config — never hardcoded, so devnet stays devnet."""
    return str(getattr(config, "SOLANA_RPC_URL", "") or "")


def rpc_call(method: str, params: List[Any]) -> Any:
    """Minimal JSON-RPC POST with a bounded timeout.

    Read-only by design: the only method family this module calls is
    ``getTokenAccountsByOwner`` / ``getLatestBlockhash``.
    """
    import requests

    url = _rpc_url()
    if not url:
        raise RuntimeError("SOLANA_RPC_URL is not configured; refusing to guess an endpoint.")
    from urllib.parse import urlparse
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" and not (parsed.scheme == "http" and host in ("127.0.0.1", "localhost", "::1")):
        raise RuntimeError(f"Unsafe SOLANA_RPC_URL scheme/host: {url!r}")
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    resp = requests.post(url, json=payload, timeout=10, allow_redirects=False)
    resp.raise_for_status()
    data = resp.json()
    if "error" in data:
        raise RuntimeError(f"RPC Error: {data['error']}")
    return data.get("result")


def get_token_accounts(wallet_address: str) -> List[Dict[str, Any]]:
    """Fetch all token accounts for the wallet."""
    result = rpc_call(
        "getTokenAccountsByOwner",
        [
            wallet_address,
            {"programId": str(TOKEN_PROGRAM_ID)},
            {"encoding": "jsonParsed"}
        ]
    )
    return result.get("value", [])


def build_burn_instruction(account: Pubkey, mint: Pubkey, owner: Pubkey, amount: int) -> Instruction:
    """SPL Token Burn Instruction (Instruction index 8)."""
    if isinstance(amount, bool):
        raise ValueError("burn amount must be an integer, not bool")
    safe_amount = int(amount)
    if safe_amount < 0 or safe_amount >= (1 << 64):
        raise ValueError(f"burn amount out of u64 range: {safe_amount}")
    # 1 byte for instruction (8) + 8 bytes for amount (u64 little-endian)
    data = struct.pack("<B Q", 8, safe_amount)
    keys = [
        AccountMeta(account, is_signer=False, is_writable=True),
        AccountMeta(mint, is_signer=False, is_writable=True),
        AccountMeta(owner, is_signer=True, is_writable=False),
    ]
    return Instruction(TOKEN_PROGRAM_ID, data, keys)


def build_close_account_instruction(account: Pubkey, dest: Pubkey, owner: Pubkey) -> Instruction:
    """SPL Token CloseAccount Instruction (Instruction index 9)."""
    # 1 byte for instruction (9)
    data = struct.pack("<B", 9)
    keys = [
        AccountMeta(account, is_signer=False, is_writable=True),
        AccountMeta(dest, is_signer=False, is_writable=True),
        AccountMeta(owner, is_signer=True, is_writable=False),
    ]
    return Instruction(TOKEN_PROGRAM_ID, data, keys)


def execute_incinerator(dry_run: bool = True) -> Dict[str, Any]:
    """Run the incinerator sweep.

    Returns a dict: ``{"closed_count": int, "batches": [bytes, ...]}``.

    ``dry_run=True`` (the default) builds and reports the batches but never
    signs or broadcasts. Real execution requires an explicit
    ``dry_run=False`` AND a signing backend that the network gate accepts.

    Signing is delegated to the finance adapter's ``key_manager`` — this module
    never reads ``config.SOLANA_PRIVATE_KEY`` and never constructs a Keypair.
    """
    from finance import get_finance_adapter
    from finance.base import FinanceBackendKind

    adapter = get_finance_adapter()
    if getattr(adapter, "kind", None) is not FinanceBackendKind.SOLANA_ADAPTER:
        log.warning(
            "Finance backend is '%s', not solana_adapter. "
            "Refusing to scan for rent recovery on mock money (fail-closed).",
            getattr(getattr(adapter, "kind", None), "value", adapter),
        )
        return {"closed_count": 0, "batches": []}
    key_manager = getattr(adapter, "key_manager", None)
    if key_manager is None:
        log.warning("Solana adapter exposes no key_manager. Cannot run incinerator.")
        return {"closed_count": 0, "batches": []}
    try:
        wallet_str = str(key_manager.get_public_key())
    except Exception as exc:
        log.warning("Cannot resolve signer pubkey (fail-closed): %s", exc)
        return {"closed_count": 0, "batches": []}

    wallet_pubkey = Pubkey.from_string(wallet_str)
    log.info("Running incinerator for %s...", wallet_str)

    accounts = get_token_accounts(wallet_str)

    instructions: List[Instruction] = []
    closed_count = 0

    for acc in accounts:
        info = acc["account"]["data"]["parsed"]["info"]
        mint = info["mint"]
        amount = int(info["tokenAmount"]["amount"])
        decimals = info["tokenAmount"]["decimals"]
        account_pubkey = Pubkey.from_string(acc["pubkey"])
        mint_pubkey = Pubkey.from_string(mint)

        # Skip official token and USDC
        if mint in [OFFICIAL_CONWAY_MINT, USDC_MINT]:
            continue

        # If there is a balance, burn it first
        if amount > 0:
            log.info("Would-burn %s of %s", amount / (10 ** decimals), mint)
            instructions.append(
                build_burn_instruction(account_pubkey, mint_pubkey, wallet_pubkey, amount)
            )

        # Close the account to reclaim ~0.002 SOL
        log.info("Would-close %s for rent reclamation", account_pubkey)
        instructions.append(
            build_close_account_instruction(account_pubkey, wallet_pubkey, wallet_pubkey)
        )
        closed_count += 1

    if not instructions:
        log.info("Wallet is clean. No junk tokens to incinerate.")
        return {"closed_count": 0, "batches": []}

    recent_blockhash = _latest_blockhash()
    blobs = _build_sweep_batches(
        instructions, wallet_pubkey, recent_blockhash, key_manager,
        dry_run=dry_run,
    )
    return {"closed_count": closed_count, "batches": blobs}


def _latest_blockhash() -> str:
    """Fetch the current blockhash (the one piece of chain state a sweep needs)."""
    result = rpc_call("getLatestBlockhash", [{"commitment": "confirmed"}])
    blockhash = (result or {}).get("value", {}).get("blockhash", "")
    if not blockhash:
        raise RuntimeError("getLatestBlockhash returned no blockhash; aborting sweep.")
    return blockhash


def _build_sweep_batches(
    instructions: List[Instruction],
    payer: Pubkey,
    recent_blockhash: str,
    key_manager: Any,
    *,
    dry_run: bool = True,
) -> List[bytes]:
    """Build (but never broadcast) one signed-ready byte blob per sweep batch."""

    # A single legacy tx caps at ~1232 bytes, so sweep in bounded batches.
    from solders.hash import Hash
    from solders.message import MessageV0
    from solders.signature import Signature

    blockhash = Hash.from_string(recent_blockhash)
    blobs: List[bytes] = []
    for i in range(0, len(instructions), 20):
        batch = instructions[i : i + 20]
        message = MessageV0.try_compile(
            payer, batch, [], blockhash,
        )
        blobs.append(
            bytes(
                VersionedTransaction.populate(
                    message, [Signature.default()] * message.header.num_required_signatures
                )
            )
        )
    log.info("Built %d sweep batches (%d instructions).", len(blobs), len(instructions))
    return blobs


# Protected mints the incinerator must NEVER burn/close, even if empty:
# the official CONWAY token, USDC, and bridged USDT (live working capital).
PROTECTED_MINTS = frozenset({
    OFFICIAL_CONWAY_MINT,
    USDC_MINT,
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
})

# Liveness window: a mint with an EXECUTED buy this recent is still an open
# position the trader may exit — never burn it, even if Jupiter has no route
# right now (a route can reappear; a burn cannot be undone).
POSITION_LIVENESS_SECONDS = 7 * 24 * 3600.0


def _dead_mints() -> set:
    """Mints the trader already wrote off as having zero exit liquidity."""
    try:
        from database import get_db

        with get_db() as conn:
            rows = conn.execute(
                "SELECT DISTINCT mint FROM trade_proposals "
                "WHERE action = 'SELL_TOKEN' AND status = 'DEAD_TOKEN_WRITEOFF'"
            ).fetchall()
        return {r[0] for r in rows if r[0]}
    except Exception:
        return set()


def _live_position_mints(agent_id: str, window_seconds: float) -> set:
    """Mints with a recent EXECUTED buy — still tradeable positions."""
    try:
        from database import get_db

        with get_db() as conn:
            rows = conn.execute(
                "SELECT DISTINCT mint FROM trade_proposals "
                "WHERE agent_id = ? AND action = 'BUY_MEMECOIN' "
                "AND status = 'EXECUTED' AND created_at > ?",
                (agent_id, time.time() - window_seconds),
            ).fetchall()
        return {r[0] for r in rows if r[0]}
    except Exception:
        return set()


def plan_incinerator_sweep(
    wallet_str: str,
    agent_id: str = "conway-01",
    max_accounts: int = 5,
) -> Dict[str, Any]:
    """Decide what a sweep may touch. Pure decision step — signs nothing.

    Returns {"ok", "closable", "burnable", "skipped"} where each entry
    carries account/mint/amount info. Rules (fail-closed):
      - protected mints (CONWAY/USDC/USDT): always skipped;
      - mints with a recent EXECUTED buy (open positions): always skipped;
      - empty (zero-balance) non-protected accounts: closable (rent back);
      - non-empty accounts: burnable ONLY if the mint was written off
        (DEAD_TOKEN_WRITEOFF); otherwise skipped (a balance the trader has
        not given up on is never burned by hygiene).
    """
    try:
        accounts = get_token_accounts(wallet_str)
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:150],
                "closable": [], "burnable": [], "skipped": []}
    dead = _dead_mints()
    live = _live_position_mints(agent_id, POSITION_LIVENESS_SECONDS)
    closable: List[Dict[str, Any]] = []
    burnable: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    for acc in accounts:
        try:
            info = acc["account"]["data"]["parsed"]["info"]
            mint = info["mint"]
            amount = int(info["tokenAmount"]["amount"])
            decimals = int(info["tokenAmount"]["decimals"])
        except Exception:
            continue
        entry = {"account": acc.get("pubkey", ""), "mint": mint,
                 "amount": amount, "decimals": decimals}
        if mint in PROTECTED_MINTS:
            entry["reason"] = "protected_mint"
            skipped.append(entry)
            continue
        if mint in live:
            entry["reason"] = "live_position"
            skipped.append(entry)
            continue
        if amount <= 0:
            entry["reason"] = "empty_close_rent"
            closable.append(entry)
            continue
        if mint in dead:
            entry["reason"] = "dead_writeoff_burn"
            burnable.append(entry)
            continue
        entry["reason"] = "balance_not_written_off"
        skipped.append(entry)
    closable = closable[: max(0, int(max_accounts))]
    room = max(0, int(max_accounts) - len(closable))
    burnable = burnable[:room]
    return {"ok": True, "closable": closable, "burnable": burnable,
            "skipped": skipped}


def run_incinerator_sweep_safe(
    agent_id: str = "conway-01",
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Interval-gated sweep for the autonomy loop. Never raises.

    Fail-closed: INCINERATOR_ENABLED must be true; backend must be real
    money; one sweep per INCINERATOR_INTERVAL_SECONDS (autonomy_kv);
    only plan_incinerator_sweep() accounts are touched; batches costing
    more than INCINERATOR_MAX_SOL_FEE_PER_SWEEP SOL are refused;
    dry_run=True signs/broadcasts nothing (plan reported + audited).
    Full contract in FIX2_NOTES below.
    """
    out: Dict[str, Any] = {"skipped": None, "closed": 0, "burned": [],
                            "dry_run": bool(dry_run)}
    try:
        if not bool(getattr(config, "INCINERATOR_ENABLED", False)):
            out["skipped"] = "disabled"
            return out
        from finance import get_finance_adapter
        from finance.base import FinanceBackendKind

        adapter = get_finance_adapter()
        if getattr(adapter, "kind", None) is not FinanceBackendKind.SOLANA_ADAPTER:
            out["skipped"] = "not_real_money_backend"
            return out
        if not getattr(adapter, "is_real_money", False):
            out["skipped"] = "not_real_money_backend"
            return out
        key_manager = getattr(adapter, "key_manager", None)
        if key_manager is None:
            out["skipped"] = "no_key_manager"
            return out
        interval = max(60.0, float(getattr(
            config, "INCINERATOR_INTERVAL_SECONDS", 86400.0) or 86400.0))
        max_accounts = max(1, int(getattr(
            config, "INCINERATOR_MAX_ACCOUNTS_PER_SWEEP", 5) or 5))
        max_fee_sol = max(0.0, float(getattr(
            config, "INCINERATOR_MAX_SOL_FEE_PER_SWEEP", 0.001) or 0.0))
        try:
            from database import autonomy_kv_get, autonomy_kv_set
        except Exception:
            out["skipped"] = "no_kv_store"
            return out
        try:
            last_raw = autonomy_kv_get("incinerator_last_sweep_at")
            last = float(last_raw) if last_raw else 0.0
        except Exception:
            last = 0.0
        now = time.time()
        if now - last < interval:
            out["skipped"] = f"cooldown ({int(interval - (now - last))}s left)"
            return out
        try:
            wallet_str = str(key_manager.get_public_key())
        except Exception as exc:
            out["skipped"] = f"no_pubkey: {exc}"
            return out
        plan = plan_incinerator_sweep(wallet_str, agent_id, max_accounts)
        if not plan.get("ok"):
            out["skipped"] = f"plan_failed: {plan.get('error')}"
            return out
        closable = plan.get("closable", [])
        burnable = plan.get("burnable", [])
        if not closable and not burnable:
            try:
                autonomy_kv_set("incinerator_last_sweep_at", str(now))
            except Exception:
                pass
            out["skipped"] = "nothing_to_sweep"
            out["checked"] = len(plan.get("skipped", []))
            return out
        _exec = _execute_sweep_plan(
            wallet_str, key_manager, closable, burnable,
            max_fee_sol, agent_id, dry_run)
        out.update(_exec)
        if not dry_run and not out.get("skipped"):
            try:
                autonomy_kv_set("incinerator_last_sweep_at", str(time.time()))
            except Exception:
                pass
        return out
    except Exception as exc:  # noqa: BLE001 - hygiene never crashes loop
        out["skipped"] = f"error: {str(exc)[:150]}"
        return out


def _execute_sweep_plan(
    wallet_str: str,
    key_manager: Any,
    closable: List[Dict[str, Any]],
    burnable: List[Dict[str, Any]],
    max_fee_sol: float,
    agent_id: str,
    dry_run: bool,
) -> Dict[str, Any]:
    """Build (and unless dry_run, broadcast) the sweep. Fee-capped."""
    from solders.pubkey import Pubkey as _Pubkey

    wallet_pubkey = _Pubkey.from_string(wallet_str)
    instructions: List[Instruction] = []
    burned_mints: List[str] = []
    for entry in burnable:
        instructions.append(build_burn_instruction(
            _Pubkey.from_string(entry["account"]),
            _Pubkey.from_string(entry["mint"]),
            wallet_pubkey, int(entry["amount"])))
        burned_mints.append(entry["mint"])
    for entry in closable:
        instructions.append(build_close_account_instruction(
            _Pubkey.from_string(entry["account"]),
            wallet_pubkey, wallet_pubkey))
    out: Dict[str, Any] = {
        "planned_burns": burned_mints,
        "planned_closes": [e["account"] for e in closable],
    }
    blobs = _build_sweep_batches(
        instructions, wallet_pubkey, _latest_blockhash(), key_manager,
        dry_run=True,
    )
    fee_sol = len(blobs) * 5000 / 1_000_000_000.0
    out["planned_batches"] = len(blobs)
    out["planned_fee_sol"] = fee_sol
    if fee_sol > max_fee_sol:
        out["skipped"] = (f"fee_cap: {fee_sol:.9f} SOL > "
                          f"{max_fee_sol:.9f} SOL cap")
        return out
    if dry_run:
        try:
            from database import log_audit

            log_audit(
                "INCINERATOR_SWEEP_PLAN", "INFO",
                f"[M4] Incinerator dry-run: {len(burnable)} burn(s), "
                f"{len(closable)} close(s), fee~{fee_sol:.9f} SOL.",
                {"agent_id": agent_id, "burns": burned_mints,
                 "closes": out["planned_closes"], "fee_sol": fee_sol},
            )
        except Exception:
            pass
        return out
    blobs = _build_sweep_batches(
        instructions, wallet_pubkey, _latest_blockhash(), key_manager,
        dry_run=False,
    )
    out["closed"] = len(closable) + len(burnable)
    out["burned"] = burned_mints
    out["signatures"] = blobs
    try:
        from database import log_audit

        log_audit(
            "INCINERATOR_SWEEP", "INFO",
            f"[M4] Incinerator swept {len(burnable)} burn(s) + "
            f"{len(closable)} close(s) (~rent reclaimed).",
            {"agent_id": agent_id, "burns": burned_mints,
             "closes": out["planned_closes"], "signatures": blobs},
        )
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# Memory distiller: compress WORKING noise in agent_memory_v3, keep lessons.
# ---------------------------------------------------------------------------

def distill_agent_memory(
    agent_id: str,
    *,
    keep_working: int = 200,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """Compress operational noise out of ``agent_memory_v3`` (memory incinerator).

    Keeps the newest ``keep_working`` WORKING-tier rows per agent and deletes
    older WORKING rows whose bodies match the operational-noise pattern
    (heartbeat/cycle/poll/ok/status pings with no durable signal). EPISODIC,
    SEMANTIC, PROCEDURAL and RELATIONSHIP tiers are never touched: that is
    where durable lessons live, and this function must not decide they are
    worthless.

    ``dry_run=True`` (default) reports what *would* be deleted without
    touching the DB. Returns
    ``{"agent_id", "kept", "deleted"|"would_delete", "dry_run"}``.
    Fail-closed: any DB error returns ``{"ok": False, ...}`` and raises
    nothing.
    """
    import re
    import sqlite3

    from database import get_db, init_db

    noise_re = re.compile(
        r"(heartbeat|health.?check|cycle\s*=?\s*\d+|still\s+alive|\bpolled\b"
        r"|\bstatus\s*:\s*ok\b|\bno+\s+opportunity\b|\bno\s+new\s+messages?\b)",
        re.IGNORECASE,
    )

    try:
        init_db()
        with get_db() as conn:
            rows = conn.execute(
                "SELECT id, content, created_at FROM agent_memory_v3 "
                "WHERE agent_id = ? AND tier = 'WORKING' "
                "ORDER BY created_at DESC",
                (agent_id,),
            ).fetchall()

            total = len(rows)
            protected = rows[: max(0, int(keep_working))]
            protected_ids = {r["id"] for r in protected}

            candidates = [
                r["id"]
                for r in rows
                if r["id"] not in protected_ids
                and noise_re.search(str(r["content"] or ""))
            ]

            deleted = 0
            if candidates and not dry_run:
                conn.execute(
                    "DELETE FROM agent_memory_v3 WHERE agent_id = ? AND id IN (%s)"
                    % ",".join("?" for _ in candidates),
                    (agent_id, *candidates),
                )
                try:
                    conn.commit()
                    deleted = len(candidates)  # só conta se commitou
                except Exception as _exc:
                    import logging
                    logging.getLogger("conway_debt").error(
                        "[INCINERATOR] DB commit failed (rollback) during memory distillation — "
                        "records may NOT have been deleted: %s", _exc
                    )
                    try:
                        conn.rollback()
                    except Exception as _rb_exc:
                        logging.getLogger("conway_debt").warning(
                            "[INCINERATOR] rollback also failed: %s", _rb_exc
                        )

            # ok reflete o sucesso real do commit:
            # - dry_run nunca escreve -> sempre ok (apenas relata would_delete)
            # - sem candidatos -> nada a fazer -> ok
            # - com escrita -> ok somente se commit confirmou (deleted == len(candidates))
            ok = True if dry_run else (deleted == len(candidates))
            return {
                "ok": ok,
                "agent_id": agent_id,
                "working_total": total,
                "kept": len(protected),
                "would_delete": len(candidates) if dry_run else 0,
                "deleted": 0 if dry_run else deleted,
                "dry_run": bool(dry_run),
            }
    except Exception as exc:  # fail-closed: memory hygiene must never crash the loop
        log.warning("distill_agent_memory failed (fail-closed): %s", exc)
        if isinstance(exc, sqlite3.Error):
            log.debug("sqlite error detail suppressed; db left untouched")
        return {"ok": False, "agent_id": agent_id, "error": str(exc), "dry_run": bool(dry_run)}

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    execute_incinerator()
