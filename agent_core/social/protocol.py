"""Row 22 - signed social message format and inbound verification.

Signed bytes = DOMAIN + newline-joined "name:value" lines over EVERY relevant
field (from, to, signed_at, nonce, reply_to, sha256(content)). Each field is
validated against a strict pattern first, so no value can contain a newline
and the encoding is unambiguous. The relay's own message id is NOT signed and
is never trusted. Phase 1 has no outbound signing in production code; the
tests build signed messages with their own helper.

Upstream compatibility note: upstream signs `Conway:send:{to}:{keccak(content)}:{signed_at}`
(no from/nonce) and its relay poll response carries no signature at all, so
upstream-signed messages fail verification here by design (fail-closed).
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Dict, NamedTuple, Optional

from agent_core.social.identity import decode_pubkey, verify_signature

DOMAIN = b"conway-social-v1\x00"
MAX_AGE_SECONDS = 300
MAX_FUTURE_SECONDS = 60
MAX_ID_LEN = 128

# SP-1: used with fullmatch (a "$" anchor accepts a trailing newline) and
# ASCII-only classes (\d matches any Unicode digit).
_NONCE_RE = re.compile(r"[A-Za-z0-9_-]{16,128}")
_REPLY_RE = re.compile(r"[A-Za-z0-9_-]{0,128}")
_TS_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z")


class Verdict(NamedTuple):
    ok: bool
    reason: str
    fields: Optional[Dict[str, Any]] = None


def canonical_bytes(*, sender: str, recipient: str, signed_at: str, nonce: str,
                    reply_to: str, content: str) -> bytes:
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    lines = (
        f"from:{sender}",
        f"to:{recipient}",
        f"signed_at:{signed_at}",
        f"nonce:{nonce}",
        f"reply_to:{reply_to}",
        f"content_sha256:{digest}",
    )
    return DOMAIN + "\n".join(lines).encode("ascii")


def iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_ts(value: str) -> Optional[float]:
    if not _TS_RE.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value[:-1]).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def verify_inbound(msg: Any, *, own_pubkey: str, now: float, max_content_bytes: int) -> Verdict:
    """Validate one relay message. Every failure is a rejection with a reason."""
    if not isinstance(msg, dict):
        return Verdict(False, "malformed")
    sender, recipient = msg.get("from"), msg.get("to")
    content, signature = msg.get("content"), msg.get("signature")
    signed_at, nonce = msg.get("signedAt"), msg.get("nonce")
    reply_to = msg.get("replyTo") or ""
    relay_id = msg.get("id") or ""
    if not all(isinstance(v, str) for v in (sender, recipient, content, reply_to, relay_id)):
        return Verdict(False, "malformed")
    # SP-1: a lone surrogate cannot be UTF-8 encoded; left in, it raised inside
    # ingest_batch, rolled back the whole batch and wedged the cursor.
    for v in (sender, recipient, content, reply_to, relay_id, signature, signed_at, nonce):
        if isinstance(v, str):
            try:
                v.encode("utf-8")
            except UnicodeEncodeError:
                return Verdict(False, "malformed")
    if len(relay_id) > MAX_ID_LEN or not _REPLY_RE.fullmatch(reply_to):
        return Verdict(False, "malformed")
    try:
        decode_pubkey(sender)
        decode_pubkey(recipient)
    except ValueError:
        return Verdict(False, "malformed")
    if not nonce:
        return Verdict(False, "nonce_missing")
    if not isinstance(nonce, str) or not _NONCE_RE.fullmatch(nonce):
        return Verdict(False, "nonce_invalid")
    if not signed_at:
        return Verdict(False, "timestamp_missing")
    ts = _parse_ts(signed_at) if isinstance(signed_at, str) else None
    if ts is None:
        return Verdict(False, "timestamp_invalid")
    if ts < now - MAX_AGE_SECONDS:
        return Verdict(False, "expired")
    if ts > now + MAX_FUTURE_SECONDS:
        return Verdict(False, "future")
    if recipient != own_pubkey:
        return Verdict(False, "wrong_recipient")
    if len(content.encode("utf-8")) > max_content_bytes:
        return Verdict(False, "content_too_large")
    if not isinstance(signature, str) or not signature:
        return Verdict(False, "signature_missing")
    data = canonical_bytes(sender=sender, recipient=recipient, signed_at=signed_at,
                           nonce=nonce, reply_to=reply_to, content=content)
    if not verify_signature(sender, data, signature):
        return Verdict(False, "bad_signature")
    return Verdict(True, "ok", {
        "relay_id": relay_id,
        "sender": sender,
        "recipient": recipient,
        "signed_at": signed_at,
        "nonce": nonce,
        "reply_to": reply_to,
        "content": content,
        "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "signature": signature,
    })
