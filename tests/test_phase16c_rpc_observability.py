import os

APP_JS_PATH = os.path.join(os.path.dirname(__file__), "..", "static", "app.js")

def test_phase16c_rpc_state_machine_exists():
    with open(APP_JS_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    # 1. INIT state and variables exist
    assert 'let _rpcConnectionState = "INIT";' in content
    assert 'let _rpcLastSuccessfulFetch = null;' in content
    assert 'let _rpcConsecutiveFailures = 0;' in content

    # 2. Update function exists and handles states
    assert 'function _updateRpcStatus()' in content
    assert 'DEVNET RPC: CONNECTING...' in content
    assert 'DEVNET RPC: DISCONNECTED' in content
    assert 'DEVNET RPC: DEGRADED' in content
    assert 'DEVNET RPC: STALE' in content
    assert 'DEVNET RPC: CONNECTED' in content

def test_phase16c_rpc_preserves_balances_on_failure():
    with open(APP_JS_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    fetch_func = content.split('async function fetchWalletCapability')[1].split('// =====')[0]
    # Inspect the function's OWN error handler, i.e. the LAST catch in its body.
    # A later phase wrapped the header re-render in `try { fetchLogs(signal); }
    # catch (_) {}`, so splitting on the FIRST "catch" inspected that empty inner
    # block and made the assertions below meaningless.
    catch_block = fetch_func.rsplit('catch', 1)[1]

    # Ensure we do not set innerText to 0
    assert 'innerText = 0' not in catch_block
    assert 'innerText = "0"' not in catch_block
    assert 'innerText = "0.00"' not in catch_block

    # Ensure it only overwrites if previously not loaded
    assert 'innerText === "..."' in catch_block
    assert 'innerText === "LOADING..."' in catch_block
    assert 'innerText = "UNAVAILABLE"' in catch_block

def test_phase16c_rpc_does_not_alter_mock_ledger():
    with open(APP_JS_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    update_func = content.split('function _updateRpcStatus() {')[1].split('function ')[0]
    assert 'mock' not in update_func.lower()
    assert 'ledger' not in update_func.lower()

def test_phase16c_no_unauthorized_operations():
    with open(APP_JS_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    fetch_block = content.split('async function fetchWalletCapability')[1].split('catch')[0]
    assert 'POST' not in fetch_block
    assert 'sign_' not in fetch_block.lower()
    assert 'signing' not in fetch_block.lower()

    # Check for actual broadcast action, not the data binding capBroadcast
    assert 'broadcasttransaction' not in fetch_block.lower()
    assert 'sendtransaction' not in fetch_block.lower()

def test_phase16c_backend_guardrails_remain_active():
    from config import config

    # In a local test environment, .env may override operational values
    # (e.g. FINANCE_BACKEND="solana" during devnet prep with SIMULATION_MODE=true).
    # The safety-critical guardrails that must ALWAYS hold:
    assert config.ALLOW_ONCHAIN_BROADCAST is False
    assert config.REQUIRE_HUMAN_APPROVAL is True
    assert config.NETWORK == "solana-devnet"
