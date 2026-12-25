"""Operator approval is bound to the EXACT Solana message the signer signs.

Three independent parties:
  * agent  (finance/signing.py + security/remote_signer.py) files the request
    with the exact unsigned transaction bytes;
  * operator tool (scripts/approve_operation.py) decodes those bytes ITSELF,
    shows only what they prove, and signs intent digest + message fingerprint;
  * signer (security/signer_policy.py) recomputes both from the bytes it is
    asked to sign and only then counts the approval.

Regression for the blind-signing flaw (the tool showed agent-written metadata
and signed an agent-written digest).
"""
import base64
import importlib.util
import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message, MessageV0
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import TransferParams, transfer
from solders.transaction import VersionedTransaction

from security import signer_policy as pol

ROOT = Path(__file__).resolve().parents[1]
NET = "solana-devnet"


def _tool():
    spec = importlib.util.spec_from_file_location("approve_tool_binding", ROOT / "scripts" / "approve_operation.py")
    mod = importlib.util.module_from_spec(spec)
    with patch("dotenv.load_dotenv", lambda *a, **k: False):
        spec.loader.exec_module(mod)
    return mod


def _tx(msg) -> bytes:
    return bytes(VersionedTransaction.populate(msg, [Signature.default()] * msg.header.num_required_signatures))


def _sol_tx(payer=None, dest=None, lamports=1_000, blockhash=None) -> bytes:
    payer = payer or Keypair()
    dest = dest or Pubkey.new_unique()
    ix = transfer(TransferParams(from_pubkey=payer.pubkey(), to_pubkey=dest, lamports=lamports))
    return _tx(Message.new_with_blockhash([ix], payer.pubkey(), blockhash or Hash.new_unique()))


def _file_honest(op_id, tx_bytes, op_type="transfer", network=NET):
    """Exactly what the agent's signing boundary files."""
    from finance.signing import file_approval_request
    from security.remote_signer import describe_transaction, intent_digest_for, message_fingerprint

    intent = {**describe_transaction(tx_bytes), "operation_id": op_id, "operation_type": op_type, "network": network}
    file_approval_request(op_id, intent_digest_for(tx_bytes, op_id, op_type, network), intent,
                          tx_bytes=tx_bytes, fingerprint=message_fingerprint(tx_bytes))


def _set_row(op_id, **cols):
    from database import get_db
    with get_db() as conn:
        conn.execute(f"UPDATE signer_approval_requests SET {', '.join(f'{k} = ?' for k in cols)} "
                     "WHERE operation_id = ?", (*cols.values(), op_id))
        conn.commit()


def _approvals(op_id):
    from database import get_db
    with get_db() as conn:
        return [{"operator_pubkey": r[0], "expires_at": int(r[1]), "signature": r[2]} for r in conn.execute(
            "SELECT operator_pubkey, expires_at, signature FROM signer_approvals WHERE operation_id = ?", (op_id,))]


def _pub(key):
    return base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,
                                                          serialization.PublicFormat.Raw)).decode()


def _signer_accepts(tx_bytes, op_id, approvals, operators, op_type="transfer"):
    """The SIGNER's own verification, from the bytes it would sign."""
    cfg = pol.SignerPolicyConfig(network=NET, approval_threshold=len(operators),
                                 operator_pubkeys_b64=frozenset(_pub(o) for o in operators),
                                 approval_max_ttl_seconds=900)
    meta = pol.SignRequestMeta(operation_id=op_id, operation_type=op_type, approvals=tuple(approvals))
    return pol.verify_approvals(pol.inspect_transaction(tx_bytes), meta, cfg, time.time())


# ── legitimate path ─────────────────────────────────────────────────────────


def test_legit_approved_message_is_exactly_the_signed_message():
    tool, op, ops = _tool(), "op_ok", [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
    tx = _sol_tx(lamports=4_321)
    _file_honest(op, tx)
    decoded, _canon, _digest = tool.load_verified_request(op, NET)
    # Display is derived from the bytes: the real destination and amount.
    ix = decoded["instructions"][0]
    assert ix["kind"] == "system.transfer" and ix["amount"] == 4_321
    assert decoded["message_fingerprint"] == pol.inspect_transaction(tx).fingerprint
    for o in ops:
        tool.approve(op, o, ttl=600, network=NET, expected_fingerprint=decoded["message_fingerprint"])
    assert _signer_accepts(tx, op, _approvals(op), ops) == (True, "multisig_ok")


def test_operator_tool_agent_and_signer_agree():
    """Three INDEPENDENT implementations, byte for byte (digest + fingerprint)."""
    from security.remote_signer import intent_digest_for, message_fingerprint

    tool = _tool()
    payer = Keypair()
    ixs = [transfer(TransferParams(from_pubkey=payer.pubkey(), to_pubkey=Pubkey.new_unique(), lamports=77))]
    for msg in (Message.new_with_blockhash(ixs, payer.pubkey(), Hash.new_unique()),
                MessageV0.try_compile(payer.pubkey(), ixs, [], Hash.new_unique())):
        tx = _tx(msg)
        ins = pol.inspect_transaction(tx)
        dec = tool.decode_transaction(tx)
        assert dec["message_fingerprint"] == ins.fingerprint == message_fingerprint(tx)
        assert tool.intent_digest(tool.intent_from_transaction(dec, "op", "transfer", NET)) \
            == pol.intent_digest(ins, "op", "transfer", NET) == intent_digest_for(tx, "op", "transfer", NET)


# ── the real transaction differs from what the agent describes ─────────────


def test_real_transaction_different_from_shown_intent_is_refused():
    from security.remote_signer import describe_transaction

    tool, op = _tool(), "op_lie"
    real = _sol_tx(lamports=5_000_000_000)                 # what would really be signed
    shown = _sol_tx(lamports=1_000)                        # what the agent describes
    _file_honest(op, real)
    fake = {**describe_transaction(shown), "operation_id": op, "operation_type": "transfer", "network": NET}
    _set_row(op, intent_json=json.dumps(fake))
    with pytest.raises(tool.IntentMismatch, match="does not match its real"):
        tool.approve(op, Ed25519PrivateKey.generate(), network=NET)
    assert _approvals(op) == []


def test_stored_digest_of_another_transaction_is_refused():
    from security.remote_signer import intent_digest_for

    tool, op = _tool(), "op_digest"
    _file_honest(op, _sol_tx(lamports=1_000))
    _set_row(op, intent_digest=intent_digest_for(_sol_tx(lamports=9_999), op, "transfer", NET))
    with pytest.raises(tool.IntentMismatch, match="stored intent digest"):
        tool.approve(op, Ed25519PrivateKey.generate(), network=NET)
    assert _approvals(op) == []


# ── the message changes after approval ──────────────────────────────────────


def test_message_altered_after_approval_is_rejected_by_the_signer():
    """Same payer, destination and amount -> same INTENT; new blockhash -> new
    MESSAGE. The approval must not carry over."""
    tool, op = _tool(), "op_altered"
    ops = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
    payer, dest = Keypair(), Pubkey.new_unique()
    approved = _sol_tx(payer, dest, 1_000)
    rebuilt = _sol_tx(payer, dest, 1_000)
    assert pol.intent_digest(pol.inspect_transaction(approved), op, "transfer", NET) \
        == pol.intent_digest(pol.inspect_transaction(rebuilt), op, "transfer", NET)
    _file_honest(op, approved)
    for o in ops:
        tool.approve(op, o, network=NET)
    assert _signer_accepts(approved, op, _approvals(op), ops) == (True, "multisig_ok")
    assert _signer_accepts(rebuilt, op, _approvals(op), ops) == (False, "multisig_insufficient")


def test_request_changed_after_display_is_refused():
    tool, op = _tool(), "op_swapped"
    _file_honest(op, _sol_tx())
    decoded, _c, _d = tool.load_verified_request(op, NET)
    _file_honest(op, _sol_tx(lamports=8_888_888))            # still PENDING: the agent refreshes it
    with pytest.raises(tool.IntentMismatch, match="changed after"):
        tool.approve(op, Ed25519PrivateKey.generate(), network=NET,
                     expected_fingerprint=decoded["message_fingerprint"])
    assert _approvals(op) == []


# ── address lookup tables ───────────────────────────────────────────────────


def test_destination_hidden_in_address_lookup_table_is_refused():
    from solders.address_lookup_table_account import AddressLookupTableAccount

    tool, op = _tool(), "op_alt"
    payer, hidden = Keypair(), Pubkey.new_unique()
    ix = transfer(TransferParams(from_pubkey=payer.pubkey(), to_pubkey=hidden, lamports=1))
    alt = AddressLookupTableAccount(key=Pubkey.new_unique(), addresses=[hidden])
    tx = _tx(MessageV0.try_compile(payer.pubkey(), [ix], [alt], Hash.new_unique()))
    assert str(hidden) not in [str(k) for k in VersionedTransaction.from_bytes(tx).message.account_keys]
    _file_honest(op, tx)
    with pytest.raises(tool.IntentMismatch, match="address lookup tables"):
        tool.approve(op, Ed25519PrivateKey.generate(), network=NET)
    assert _approvals(op) == []
    assert pol.inspect_transaction(tx).unresolved_accounts      # the signer refuses it too


def test_program_hidden_in_address_lookup_table_is_refused():
    from solders.address_lookup_table_account import AddressLookupTableAccount

    tool, op = _tool(), "op_alt_prog"
    payer, hidden = Keypair(), Pubkey.new_unique()
    # The instruction's ACCOUNT comes from the table; the tool must not guess it.
    ix = transfer(TransferParams(from_pubkey=payer.pubkey(), to_pubkey=hidden, lamports=5))
    alt = AddressLookupTableAccount(key=Pubkey.new_unique(), addresses=[hidden, Pubkey.new_unique()])
    tx = _tx(MessageV0.try_compile(payer.pubkey(), [ix], [alt], Hash.new_unique()))
    with pytest.raises(ValueError, match="address lookup tables"):
        tool.decode_transaction(tx)


# ── malformed / undecodable / unsupported ───────────────────────────────────


@pytest.mark.parametrize("tx_b64, reason", [
    (None, "carries no transaction bytes"),
    (base64.b64encode(b"\x01\x02not-a-transaction").decode(), "cannot be decoded"),
    ("%%%not-base64%%%", "REFUSED"),
])
def test_missing_or_undecodable_transaction_is_refused(tx_b64, reason):
    tool, op = _tool(), "op_bad"
    _file_honest(op, _sol_tx())
    _set_row(op, tx_b64=tx_b64)
    with pytest.raises(tool.IntentMismatch, match=reason):
        tool.approve(op, Ed25519PrivateKey.generate(), network=NET)
    assert _approvals(op) == []


def test_program_that_cannot_be_interpreted_is_refused():
    tool, op = _tool(), "op_jup"
    payer = Keypair()
    jup = Pubkey.from_string("JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4")
    tx = _tx(Message.new_with_blockhash([Instruction(jup, b"\x01\x02", [AccountMeta(payer.pubkey(), True, True)])],
                                        payer.pubkey(), Hash.new_unique()))
    _file_honest(op, tx, op_type="swap")
    with pytest.raises(tool.IntentMismatch, match="cannot be interpreted safely"):
        tool.approve(op, Ed25519PrivateKey.generate(), network=NET)
    assert _approvals(op) == []


def test_unchecked_token_transfer_is_refused():
    """token.transfer does not prove the mint: never approvable."""
    tool = _tool()
    payer = Keypair()
    tok = Pubkey.from_string(tool.TOKEN_PROGRAMS[0])
    data = bytes([3]) + (1000).to_bytes(8, "little")
    ix = Instruction(tok, data, [AccountMeta(Pubkey.new_unique(), False, True),
                                 AccountMeta(Pubkey.new_unique(), False, True),
                                 AccountMeta(payer.pubkey(), True, False)])
    with pytest.raises(ValueError, match="transferChecked"):
        tool.decode_transaction(_tx(Message.new_with_blockhash([ix], payer.pubkey(), Hash.new_unique())))


# ── operation id / network ─────────────────────────────────────────────────


def test_approval_for_a_different_operation_id_is_rejected_by_the_signer():
    tool, op = _tool(), "op_A"
    ops = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
    tx = _sol_tx()
    _file_honest(op, tx)
    for o in ops:
        tool.approve(op, o, network=NET)
    assert _signer_accepts(tx, "op_A", _approvals(op), ops)[0] is True
    assert _signer_accepts(tx, "op_B", _approvals(op), ops) == (False, "multisig_insufficient")


def test_description_naming_another_operation_is_refused():
    tool = _tool()
    _file_honest("op_real", _sol_tx())
    from database import get_db
    with get_db() as conn:                                   # same row filed under another id
        row = conn.execute("SELECT intent_digest, intent_json, tx_b64, message_fingerprint FROM "
                           "signer_approval_requests WHERE operation_id = 'op_real'").fetchone()
        conn.execute("INSERT INTO signer_approval_requests (operation_id, intent_digest, intent_json, created_at,"
                     " tx_b64, message_fingerprint) VALUES ('op_other', ?, ?, 0, ?, ?)", tuple(row))
        conn.commit()
    with pytest.raises(tool.IntentMismatch):
        tool.approve("op_other", Ed25519PrivateKey.generate(), network=NET)
    assert _approvals("op_other") == []


def test_network_mismatch_is_refused():
    tool, op = _tool(), "op_net"
    _file_honest(op, _sol_tx(), network="solana-mainnet")
    with pytest.raises(tool.IntentMismatch, match="network"):
        tool.approve(op, Ed25519PrivateKey.generate(), network=NET)
    assert _approvals(op) == []


# ── CLI ─────────────────────────────────────────────────────────────────────


def test_cli_shows_the_decoded_transaction_and_refuses_tampering(tmp_path, capsys):
    tool, op = _tool(), "op_cli"
    _file_honest(op, _sol_tx(lamports=31_337))
    key_file = tmp_path / "op.key"
    seed = Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                                      serialization.NoEncryption())
    key_file.write_text(base64.b64encode(seed).decode())
    assert tool.main(["--operation-id", op, "--operator-key", str(key_file), "--network", NET, "--yes"]) == 0
    out = capsys.readouterr().out
    assert "decoded from its real bytes" in out and "amount: 31337" in out and "fingerprint" in out

    _file_honest("op_cli2", _sol_tx())
    _set_row("op_cli2", message_fingerprint="0" * 64)
    assert tool.main(["--operation-id", "op_cli2", "--operator-key", str(key_file), "--network", NET, "--yes"]) == 3
    assert "REFUSED" in capsys.readouterr().out
    assert _approvals("op_cli2") == []
