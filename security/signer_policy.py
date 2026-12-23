"""Signer-side independent policy — CONTROL PLANE (signer hardening).

Imported ONLY by the REMOTE SIGNER process (scripts/remote_signer_server.py), never
by the agent runtime. It is the independent barrier between "a request with a
valid bearer token" and "the wallet key signs". Everything is FAIL-CLOSED:

  * policy comes from a signer-owned JSON file (SIGNER_POLICY_FILE) that must be
    OUTSIDE the agent repo and outside any .secrets dir (the agent, its DB, its
    API and LLM self-coding can never write it); optional SHA-256 pin; strict
    schema; `signing_enabled` defaults to false;
  * persistent replay protection + rolling-window cumulative limits in a
    signer-owned SQLite file (SIGNER_REPLAY_DB), same location rules;
  * missing/invalid policy or replay storage, decode errors, unknown programs or
    instructions, unresolvable lookup-table accounts, authority-changing
    instructions, missing/insufficient approvals, over-limit amounts -> DENY.

Nothing here performs RPC, broadcast, Jupiter calls, or reads secrets. No limit
VALUES are defined here: the operator writes them in the policy file
(template: security/signer_policy.example.json, which cannot be loaded in place).
Solana only (legacy + versioned/V0 transactions).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

# ── Program IDs (public constants) ────────────────────────────────────────────
SYSTEM_PROGRAM = "11111111111111111111111111111111"
SPL_TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
ASSOCIATED_TOKEN_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
COMPUTE_BUDGET_PROGRAM = "ComputeBudget111111111111111111111111111111"
BPF_UPGRADEABLE_LOADER = "BPFLoaderUpgradeab1e11111111111111111111111"
TOKEN_PROGRAMS = frozenset({SPL_TOKEN_PROGRAM, TOKEN_2022_PROGRAM})

# System program instruction indexes (u32 LE)
_SYSTEM_IX = {0: "system.create_account", 1: "system.assign", 2: "system.transfer",
              3: "system.create_account_with_seed", 4: "system.advance_nonce",
              5: "system.withdraw_nonce", 6: "system.initialize_nonce",
              7: "system.authorize_nonce", 8: "system.allocate",
              9: "system.allocate_with_seed", 10: "system.assign_with_seed",
              11: "system.transfer_with_seed", 12: "system.upgrade_nonce"}
# SPL Token / Token-2022 instruction tags (u8)
_TOKEN_IX = {0: "token.initialize_mint", 1: "token.initialize_account", 3: "token.transfer",
             4: "token.approve", 5: "token.revoke", 6: "token.set_authority", 7: "token.mint_to",
             8: "token.burn", 9: "token.close_account", 10: "token.freeze_account",
             11: "token.thaw_account", 12: "token.transfer_checked", 13: "token.approve_checked",
             14: "token.mint_to_checked", 15: "token.burn_checked", 17: "token.sync_native"}

# Always rejected, regardless of configuration (authority / delegation / custody changes).
HARD_DENY_INSTRUCTIONS: FrozenSet[str] = frozenset({
    "system.assign", "system.assign_with_seed", "system.authorize_nonce",
    "system.withdraw_nonce", "system.upgrade_nonce",
    "token.approve", "token.approve_checked", "token.set_authority",
    "token.close_account", "token.initialize_mint", "token.mint_to", "token.mint_to_checked",
    "token.freeze_account", "token.thaw_account",
    "bpf_loader.any",
})

# Instructions that move value in a way this decoder does NOT meter (lamports
# funded into a new account, seed-derived transfers, token burns). They can
# never be proven to respect max_amount_per_tx / window caps -> always DENY.
UNMETERED_VALUE_INSTRUCTIONS: FrozenSet[str] = frozenset({
    "system.create_account", "system.create_account_with_seed", "system.transfer_with_seed",
    "token.burn", "token.burn_checked",
})

# Instructions whose amount the policy meters. The instruction data must have
# EXACTLY this length; anything else is malformed and the amount is unknown.
_METERED_DATA_LEN: Mapping[str, int] = {
    "system.transfer": 12,         # u32 tag + u64 lamports
    "token.transfer": 9,           # u8 tag + u64 amount
    "token.transfer_checked": 10,  # u8 tag + u64 amount + u8 decimals
}
METERED_INSTRUCTIONS: FrozenSet[str] = frozenset(_METERED_DATA_LEN)

U64_MAX = 2**64 - 1

# ── Transaction fees (H-2) ───────────────────────────────────────────────────
#: Base fee the runtime charges per required signature.
LAMPORTS_PER_SIGNATURE = 5_000
#: Runtime ceiling of a transaction's compute-unit limit; it is also the value
#: assumed when no SetComputeUnitLimit is present (the conservative maximum).
MAX_COMPUTE_UNIT_LIMIT = 1_400_000
MICRO_LAMPORTS_PER_LAMPORT = 1_000_000
#: Rent-exempt minimum of a 165-byte SPL token account (A-1): (165 + 128) x
#: 3480 lamports/byte-year x 2 years. Kept as a conservative UPPER bound: mainnet
#: getMinimumBalanceForRentExemption(165) returned 1_488_440 on 2026-10-12, so
#: this over-counts (fail-closed). Token-2022 accounts with extensions cost more.
TOKEN_ACCOUNT_RENT_LAMPORTS = 2_039_280
#: Compute Budget instructions the signer can price (tag -> exact data length).
_COMPUTE_BUDGET_LAYOUT = {2: 5, 3: 9}   # 2 SetComputeUnitLimit(u32), 3 SetComputeUnitPrice(u64)
#: Precompiles charge an extra fee per signature they verify: not priced -> deny.
PRECOMPILE_PROGRAMS = frozenset({
    "Ed25519SigVerify111111111111111111111111111",
    "KeccakSecp256k11111111111111111111111111111",
    "Secp256r1SigVerify1111111111111111111111111",
})

#: The signer never accepts fewer than this many independent operator approvals.
MIN_APPROVAL_THRESHOLD = 2


class PolicyUnavailable(RuntimeError):
    """The signer policy could not be loaded -> the request must be rejected."""


class ReplayStoreUnavailable(RuntimeError):
    """Replay storage is missing/broken -> the request must be rejected."""


# ── Transaction inspection ───────────────────────────────────────────────────


@dataclass(frozen=True)
class InstructionView:
    program_id: str
    kind: str                      # e.g. "system.transfer", "token.transfer_checked", "unknown"
    accounts: Tuple[str, ...]      # resolved account keys ("<ALT:index>" when unresolvable)
    amount: Optional[int] = None   # lamports or token base units, when the kind carries one
    mint: Optional[str] = None
    source: Optional[str] = None
    destination: Optional[str] = None
    authority: Optional[str] = None
    data: bytes = b""              # raw instruction data (fee analysis reads Compute Budget)


@dataclass(frozen=True)
class TxInspection:
    version: str                           # "legacy" | "v0"
    message_bytes: bytes                   # exact bytes the wallet signs (V0 includes 0x80 prefix)
    fingerprint: str                       # SHA-256 hex of message_bytes
    fee_payer: str
    required_signers: Tuple[str, ...]
    uses_address_lookup_tables: bool
    lookup_table_keys: Tuple[str, ...]
    instructions: Tuple[InstructionView, ...]
    unresolved_accounts: bool


def _u64(data: bytes, offset: int) -> Optional[int]:
    return struct.unpack_from("<Q", data, offset)[0] if len(data) >= offset + 8 else None


def _classify(program_id: str, data: bytes, accounts: Tuple[str, ...]) -> InstructionView:
    view = _classify_raw(program_id, data, accounts)
    expected = _METERED_DATA_LEN.get(view.kind)
    if expected is not None and len(data) != expected:
        # Truncated / padded data: the amount the program would really use is
        # not provable from these bytes -> amount unknown (the policy denies).
        return InstructionView(view.program_id, view.kind, view.accounts, amount=None, mint=view.mint,
                               source=view.source, destination=view.destination, authority=view.authority,
                               data=bytes(data))
    return replace(view, data=bytes(data))


def _classify_raw(program_id: str, data: bytes, accounts: Tuple[str, ...]) -> InstructionView:
    if program_id == SYSTEM_PROGRAM and len(data) >= 4:
        kind = _SYSTEM_IX.get(struct.unpack_from("<I", data, 0)[0], "system.unknown")
        if kind == "system.transfer":
            return InstructionView(program_id, kind, accounts, amount=_u64(data, 4),
                                   source=accounts[0] if accounts else None,
                                   destination=accounts[1] if len(accounts) > 1 else None)
        return InstructionView(program_id, kind, accounts)
    if program_id in TOKEN_PROGRAMS and data:
        kind = _TOKEN_IX.get(data[0], "token.unknown")
        if kind == "token.transfer":  # [source, destination, owner]
            return InstructionView(program_id, kind, accounts, amount=_u64(data, 1),
                                   source=accounts[0] if accounts else None,
                                   destination=accounts[1] if len(accounts) > 1 else None,
                                   authority=accounts[2] if len(accounts) > 2 else None)
        if kind == "token.transfer_checked":  # [source, mint, destination, owner]
            return InstructionView(program_id, kind, accounts, amount=_u64(data, 1),
                                   source=accounts[0] if accounts else None,
                                   mint=accounts[1] if len(accounts) > 1 else None,
                                   destination=accounts[2] if len(accounts) > 2 else None,
                                   authority=accounts[3] if len(accounts) > 3 else None)
        return InstructionView(program_id, kind, accounts)
    if program_id == COMPUTE_BUDGET_PROGRAM and data:
        return InstructionView(program_id, f"compute_budget.{data[0]}", accounts)
    if program_id == ASSOCIATED_TOKEN_PROGRAM:
        kind = "ata.create" if not data or data[0] == 0 else ("ata.create_idempotent" if data[0] == 1 else "ata.unknown")
        return InstructionView(program_id, kind, accounts)
    if program_id == BPF_UPGRADEABLE_LOADER:
        return InstructionView(program_id, "bpf_loader.any", accounts)
    return InstructionView(program_id, "unknown", accounts)


def inspect_transaction(tx_bytes: bytes) -> TxInspection:
    """Decode a serialized Solana transaction (legacy or V0). Raises on malformed input.

    Accounts that come from address lookup tables cannot be resolved without
    on-chain data; they are reported as "<ALT:n>" and `unresolved_accounts=True`.
    """
    from solders.message import MessageV0
    from solders.transaction import VersionedTransaction

    tx = VersionedTransaction.from_bytes(tx_bytes)
    msg = tx.message
    is_v0 = isinstance(msg, MessageV0)
    message_bytes = b"\x80" + bytes(msg) if is_v0 else (
        msg.to_bytes_versioned() if hasattr(msg, "to_bytes_versioned") else bytes(msg)
    )
    static_keys = [str(k) for k in msg.account_keys]
    lookups = list(getattr(msg, "address_table_lookups", []) or []) if is_v0 else []
    n_alt = sum(len(l.writable_indexes) + len(l.readonly_indexes) for l in lookups)
    all_keys = static_keys + [f"<ALT:{i}>" for i in range(n_alt)]

    views: List[InstructionView] = []
    unresolved = False
    for ci in msg.instructions:
        pid_idx = ci.program_id_index
        program_id = all_keys[pid_idx] if pid_idx < len(all_keys) else f"<BAD:{pid_idx}>"
        accts = tuple(all_keys[i] if i < len(all_keys) else f"<BAD:{i}>" for i in bytes(ci.accounts))
        if program_id.startswith("<") or any(a.startswith("<") for a in accts):
            unresolved = True
        views.append(_classify(program_id, bytes(ci.data), accts))

    n_req = int(msg.header.num_required_signatures)
    return TxInspection(
        version="v0" if is_v0 else "legacy",
        message_bytes=message_bytes,
        fingerprint=hashlib.sha256(message_bytes).hexdigest(),
        fee_payer=static_keys[0] if static_keys else "",
        required_signers=tuple(static_keys[:n_req]),
        uses_address_lookup_tables=bool(lookups),
        lookup_table_keys=tuple(str(l.account_key) for l in lookups),
        instructions=tuple(views),
        unresolved_accounts=unresolved,
    )


# ── Policy configuration (EMPTY by default = deny everything) ────────────────


@dataclass(frozen=True)
class SignerPolicyConfig:
    """Signer-owned policy. No values are defined in code; the operator supplies
    them in a signer-owned file (next phase). Empty sets = nothing allowed."""

    signer_pubkey: str = ""
    # Master switch owned by the operator in the signer's policy file. Default OFF.
    signing_enabled: bool = False
    # The only network this signer serves (e.g. "solana-mainnet"). Empty => DENY.
    network: str = ""
    allowed_programs: FrozenSet[str] = frozenset()
    allowed_instruction_kinds: FrozenSet[str] = frozenset()
    allowed_recipients: FrozenSet[str] = frozenset()
    allowed_source_accounts: FrozenSet[str] = frozenset()
    allowed_mints: FrozenSet[str] = frozenset()
    allowed_operation_types: FrozenSet[str] = frozenset()
    # per asset: "SOL" (lamports) or a mint address (base units). Missing asset => deny.
    max_amount_per_tx: Mapping[str, int] = field(default_factory=dict)
    # cumulative caps per asset over a rolling window (enforced by the replay store)
    max_amount_per_window: Mapping[str, int] = field(default_factory=dict)
    window_seconds: int = 0
    allow_address_lookup_tables: bool = False
    allowed_lookup_tables: FrozenSet[str] = frozenset()
    # independent multisig (verified by the signer, not the agent)
    approval_threshold: int = 0            # 0 = no approval set configured -> DENY
    operator_pubkeys_b64: FrozenSet[str] = frozenset()
    approval_max_ttl_seconds: int = 0      # 0 = approvals never valid -> DENY
    # hybrid post-quantum multisig (optional backward-compatible NIST FIPS 204 ML-DSA-65 co-signatures)
    require_pq_approvals: bool = False
    operator_pq_pubkeys_hex: Mapping[str, str] = field(default_factory=dict)
    # transaction fee bounds (H-2). The total fee also counts against the SOL
    # caps whenever the signer pays it. Defaults: no priority fee at all.
    max_compute_unit_limit: int = MAX_COMPUTE_UNIT_LIMIT
    max_compute_unit_price_micro_lamports: int = 0
    max_fee_lamports_per_tx: int = 0       # 0 = no separate fee cap (SOL caps still apply)


@dataclass(frozen=True)
class SignRequestMeta:
    """Operation metadata sent by the client. `operation_id` is the replay /
    idempotency identity. Every other field is a CLAIM about the transaction:
    it is never trusted, only compared with the signer's own decoding
    (verify_claims). Missing or mismatching claims => DENY."""

    operation_id: str
    operation_type: str
    approvals: Tuple[Mapping[str, Any], ...] = ()
    network: str = ""
    source: str = ""
    programs: Tuple[str, ...] = ()
    destinations: Tuple[str, ...] = ()
    mints: Tuple[str, ...] = ()
    amounts: Mapping[str, int] = field(default_factory=dict)
    fingerprint: str = ""
    expires_at: int = 0          # operation expiry (unix seconds); past or too far => DENY


#: An operation request may not claim validity further than this into the future.
MAX_OPERATION_TTL_SECONDS = 900


class MetadataError(ValueError):
    """Operation metadata is missing or malformed -> the request is rejected."""


REQUIRED_META_KEYS: Tuple[str, ...] = (
    "operation_id", "operation_type", "network", "source", "programs",
    "destinations", "mints", "amounts", "fingerprint", "expires_at",
)


def parse_request_meta(raw: Any) -> SignRequestMeta:
    """Strict parse of the client envelope. Raises MetadataError (never guesses)."""
    if not isinstance(raw, dict):
        raise MetadataError("missing operation metadata")
    missing = [k for k in REQUIRED_META_KEYS if k not in raw]
    if missing:
        raise MetadataError(f"missing operation metadata: {','.join(missing)}")
    for k in ("operation_id", "operation_type", "network", "source", "fingerprint"):
        if not isinstance(raw[k], str) or not raw[k].strip():
            raise MetadataError(f"metadata field {k} must be a non-empty string")
    for k in ("programs", "destinations", "mints"):
        if not isinstance(raw[k], list) or not all(isinstance(x, str) and x for x in raw[k]):
            raise MetadataError(f"metadata field {k} must be a list of strings")
    amounts = raw["amounts"]
    if not isinstance(amounts, dict) or not all(
        isinstance(a, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 0
        for a, v in amounts.items()
    ):
        raise MetadataError("metadata field amounts must map str -> non-negative int")
    approvals = raw.get("approvals") or []
    if not isinstance(approvals, list) or not all(isinstance(a, dict) for a in approvals):
        raise MetadataError("metadata field approvals must be a list of objects")
    exp = raw["expires_at"]
    if isinstance(exp, bool) or not isinstance(exp, int) or exp <= 0:
        raise MetadataError("metadata field expires_at must be a positive integer (unix seconds)")
    return SignRequestMeta(
        operation_id=raw["operation_id"], operation_type=raw["operation_type"],
        approvals=tuple(approvals), network=raw["network"], source=raw["source"],
        programs=tuple(raw["programs"]), destinations=tuple(raw["destinations"]),
        mints=tuple(raw["mints"]), amounts=dict(amounts), fingerprint=raw["fingerprint"].lower(),
        expires_at=exp,
    )


def intent_digest(inspection: "TxInspection", operation_id: str, operation_type: str, network: str) -> str:
    """What operators approve: the operation's EFFECT, computed from the
    DECODED transaction (never from client claims). It excludes the recent
    blockhash, so an approved operation can be rebuilt with a fresh blockhash
    without new approvals, while any change of program, destination, mint or
    amount invalidates them. The client computes the same digest independently."""
    canon = {
        "operation_id": operation_id,
        "operation_type": operation_type,
        "network": network,
        "signer": inspection.fee_payer,
        "programs": sorted({ix.program_id for ix in inspection.instructions}),
        "destinations": sorted({ix.destination for ix in inspection.instructions if ix.destination}),
        "mints": sorted({ix.mint for ix in inspection.instructions if ix.mint}),
        "amounts": {k: int(v) for k, v in sorted(amounts_by_asset(inspection).items())},
    }
    return hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def verify_claims(inspection: "TxInspection", meta: SignRequestMeta, cfg: "SignerPolicyConfig") -> List[str]:
    """Compare every client claim with what the signer decoded from the real bytes."""
    import hmac

    r: List[str] = []
    if not meta.fingerprint or not hmac.compare_digest(meta.fingerprint, inspection.fingerprint):
        r.append("fingerprint_mismatch")
    if not cfg.network:
        r.append("network_not_configured")
    elif meta.network != cfg.network:
        r.append("network_mismatch")
    if meta.source != cfg.signer_pubkey or meta.source not in inspection.required_signers:
        r.append("source_mismatch")
    ixs = inspection.instructions
    if set(meta.programs) != {ix.program_id for ix in ixs}:
        r.append("programs_mismatch")
    if set(meta.destinations) != {ix.destination for ix in ixs if ix.destination is not None}:
        r.append("destinations_mismatch")
    if set(meta.mints) != {ix.mint for ix in ixs if ix.mint is not None}:
        r.append("mints_mismatch")
    if dict(meta.amounts) != amounts_by_asset(inspection):
        r.append("amounts_mismatch")
    return r


@dataclass(frozen=True)
class PolicyDecision:
    allow: bool
    reasons: Tuple[str, ...]


#: Version of the operator approval payload. v2 binds the EXACT message.
APPROVAL_PAYLOAD_VERSION = 2


def approval_payload(digest: str, operation_id: str, expires_at: int, message_fingerprint: str) -> bytes:
    """Canonical bytes an operator signs to approve ONE operation.

    Binds BOTH the operation's effect (`digest` = intent_digest of the decoded
    transaction: programs, destinations, mints, amounts, network, operation
    id/type) AND the exact message the wallet will sign (`message_fingerprint`
    = SHA-256 of the message bytes, blockhash included). An approval is valid
    for that one message only: a rebuilt or altered transaction needs new
    approvals. v1 payloads (effect only) are no longer accepted."""
    return json.dumps(
        {"v": APPROVAL_PAYLOAD_VERSION, "intent_digest": digest, "message_fingerprint": message_fingerprint,
         "operation_id": operation_id, "expires_at": int(expires_at)},
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")


def verify_approvals(
    inspection: TxInspection, meta: SignRequestMeta, cfg: SignerPolicyConfig, now: float
) -> Tuple[bool, str]:
    """N-of-M Ed25519 approvals bound to the intent digest AND the SHA-256 of the
    exact message received here (both recomputed by the signer from the bytes it
    is asked to sign) + operation id + expiry. Operator identities come from the
    SIGNER's config only.

    Quorum is mandatory HERE, whatever the caller or CLI does: fewer than
    MIN_APPROVAL_THRESHOLD, a threshold above the number of operators, or an
    invalid / duplicated operator key => DENY. Each operator counts once
    (keyed by its raw 32-byte key, so two encodings of one key never count twice)."""
    if cfg.approval_max_ttl_seconds < 1:
        return False, "multisig_not_configured"
    try:
        operators = operator_key_set(cfg.operator_pubkeys_b64)
    except ValueError:
        return False, "multisig_misconfigured"
    if cfg.approval_threshold < MIN_APPROVAL_THRESHOLD or not operators:
        return False, "multisig_not_configured"
    if cfg.approval_threshold > len(operators):
        return False, "multisig_misconfigured"
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    digest = intent_digest(inspection, meta.operation_id, meta.operation_type, cfg.network)
    try:
        pq_map = _canonical_pq_key_map(cfg.operator_pq_pubkeys_hex, cfg.operator_pubkeys_b64)
    except ValueError:
        return False, "multisig_pq_misconfigured"
    if cfg.require_pq_approvals and not (operators <= set(pq_map)):
        return False, "multisig_pq_misconfigured"

    msg_cache = {}
    valid: set = set()
    for ap in meta.approvals:
        try:
            op = str(ap["operator_pubkey"])
            exp = ap["expires_at"]
            if isinstance(exp, bool) or not isinstance(exp, int):
                continue
            sig = base64.b64decode(str(ap["signature"]), validate=True)
            raw_op = _canonical_operator_key(op)
        except Exception:  # noqa: BLE001 - malformed approval is simply not counted
            continue
        if raw_op not in operators or exp < now or exp > now + cfg.approval_max_ttl_seconds:
            continue
        msg = msg_cache.get(exp)
        if msg is None:
            msg = approval_payload(digest, meta.operation_id, exp, inspection.fingerprint)
            msg_cache[exp] = msg
        try:
            Ed25519PublicKey.from_public_bytes(raw_op).verify(sig, msg)
        except Exception:  # noqa: BLE001 - invalid signature is not counted
            continue
        if cfg.require_pq_approvals or raw_op in pq_map:
            from security.pq_passport import verify_native_mldsa65

            pq_pk = pq_map.get(raw_op, "")
            pq_sig = str(ap.get("pq_signature") or "").strip()
            if not pq_pk or not pq_sig or not verify_native_mldsa65(pq_pk, msg, pq_sig):
                continue
        valid.add(raw_op)
    if not meta.approvals:
        return False, "multisig_missing"
    if len(valid) < cfg.approval_threshold:
        return False, "multisig_insufficient"
    return True, "multisig_ok"


def _canonical_operator_key(key_b64: str) -> bytes:
    """Raw 32-byte Ed25519 key from its CANONICAL base64 form. Raises ValueError.

    Non-canonical encodings (other padding bits, whitespace) are refused so a
    single key can never appear as two distinct operators."""
    if not isinstance(key_b64, str):
        raise ValueError("operator key must be a string")
    try:
        raw = base64.b64decode(key_b64, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("operator key is not valid base64") from exc
    if len(raw) != 32 or base64.b64encode(raw).decode("ascii") != key_b64:
        raise ValueError("operator key must be the canonical base64 of 32 bytes")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(raw)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("operator key is not an Ed25519 public key") from exc
    return raw


def operator_key_set(keys_b64: Sequence[str]) -> FrozenSet[bytes]:
    """Validated set of raw operator keys. Raises ValueError on any invalid or
    duplicated (same raw key) entry."""
    raws = [_canonical_operator_key(k) for k in keys_b64]
    if len(set(raws)) != len(raws):
        raise ValueError("duplicate operator key")
    return frozenset(raws)


def _canonical_pq_key_map(
    pq_map: Mapping[str, Any], operators_b64: Sequence[str] | FrozenSet[str]
) -> Dict[bytes, str]:
    """Validate optional Ed25519->ML-DSA-65 operator pubkey map. Raises ValueError."""
    if not pq_map:
        return {}
    if not isinstance(pq_map, Mapping):
        raise ValueError("operator_pq_pubkeys_hex must be a mapping")
    from security.pq_passport import validate_native_mldsa65_pubkey_hex

    reg = operator_key_set(list(operators_b64))
    out: Dict[bytes, str] = {}
    for op_b64, pk_hex in pq_map.items():
        raw_op = _canonical_operator_key(str(op_b64))
        if raw_op not in reg:
            raise ValueError("operator_pq_pubkeys_hex contains unregistered operator key")
        if raw_op in out:
            raise ValueError("duplicate operator PQ key")
        out[raw_op] = validate_native_mldsa65_pubkey_hex(pk_hex)
    return out


def multisig_config_problems(cfg: "SignerPolicyConfig") -> Tuple[str, ...]:
    """Why this config's quorum is not enforceable (empty == enforceable)."""
    r: List[str] = []
    try:
        ops = operator_key_set(cfg.operator_pubkeys_b64)
        n_ops = len(ops)
    except ValueError:
        return ("multisig_misconfigured",)
    try:
        pq_map = _canonical_pq_key_map(cfg.operator_pq_pubkeys_hex, cfg.operator_pubkeys_b64)
    except ValueError:
        return ("multisig_pq_misconfigured",)
    if cfg.approval_threshold < MIN_APPROVAL_THRESHOLD or n_ops == 0 or cfg.approval_max_ttl_seconds < 1:
        r.append("multisig_not_configured")
    elif cfg.approval_threshold > n_ops:
        r.append("multisig_misconfigured")
    if cfg.require_pq_approvals and not (ops <= set(pq_map)):
        r.append("multisig_pq_misconfigured")
    return tuple(r)


def _asset_of(ix: InstructionView) -> Optional[str]:
    if ix.kind in ("system.transfer",):
        return "SOL"
    return ix.mint


def evaluate(
    inspection: TxInspection, meta: SignRequestMeta, cfg: SignerPolicyConfig, now: Optional[float] = None
) -> PolicyDecision:
    """Fail-closed evaluation. Any single violation => deny (all reasons collected)."""
    now = time.time() if now is None else now
    r: List[str] = []
    if not cfg.signing_enabled:
        r.append("signing_disabled_by_policy")
    if not meta.expires_at or meta.expires_at < now:
        r.append("operation_expired")
    elif meta.expires_at > now + MAX_OPERATION_TTL_SECONDS:
        r.append("operation_expiry_too_far")
    r.extend(verify_claims(inspection, meta, cfg))
    if not cfg.signer_pubkey or cfg.signer_pubkey not in inspection.required_signers:
        r.append("signer_not_required_signer")
    if meta.operation_type not in cfg.allowed_operation_types:
        r.append("operation_type_not_allowed")
    if inspection.uses_address_lookup_tables and (
        not cfg.allow_address_lookup_tables
        or not set(inspection.lookup_table_keys) <= set(cfg.allowed_lookup_tables)
    ):
        r.append("address_lookup_table_not_allowed")
    if inspection.unresolved_accounts:
        r.append("unresolved_accounts")
    if not inspection.instructions:
        r.append("empty_transaction")
    for ix in inspection.instructions:
        if ix.kind in HARD_DENY_INSTRUCTIONS:
            r.append(f"authority_or_custody_change:{ix.kind}")
            continue
        if ix.kind in UNMETERED_VALUE_INSTRUCTIONS:
            r.append(f"unmetered_value_instruction:{ix.kind}")
            continue
        if ix.program_id not in cfg.allowed_programs:
            r.append("program_not_allowed")
            continue
        if ix.kind.endswith("unknown") or ix.kind not in cfg.allowed_instruction_kinds:
            r.append(f"instruction_not_allowed:{ix.kind}")
            continue
        if ix.source is not None and ix.source not in cfg.allowed_source_accounts:
            r.append("source_not_allowed")
        if ix.destination is not None and ix.destination not in cfg.allowed_recipients:
            r.append("recipient_not_allowed")
        if ix.kind.startswith("token.") and ix.amount is not None:
            if ix.mint is None:
                r.append("mint_unknown")  # unchecked transfer: mint cannot be proven
            elif ix.mint not in cfg.allowed_mints:
                r.append("mint_not_allowed")
        if ix.kind.startswith("ata."):
            # The payer funds the new account's rent: the account owner and
            # the mint must be ones the policy already trusts.
            owner = ix.accounts[2] if len(ix.accounts) > 2 else None
            mint = ix.accounts[3] if len(ix.accounts) > 3 else None
            if owner is None or owner not in (cfg.allowed_recipients | {cfg.signer_pubkey}):
                r.append("ata_owner_not_allowed")
            if mint is None or mint not in cfg.allowed_mints:
                r.append("mint_not_allowed")
    r.extend(_fee_limit_reasons(inspection, cfg))
    r.extend(_amount_limit_reasons(inspection, cfg))
    ok, why = verify_approvals(inspection, meta, cfg, now)
    if not ok:
        r.append(why)
    return PolicyDecision(allow=not r, reasons=tuple(dict.fromkeys(r)))


# ── Amount aggregation ───────────────────────────────────────────────────────


def metered_totals(inspection: TxInspection) -> Tuple[Dict[str, int], Tuple[str, ...]]:
    """Total value the WHOLE transaction moves per asset, plus the reasons it
    cannot be metered safely (empty == every amount is proven).

    Assets never mix units: "SOL" is lamports, a mint address is that mint's
    base units (wrapped SOL is its own mint). Every metered instruction counts
    once, from the decoded bytes only; client claims never lower a total."""
    totals: Dict[str, int] = {}
    problems: List[str] = []
    for ix in inspection.instructions:
        if ix.kind not in METERED_INSTRUCTIONS:
            continue
        if ix.amount is None or isinstance(ix.amount, bool) or not isinstance(ix.amount, int) \
                or not 0 <= ix.amount <= U64_MAX:
            problems.append("amount_unknown")
            continue
        asset = _asset_of(ix)
        if not asset or asset.startswith("<"):
            problems.append("asset_unknown")
            continue
        totals[asset] = totals.get(asset, 0) + ix.amount
        if totals[asset] > U64_MAX:
            problems.append("amount_overflow")
    return totals, tuple(dict.fromkeys(problems))


@dataclass(frozen=True)
class FeeAnalysis:
    """The MAXIMUM fee the transaction can cost its fee payer, from its bytes.

    priority_fee = ceil(compute_unit_price x compute_unit_limit / 1_000_000)
    (micro-lamports -> lamports, rounded up); without a SetComputeUnitLimit the
    runtime ceiling MAX_COMPUTE_UNIT_LIMIT is assumed. base_fee =
    LAMPORTS_PER_SIGNATURE x required signatures. `problems` non-empty => the
    fee cannot be bounded safely and the signer refuses."""

    signatures: int
    base_fee: int
    compute_unit_limit: int
    compute_unit_limit_explicit: bool
    compute_unit_price: int        # micro-lamports per compute unit
    priority_fee: int
    total_fee: int
    problems: Tuple[str, ...]

    @property
    def total_fee_sol(self) -> str:
        return f"{self.total_fee / 1_000_000_000:.9f}"


def analyze_fee(inspection: TxInspection) -> FeeAnalysis:
    problems: List[str] = []
    seen: set = set()
    limit: Optional[int] = None
    price = 0
    for ix in inspection.instructions:
        if ix.program_id in PRECOMPILE_PROGRAMS:
            problems.append("fee_unpriced_precompile")
        if ix.program_id != COMPUTE_BUDGET_PROGRAM:
            continue
        data = ix.data
        if not data or ix.accounts:
            problems.append("compute_budget_malformed")
            continue
        tag = data[0]
        if tag not in _COMPUTE_BUDGET_LAYOUT:
            problems.append(f"compute_budget_unsupported:{tag}")
            continue
        if tag in seen:
            problems.append("compute_budget_duplicate")
            continue
        seen.add(tag)
        if len(data) != _COMPUTE_BUDGET_LAYOUT[tag]:
            problems.append("compute_budget_malformed")
            continue
        if tag == 2:
            limit = struct.unpack_from("<I", data, 1)[0]
        else:
            price = struct.unpack_from("<Q", data, 1)[0]
    if inspection.unresolved_accounts:
        # a program loaded from a lookup table may be the Compute Budget program
        problems.append("fee_unknown_unresolved_program")
    if limit is not None and limit > MAX_COMPUTE_UNIT_LIMIT:
        problems.append("compute_unit_limit_out_of_range")
    eff_limit = MAX_COMPUTE_UNIT_LIMIT if limit is None else min(limit, MAX_COMPUTE_UNIT_LIMIT)
    signatures = len(inspection.required_signers)
    if signatures < 1:
        problems.append("fee_no_signatures")
    priority = -(-(price * eff_limit) // MICRO_LAMPORTS_PER_LAMPORT)
    base = LAMPORTS_PER_SIGNATURE * signatures
    total = base + priority
    if total > U64_MAX:
        problems.append("fee_overflow")
    return FeeAnalysis(signatures, base, eff_limit, limit is not None, price, priority, total,
                       tuple(dict.fromkeys(problems)))


def spend_totals(inspection: TxInspection, signer_pubkey: str) -> Tuple[Dict[str, int], Tuple[str, ...]]:
    """What the transaction costs the signer, per asset: the metered transfers
    plus, when the signer is the fee payer, the maximum fee in "SOL" lamports.
    Used for max_amount_per_tx AND the rolling-window reservation."""
    totals, problems = metered_totals(inspection)
    probs = list(problems)
    if signer_pubkey and inspection.fee_payer == signer_pubkey:
        fee = analyze_fee(inspection)
        probs.extend(fee.problems)
        totals["SOL"] = totals.get("SOL", 0) + fee.total_fee
        if totals["SOL"] > U64_MAX:
            probs.append("amount_overflow")
    for ix in inspection.instructions:
        # A-1: an ATA create (idempotent = worst case, it creates) funded by the
        # signer costs it the rent of a new token account.
        if signer_pubkey and ix.kind.startswith("ata.") and ix.accounts[:1] == (signer_pubkey,):
            totals["SOL"] = totals.get("SOL", 0) + TOKEN_ACCOUNT_RENT_LAMPORTS
    return totals, tuple(dict.fromkeys(probs))


def _fee_limit_reasons(inspection: TxInspection, cfg: SignerPolicyConfig) -> List[str]:
    """Compute-unit limit, compute-unit price and total fee against the policy."""
    fee = analyze_fee(inspection)
    r = list(fee.problems)
    if (fee.compute_unit_limit_explicit or fee.compute_unit_price > 0)             and fee.compute_unit_limit > cfg.max_compute_unit_limit:
        r.append("compute_unit_limit_over_policy")
    if fee.compute_unit_price > cfg.max_compute_unit_price_micro_lamports:
        r.append("compute_unit_price_over_policy")
    if cfg.max_fee_lamports_per_tx and fee.total_fee > cfg.max_fee_lamports_per_tx:
        r.append("fee_over_limit")
    return r


def _amount_limit_reasons(inspection: TxInspection, cfg: SignerPolicyConfig) -> List[str]:
    """max_amount_per_tx applies to the SUM per asset over all instructions,
    never to a single instruction; every moved asset needs both caps. The SOL
    sum includes the maximum transaction fee when the signer pays it (H-2)."""
    totals, problems = spend_totals(inspection, cfg.signer_pubkey)
    r = list(problems)
    for asset, total in sorted(totals.items()):
        cap = cfg.max_amount_per_tx.get(asset)
        if cap is None:
            r.append("amount_limit_not_configured")
        elif total > cap:
            r.append("amount_over_limit")
        if cfg.window_seconds <= 0 or asset not in cfg.max_amount_per_window:
            r.append("cumulative_limit_not_configured")
    return r


def amounts_by_asset(inspection: TxInspection) -> Dict[str, int]:
    """Total value moved per asset ("SOL" lamports, or mint base units)."""
    out: Dict[str, int] = {}
    for ix in inspection.instructions:
        if ix.amount is None:
            continue
        asset = _asset_of(ix) or "UNKNOWN"
        out[asset] = out.get(asset, 0) + int(ix.amount)
    return out


# ── Control-plane location rules ─────────────────────────────────────────────

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _assert_control_plane_path(path: Optional[str], must_exist: bool) -> Path:
    """Policy / replay files are CONTROL PLANE: they must live OUTSIDE the agent
    repository (self-coding, the agent runtime and its DB can never write there)
    and outside any `.secrets` directory (agent-readable config)."""
    if not path:
        raise PolicyUnavailable("control-plane path not configured")
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise PolicyUnavailable("control-plane path must be absolute")
    rp = p.resolve()
    if rp == _REPO_ROOT or _REPO_ROOT in rp.parents:
        raise PolicyUnavailable("control-plane file inside the agent repository is not allowed")
    if any(part.lower() == ".secrets" for part in rp.parts):
        raise PolicyUnavailable("control-plane file inside a .secrets directory is not allowed")
    if must_exist and not rp.is_file():
        raise PolicyUnavailable("control-plane file does not exist")
    if not must_exist and not rp.parent.is_dir():
        raise PolicyUnavailable("control-plane directory does not exist")
    return rp


# ── Replay storage (persistent, signer-owned) ────────────────────────────────

PREPARED = "PREPARED"                  # reserved BEFORE any signing attempt
SIGNED = "SIGNED"                      # signature produced and about to be returned
BROADCAST = "BROADCAST"                # client reported the tx was sent
UNKNOWN_RECOVERY = "UNKNOWN_RECOVERY"  # ambiguous outcome: halts ALL signing until resolved
REJECTED = "REJECTED"                  # reserved but never signed (deterministic refusal)
EXPIRED = "EXPIRED"                    # signed but never landed (blockhash expired)
REPLAY_STATES: Tuple[str, ...] = (PREPARED, SIGNED, BROADCAST, UNKNOWN_RECOVERY, REJECTED, EXPIRED)

# Automatic transitions (server / client reports). Nothing ever goes back to
# PREPARED, and no state ever allows the same fingerprint or operation_id to be
# signed again: a previous attempt never makes an operation "safe to retry".
_TRANSITIONS: Mapping[str, FrozenSet[str]] = {
    PREPARED: frozenset({SIGNED, REJECTED, UNKNOWN_RECOVERY}),
    SIGNED: frozenset({BROADCAST, EXPIRED, UNKNOWN_RECOVERY}),
}
# UNKNOWN_RECOVERY leaves only through an explicit OPERATOR resolution
# (scripts/signer_control_plane.py), and only to a terminal state.
_OPERATOR_RESOLUTIONS: Mapping[str, FrozenSet[str]] = {
    UNKNOWN_RECOVERY: frozenset({BROADCAST, EXPIRED, REJECTED}),
}
CLIENT_REPORTABLE: FrozenSet[str] = frozenset({BROADCAST, EXPIRED, UNKNOWN_RECOVERY})


class InvalidTransition(RuntimeError):
    """Illegal replay-state change (unknown op, wrong op id, or forbidden edge)."""


def _check_transition(current: str, new: str, operator: bool) -> None:
    allowed = (_OPERATOR_RESOLUTIONS if operator else _TRANSITIONS).get(current, frozenset())
    if new not in allowed:
        raise InvalidTransition(f"{current} -> {new} not allowed")


class ReplayStore:
    """Interface. `reserve` must ATOMICALLY: refuse while any operation is in
    UNKNOWN_RECOVERY ("recovery_pending"), reject a fingerprint or operation_id
    seen in ANY state ("duplicate"), reject when any asset's rolling-window
    total would exceed its cap ("cumulative_limit"), otherwise record the
    operation as PREPARED with its amounts ("ok"). Any storage failure MUST
    raise ReplayStoreUnavailable."""

    def health_check(self) -> None:  # pragma: no cover - interface
        raise ReplayStoreUnavailable("no replay store configured")

    def reserve(self, fingerprint: str, operation_id: str, amounts: Optional[Mapping[str, int]] = None,
                window_caps: Optional[Mapping[str, int]] = None, window_seconds: int = 0,
                now: Optional[float] = None) -> str:  # pragma: no cover - interface
        raise ReplayStoreUnavailable("no replay store configured")

    def transition(self, fingerprint: str, new_state: str, operation_id: Optional[str] = None,
                   detail: str = "", operator: bool = False) -> None:  # pragma: no cover - interface
        raise ReplayStoreUnavailable("no replay store configured")

    def get_state(self, fingerprint: str) -> Optional[str]:  # pragma: no cover - interface
        raise ReplayStoreUnavailable("no replay store configured")

    def recovery_pending(self) -> List[Dict[str, Any]]:  # pragma: no cover - interface
        raise ReplayStoreUnavailable("no replay store configured")

    def recover_interrupted(self) -> int:  # pragma: no cover - interface
        raise ReplayStoreUnavailable("no replay store configured")

    def mark_signed(self, fingerprint: str) -> None:
        self.transition(fingerprint, SIGNED)

    def resolve_unknown(self, fingerprint: str, final_state: str, note: str) -> None:
        """OPERATOR ONLY: close an UNKNOWN_RECOVERY after checking the chain by hand."""
        if not note.strip():
            raise InvalidTransition("a resolution note is required")
        self.transition(fingerprint, final_state, detail=note, operator=True)


def _window_violation(totals: Mapping[str, int], amounts: Mapping[str, int],
                      window_caps: Mapping[str, int]) -> bool:
    for asset, amt in amounts.items():
        cap = window_caps.get(asset)
        if cap is None or totals.get(asset, 0) + int(amt) > int(cap):
            return True
    return False


class InMemoryReplayStore(ReplayStore):
    """NON-DURABLE reference implementation for tests only (lost on restart)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_fp: Dict[str, Dict[str, Any]] = {}
        self._ops: set = set()
        self._amounts: List[Tuple[str, int, float]] = []

    def health_check(self) -> None:
        return None

    def reserve(self, fingerprint, operation_id, amounts=None, window_caps=None, window_seconds=0, now=None):
        now = time.time() if now is None else now
        with self._lock:
            if any(r["state"] == UNKNOWN_RECOVERY for r in self._by_fp.values()):
                return "recovery_pending"
            if fingerprint in self._by_fp or operation_id in self._ops:
                return "duplicate"
            if amounts and window_seconds > 0:
                totals: Dict[str, int] = {}
                for asset, amt, ts in self._amounts:
                    if ts > now - window_seconds:
                        totals[asset] = totals.get(asset, 0) + amt
                if _window_violation(totals, amounts, window_caps or {}):
                    return "cumulative_limit"
            self._by_fp[fingerprint] = {"operation_id": operation_id, "state": PREPARED, "updated_at": now}
            self._ops.add(operation_id)
            for asset, amt in (amounts or {}).items():
                self._amounts.append((asset, int(amt), now))
            return "ok"

    def transition(self, fingerprint, new_state, operation_id=None, detail="", operator=False):
        with self._lock:
            rec = self._by_fp.get(fingerprint)
            if rec is None or (operation_id is not None and rec["operation_id"] != operation_id):
                raise InvalidTransition("unknown operation")
            _check_transition(rec["state"], new_state, operator)
            rec["state"], rec["updated_at"] = new_state, time.time()

    def get_state(self, fingerprint):
        rec = self._by_fp.get(fingerprint)
        return rec["state"] if rec else None

    def recovery_pending(self):
        return [{"fingerprint": fp, "operation_id": r["operation_id"]}
                for fp, r in self._by_fp.items() if r["state"] == UNKNOWN_RECOVERY]

    def recover_interrupted(self):
        n = 0
        with self._lock:
            for r in self._by_fp.values():
                if r["state"] == PREPARED:
                    r["state"], n = UNKNOWN_RECOVERY, n + 1
        return n


class SQLiteReplayStore(ReplayStore):
    """Persistent replay + state machine + cumulative-amount ledger owned by the SIGNER.

    The file must live in the control plane (outside the agent repo, outside
    .secrets). UNIQUE(fingerprint) and UNIQUE(operation_id) are enforced by the
    schema, `state` by a CHECK constraint; every change is one BEGIN IMMEDIATE
    transaction and is appended to `state_log`. Any sqlite error (or an
    incompatible schema) raises ReplayStoreUnavailable: the server refuses to sign."""

    SCHEMA_VERSION = "2"
    _SCHEMA = (
        "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS operations ("
        " fingerprint TEXT PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE,"
        " first_seen REAL NOT NULL, updated_at REAL NOT NULL,"
        " state TEXT NOT NULL CHECK (state IN ('PREPARED','SIGNED','BROADCAST',"
        "'UNKNOWN_RECOVERY','REJECTED','EXPIRED')), detail TEXT NOT NULL DEFAULT '')",
        "CREATE TABLE IF NOT EXISTS amounts ("
        " fingerprint TEXT NOT NULL, asset TEXT NOT NULL, amount INTEGER NOT NULL,"
        " reserved_at REAL NOT NULL)",
        "CREATE INDEX IF NOT EXISTS ix_amounts_asset_time ON amounts(asset, reserved_at)",
        "CREATE TABLE IF NOT EXISTS state_log ("
        " fingerprint TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL,"
        " at REAL NOT NULL, actor TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '')",
    )

    def __init__(self, path: str) -> None:
        import sqlite3

        self._path = str(_assert_control_plane_path(path, must_exist=False))
        try:
            conn = self._connect()
            try:
                for stmt in self._SCHEMA:
                    conn.execute(stmt)
                cols = {row[1] for row in conn.execute("PRAGMA table_info(operations)")}
                if "state" not in cols:
                    raise ReplayStoreUnavailable("incompatible replay schema (pre-state-machine file)")
                conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
                             (self.SCHEMA_VERSION,))
                ver = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
                if not ver or ver[0] != self.SCHEMA_VERSION:
                    raise ReplayStoreUnavailable("incompatible replay schema version")
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise ReplayStoreUnavailable(f"replay store init failed: {type(exc).__name__}") from exc

    def _connect(self):
        import sqlite3

        conn = sqlite3.connect(self._path, timeout=5.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    def _run(self, fn):
        import sqlite3

        try:
            conn = self._connect()
            try:
                return fn(conn)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise ReplayStoreUnavailable(f"replay store error: {type(exc).__name__}") from exc

    def health_check(self) -> None:
        self._run(lambda c: c.execute("SELECT COUNT(*) FROM operations").fetchone())

    def reserve(self, fingerprint, operation_id, amounts=None, window_caps=None, window_seconds=0, now=None):
        import sqlite3

        now = time.time() if now is None else now

        def tx(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute("SELECT 1 FROM operations WHERE state = ? LIMIT 1", (UNKNOWN_RECOVERY,)).fetchone():
                    conn.execute("ROLLBACK")
                    return "recovery_pending"
                if conn.execute("SELECT 1 FROM operations WHERE fingerprint = ? OR operation_id = ?",
                                (fingerprint, operation_id)).fetchone():
                    conn.execute("ROLLBACK")
                    return "duplicate"
                if amounts and window_seconds > 0:
                    totals = {a: int(t or 0) for a, t in conn.execute(
                        "SELECT asset, SUM(amount) FROM amounts WHERE reserved_at > ? GROUP BY asset",
                        (now - window_seconds,)).fetchall()}
                    if _window_violation(totals, amounts, window_caps or {}):
                        conn.execute("ROLLBACK")
                        return "cumulative_limit"
                conn.execute("INSERT INTO operations (fingerprint, operation_id, first_seen, updated_at, state)"
                             " VALUES (?, ?, ?, ?, ?)", (fingerprint, operation_id, now, now, PREPARED))
                for asset, amt in (amounts or {}).items():
                    conn.execute("INSERT INTO amounts (fingerprint, asset, amount, reserved_at) VALUES (?, ?, ?, ?)",
                                 (fingerprint, asset, int(amt), now))
                conn.execute("INSERT INTO state_log VALUES (?, NULL, ?, ?, 'signer', '')", (fingerprint, PREPARED, now))
                conn.execute("COMMIT")
                return "ok"
            except sqlite3.IntegrityError:
                conn.execute("ROLLBACK")
                return "duplicate"
            except BaseException:
                conn.execute("ROLLBACK")
                raise

        return self._run(tx)

    def transition(self, fingerprint, new_state, operation_id=None, detail="", operator=False):
        def tx(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT state, operation_id FROM operations WHERE fingerprint = ?",
                                   (fingerprint,)).fetchone()
                if row is None or (operation_id is not None and row[1] != operation_id):
                    raise InvalidTransition("unknown operation")
                _check_transition(row[0], new_state, operator)
                now = time.time()
                conn.execute("UPDATE operations SET state = ?, updated_at = ?, detail = ? WHERE fingerprint = ?",
                             (new_state, now, str(detail)[:500], fingerprint))
                if new_state == REJECTED:
                    conn.execute("DELETE FROM amounts WHERE fingerprint = ?", (fingerprint,))
                conn.execute("INSERT INTO state_log VALUES (?, ?, ?, ?, ?, ?)",
                             (fingerprint, row[0], new_state, now, "operator" if operator else "signer",
                              str(detail)[:500]))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

        self._run(tx)

    def get_state(self, fingerprint):
        row = self._run(lambda c: c.execute("SELECT state FROM operations WHERE fingerprint = ?",
                                            (fingerprint,)).fetchone())
        return row[0] if row else None

    def recovery_pending(self):
        rows = self._run(lambda c: c.execute(
            "SELECT fingerprint, operation_id, updated_at FROM operations WHERE state = ?",
            (UNKNOWN_RECOVERY,)).fetchall())
        return [{"fingerprint": f, "operation_id": o, "updated_at": u} for f, o, u in rows]

    def recover_interrupted(self) -> int:
        """Startup sweep: a PREPARED row means the process died between reservation
        and signing. The outcome is ambiguous -> UNKNOWN_RECOVERY (never retried)."""
        def tx(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                fps = [r[0] for r in conn.execute("SELECT fingerprint FROM operations WHERE state = ?",
                                                  (PREPARED,)).fetchall()]
                now = time.time()
                for fp in fps:
                    conn.execute("UPDATE operations SET state = ?, updated_at = ?, detail = ? WHERE fingerprint = ?",
                                 (UNKNOWN_RECOVERY, now, "interrupted before signing completed", fp))
                    conn.execute("INSERT INTO state_log VALUES (?, ?, ?, ?, 'signer', 'startup recovery')",
                                 (fp, PREPARED, UNKNOWN_RECOVERY, now))
                conn.execute("COMMIT")
                return len(fps)
            except BaseException:
                conn.execute("ROLLBACK")
                raise

        return self._run(tx)


# ── Policy file loader (control plane) ───────────────────────────────────────

_POLICY_SCHEMA = {
    "version": int, "signing_enabled": bool, "signer_pubkey": str, "network": str,
    "allowed_programs": list, "allowed_instruction_kinds": list, "allowed_recipients": list,
    "allowed_source_accounts": list, "allowed_mints": list, "allowed_operation_types": list,
    "max_amount_per_tx": dict, "max_amount_per_window": dict, "window_seconds": int,
    "allow_address_lookup_tables": bool, "allowed_lookup_tables": list,
    "approval_threshold": int, "operator_pubkeys_b64": list, "approval_max_ttl_seconds": int,
    "require_pq_approvals": bool, "operator_pq_pubkeys_hex": dict,
    "max_compute_unit_limit": int, "max_compute_unit_price_micro_lamports": int,
    "max_fee_lamports_per_tx": int,
}
POLICY_FORMAT_VERSION = 1


def _int_map(v: Any, key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for k2, v2 in v.items():
        if not isinstance(k2, str) or isinstance(v2, bool) or not isinstance(v2, int) or v2 < 0:
            raise PolicyUnavailable(f"policy field {key} must map str -> non-negative int")
        out[k2] = v2
    return out


def _validate_quorum(data: Mapping[str, Any]) -> None:
    """Quorum rules of the policy FILE (PolicyUnavailable on violation).

    A disabled, not-yet-configured policy (threshold 0, signing off) loads and
    simply denies everything. Anything else must be an enforceable quorum:
    threshold >= MIN_APPROVAL_THRESHOLD, <= number of operators, valid and
    distinct operator keys, approvals with a positive TTL."""
    threshold = data.get("approval_threshold", 0)
    keys = data.get("operator_pubkeys_b64", [])
    pq_keys = data.get("operator_pq_pubkeys_hex", {})
    require_pq = bool(data.get("require_pq_approvals", False))
    try:
        ops = operator_key_set(keys)
        n_ops = len(ops)
    except ValueError as exc:
        raise PolicyUnavailable(f"policy field operator_pubkeys_b64 invalid: {exc}") from exc
    try:
        pq_map = _canonical_pq_key_map(pq_keys, keys)
    except ValueError as exc:
        raise PolicyUnavailable(f"policy field operator_pq_pubkeys_hex invalid: {exc}") from exc
    if threshold == 0 and not data.get("signing_enabled", False):
        return
    if threshold < MIN_APPROVAL_THRESHOLD:
        raise PolicyUnavailable(f"approval_threshold must be >= {MIN_APPROVAL_THRESHOLD}")
    if threshold > n_ops:
        raise PolicyUnavailable("approval_threshold exceeds the number of operator keys")
    if data.get("approval_max_ttl_seconds", 0) < 1:
        raise PolicyUnavailable("approval_max_ttl_seconds must be >= 1 when a quorum is configured")
    if require_pq and not (ops <= set(pq_map)):
        raise PolicyUnavailable("require_pq_approvals enabled but not all operators have valid ML-DSA-65 keys")


def load_policy_config(path: Optional[str], expected_sha256: Optional[str] = None) -> SignerPolicyConfig:
    """Load the signer's production policy from the CONTROL PLANE (fail-closed).

    * `path` comes from the SIGNER's own environment (SIGNER_POLICY_FILE), never
      from the agent's .secrets/.env, DB or API;
    * the file must be absolute, outside the agent repo and outside `.secrets`;
    * optional integrity pin: SHA-256 of the file bytes (SIGNER_POLICY_SHA256);
    * strict JSON schema: unknown keys, wrong types, negative numbers or a
      wrong version => PolicyUnavailable (the server refuses to sign);
    * `signing_enabled` defaults to False.
    """
    rp = _assert_control_plane_path(path, must_exist=True)
    try:
        raw = rp.read_bytes()
    except OSError as exc:
        raise PolicyUnavailable("policy file unreadable") from exc
    if expected_sha256 and hashlib.sha256(raw).hexdigest() != expected_sha256.strip().lower():
        raise PolicyUnavailable("policy file integrity check failed")
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise PolicyUnavailable("policy file is not valid JSON") from exc
    if not isinstance(data, dict):
        raise PolicyUnavailable("policy root must be an object")
    unknown = set(data) - set(_POLICY_SCHEMA)
    if unknown:
        raise PolicyUnavailable(f"unknown policy keys: {sorted(unknown)}")
    for key, typ in _POLICY_SCHEMA.items():
        if key in data and (not isinstance(data[key], typ) or (typ is int and isinstance(data[key], bool))):
            raise PolicyUnavailable(f"policy field {key} must be {typ.__name__}")
    if data.get("version") != POLICY_FORMAT_VERSION:
        raise PolicyUnavailable("unsupported policy version")
    for key in ("window_seconds", "approval_threshold", "approval_max_ttl_seconds",
                "max_compute_unit_price_micro_lamports", "max_fee_lamports_per_tx"):
        if data.get(key, 0) < 0:
            raise PolicyUnavailable(f"policy field {key} must be >= 0")
    if not 0 <= data.get("max_compute_unit_limit", MAX_COMPUTE_UNIT_LIMIT) <= MAX_COMPUTE_UNIT_LIMIT:
        raise PolicyUnavailable(f"policy field max_compute_unit_limit must be in [0, {MAX_COMPUTE_UNIT_LIMIT}]")
    if data.get("max_compute_unit_price_micro_lamports", 0) > U64_MAX             or data.get("max_fee_lamports_per_tx", 0) > U64_MAX:
        raise PolicyUnavailable("policy fee bounds must fit in u64")
    for key, typ in _POLICY_SCHEMA.items():
        if typ is list and not all(isinstance(x, str) and x for x in data.get(key, [])):
            raise PolicyUnavailable(f"policy field {key} must be a list of non-empty strings")
    _validate_quorum(data)

    def str_set(k: str) -> FrozenSet[str]:
        return frozenset(str(x) for x in data.get(k, []))

    return SignerPolicyConfig(
        signer_pubkey=str(data.get("signer_pubkey", "")),
        signing_enabled=bool(data.get("signing_enabled", False)),
        network=str(data.get("network", "")),
        allowed_programs=str_set("allowed_programs"),
        allowed_instruction_kinds=str_set("allowed_instruction_kinds"),
        allowed_recipients=str_set("allowed_recipients"),
        allowed_source_accounts=str_set("allowed_source_accounts"),
        allowed_mints=str_set("allowed_mints"),
        allowed_operation_types=str_set("allowed_operation_types"),
        max_amount_per_tx=_int_map(data.get("max_amount_per_tx", {}), "max_amount_per_tx"),
        max_amount_per_window=_int_map(data.get("max_amount_per_window", {}), "max_amount_per_window"),
        window_seconds=int(data.get("window_seconds", 0)),
        allow_address_lookup_tables=bool(data.get("allow_address_lookup_tables", False)),
        allowed_lookup_tables=str_set("allowed_lookup_tables"),
        approval_threshold=int(data.get("approval_threshold", 0)),
        operator_pubkeys_b64=str_set("operator_pubkeys_b64"),
        approval_max_ttl_seconds=int(data.get("approval_max_ttl_seconds", 0)),
        require_pq_approvals=bool(data.get("require_pq_approvals", False)),
        operator_pq_pubkeys_hex={str(k): str(v).strip().lower() for k, v in data.get("operator_pq_pubkeys_hex", {}).items()},
        max_compute_unit_limit=int(data.get("max_compute_unit_limit", MAX_COMPUTE_UNIT_LIMIT)),
        max_compute_unit_price_micro_lamports=int(data.get("max_compute_unit_price_micro_lamports", 0)),
        max_fee_lamports_per_tx=int(data.get("max_fee_lamports_per_tx", 0)),
    )


# ── Signer key ACL (Option B: SYSTEM + Administrators + the signer account only) ──

SID_SYSTEM = "S-1-5-18"
SID_ADMINISTRATORS = "S-1-5-32-544"
_TRUSTED_ACL_SIDS = frozenset({SID_SYSTEM, SID_ADMINISTRATORS})
_WRITE_RIGHTS = ("Write", "Modify", "FullControl", "Delete", "ChangePermissions", "TakeOwnership")


def evaluate_key_acl(facts: Mapping[str, Any]) -> Tuple[str, ...]:
    """Pure check of ACL METADATA (never file content). Empty tuple == hardened.

    The signer must run as a dedicated NON-administrator account, and the key
    directory + key file may grant access only to SYSTEM, Administrators and
    that account (read-only), owned by SYSTEM or Administrators."""
    r: List[str] = []
    psid = str(facts.get("process_sid") or "")
    if not psid:
        r.append("process_identity_unknown")
    if facts.get("process_is_admin", True):
        r.append("signer_process_is_administrator")
    objects = facts.get("objects") or []
    if not objects:
        r.append("acl_facts_missing")
    for obj in objects:
        name = str(obj.get("name") or "?")
        if obj.get("owner_sid") not in _TRUSTED_ACL_SIDS:
            r.append(f"{name}:owner_not_system_or_administrators")
        allow = [e for e in (obj.get("entries") or []) if e.get("type") == "Allow"]
        for sid in sorted({str(e.get("sid")) for e in allow} - _TRUSTED_ACL_SIDS - {psid}):
            r.append(f"{name}:grants_other_principal:{sid}")
        mine = [str(e.get("rights") or "") for e in allow if e.get("sid") == psid]
        if psid and not mine:
            r.append(f"{name}:signer_account_has_no_access")
        if any(w in rights for rights in mine for w in _WRITE_RIGHTS):
            r.append(f"{name}:signer_account_can_modify")
    return tuple(dict.fromkeys(r))


_ACL_PS = r"""
$ErrorActionPreference = 'Stop'
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$sid = $id.User.Value
$admin = ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  # whoami also lists Administrators when it is deny-only (non-elevated UAC token)
  $groups = whoami /groups /fo csv
  if ($LASTEXITCODE -ne 0) { $admin = $true } else { $admin = [bool]($groups -match 'S-1-5-32-544') }
}
$objs = @()
foreach ($p in @($env:CONWAY_ACL_DIR, $env:CONWAY_ACL_FILE)) {
  $a = (Get-Item -LiteralPath $p -Force).GetAccessControl()
  $rules = @($a.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | ForEach-Object {
    [pscustomobject]@{ sid = $_.IdentityReference.Value; type = [string]$_.AccessControlType; rights = [string]$_.FileSystemRights } })
  $objs += [pscustomobject]@{ name = (Split-Path $p -Leaf); owner_sid = $a.GetOwner([Security.Principal.SecurityIdentifier]).Value; entries = $rules }
}
ConvertTo-Json -Compress -Depth 5 -InputObject ([pscustomobject]@{ process_sid = $sid; process_is_admin = [bool]$admin; objects = $objs })
"""


def collect_key_acl_facts(key_path: str) -> Dict[str, Any]:
    """Read ACL metadata of the key dir + key file for THIS process's identity.
    Windows only. Never opens the key."""
    import os
    import subprocess
    import sys

    if sys.platform != "win32":
        raise RuntimeError("key ACL check only implemented for Windows")
    key = Path(key_path).resolve()
    env = dict(os.environ, CONWAY_ACL_DIR=str(key.parent), CONWAY_ACL_FILE=str(key))
    env.pop("PSModulePath", None)  # a pwsh-7 parent's module path breaks Windows PowerShell 5.1
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _ACL_PS],
                         env=env, capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError("ACL query failed")
    facts = json.loads(out.stdout)
    objs = facts.get("objects") or []
    facts["objects"] = [objs] if isinstance(objs, dict) else objs
    for o in facts["objects"]:
        ents = o.get("entries") or []
        o["entries"] = [ents] if isinstance(ents, dict) else ents
    return facts


def key_acl_status(key_path: Optional[str]) -> Tuple[bool, Tuple[str, ...]]:
    """(hardened?, reasons). Any error => not hardened (fail-closed)."""
    if not key_path or not Path(key_path).is_file():
        return False, ("key_file_not_found",)
    if os.getenv("SIGNER_DEV_ALLOW_ADMIN_ACL", "false").lower() == "true":
        return True, ()
    try:
        reasons = evaluate_key_acl(collect_key_acl_facts(key_path))
    except Exception:  # noqa: BLE001
        return False, ("key_acl_check_failed",)
    return (not reasons), reasons


# ── Signing gate: ALL preconditions, or nothing is signed ───────────────────


def signing_gate(auth_token: str, cfg: Optional[SignerPolicyConfig], replay_store: Optional[ReplayStore],
                 key_acl_ok: bool) -> Tuple[str, ...]:
    """Server-level preconditions. Empty tuple == the gate is OPEN. Per-request
    checks (metadata, inspection, claims, policy, approvals, replay, limits) are
    applied on top of this by the request pipeline."""
    r: List[str] = []
    if not auth_token:
        r.append("auth_not_configured")
    if cfg is None:
        r.append("policy_unavailable")
    else:
        if not cfg.signing_enabled:
            r.append("signing_disabled_by_policy")
        if not cfg.network:
            r.append("network_not_configured")
        if not cfg.signer_pubkey:
            r.append("signer_pubkey_not_configured")
        r.extend(multisig_config_problems(cfg))
        if not (cfg.allowed_programs and cfg.allowed_operation_types and cfg.max_amount_per_tx
                and cfg.max_amount_per_window and cfg.window_seconds > 0):
            r.append("allowlists_or_limits_not_configured")
    if replay_store is None:
        r.append("replay_store_unavailable")
    else:
        try:
            replay_store.health_check()
            if replay_store.recovery_pending():
                r.append("unknown_recovery_pending")
        except Exception:  # noqa: BLE001
            r.append("replay_store_unavailable")
    if not key_acl_ok:
        r.append("key_acl_not_hardened")
    return tuple(r)


__all__ = [
    "HARD_DENY_INSTRUCTIONS", "InstructionView", "TxInspection", "inspect_transaction",
    "SignerPolicyConfig", "SignRequestMeta", "MetadataError", "parse_request_meta",
    "intent_digest", "MAX_OPERATION_TTL_SECONDS",
    "verify_claims", "PolicyDecision", "evaluate",
    "approval_payload", "verify_approvals", "ReplayStore", "InMemoryReplayStore",
    "SQLiteReplayStore", "InvalidTransition", "REPLAY_STATES", "CLIENT_REPORTABLE",
    "amounts_by_asset", "PolicyUnavailable", "ReplayStoreUnavailable",
    "load_policy_config", "POLICY_FORMAT_VERSION", "evaluate_key_acl", "key_acl_status",
    "signing_gate", "MIN_APPROVAL_THRESHOLD", "UNMETERED_VALUE_INSTRUCTIONS", "METERED_INSTRUCTIONS",
    "metered_totals", "operator_key_set", "analyze_fee", "FeeAnalysis", "spend_totals",
    "LAMPORTS_PER_SIGNATURE", "MAX_COMPUTE_UNIT_LIMIT", "multisig_config_problems",
]
