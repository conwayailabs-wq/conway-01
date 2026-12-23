"""Phase 6 — Remote signer client (the app NEVER holds a mainnet key).

Devnet uses DevnetEphemeralKeyManager (local disposable keypair). Mainnet
MUST use a signer somewhere else: an HSM, a cloud KMS, or an air-gapped
hot-signer. This client only sends the unsigned transaction bytes over
HTTPS and receives the signature back.

Security invariants (fail-closed):
  - Constructor refuses anything that is not a known HTTPS endpoint and
    refuses loopback/private/link-local targets (SSRF guard on the signer,
    DNS-aware — same guard the research tools use).
  - The private key is NEVER materialized in this process; there is no
    attribute that could ever hold it.
  - Every signing request is audit-logged and carries an idempotency key so
    a duplicate request cannot cause a double signature.
  - get_public_key() returns only public material from config.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Tuple

from config import config
from database import log_audit
from security.kms import KeyManager
from security.network import is_internal_network_url
from security.circuit_breaker import CircuitBreaker, CircuitBreakerOpen
from security.network import urlopen_no_redirect  # L-7: RPC never follows redirects
from security.pq_transport import (
    PQTransportError,
    decrypt_rpc_response,
    encrypt_rpc_request,
    verify_server_transport_bundle,
)


class RemoteSignerError(RuntimeError):
    """Raised on any signer failure — broadcast must not proceed."""


@dataclass(frozen=True)
class SignOperation:
    """What the caller INTENDS this transaction to do. Sent to the signer as
    claims; the signer decodes the real transaction and rejects any mismatch,
    so these are never trusted on their own. `operation_id` is the replay /
    idempotency identity (never reuse it, not even after a failure).

    amounts: {"SOL": lamports} or {<mint>: base units}, summed per asset.
    approvals: operator Ed25519 approvals bound to the message fingerprint.
    """

    operation_id: str
    operation_type: str
    network: str
    source: str
    programs: Tuple[str, ...]
    destinations: Tuple[str, ...]
    mints: Tuple[str, ...]
    amounts: Mapping[str, int] = field(default_factory=dict)
    approvals: Tuple[Mapping[str, Any], ...] = ()
    expires_at: int = 0          # 0 => now + DEFAULT_OPERATION_TTL at send time

    @classmethod
    def from_transaction(cls, tx_bytes: bytes, *, operation_id: str, operation_type: str, network: str,
                         approvals: Tuple[Mapping[str, Any], ...] = (), expires_at: int = 0) -> "SignOperation":
        """Claims derived from the transaction the agent built (the signer
        re-derives them from the same bytes and compares)."""
        d = describe_transaction(tx_bytes)
        return cls(operation_id=operation_id, operation_type=operation_type, network=network, source=d["signer"],
                   programs=tuple(d["programs"]), destinations=tuple(d["destinations"]), mints=tuple(d["mints"]),
                   amounts=dict(d["amounts"]), approvals=tuple(approvals), expires_at=expires_at)

    def to_params(self, fingerprint: str) -> Dict[str, Any]:
        for name in ("operation_id", "operation_type", "network", "source"):
            if not str(getattr(self, name) or "").strip():
                raise RemoteSignerError(f"operation metadata incomplete: {name} (fail-closed)")
        return {
            "operation_id": self.operation_id, "operation_type": self.operation_type,
            "network": self.network, "source": self.source,
            "programs": list(self.programs), "destinations": list(self.destinations),
            "mints": list(self.mints), "amounts": {k: int(v) for k, v in self.amounts.items()},
            "fingerprint": fingerprint, "approvals": [dict(a) for a in self.approvals],
            "expires_at": int(self.expires_at or (time.time() + DEFAULT_OPERATION_TTL_SECONDS)),
        }


#: Default validity of a signing request (the signer caps it at 15 min).
DEFAULT_OPERATION_TTL_SECONDS = 120


_SYSTEM = "11111111111111111111111111111111"
_TOKEN_PROGRAMS = ("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")


def describe_transaction(tx_bytes: bytes) -> Dict[str, Any]:
    """Client-side, INDEPENDENT decoding of what a transaction moves (top-level
    instructions; System transfer, SPL transfer / transferChecked). The signer
    decodes the same bytes itself and rejects any disagreement — this is only
    how the agent states its claims and its approval intent."""
    import struct

    from solders.message import MessageV0
    from solders.transaction import VersionedTransaction

    msg = VersionedTransaction.from_bytes(tx_bytes).message
    keys = [str(k) for k in msg.account_keys]
    if isinstance(msg, MessageV0):
        n_alt = sum(len(l.writable_indexes) + len(l.readonly_indexes) for l in msg.address_table_lookups)
        keys += [f"<ALT:{i}>" for i in range(n_alt)]
    programs, dests, mints, amounts = set(), set(), set(), {}

    def add(asset: str, amt: int) -> None:
        amounts[asset] = amounts.get(asset, 0) + int(amt)

    for ix in msg.instructions:
        pid = keys[ix.program_id_index] if ix.program_id_index < len(keys) else f"<BAD:{ix.program_id_index}>"
        acc = [keys[i] if i < len(keys) else f"<BAD:{i}>" for i in bytes(ix.accounts)]
        data = bytes(ix.data)
        programs.add(pid)
        if pid == _SYSTEM and len(data) >= 12 and struct.unpack_from("<I", data, 0)[0] == 2:
            if len(acc) > 1:
                dests.add(acc[1])
            add("SOL", struct.unpack_from("<Q", data, 4)[0])
        elif pid in _TOKEN_PROGRAMS and data and len(data) >= 9:
            if data[0] in (3, 4) and len(acc) > 1:           # transfer (3) or approve (4)
                dests.add(acc[1]); add("UNKNOWN", struct.unpack_from("<Q", data, 1)[0])
            elif data[0] == 8 and len(acc) > 1:              # burn (8)
                mints.add(acc[1]); add(acc[1], struct.unpack_from("<Q", data, 1)[0])
            elif data[0] in (12, 13) and len(acc) > 2:        # transferChecked (12) or approveChecked (13)
                mints.add(acc[1]); dests.add(acc[2]); add(acc[1], struct.unpack_from("<Q", data, 1)[0])
            elif data[0] == 15 and len(data) >= 10 and len(acc) > 1:  # burnChecked (15)
                mints.add(acc[1]); add(acc[1], struct.unpack_from("<Q", data, 1)[0])
    return {"signer": keys[0] if keys else "", "programs": sorted(programs), "destinations": sorted(dests),
            "mints": sorted(mints), "amounts": {k: amounts[k] for k in sorted(amounts)}}


def intent_digest_for(tx_bytes: bytes, operation_id: str, operation_type: str, network: str) -> str:
    """SHA-256 of the operation's effect — what operators approve (no blockhash)."""
    import hashlib

    d = describe_transaction(tx_bytes)
    canon = {"operation_id": operation_id, "operation_type": operation_type, "network": network,
             "signer": d["signer"], "programs": d["programs"], "destinations": d["destinations"],
             "mints": d["mints"], "amounts": d["amounts"]}
    return hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def message_fingerprint(tx_bytes: bytes) -> str:
    """SHA-256 of the exact message bytes the wallet signs (V0 includes 0x80).
    Computed independently here; the signer recomputes it and must agree."""
    import hashlib

    from solders.message import MessageV0
    from solders.transaction import VersionedTransaction

    msg = VersionedTransaction.from_bytes(tx_bytes).message
    raw = b"\x80" + bytes(msg) if isinstance(msg, MessageV0) else bytes(msg)
    return hashlib.sha256(raw).hexdigest()


def _default_agent_pq_pub_path():
    import pathlib

    return pathlib.Path(__file__).resolve().parent.parent / ".secrets" / "signer_pq_transport_pub.json"


class RemoteSignerClient(KeyManager):
    """HTTPS-only client for the external mainnet signer."""

    def __init__(
        self,
        url: str = "",
        signer_pubkey: str = "",
        *,
        pq_bundle: Optional[Mapping[str, Any]] = None,
        pq_mldsa65_pubkey: str = "",
        pq_fingerprint: str = "",
        pq_required: Optional[bool] = None,
    ):
        self.url = (url or config.MAINNET_SIGNER_URL or "").strip().rstrip("/")
        self.signer_pubkey = signer_pubkey or config.MAINNET_SIGNER_PUBKEY or ""

        # Circuit breaker para proteger contra falhas do signer (P1 fix 2026-09-21)
        self._circuit_breaker = CircuitBreaker(
            name="remote_signer",
            failure_threshold=int(getattr(config, "SIGNER_CIRCUIT_FAILURE_THRESHOLD", 5)),
            timeout_seconds=float(getattr(config, "SIGNER_CIRCUIT_TIMEOUT_SECONDS", 300)),
            success_threshold=int(getattr(config, "SIGNER_CIRCUIT_SUCCESS_THRESHOLD", 2)),
        )
        if not self.url:
            raise RemoteSignerError(
                "Remote signer not configured: MAINNET_SIGNER_URL is empty."
            )
        import os
        allow_http = os.getenv("MAINNET_SIGNER_ALLOW_HTTP", "false").lower() == "true"
        # Audit fix 2026-09-15 (design gap): HTTPS guard and SSRF guard were
        # coupled to the same boolean — MAINNET_SIGNER_ALLOW_HTTP=true disabled
        # BOTH simultaneously. Now they are independent:
        #   MAINNET_SIGNER_ALLOW_HTTP=true  → allows plaintext HTTP (loopback signer)
        #   MAINNET_SIGNER_EXPLICIT_LOOPBACK=true → tells the SSRF guard that a
        #     private/loopback target is the INTENTIONAL configuration (not SSRF).
        # The SSRF guard now ALWAYS runs unless EXPLICIT_LOOPBACK is declared.
        # An attacker who tricks the agent into setting ALLOW_HTTP cannot bypass
        # the SSRF guard without a separate explicit flag.
        if not self.url.lower().startswith(("https://", "http://")):
            raise RemoteSignerError(
                "Remote signer URL must use http:// or https://."
            )
        if not self.url.lower().startswith("https://") and not allow_http:
            raise RemoteSignerError(
                "Remote signer must use HTTPS (plaintext key transport refused). "
                "Set MAINNET_SIGNER_ALLOW_HTTP=true only for a loopback signer."
            )
        allow_loopback = (
            os.getenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "false").lower() == "true"
        )
        if is_internal_network_url(self.url) and not allow_loopback:
            raise RemoteSignerError(
                "Remote signer URL resolves to a private/loopback target (SSRF guard). "
                "Set MAINNET_SIGNER_EXPLICIT_LOOPBACK=true to declare an intentional "
                "loopback hot-signer configuration."
            )
        if not self.signer_pubkey:
            raise RemoteSignerError(
                "Remote signer public key not configured: "
                "MAINNET_SIGNER_PUBKEY is empty."
            )
        self.pq_required: bool = (
            bool(pq_required)
            if pq_required is not None
            else os.getenv("MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED", "false").lower() == "true"
        )
        self.pq_mldsa65_pubkey: str = (
            pq_mldsa65_pubkey or os.getenv("MAINNET_SIGNER_PQ_MLDSA65_PUBKEY", "")
        ).strip()
        self.pq_fingerprint: str = (
            pq_fingerprint or os.getenv("MAINNET_SIGNER_PQ_FINGERPRINT", "")
        ).strip()
        self.pq_bundle: Optional[Dict[str, Any]] = None
        if pq_bundle is not None:
            try:
                self.pq_bundle = verify_server_transport_bundle(
                    pq_bundle,
                    expected_mldsa65_pk_hex=self.pq_mldsa65_pubkey or None,
                    expected_fingerprint=self.pq_fingerprint or None,
                )
            except PQTransportError as exc:
                raise RemoteSignerError(f"Invalid PQ transport bundle: {exc}") from exc
        else:
            pub_file = (os.getenv("MAINNET_SIGNER_PQ_PUB_FILE") or "").strip().strip("'\"")
            import pathlib
            repo_pub_fallback = _default_agent_pq_pub_path()
            candidates: list[pathlib.Path] = []
            if pub_file:
                candidates.append(pathlib.Path(pub_file).expanduser())
            if pub_file or self.pq_required:
                candidates.append(repo_pub_fallback)

            last_file_exc: Optional[Exception] = None
            for cand in candidates:
                try:
                    if not cand.is_file():
                        continue
                    raw_bundle = json.loads(cand.read_text(encoding="utf-8"))
                    self.pq_bundle = verify_server_transport_bundle(
                        raw_bundle,
                        expected_mldsa65_pk_hex=self.pq_mldsa65_pubkey or None,
                        expected_fingerprint=self.pq_fingerprint or None,
                    )
                    break
                except (OSError, json.JSONDecodeError, PQTransportError) as exc:
                    last_file_exc = exc

            if self.pq_bundle is None and pub_file and not (self.pq_mldsa65_pubkey or self.pq_fingerprint):
                if last_file_exc is not None:
                    raise RemoteSignerError(f"Invalid MAINNET_SIGNER_PQ_PUB_FILE: {last_file_exc}") from last_file_exc
                raise RemoteSignerError(f"MAINNET_SIGNER_PQ_PUB_FILE not found: {pub_file}")
            if self.pq_bundle is None and isinstance(last_file_exc, PQTransportError):
                raise RemoteSignerError(f"Invalid PQ transport bundle: {last_file_exc}") from last_file_exc
        if self.pq_required and self.pq_bundle is None and not (self.pq_mldsa65_pubkey or self.pq_fingerprint):
            raise RemoteSignerError(
                "PQ transport required, but no pq_bundle, MAINNET_SIGNER_PQ_PUB_FILE, "
                "MAINNET_SIGNER_PQ_MLDSA65_PUBKEY, or MAINNET_SIGNER_PQ_FINGERPRINT is configured."
            )

    def get_public_key(self) -> str:
        return self.signer_pubkey

    def _auth_headers(self) -> Dict[str, str]:
        """Headers for signer requests. Sends the bearer token when configured.

        Audit 2026-09-14 (P0-1): the signer now REQUIRES authentication.
        A client without MAINNET_SIGNER_TOKEN against an authenticated
        signer gets 401 — which is the fail-closed correct outcome.
        """
        headers = {"Content-Type": "application/json"}
        token = (getattr(config, "MAINNET_SIGNER_TOKEN", "") or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _raw_http_post(self, body: bytes, idem: str) -> Dict[str, Any]:
        max_bytes = 262_144
        req = urllib.request.Request(self.url, data=body, headers=self._auth_headers(), method="POST")
        try:
            with urlopen_no_redirect(req, timeout=15.0) as resp:
                try:
                    raw_bytes = resp.read(max_bytes + 1)
                except TypeError:
                    raw_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            raise RemoteSignerError(f"Remote signer HTTP error {exc.code} for {idem}") from exc
        except Exception as exc:  # noqa: BLE001 - network surface
            raise RemoteSignerError(f"Remote signer unreachable: {exc}") from exc
        if len(raw_bytes) > max_bytes:
            raise RemoteSignerError("Remote signer response too large (fail-closed)")
        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RemoteSignerError("Remote signer returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise RemoteSignerError("Remote signer returned invalid JSON")
        return data

    def _ensure_pq_bundle(self, idem_hint: str) -> Dict[str, Any]:
        if self.pq_bundle is not None:
            return self.pq_bundle
        probe_id = f"pqid_{idem_hint}"
        probe_body = json.dumps({"jsonrpc": "2.0", "id": probe_id, "method": "pq_identity", "params": []}).encode("utf-8")
        outer = self._raw_http_post(probe_body, probe_id)
        if outer.get("error") or not isinstance(outer.get("result"), Mapping):
            raise RemoteSignerError("Remote signer rejected pq_identity bootstrap (fail-closed)")
        try:
            self.pq_bundle = verify_server_transport_bundle(
                outer["result"],
                expected_mldsa65_pk_hex=self.pq_mldsa65_pubkey or None,
                expected_fingerprint=self.pq_fingerprint or None,
            )
        except PQTransportError as exc:
            raise RemoteSignerError(f"Remote signer PQ identity verification failed: {exc}") from exc
        return self.pq_bundle

    def _post(self, method: str, params: list, idem: str) -> Dict[str, Any]:
        inner_body = json.dumps({"jsonrpc": "2.0", "id": idem, "method": method, "params": params}).encode("utf-8")
        raw_post = getattr(self, "_raw_http_post", None)
        post_fn = raw_post if raw_post is not None else (lambda body, req_id: RemoteSignerClient._raw_http_post(self, body, req_id))
        use_pq = bool(getattr(self, "pq_required", False)) or (getattr(self, "pq_bundle", None) is not None)
        if use_pq:
            bundle = self._ensure_pq_bundle(idem)
            token = (getattr(config, "MAINNET_SIGNER_TOKEN", "") or "").strip()
            try:
                outer_req, session = encrypt_rpc_request(
                    bundle,
                    inner_body,
                    auth_token=token,
                    request_id=idem,
                    expected_mldsa65_pk_hex=self.pq_mldsa65_pubkey or None,
                    expected_fingerprint=self.pq_fingerprint or None,
                )
            except PQTransportError as exc:
                raise RemoteSignerError(f"PQ request encryption failed: {exc}") from exc
            outer_data = post_fn(json.dumps(outer_req).encode("utf-8"), idem)
            try:
                inner_status, inner_raw = decrypt_rpc_response(session, outer_data)
            except PQTransportError as exc:
                raise RemoteSignerError(f"PQ response decryption failed (fail-closed): {exc}") from exc
            if inner_status >= 400:
                raise RemoteSignerError(f"Remote signer HTTP error {inner_status} for {idem}")
            try:
                data = json.loads(inner_raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RemoteSignerError("Remote signer returned invalid decrypted JSON") from exc
            if not isinstance(data, dict):
                raise RemoteSignerError("Remote signer returned invalid decrypted JSON")
        else:
            data = post_fn(inner_body, idem)
        if "id" in data and data["id"] is not None and data["id"] != idem:
            raise RemoteSignerError("Remote signer response id mismatch")
        if data.get("error"):
            raise RemoteSignerError(f"Remote signer refused: {data['error']}")
        return data

    def _request_signature(self, tx_bytes: bytes, operation: Optional[SignOperation], prefix: str) -> bytes:
        """Send tx + operation metadata; return the raw 64-byte signature."""
        if not isinstance(operation, SignOperation):
            raise RemoteSignerError(
                "Operation metadata required (operation_id, type, network, source, programs, "
                "destinations, mints, amounts, approvals) — refusing to send (fail-closed)."
            )
        try:
            fingerprint = message_fingerprint(tx_bytes)
        except Exception as exc:  # noqa: BLE001
            raise RemoteSignerError("Unparseable transaction — refusing to send") from exc
        params = [base64.b64encode(tx_bytes).decode("ascii"), operation.to_params(fingerprint)]
        data = self._post("sign_raw_transaction", params, f"{prefix}_{uuid.uuid4().hex[:12]}")
        result = data.get("result") or {}
        sig_b64 = result.get("signature") or ""
        if not sig_b64:
            raise RemoteSignerError("Remote signer returned no signature (fail-closed).")
        if result.get("fingerprint") != fingerprint:
            raise RemoteSignerError("Remote signer signed a different message (fingerprint mismatch).")
        try:
            raw_sig = base64.b64decode(sig_b64, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise RemoteSignerError("Remote signer returned invalid base64") from exc
        if len(raw_sig) != 64:
            raise RemoteSignerError("Remote signer returned a malformed signature")
        return raw_sig

    def health(self) -> Dict[str, Any]:
        """Signer readiness (gate state + reasons). Never key or policy contents."""
        return self._post("health", [], f"hlt_{uuid.uuid4().hex[:12]}").get("result") or {}

    def report_outcome(self, operation_id: str, tx_bytes: bytes, outcome: str) -> None:
        """Tell the signer what happened after signing: BROADCAST, EXPIRED or
        UNKNOWN_RECOVERY (use the latter whenever the result is ambiguous)."""
        if outcome not in ("BROADCAST", "EXPIRED", "UNKNOWN_RECOVERY"):
            raise RemoteSignerError(f"Unsupported outcome: {outcome}")
        self._post("report_outcome",
                   [{"operation_id": operation_id, "fingerprint": message_fingerprint(tx_bytes), "outcome": outcome}],
                   f"rep_{uuid.uuid4().hex[:12]}")

    def sign_transaction_at_index(self, tx_bytes: bytes, signer_index: int = 0,
                                  operation: Optional[SignOperation] = None) -> bytes:
        """Sign a transaction whose required signer at ``signer_index`` is US.

        Pump.fun / PumpPortal create-transactions require TWO signers: the
        ephemeral mint keypair (index 0) and the paying treasury (index 1).
        This method fail-closed verifies that the required signer at the
        given index IS this signer's pubkey (it never signs on behalf of
        someone else), preserves any existing signatures at other indexes,
        replaces only its own slot and re-parses the reconstruction before
        returning (same bincode guard as sign_transaction).
        """
        if signer_index < 0:
            raise RemoteSignerError(f"Invalid signer index: {signer_index}")
        raw_sig = self._request_signature(tx_bytes, operation, "sigi")

        from solders.transaction import VersionedTransaction
        from solders.signature import Signature

        try:
            tx = VersionedTransaction.from_bytes(tx_bytes)
            msg = tx.message
            n_required = int(msg.header.num_required_signatures)
            if signer_index >= n_required:
                raise RemoteSignerError(
                    f"signer_index {signer_index} >= required signers {n_required}"
                )
            required_signer = str(msg.account_keys[signer_index])
            if required_signer != self.signer_pubkey:
                raise RemoteSignerError(
                    "Fail-closed: required signer at index "
                    f"{signer_index} is {required_signer[:12]}... not us "
                    f"({self.signer_pubkey[:12]}...) — refusing to sign."
                )
            sigs = list(tx.signatures)
            while len(sigs) < n_required:
                sigs.append(Signature.from_bytes(bytes(64)))
            sigs[signer_index] = Signature.from_bytes(raw_sig)
            signed_tx = VersionedTransaction.populate(msg, sigs)
            VersionedTransaction.from_bytes(bytes(signed_tx))
            return bytes(signed_tx)
        except RemoteSignerError:
            raise
        except Exception as exc:
            raise RemoteSignerError(
                f"Failed to reconstruct signed transaction: {exc}"
            ) from exc

    def sign_transaction(self, tx_bytes: bytes, operation: Optional[SignOperation] = None) -> bytes:
        """Ask the remote signer to sign. Never touches a private key here.

        Fail-closed: without a SignOperation nothing is sent (the signer would
        reject it anyway; refusing here keeps the failure local and explicit)."""
        if not isinstance(operation, SignOperation):  # before the breaker: not a signer fault
            raise RemoteSignerError("Operation metadata required — refusing to send (fail-closed).")
        # Circuit breaker wrapping (P1 fix 2026-09-21)
        try:
            return self._circuit_breaker.call(lambda: self._sign_transaction_impl(tx_bytes, operation))
        except CircuitBreakerOpen as exc:
            log_audit(
                "REMOTE_SIGNER_CIRCUIT_OPEN",
                "ERROR",
                f"Remote signer circuit breaker is OPEN: {exc}",
                details=self._circuit_breaker.get_stats()
            )
            raise RemoteSignerError(
                f"Remote signer unavailable (circuit breaker open): {exc}"
            ) from exc

    def _sign_transaction_impl(self, tx_bytes: bytes, operation: Optional[SignOperation] = None) -> bytes:
        """Internal implementation wrapped by circuit breaker."""
        raw_sig = self._request_signature(tx_bytes, operation, "sig")

        from solders.transaction import VersionedTransaction
        from solders.signature import Signature
        try:
            tx = VersionedTransaction.from_bytes(tx_bytes)
            # The transaction might require multiple signatures.
            # We preserve the existing array and just replace the main signer (index 0).
            # If it is completely unsigned (empty array), create a zero placeholder
            # so populate() produces a valid, re-serialisable transaction.
            sigs = list(tx.signatures)
            if not sigs:
                sigs = [Signature.from_bytes(bytes(64))]
            sigs[0] = Signature.from_bytes(raw_sig)
            signed_tx = VersionedTransaction.populate(tx.message, sigs)
            # Fail-closed: verify the reconstruction re-parses cleanly before
            # anything reaches the broadcast path (guards against the historical
            # "invalid value: integer .., expected [0, 65535]" bincode failures).
            VersionedTransaction.from_bytes(bytes(signed_tx))
            return bytes(signed_tx)
        except Exception as exc:
            raise RemoteSignerError(f"Failed to reconstruct signed transaction: {exc}") from exc


def get_mainnet_signer() -> RemoteSignerClient:
    """Build the mainnet signer (fail-closed if not fully configured)."""
    signer = RemoteSignerClient()
    log_audit(
        "MAINNET_SIGNER_READY",
        "INFO",
        f"Mainnet remote signer ready: pubkey={signer.get_public_key()[:12]}...",
        details={"signer_pubkey": signer.get_public_key()},
    )
    return signer


__all__ = ["RemoteSignerClient", "RemoteSignerError", "SignOperation", "message_fingerprint",
           "describe_transaction", "intent_digest_for", "get_mainnet_signer"]
