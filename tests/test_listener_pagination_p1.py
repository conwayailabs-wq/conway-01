"""P-1: getSignaturesForAddress pagination must keep `until=<checkpoint>` fixed and
page older with `before=<oldest signature of the previous page>`.

Hermetic: the RPC is a fake (HTTP layer replaced) with real Solana before/until
semantics; reconcile_payment and the treasury identity are mocked.
"""
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from config import config
from database import get_db, init_db
from payment_service import listener
from payment_service.reconciliation import ReconciliationStatus

# Address history, oldest -> newest. "cp" is the saved checkpoint.
HISTORY = ["old1", "old0", "cp", "s1", "s2", "s3", "s4", "s5"]
NEW = ["s1", "s2", "s3", "s4", "s5"]


def _fake_get_signatures(history, limit, before=None, until=None):
    """Real semantics: newest -> oldest, start strictly older than `before`,
    stop strictly newer than `until`; -32020 if `until` is unknown."""
    newest_first = list(reversed(history))
    if until is not None and until not in history:
        return {"error": {"code": -32020, "message": "until not found"}}
    start = newest_first.index(before) + 1 if before is not None else 0
    out = []
    for sig in newest_first[start:]:
        if sig == until or len(out) == limit:
            break
        out.append({"signature": sig, "err": None})
    return {"result": out}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def run_listener(monkeypatch):
    init_db()
    with get_db() as conn:
        conn.execute("DELETE FROM listener_checkpoints")
        conn.commit()
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "owner_p1")
    monkeypatch.setattr(config, "TREASURY_LISTENER_BATCH_SIZE", 2)

    def _run(history, checkpoint):
        if checkpoint is not None:
            listener.save_checkpoint(checkpoint)
        calls, reconciled = [], []

        def fake_urlopen(req, timeout=None):
            opts = json.loads(req.data.decode("utf-8"))["params"][1]
            calls.append(dict(opts))
            body = _fake_get_signatures(history, opts["limit"], opts.get("before"), opts.get("until"))
            return _Resp(json.dumps(body).encode("utf-8"))

        def fake_reconcile(invoice_id, signature):
            reconciled.append(signature)
            return SimpleNamespace(reconciliation_status=ReconciliationStatus.UNALLOCATED)

        with patch.object(listener, "urlopen_no_redirect", side_effect=fake_urlopen), \
             patch.object(listener, "reconcile_payment", side_effect=fake_reconcile), \
             patch.object(listener, "get_treasury_identity", return_value={"treasury_usdc_ata": "ata_p1"}):
            listener.process_batch()
        return calls, reconciled

    return _run


def test_every_new_signature_reconciled_once_oldest_to_newest(run_listener):
    calls, reconciled = run_listener(HISTORY, "cp")
    assert reconciled == NEW
    assert listener.get_checkpoint() == "s5"
    # until stays pinned to the checkpoint on every page
    assert all(c.get("until") == "cp" for c in calls)


def test_unknown_checkpoint_fallback_processes_latest_page_once(run_listener):
    calls, reconciled = run_listener(HISTORY, "gone")
    assert reconciled == ["s4", "s5"]
    assert listener.get_checkpoint() == "s5"
    assert len(calls) <= 4
