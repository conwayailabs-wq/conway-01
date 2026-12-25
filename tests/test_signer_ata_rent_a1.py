"""A-1 regressions (2026-10): ATA creation rent paid by the signer is metered.

Before: `ata.create` / `ata.create_idempotent` were checked for owner/mint only,
and spend_totals summed transfers + fee. Four ATA creates funded by the signer
cost 4 x 2_039_280 = 8_157_120 lamports of rent but passed a 6000-lamport SOL cap.
Now each signer-funded create adds the rent-exempt minimum of a 165-byte token
account to totals["SOL"] (per-tx cap AND the window reservation). Hermetic.
"""
import sys
from pathlib import Path

from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import VersionedTransaction

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_signer_policy_tx_totals_and_quorum import FEE, World  # noqa: E402

from security import signer_policy as pol  # noqa: E402

ATA = Pubkey.from_string(pol.ASSOCIATED_TOKEN_PROGRAM)
RENT = 2_039_280  # rent-exempt minimum, 165-byte token account


def ata_world(sol_cap=1_000):
    w = World(sol_cap=sol_cap)
    w.cfg = pol.SignerPolicyConfig(**{
        **w.cfg.__dict__,
        "allowed_programs": w.cfg.allowed_programs | {pol.ASSOCIATED_TOKEN_PROGRAM},
        "allowed_instruction_kinds": w.cfg.allowed_instruction_kinds | {"ata.create", "ata.create_idempotent"}})
    return w


def ata_ix(w, tag=0, payer=None):
    # [payer, ata, owner, mint, system, token_program]
    return Instruction(ATA, bytes([tag]), [
        AccountMeta(payer or w.kp.pubkey(), True, True), AccountMeta(Pubkey.new_unique(), False, True),
        AccountMeta(w.dest, False, False), AccountMeta(w.mint, False, False),
        AccountMeta(Pubkey.from_string(pol.SYSTEM_PROGRAM), False, False),
        AccountMeta(Pubkey.from_string(pol.SPL_TOKEN_PROGRAM), False, False)])


def totals(w, tx_bytes):
    return pol.spend_totals(pol.inspect_transaction(tx_bytes), w.cfg.signer_pubkey)


def test_reported_four_ata_creates_under_a_6000_lamport_cap_are_denied():
    w = ata_world(sol_cap=1_000)                    # SOL cap = 1000 + FEE = 6000
    tx = w.tx([ata_ix(w) for _ in range(4)])
    assert totals(w, tx) == ({"SOL": 4 * RENT + FEE}, ())
    d = w.evaluate(tx)
    assert not d.allow and "amount_over_limit" in d.reasons


def test_create_idempotent_is_counted_as_a_create():
    w = ata_world(sol_cap=1_000)
    tx = w.tx([ata_ix(w, tag=1)])
    assert totals(w, tx) == ({"SOL": RENT + FEE}, ())
    assert not w.evaluate(tx).allow


def test_rent_adds_to_transfers_and_fits_exactly_at_the_cap():
    w = ata_world(sol_cap=RENT + 1_000)
    tx = w.tx([ata_ix(w), w.sol(1_000)])
    assert totals(w, tx) == ({"SOL": RENT + 1_000 + FEE}, ())
    assert w.evaluate(tx).allow
    w2 = ata_world(sol_cap=RENT + 1_000 - 1)
    d = w2.evaluate(w2.tx([ata_ix(w2), w2.sol(1_000)]))
    assert not d.allow and "amount_over_limit" in d.reasons


def test_rent_paid_by_another_account_is_not_charged_to_the_signer():
    w = ata_world()
    other = Keypair()
    msg = Message.new_with_blockhash([ata_ix(w, payer=other.pubkey())], w.kp.pubkey(), Hash.new_unique())
    tx = bytes(VersionedTransaction.populate(msg, [Signature.default(), Signature.default()]))
    assert totals(w, tx) == ({"SOL": 2 * FEE}, ())
