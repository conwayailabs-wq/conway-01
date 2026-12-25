"""Operator approval tool (Block 2) — run by an OPERATOR, never by the agent.

  python scripts/approve_operation.py --list
  python scripts/approve_operation.py --operation-id OP --operator-key PATH --network NET [--ttl 600] [--yes]

What the operator sees is DERIVED FROM THE REAL TRANSACTION, never from the
agent's description: the request carries the exact unsigned transaction bytes,
this tool decodes them itself (its own decoder, independent of the agent and of
the signer) and shows fee payer, signers, blockhash and every instruction with
its program, accounts, mint and amount. The agent's `intent_json` and stored
digests are only cross-checked; any disagreement refuses the approval.

The approval is signed over BOTH the intent digest and the SHA-256 of the exact
message bytes. The signer recomputes both from the bytes it is asked to sign,
so the approval is valid for that one message only.

Fail closed: no transaction bytes, undecodable bytes, address lookup tables
(accounts cannot be verified offline), or any program / instruction this tool
cannot interpret safely -> REFUSED, nothing signed.

The key file is read in-process only and is NEVER printed; the stored approval
contains the operator PUBLIC key, the expiry and the signature (all public).
Key file formats: base64 of a 32-byte Ed25519 seed (or 64-byte seed||pub), or PEM.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

APPROVAL_PAYLOAD_VERSION = 2


def approval_message(digest: str, message_fingerprint: str, operation_id: str, expires_at: int) -> bytes:
    # MUST stay byte-identical to the signer's approval_payload() (v2).
    return json.dumps({"v": APPROVAL_PAYLOAD_VERSION, "intent_digest": digest,
                       "message_fingerprint": message_fingerprint, "operation_id": operation_id,
                       "expires_at": int(expires_at)},
                      sort_keys=True, separators=(",", ":")).encode("utf-8")


class IntentMismatch(SystemExit):
    """The request cannot prove that what the operator sees is what gets signed."""


# ── Independent transaction decoder ─────────────────────────────────────────
# Deliberately implemented HERE, independently of the agent (security/remote_signer.py)
# and of the signer's policy module: the parties must agree byte for byte
# (tests/test_approve_operation_binding.py), but none of them runs code the
# agent could change on the others' behalf. Only what can be shown completely
# is accepted; everything else is refused.

SYSTEM_PROGRAM = "11111111111111111111111111111111"
TOKEN_PROGRAMS = ("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
COMPUTE_BUDGET_PROGRAM = "ComputeBudget111111111111111111111111111111"
MEMO_PROGRAM = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"


def _decode_instruction(program: str, accounts: list, data: bytes) -> dict:
    if program == SYSTEM_PROGRAM:
        if len(data) == 12 and struct.unpack_from("<I", data, 0)[0] == 2 and len(accounts) >= 2:
            return {"program": program, "kind": "system.transfer", "from": accounts[0], "to": accounts[1],
                    "asset": "SOL", "amount": struct.unpack_from("<Q", data, 4)[0]}
        raise ValueError("unsupported System instruction")
    if program in TOKEN_PROGRAMS:
        if len(data) == 10 and data[0] == 12 and len(accounts) >= 4:   # transferChecked
            return {"program": program, "kind": "token.transfer_checked", "from": accounts[0], "mint": accounts[1],
                    "to": accounts[2], "owner": accounts[3], "asset": accounts[1],
                    "amount": struct.unpack_from("<Q", data, 1)[0], "decimals": data[9]}
        raise ValueError("unsupported token instruction (only transferChecked proves the mint)")
    if program == ATA_PROGRAM:
        if (not data or data[0] in (0, 1)) and len(accounts) >= 4:
            return {"program": program, "kind": "ata.create_idempotent" if data[:1] == b"\x01" else "ata.create",
                    "payer": accounts[0], "account": accounts[1], "owner": accounts[2], "mint": accounts[3]}
        raise ValueError("unsupported associated-token instruction")
    if program == COMPUTE_BUDGET_PROGRAM:
        if len(data) == 5 and data[0] == 2:
            return {"program": program, "kind": "compute_budget.2",
                    "compute_unit_limit": struct.unpack_from("<I", data, 1)[0]}
        if len(data) == 9 and data[0] == 3:
            return {"program": program, "kind": "compute_budget.3",
                    "micro_lamports_per_cu": struct.unpack_from("<Q", data, 1)[0]}
        raise ValueError("unsupported compute-budget instruction")
    if program == MEMO_PROGRAM:
        if 1 <= len(data) <= 566:
            return {"program": program, "kind": "spl_memo", "memo": data.decode("utf-8")}
        raise ValueError("unsupported memo instruction")
    raise ValueError(f"program {program} cannot be interpreted safely")


def decode_transaction(tx_bytes: bytes) -> dict:
    """Everything the operator approves, from the real bytes. Raises ValueError."""
    from solders.message import MessageV0
    from solders.transaction import VersionedTransaction

    try:
        msg = VersionedTransaction.from_bytes(tx_bytes).message
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"transaction bytes cannot be decoded ({exc})") from None
    v0 = isinstance(msg, MessageV0)
    if v0 and len(msg.address_table_lookups) > 0:
        raise ValueError("the transaction uses address lookup tables: its accounts cannot be "
                         "verified offline, so the summary would be incomplete")
    keys = [str(k) for k in msg.account_keys]
    if not keys:
        raise ValueError("transaction has no accounts")
    instructions = []
    for ix in msg.instructions:
        idx = list(bytes(ix.accounts))
        if ix.program_id_index >= len(keys) or any(i >= len(keys) for i in idx):
            raise ValueError("instruction references an account outside the message")
        instructions.append(_decode_instruction(keys[ix.program_id_index], [keys[i] for i in idx], bytes(ix.data)))
    if not instructions:
        raise ValueError("transaction has no instructions")
    raw = (b"\x80" + bytes(msg)) if v0 else bytes(msg)
    signers = keys[:msg.header.num_required_signatures]
    return {"version": "v0" if v0 else "legacy", "fee_payer": keys[0],
            "required_signers": signers,
            "recent_blockhash": str(msg.recent_blockhash), "instructions": instructions,
            "fee": fee_summary(instructions, len(signers)),
            "message_fingerprint": hashlib.sha256(raw).hexdigest()}


LAMPORTS_PER_SIGNATURE = 5_000
MAX_COMPUTE_UNIT_LIMIT = 1_400_000


def fee_summary(instructions: list, signatures: int) -> dict:
    """Maximum fee the fee payer is charged, computed independently of the signer:
    base = 5000 x signatures; priority = ceil(price_micro_lamports x cu_limit / 1e6),
    with the 1.4M runtime ceiling assumed when no compute-unit limit is set.
    Raises ValueError when it cannot be bounded (duplicates, out-of-range limit)."""
    kinds = [ix["kind"] for ix in instructions if ix["kind"].startswith("compute_budget.")]
    if len(kinds) != len(set(kinds)):
        raise ValueError("duplicate compute-budget instructions: the fee cannot be bounded")
    if signatures < 1:
        raise ValueError("transaction has no required signatures")
    limit = next((ix["compute_unit_limit"] for ix in instructions if ix["kind"] == "compute_budget.2"), None)
    price = next((ix["micro_lamports_per_cu"] for ix in instructions if ix["kind"] == "compute_budget.3"), 0)
    if limit is not None and limit > MAX_COMPUTE_UNIT_LIMIT:
        raise ValueError(f"compute-unit limit {limit} is above the runtime maximum {MAX_COMPUTE_UNIT_LIMIT}")
    eff = MAX_COMPUTE_UNIT_LIMIT if limit is None else limit
    priority = -(-(price * eff) // 1_000_000)
    base = LAMPORTS_PER_SIGNATURE * signatures
    return {"signatures": signatures, "base_fee_lamports": base,
            "compute_unit_limit": eff, "compute_unit_limit_source": "explicit" if limit is not None else "assumed_max",
            "micro_lamports_per_cu": price, "priority_fee_lamports": priority,
            "total_fee_lamports": base + priority}


def intent_from_transaction(decoded: dict, operation_id: str, operation_type: str, network: str) -> dict:
    """The operation's effect, in the canonical form the signer hashes."""
    amounts: dict = {}
    for ix in decoded["instructions"]:
        if "amount" in ix:
            amounts[ix["asset"]] = amounts.get(ix["asset"], 0) + int(ix["amount"])
    return {"operation_id": operation_id, "operation_type": operation_type, "network": network,
            "signer": decoded["fee_payer"],
            "programs": sorted({ix["program"] for ix in decoded["instructions"]}),
            "destinations": sorted({ix["to"] for ix in decoded["instructions"] if ix.get("to")}),
            "mints": sorted({ix["mint"] for ix in decoded["instructions"]
                             if ix["kind"] == "token.transfer_checked"}),
            "amounts": {k: amounts[k] for k in sorted(amounts)}}


def intent_digest(canon: dict) -> str:
    return hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _same_intent(claimed, canon: dict) -> bool:
    """The agent's description must equal what the real transaction does."""
    if not isinstance(claimed, dict):
        return False
    try:
        normalized = {"operation_id": claimed["operation_id"], "operation_type": claimed["operation_type"],
                      "network": claimed["network"], "signer": claimed["signer"],
                      "programs": sorted(set(claimed["programs"])),
                      "destinations": sorted(set(claimed["destinations"])),
                      "mints": sorted(set(claimed["mints"])),
                      "amounts": {k: int(v) for k, v in sorted(claimed["amounts"].items())}}
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    return normalized == canon


# ── Request verification ────────────────────────────────────────────────────


def load_verified_request(operation_id: str, network: str) -> tuple:
    """Read the request ONCE, decode its real transaction and prove consistency.

    Returns (decoded_transaction, canonical_intent, intent_digest). Every
    agent-written field (intent_json, intent_digest, message_fingerprint) is
    only cross-checked against what the bytes prove; nothing shown or signed
    comes from them."""
    import hmac

    from database import get_db
    from finance.signing import ensure_schema

    if not network:
        raise IntentMismatch("REFUSED: --network is required (the transaction bytes do not carry it)")
    ensure_schema()
    with get_db() as conn:
        row = conn.execute("SELECT intent_digest, intent_json, tx_b64, message_fingerprint "
                           "FROM signer_approval_requests WHERE operation_id = ?", (operation_id,)).fetchone()
    if not row:
        raise SystemExit(f"no pending approval request for {operation_id}")
    stored_digest, intent_json, tx_b64, stored_fp = row
    if not tx_b64:
        raise IntentMismatch(f"REFUSED: request {operation_id} carries no transaction bytes; "
                             "an agent description alone is never approvable; nothing signed")
    try:
        decoded = decode_transaction(base64.b64decode(tx_b64, validate=True))
        claimed = json.loads(intent_json)
    except ValueError as exc:   # includes binascii / JSON decode errors
        raise IntentMismatch(f"REFUSED: request {operation_id}: {exc}; nothing signed")
    if not isinstance(claimed, dict) or not isinstance(claimed.get("operation_type"), str) \
            or not claimed.get("operation_type"):
        raise IntentMismatch(f"REFUSED: request {operation_id} has no operation type; nothing signed")
    if claimed.get("network") != network:
        raise IntentMismatch(f"REFUSED: request {operation_id} is for network {claimed.get('network')!r}, "
                             f"not {network!r}; nothing signed")
    canon = intent_from_transaction(decoded, operation_id, claimed["operation_type"], network)
    if not _same_intent(claimed, canon):
        raise IntentMismatch(f"REFUSED: the agent's description of {operation_id} does not match its real "
                             "transaction; nothing signed")
    digest = intent_digest(canon)
    if not isinstance(stored_digest, str) or not hmac.compare_digest(stored_digest, digest):
        raise IntentMismatch(f"REFUSED: the stored intent digest of {operation_id} does not match its real "
                             "transaction (possible tampering with the agent DB); nothing signed")
    if not isinstance(stored_fp, str) or not hmac.compare_digest(stored_fp, decoded["message_fingerprint"]):
        raise IntentMismatch(f"REFUSED: the stored message fingerprint of {operation_id} does not match its "
                             "real transaction; nothing signed")
    return decoded, canon, digest


def render(decoded: dict, canon: dict, digest: str) -> str:
    lines = [f"OPERATION      {canon['operation_id']}  (type {canon['operation_type']})",
             f"NETWORK        {canon['network']}  (asserted by you with --network)",
             f"MESSAGE        {decoded['version']}  fingerprint {decoded['message_fingerprint']}",
             f"FEE PAYER      {decoded['fee_payer']}",
             f"SIGNERS        {', '.join(decoded['required_signers'])}",
             f"BLOCKHASH      {decoded['recent_blockhash']}"]
    fee = decoded.get("fee")
    if fee:
        total = fee["total_fee_lamports"]
        lines += [f"MAX FEE        {total} lamports = {total / 1_000_000_000:.9f} SOL  (paid by the fee payer)",
                  f"  base         {fee['base_fee_lamports']} lamports ({fee['signatures']} signature(s) x 5000)",
                  f"  priority     {fee['priority_fee_lamports']} lamports = ceil({fee['micro_lamports_per_cu']} "
                  f"micro-lamports/CU x {fee['compute_unit_limit']} CU ({fee['compute_unit_limit_source']}) / 1e6)"]
    lines.append("INSTRUCTIONS (decoded from the transaction bytes):")
    for i, ix in enumerate(decoded["instructions"], 1):
        lines.append(f"  {i}. {ix['kind']}  program {ix['program']}")
        for k, v in ix.items():
            if k not in ("program", "kind"):
                lines.append(f"       {k}: {v}")
    lines.append(f"INTENT DIGEST  {digest}")
    return "\n".join(lines)


def load_operator_key(path: str):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    raw = Path(path).read_bytes()
    if b"BEGIN" in raw:
        return serialization.load_pem_private_key(raw, password=None)
    data = base64.b64decode(raw.strip())
    if len(data) not in (32, 64):
        raise SystemExit("operator key must be a 32-byte seed (or 64 bytes seed||pub), base64; or PEM")
    return Ed25519PrivateKey.from_private_bytes(data[:32])


def public_b64(key) -> str:
    from cryptography.hazmat.primitives import serialization

    return base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,
                                                          serialization.PublicFormat.Raw)).decode()


def export_intent(operation_id: str, network: str) -> dict:
    from scripts.offline_multisig import export_intent as _exp
    return _exp(operation_id, network)


def sign_offline(intent_pkg: dict, key, ttl: int = 600, *, expected_network: str = None) -> dict:
    from scripts.offline_multisig import sign_offline as _sgn
    return _sgn(intent_pkg, key, ttl, expected_network=expected_network)


def import_approval(approval_pkg: dict, *, policy_cfg=None) -> dict:
    from scripts.offline_multisig import import_approval as _imp
    return _imp(approval_pkg, policy_cfg=policy_cfg)


def approve(operation_id: str, key, ttl: int = 600, *, network: str,
            expected_fingerprint: str = None) -> dict:
    """Sign (intent digest + exact message fingerprint) RECOMPUTED from the real
    transaction. `expected_fingerprint` (the message the operator was shown)
    must still be the one in the request at signing time."""
    import hmac

    from finance.signing import store_approval

    decoded, _canon, digest = load_verified_request(operation_id, network)
    fp = decoded["message_fingerprint"]
    if expected_fingerprint is not None and not hmac.compare_digest(expected_fingerprint, fp):
        raise IntentMismatch(f"REFUSED: request {operation_id} changed after it was shown; nothing signed")
    exp = int(time.time()) + int(ttl)
    sig = base64.b64encode(key.sign(approval_message(digest, fp, operation_id, exp))).decode()
    pub = public_b64(key)
    store_approval(operation_id, pub, exp, sig)
    return {"operation_id": operation_id, "operator_pubkey": pub, "expires_at": exp,
            "intent_digest": digest, "message_fingerprint": fp}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--operation-id")
    ap.add_argument("--operator-key")
    ap.add_argument("--network", help="the network you expect this operation to run on (required to approve)")
    ap.add_argument("--ttl", type=int, default=600)
    ap.add_argument("--yes", action="store_true", help="skip the interactive confirmation")
    ap.add_argument("--export-intent", help="file path to save exported intent package")
    ap.add_argument("--intent-file", help="file path of exported intent package for offline signing")
    ap.add_argument("--sign-offline", help="file path to save offline approval package")
    ap.add_argument("--import-approval", help="file path of approval package to verify and store")
    a = ap.parse_args(argv)
    from database import get_db
    from finance.signing import ensure_schema

    ensure_schema()
    if a.export_intent:
        if not (a.operation_id and a.network):
            ap.error("--operation-id and --network are required for --export-intent")
        pkg = export_intent(a.operation_id, a.network)
        Path(a.export_intent).write_text(json.dumps(pkg, indent=2), encoding="utf-8")
        print(f"exported intent package for {a.operation_id} to {a.export_intent}")
        return 0
    if a.sign_offline:
        if not (a.intent_file and a.operator_key):
            ap.error("--intent-file and --operator-key are required for --sign-offline")
        intent_pkg = json.loads(Path(a.intent_file).read_text(encoding="utf-8"))
        try:
            decoded = decode_transaction(base64.b64decode(intent_pkg["tx_b64"], validate=True))
            canon = intent_from_transaction(decoded, intent_pkg["operation_id"], intent_pkg["operation_type"], intent_pkg["network"])
            digest = intent_digest(canon)
        except Exception as exc:
            print(f"invalid intent file: {exc}")
            return 2
        print("TRANSACTION TO APPROVE (decoded from its real bytes):\n" + render(decoded, canon, digest))
        if not a.yes and input("Approve exactly this transaction? type YES: ").strip() != "YES":
            print("not approved")
            return 1
        out = sign_offline(intent_pkg, load_operator_key(a.operator_key), a.ttl, expected_network=a.network)
        Path(a.sign_offline).write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(f"offline approval signed by {out['operator_pubkey']} saved to {a.sign_offline}")
        return 0
    if a.import_approval:
        import os
        from security.signer_policy import PolicyUnavailable, load_policy_config
        policy_path = os.getenv('SIGNER_POLICY_FILE')
        policy_sha256 = os.getenv('SIGNER_POLICY_SHA256')
        try:
            policy_cfg = load_policy_config(policy_path, policy_sha256)
        except PolicyUnavailable as exc:
            print(f'REFUSED: cannot load authoritative signer policy: {exc}')
            return 2
        app_pkg = json.loads(Path(a.import_approval).read_text(encoding='utf-8'))
        try:
            res = import_approval(app_pkg, policy_cfg=policy_cfg)
        except IntentMismatch as exc:
            print(exc)
            return 3
        except SystemExit as exc:
            print(exc)
            return 2
        print(f"approval imported successfully: {res['operator_pubkey']} for {res['operation_id']} (expires {res['expires_at']})")
        return 0
    if a.list:
        with get_db() as conn:
            for op, st, has_tx in conn.execute("SELECT operation_id, status, tx_b64 IS NOT NULL "
                                               "FROM signer_approval_requests ORDER BY created_at").fetchall():
                print(f"{op}  [{st}]  {'transaction attached' if has_tx else 'NO TRANSACTION (not approvable)'}")
        return 0
    if not (a.operation_id and a.operator_key and a.network):
        ap.error("--operation-id, --operator-key and --network are required")
    try:
        decoded, canon, digest = load_verified_request(a.operation_id, a.network)
    except IntentMismatch as exc:
        print(exc)
        return 3
    except SystemExit as exc:
        print(exc)
        return 2
    print("TRANSACTION TO APPROVE (decoded from its real bytes):\n" + render(decoded, canon, digest))
    if not a.yes and input("Approve exactly this transaction? type YES: ").strip() != "YES":
        print("not approved")
        return 1
    try:
        out = approve(a.operation_id, load_operator_key(a.operator_key), a.ttl, network=a.network,
                      expected_fingerprint=decoded["message_fingerprint"])
    except IntentMismatch as exc:
        print(exc)
        return 3
    print(f"approved by {out['operator_pubkey']} until {out['expires_at']} "
          f"(message {out['message_fingerprint']}, intent {out['intent_digest']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
