"""Phase R-OBSERVER — keyless read-only devnet observation.

The autonomy loop must keep observing REAL devnet balances even when the
accounting backend is the mock ledger (LIVE DEVNET OBSERVER concept),
without ever touching key material or sending a transaction.
"""

import pytest

from config import config


def test_observer_reads_balances_without_keys(monkeypatch):
    import finance.observer as observer
    from security.kms import AUTHORIZED_PUBKEY

    calls = []

    def fake_rpc(url, method, params, timeout=None):
        calls.append(method)
        if method == "getBalance":
            return {"ok": True, "result": {"value": 4_991_900_000}, "error": None}
        if method == "getTokenAccountsByOwner":
            return {
                "ok": True,
                "result": {
                    "value": [
                        {
                            "account": {
                                "data": {
                                    "parsed": {"info": {"tokenAmount": {"uiAmount": 20.98}}}
                                }
                            }
                        }
                    ]
                },
                "error": None,
            }
        raise AssertionError(f"unexpected RPC method: {method}")

    monkeypatch.setattr("chain.rpc.rpc_call", fake_rpc)
    out = observer.read_devnet_balances()

    assert out["ok"] is True
    assert out["error"] is None
    assert out["sol_balance"] == pytest.approx(4.9919)
    assert out["usdc_balance"] == pytest.approx(20.98)
    assert "getBalance" in calls and "getTokenAccountsByOwner" in calls
    # Public material only: observation targets the authorized pubkey address.
    assert out["owner"] == AUTHORIZED_PUBKEY


def test_observer_reports_rpc_failure_without_raising(monkeypatch):
    import finance.observer as observer

    def failing_rpc(url, method, params, timeout=None):
        return {"ok": False, "result": None, "error": "connection refused"}

    monkeypatch.setattr("chain.rpc.rpc_call", failing_rpc)
    out = observer.read_devnet_balances()

    assert out["ok"] is False
    assert out["error"]
    assert out["sol_balance"] == 0.0
    assert out["usdc_balance"] == 0.0


def test_snapshot_uses_observer_when_mock_ledger(monkeypatch):
    import agent_core.autonomy_loop as loop
    import finance.observer as observer
    from security.kms import AUTHORIZED_PUBKEY

    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "DEVNET_OBSERVER_ENABLED", True)

    def fake_read(owner: str = "") -> dict:
        return {
            "ok": True,
            "owner": AUTHORIZED_PUBKEY,
            "sol_balance": 4.9919,
            "usdc_balance": 20.98,
            "error": None,
            "network": config.NETWORK,
            "rpc": config.SOLANA_RPC_URL,
        }

    monkeypatch.setattr(observer, "read_devnet_balances", fake_read)
    snap = loop.get_devnet_balance_snapshot()

    assert snap["onchain_read"] is True
    assert snap["observer_readonly"] is True
    assert snap["usdc_balance"] == pytest.approx(20.98)
    assert snap["sol_balance"] == pytest.approx(4.9919)
    # Persisted DB values are kept alongside for reconciliation/audit.
    assert snap["persisted_usdc_balance"] is not None
    assert snap["backend"] == "mock_ledger"


def test_snapshot_skips_observer_when_disabled(monkeypatch):
    import agent_core.autonomy_loop as loop
    import finance.observer as observer

    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "DEVNET_OBSERVER_ENABLED", False)

    def must_not_run(owner: str = "") -> dict:
        raise AssertionError("observer must not run when disabled")

    monkeypatch.setattr(observer, "read_devnet_balances", must_not_run)
    snap = loop.get_devnet_balance_snapshot()

    assert snap["onchain_read"] is False
    assert snap["observer_readonly"] is False