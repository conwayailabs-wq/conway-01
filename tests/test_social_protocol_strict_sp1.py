"""SP-1 (audit 2026-10-13), social inbox phase 1 (feature OFF by default):
(a) one relay message holding a lone surrogate (U+D800) made
    content.encode("utf-8") raise inside ingest_batch: the whole batch rolled
    back and the cursor never advanced, so the inbox was wedged for good;
(b) `^...$` regexes accept a trailing newline, so nonce "N" and "N+newline" were two
    nonces (replay past UNIQUE(sender, nonce)) and the canonical encoding got
    an empty line; `\\d` also matches non-ASCII digits.
Hermetic: temp DB from tests/conftest.py, local keys, no relay, no network."""
import os
import secrets
import time

import pytest

from database import get_db, init_db
from agent_core.social import inbox
from agent_core.social.identity import SocialIdentity
from agent_core.social.protocol import canonical_bytes, iso_utc, verify_inbound

PEER = SocialIdentity(os.urandom(32))
OWN = SocialIdentity(os.urandom(32))


def _msg(content="hello", *, nonce=None, signed_at=None, reply_to=""):
    nonce = nonce or secrets.token_urlsafe(24)
    signed_at = signed_at or iso_utc(time.time())
    try:
        data = canonical_bytes(sender=PEER.pubkey, recipient=OWN.pubkey, signed_at=signed_at,
                               nonce=nonce, reply_to=reply_to, content=content)
        sig = PEER.sign(data)
    except UnicodeEncodeError:
        sig = "x"
    return {"from": PEER.pubkey, "to": OWN.pubkey, "content": content, "signedAt": signed_at,
            "nonce": nonce, "replyTo": reply_to, "signature": sig}


@pytest.fixture()
def clean_inbox():
    init_db()
    inbox.ensure_social_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM social_inbox")
        conn.execute("DELETE FROM social_state")


@pytest.mark.parametrize("field,value", [("content", "\ud800"), ("id", "r\udfff"),
                                         ("from", "\ud800"), ("signature", "\ud800")],
                         ids=["content", "id", "from", "signature"])
def test_lone_surrogate_is_rejected_not_raised(field, value):
    msg = _msg()
    msg[field] = value
    verdict = verify_inbound(msg, own_pubkey=OWN.pubkey, now=time.time(), max_content_bytes=8192)
    assert not verdict.ok


def test_surrogate_message_does_not_wedge_the_batch(clean_inbox):
    good = _msg("fine")
    res = inbox.ingest_batch([_msg("\ud800"), good], own_pubkey=OWN.pubkey,
                             peers=frozenset({PEER.pubkey}), next_cursor="c1")
    assert res["stored"] == 1
    assert inbox.get_cursor() == "c1"


@pytest.mark.parametrize("field,value", [
    ("nonce", "a" * 16 + "\n"),
    ("replyTo", "r\n"),
    ("signedAt", iso_utc(time.time()) + "\n"),
    ("signedAt", "２０２６-10-13T00:00:00Z"),
], ids=["nonce_nl", "reply_nl", "ts_nl", "ts_fullwidth"])
def test_trailing_newline_and_unicode_digits_rejected(field, value):
    kwargs = {"nonce": "nonce", "replyTo": "reply_to", "signedAt": "signed_at"}
    verdict = verify_inbound(_msg(**{kwargs[field]: value}), own_pubkey=OWN.pubkey,
                             now=time.time(), max_content_bytes=8192)
    assert not verdict.ok


def test_valid_message_still_accepted():
    verdict = verify_inbound(_msg("olá 👋"), own_pubkey=OWN.pubkey, now=time.time(), max_content_bytes=8192)
    assert verdict.ok, verdict.reason
