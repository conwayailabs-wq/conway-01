"""Phase 6 — Multisig approval registry (N-of-M operator approvals).

On Mainnet, a single static operator token is NOT enough: high-value
transactions require a threshold of independent Ed25519 signatures from
registered operators. The private keys live OFFLINE with the operators;
the server only verifies signatures and records them.

Security invariants:
  - Verification uses Ed25519 (cryptography lib). If the verifier is
    unavailable the module FAILS CLOSED (RuntimeError), never by-passes.
  - An invalid signature is NEVER stored.
  - Approvals are bound to the exact tx payload (tx_id | amount | recipient)
    so a signature cannot be replayed onto another transaction.
  - The whole registry is audit-logged (hash-chained).
  - OFF by default: with no operator pubkeys configured, multisig is simply
    not active (devnet/simulation). Mainnet readiness gate REFUSES to open
    unless it IS active.
"""

from __future__ import annotations

import base64
import json
import logging
import math
import time
from typing import Any, Dict, List, Optional, Tuple

_log = logging.getLogger(__name__)

from database import get_db, log_audit


def _verifier() -> Any:
    """Return an Ed25519 verifier factory or raise (fail-closed)."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # pylint: disable=import-error
            Ed25519PublicKey,
        )
        return Ed25519PublicKey
    except Exception as exc:  # noqa: BLE001 - dependency gate
        raise RuntimeError(
            "Ed25519 verifier unavailable (cryptography not installed). "
            "Multisig REFUSED."
        ) from exc


def operator_pubkeys() -> Tuple[str, ...]:
    """Registered operator Ed25519 public keys (canonical base64: one string per raw key)."""
    from config import config

    raw = (config.MT_OPERATOR_PUBKEYS or "").strip()
    if not raw:
        return ()
    keys: List[str] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            raw_key = base64.b64decode(part, validate=True)
        except Exception:  # noqa: BLE001 - not base64: can never verify
            return ()  # an entry no one can sign with must not count as an operator (fail-closed)
        if len(raw_key) != 32:
            return ()  # not an Ed25519 public key: config invalid (fail-closed)
        if base64.b64encode(raw_key).decode("ascii") != part:
            return ()  # non-canonical alias of a key would count twice: config invalid (fail-closed)
        if part not in keys:
            keys.append(part)
    return tuple(keys)


def _pq_multisig_required() -> bool:
    from config import config

    raw = getattr(config, "MT_REQUIRE_PQ_MULTISIG", False)
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def operator_pq_pubkeys() -> Dict[str, str]:
    """Optional mapping of canonical Ed25519 operator_b64 -> native ML-DSA-65 public_key_hex.

    Configured via `config.MT_OPERATOR_PQ_PUBKEYS` as JSON object or comma-separated
    `<ed25519_b64>:<mldsa65_pk_hex>` entries. Returns `{}` on invalid configuration (fail-closed).
    """
    from config import config
    from security.pq_passport import validate_native_mldsa65_pubkey_hex

    raw = getattr(config, "MT_OPERATOR_PQ_PUBKEYS", "")
    if not raw or not str(raw).strip():
        return {}
    registered = set(operator_pubkeys())
    if not registered:
        return {}

    raw_s = str(raw).strip()
    entries: Dict[str, str] = {}
    try:
        if raw_s.startswith("{"):
            parsed = json.loads(raw_s)
            if not isinstance(parsed, dict):
                return {}
            items = list(parsed.items())
        else:
            items = []
            for part in raw_s.split(","):
                part = part.strip()
                if not part:
                    continue
                if ":" not in part:
                    return {}
                op_b64, pk_hex = part.split(":", 1)
                items.append((op_b64.strip(), pk_hex.strip()))

        for op_b64, pk_hex in items:
            if op_b64 not in registered or op_b64 in entries:
                return {}
            entries[op_b64] = validate_native_mldsa65_pubkey_hex(str(pk_hex))
    except Exception:  # noqa: BLE001 - invalid PQ config fails closed
        return {}
    return entries


def is_multisig_enabled() -> bool:
    """True when a threshold approval scheme is configured and usable."""
    from config import config

    req_raw = getattr(config, "MT_MULTISIG_REQUIRED", 0)
    if isinstance(req_raw, bool):
        return False
    try:
        req = int(req_raw)
    except (TypeError, ValueError):
        return False
    pkeys = operator_pubkeys()
    if not (len(pkeys) > 0 and req >= 2 and req <= len(pkeys)):
        return False
    if _pq_multisig_required():
        pq_map = operator_pq_pubkeys()
        if len(pq_map) != len(pkeys) or not all(k in pq_map for k in pkeys):
            return False
    return True


def _threshold_usd_micros() -> int:
    from config import config
    from finance.spend_valuation import usd_to_micros

    return usd_to_micros(config.MT_MULTISIG_THRESHOLD_USD)


def multisig_required_for(value: Any) -> bool:
    """True when a spend of this value must clear the multisig gate.

    UNIT CONTRACT: ``value`` must be a ``finance.spend_valuation.SpendValue``
    (built by ``value_sol`` / ``value_lamports`` / ``value_usdc`` /
    ``value_spend``): it carries the asset, the exact native base units and the
    USD value in integer micro-dollars computed from a fresh strict quote. A bare
    number is refused (``TypeError``): a float cannot say whether it is SOL,
    lamports, USDC or USD, and guessing is how SOL ended up compared with a USD
    threshold. No valuation => the caller must not authorize the spend.
    """
    from finance.spend_valuation import SpendValue

    if not isinstance(value, SpendValue):
        raise TypeError("multisig_required_for needs a SpendValue (asset + USD valuation), "
                        f"got {type(value).__name__}")
    if not is_multisig_enabled():
        return False
    return value.usd_micros >= _threshold_usd_micros()


def _canonical_payload(
    tx_id: str, amount_usd: float, recipient: str, created_at: float
) -> str:
    if isinstance(amount_usd, bool) or isinstance(created_at, bool):
        raise ValueError("canonical payload requires numeric amount_usd and created_at")
    amt = float(amount_usd)
    ts = float(created_at)
    if not math.isfinite(amt) or not math.isfinite(ts):
        raise ValueError("canonical payload requires finite amount_usd and created_at")
    return json.dumps(
        {
            "tx_id": tx_id,
            "amount_usd": round(amt, 6),
            "recipient": recipient,
            "created_at": ts,
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _ensure_table() -> None:
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS approval_sigs (
                tx_id TEXT NOT NULL,
                operator_id TEXT NOT NULL,
                amount_usd REAL NOT NULL,
                recipient TEXT NOT NULL,
                created_at REAL NOT NULL,
                payload TEXT NOT NULL,
                signature TEXT NOT NULL,
                PRIMARY KEY (tx_id, operator_id)
            )
            """
        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(approval_sigs)").fetchall()}
        if "consumed_at" not in cols:
            conn.execute("ALTER TABLE approval_sigs ADD COLUMN consumed_at REAL")
        if "pq_signature_hex" not in cols:
            conn.execute("ALTER TABLE approval_sigs ADD COLUMN pq_signature_hex TEXT")
        # Every approval payload that authorized an operation, forever: a
        # consumed approval can never be re-submitted to authorize another one.
        conn.execute(
            "CREATE TABLE IF NOT EXISTS approval_sigs_consumed ("
            " payload_sha256 TEXT PRIMARY KEY, tx_id TEXT NOT NULL,"
            " operator_id TEXT NOT NULL, consumed_at REAL NOT NULL)"
        )
        conn.commit()


def _payload_hash(payload: str) -> str:
    import hashlib

    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def add_approval(
    *,
    tx_id: str,
    operator_id: str,
    payload_b64: str,
    signature_b64: str,
    recipient: str,
    amount_usd: float,
    pq_signature_hex: Optional[str] = None,
    pq_signature_b64: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify + store one operator approval (idempotent per operator).

    Raises ValueError on missing/malformed input or invalid signature. When
    `MT_REQUIRE_PQ_MULTISIG` is enabled or the operator has a registered native
    FIPS-204 ML-DSA-65 public key, both Ed25519 and ML-DSA-65 signatures are required.
    """
    _ensure_table()
    Ed25519PublicKey = _verifier()

    if not tx_id or not operator_id or not payload_b64 or not signature_b64:
        raise ValueError(
            "approval requires tx_id, operator_id, payload, signature"
        )
    try:
        payload = base64.b64decode(payload_b64, validate=True).decode("utf-8")
        signature = base64.b64decode(signature_b64, validate=True)
    except Exception as exc:  # noqa: BLE001 - malformed base64
        raise ValueError("approval payload/signature must be valid base64") from exc

    try:
        body = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError("approval payload must be valid JSON") from exc

    # Bind the approval to THIS transaction's canonical payload.
    canonical = _canonical_payload(
        tx_id, amount_usd, recipient, float(body.get("created_at") or 0.0)
    )
    if payload != canonical:
        raise ValueError("approval payload does not match the transaction")

    pubkey_b64 = operator_id
    if pubkey_b64 not in operator_pubkeys():
        raise ValueError(f"operator {operator_id!r} is not registered")

    try:
        verify_key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(pubkey_b64, validate=True)
        )
        verify_key.verify(signature, payload.encode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - bad signature
        raise ValueError("invalid Ed25519 signature") from exc

    pq_map = operator_pq_pubkeys()
    require_pq = _pq_multisig_required()
    pq_pk_hex = pq_map.get(pubkey_b64, "")
    resolved_pq_sig = ""
    if require_pq and not pq_pk_hex:
        raise ValueError(f"PQ multisig enabled but operator {operator_id!r} lacks a valid ML-DSA-65 key")
    if pq_pk_hex:
        from security.pq_passport import verify_native_mldsa65

        if pq_signature_hex is not None and str(pq_signature_hex).strip():
            resolved_pq_sig = str(pq_signature_hex).strip().lower()
        elif pq_signature_b64 is not None and str(pq_signature_b64).strip():
            try:
                resolved_pq_sig = base64.b64decode(str(pq_signature_b64).strip(), validate=True).hex()
            except Exception as exc:  # noqa: BLE001
                raise ValueError("invalid base64 PQ signature") from exc
        else:
            raise ValueError("hybrid multisig requires ML-DSA-65 pq_signature")
        if not verify_native_mldsa65(pq_pk_hex, payload.encode("utf-8"), resolved_pq_sig):
            raise ValueError("invalid ML-DSA-65 PQ signature")

    with get_db() as conn:
        if conn.execute("SELECT 1 FROM approval_sigs_consumed WHERE payload_sha256 = ?",
                        (_payload_hash(payload),)).fetchone():
            raise ValueError("approval already used (replay refused)")
        conn.execute(
            """
            INSERT OR REPLACE INTO approval_sigs
                (tx_id, operator_id, amount_usd, recipient, created_at,
                 payload, signature, pq_signature_hex)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tx_id,
                operator_id,
                round(float(amount_usd), 6),
                recipient,
                float(body.get("created_at") or time.time()),
                payload,
                signature,
                resolved_pq_sig or None,
            ),
        )
        conn.commit()

    log_audit(
        "MULTISIG_APPROVAL_ADDED",
        "INFO",
        f"Multisig approval recorded: tx={tx_id} operator={operator_id}",
        details={
            "tx_id": tx_id,
            "operator_id": operator_id,
            "amount_usd": amount_usd,
            "recipient": recipient,
            "pq_verified": bool(resolved_pq_sig),
        },
    )
    return {"tx_id": tx_id, "operator_id": operator_id, "pq_verified": bool(resolved_pq_sig), "ok": True}


def list_approvals(tx_id: str) -> List[Dict[str, Any]]:
    _ensure_table()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM approval_sigs WHERE tx_id = ? ORDER BY created_at",
            (tx_id,),
        ).fetchall()
    return [dict(r) for r in rows]


#: An approval only counts while its signed `created_at` is this recent.
#: Several callers use a FIXED tx_id per operation kind ("debt_convert_auto",
#: "adapter_swap_usdc_to_sol", ...): without freshness + amount binding, one
#: old approval authorized every later operation of that kind, at any amount.
APPROVAL_MAX_AGE_SECONDS = 3600
_FUTURE_SKEW_SECONDS = 60


def check_approvals(tx_id: str, amount_usd: Optional[float] = None, recipient: Optional[str] = None,
                    now: Optional[float] = None) -> Tuple[bool, Dict[str, Any]]:
    """Return (ok, info) — ok=True when N distinct, CURRENTLY registered
    operators hold a fresh approval whose signature still verifies over a
    payload bound to THIS amount (and recipient, when given)."""
    from config import config

    required = int(getattr(config, "MT_MULTISIG_REQUIRED", "2"))
    now = time.time() if now is None else now
    registered = set(operator_pubkeys())
    pq_map = operator_pq_pubkeys()
    require_pq = _pq_multisig_required()
    sigs = list_approvals(tx_id)
    operators = set()
    pq_operators = set()
    for s in sigs:
        op = s["operator_id"]
        if op not in registered or s.get("consumed_at") is not None:
            continue
        created = float(s.get("created_at") or 0.0)
        if not now - APPROVAL_MAX_AGE_SECONDS <= created <= now + _FUTURE_SKEW_SECONDS:
            continue
        if amount_usd is not None and round(float(s["amount_usd"]), 6) != round(float(amount_usd), 6):
            continue
        if recipient is not None and s["recipient"] != recipient:
            continue
        if s["payload"] != _canonical_payload(tx_id, s["amount_usd"], s["recipient"], created):
            continue
        try:
            sig = s["signature"]
            sig = bytes(sig) if not isinstance(sig, str) else base64.b64decode(sig)
            _verifier().from_public_bytes(base64.b64decode(op, validate=True)).verify(
                sig, s["payload"].encode("utf-8"))
        except Exception:  # noqa: BLE001 - a stored approval that no longer verifies never counts
            continue
        pq_pk_hex = pq_map.get(op, "")
        if require_pq and not pq_pk_hex:
            continue
        if pq_pk_hex:
            from security.pq_passport import verify_native_mldsa65

            pq_sig = str(s.get("pq_signature_hex") or "").strip()
            if not pq_sig or not verify_native_mldsa65(pq_pk_hex, s["payload"].encode("utf-8"), pq_sig):
                continue
            pq_operators.add(op)
        operators.add(op)
    ok = required >= 2 and len(operators) >= required and (not require_pq or len(pq_operators) >= required)
    return ok, {
        "tx_id": tx_id,
        "required": required,
        "collected": len(operators),
        "operators": sorted(operators),
        "pq_required": require_pq,
        "pq_verified_operators": sorted(pq_operators),
        "ok": ok,
    }


def require_multisig(tx_id: str, value: Any, recipient: Optional[str] = None, *,
                     bound_amount: Optional[float] = None) -> None:
    """Fail-closed gate: raise unless the spend cleared the multisig threshold
    with fresh approvals bound to this exact spend (and recipient, when given).

    ``value`` is a ``SpendValue`` (see ``multisig_required_for``). ``None`` is
    accepted only while multisig is OFF (devnet/simulation, where no valuation
    is computed); with multisig ON a missing or non-``SpendValue`` value blocks.

    Approvals are bound to the NATIVE amount of the spend (whole SOL or USDC,
    ``base_units / 10**decimals``) — stable across price moves, unlike a live USD
    figure — unless ``bound_amount`` overrides it (a wallet row binds its exact
    stored native amount). The column name ``amount_usd`` in ``approval_sigs`` is
    historical: it holds that bound native figure."""
    from finance.spend_valuation import SpendValue

    if value is None:
        if is_multisig_enabled():
            raise PermissionError(f"Multisig is active but {tx_id} has no USD valuation (fail-closed)")
        return
    if not isinstance(value, SpendValue):
        raise PermissionError(f"Multisig needs a SpendValue for {tx_id}, got "
                              f"{type(value).__name__} (fail-closed)")
    if not multisig_required_for(value):
        return
    bound = (value.base_units / (10 ** value.decimals)) if bound_amount is None else bound_amount
    ok, info = check_approvals(tx_id, amount_usd=bound, recipient=recipient)
    if not ok:
        raise PermissionError(
            f"Multisig not satisfied for {tx_id}: "
            f"need {info['required']} approvals, have {info['collected']}"
        )
    _consume(tx_id, info["operators"], info["required"])


def _consume(tx_id: str, operators: List[str], required: int) -> None:
    """Approvals are SINGLE-USE: consumed atomically by the operation they
    authorize. Two concurrent gates on the same approvals: exactly one wins.
    Consumption happens before the operation runs (fail-closed: if it then
    fails, operators must approve again)."""
    now = time.time()
    conn = get_db()
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        won = []
        for op in operators:
            row = conn.execute("SELECT payload FROM approval_sigs WHERE tx_id = ? AND operator_id = ?"
                               " AND consumed_at IS NULL", (tx_id, op)).fetchone()
            if row is None:
                continue
            cur = conn.execute("UPDATE approval_sigs SET consumed_at = ? WHERE tx_id = ? AND operator_id = ?"
                               " AND consumed_at IS NULL", (now, tx_id, op))
            if cur.rowcount == 1:
                conn.execute("INSERT OR IGNORE INTO approval_sigs_consumed VALUES (?, ?, ?, ?)",
                             (_payload_hash(row[0]), tx_id, op, now))
                won.append(op)
        if len(won) < required:
            conn.execute("ROLLBACK")
            raise PermissionError(f"Multisig approvals for {tx_id} were already used (replay refused)")
        conn.execute("COMMIT")
    except PermissionError:
        raise
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception as rb_exc:  # noqa: BLE001
            _log.warning("multisig: rollback failed after error on %s: %s", tx_id, rb_exc)
        raise
    finally:
        conn.close()
    log_audit("MULTISIG_APPROVALS_CONSUMED", "INFO", f"Multisig approvals consumed: tx={tx_id}",
              details={"tx_id": tx_id, "operators": sorted(won)})


__all__ = [
    "add_approval",
    "check_approvals",
    "is_multisig_enabled",
    "list_approvals",
    "multisig_required_for",
    "operator_pq_pubkeys",
    "operator_pubkeys",
    "require_multisig",
]
