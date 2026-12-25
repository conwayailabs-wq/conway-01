"""Startup contract over real loopback HTTP, without financial side effects."""
import json
import socket
import threading
import time
import urllib.request
from unittest.mock import Mock

import pytest
import uvicorn


@pytest.mark.parametrize("failed_component", [None, "wallet", "token"])
def test_startup_health_and_shutdown_over_http(monkeypatch, failed_component):
    import main
    from agent_core import learner, own_token, self_wallet
    from config import config

    monkeypatch.setattr(config, "AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "TREASURY_LISTENER_ENABLED", False)
    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", True)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
    start = Mock()
    stop = Mock()
    monkeypatch.setattr(main.autonomy_loop, "start", start)
    monkeypatch.setattr(main.autonomy_loop, "stop", stop)
    initialize = Mock()
    monkeypatch.setattr(learner, "init_learner", initialize)
    wallet = Mock(return_value={
        "pubkey": "test-wallet-public", "created": False, "is_mainnet": False,
    })
    token = Mock(return_value={"mint": "test-mint-public", "already_existed": True})
    if failed_component == "wallet":
        wallet.side_effect = RuntimeError("simulated wallet startup failure")
    if failed_component == "token":
        token.side_effect = RuntimeError("simulated token startup failure")
    monkeypatch.setattr(self_wallet, "ensure_self_wallet", wallet)
    monkeypatch.setattr(own_token, "create_own_token", token)
    audit = Mock()
    monkeypatch.setattr(main, "log_audit", audit)

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(
        main.app, host="127.0.0.1", port=port, lifespan="on",
        log_config=None, access_log=False, timeout_graceful_shutdown=2,
    ))
    errors = []

    def serve():
        try:
            server.run(sockets=[listener])
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not errors, repr(errors)
        assert server.started, "ASGI startup did not complete within 15 seconds"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=5) as response:
            assert response.status == 200
            health = json.load(response)
        assert health["ok"] is True
        assert health["broadcast_enabled"] is False
        assert health["mainnet_blocked"] is True
        start.assert_called_once_with()
        initialize.assert_called_once_with()
        wallet.assert_called_once_with()
        token.assert_called_once_with()
        events = [call.args[0] for call in audit.call_args_list]
        assert ("SELF_WALLET_BOOT_FAIL" if failed_component == "wallet"
                else "SELF_WALLET_BOOT_OK") in events
        assert ("OWN_TOKEN_BOOT_FAIL" if failed_component == "token"
                else "OWN_TOKEN_BOOT_OK") in events
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
    assert not thread.is_alive(), "Server did not shut down"
    assert not errors, repr(errors)
    stop.assert_called_once_with(timeout_s=30.0)
