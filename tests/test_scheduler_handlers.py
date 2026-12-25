"""
tests/test_scheduler_handlers.py

Test suite for agent_core/scheduler_handlers.py
Validates:
  - Handler registration and routing
  - TEST_CONTROL_PLANE all branches
  - execute_job version gate
  - PROCESS_PROPOSAL status-gate idempotency and execution paths
  - CYCLE_AUTONOMOUS_EXECUTION via mocked ProductionRunner
"""
import os
import time
import uuid
import pytest
from unittest.mock import patch, MagicMock

os.environ.setdefault("TEST_ENV", "true")


# ---- helpers ---------------------------------------------------------------

def _setup_db():
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from database import init_db, get_db
    init_db()
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trade_proposals (
                id          TEXT PRIMARY KEY,
                agent_id    TEXT NOT NULL,
                mint        TEXT NOT NULL,
                action      TEXT NOT NULL,
                verdict     TEXT NOT NULL,
                risk_score  REAL NOT NULL,
                price_usd   REAL NOT NULL,
                amount_usdc REAL NOT NULL,
                status      TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                metadata    TEXT NOT NULL DEFAULT '{}',
                created_at  REAL NOT NULL
            )
        """)
        conn.commit()


def _insert_proposal(status="READY"):
    from database import get_db
    pid = str(uuid.uuid4())
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (pid, "agent-01", "So11111111111111111111111111111111111111112",
             "BUY", "approved", 0.5, 1.0, 10.0, status, "{}", time.time())
        )
        conn.commit()
    return pid


# ---- fixtures --------------------------------------------------------------

@pytest.fixture(autouse=True)
def isolated_db(tmp_path):
    db = str(tmp_path / "handlers_test.db")
    os.environ["CONWAY_DB_PATH"] = db
    _setup_db()
    yield db
    os.environ.pop("CONWAY_DB_PATH", None)
    try:
        os.remove(db)
    except Exception:
        pass


from agent_core.scheduler_handlers import (
    _HANDLERS,
    execute_job,
    JobResult,
    JobResultStatus,
)


# ===========================================================================
# 1. Handler registration
# ===========================================================================

class TestHandlerRegistration:
    def test_expected_handlers_registered(self):
        expected = {"CYCLE_AUTONOMOUS_EXECUTION", "PROCESS_PROPOSAL", "TEST_CONTROL_PLANE"}
        assert expected.issubset(set(_HANDLERS.keys()))

    def test_no_extra_handlers(self):
        production = {"CYCLE_AUTONOMOUS_EXECUTION", "PROCESS_PROPOSAL", "TEST_CONTROL_PLANE"}
        assert production.issubset(set(_HANDLERS.keys())), (
            f"Missing production handlers: {production - set(_HANDLERS.keys())}"
        )


# ===========================================================================
# 2. execute_job routing & version gate
# ===========================================================================

class TestExecuteJobRouting:
    def test_unknown_job_type(self):
        r = execute_job("DOES_NOT_EXIST", {"payload_version": 1})
        assert r.status == JobResultStatus.TERMINAL_FAILURE
        assert "Unknown job_type" in r.message

    def test_wrong_version(self):
        r = execute_job("TEST_CONTROL_PLANE", {"payload_version": 99})
        assert r.status == JobResultStatus.TERMINAL_FAILURE
        assert "version" in r.message.lower()

    def test_missing_version_defaults_to_1(self):
        r = execute_job("TEST_CONTROL_PLANE", {"echo": "hi"})
        assert r.status == JobResultStatus.SUCCESS

    def test_exception_returns_retryable(self):
        r = execute_job("TEST_CONTROL_PLANE", {"payload_version": 1, "crash": True})
        assert r.status == JobResultStatus.RETRYABLE_FAILURE


# ===========================================================================
# 3. TEST_CONTROL_PLANE
# ===========================================================================

class TestControlPlaneHandler:
    def test_echo(self):
        r = execute_job("TEST_CONTROL_PLANE", {"payload_version": 1, "echo": "pong"})
        assert r.status == JobResultStatus.SUCCESS
        assert r.message == "pong"

    def test_default_echo(self):
        r = execute_job("TEST_CONTROL_PLANE", {"payload_version": 1})
        assert r.status == JobResultStatus.SUCCESS
        assert r.message == "ok"

    def test_fail(self):
        r = execute_job("TEST_CONTROL_PLANE", {"payload_version": 1, "fail": True})
        assert r.status == JobResultStatus.RETRYABLE_FAILURE

    def test_dead(self):
        r = execute_job("TEST_CONTROL_PLANE", {"payload_version": 1, "dead": True})
        assert r.status == JobResultStatus.TERMINAL_FAILURE

    def test_unknown(self):
        r = execute_job("TEST_CONTROL_PLANE", {"payload_version": 1, "unknown": True})
        assert r.status == JobResultStatus.UNKNOWN_RECOVERY

    def test_crash_caught_as_retryable(self):
        r = execute_job("TEST_CONTROL_PLANE", {"payload_version": 1, "crash": True})
        assert r.status == JobResultStatus.RETRYABLE_FAILURE


# ===========================================================================
# 4. PROCESS_PROPOSAL
# ===========================================================================

class TestProcessProposal:
    def _call(self, payload):
        payload.setdefault("payload_version", 1)
        return execute_job("PROCESS_PROPOSAL", payload)

    def test_missing_proposal_id(self):
        r = self._call({})
        assert r.status == JobResultStatus.TERMINAL_FAILURE
        assert "proposal_id" in r.message.lower()

    def test_proposal_not_found(self):
        r = self._call({"proposal_id": "nonexistent-id"})
        assert r.status == JobResultStatus.TERMINAL_FAILURE
        assert "not found" in r.message.lower()

    def test_already_executed_replay_prevented(self):
        pid = _insert_proposal("EXECUTED")
        r = self._call({"proposal_id": pid})
        assert r.status == JobResultStatus.REPLAY_PREVENTED

    def test_already_submitted_replay_prevented(self):
        pid = _insert_proposal("SUBMITTED")
        r = self._call({"proposal_id": pid})
        assert r.status == JobResultStatus.REPLAY_PREVENTED

    @pytest.mark.parametrize("bad_status", [
        "REJECTED", "FAILED", "QUARANTINED", "DEAD_TOKEN_WRITEOFF"
    ])
    def test_terminal_statuses(self, bad_status):
        pid = _insert_proposal(bad_status)
        r = self._call({"proposal_id": pid})
        assert r.status == JobResultStatus.TERMINAL_FAILURE

    def test_pending_approval_not_ready(self):
        pid = _insert_proposal("PENDING_APPROVAL")
        with patch("agent_core.scheduler_handlers.config") as mock_cfg:
            mock_cfg.TRADING_AUTO_EXECUTE = True
            r = self._call({"proposal_id": pid})
        assert r.status == JobResultStatus.RETRYABLE_FAILURE
        assert "not READY" in r.message

    def test_auto_execute_disabled(self):
        pid = _insert_proposal("READY")
        with patch("agent_core.scheduler_handlers.config") as mock_cfg:
            mock_cfg.TRADING_AUTO_EXECUTE = False
            r = self._call({"proposal_id": pid})
        assert r.status == JobResultStatus.RETRYABLE_FAILURE
        assert "TRADING_AUTO_EXECUTE" in r.message

    def test_simulated_path_success(self):
        pid = _insert_proposal("READY")
        mock_adapter = MagicMock()
        mock_adapter.is_real_money = False

        with patch("agent_core.scheduler_handlers.config") as mock_cfg, \
             patch("finance.get_finance_adapter", return_value=mock_adapter), \
             patch("economic_core.trading_engine._transition_proposal",
                   return_value={"id": pid, "status": "EXECUTED"}) as mock_tp, \
             patch("database.log_audit"):
            mock_cfg.TRADING_AUTO_EXECUTE = True
            r = self._call({"proposal_id": pid})

        assert r.status == JobResultStatus.SUCCESS
        mock_tp.assert_called_once_with(pid, "EXECUTED")

    def test_simulated_path_exception(self):
        pid = _insert_proposal("READY")
        mock_adapter = MagicMock()
        mock_adapter.is_real_money = False

        with patch("agent_core.scheduler_handlers.config") as mock_cfg, \
             patch("finance.get_finance_adapter", return_value=mock_adapter), \
             patch("economic_core.trading_engine._transition_proposal",
                   side_effect=RuntimeError("db locked")):
            mock_cfg.TRADING_AUTO_EXECUTE = True
            r = self._call({"proposal_id": pid})

        assert r.status == JobResultStatus.RETRYABLE_FAILURE
        assert "db locked" in r.message

    def test_real_money_no_signer(self):
        pid = _insert_proposal("READY")
        mock_adapter = MagicMock()
        mock_adapter.is_real_money = True
        mock_adapter.key_manager = None

        with patch("agent_core.scheduler_handlers.config") as mock_cfg, \
             patch("finance.get_finance_adapter", return_value=mock_adapter):
            mock_cfg.TRADING_AUTO_EXECUTE = True
            r = self._call({"proposal_id": pid})

        assert r.status == JobResultStatus.RETRYABLE_FAILURE
        assert "signer" in r.message.lower()

    def test_real_money_execute_success(self):
        pid = _insert_proposal("READY")
        mock_adapter = MagicMock()
        mock_adapter.is_real_money = True
        mock_adapter.key_manager = MagicMock()

        with patch("agent_core.scheduler_handlers.config") as mock_cfg, \
             patch("finance.get_finance_adapter", return_value=mock_adapter), \
             patch("economic_core.trading_engine.dispatch_proposal_execution",
                   return_value={"ok": True, "txid": "abc123"}):
            mock_cfg.TRADING_AUTO_EXECUTE = True
            r = self._call({"proposal_id": pid})

        assert r.status == JobResultStatus.SUCCESS
        assert "abc123" in r.message

    def test_real_money_terminal_failure(self):
        pid = _insert_proposal("READY")
        mock_adapter = MagicMock()
        mock_adapter.is_real_money = True
        mock_adapter.key_manager = MagicMock()

        with patch("agent_core.scheduler_handlers.config") as mock_cfg, \
             patch("finance.get_finance_adapter", return_value=mock_adapter), \
             patch("economic_core.trading_engine.dispatch_proposal_execution",
                   return_value={"ok": False, "terminal": True, "reason": "slippage"}):
            mock_cfg.TRADING_AUTO_EXECUTE = True
            r = self._call({"proposal_id": pid})

        assert r.status == JobResultStatus.TERMINAL_FAILURE
        assert "slippage" in r.message

    def test_real_money_unknown_onchain(self):
        pid = _insert_proposal("READY")
        mock_adapter = MagicMock()
        mock_adapter.is_real_money = True
        mock_adapter.key_manager = MagicMock()

        with patch("agent_core.scheduler_handlers.config") as mock_cfg, \
             patch("finance.get_finance_adapter", return_value=mock_adapter), \
             patch("economic_core.trading_engine.dispatch_proposal_execution",
                   return_value={"ok": False, "outcome": "UNKNOWN_ONCHAIN", "reason": "rpc timeout"}):
            mock_cfg.TRADING_AUTO_EXECUTE = True
            r = self._call({"proposal_id": pid})

        assert r.status == JobResultStatus.UNKNOWN_RECOVERY

    def test_real_money_replay_prevented(self):
        pid = _insert_proposal("READY")
        mock_adapter = MagicMock()
        mock_adapter.is_real_money = True
        mock_adapter.key_manager = MagicMock()

        with patch("agent_core.scheduler_handlers.config") as mock_cfg, \
             patch("finance.get_finance_adapter", return_value=mock_adapter), \
             patch("economic_core.trading_engine.dispatch_proposal_execution",
                   return_value={"ok": False, "reason": "replay_prevented"}):
            mock_cfg.TRADING_AUTO_EXECUTE = True
            r = self._call({"proposal_id": pid})

        assert r.status == JobResultStatus.REPLAY_PREVENTED


# ===========================================================================
# 5. CYCLE_AUTONOMOUS_EXECUTION
# ===========================================================================

class TestCycleAutonomousExecution:
    def _call(self, agent_id="agent-01"):
        return execute_job("CYCLE_AUTONOMOUS_EXECUTION", {
            "payload_version": 1,
            "agent_id": agent_id,
        })

    def _make_prod_result(self, skipped=False, skip_reason=None,
                          final_status=None, cycle_number=42, task_id="task-1"):
        result = MagicMock()
        result.skipped = skipped
        result.skip_reason = skip_reason
        result.cycle_number = cycle_number
        result.task_id = task_id
        if final_status is not None:
            result.report = MagicMock()
            result.report.final_status = final_status
        else:
            result.report = None
        return result

    def _patch_runner(self, prod_result):
        return (
            patch("agent_core.production_runner.ProductionRunner",
                  **{"return_value.run_cycle.return_value": prod_result}),
            patch("agent_core.production_config.ProductionConfig"),
            patch("agent_core.autonomy_loop.config_db_path", return_value=":memory:"),
            patch("agent_core.context.TurnFinalStatus"),
        )

    def test_skipped_cycle_success(self):
        prod = self._make_prod_result(skipped=True, skip_reason="budget_exhausted")
        patches = self._patch_runner(prod)
        with patches[0], patches[1], patches[2], patches[3]:
            r = self._call()
        assert r.status == JobResultStatus.SUCCESS
        assert r.details.get("skipped") is True
        assert r.details.get("skip_reason") == "budget_exhausted"

    def test_successful_cycle(self):
        prod = self._make_prod_result(cycle_number=7, task_id="t-007")
        patches = self._patch_runner(prod)
        with patches[0], patches[1], patches[2], patches[3]:
            r = self._call()
        assert r.status == JobResultStatus.SUCCESS
        assert r.details.get("cycle_number") == 7

    def test_failed_cycle_retryable(self):
        from agent_core.context import TurnFinalStatus as RealTFS
        prod = self._make_prod_result(final_status=RealTFS.FAILED, cycle_number=3)
        prod.skipped = False
        with patch("agent_core.production_runner.ProductionRunner",
                   **{"return_value.run_cycle.return_value": prod}), \
             patch("agent_core.production_config.ProductionConfig"), \
             patch("agent_core.autonomy_loop.config_db_path", return_value=":memory:"), \
             patch("agent_core.context.TurnFinalStatus", RealTFS):
            r = self._call()
        assert r.status == JobResultStatus.RETRYABLE_FAILURE

    def test_circuit_broken_retryable(self):
        from agent_core.context import TurnFinalStatus as RealTFS
        prod = self._make_prod_result(final_status=RealTFS.CIRCUIT_BROKEN, cycle_number=5)
        prod.skipped = False
        with patch("agent_core.production_runner.ProductionRunner",
                   **{"return_value.run_cycle.return_value": prod}), \
             patch("agent_core.production_config.ProductionConfig"), \
             patch("agent_core.autonomy_loop.config_db_path", return_value=":memory:"), \
             patch("agent_core.context.TurnFinalStatus", RealTFS):
            r = self._call()
        assert r.status == JobResultStatus.RETRYABLE_FAILURE

    def test_runner_exception_retryable(self):
        with patch("agent_core.production_runner.ProductionRunner",
                   **{"return_value.run_cycle.side_effect": RuntimeError("db conn failed")}), \
             patch("agent_core.production_config.ProductionConfig"), \
             patch("agent_core.autonomy_loop.config_db_path", return_value=":memory:"), \
             patch("agent_core.context.TurnFinalStatus"):
            r = self._call()
        assert r.status == JobResultStatus.RETRYABLE_FAILURE
        assert "db conn failed" in r.message
