"""
tests/test_sprint_h_city_monitor.py
Sprint H — CITY_HEALTH_MONITOR scheduled handler
All tests hermetic: no live server, no live DB, no Solana calls.
Mocks: build_city_state, compute_city_state_hash, quantize_city_state,
       log_audit, autonomy_kv_get, autonomy_kv_set, _schedule_next_run
"""
import sys
import types
from unittest.mock import MagicMock, patch, call
import importlib

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_HASH_A = "aabbccdd11223344"
_HASH_B = "deadbeef00000001"

_FAKE_STATE = {"metrics": {"active_passports": 3}, "plots": [], "billboards": []}
_FAKE_QUANTIZED = {
    "state_hash": _HASH_A,
    "occupancy_bitmask": 0b101010101010,
    "metrics_quantized": {
        "passports": 3,
        "x402_orders": 10,
        "x402_cents": 190,
        "hashrate_hps": 42000,
        "plots_sold": 2,
        "plots_total": 12,
    },
    "plots": [],
}


def _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_A):
    """Patch all external dependencies for handle_city_health_monitor."""
    patches = {}

    # api.routes_city
    routes_city_mod = types.ModuleType("api.routes_city")
    routes_city_mod.build_city_state = MagicMock(return_value=_FAKE_STATE)
    routes_city_mod.compute_city_state_hash = MagicMock(return_value=current_hash)
    quant_copy = dict(_FAKE_QUANTIZED)
    quant_copy["state_hash"] = current_hash
    routes_city_mod.quantize_city_state = MagicMock(return_value=quant_copy)

    # database
    db_mod = types.ModuleType("database")
    db_mod.get_db = MagicMock()
    db_mod.log_audit = MagicMock()
    db_mod.autonomy_kv_get = MagicMock(side_effect=lambda k, *a: (
        last_hash if k == "city_state_hash_last" else
        str(_FAKE_QUANTIZED["occupancy_bitmask"]) if k == "city_occupancy_bitmask_last"
        else None
    ))
    db_mod.autonomy_kv_set = MagicMock()

    patches["api.routes_city"] = routes_city_mod
    patches["database"] = db_mod
    return patches


def _run_handler(last_hash=_HASH_A, current_hash=_HASH_A):
    """Execute the handler with mocked dependencies, return (result, db_mod)."""
    fake_mods = _make_handler_imports(last_hash=last_hash, current_hash=current_hash)
    with patch.dict(sys.modules, fake_mods):
        # Re-import to get a fresh reference with the mocked sys.modules
        import agent_core.scheduler_handlers as sh
        importlib.reload(sh)
        with patch.object(sh, "_schedule_next_run", MagicMock()):
            result = sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})
    return result, fake_mods["database"]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestCityHealthMonitorRegistered:
    def test_handler_registered(self):
        """CITY_HEALTH_MONITOR must be in the _HANDLERS registry."""
        import agent_core.scheduler_handlers as sh
        assert "CITY_HEALTH_MONITOR" in sh._HANDLERS

    def test_interval_registered(self):
        """CITY_HEALTH_MONITOR must have a 5-minute recurring interval."""
        import agent_core.scheduler_handlers as sh
        interval = sh._RECURRING_INTERVALS.get("CITY_HEALTH_MONITOR")
        assert interval == 300, f"Expected 300s, got {interval}"


class TestCityHealthMonitorUnchanged:
    def test_success_when_unchanged(self):
        """When hash matches last, returns SUCCESS without writing audit log."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_A)
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            with patch.object(sh, "_schedule_next_run", MagicMock()):
                result = sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})

        assert result.status.value == "SUCCESS"
        assert "unchanged" in result.message.lower() or "hash" in result.message.lower()
        assert result.details["changed"] is False
        fake_mods["database"].log_audit.assert_not_called()
        fake_mods["database"].autonomy_kv_set.assert_not_called()

    def test_hash_returned_in_details_unchanged(self):
        """Details must include the current hash even when unchanged."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_A)
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            with patch.object(sh, "_schedule_next_run", MagicMock()):
                result = sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})
        assert result.details.get("hash") == _HASH_A


class TestCityHealthMonitorChanged:
    def test_success_when_changed(self):
        """When hash differs, returns SUCCESS AND writes audit log."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_B)
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            with patch.object(sh, "_schedule_next_run", MagicMock()):
                result = sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})

        assert result.status.value == "SUCCESS"
        assert result.details["changed"] is True

    def test_audit_log_written_on_change(self):
        """log_audit must be called with CITY_STATE_CHANGED on hash diff."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_B)
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            with patch.object(sh, "_schedule_next_run", MagicMock()):
                sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})

        db = fake_mods["database"]
        db.log_audit.assert_called_once()
        call_args = db.log_audit.call_args
        assert call_args[0][0] == "CITY_STATE_CHANGED"
        assert call_args[0][1] == "INFO"

    def test_kv_updated_on_change(self):
        """autonomy_kv_set must persist both the hash and bitmask on change."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_B)
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            with patch.object(sh, "_schedule_next_run", MagicMock()):
                sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})

        db = fake_mods["database"]
        set_calls = {c[0][0]: c[0][1] for c in db.autonomy_kv_set.call_args_list}
        assert "city_state_hash_last" in set_calls
        assert set_calls["city_state_hash_last"] == _HASH_B
        assert "city_occupancy_bitmask_last" in set_calls

    def test_audit_log_contains_both_hashes(self):
        """Audit log details must contain both hash_prev and hash_curr."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_B)
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            with patch.object(sh, "_schedule_next_run", MagicMock()):
                sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})

        db = fake_mods["database"]
        details = db.log_audit.call_args[1].get("details") or db.log_audit.call_args[0][3]
        assert details.get("hash_prev") == _HASH_A
        assert details.get("hash_curr") == _HASH_B

    def test_occupancy_bitmask_in_details(self):
        """result.details must include occupancy_bitmask from quantized state."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_B)
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            with patch.object(sh, "_schedule_next_run", MagicMock()):
                result = sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})
        assert "occupancy_bitmask" in result.details


class TestCityHealthMonitorFirstRun:
    def test_first_run_no_last_hash(self):
        """On first run (no kv stored), hash is always 'changed'; kv must be set."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash="", current_hash=_HASH_A)
        # Override kv_get to return "" for all keys
        fake_mods["database"].autonomy_kv_get = MagicMock(return_value="")
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            with patch.object(sh, "_schedule_next_run", MagicMock()):
                result = sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})

        assert result.status.value == "SUCCESS"
        assert result.details["changed"] is True
        db = fake_mods["database"]
        db.log_audit.assert_called_once()
        set_keys = [c[0][0] for c in db.autonomy_kv_set.call_args_list]
        assert "city_state_hash_last" in set_keys

    def test_reschedule_always_called(self):
        """_schedule_next_run must be called regardless of change/no-change."""
        import agent_core.scheduler_handlers as sh
        fake_mods = _make_handler_imports(last_hash=_HASH_A, current_hash=_HASH_A)
        with patch.dict(sys.modules, fake_mods):
            importlib.reload(sh)
            mock_schedule = MagicMock()
            with patch.object(sh, "_schedule_next_run", mock_schedule):
                sh.execute_job("CITY_HEALTH_MONITOR", {"payload_version": 1})
        mock_schedule.assert_called_once_with("CITY_HEALTH_MONITOR", {"payload_version": 1})


class TestCityHealthMonitorNoFinancialTouched:
    def test_no_financial_imports(self):
        """The handler source must not import or reference financial modules."""
        import inspect
        import agent_core.scheduler_handlers as sh
        source = inspect.getsource(sh.handle_city_health_monitor)
        forbidden = [
            "trading_engine", "signer", "jupiter", "dispatch_proposal",
            "get_finance_adapter", "TRADING_AUTO_EXECUTE", "broadcast",
        ]
        for term in forbidden:
            assert term not in source, f"Financial term '{term}' found in CITY_HEALTH_MONITOR handler"

    def test_handler_reads_city_not_trade(self):
        """Handler must reference routes_city, not routes_trading or finance."""
        import inspect
        import agent_core.scheduler_handlers as sh
        source = inspect.getsource(sh.handle_city_health_monitor)
        assert "routes_city" in source
        assert "routes_trading" not in source
        assert "finance" not in source

