"""Regression: the signer's per-transaction limit applies to the WHOLE
transaction, and the operator quorum (>= 2) is enforced by the signer itself.

Before this fix `max_amount_per_tx` was compared with each instruction alone:
two 600-lamport transfers in one transaction passed a 1_000 cap. The quorum
accepted `approval_threshold = 1` (one operator could move funds alone), and
the policy file accepted thresholds above the operator count or duplicated keys.

Hermetic: ephemeral keys, synthetic unsigned transactions, files in tmp_path.
Nothing is signed with a real key, nothing touches the network.
"""
import base64
import json
import struct
import threading
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from solders.address_lookup_table_account import AddressLookupTableAccount
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message, MessageV0
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import TransferParams, transfer
from solders.transaction import VersionedTransaction

from security import signer_policy as pol

NET = "solana-mainnet"
SYSTEM = Pubkey.from_string(pol.SYSTEM_PROGRAM)
TOKEN = Pubkey.from_string(pol.SPL_TOKEN_PROGRAM)
FEE = pol.LAMPORTS_PER_SIGNATURE      # base fee of a one-signature transaction


def _pub(key):
    return base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,
                                                          serialization.PublicFormat.Raw)).decode()


class World:
    def __init__(self, sol_cap=1_000, mint_cap=5_000, threshold=2, n_ops=2):
        self.kp = Keypair()
        self.dest, self.dest2 = Pubkey.new_unique(), Pubkey.new_unique()
        self.mint, self.mint2 = Pubkey.new_unique(), Pubkey.new_unique()
        self.src_ata, self.dst_ata = Pubkey.new_unique(), Pubkey.new_unique()
        self.ops = [Ed25519PrivateKey.generate() for _ in range(n_ops)]
        me = str(self.kp.pubkey())
        self.cfg = pol.SignerPolicyConfig(
            signer_pubkey=me, signing_enabled=True, network=NET,
            allowed_programs=frozenset({pol.SYSTEM_PROGRAM, pol.SPL_TOKEN_PROGRAM}),
            allowed_instruction_kinds=frozenset({"system.transfer", "token.transfer_checked",
                                                 "system.create_account", "token.burn"}),
            allowed_recipients=frozenset({str(self.dest), str(self.dest2), str(self.dst_ata)}),
            allowed_source_accounts=frozenset({me, str(self.src_ata)}),
            allowed_mints=frozenset({str(self.mint), str(self.mint2)}),
            allowed_operation_types=frozenset({"transfer"}),
            # H-2: the SOL cap covers transfers + the fee the signer pays. These
            # transactions carry exactly one signature and no priority fee, so FEE
            # of headroom keeps every boundary below measuring the transfer sum.
            max_amount_per_tx={"SOL": sol_cap + FEE, str(self.mint): mint_cap, str(self.mint2): mint_cap},
            max_amount_per_window={"SOL": 10 * (sol_cap + FEE), str(self.mint): 10 * mint_cap,
                                   str(self.mint2): 10 * mint_cap},
            window_seconds=3600, approval_threshold=threshold,
            operator_pubkeys_b64=frozenset(_pub(o) for o in self.ops), approval_max_ttl_seconds=600)

    # ── transaction builders ──
    def sol(self, lamports, to=None):
        return transfer(TransferParams(from_pubkey=self.kp.pubkey(), to_pubkey=to or self.dest, lamports=lamports))

    def tok(self, amount, mint=None, decimals=6):
        data = bytes([12]) + struct.pack("<Q", amount) + bytes([decimals])
        return Instruction(TOKEN, data, [AccountMeta(self.src_ata, False, True),
                                         AccountMeta(mint or self.mint, False, False),
                                         AccountMeta(self.dst_ata, False, True),
                                         AccountMeta(self.kp.pubkey(), True, False)])

    def raw_system(self, data, to=None):
        return Instruction(SYSTEM, data, [AccountMeta(self.kp.pubkey(), True, True),
                                          AccountMeta(to or self.dest, False, True)])

    def tx(self, ixs):
        msg = Message.new_with_blockhash(ixs, self.kp.pubkey(), Hash.new_unique())
        return bytes(VersionedTransaction.populate(msg, [Signature.default()]))

    # ── signer-side evaluation with a full, valid quorum ──
    def meta(self, ins, op_id="op-1", approvers=None):
        digest = pol.intent_digest(ins, op_id, "transfer", NET)
        exp = int(time.time()) + 300
        approvals = tuple({"operator_pubkey": _pub(o), "expires_at": exp,
                           "signature": base64.b64encode(o.sign(pol.approval_payload(
                               digest, op_id, exp, ins.fingerprint))).decode()}
                          for o in (self.ops if approvers is None else approvers))
        ixs = ins.instructions
        return pol.SignRequestMeta(
            operation_id=op_id, operation_type="transfer", approvals=approvals, network=NET,
            source=str(self.kp.pubkey()), programs=tuple(sorted({i.program_id for i in ixs})),
            destinations=tuple(sorted({i.destination for i in ixs if i.destination})),
            mints=tuple(sorted({i.mint for i in ixs if i.mint})), amounts=pol.amounts_by_asset(ins),
            fingerprint=ins.fingerprint, expires_at=int(time.time()) + 300)

    def evaluate(self, tx_bytes, **kw):
        ins = pol.inspect_transaction(tx_bytes)
        return pol.evaluate(ins, self.meta(ins, **kw), self.cfg)


# ── 1. the cap applies to the TOTAL per asset, not per instruction ──────────


def test_baseline_single_transfer_under_cap_is_allowed():
    w = World()
    assert w.evaluate(w.tx([w.sol(1_000)])).allow


def test_two_transfers_each_under_cap_but_total_over_cap_are_denied():
    w = World(sol_cap=1_000)
    d = w.evaluate(w.tx([w.sol(600), w.sol(600)]))
    assert not d.allow and "amount_over_limit" in d.reasons


def test_many_small_transfers_to_different_allowed_recipients_are_summed():
    w = World(sol_cap=1_000)
    d = w.evaluate(w.tx([w.sol(300), w.sol(300, w.dest2), w.sol(300), w.sol(300, w.dest2)]))
    assert not d.allow and "amount_over_limit" in d.reasons
    assert w.evaluate(w.tx([w.sol(250), w.sol(250, w.dest2), w.sol(500)])).allow  # exactly 1_000


def test_identical_repeated_instructions_each_count():
    """Two byte-identical transfers are two real transfers on-chain."""
    w = World(sol_cap=1_000)
    ix = w.sol(501)
    d = w.evaluate(w.tx([ix, ix]))
    assert not d.allow and "amount_over_limit" in d.reasons


def test_token_transfers_are_summed_per_mint():
    w = World(mint_cap=5_000)
    d = w.evaluate(w.tx([w.tok(3_000), w.tok(3_000)]))
    assert not d.allow and "amount_over_limit" in d.reasons


def test_each_asset_has_an_independent_cap():
    w = World(sol_cap=1_000, mint_cap=5_000)
    # SOL total 1_000 (ok), mint total 5_000 (ok), mint2 total 5_000 (ok): never mixed.
    assert w.evaluate(w.tx([w.sol(500), w.sol(500), w.tok(2_500), w.tok(2_500),
                            w.tok(5_000, w.mint2)])).allow
    # SOL within cap, one mint over: denied.
    d = w.evaluate(w.tx([w.sol(10), w.tok(4_000), w.tok(1_001)]))
    assert not d.allow and "amount_over_limit" in d.reasons


def test_lamports_and_token_units_never_share_a_cap():
    w = World(sol_cap=1_000, mint_cap=5_000)
    # 4_000 token units are fine for the mint even though they exceed the SOL cap.
    assert w.evaluate(w.tx([w.tok(4_000)])).allow
    assert pol.metered_totals(pol.inspect_transaction(w.tx([w.sol(7), w.tok(9)])))[0] == {
        "SOL": 7, str(w.mint): 9}


def test_asset_without_a_configured_cap_is_denied():
    w = World()
    other = Pubkey.new_unique()
    w.cfg = pol.SignerPolicyConfig(**{**w.cfg.__dict__, "allowed_mints": w.cfg.allowed_mints | {str(other)}})
    d = w.evaluate(w.tx([w.tok(1, other)]))
    assert not d.allow and "amount_limit_not_configured" in d.reasons


def test_client_claims_can_never_lower_the_metered_total():
    w = World(sol_cap=1_000)
    ins = pol.inspect_transaction(w.tx([w.sol(600), w.sol(600)]))
    m = w.meta(ins)
    lying = pol.SignRequestMeta(**{**m.__dict__, "amounts": {"SOL": 600}})
    d = pol.evaluate(ins, lying, w.cfg)
    assert not d.allow and {"amount_over_limit", "amounts_mismatch"} <= set(d.reasons)


# ── 2. amounts that cannot be proven -> deny ───────────────────────────────


@pytest.mark.parametrize("data", [
    struct.pack("<I", 2),                                   # no amount at all
    struct.pack("<I", 2) + b"\x01\x02\x03",                 # truncated u64
    struct.pack("<IQ", 2, 10) + b"\x00",                    # trailing byte
])
def test_malformed_transfer_amount_is_denied(data):
    w = World()
    d = w.evaluate(w.tx([w.raw_system(data)]))
    assert not d.allow and "amount_unknown" in d.reasons


def test_u64_max_amounts_overflow_is_denied():
    w = World()
    big = pol.U64_MAX
    w.cfg = pol.SignerPolicyConfig(**{**w.cfg.__dict__, "max_amount_per_tx": {"SOL": big}})
    d = w.evaluate(w.tx([w.raw_system(struct.pack("<IQ", 2, big)), w.raw_system(struct.pack("<IQ", 2, 1))]))
    assert not d.allow and "amount_overflow" in d.reasons


def test_unchecked_token_transfer_without_provable_mint_is_denied():
    w = World()
    ix = Instruction(TOKEN, bytes([3]) + struct.pack("<Q", 1),
                     [AccountMeta(w.src_ata, False, True), AccountMeta(w.dst_ata, False, True),
                      AccountMeta(w.kp.pubkey(), True, False)])
    w.cfg = pol.SignerPolicyConfig(**{**w.cfg.__dict__, "allowed_instruction_kinds":
                                      w.cfg.allowed_instruction_kinds | {"token.transfer"}})
    d = w.evaluate(w.tx([ix]))
    assert not d.allow and {"mint_unknown", "asset_unknown"} <= set(d.reasons)


def test_unmetered_value_instructions_are_denied_even_when_allowlisted():
    w = World()
    create = Instruction(SYSTEM, struct.pack("<IQQ", 0, 10_000_000, 0) + bytes(SYSTEM),
                         [AccountMeta(w.kp.pubkey(), True, True), AccountMeta(w.dest, True, True)])
    burn = Instruction(TOKEN, bytes([8]) + struct.pack("<Q", 1),
                       [AccountMeta(w.src_ata, False, True), AccountMeta(w.mint, False, True),
                        AccountMeta(w.kp.pubkey(), True, False)])
    for ix, kind in ((create, "system.create_account"), (burn, "token.burn")):
        d = w.evaluate(w.tx([ix]))
        assert not d.allow and f"unmetered_value_instruction:{kind}" in d.reasons


def test_authority_change_and_unknown_instructions_are_denied():
    w = World()
    set_auth = Instruction(TOKEN, bytes([6, 2, 0]), [AccountMeta(w.src_ata, False, True),
                                                     AccountMeta(w.kp.pubkey(), True, False)])
    d = w.evaluate(w.tx([w.sol(1), set_auth]))
    assert not d.allow and "authority_or_custody_change:token.set_authority" in d.reasons
    unknown = Instruction(Pubkey.new_unique(), b"\x00", [AccountMeta(w.kp.pubkey(), True, True)])
    d = w.evaluate(w.tx([w.sol(1), unknown]))
    assert not d.allow and "program_not_allowed" in d.reasons


def test_address_lookup_table_accounts_are_denied():
    w = World()
    alt_key = Pubkey.new_unique()
    alt = AddressLookupTableAccount(alt_key, [w.dest])
    msg = MessageV0.try_compile(w.kp.pubkey(), [w.sol(10)], [alt], Hash.new_unique())
    tx = bytes(VersionedTransaction.populate(msg, [Signature.default()]))
    ins = pol.inspect_transaction(tx)
    assert ins.uses_address_lookup_tables and ins.unresolved_accounts
    d = pol.evaluate(ins, w.meta(ins), w.cfg)
    assert not d.allow
    assert {"address_lookup_table_not_allowed", "unresolved_accounts"} <= set(d.reasons)
    # Even an allowlisted table cannot be metered offline: still denied.
    w.cfg = pol.SignerPolicyConfig(**{**w.cfg.__dict__, "allow_address_lookup_tables": True,
                                      "allowed_lookup_tables": frozenset({str(alt_key)})})
    d = pol.evaluate(ins, w.meta(ins), w.cfg)
    assert not d.allow and "unresolved_accounts" in d.reasons


# ── 3. quorum is enforced by the signer itself ─────────────────────────────


def test_threshold_one_never_signs_even_with_a_valid_approval():
    w = World(threshold=1, n_ops=1)
    d = w.evaluate(w.tx([w.sol(10)]))
    assert not d.allow and "multisig_not_configured" in d.reasons
    assert "multisig_not_configured" in pol.signing_gate("tok", w.cfg, pol.InMemoryReplayStore(), True)


def test_threshold_above_operator_count_is_denied():
    w = World(threshold=3, n_ops=2)
    d = w.evaluate(w.tx([w.sol(10)]))
    assert not d.allow and "multisig_misconfigured" in d.reasons
    assert "multisig_misconfigured" in pol.signing_gate("tok", w.cfg, pol.InMemoryReplayStore(), True)


def test_one_operator_cannot_count_twice():
    w = World(threshold=2, n_ops=2)
    ins = pol.inspect_transaction(w.tx([w.sol(10)]))
    m = w.meta(ins, approvers=[w.ops[0]])
    doubled = pol.SignRequestMeta(**{**m.__dict__, "approvals": m.approvals + m.approvals})
    assert pol.verify_approvals(ins, doubled, w.cfg, time.time()) == (False, "multisig_insufficient")


def test_non_canonical_encoding_of_an_operator_key_is_not_a_second_operator():
    w = World(threshold=2, n_ops=2)
    ins = pol.inspect_transaction(w.tx([w.sol(10)]))
    m = w.meta(ins, approvers=[w.ops[0]])
    canon = m.approvals[0]["operator_pubkey"]
    alias = canon[:-2] + chr(ord(canon[-2]) + 1) + "="   # same 32 bytes, other padding bits
    assert base64.b64decode(alias) == base64.b64decode(canon) and alias != canon
    twin = {**m.approvals[0], "operator_pubkey": alias}
    m2 = pol.SignRequestMeta(**{**m.__dict__, "approvals": m.approvals + (twin,)})
    assert pol.verify_approvals(ins, m2, w.cfg, time.time()) == (False, "multisig_insufficient")
    # ...and a policy listing the alias next to the real key is not loadable as 2 operators.
    with pytest.raises(ValueError):
        pol.operator_key_set([canon, alias])


def test_expired_unknown_operator_and_wrong_message_approvals_do_not_count():
    w = World(threshold=2, n_ops=2)
    ins = pol.inspect_transaction(w.tx([w.sol(10)]))
    ok = w.meta(ins)
    assert pol.verify_approvals(ins, ok, w.cfg, time.time()) == (True, "multisig_ok")
    # expired
    assert pol.verify_approvals(ins, ok, w.cfg, time.time() + 10_000)[0] is False
    # outsider
    outsider = w.meta(ins, approvers=[w.ops[0], Ed25519PrivateKey.generate()])
    assert pol.verify_approvals(ins, outsider, w.cfg, time.time()) == (False, "multisig_insufficient")
    # approvals of another message (same intent, new blockhash)
    other = pol.inspect_transaction(w.tx([w.sol(10)]))
    moved = pol.SignRequestMeta(**{**w.meta(other).__dict__, "fingerprint": ins.fingerprint})
    assert pol.verify_approvals(ins, moved, w.cfg, time.time()) == (False, "multisig_insufficient")
    # bound to the operation type / id
    retyped = pol.SignRequestMeta(**{**ok.__dict__, "operation_type": "swap"})
    assert pol.verify_approvals(ins, retyped, w.cfg, time.time()) == (False, "multisig_insufficient")


def _policy_file(tmp_path, **over):
    ops = [Ed25519PrivateKey.generate() for _ in range(2)]
    data = {"version": 1, "signing_enabled": True, "signer_pubkey": str(Keypair().pubkey()),
            "network": NET, "allowed_programs": [pol.SYSTEM_PROGRAM],
            "allowed_instruction_kinds": ["system.transfer"], "allowed_recipients": [],
            "allowed_source_accounts": [], "allowed_mints": [], "allowed_operation_types": ["transfer"],
            "max_amount_per_tx": {"SOL": 1}, "max_amount_per_window": {"SOL": 1}, "window_seconds": 60,
            "allow_address_lookup_tables": False, "allowed_lookup_tables": [],
            "approval_threshold": 2, "operator_pubkeys_b64": [_pub(o) for o in ops],
            "approval_max_ttl_seconds": 600}
    data.update(over)
    p = tmp_path / "policy.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p), data


def test_policy_file_quorum_validation(tmp_path):
    path, data = _policy_file(tmp_path)
    assert pol.load_policy_config(path).approval_threshold == 2
    k = data["operator_pubkeys_b64"][0]
    for over, msg in (
        ({"approval_threshold": 1}, "approval_threshold must be >= 2"),
        ({"approval_threshold": 3}, "exceeds the number of operator keys"),
        ({"operator_pubkeys_b64": [k, k]}, "duplicate operator key"),
        ({"operator_pubkeys_b64": [k, "not-a-key"]}, "operator_pubkeys_b64 invalid"),
        ({"approval_max_ttl_seconds": 0}, "approval_max_ttl_seconds"),
        ({"approval_threshold": 0}, "approval_threshold must be >= 2"),      # enabled without quorum
        ({"allowed_programs": [""]}, "list of non-empty strings"),
    ):
        path, _ = _policy_file(tmp_path, **over)
        with pytest.raises(pol.PolicyUnavailable, match=msg):
            pol.load_policy_config(path)
    # A disabled, not-yet-configured policy still loads (and denies everything).
    path, _ = _policy_file(tmp_path, signing_enabled=False, approval_threshold=0, operator_pubkeys_b64=[])
    cfg = pol.load_policy_config(path)
    assert "multisig_not_configured" in pol.signing_gate("tok", cfg, pol.InMemoryReplayStore(), True)


# ── 4. cumulative window under concurrency ─────────────────────────────────


def test_concurrent_reservations_never_exceed_the_window_cap(tmp_path):
    """Two operations, each within the per-tx cap, together over the window cap:
    exactly one reservation may win, whatever the interleaving."""
    store = pol.SQLiteReplayStore(str(tmp_path / "replay.db"))
    results, barrier = [], threading.Barrier(8)

    def go(i):
        barrier.wait()
        results.append(store.reserve(f"fp{i}", f"op{i}", amounts={"SOL": 600},
                                     window_caps={"SOL": 1_000}, window_seconds=3600))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["cumulative_limit"] * 7 + ["ok"]
