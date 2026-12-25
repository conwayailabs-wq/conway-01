"""
scripts/distribute_1m_to_holders.py
===================================
Token-2022 1,000,000 $Conway-Sol Real Holder Equal Distributor.

Fetches EVERY live Token-2022 account holding $Conway-Sol on Solana Mainnet,
automatically filters out:
  - Off-curve PDAs (Raydium/PumpSwap liquidity pools, 5 Jupiter Lock v2 escrows, contract vaults)
  - Conway's own wallets (Agent Hot Wallet, Cold Vault, Treasury, Cartorio)
  - Zero-balance & dust accounts (< min_balance tokens, default 1.0)

Protects the 2,000,000 $Conway-Sol City Airdrop reserve via a strict post-send
invariant (`agent_live_balance - total_tokens >= 2,000,000.0`).

Default mode is `--dry-run` (read-only audit + CSV manifest export).
Live Mainnet signing/broadcasting happens ONLY when `--execute-mainnet` is passed
by the operator, using pre-flight `simulateTransaction` and idempotent batch
checkpointing in `reports/holders_1m_execution_ledger.json`.
"""
from __future__ import annotations

import argparse
import base64
import csv
import json
import math
import os
import pathlib
import struct
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.transaction import Transaction

CONWAY_SOL_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
TOKEN_2022_PROGRAM_ID = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
COMPUTE_BUDGET_PROGRAM_ID = "ComputeBudget111111111111111111111111111111"
AGENT_HOT_WALLET = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
AGENT_SOURCE_ATA = "GSBL3Ro1FFdqDjvBjNsLuDNDZBggGZBwdKwY9kxLMB6K"

SELF_EXCLUDED_WALLETS: Set[str] = {
    "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
    "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
    "Cxj4i5UntRbKARXxUFFYcPLzAdiessPhFLHrUQC6odJs",
    "8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG",
}

DEFAULT_TOTAL_TOKENS = 1_000_000.0
RESERVED_AIRDROP_MIN_BALANCE = 2_000_000.0
DECIMALS = 6
BATCH_SIZE = 12  # 12 TransferChecked ixs + ComputeBudget stays safely under 1232 bytes
DEFAULT_RPC_URL = os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST_PATH = _REPO_ROOT / "reports" / "holders_1m_distribution_manifest.csv"
DEFAULT_LEDGER_PATH = _REPO_ROOT / "reports" / "holders_1m_execution_ledger.json"


def _rpc_call(rpc_url: str, method: str, params: list, timeout: float = 30.0) -> Any:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    backoffs = (2.0, 4.0, 8.0, 15.0)
    for attempt in range(len(backoffs) + 1):
        req = urllib.request.Request(
            rpc_url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "ConwayDistributor/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "error" in data and data["error"]:
                    raise RuntimeError(f"RPC {method} error: {data['error']}")
                return data.get("result")
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < len(backoffs):
                wait_s = backoffs[attempt]
                print(f"[RPC HTTP {exc.code}] Retrying {method} in {wait_s}s ...", flush=True)
                time.sleep(wait_s)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt < len(backoffs):
                wait_s = backoffs[attempt]
                print(f"[RPC transient error: {exc}] Retrying {method} in {wait_s}s ...", flush=True)
                time.sleep(wait_s)
                continue
            raise


def fetch_all_conway_token_accounts(rpc_url: str = DEFAULT_RPC_URL, mint: str = CONWAY_SOL_MINT) -> List[Dict[str, Any]]:
    """Fetch every Token-2022 ATA currently holding the mint on Solana Mainnet."""
    res = _rpc_call(
        rpc_url,
        "getProgramAccounts",
        [
            TOKEN_2022_PROGRAM_ID,
            {
                "encoding": "jsonParsed",
                "filters": [{"memcmp": {"offset": 0, "bytes": mint}}],
            },
        ],
        timeout=35.0,
    )
    return list(res or [])


def classify_holders(
    raw_token_accounts: Sequence[Dict[str, Any]],
    min_balance: float = 1.0,
    self_wallets: Optional[Set[str]] = None,
    agent_wallet: str = AGENT_HOT_WALLET,
) -> Dict[str, Any]:
    """
    Separate real human on-curve Token-2022 holders from AMM liquidity pools,
    Jupiter Lock PDAs, agent self-wallets, zero balances, and sub-threshold dust.
    """
    excluded_self_set = set(self_wallets if self_wallets is not None else SELF_EXCLUDED_WALLETS)
    eligible_humans: List[Dict[str, Any]] = []
    excluded_off_curve: List[Dict[str, Any]] = []
    excluded_self: List[Dict[str, Any]] = []
    excluded_dust: List[Dict[str, Any]] = []
    agent_live_balance = 0.0

    for acc in raw_token_accounts:
        parsed_info = acc.get("account", {}).get("data", {}).get("parsed", {}).get("info", {})
        token_amount = parsed_info.get("tokenAmount") or {}
        ui_amt = float(token_amount.get("uiAmount") or 0.0)
        if ui_amt <= 0.0:
            continue

        owner = str(parsed_info.get("owner") or "").strip()
        ata = str(acc.get("pubkey") or "").strip()
        if not owner or not ata:
            continue

        entry = {"owner_wallet": owner, "token_ata": ata, "balance_conway": ui_amt}

        try:
            on_curve = Pubkey.from_string(owner).is_on_curve()
        except Exception:
            on_curve = False

        if not on_curve:
            excluded_off_curve.append(entry)
        elif owner in excluded_self_set:
            excluded_self.append(entry)
            if owner == agent_wallet:
                agent_live_balance += ui_amt
        elif ui_amt < min_balance:
            excluded_dust.append(entry)
        else:
            eligible_humans.append(entry)

    eligible_humans.sort(key=lambda x: x["balance_conway"], reverse=True)
    return {
        "eligible_humans": eligible_humans,
        "excluded_off_curve": excluded_off_curve,
        "excluded_self": excluded_self,
        "excluded_dust": excluded_dust,
        "agent_live_balance": round(agent_live_balance, 6),
    }


def assert_reserve_invariant(
    agent_live_balance: float,
    total_tokens: float,
    reserved_min: float = RESERVED_AIRDROP_MIN_BALANCE,
) -> float:
    """Ensure the agent keeps at least the 2,000,000 $Conway-Sol City Airdrop reserve intact."""
    if total_tokens <= 0.0:
        raise ValueError("total_tokens must be positive")
    remaining = round(float(agent_live_balance) - float(total_tokens), 6)
    if remaining < float(reserved_min):
        raise ValueError(
            f"Reserve invariant violated: distributing {total_tokens:,.2f} from {agent_live_balance:,.2f} "
            f"leaves {remaining:,.2f}, below mandatory {reserved_min:,.2f} City Airdrop reserve."
        )
    return remaining


def compute_equal_distribution_raw_units(
    eligible_holders: Sequence[Dict[str, Any]],
    total_tokens: float = DEFAULT_TOTAL_TOKENS,
    decimals: int = DECIMALS,
) -> List[Dict[str, Any]]:
    """
    Split `total_tokens` equally across `eligible_holders` with exact integer conservation
    so `sum(reward_raw_units) == int(round(total_tokens * 10**decimals))`.
    """
    n = len(eligible_holders)
    if n == 0:
        raise ValueError("No eligible human holders found to distribute to.")

    scale = 10 ** int(decimals)
    total_raw = int(round(float(total_tokens) * scale))
    base_raw, remainder = divmod(total_raw, n)

    allocations: List[Dict[str, Any]] = []
    for idx, holder in enumerate(eligible_holders, start=1):
        raw_amt = base_raw + (1 if (idx - 1) < remainder else 0)
        allocations.append({
            "rank": idx,
            "owner_wallet": holder["owner_wallet"],
            "token_ata": holder["token_ata"],
            "current_balance_conway": float(holder["balance_conway"]),
            "reward_raw_units": raw_amt,
            "reward_conway": raw_amt / scale,
        })
    return allocations


def build_compute_budget_instructions(unit_limit: int = 180_000, microlamports: int = 50_000) -> List[Instruction]:
    cb_prog = Pubkey.from_string(COMPUTE_BUDGET_PROGRAM_ID)
    ix_limit = Instruction(cb_prog, struct.pack("<BI", 2, int(unit_limit)), [])
    ix_price = Instruction(cb_prog, struct.pack("<BQ", 3, int(microlamports)), [])
    return [ix_limit, ix_price]


def build_token2022_transfer_checked_ix(
    source_ata: str,
    mint: str,
    dest_ata: str,
    authority: str,
    raw_amount: int,
    decimals: int = DECIMALS,
) -> Instruction:
    """Encode a Token-2022 TransferChecked instruction (opcode 12) requiring explicit mint & decimals proof."""
    prog = Pubkey.from_string(TOKEN_2022_PROGRAM_ID)
    data = struct.pack("<BQB", 12, int(raw_amount), int(decimals))
    accounts = [
        AccountMeta(Pubkey.from_string(source_ata), is_signer=False, is_writable=True),
        AccountMeta(Pubkey.from_string(mint), is_signer=False, is_writable=False),
        AccountMeta(Pubkey.from_string(dest_ata), is_signer=False, is_writable=True),
        AccountMeta(Pubkey.from_string(authority), is_signer=True, is_writable=False),
    ]
    return Instruction(prog, data, accounts)


def build_batch_transaction(
    payer_keypair: Keypair,
    recent_blockhash: Hash,
    source_ata: str,
    mint: str,
    recipients_chunk: Sequence[Dict[str, Any]],
    decimals: int = DECIMALS,
    priority_fee_microlamports: int = 25_000,
) -> Transaction:
    """Assemble and sign an atomic Token-2022 TransferChecked batch transaction (<= 1,232 bytes)."""
    ixs = build_compute_budget_instructions(unit_limit=240_000, microlamports=priority_fee_microlamports)
    authority_str = str(payer_keypair.pubkey())
    for item in recipients_chunk:
        ixs.append(
            build_token2022_transfer_checked_ix(
                source_ata=source_ata,
                mint=mint,
                dest_ata=item["token_ata"],
                authority=authority_str,
                raw_amount=int(item["reward_raw_units"]),
                decimals=decimals,
            )
        )
    msg = Message.new_with_blockhash(ixs, payer_keypair.pubkey(), recent_blockhash)
    tx = Transaction([payer_keypair], msg, recent_blockhash)
    raw_bytes = bytes(tx)
    if len(raw_bytes) > 1232:
        raise ValueError(f"Batch transaction exceeded Solana 1232-byte MTU ({len(raw_bytes)} bytes).")
    return tx


def write_manifest_csv(
    manifest_path: pathlib.Path,
    allocations: Sequence[Dict[str, Any]],
    batch_size: int = BATCH_SIZE,
) -> pathlib.Path:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Rank",
            "Batch_Number",
            "Owner_Wallet",
            "Token_2022_ATA",
            "Current_Balance_CONWAY",
            "Reward_CONWAY",
            "Reward_Raw_Units",
            "Solscan_Owner",
        ])
        for idx, item in enumerate(allocations):
            batch_num = (idx // batch_size) + 1
            writer.writerow([
                item["rank"],
                batch_num,
                item["owner_wallet"],
                item["token_ata"],
                f"{item['current_balance_conway']:.6f}",
                f"{item['reward_conway']:.6f}",
                item["reward_raw_units"],
                f"https://solscan.io/account/{item['owner_wallet']}",
            ])
    return manifest_path


def _load_operator_keypair(key_file: Optional[str] = None) -> Keypair:
    path = pathlib.Path(key_file or os.getenv("SIGNER_KEY_FILE") or r"C:\conway-secrets\signer.key")
    if not path.is_file():
        raise FileNotFoundError(f"Signer keypair file not found at {path}")
    b64 = path.read_text(encoding="utf-8").strip().strip("'\"")
    raw = base64.b64decode(b64)
    if len(raw) != 64:
        raise ValueError(f"Invalid keypair byte length ({len(raw)}), expected 64")
    return Keypair.from_bytes(raw)


def _load_ledger(ledger_path: pathlib.Path) -> Dict[str, Any]:
    if ledger_path.is_file():
        return json.loads(ledger_path.read_text(encoding="utf-8"))
    return {"confirmed_batches": {}, "created_at": time.time()}


def _save_ledger(ledger_path: pathlib.Path, ledger: Dict[str, Any]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = ledger_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    os.replace(tmp, ledger_path)


def execute_mainnet_batches(
    allocations: Sequence[Dict[str, Any]],
    rpc_url: str,
    ledger_path: pathlib.Path,
    key_file: Optional[str] = None,
    batch_size: int = BATCH_SIZE,
    source_ata: str = AGENT_SOURCE_ATA,
    mint: str = CONWAY_SOL_MINT,
) -> Dict[str, Any]:
    """Execute Token-2022 batches on Solana Mainnet with simulateTransaction + idempotent ledger."""
    kp = _load_operator_keypair(key_file)
    if str(kp.pubkey()) != AGENT_HOT_WALLET:
        raise ValueError(f"Loaded keypair pubkey {kp.pubkey()} != expected AGENT_HOT_WALLET {AGENT_HOT_WALLET}")

    ledger = _load_ledger(ledger_path)
    if ledger.get("allocations"):
        allocations = list(ledger["allocations"])
    else:
        ledger["allocations"] = list(allocations)
        _save_ledger(ledger_path, ledger)

    confirmed_map: Dict[str, Any] = ledger.setdefault("confirmed_batches", {})
    pending_map: Dict[str, Any] = ledger.setdefault("pending_batches", {})
    total_batches = math.ceil(len(allocations) / batch_size)
    results: List[Dict[str, Any]] = []

    for b_idx in range(0, len(allocations), batch_size):
        batch_num = (b_idx // batch_size) + 1
        batch_key = str(batch_num)
        if batch_key in confirmed_map:
            print(f"[Batch {batch_num}/{total_batches}] ALREADY CONFIRMED -> {confirmed_map[batch_key]['signature']}", flush=True)
            results.append(confirmed_map[batch_key])
            continue

        chunk = allocations[b_idx : b_idx + batch_size]

        # SECURITY (2026-11-26): a batch that was broadcast but whose confirmation timed
        # out used to be re-sent on the next run (double payment). Its signature is now
        # persisted BEFORE broadcast; on rerun we look it up on-chain and never re-send blindly.
        if batch_key in pending_map:
            prev_sig = pending_map[batch_key]["signature"]
            st_prev = _rpc_call(rpc_url, "getSignatureStatuses", [[prev_sig], {"searchTransactionHistory": True}])
            prev_val = ((st_prev or {}).get("value") or [None])[0]
            if prev_val is not None and prev_val.get("err") is None and prev_val.get("confirmationStatus") in ("confirmed", "finalized"):
                rec = dict(pending_map.pop(batch_key))
                rec["confirmed_at"] = time.time()
                confirmed_map[batch_key] = rec
                _save_ledger(ledger_path, ledger)
                print(f"[Batch {batch_num}/{total_batches}] PREVIOUSLY BROADCAST, NOW CONFIRMED -> {prev_sig}", flush=True)
                results.append(rec)
                continue
            raise RuntimeError(
                f"Batch {batch_num} has an unresolved broadcast (sig={prev_sig}, status={prev_val}). "
                "Verify on Solscan; only if it definitely did not land (blockhash expired), remove it "
                f"from 'pending_batches' in {ledger_path} and rerun. Refusing to re-send automatically."
            )

        bh_res = _rpc_call(rpc_url, "getLatestBlockhash", [{"commitment": "confirmed"}])
        recent_bh = Hash.from_string(bh_res["value"]["blockhash"])
        tx = build_batch_transaction(
            payer_keypair=kp,
            recent_blockhash=recent_bh,
            source_ata=source_ata,
            mint=mint,
            recipients_chunk=chunk,
        )
        tx_b64 = base64.b64encode(bytes(tx)).decode("ascii")

        sim_res = _rpc_call(
            rpc_url,
            "simulateTransaction",
            [tx_b64, {"encoding": "base64", "sigVerify": True, "commitment": "confirmed"}],
        )
        if (sim_res or {}).get("value", {}).get("err") is not None:
            raise RuntimeError(f"Batch {batch_num} simulation failed: {sim_res['value']['err']}")

        expected_sig = str(tx.signatures[0])
        pending_map[batch_key] = {
            "batch_number": batch_num,
            "recipients_count": len(chunk),
            "tokens_sent": round(sum(c["reward_conway"] for c in chunk), 6),
            "signature": expected_sig,
            "solscan_url": f"https://solscan.io/tx/{expected_sig}",
            "broadcast_started_at": time.time(),
        }
        _save_ledger(ledger_path, ledger)

        sig = _rpc_call(
            rpc_url,
            "sendTransaction",
            [tx_b64, {"encoding": "base64", "skipPreflight": False, "preflightCommitment": "confirmed"}],
        )
        if str(sig) != expected_sig:
            raise RuntimeError(f"Batch {batch_num}: RPC returned sig {sig} != signed sig {expected_sig}")
        # Poll every 2.5s up to 60s for confirmation
        confirmed_ok = False
        for _ in range(24):
            time.sleep(2.5)
            st_res = _rpc_call(rpc_url, "getSignatureStatuses", [[sig], {"searchTransactionHistory": False}])
            val = ((st_res or {}).get("value") or [None])[0]
            if val is not None:
                if val.get("err") is not None:
                    raise RuntimeError(f"Batch {batch_num} on-chain error: {val['err']} (sig={sig})")
                if val.get("confirmationStatus") in ("confirmed", "finalized"):
                    confirmed_ok = True
                    break
        if not confirmed_ok:
            raise TimeoutError(f"Batch {batch_num} timed out awaiting confirmation (sig={sig})")

        rec = {
            "batch_number": batch_num,
            "recipients_count": len(chunk),
            "tokens_sent": round(sum(c["reward_conway"] for c in chunk), 6),
            "signature": sig,
            "solscan_url": f"https://solscan.io/tx/{sig}",
            "confirmed_at": time.time(),
        }
        confirmed_map[batch_key] = rec
        pending_map.pop(batch_key, None)
        _save_ledger(ledger_path, ledger)
        print(f"[Batch {batch_num}/{total_batches}] CONFIRMED ({len(chunk)} holders) -> {rec['solscan_url']}", flush=True)
        results.append(rec)
        if b_idx + batch_size < len(allocations):
            time.sleep(2.0)

    return {"batches_completed": len(results), "results": results, "ledger_path": str(ledger_path)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Distribute 1,000,000 $Conway-Sol equally across real holders.")
    parser.add_argument("--total-tokens", type=float, default=DEFAULT_TOTAL_TOKENS)
    parser.add_argument("--min-balance", type=float, default=1.0)
    parser.add_argument("--rpc-url", default=DEFAULT_RPC_URL)
    parser.add_argument("--manifest-out", default=str(DEFAULT_MANIFEST_PATH))
    parser.add_argument("--ledger-out", default=str(DEFAULT_LEDGER_PATH))
    parser.add_argument("--key-file", default=None)
    parser.add_argument("--dry-run", action="store_true", help="Audit Mainnet holders and export CSV manifest without signing (default)")
    parser.add_argument("--execute-mainnet", action="store_true", help="Sign and broadcast real Token-2022 batches on Mainnet")
    parser.add_argument("--yes", action="store_true", help="Skip interactive confirmation prompt during --execute-mainnet")
    args = parser.parse_args(argv)

    print(f"[*] Querying live Token-2022 holders via {args.rpc_url} ...", flush=True)
    raw_accounts = fetch_all_conway_token_accounts(rpc_url=args.rpc_url)
    summary = classify_holders(raw_accounts, min_balance=args.min_balance)

    ledger_path = pathlib.Path(args.ledger_out)
    existing_ledger = _load_ledger(ledger_path) if args.execute_mainnet else {}
    confirmed_prev = existing_ledger.get("confirmed_batches") or {}
    already_sent_tokens = sum(float(v.get("tokens_sent", 0.0)) for v in confirmed_prev.values())

    eligible = summary["eligible_humans"]
    agent_bal = summary["agent_live_balance"]
    remaining_to_send = max(0.0, args.total_tokens - already_sent_tokens)
    remaining_after = assert_reserve_invariant(agent_bal, remaining_to_send, RESERVED_AIRDROP_MIN_BALANCE)

    if existing_ledger.get("allocations"):
        allocations = list(existing_ledger["allocations"])
    else:
        allocations = compute_equal_distribution_raw_units(eligible, total_tokens=args.total_tokens)
    manifest_file = write_manifest_csv(pathlib.Path(args.manifest_out), allocations, batch_size=BATCH_SIZE)

    batches_count = math.ceil(len(allocations) / BATCH_SIZE)
    est_sol_cost = round(batches_count * 0.000014, 6)  # ~0.000005 base + ~0.000009 priority fee/tx

    print("\n=== CONWAY-SOL 1,000,000 HOLDER DISTRIBUTION SUMMARY ===")
    print(f"Agent Hot Wallet Balance     : {agent_bal:,.6f} $Conway-Sol")
    print(f"Distributing Now             : {args.total_tokens:,.2f} $Conway-Sol")
    print(f"Remaining Post-Send          : {remaining_after:,.6f} $Conway-Sol (2,000,000 Airdrop Reserve INTACT)")
    print(f"Excluded Off-Curve Pools/Lock: {len(summary['excluded_off_curve'])}")
    print(f"Excluded Self Wallets        : {len(summary['excluded_self'])}")
    print(f"Excluded Dust (<{args.min_balance:g} token)  : {len(summary['excluded_dust'])}")
    print(f"Eligible Real Human Holders  : {len(allocations)}")
    print(f"Tokens per Real Holder       : {allocations[0]['reward_conway']:,.6f} $Conway-Sol")
    print(f"Atomic Batches (12 ATAs/tx)  : {batches_count} transactions")
    print(f"New ATA Rent Needed          : 0.000000 SOL (all holders already have ATA!)")
    print(f"Estimated Total SOL Fee      : ~{est_sol_cost:.6f} SOL")
    print(f"Manifest CSV Written         : {manifest_file}")

    if not args.execute_mainnet:
        print("\n[DRY-RUN COMPLETE] Zero transactions signed or sent.")
        print("Run with `--execute-mainnet` when ready to broadcast on Solana Mainnet.")
        return 0

    if not args.yes:
        confirm = input("\nType CONFIRM_1M_HOLDERS to broadcast 1,000,000 $Conway-Sol on MAINNET: ").strip()
        if confirm != "CONFIRM_1M_HOLDERS":
            print("Aborted by operator.")
            return 2

    exec_res = execute_mainnet_batches(
        allocations=allocations,
        rpc_url=args.rpc_url,
        ledger_path=pathlib.Path(args.ledger_out),
        key_file=args.key_file,
        batch_size=BATCH_SIZE,
    )
    print(f"\n[MAINNET COMPLETE] {exec_res['batches_completed']} batches confirmed. Ledger: {exec_res['ledger_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
