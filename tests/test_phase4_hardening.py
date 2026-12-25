"""
tests/test_phase4_hardening.py
==============================
Unit & isolated integration tests for Phase 4 approved hardening items:
  - Item 5: Async Solana endpoints (/api/solana/telemetry, /api/rpc/blockhash)
  - Item 9: Rate-limited structured logging (replacing silent operational excepts)
  - Item 11: Stratum proxy TCP line-length limit (16 KB) & fragmented/invalid frames
  - Item 14: scripts/run_gateway.py urlopen_no_redirect probe
"""
from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException


# ---------------------------------------------------------------------------
# Item 5: Async Solana endpoints (concurrency, timeout, cancellation)
# ---------------------------------------------------------------------------

def test_item5_async_solana_telemetry_and_blockhash_concurrency():
    import api.routes_storefront_api as mod

    mod._TELEMETRY_CACHE["data"] = None
    mod._TELEMETRY_CACHE["ts"] = 0.0
    mod._BLOCKHASH_CACHE["data"] = None
    mod._BLOCKHASH_CACHE["ts"] = 0.0

    async def _run():
        with patch.object(mod, "_fetch_slot_sync", return_value=499999999), \
             patch.object(mod, "_fetch_blockhash_sync", return_value={
                 "blockhash": "TestBlockhash111111111111111111111111111111",
                 "lastValidBlockHeight": 123456,
                 "network": "solana-devnet",
                 "cached_at": 1000.0,
             }):
            tel, bh = await asyncio.gather(
                mod.get_solana_telemetry(),
                mod.get_rpc_blockhash(),
            )
            return tel, bh

    tel, bh = asyncio.run(_run())
    assert tel["status"] == "ok"
    assert tel["slot"] == 499999999
    assert bh["blockhash"] == "TestBlockhash111111111111111111111111111111"


def test_item5_async_blockhash_timeout_and_cancellation():
    import api.routes_storefront_api as mod

    mod._BLOCKHASH_CACHE["data"] = None
    mod._BLOCKHASH_CACHE["ts"] = 0.0

    async def _run_timeout():
        with patch.object(mod, "_fetch_blockhash_sync", side_effect=TimeoutError("rpc timeout")):
            with pytest.raises(HTTPException) as exc_info:
                await mod.get_rpc_blockhash()
            assert exc_info.value.status_code == 503

    asyncio.run(_run_timeout())

    async def _run_cancel():
        with patch.object(mod, "_fetch_blockhash_sync", side_effect=asyncio.CancelledError()):
            with pytest.raises(asyncio.CancelledError):
                await mod.get_rpc_blockhash()

    asyncio.run(_run_cancel())


# ---------------------------------------------------------------------------
# Item 9: Rate-limited structured logging (no secret leakage)
# ---------------------------------------------------------------------------

def test_item9_rate_limited_logging(caplog):
    import api.routes_storefront_api as mod

    mod._LAST_RPC_WARN_TS.clear()
    with caplog.at_level(logging.WARNING, logger="storefront_api"):
        mod._warn_rate_limited("test_key", "RPC probe failed", RuntimeError("secret_token=abc"))
        mod._warn_rate_limited("test_key", "RPC probe failed", RuntimeError("secret_token=abc"))

    # Only 1 warning emitted within 60s window, and only exception type (not raw message)
    matching = [r for r in caplog.records if "RPC probe failed" in r.message]
    assert len(matching) == 1
    assert "RuntimeError" in matching[0].message
    assert "secret_token" not in matching[0].message


# ---------------------------------------------------------------------------
# Item 11: Stratum proxy TCP line limit, fragmented, invalid & oversized frames
# ---------------------------------------------------------------------------

class _MockWriter:
    def __init__(self):
        self.written: list[bytes] = []
        self.closed = False

    def get_extra_info(self, name):
        return ("127.0.0.1", 55555) if name == "peername" else None

    def write(self, data: bytes):
        self.written.append(data)

    async def drain(self):
        pass

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass


def test_item11_stratum_line_limit_and_fragmented_frames():
    from miner_onboarding.stratum_proxy import MAX_STRATUM_LINE_BYTES, StratumClientSession

    async def _run():
        reader = asyncio.StreamReader(limit=MAX_STRATUM_LINE_BYTES)
        writer = _MockWriter()
        service = MagicMock()
        session = StratumClientSession(reader, writer, service)

        task = asyncio.create_task(session.handle())

        # 1. Fragmented valid keepalived message
        part1 = b'{"id": 1, "method": '
        part2 = b'"keepalived"}\n'
        reader.feed_data(part1)
        await asyncio.sleep(0.02)
        reader.feed_data(part2)
        await asyncio.sleep(0.02)

        # 2. Invalid JSON + non-dict JSON (must be ignored safely)
        reader.feed_data(b"{broken_json\n")
        reader.feed_data(b"[1, 2, 3]\n")
        await asyncio.sleep(0.02)

        # 3. Oversized line > MAX_STRATUM_LINE_BYTES (triggers LimitOverrunError)
        reader.feed_data(b"x" * (MAX_STRATUM_LINE_BYTES + 128) + b"\n")
        await asyncio.wait_for(task, timeout=2.0)
        return writer

    writer = asyncio.run(_run())
    assert writer.closed is True
    assert len(writer.written) >= 2
    first_msg = json.loads(writer.written[0].decode())
    assert first_msg["result"]["status"] == "KEEPALIVE"
    last_msg = json.loads(writer.written[-1].decode())
    assert last_msg["error"]["code"] == -32600


# ---------------------------------------------------------------------------
# Item 14: scripts/run_gateway.py uses urlopen_no_redirect
# ---------------------------------------------------------------------------

def test_item14_run_gateway_probe_uses_urlopen_no_redirect():
    import scripts.run_gateway as rg

    class _OkResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    with patch.object(rg, "urlopen_no_redirect", return_value=_OkResp()) as mock_open:
        assert rg._upstream_alive(attempts=1, timeout_s=2.0) is True
        assert mock_open.called

    # 3xx redirect must fail probe cleanly (return False)
    redirect_err = urllib.error.HTTPError("http://127.0.0.1:8000/health", 302, "redirect refused", {}, None)
    with patch.object(rg, "urlopen_no_redirect", side_effect=redirect_err):
        assert rg._upstream_alive(attempts=1, timeout_s=1.0) is False

