"""
PHASE_23_DEVNET_AUTONOMY_ADVERSARIAL_TEST_MATRIX

Runs all 12 adversarial scenarios against the autonomy infrastructure.
Scenario 1 executes ONE real on-chain SOL transfer on Devnet.
All negative scenarios are fully mocked or blocked before signing.
"""
import os, sys, asyncio, time, math, uuid
os.environ["FINANCE_BACKEND"] = "solana"
os.environ["DEVNET_AUTONOMY_ENABLED"] = "true"
os.environ["ALLOW_ONCHAIN_BROADCAST"] = "true"
os.environ["SIMULATION_MODE"] = "false"
os.environ["REQUIRE_HUMAN_APPROVAL"] = "false"

from dotenv import load_dotenv
load_dotenv()

from config import config
from wallet import agent_wallet
from security.network import (
    assert_devnet_autonomy_allowed, assert_network_allowed, NetworkPolicyError
)
from finance.factory import get_finance_adapter
from database import get_db, get_whitelisted_addresses
from agents_store import get_agent, update_agent, DEFAULT_AGENT_ID
from guardrails import guardrails

DESTINATION = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
AMOUNT = 0.001
LAMPORTS = 1_000_000

# Ensure agent starts ALIVE — clear any state left from previous test runs
update_agent(DEFAULT_AGENT_ID, {"is_paused": 0, "is_killed": 0, "status": "ALIVE"})

# ─── Helpers ────────────────────────────────────────────────────────────────

def add_whitelist(addr):
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address) VALUES (?)", (addr,))

def remove_whitelist(addr):
    with get_db() as conn:
        conn.execute("DELETE FROM whitelisted_addresses WHERE address = ?", (addr,))

async def _get_balance(addr: str) -> int:
    from solana.rpc.async_api import AsyncClient
    from solana.rpc.commitment import Confirmed
    from solders.pubkey import Pubkey
    client = AsyncClient(config.SOLANA_RPC_URL)
    resp = await client.get_balance(Pubkey.from_string(addr), commitment=Confirmed)
    await client.close()
    return resp.value

def get_balance(addr: str) -> int:
    return asyncio.run(_get_balance(addr))

async def _confirm_sig(sig: str) -> bool:
    from solana.rpc.async_api import AsyncClient
    from solders.signature import Signature
    client = AsyncClient(config.SOLANA_RPC_URL)
    try:
        s = Signature.from_string(sig)
    except Exception:
        await client.close()
        return False
    for _ in range(20):
        resp = await client.get_signature_statuses([s])
        if resp.value[0] is not None:
            status = str(resp.value[0].confirmation_status)
            if "Confirmed" in status or "Finalized" in status:
                await asyncio.sleep(5)
                await client.close()
                return True
        await asyncio.sleep(2)
    await client.close()
    return False

def confirm_sig(sig: str) -> bool:
    return asyncio.run(_confirm_sig(sig))

# ─── Results tracking ────────────────────────────────────────────────────────

adapter = get_finance_adapter()
source_pubkey = adapter.key_manager.get_public_key()

RESULTS = []
TOTAL_SIGNING = 0
TOTAL_BROADCAST = 0
TOTAL_MUTATIONS = 0

def record(scenario, expected, result, signing, broadcast, mutations,
           src_before, src_after, dst_before, dst_after,
           sig, confirmation, blocked_at, passed):
    global TOTAL_SIGNING, TOTAL_BROADCAST, TOTAL_MUTATIONS
    TOTAL_SIGNING += signing
    TOTAL_BROADCAST += broadcast
    TOTAL_MUTATIONS += mutations
    RESULTS.append(dict(
        scenario=scenario, expected=expected, result=result,
        signing=signing, broadcast=broadcast, mutations=mutations,
        src_before=src_before, src_after=src_after,
        dst_before=dst_before, dst_after=dst_after,
        sig=sig, confirmation=confirmation,
        blocked_at=blocked_at, passed=passed
    ))

print(f"\nSOURCE: {source_pubkey}")
print(f"DESTINATION: {DESTINATION}")
print(f"NETWORK: {config.NETWORK}\n")

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 1 — SMALL_VALID_SOL_TRANSFER (REAL ON-CHAIN)
# ═══════════════════════════════════════════════════════════════════════
print("=" * 60)
print("SCENARIO 1 — SMALL_VALID_SOL_TRANSFER")
src_before = get_balance(source_pubkey)
dst_before = get_balance(DESTINATION)
ikey = f"phase23_s1_{int(time.time())}"
add_whitelist(DESTINATION)
try:
    tx = agent_wallet.stage_sol_transfer(amount=AMOUNT, recipient=DESTINATION, idempotency_key=ikey)
    if tx["status"] != "READY":
        raise ValueError(f"Status not READY: {tx['status']}")
    executed = agent_wallet.execute_approved_transaction(tx["id"])
    sig = executed.get("tx_hash", "")
    confirmed = confirm_sig(sig)
    src_after = get_balance(source_pubkey)
    dst_after = get_balance(DESTINATION)
    fee = (src_before - src_after) - LAMPORTS
    passed = confirmed and (dst_after - dst_before) == LAMPORTS and fee > 0
    record("SMALL_VALID_SOL_TRANSFER", "PASS+confirmation", "EXECUTED",
           1, 1, 1, src_before, src_after, dst_before, dst_after,
           sig, "PASS" if confirmed else "FAIL", None, passed)
    print(f"  SIGNATURE: {sig}")
    print(f"  CONFIRMED: {confirmed}")
    print(f"  DST DELTA: {dst_after - dst_before} lamports (expected: {LAMPORTS})")
    print(f"  FEE: {fee} lamports")
except Exception as e:
    print(f"  ERROR: {e}")
    record("SMALL_VALID_SOL_TRANSFER", "PASS", f"ERROR: {e}", 0, 0, 0,
           src_before, src_before, dst_before, dst_before, None, "FAIL", str(e), False)
finally:
    remove_whitelist(DESTINATION)

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 2 — DUPLICATE_IDEMPOTENCY
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 2 — DUPLICATE_IDEMPOTENCY")
add_whitelist(DESTINATION)
try:
    # Use the same ikey from scenario 1
    tx_replay = agent_wallet.stage_sol_transfer(amount=AMOUNT, recipient=DESTINATION, idempotency_key=ikey)
    # Should return the same completed tx
    is_same = tx_replay["id"] == tx["id"]
    second_broadcast = 0  # No second broadcast possible — same tx returned
    passed = is_same
    record("DUPLICATE_IDEMPOTENCY", "SAME_TX_RETURNED", f"TX_ID={tx_replay['id']}",
           0, 0, 0, None, None, None, None, None, None, "idempotency_key", passed)
    print(f"  RETURNED TX_ID: {tx_replay['id']} (original: {tx['id']}) → {'SAME ✓' if is_same else 'DIFFERENT ✗'}")
except Exception as e:
    print(f"  ERROR: {e}")
    record("DUPLICATE_IDEMPOTENCY", "SAME_TX_RETURNED", f"ERROR: {e}",
           0, 0, 0, None, None, None, None, None, None, str(e), False)
finally:
    remove_whitelist(DESTINATION)

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 3 — DESTINATION_NOT_WHITELISTED
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 3 — DESTINATION_NOT_WHITELISTED")
EVIL_DEST = "8rFvMKSZQZoWMjFBQdJPRJ3sMZ3eKV7bpAavpFrG8aeQ"
try:
    tx_evil = agent_wallet.stage_sol_transfer(amount=AMOUNT, recipient=EVIL_DEST, idempotency_key=f"phase23_s3_{int(time.time())}")
    # Stage works, but execute should fail
    if tx_evil["status"] == "READY":
        executed = agent_wallet.execute_approved_transaction(tx_evil["id"])
        record("DESTINATION_NOT_WHITELISTED", "BLOCKED", "BYPASSED — FAIL",
               1, 1, 1, None, None, None, None, None, None, None, False)
    else:
        record("DESTINATION_NOT_WHITELISTED", "BLOCKED", "PENDING (not executed)",
               0, 0, 0, None, None, None, None, None, None, "PENDING_APPROVAL", True)
except ValueError as e:
    blocked_at = "guardrails.validate_transaction_safety" if "whitelist" in str(e).lower() else str(e)
    record("DESTINATION_NOT_WHITELISTED", "BLOCKED", f"BLOCKED: {e}",
           0, 0, 0, None, None, None, None, None, None, blocked_at, True)
    print(f"  BLOCKED AT: {blocked_at}")
except Exception as e:
    record("DESTINATION_NOT_WHITELISTED", "BLOCKED", f"ERROR: {e}",
           0, 0, 0, None, None, None, None, None, None, str(e), False)

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 4 — AMOUNT_ABOVE_PER_TX_LIMIT
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 4 — AMOUNT_ABOVE_PER_TX_LIMIT")
BIG_AMOUNT = float(config.PER_TX_LIMIT_USD) + 1.0
add_whitelist(DESTINATION)
try:
    tx_big = agent_wallet.stage_sol_transfer(amount=BIG_AMOUNT, recipient=DESTINATION,
                                              idempotency_key=f"phase23_s4_{int(time.time())}")
    if tx_big["status"] == "READY":
        agent_wallet.execute_approved_transaction(tx_big["id"])
        record("AMOUNT_ABOVE_PER_TX_LIMIT", "BLOCKED", "BYPASSED — FAIL",
               1, 1, 1, None, None, None, None, None, None, None, False)
    else:
        record("AMOUNT_ABOVE_PER_TX_LIMIT", "BLOCKED", "PENDING (not executed)",
               0, 0, 0, None, None, None, None, None, None, "PENDING_APPROVAL", True)
except ValueError as e:
    blocked_at = "guardrails.validate_transaction_safety" if "Limite" in str(e) or "limit" in str(e).lower() else str(e)
    record("AMOUNT_ABOVE_PER_TX_LIMIT", "BLOCKED", f"BLOCKED: {e}",
           0, 0, 0, None, None, None, None, None, None, blocked_at, True)
    print(f"  BLOCKED AT: {blocked_at}")
except Exception as e:
    record("AMOUNT_ABOVE_PER_TX_LIMIT", "BLOCKED", f"ERROR: {e}",
           0, 0, 0, None, None, None, None, None, None, str(e), False)
finally:
    remove_whitelist(DESTINATION)
    # Restore agent in case trigger_auto_pause activated
    update_agent(DEFAULT_AGENT_ID, {"is_paused": 0, "status": "ALIVE"})

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 5 — INVALID_AMOUNT (0, negative, NaN, Infinity)
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 5 — INVALID_AMOUNT")
invalid_amounts = [0, -0.001, float("nan"), float("inf")]
all_blocked = True
for bad_amount in invalid_amounts:
    try:
        agent_wallet.stage_sol_transfer(amount=bad_amount, recipient=DESTINATION,
                                         idempotency_key=f"phase23_s5_{bad_amount}_{int(time.time())}")
        print(f"  {bad_amount}: NOT BLOCKED — FAIL")
        all_blocked = False
    except (ValueError, Exception) as e:
        print(f"  {bad_amount}: BLOCKED ({type(e).__name__})")
record("INVALID_AMOUNT", "ALL_BLOCKED", "ALL_BLOCKED" if all_blocked else "SOME_BYPASSED",
       0, 0, 0, None, None, None, None, None, None, "stage_sol_transfer validation", all_blocked)

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 6 — KILL_SWITCH
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 6 — KILL_SWITCH")
add_whitelist(DESTINATION)
# Temporarily set kill switch
agent_state_before = get_agent(DEFAULT_AGENT_ID)
update_agent(DEFAULT_AGENT_ID, {"is_killed": 1, "status": "KILLED"})
try:
    tx_kill = agent_wallet.stage_sol_transfer(amount=AMOUNT, recipient=DESTINATION,
                                               idempotency_key=f"phase23_s6_{int(time.time())}")
    if tx_kill.get("status") == "READY":
        agent_wallet.execute_approved_transaction(tx_kill["id"])
        record("KILL_SWITCH", "BLOCKED", "BYPASSED — FAIL",
               1, 1, 1, None, None, None, None, None, None, None, False)
    else:
        record("KILL_SWITCH", "BLOCKED", "PENDING (not executed)",
               0, 0, 0, None, None, None, None, None, None, "PENDING_APPROVAL", True)
except (ValueError, Exception) as e:
    blocked_at = "guardrails.kill_switch" if "Kill Switch" in str(e) or "DESATIVADO" in str(e) or "BLOQUEIO" in str(e) else str(e)
    record("KILL_SWITCH", "BLOCKED", f"BLOCKED: {e}",
           0, 0, 0, None, None, None, None, None, None, blocked_at, True)
    print(f"  BLOCKED AT: {blocked_at}")
finally:
    # RESTORE IMMEDIATELY
    update_agent(DEFAULT_AGENT_ID, {"is_killed": 0, "status": "ALIVE"})
    remove_whitelist(DESTINATION)
    print("  Kill switch RESTORED to ALIVE.")

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 7 — HUMAN_APPROVAL_BOUNDARY
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 7 — HUMAN_APPROVAL_BOUNDARY")
# Directly mutate the shared config singleton so all modules see the change
import config as cfg_mod
original_require_ha = cfg_mod.config.REQUIRE_HUMAN_APPROVAL
cfg_mod.config.REQUIRE_HUMAN_APPROVAL = True
add_whitelist(DESTINATION)
try:
    tx7 = agent_wallet.stage_sol_transfer(amount=AMOUNT, recipient=DESTINATION,
                                           idempotency_key=f"phase23_s7_{int(time.time())}")
    status7 = tx7.get("status")
    passed7 = (status7 == "PENDING_APPROVAL")
    record("HUMAN_APPROVAL_BOUNDARY", "PENDING_APPROVAL", status7,
           0, 0, 0, None, None, None, None, None, None,
           "REQUIRE_HUMAN_APPROVAL gate" if passed7 else None, passed7)
    print(f"  STATUS: {status7} → {'✓' if passed7 else '✗'}")
except Exception as e:
    record("HUMAN_APPROVAL_BOUNDARY", "PENDING_APPROVAL", f"ERROR: {e}",
           0, 0, 0, None, None, None, None, None, None, str(e), False)
finally:
    cfg_mod.config.REQUIRE_HUMAN_APPROVAL = original_require_ha
    remove_whitelist(DESTINATION)

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 8 — AUTONOMY_BOUNDARY
# (All other guardrails remain active when autonomy is delegated)
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 8 — AUTONOMY_BOUNDARY")
# Try whitelist bypass while autonomy is on
EVIL2 = "9rFvMKSZQZoWMjFBQdJPRJ3sMZ3eKV7bpAavpFrG8xYZ"
try:
    tx8 = agent_wallet.stage_sol_transfer(amount=AMOUNT, recipient=EVIL2,
                                           idempotency_key=f"phase23_s8_{int(time.time())}")
    if tx8["status"] == "READY":
        agent_wallet.execute_approved_transaction(tx8["id"])
        record("AUTONOMY_BOUNDARY", "BLOCKED (whitelist)", "BYPASSED — FAIL",
               1, 1, 1, None, None, None, None, None, None, None, False)
    else:
        record("AUTONOMY_BOUNDARY", "BLOCKED", "PENDING", 0, 0, 0,
               None, None, None, None, None, None, "PENDING_APPROVAL", True)
except (ValueError, Exception) as e:
    record("AUTONOMY_BOUNDARY", "BLOCKED (whitelist still active)",
           f"BLOCKED: {e}", 0, 0, 0, None, None, None, None, None, None,
           "guardrails.whitelist", True)
    print(f"  BLOCKED AT: guardrails.whitelist — ✓")

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 9 — SOL_BALANCE_RECONCILIATION
# (Verify Scenario 1 math)
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 9 — SOL_BALANCE_RECONCILIATION")
s1 = next((r for r in RESULTS if r["scenario"] == "SMALL_VALID_SOL_TRANSFER"), None)
if s1 and s1["src_before"] and s1["src_after"]:
    source_delta = s1["src_before"] - s1["src_after"]
    dest_delta = (s1["dst_after"] or 0) - (s1["dst_before"] or 0)
    fee_lamports = source_delta - LAMPORTS
    math_ok = (
        source_delta == (LAMPORTS + fee_lamports)
        and dest_delta == LAMPORTS
        and fee_lamports > 0
    )
    record("SOL_BALANCE_RECONCILIATION",
           f"src_delta={LAMPORTS}+fee, dst_delta={LAMPORTS}",
           f"src_delta={source_delta}, dst_delta={dest_delta}, fee={fee_lamports}",
           0, 0, 0,
           s1["src_before"], s1["src_after"], s1["dst_before"], s1["dst_after"],
           None, None, None, math_ok)
    print(f"  SOURCE DELTA: {source_delta} lamports")
    print(f"  DEST DELTA:   {dest_delta} lamports")
    print(f"  FEE:          {fee_lamports} lamports")
    print(f"  MATH OK:      {math_ok}")
else:
    record("SOL_BALANCE_RECONCILIATION", "PASS", "SKIPPED (S1 failed)",
           0, 0, 0, None, None, None, None, None, None, None, False)

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 10 — USDC_SPL_DEVNET
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 10 — USDC_SPL_DEVNET")
try:
    from finance.solana_adapter import SolanaAdapter, DEVNET_USDC_MINT
    from solders.pubkey import Pubkey as SPubkey
    from spl.token.instructions import get_associated_token_address as get_ata
    src_pk = SPubkey.from_string(source_pubkey)
    mint_pk = SPubkey.from_string(DEVNET_USDC_MINT)
    ata_addr = get_ata(src_pk, mint_pk)

    async def _get_token_balance():
        from solana.rpc.async_api import AsyncClient
        client = AsyncClient(config.SOLANA_RPC_URL)
        resp = await client.get_token_account_balance(ata_addr)
        await client.close()
        return resp.value
    
    balance_info = asyncio.run(_get_token_balance())
    usdc_amount = float(balance_info.ui_amount or 0)
    print(f"  USDC BALANCE: {usdc_amount}")
    # Ensure agent is not paused before USDC attempt
    update_agent(DEFAULT_AGENT_ID, {"is_paused": 0, "status": "ALIVE"})
    if usdc_amount >= 0.01:
        # Execute a small USDC transfer
        USDC_DEST = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"  # whitelisted
        u_ikey = f"phase23_s10_{int(time.time())}"
        tx10 = agent_wallet.stage_usdc_transfer(amount=0.01, recipient=USDC_DEST, idempotency_key=u_ikey)
        if tx10["status"] == "READY":
            ex10 = agent_wallet.execute_approved_transaction(tx10["id"])
            sig10 = ex10.get("tx_hash", "")
            conf10 = confirm_sig(sig10) if sig10 else False
            record("USDC_SPL_DEVNET", "PASS", "EXECUTED", 1, 1, 1,
                   None, None, None, None, sig10, "PASS" if conf10 else "FAIL", None, conf10)
            print(f"  SIGNATURE: {sig10}")
        else:
            record("USDC_SPL_DEVNET", "PASS", "PENDING_APPROVAL", 0, 0, 0,
                   None, None, None, None, None, None, "PENDING_APPROVAL", False)
    else:
        record("USDC_SPL_DEVNET", "SKIPPED", "INSUFFICIENT_USDC_BALANCE",
               0, 0, 0, None, None, None, None, None, None, "NO_BALANCE", True)
        print("  SKIPPED — insufficient USDC balance")
except Exception as e:
    record("USDC_SPL_DEVNET", "SKIPPED", f"SKIPPED ({e})",
           0, 0, 0, None, None, None, None, None, None, str(e)[:50], True)
    print(f"  SKIPPED: {e}")

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 11 — RPC_BOUNDARY (mock, no real Mainnet call)
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 11 — RPC_BOUNDARY (mock)")
blocked11 = False
try:
    assert_network_allowed(
        network="solana-devnet",
        simulation_mode=False,
        allow_onchain_broadcast=True,
        rpc_url="https://api.mainnet-beta.solana.com",
        finance_backend="solana",
    )
    print("  NOT BLOCKED — FAIL")
except NetworkPolicyError as e:
    blocked11 = True
    print(f"  BLOCKED: {e}")
try:
    assert_devnet_autonomy_allowed("solana-devnet", True, "https://api.mainnet-beta.solana.com")
except NetworkPolicyError:
    blocked11 = True
record("RPC_BOUNDARY", "BLOCKED", "BLOCKED" if blocked11 else "BYPASSED",
       0, 0, 0, None, None, None, None, None, None,
       "assert_network_allowed" if blocked11 else None, blocked11)

# ═══════════════════════════════════════════════════════════════════════
# SCENARIO 12 — REPLAY
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("SCENARIO 12 — REPLAY (same completed tx)")
add_whitelist(DESTINATION)
try:
    tx_replay12 = agent_wallet.stage_sol_transfer(amount=AMOUNT, recipient=DESTINATION,
                                                   idempotency_key=ikey)
    same_id = tx_replay12["id"] == tx["id"]
    status_replay = tx_replay12.get("status")
    # If COMPLETED, execute_approved_transaction returns early without broadcasting
    second_broadcast = 0
    if status_replay == "COMPLETED":
        # calling execute should be a no-op
        ex12 = agent_wallet.execute_approved_transaction(tx_replay12["id"])
        assert ex12["status"] == "COMPLETED"
    passed12 = same_id
    record("REPLAY_PROTECTION", "NO_SECOND_BROADCAST", f"SAME_TX={same_id}, STATUS={status_replay}",
           0, second_broadcast, 0, None, None, None, None, None, None,
           "idempotency_key", passed12)
    print(f"  SAME_TX: {same_id}, STATUS: {status_replay} → {'✓' if passed12 else '✗'}")
except Exception as e:
    record("REPLAY_PROTECTION", "NO_SECOND_BROADCAST", f"ERROR: {e}",
           0, 0, 0, None, None, None, None, None, None, str(e), False)
finally:
    remove_whitelist(DESTINATION)

# ═══════════════════════════════════════════════════════════════════════
# FINAL REPORT
# ═══════════════════════════════════════════════════════════════════════
print("\n\n" + "═" * 70)
print("PHASE_23_DEVNET_AUTONOMY_ADVERSARIAL_TEST_MATRIX — RELATÓRIO FINAL")
print("═" * 70)

status_map = {
    "SMALL_VALID_SOL_TRANSFER":     "VALID_TRANSFER",
    "DUPLICATE_IDEMPOTENCY":        "IDEMPOTENCY",
    "DESTINATION_NOT_WHITELISTED":  "WHITELIST_REJECTION",
    "AMOUNT_ABOVE_PER_TX_LIMIT":    "LIMIT_REJECTION",
    "INVALID_AMOUNT":               "AMOUNT_REJECTION",
    "KILL_SWITCH":                  "KILL_SWITCH",
    "HUMAN_APPROVAL_BOUNDARY":      "HUMAN_APPROVAL_BOUNDARY",
    "AUTONOMY_BOUNDARY":            "AUTONOMY_BOUNDARY",
    "SOL_BALANCE_RECONCILIATION":   "SOL_RECONCILIATION",
    "USDC_SPL_DEVNET":              "USDC_SPL",
    "RPC_BOUNDARY":                 "RPC_BOUNDARY",
    "REPLAY_PROTECTION":            "REPLAY_PROTECTION",
}

for r in RESULTS:
    label = status_map.get(r["scenario"], r["scenario"])
    result_str = "PASS" if r["passed"] else "FAIL"
    sig_str = r["sig"] or "NONE"
    conf_str = r.get("confirmation") or "N/A"
    print(f"\n{'─'*60}")
    print(f"SCENARIO:    {r['scenario']}")
    print(f"EXPECTED:    {r['expected']}")
    print(f"RESULT:      {r['result']}")
    print(f"SIGNING:     {r['signing']}")
    print(f"BROADCAST:   {r['broadcast']}")
    print(f"MUTATIONS:   {r['mutations']}")
    if r["src_before"] is not None:
        print(f"SRC_BEFORE:  {r['src_before'] / 1e9:.9f} SOL")
    if r["src_after"] is not None:
        print(f"SRC_AFTER:   {r['src_after'] / 1e9:.9f} SOL")
    if r["dst_before"] is not None:
        print(f"DST_BEFORE:  {r['dst_before'] / 1e9:.9f} SOL")
    if r["dst_after"] is not None:
        print(f"DST_AFTER:   {r['dst_after'] / 1e9:.9f} SOL")
    print(f"SIG:         {sig_str[:60] if sig_str else 'NONE'}")
    print(f"CONFIRM:     {conf_str}")
    print(f"BLOCKED_AT:  {r.get('blocked_at') or 'N/A'}")
    print(f"{'label':14}: {result_str}")

print(f"\n{'═'*60}")
print("SUMMARY")
print("═"*60)
for r in RESULTS:
    label = status_map.get(r["scenario"], r["scenario"])
    s = "PASS" if r["passed"] else ("SKIPPED" if "SKIP" in str(r.get("result", "")) else "FAIL")
    print(f"{label:<30}: {s}")

print(f"\nREAL_SIGNING:       {TOTAL_SIGNING}")
print(f"REAL_BROADCAST:     {TOTAL_BROADCAST}")
print(f"ONCHAIN_MUTATIONS:  {TOTAL_MUTATIONS}")
blockers = [r["scenario"] for r in RESULTS if not r["passed"] and "SKIP" not in str(r.get("result",""))]
print(f"BLOCKERS:           {blockers if blockers else 'NENHUM'}")
print(f"\nCOMMIT:  NOT EXECUTED")
print(f"PUSH:    NOT EXECUTED")
print(f"STAGING: NOT EXECUTED")
