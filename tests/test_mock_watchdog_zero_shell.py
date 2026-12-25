"""
Tests for Zero PowerShell / External Process in MOCK mode for the watchdog.
"""
import sys
from unittest.mock import patch, MagicMock
import pytest

from scripts import watchdog as wd
from agent_core import process_gate as pg

class MockTime:
    def __init__(self, start=100.0, step=5.0):
        self.t = start
        self.step = step
    def __call__(self):
        self.t += self.step
        return self.t

def test_mock_kill_stale_gateway_zero_powershell():
    """1. MOCK + kill_stale_gateway -> zero PowerShell."""
    with patch.object(pg, 'is_mock_mode', return_value=True):
        with patch('subprocess.run') as mock_run:
            wd.kill_stale_gateway()
            mock_run.assert_not_called()

def test_mock_kill_stale_server_zero_powershell():
    """2. MOCK + kill_stale_server -> zero PowerShell."""
    with patch.object(pg, 'is_mock_mode', return_value=True):
        with patch('subprocess.run') as mock_run:
            wd.kill_stale_server()
            mock_run.assert_not_called()

def test_mock_kill_stale_signer_zero_powershell():
    """3. MOCK + kill_stale_signer -> zero PowerShell."""
    with patch.object(pg, 'is_mock_mode', return_value=True):
        with patch('subprocess.run') as mock_run:
            wd.kill_stale_signer()
            mock_run.assert_not_called()

def test_mock_restart_gateway_zero_powershell():
    """4. MOCK + restart_gateway -> zero PowerShell/subprocess."""
    with patch.object(pg, 'is_mock_mode', return_value=True):
        with patch('subprocess.run') as mock_run, patch('subprocess.Popen') as mock_popen:
            with patch('scripts.watchdog.wait_port_free', return_value=False):
                with patch('time.sleep'):
                    with patch('time.time', side_effect=MockTime(100.0, 5.0)):
                        with patch('scripts.watchdog.gateway_healthy', return_value=False):
                            wd.restart_gateway()
            mock_run.assert_not_called()
            mock_popen.assert_not_called()

def test_mock_stale_pid_zero_external_process():
    """5. MOCK + stale PID -> zero external process (no WMI/Stop-Process)."""
    with patch.object(pg, 'is_mock_mode', return_value=True):
        with patch('subprocess.run') as mock_run:
            wd.kill_stale_server()
            mock_run.assert_not_called()

def test_mock_gateway_crash_backoff_sem_shell():
    """6. MOCK + gateway crash -> backoff sem shell."""
    wd._gateway_consecutive_fails = 0
    wd._gateway_backoff_until = 0.0
    with patch.object(pg, 'is_mock_mode', return_value=True):
        with patch('subprocess.run') as mock_run, patch('subprocess.Popen') as mock_popen:
            with patch('scripts.watchdog.wait_port_free'):
                with patch('time.sleep'):
                    # To simulate a quick crash, step time very slowly
                    with patch('time.time', side_effect=MockTime(100.0, 1.0)):
                        with patch('scripts.watchdog.gateway_healthy', return_value=False):
                            res = wd.restart_gateway()
                            assert res is False
                            assert wd._gateway_consecutive_fails == 1
                            # 60s backoff (start + step + ... it will be around 104 + 60)
                            assert wd._gateway_backoff_until > 100.0
                            mock_run.assert_not_called()
                            mock_popen.assert_not_called()

def test_devnet_cleanup_comportamento_existente_preservado():
    """7. DEVNET + cleanup -> comportamento existente preservado."""
    with patch.object(pg, 'is_mock_mode', return_value=False):
        with patch.dict('sys.modules', {'psutil': None}):
            with patch('subprocess.run') as mock_run:
                wd.kill_stale_server()
                mock_run.assert_called_once()
                args = mock_run.call_args[0][0]
                assert args[0] == "powershell"

def test_mainnet_cleanup_comportamento_existente_preservado():
    """8. MAINNET + cleanup -> comportamento existente preservado."""
    with patch.object(pg, 'is_mock_mode', return_value=False):
        with patch.dict('sys.modules', {'psutil': None}):
            with patch('subprocess.run') as mock_run:
                wd.kill_stale_gateway()
                mock_run.assert_called_once()
                args = mock_run.call_args[0][0]
                assert args[0] == "powershell"

def test_blocked_cleanup_nao_gera_retry_infinito():
    """9. blocked cleanup não gera retry infinito."""
    with patch.object(pg, 'is_mock_mode', return_value=True):
        try:
            wd.kill_stale_signer()
        except Exception as e:
            pytest.fail(f"kill_stale_signer raised an exception: {e}")

def test_watchdog_continua_funcional_apos_cleanup_bloqueado():
    """10. watchdog continua funcional após cleanup bloqueado."""
    with patch.object(pg, 'is_mock_mode', return_value=True):
        with patch('time.sleep'):
            with patch('time.time', side_effect=MockTime(100.0, 5.0)):
                with patch('scripts.watchdog.gateway_healthy', return_value=False):
                    with patch('scripts.watchdog.wait_port_free'):
                        res = wd.restart_gateway()
                        assert res is False
