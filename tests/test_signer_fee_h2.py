"""H-2 regressions (2026-10): the signer prices the transaction fee.

Before: Compute Budget instructions were classified but never priced, so the
SOL cap ignored the priority fee. Reproducer (verified with integers):
    SetComputeUnitLimit(1_400_000) + SetComputeUnitPrice(10**12 micro-lamports/CU)
    1_400_000 * 10**12 = 1.4e18 micro-lamports -> ceil(/1e6) = 1_400_000_000_000
    lamports = 1400 SOL of DECLARED maximum fee (not a measured charge),
    while metered_totals reported {"SOL": 1000} under a 1000-lamport cap.

Now: fee = 5000 x signatures + ceil(price x limit / 1e6) (1.4M assumed when
no limit is set), bounded by the policy, and counted with the SOL spent when
the signer is the fee payer. Hermetic: no network, no real keys.
"""
import json
import struct
import sys
from pathlib import Path

import pytest
from solders.address_lookup_table_account import AddressLookupTableAccount
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message, MessageV0
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import VersionedTransaction

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_signer_policy_tx_totals_and_quorum import FEE, World  # noqa: E402

from security import signer_policy as pol  # noqa: E402

CB = Pubkey.from_string(pol.COMPUTE_BUDGET_PROGRAM)


def limit_ix(units, raw=None):
    return Instruction(CB, raw if raw is not None else bytes([2]) + struct.pack("<I", units), [])


def price_ix(micro, raw=None):
    return Instruction(CB, raw if raw is not None else bytes([3]) + struct.pack("<Q", micro), [])


def fee_world(sol_cap=1_000, max_price=0, max_limit=pol.MAX_COMPUTE_UNIT_LIMIT, max_fee=0):
    w = World(sol_cap=sol_cap)
    w.cfg = pol.SignerPolicyConfig(**{
        **w.cfg.__dict__,
        "allowed_programs": w.cfg.allowed_programs | {pol.COMPUTE_BUDGET_PROGRAM},
        "allowed_instruction_kinds": w.cfg.allowed_instruction_kinds | {"compute_budget.2", "compute_budget.3"},
        "max_compute_unit_price_micro_lamports": max_price, "max_compute_unit_limit": max_limit,
        "max_fee_lamports_per_tx": max_fee})
    return w


def fee_of(w, ixs):
    return pol.analyze_fee(pol.inspect_transaction(w.tx(ixs)))


# ── the reported case ─────────────────────────────────────────────────────


def test_reported_priority_fee_is_now_priced_and_denied():
    w = fee_world(sol_cap=1_000, max_price=10**12)          # even a policy that allows that price
    ixs = [limit_ix(1_400_000), price_ix(10**12), w.sol(1_000)]
    fee = fee_of(w, ixs)
    assert fee.compute_unit_limit == 1_400_000 and fee.compute_unit_price == 10**12
    assert fee.priority_fee == 1_400_000_000_000             # 1400 SOL, declared maximum
    assert fee.base_fee == FEE and fee.total_fee == 1_400_000_005_000
    totals, problems = pol.spend_totals(pol.inspect_transaction(w.tx(ixs)), w.cfg.signer_pubkey)
    assert totals == {"SOL": 1_000 + 1_400_000_005_000} and problems == ()
    d = w.evaluate(w.tx(ixs))
    assert not d.allow and "amount_over_limit" in d.reasons


def test_default_policy_allows_no_priority_fee_at_all():
    w = fee_world(sol_cap=10**15)                            # huge SOL cap, default price cap 0
    d = w.evaluate(w.tx([limit_ix(200_000), price_ix(1), w.sol(1_000)]))
    assert not d.allow and "compute_unit_price_over_policy" in d.reasons


# ── fee arithmetic ────────────────────────────────────────────────────────


def test_zero_price_costs_only_the_base_fee():
    w = fee_world()
    fee = fee_of(w, [limit_ix(200_000), price_ix(0), w.sol(1_000)])
    assert (fee.priority_fee, fee.total_fee) == (0, FEE)
    assert w.evaluate(w.tx([limit_ix(200_000), price_ix(0), w.sol(1_000)])).allow


def test_high_price_with_a_normal_limit():
    w = fee_world(sol_cap=1_000 + 200_000, max_price=1_000_000)   # 1 lamport per CU
    ixs = [limit_ix(200_000), price_ix(1_000_000), w.sol(1_000)]
    assert fee_of(w, ixs).priority_fee == 200_000
    assert w.evaluate(w.tx(ixs)).allow                             # 1000 + 5000 + 200000 == cap
    w2 = fee_world(sol_cap=1_000 + 200_000 - 1, max_price=1_000_000)
    d = w2.evaluate(w2.tx(ixs))
    assert not d.allow and "amount_over_limit" in d.reasons        # one lamport over


def test_priority_fee_is_rounded_up():
    w = fee_world()
    assert fee_of(w, [limit_ix(1), price_ix(1), w.sol(1)]).priority_fee == 1      # 1e-6 lamport -> 1
    assert fee_of(w, [limit_ix(3), price_ix(333_334), w.sol(1)]).priority_fee == 2  # 1.000002 -> 2


def test_missing_limit_assumes_the_runtime_maximum():
    w = fee_world(max_price=10, max_limit=200_000)
    fee = fee_of(w, [price_ix(10), w.sol(1_000)])
    assert (fee.compute_unit_limit, fee.compute_unit_limit_explicit, fee.priority_fee) == (1_400_000, False, 14)
    d = w.evaluate(w.tx([price_ix(10), w.sol(1_000)]))
    assert not d.allow and "compute_unit_limit_over_policy" in d.reasons


def test_maximum_permitted_limit_and_beyond():
    w = fee_world(max_price=1, max_limit=pol.MAX_COMPUTE_UNIT_LIMIT, sol_cap=1_000 + 2)
    assert w.evaluate(w.tx([limit_ix(1_400_000), price_ix(1), w.sol(1_000)])).allow   # fee 5000 + 2
    d = w.evaluate(w.tx([limit_ix(1_400_001), price_ix(1), w.sol(1_000)]))
    assert not d.allow and "compute_unit_limit_out_of_range" in d.reasons
    w2 = fee_world(max_limit=200_000)
    d = w2.evaluate(w2.tx([limit_ix(200_001), w2.sol(1_000)]))
    assert not d.allow and "compute_unit_limit_over_policy" in d.reasons
    assert w2.evaluate(w2.tx([limit_ix(200_000), w2.sol(1_000)])).allow


def test_fee_cap_exactly_and_above():
    ixs = lambda w: [limit_ix(100_000), price_ix(10_000), w.sol(1_000)]       # priority 1000
    w = fee_world(sol_cap=10_000, max_price=10_000, max_fee=FEE + 1_000)
    assert w.evaluate(w.tx(ixs(w))).allow
    w = fee_world(sol_cap=10_000, max_price=10_000, max_fee=FEE + 999)
    d = w.evaluate(w.tx(ixs(w)))
    assert not d.allow and "fee_over_limit" in d.reasons


def test_fee_overflow_is_refused():
    w = fee_world(sol_cap=pol.U64_MAX, max_price=pol.U64_MAX)
    ixs = [limit_ix(1_400_000), price_ix(pol.U64_MAX), w.sol(1)]
    fee = fee_of(w, ixs)
    assert fee.total_fee > pol.U64_MAX and "fee_overflow" in fee.problems
    d = w.evaluate(w.tx(ixs))
    assert not d.allow and "fee_overflow" in d.reasons


# ── malformed / duplicate / unsupported ───────────────────────────────────


@pytest.mark.parametrize("ix", [
    lambda: price_ix(0, raw=bytes([3]) + b"\x01\x02\x03\x04"),             # truncated u64
    lambda: price_ix(0, raw=bytes([3]) + struct.pack("<Q", 5) + b"\x00"),   # padded
    lambda: limit_ix(0, raw=bytes([2])),                                    # missing u32
    lambda: Instruction(CB, b"", []),                                       # no tag at all
    lambda: Instruction(CB, bytes([2]) + struct.pack("<I", 1), [AccountMeta(Pubkey.new_unique(), False, False)]),
])
def test_incomplete_or_malformed_compute_budget_is_refused(ix):
    w = fee_world(sol_cap=10**9, max_price=10**9)
    d = w.evaluate(w.tx([ix(), w.sol(1_000)]))
    assert not d.allow and "compute_budget_malformed" in d.reasons


def test_duplicate_compute_budget_instructions_are_refused():
    w = fee_world(sol_cap=10**9, max_price=10**9)
    for ixs in ([price_ix(1), price_ix(1)], [limit_ix(1), limit_ix(200_000)], [price_ix(0), price_ix(10**6)]):
        d = w.evaluate(w.tx([*ixs, w.sol(1_000)]))
        assert not d.allow and "compute_budget_duplicate" in d.reasons


@pytest.mark.parametrize("tag", [0, 1, 4, 5, 255])
def test_unsupported_compute_budget_tags_are_refused(tag):
    w = fee_world(sol_cap=10**9, max_price=10**9)
    d = w.evaluate(w.tx([Instruction(CB, bytes([tag]) + struct.pack("<I", 1), []), w.sol(1_000)]))
    assert not d.allow and f"compute_budget_unsupported:{tag}" in d.reasons


def test_precompile_signature_fees_are_not_guessed():
    w = fee_world(sol_cap=10**9)
    pre = Instruction(Pubkey.from_string("Ed25519SigVerify111111111111111111111111111"), bytes([0, 0]), [])
    d = w.evaluate(w.tx([pre, w.sol(1_000)]))
    assert not d.allow and "fee_unpriced_precompile" in d.reasons


def test_unsupported_transaction_format_fails_closed():
    for junk in (b"", b"\x00", b"\x01" + b"\xff" * 40, b"not a transaction"):
        with pytest.raises(Exception):
            pol.inspect_transaction(junk)


# ── base + priority, transfers + fees, no double counting ─────────────────


def test_base_fee_counts_every_required_signature():
    w = fee_world(sol_cap=10**9, max_price=1_000)
    co = Keypair()
    second = Instruction(Pubkey.from_string(pol.SYSTEM_PROGRAM),      # transfer signed by a 2nd key
                         bytes([2, 0, 0, 0]) + struct.pack("<Q", 7),
                         [AccountMeta(co.pubkey(), True, True), AccountMeta(w.dest, False, True)])
    msg = Message.new_with_blockhash([limit_ix(10_000), price_ix(1_000), w.sol(1_000), second], w.kp.pubkey(),
                                     Hash.new_unique())
    tx = bytes(VersionedTransaction.populate(msg, [Signature.default()] * 2))
    fee = pol.analyze_fee(pol.inspect_transaction(tx))
    assert (fee.signatures, fee.base_fee, fee.priority_fee, fee.total_fee) == (2, 2 * FEE, 10, 2 * FEE + 10)


def test_fee_is_added_to_the_sol_spent_exactly_once():
    w = fee_world(max_price=1_000)
    ins = pol.inspect_transaction(w.tx([limit_ix(10_000), price_ix(1_000), w.sol(300), w.sol(200)]))
    metered, _ = pol.metered_totals(ins)
    totals, problems = pol.spend_totals(ins, w.cfg.signer_pubkey)
    assert metered == {"SOL": 500}                         # transfers only
    assert totals == {"SOL": 500 + FEE + 10} and problems == ()
    assert pol.amounts_by_asset(ins) == {"SOL": 500}       # the client's claims are unchanged


def test_fee_counts_against_a_token_only_transaction():
    w = fee_world(max_price=0)
    ins = pol.inspect_transaction(w.tx([w.tok(1_000)]))
    assert pol.spend_totals(ins, w.cfg.signer_pubkey)[0] == {str(w.mint): 1_000, "SOL": FEE}
    w.cfg = pol.SignerPolicyConfig(**{**w.cfg.__dict__, "max_amount_per_tx": {str(w.mint): 5_000},
                                      "max_amount_per_window": {str(w.mint): 50_000}})
    d = w.evaluate(w.tx([w.tok(1_000)]))
    assert not d.allow and "amount_limit_not_configured" in d.reasons     # the SOL fee needs a cap


def test_fee_is_not_charged_to_the_signer_when_someone_else_pays():
    w = fee_world()
    ins = pol.inspect_transaction(w.tx([w.sol(100)]))
    assert pol.spend_totals(ins, str(Pubkey.new_unique()))[0] == {"SOL": 100}


def test_window_reservation_includes_the_fee():
    w = fee_world(max_price=1_000)
    ins = pol.inspect_transaction(w.tx([limit_ix(10_000), price_ix(1_000), w.sol(100)]))
    store = pol.InMemoryReplayStore()
    amounts = pol.spend_totals(ins, w.cfg.signer_pubkey)[0]
    cap = {"SOL": 100 + FEE + 10}
    assert store.reserve("fp-a", "op-a", amounts, cap, 3600, now=1000.0) == "ok"
    assert store.reserve("fp-b", "op-b", {"SOL": 1}, cap, 3600, now=1001.0) == "cumulative_limit"


# ── v0 / address lookup tables ────────────────────────────────────────────


def _v0(w, ixs, alts=()):
    msg = MessageV0.try_compile(w.kp.pubkey(), ixs, list(alts), Hash.new_unique())
    return bytes(VersionedTransaction.populate(msg, [Signature.default()]))


def test_v0_message_fee_is_priced():
    w = fee_world(sol_cap=1_000 + 20, max_price=100)
    tx = _v0(w, [limit_ix(200_000), price_ix(100), w.sol(1_000)])
    fee = pol.analyze_fee(pol.inspect_transaction(tx))
    assert (fee.priority_fee, fee.total_fee) == (20, FEE + 20)
    assert w.evaluate(tx).allow


def test_v0_with_lookup_tables_cannot_be_priced_and_is_denied():
    w = fee_world(sol_cap=10**9, max_price=100)
    alt_key = Pubkey.new_unique()
    alt = AddressLookupTableAccount(alt_key, [CB, w.dest])
    tx = _v0(w, [limit_ix(200_000), price_ix(100), w.sol(1_000)], [alt])
    ins = pol.inspect_transaction(tx)
    assert ins.uses_address_lookup_tables
    d = w.evaluate(tx)
    assert ins.unresolved_accounts                      # the recipient comes from the table
    assert not d.allow and "address_lookup_table_not_allowed" in d.reasons
    assert "fee_unknown_unresolved_program" in pol.analyze_fee(ins).problems


# ── policy loader ─────────────────────────────────────────────────────────


def _policy_file(tmp_path, **over):
    example = Path(__file__).resolve().parents[1] / "security" / "signer_policy.example.json"
    data = json.loads(example.read_text(encoding="utf-8"))
    data.update(over)
    p = tmp_path / "signer_policy.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("over", [
    {"max_compute_unit_limit": 1_400_001}, {"max_compute_unit_limit": -1},
    {"max_compute_unit_price_micro_lamports": -1}, {"max_fee_lamports_per_tx": -5},
    {"max_fee_lamports_per_tx": 2**64}, {"max_compute_unit_price_micro_lamports": True},
    {"max_compute_unit_limit": 1.5},
])
def test_loader_rejects_invalid_fee_bounds(tmp_path, over):
    with pytest.raises(pol.PolicyUnavailable):
        pol.load_policy_config(_policy_file(tmp_path, **over))


def test_loader_defaults_allow_no_priority_fee(tmp_path):
    cfg = pol.load_policy_config(_policy_file(tmp_path))
    assert (cfg.max_compute_unit_price_micro_lamports, cfg.max_compute_unit_limit, cfg.max_fee_lamports_per_tx) \
        == (0, pol.MAX_COMPUTE_UNIT_LIMIT, 0)
    cfg = pol.load_policy_config(_policy_file(tmp_path, max_compute_unit_price_micro_lamports=50_000,
                                              max_compute_unit_limit=300_000, max_fee_lamports_per_tx=25_000))
    assert (cfg.max_compute_unit_price_micro_lamports, cfg.max_compute_unit_limit, cfg.max_fee_lamports_per_tx) \
        == (50_000, 300_000, 25_000)


# ── operator approval display ─────────────────────────────────────────────


def test_operator_sees_the_fee_in_lamports_and_sol_next_to_the_raw_values():
    from scripts.approve_operation import decode_transaction, render

    w = fee_world()
    decoded = decode_transaction(w.tx([limit_ix(1_400_000), price_ix(10**12), w.sol(1_000)]))
    assert decoded["fee"]["total_fee_lamports"] == 1_400_000_005_000
    text = render(decoded, {"operation_id": "op", "operation_type": "transfer", "network": "solana-mainnet"}, "d")
    assert "MAX FEE        1400000005000 lamports = 1400.000005000 SOL" in text
    assert "micro_lamports_per_cu: 1000000000000" in text          # the raw value is still shown
    assert "ceil(1000000000000 micro-lamports/CU x 1400000 CU (explicit) / 1e6)" in text


def test_operator_tool_refuses_fees_it_cannot_bound():
    from scripts.approve_operation import decode_transaction

    w = fee_world()
    with pytest.raises(ValueError, match="duplicate compute-budget"):
        decode_transaction(w.tx([price_ix(1), price_ix(2), w.sol(1)]))
    with pytest.raises(ValueError, match="runtime maximum"):
        decode_transaction(w.tx([limit_ix(1_400_001), w.sol(1)]))
    assert decode_transaction(w.tx([w.sol(1)]))["fee"]["compute_unit_limit_source"] == "assumed_max"
