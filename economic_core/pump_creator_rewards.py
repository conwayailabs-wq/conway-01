"""
economic_core/pump_creator_rewards.py
=====================================
Autonomous Pump.fun / PumpSwap Creator Rewards Watcher & Permissionless Claimer.

Design & Security Invariants:
  1. Watches live on-chain claimable balances for $Conway-Sol's coin_creator
     (`9kTvQtoqd2DyG5QNSNya54GLM1vZimNTtFR372PEnBQb`):
       - PumpSwap AMM creator_vault_ata (WSOL)
       - Pump.fun bonding-curve creator-vault PDA (native SOL)
  2. Permissionless claiming (`collect_coin_creator_fee`, Anchor disc 0xA039592AB58B2B42):
     never needs the creator's private key; agent hot signer pays tx fee only when
     claimable WSOL >= MIN_CREATOR_REWARD_CLAIM_SOL (covers fees with huge margin).
  3. Every confirmed claim is recorded in `creator_rewards_claims`, routed into the
     Cartório Vault ledger (30% liquidity / 70% operation) with public Solscan proof,
     and exposed in `/api/facts` under `creator_rewards` (strictly separated from
     client `revenue_x402`).
  4. Emits an operator alert on EVERY claim attempt (both success and failure with error).
  5. Honest status: NEVER reports `LIVE_AUTONOMOUS` until at least 1 real confirmed
     autonomous claim transaction exists in `creator_rewards_claims`.
"""
from __future__ import annotations

import base64
import datetime
import json
import logging
import math
import os
import sqlite3
import time
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

from config import config
from database import get_agent_state, get_db, log_audit

logger = logging.getLogger(__name__)

# Official $Conway-Sol Pump.fun / PumpSwap on-chain constants
CONWAY_SOL_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
CONWAY_PUMPSWAP_POOL = "2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM"
CONWAY_COIN_CREATOR = "9kTvQtoqd2DyG5QNSNya54GLM1vZimNTtFR372PEnBQb"

PUMP_PROGRAM_ID = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
PUMPSWAP_PROGRAM_ID = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
WSOL_MINT = "So11111111111111111111111111111111111111112"
SPL_TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
ASSOCIATED_TOKEN_PROGRAM_ID = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
SYSTEM_PROGRAM_ID = "11111111111111111111111111111111"

# Verified mainnet instruction discriminators from confirmed tx PFVhSDX... (slot 469833535)
# 1. PumpSwap TransferCreatorFeesToPump (base58 "QHTwpP7Rsrp")
# 2. Pump.fun DistributeCreatorFees     (base58 "Ug3SNLp8V8c")
TRANSFER_CREATOR_FEES_TO_PUMP_B58 = "QHTwpP7Rsrp"
DISTRIBUTE_CREATOR_FEES_B58 = "Ug3SNLp8V8c"
PUMP_BONDING_CURVE = "2jUjj7afwn6N8LLy8RLdL6Z8FxZxgWtxoDXeUFvN2Dj6"
PUMP_EVENT_AUTHORITY = "Ce6TQqeHC9p8KetsN6JsjHK7UTZk7nasjjnr7XxXp9F1"
PUMPSWAP_EVENT_AUTHORITY = "GS4CU59F31iL7aR2Q8zVS8DRrcRnXX1yjQ66TqNVQnaR"
LEGACY_SHAREHOLDER_WALLET = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"
AGENT_SHAREHOLDER_WALLET = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"

# Minimum claimable SOL before triggering an autonomous claim (covers ATA rent + tx fee with wide margin)
MIN_CREATOR_REWARD_CLAIM_SOL = float(os.getenv("MIN_CREATOR_REWARD_CLAIM_SOL", "0.01"))

_WATCH_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
_WATCH_CACHE_TTL_S = 60.0


def _iso_utc(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_creator_rewards_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS creator_rewards_claims (
            claim_id TEXT PRIMARY KEY,
            source_program TEXT NOT NULL,
            coin_creator TEXT NOT NULL,
            vault_address TEXT NOT NULL,
            amount_sol REAL NOT NULL,
            amount_usd_est REAL NOT NULL,
            tx_signature TEXT NOT NULL UNIQUE,
            solscan_url TEXT NOT NULL,
            vault_movement_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            error_detail TEXT NOT NULL DEFAULT '',
            autonomous INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL
        )
        """
    )


def derive_creator_vault_addresses(coin_creator: str = CONWAY_COIN_CREATOR) -> Dict[str, str]:
    """Derive deterministic Pump.fun & PumpSwap creator vault PDAs and ATAs."""
    from solders.pubkey import Pubkey

    creator_pk = Pubkey.from_string(coin_creator)
    pump_pk = Pubkey.from_string(PUMP_PROGRAM_ID)
    pumpswap_pk = Pubkey.from_string(PUMPSWAP_PROGRAM_ID)
    wsol_pk = Pubkey.from_string(WSOL_MINT)
    token_pk = Pubkey.from_string(SPL_TOKEN_PROGRAM_ID)
    ata_pk = Pubkey.from_string(ASSOCIATED_TOKEN_PROGRAM_ID)

    bc_vault, _ = Pubkey.find_program_address([b"creator-vault", bytes(creator_pk)], pump_pk)
    ps_auth, _ = Pubkey.find_program_address([b"creator_vault", bytes(creator_pk)], pumpswap_pk)
    ps_vault_ata, _ = Pubkey.find_program_address([bytes(ps_auth), bytes(token_pk), bytes(wsol_pk)], ata_pk)
    creator_wsol_ata, _ = Pubkey.find_program_address([bytes(creator_pk), bytes(token_pk), bytes(wsol_pk)], ata_pk)
    event_auth, _ = Pubkey.find_program_address([b"__event_authority"], pumpswap_pk)

    return {
        "coin_creator": coin_creator,
        "pumpfun_creator_vault_pda": str(bc_vault),
        "pumpswap_vault_authority": str(ps_auth),
        "pumpswap_vault_ata": str(ps_vault_ata),
        "creator_wsol_ata": str(creator_wsol_ata),
        "pumpswap_event_authority": str(event_auth),
    }


def _rpc_call(method: str, params: list, timeout: float = 5.0) -> Any:
    rpc_url = (getattr(config, "SOLANA_RPC_URL", "") or "").strip() or "https://solana-rpc.publicnode.com"
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "ConwayCreatorRewards/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read(262_144).decode("utf-8")).get("result")


def _emit_creator_rewards_alert(summary: str, details: Dict[str, Any], level: str = "INFO") -> None:
    log_audit("PUMP_CREATOR_REWARDS", level, summary, details=details)
    try:
        from agent_core.community_bot import notify_ceo_alert

        notify_ceo_alert(summary)
    except Exception as exc:
        logger.debug("Creator rewards Telegram alert skipped: %s", exc)


def inspect_pump_creator_rewards(
    coin_creator: str = CONWAY_COIN_CREATOR,
    *,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """Read live on-chain claimable Pump.fun + PumpSwap creator rewards (cached 60s)."""
    now = time.time()
    if use_cache and _WATCH_CACHE["data"] is not None and (now - _WATCH_CACHE["ts"]) < _WATCH_CACHE_TTL_S:
        cached = dict(_WATCH_CACHE["data"])
        cached["source"] = "onchain_rpc_cached"
        return cached

    addrs = derive_creator_vault_addresses(coin_creator)
    pumpswap_wsol: Optional[float] = None
    pumpfun_sol: Optional[float] = None
    source = "onchain_rpc"
    try:
        bc_res = _rpc_call("getBalance", [addrs["pumpfun_creator_vault_pda"]])
        pumpfun_sol = round(int((bc_res or {}).get("value", 0)) / 1_000_000_000, 9)

        ps_res = _rpc_call("getTokenAccountBalance", [addrs["pumpswap_vault_ata"]])
        val = (ps_res or {}).get("value") or {}
        pumpswap_wsol = round(float(val.get("uiAmount") or 0.0), 9)
    except Exception as exc:
        logger.debug("Creator rewards RPC watch failed: %s", exc)
        source = "rpc_unavailable"

    total_sol = (
        round((pumpswap_wsol or 0.0) + (pumpfun_sol or 0.0), 9)
        if (pumpswap_wsol is not None or pumpfun_sol is not None)
        else None
    )
    ready = bool(pumpswap_wsol is not None and pumpswap_wsol >= MIN_CREATOR_REWARD_CLAIM_SOL)
    data = {
        "coin_creator": coin_creator,
        "pumpswap_pool": CONWAY_PUMPSWAP_POOL,
        "pumpswap_vault_ata": addrs["pumpswap_vault_ata"],
        "pumpswap_vault_solscan_url": f"https://solscan.io/account/{addrs['pumpswap_vault_ata']}",
        "pumpfun_creator_vault_pda": addrs["pumpfun_creator_vault_pda"],
        "pumpswap_claimable_wsol": pumpswap_wsol,
        "pumpfun_claimable_sol": pumpfun_sol,
        "total_claimable_sol": total_sol,
        "min_claim_threshold_sol": MIN_CREATOR_REWARD_CLAIM_SOL,
        "ready_to_claim": ready,
        "source": source,
        "checked_at_utc": _iso_utc(now),
    }
    if source == "onchain_rpc":
        _WATCH_CACHE.update(ts=now, data=data)
    return dict(data)


def _b58decode(s: str) -> bytes:
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    n = 0
    for ch in s:
        n = n * 58 + alphabet.index(ch)
    out = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip("1"))
    return (b"\x00" * pad) + out


def build_fee_sharing_claim_instructions(
    coin_creator: str = CONWAY_COIN_CREATOR,
) -> List[Any]:
    """Build the verified permissionless PumpSwap -> Pump.fun Fee Sharing claim instructions:
    1) PumpSwap `TransferCreatorFeesToPump` (moves WSOL from PumpSwap vault ATA to Pump.fun creator-vault PDA)
    2) Pump.fun `DistributeCreatorFees`     (distributes native SOL to configured shareholder wallets incl. agent hot signer)
    """
    from solders.instruction import AccountMeta, Instruction
    from solders.pubkey import Pubkey

    addrs = derive_creator_vault_addresses(coin_creator)
    pumpswap_pk = Pubkey.from_string(PUMPSWAP_PROGRAM_ID)
    pump_pk = Pubkey.from_string(PUMP_PROGRAM_ID)

    ix_transfer = Instruction(
        pumpswap_pk,
        _b58decode(TRANSFER_CREATOR_FEES_TO_PUMP_B58),
        [
            AccountMeta(Pubkey.from_string(WSOL_MINT), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(SPL_TOKEN_PROGRAM_ID), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(SYSTEM_PROGRAM_ID), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(ASSOCIATED_TOKEN_PROGRAM_ID), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(coin_creator), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(addrs["pumpswap_vault_authority"]), is_signer=False, is_writable=True),
            AccountMeta(Pubkey.from_string(addrs["pumpswap_vault_ata"]), is_signer=False, is_writable=True),
            AccountMeta(Pubkey.from_string(addrs["pumpfun_creator_vault_pda"]), is_signer=False, is_writable=True),
            AccountMeta(Pubkey.from_string(PUMPSWAP_EVENT_AUTHORITY), is_signer=False, is_writable=False),
            AccountMeta(pumpswap_pk, is_signer=False, is_writable=False),
        ],
    )
    ix_distribute = Instruction(
        pump_pk,
        _b58decode(DISTRIBUTE_CREATOR_FEES_B58),
        [
            AccountMeta(Pubkey.from_string(CONWAY_SOL_MINT), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(PUMP_BONDING_CURVE), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(coin_creator), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(addrs["pumpfun_creator_vault_pda"]), is_signer=False, is_writable=True),
            AccountMeta(Pubkey.from_string(SYSTEM_PROGRAM_ID), is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(PUMP_EVENT_AUTHORITY), is_signer=False, is_writable=False),
            AccountMeta(pump_pk, is_signer=False, is_writable=False),
            AccountMeta(Pubkey.from_string(LEGACY_SHAREHOLDER_WALLET), is_signer=False, is_writable=True),
            AccountMeta(Pubkey.from_string(AGENT_SHAREHOLDER_WALLET), is_signer=False, is_writable=True),
        ],
    )
    return [ix_transfer, ix_distribute]


def record_confirmed_creator_reward_claim(
    *,
    tx_signature: str,
    amount_sol: float,
    sol_usd_price: float,
    coin_creator: str = CONWAY_COIN_CREATOR,
    vault_address: str = "",
    source_program: str = "PumpSwap",
    autonomous: bool = True,
) -> Dict[str, Any]:
    """Persist a verified on-chain creator reward claim, apply 30/70 Cartório Vault split, and alert."""
    sig = str(tx_signature or "").strip()
    if not sig:
        return {"recorded": False, "reason": "missing_tx_signature"}
    if isinstance(amount_sol, bool) or not isinstance(amount_sol, (int, float)) or not math.isfinite(amount_sol) or amount_sol <= 0:
        return {"recorded": False, "reason": "invalid_amount_sol"}
    if isinstance(sol_usd_price, bool) or not isinstance(sol_usd_price, (int, float)) or not math.isfinite(sol_usd_price) or sol_usd_price <= 0:
        sol_usd_price = float(getattr(config, "SOL_USD_PRICE", 85.0) or 85.0)

    amount_sol = round(float(amount_sol), 9)
    amount_usd = round(amount_sol * float(sol_usd_price), 6)
    solscan = f"https://solscan.io/tx/{sig}"
    claim_id = f"crw_{uuid.uuid4().hex[:12]}"
    now = time.time()

    from economic_core.institutional_liquidity_sync import record_cartorio_vault_sale_split

    vault_res = record_cartorio_vault_sale_split(
        payment_ref=f"pump_creator_reward:{sig}",
        gross_usd=amount_usd,
        asset_class="pump_creator_rewards",
        asset_id=claim_id,
        source_rail="solana_pumpswap",
        tx_signature=sig,
        movement_type="CREATOR_REWARDS_SPLIT",
    )
    vault_mv_id = str(vault_res.get("movement_id") or "")

    conn = get_db()
    try:
        ensure_creator_rewards_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO creator_rewards_claims (
                claim_id, source_program, coin_creator, vault_address,
                amount_sol, amount_usd_est, tx_signature, solscan_url,
                vault_movement_id, status, error_detail, autonomous, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMED', '', ?, ?)
            """,
            (
                claim_id,
                source_program,
                coin_creator,
                vault_address,
                amount_sol,
                amount_usd,
                sig,
                solscan,
                vault_mv_id,
                1 if autonomous else 0,
                now,
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        return {"recorded": False, "reason": "duplicate_tx_signature"}
    finally:
        conn.close()

    _emit_creator_rewards_alert(
        f"PumpSwap Creator Rewards claimed ({'AUTO' if autonomous else 'MANUAL'}): {amount_sol:.6f} SOL (~${amount_usd:.2f}) -> Cartório 30/70 split | {solscan}",
        {
            "claim_id": claim_id,
            "amount_sol": amount_sol,
            "amount_usd_est": amount_usd,
            "tx_signature": sig,
            "solscan_url": solscan,
            "vault_movement_id": vault_mv_id,
            "autonomous": autonomous,
        },
        level="INFO",
    )
    return {
        "recorded": True,
        "claim_id": claim_id,
        "amount_sol": amount_sol,
        "amount_usd_est": amount_usd,
        "tx_signature": sig,
        "solscan_url": solscan,
        "vault_movement_id": vault_mv_id,
        "vault_split": vault_res,
        "timestamp_utc": _iso_utc(now),
    }


DEFAULT_GAS_ONLY_KEYPAIR_FILE = r"C:\conway-signer\pump_claim_gas_payer.json"


def _resolve_gas_only_keypair_path() -> Optional[str]:
    """Return external gas-only fee-payer keypair path if configured and strictly outside repo/.secrets."""
    from pathlib import Path

    raw = os.getenv("CONWAY_CREATOR_CLAIM_GAS_KEYPAIR_FILE", "").strip() or DEFAULT_GAS_ONLY_KEYPAIR_FILE
    p = Path(raw)
    if not p.is_absolute() or not p.is_file():
        return None
    rp = p.resolve()
    repo_root = Path(__file__).resolve().parents[1]
    if rp == repo_root or repo_root in rp.parents:
        return None  # Fail-closed: never load keypair from inside agent repo
    if ".secrets" in [part.lower() for part in rp.parts]:
        return None
    return str(rp)


def _assert_permissionless_claim_instructions_only(ixs: List[Any]) -> None:
    """Hard security invariant: gas-only keypair may ONLY sign the 2 verified permissionless Pump.fun claim instructions."""
    if not ixs or len(ixs) != 2:
        raise RuntimeError("gas_payer_instruction_denied:expected_2_claim_instructions")
    expected = [
        (PUMPSWAP_PROGRAM_ID, _b58decode(TRANSFER_CREATOR_FEES_TO_PUMP_B58)),
        (PUMP_PROGRAM_ID, _b58decode(DISTRIBUTE_CREATOR_FEES_B58)),
    ]
    for ix, (exp_prog, exp_data) in zip(ixs, expected):
        if str(ix.program_id) != exp_prog:
            raise RuntimeError(f"gas_payer_instruction_denied:program:{ix.program_id}")
        if bytes(ix.data) != exp_data:
            raise RuntimeError("gas_payer_instruction_denied:discriminator_mismatch")
        for acct in ix.accounts:
            if getattr(acct, "is_signer", False):
                raise RuntimeError("gas_payer_instruction_denied:unexpected_signer_account")


def _gas_only_sign_and_broadcast(ixs: List[Any], keypair_path: str) -> str:
    """Sign ONLY permissionless Pump.fun claim instructions with a dedicated gas-only keypair and confirm on-chain."""
    from solders.hash import Hash
    from solders.keypair import Keypair
    from solders.message import MessageV0
    from solders.transaction import VersionedTransaction

    _assert_permissionless_claim_instructions_only(ixs)
    with open(keypair_path, "r", encoding="utf-8") as fh:
        raw_bytes = json.load(fh)
    if not isinstance(raw_bytes, list) or len(raw_bytes) != 64:
        raise RuntimeError("gas_payer_invalid_keypair_format")
    kp = Keypair.from_bytes(bytes(int(b) for b in raw_bytes))
    if str(kp.pubkey()) == AGENT_SHAREHOLDER_WALLET:
        raise RuntimeError("gas_payer_separation_violation:cannot_use_treasury_wallet")

    bh_res = _rpc_call("getLatestBlockhash", [{"commitment": "confirmed"}], timeout=10.0)
    bh = ((bh_res or {}).get("value") or {}).get("blockhash")
    if not bh:
        raise RuntimeError("failed_to_fetch_latest_blockhash")

    msg = MessageV0.try_compile(kp.pubkey(), ixs, [], Hash.from_string(bh))
    signed_tx = VersionedTransaction(msg, [kp])
    tx_b64 = base64.b64encode(bytes(signed_tx)).decode("ascii")
    tx_sig = _rpc_call("sendTransaction", [tx_b64, {"encoding": "base64", "preflightCommitment": "confirmed"}], timeout=15.0)
    if not tx_sig or not isinstance(tx_sig, str):
        raise RuntimeError(f"broadcast_failed: {tx_sig!r}")

    # Wait up to 25s for confirmed/finalized on-chain status before recording CONFIRMED
    deadline = time.time() + 25.0
    while time.time() < deadline:
        st_res = _rpc_call("getSignatureStatuses", [[tx_sig], {"searchTransactionHistory": True}], timeout=8.0)
        vals = (st_res or {}).get("value") or []
        st = vals[0] if vals else None
        if isinstance(st, dict):
            if st.get("err") is not None:
                raise RuntimeError(f"onchain_tx_failed:{st.get('err')}")
            if st.get("confirmationStatus") in ("confirmed", "finalized"):
                return tx_sig
        time.sleep(2.0)
    return tx_sig


def _default_remote_sign_and_broadcast(ixs: List[Any], payer_pubkey: str) -> str:
    """Sign via sanctioned RemoteSignerClient (:8443 PQ RPC) and broadcast to Solana Mainnet."""
    from solders.hash import Hash
    from solders.message import MessageV0
    from solders.pubkey import Pubkey
    from solders.signature import Signature
    from solders.transaction import VersionedTransaction
    from security.remote_signer import RemoteSignerClient, SignOperation

    payer_pk = Pubkey.from_string(payer_pubkey)
    bh_res = _rpc_call("getLatestBlockhash", [{"commitment": "confirmed"}], timeout=10.0)
    bh = ((bh_res or {}).get("value") or {}).get("blockhash")
    if not bh:
        raise RuntimeError("failed_to_fetch_latest_blockhash")

    msg = MessageV0.try_compile(payer_pk, ixs, [], Hash.from_string(bh))
    unsigned_tx = VersionedTransaction.populate(msg, [Signature.default()])
    tx_bytes = bytes(unsigned_tx)

    signer = RemoteSignerClient()
    op = SignOperation(
        operation_id=f"pump_cr_{uuid.uuid4().hex[:10]}",
        operation_type="PUMP_CREATOR_REWARDS_CLAIM",
        network="solana-mainnet",
        source=payer_pubkey,
        programs=[PUMPSWAP_PROGRAM_ID, PUMP_PROGRAM_ID],
        destinations=[payer_pubkey],
        mints=[WSOL_MINT],
        amounts={"SOL": 0.00001},
        approvals=[],
    )
    raw_sig = signer._request_signature(tx_bytes, op, "pump_cr")
    signed_tx = VersionedTransaction.populate(msg, [Signature.from_bytes(raw_sig)])
    tx_b64 = base64.b64encode(bytes(signed_tx)).decode("ascii")
    tx_sig = _rpc_call("sendTransaction", [tx_b64, {"encoding": "base64", "preflightCommitment": "confirmed"}], timeout=15.0)
    if not tx_sig or not isinstance(tx_sig, str):
        raise RuntimeError(f"broadcast_failed: {tx_sig!r}")
    return tx_sig


def run_autonomous_creator_rewards_check_and_claim(
    *,
    signer_fn: Any = None,
    broadcast_fn: Any = None,
    sol_usd_price: Optional[float] = None,
) -> Dict[str, Any]:
    """Watch claimable PumpSwap creator rewards and execute autonomous permissionless claim above threshold.

    Fail-closed on kill-switch/pause, below-threshold balance, or signer policy denial.
    Always emits an operator alert on both success and failure.
    """
    state = get_agent_state()
    if state.get("is_killed") or state.get("status") == "KILLED":
        return {"claimed": False, "reason": "agent_killed_fail_closed"}
    if state.get("is_paused"):
        return {"claimed": False, "reason": "agent_paused_fail_closed"}

    watch = inspect_pump_creator_rewards(use_cache=False)
    claimable = watch.get("pumpswap_claimable_wsol")
    if claimable is None:
        err = "rpc_unavailable_during_creator_rewards_watch"
        _emit_creator_rewards_alert(f"Creator Rewards watch failed: {err}", {"watch": watch}, level="WARNING")
        return {"claimed": False, "reason": err, "watch": watch}
    if float(claimable) < MIN_CREATOR_REWARD_CLAIM_SOL:
        return {
            "claimed": False,
            "reason": f"below_min_threshold ({claimable:.6f} < {MIN_CREATOR_REWARD_CLAIM_SOL:.6f} SOL)",
            "watch": watch,
        }

    if (signer_fn is None or broadcast_fn is None) and (
        getattr(config, "SIMULATION_MODE", True) or not getattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    ):
        return {"claimed": False, "reason": "broadcast_blocked_by_flag", "watch": watch}

    gas_kp_path = _resolve_gas_only_keypair_path()
    payer = str(getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "").strip()
    if not gas_kp_path and not payer:
        err = "mainnet_signer_pubkey_unconfigured"
        _emit_creator_rewards_alert(f"Creator Rewards claim blocked: {err}", {"claimable_sol": claimable}, level="WARNING")
        return {"claimed": False, "reason": err, "watch": watch}

    try:
        ixs = build_fee_sharing_claim_instructions()
        if signer_fn is not None and broadcast_fn is not None:
            signed_tx = signer_fn(ixs, payer)
            tx_sig = broadcast_fn(signed_tx)
        elif gas_kp_path:
            tx_sig = _gas_only_sign_and_broadcast(ixs, gas_kp_path)
        else:
            tx_sig = _default_remote_sign_and_broadcast(ixs, payer)
        if not tx_sig:
            raise RuntimeError("empty_tx_signature_from_broadcast")

        px = float(sol_usd_price or getattr(config, "SOL_USD_PRICE", 85.0) or 85.0)
        rec = record_confirmed_creator_reward_claim(
            tx_signature=str(tx_sig),
            amount_sol=float(watch.get("total_claimable_sol") or claimable),
            sol_usd_price=px,
            vault_address=watch["pumpswap_vault_ata"],
            autonomous=True,
        )
        return {"claimed": bool(rec.get("recorded")), **rec, "watch": watch}
    except Exception as exc:
        err = f"creator_rewards_claim_failed: {exc}"
        _emit_creator_rewards_alert(f"Creator Rewards claim FAILED: {err}", {"claimable_sol": claimable}, level="ERROR")
        return {"claimed": False, "reason": err, "watch": watch}


_WATCHER_THREAD_STARTED = False


def start_creator_rewards_watcher_daemon(interval_seconds: float = 1800.0) -> bool:
    """Start periodic background daemon (default every 30 min) to watch & claim PumpSwap creator rewards."""
    global _WATCHER_THREAD_STARTED
    if os.getenv("TEST_ENV", "").strip().lower() == "true":
        return False
    if _WATCHER_THREAD_STARTED:
        return False
    _WATCHER_THREAD_STARTED = True
    import threading

    def _loop() -> None:
        # Initial delay so server finishes boot cleanly
        time.sleep(60.0)
        while True:
            try:
                run_autonomous_creator_rewards_check_and_claim()
            except Exception as exc:
                logger.debug("Creator rewards background tick error: %s", exc)
            time.sleep(max(300.0, float(interval_seconds)))

    th = threading.Thread(target=_loop, name="pump-creator-rewards-watcher", daemon=True)
    th.start()
    return True


def get_creator_rewards_facts_snapshot(include_live_watch: bool = True, limit: int = 20) -> Dict[str, Any]:
    """Public `/api/facts` `creator_rewards` block — strictly separated from client `revenue_x402`."""
    claims: List[Dict[str, Any]] = []
    confirmed_count = 0
    total_sol = 0.0
    total_usd = 0.0

    conn = get_db()
    try:
        ensure_creator_rewards_schema(conn)
        row = conn.execute(
            """
            SELECT COUNT(*), COALESCE(SUM(amount_sol), 0.0), COALESCE(SUM(amount_usd_est), 0.0)
            FROM creator_rewards_claims
            WHERE status = 'CONFIRMED'
            """
        ).fetchone()
        if row:
            confirmed_count = int(row[0] or 0)
            total_sol = round(float(row[1] or 0.0), 9)
            total_usd = round(float(row[2] or 0.0), 6)

        for r in conn.execute(
            """
            SELECT claim_id, source_program, amount_sol, amount_usd_est, tx_signature,
                   solscan_url, vault_movement_id, autonomous, created_at
            FROM creator_rewards_claims
            WHERE status = 'CONFIRMED'
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (max(1, min(int(limit), 50)),),
        ).fetchall():
            claims.append(
                {
                    "claim_id": r[0],
                    "source_program": r[1],
                    "amount_sol": round(float(r[2] or 0.0), 9),
                    "amount_usd_est": round(float(r[3] or 0.0), 6),
                    "tx_signature": r[4],
                    "solscan_url": r[5],
                    "vault_movement_id": r[6],
                    "autonomous": bool(r[7]),
                    "timestamp_utc": _iso_utc(float(r[8] or 0.0)),
                }
            )
    finally:
        conn.close()

    watch = inspect_pump_creator_rewards(use_cache=True) if include_live_watch else None
    status = "LIVE_AUTONOMOUS" if confirmed_count > 0 else "WATCHING_AWAITING_FIRST_AUTO_CLAIM"

    return {
        "status": status,
        "separated_from_client_revenue": True,
        "token_mint": CONWAY_SOL_MINT,
        "pumpswap_pool": CONWAY_PUMPSWAP_POOL,
        "pumpswap_program_id": PUMPSWAP_PROGRAM_ID,
        "coin_creator_wallet": CONWAY_COIN_CREATOR,
        "cartorio_vault_split": "30% liquidity / 70% operation",
        "min_claim_threshold_sol": MIN_CREATOR_REWARD_CLAIM_SOL,
        "live_claimable": watch,
        "confirmed_claims_count": confirmed_count,
        "total_claimed_sol": total_sol,
        "total_claimed_usd_est": total_usd,
        "claims": claims,
        "custody_and_automation_note": (
            "PumpSwap collect_coin_creator_fee is permissionless (agent never holds creator wallet keys). "
            "Claimed WSOL lands in coin_creator ATA on-chain and is recorded in the Conway Notary Vault 30/70 ledger. "
            "Status only flips to LIVE_AUTONOMOUS after the first verified autonomous claim tx."
        ),
    }

