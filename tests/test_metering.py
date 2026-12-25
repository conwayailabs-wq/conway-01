"""
Phase 6C: Tests for Resource Metering.

Verifies that:
- CPU and wall-time are recorded.
- RPC calls are counted.
- Tool executions are metered.
- Monetary cost remains UNMEASURED when billing data is absent.
- No dummy pricing is invented.
"""
import pytest
import time
from unittest.mock import patch

from database import get_db, init_db
from metering.resource_meter import ResourceMeter
from metering.rpc_counter import RpcCounter, get_global_rpc_counter
from metering.persistence import record_step_usage, load_task_usage, aggregate_task_resource_usage
from metering.categories import CostCategory
from accounting import aggregate_task_costs, CostStatus

def _make_task(task_id: str):
    init_db()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """INSERT OR IGNORE INTO tasks
               (id, title, status, total_estimated_cost, total_actual_cost, created_at)
               VALUES (?, 'Metering Test', 'PENDING', 0.1, 0.0, 0)""",
            (task_id,)
        )
        conn.commit()

# --- 1. Basic ResourceMeter functionality ---

def test_resource_meter_records_time():
    with ResourceMeter(category="test", task_id="t1") as meter:
        time.sleep(0.05)
    
    assert meter.sample is not None
    assert meter.sample.category == "test"
    assert meter.sample.task_id == "t1"
    assert meter.sample.wall_time_ms >= 50.0
    
    # CPU time might be very small, but it shouldn't be negative
    if meter.sample.cpu_time_ms is not None:
        assert meter.sample.cpu_time_ms >= 0.0

    # Monetary cost must remain UNMEASURED
    assert meter.sample.monetary_cost_usd is None
    assert meter.sample.monetary_status == "UNMEASURED"

# --- 2. RPC Counter ---

def test_rpc_counter_accumulation():
    counter = RpcCounter()
    counter.record("get_balance", latency_ms=10.0)
    counter.record("get_balance", latency_ms=15.0)
    counter.record("send_tx", latency_ms=100.0, error=True)
    
    assert counter.total_calls() == 3
    assert counter.total_errors() == 1
    
    snap = counter.snapshot()
    assert snap["get_balance"]["count"] == 2
    assert snap["get_balance"]["total_latency_ms"] == 25.0
    assert snap["send_tx"]["errors"] == 1

# --- 3. Persistence & Aggregation ---

def test_persistence_and_aggregation():
    task_id = "t_meter_1"
    _make_task(task_id)
    
    with ResourceMeter("compute", task_id=task_id) as m1:
        pass
    with ResourceMeter("compute", task_id=task_id) as m2:
        pass
    with ResourceMeter("rpc", task_id=task_id) as m3:
        pass
        
    record_step_usage(m1.sample)
    record_step_usage(m2.sample)
    record_step_usage(m3.sample)
    
    usage = load_task_usage(task_id)
    assert len(usage) == 3
    
    agg = aggregate_task_resource_usage(task_id)
    assert agg["record_count"] == 3
    assert "compute" in agg["by_category"]
    assert agg["by_category"]["compute"]["count"] == 2
    assert agg["by_category"]["rpc"]["count"] == 1
    
    # Monetary cost aggregated is still UNMEASURED
    assert agg["monetary_cost_usd"] is None
    assert agg["monetary_status"] == "UNMEASURED"

# --- 4. Integration with accounting.py ---

def test_accounting_includes_resource_usage():
    task_id = "t_meter_2"
    _make_task(task_id)
    
    with ResourceMeter("tool_execution", task_id=task_id) as m:
        pass
    record_step_usage(m.sample)
    
    get_global_rpc_counter().record("dummy_call")
    
    bd = aggregate_task_costs(task_id)
    
    assert bd.resource_usage is not None
    assert bd.resource_usage.tool_execution_count == 1
    # Global RPC counter includes the dummy call
    assert bd.resource_usage.rpc_call_count >= 1
    
    # Financial fields remain UNMEASURED
    assert bd.measured_infrastructure_cost_usd is None
    assert bd.measured_rpc_cost_usd is None
    assert any("infrastructure" in c for c in bd.unmeasured_costs)
    
# --- 5. Phase 5B Regression (Read-only Listener) ---

def test_listener_rpc_calls_metered_but_read_only():
    from payment_service.listener import _rpc_get_signatures_for_address
    
    # We shouldn't actually call the real RPC in a unit test if it reaches the network
    # So we'll mock the internal transport (L-7: the listener's RPC goes through
    # security.network.urlopen_no_redirect, which never follows redirects)
    with patch("payment_service.listener.urlopen_no_redirect") as mock_urlopen:
        mock_urlopen.return_value.__enter__.return_value.read.return_value = b'{"result": []}'
        
        c_before = get_global_rpc_counter().total_calls()
        _rpc_get_signatures_for_address("dummy_address", "http://dummy", limit=1)
        c_after = get_global_rpc_counter().total_calls()
        
        assert c_after > c_before
        
        # Verify no signing logic is executed during this read operation
        import payment_service.listener as listener
        import inspect
        src = inspect.getsource(listener)
        assert "sign_transaction" not in src

# --- 6. Security & Broadcast Capability ---

def test_zero_broadcast_capability_in_metering():
    import metering.resource_meter
    import metering.persistence
    import metering.rpc_counter
    import inspect
    
    for mod in [metering.resource_meter, metering.persistence, metering.rpc_counter]:
        src = inspect.getsource(mod)
        for banned in ["sendTransaction", "sendRawTransaction", "sign_transaction", "Keypair"]:
            assert banned not in src, f"SECURITY: '{banned}' found in {mod.__name__}"
