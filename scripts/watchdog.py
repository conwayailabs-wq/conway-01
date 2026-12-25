"""
scripts/watchdog.py
===================
Conway server watchdog — keeps the autonomous agent alive 24/7.

Problem it solves: the server pair (uvicorn + worker) died silently and the
agent stopped learning for hours. An agent whose core thesis is "survive on
its own" cannot depend on an open terminal.

Behavior:
  - Probes GET /api/health every CHECK_INTERVAL seconds.
  - If unhealthy: kills stale main.py processes, restarts the server pair
    detached from this console, waits for recovery, logs everything.
  - Also supervises the remote signer (:8443) and — when the operator enabled
    it (GATEWAY_ENABLED) — the public storefront gateway (:8787), because an
    agent that cannot sign, or cannot be reached by paying clients, is dead
    while /api/health still reports it healthy.
  - Single-instance guard: binds a local lock port; a second instance exits.
  - Designed to be (re)started by a Windows Scheduled Task every 5 minutes —
    the lock makes overlapping runs harmless, so even the watchdog itself
    self-heals.

Usage:
    python scripts/watchdog.py            # run loop (foreground)
    pythonw scripts/watchdog.py           # run loop (no console window)

All actions are appended to watchdog.log (state changes only, no spam).
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / "venv" / "Scripts" / "python.exe"
if not PYTHON.exists():  # non-venv environments
    PYTHON = Path(sys.executable)

HEALTH_URL = "http://127.0.0.1:8000/api/health"
LOG_FILE = ROOT / "logs" / "watchdog.log"
LOCK_PORT = 8765  # localhost-only single-instance guard
CHECK_INTERVAL_S = 60
STARTUP_TIMEOUT_S = 90
HEARTBEAT_EVERY = 15  # log an "all good" line every N healthy checks (~15 min)

# Remote signer (:8443) — the agent's ONLY way to sign on-chain. When it is
# down every mainnet action fails with "connection refused" while /api/health
# still reports the API as perfectly healthy. Forensic 2026-09-17: the signer
# stopped at 09/Sep 20:44:59 and the watchdog reported "OK — healthy for N
# consecutive checks" for 8 days straight. So it is supervised with the same
# rigor as the server (and restarted, never just logged).
SIGNER_URL = "http://127.0.0.1:8443/"
SIGNER_PORT = 8443
SIGNER_SCRIPT = ROOT / "scripts" / "remote_signer_server.py"

# Survival guard: never spend compute/LLM cycles the wallet cannot pay for.
# The agent (and any child it sustains) must only be kept alive while the
# mainnet wallet holds at least this much SOL (gas) — read directly from the
# RPC because the API server is down when this decision is made.
WATCHDOG_MIN_SOL = float(os.getenv("WATCHDOG_MIN_SOL", "0.002"))
# SECURITY: Hardcoded allowlist to prevent RPC injection
MAINNET_RPC = "https://api.mainnet-beta.solana.com"

# Windows console suppression. This module is normally launched by the
# scheduled task through pythonw.exe — i.e. with NO console of its own. A
# console-less parent hands every console child it spawns (powershell probes
# here) a BRAND NEW VISIBLE console window unless CREATE_NO_WINDOW is asked
# for, which is why PowerShell windows piled up on the operator's desktop at
# every supervised restart. DETACHED_PROCESS (used below) already implies "no
# window"; the powershell probes need the flag explicitly. 0 = no-op off Windows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_lock_socket: socket.socket | None = None


def _env_value(key: str) -> str:
    """Read-only lookup of KEY in .secrets/.env (no config import).

    The watchdog must never depend on the app's import graph: when the server
    is down, importing it is exactly what it cannot afford.
    """
    try:
        env_file = ROOT / ".secrets" / ".env"
        for line in env_file.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith(f"{key}="):
                return stripped.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _env_flag(key: str) -> bool:
    """Flag lookup: PROCESS ENV WINS, then .secrets/.env.

    Same precedence as config.py (``load_dotenv(override=False)``), so an
    operator or a test can pin a flag without editing the secrets file.
    """
    raw = os.getenv(key)
    if raw is None:
        raw = _env_value(key)
    return raw.strip().lower() == "true"


def _config_value(key: str) -> str:
    """Lookup key from process env, .secrets/.env, then .env (read-only)."""
    raw = os.getenv(key)
    if raw is not None and raw.strip():
        return raw.strip()
    val = _env_value(key)
    if val:
        return val
    try:
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith(f"{key}="):
                return stripped.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _reverse_tunnel_enabled() -> bool:
    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("TEST_ENV", "").strip().lower() == "true":
        return False
    return (
        _config_value("CONWAY_VPS_EDGE_PROXY").strip().lower() == "true"
        and bool(_config_value("CONWAY_VPS_P2POOL_HOST").strip())
    )


def _read_local_head_sha() -> str:
    """Fast local HEAD commit SHA lookup without spawning git when unpacked."""
    git_dir = ROOT / ".git"
    try:
        head_raw = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head_raw.startswith("ref: "):
            ref_path = git_dir / head_raw[5:].strip()
            if ref_path.is_file():
                return ref_path.read_text(encoding="utf-8").strip()
        elif len(head_raw) >= 40:
            return head_raw
    except OSError:
        pass
    try:
        res = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            creationflags=NO_WINDOW,
            timeout=10,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def _vps_git_sync_worker() -> None:
    """Failsafe background sync: whenever local HEAD changes, push main to VPS remote."""
    vps_host = _config_value("CONWAY_VPS_P2POOL_HOST").strip()
    if not vps_host:
        return
    marker_file = ROOT / "data" / "vps_synced_commit.txt"
    vps_url = f"ssh://{vps_host}/var/lib/conway-repo.git"
    last_failed_sha = ""
    last_attempt_at = 0.0
    while not _tunnel_stop_event.is_set():
        try:
            head_sha = _read_local_head_sha()
            synced_sha = ""
            try:
                if marker_file.is_file():
                    synced_sha = marker_file.read_text(encoding="utf-8").strip()
            except OSError:
                synced_sha = ""
            now = time.time()
            if head_sha and head_sha != synced_sha:
                if head_sha != last_failed_sha or (now - last_attempt_at) >= 120.0:
                    last_attempt_at = now
                    res = subprocess.run(
                        ["git", "-C", str(ROOT), "push", vps_url, f"{head_sha}:refs/heads/main"],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        creationflags=NO_WINDOW,
                        timeout=45,
                        check=False,
                    )
                    if res.returncode == 0:
                        marker_file.parent.mkdir(parents=True, exist_ok=True)
                        marker_file.write_text(head_sha, encoding="utf-8")
                        last_failed_sha = ""
                        log(f"VPS auto-sync OK: {head_sha[:7]} -> {vps_url}")
                    else:
                        last_failed_sha = head_sha
                        err_msg = (res.stderr or res.stdout or "").strip().splitlines()
                        tail = err_msg[-1][:140] if err_msg else f"rc={res.returncode}"
                        log(f"VPS auto-sync retry pending for {head_sha[:7]} ({tail})")
        except Exception as exc:
            log(f"VPS auto-sync error: {exc!r}")
        _tunnel_stop_event.wait(30.0)


_tunnel_stop_event = threading.Event()
_tunnel_proc: subprocess.Popen[bytes] | None = None
_tunnel_proc_lock = threading.Lock()


def _cleanup_stale_reverse_tunnels() -> None:
    """Terminate orphan ssh.exe processes forwarding 127.0.0.1:18788."""
    try:
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process -Filter \"Name='ssh.exe'\" "
                "| Where-Object { $_.CommandLine -like '*127.0.0.1:18788:127.0.0.1:*' } "
                "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
            timeout=10,
            check=False,
        )
    except Exception:
        pass


def _reverse_tunnel_worker() -> None:
    global _tunnel_proc
    vps_host = _config_value("CONWAY_VPS_P2POOL_HOST")
    if not vps_host:
        return
    _cleanup_stale_reverse_tunnels()
    log(f"VPS reverse tunnel supervisor active (127.0.0.1:18788 -> 127.0.0.1:{GATEWAY_PORT} via {vps_host})")
    consecutive_fails = 0
    while not _tunnel_stop_event.is_set():
        cmd = [
            "ssh",
            "-N",
            "-T",
            "-o", "BatchMode=yes",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=3",
            "-o", "TCPKeepAlive=yes",
            "-o", "ConnectTimeout=10",
            "-R", f"127.0.0.1:18788:127.0.0.1:{GATEWAY_PORT}",
            vps_host,
        ]
        started_at = time.time()
        err_tail = ""
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=NO_WINDOW,
            )
            with _tunnel_proc_lock:
                _tunnel_proc = proc
            _, err_bytes = proc.communicate()
            err_tail = (err_bytes or b"").decode("utf-8", errors="replace").strip().splitlines()[-1] if err_bytes else ""
            rc = proc.returncode
        except Exception as exc:
            rc = -1
            err_tail = repr(exc)
        finally:
            with _tunnel_proc_lock:
                _tunnel_proc = None

        if _tunnel_stop_event.is_set():
            break

        uptime = time.time() - started_at
        if uptime >= 60.0:
            consecutive_fails = 0
            log(f"VPS reverse tunnel disconnected after {int(uptime)}s (rc={rc}); reconnecting in 3s...")
            _tunnel_stop_event.wait(3.0)
        else:
            consecutive_fails += 1
            delay = min(30.0, 5.0 * consecutive_fails)
            if consecutive_fails in (1, 3) or consecutive_fails % 10 == 0:
                log(f"VPS reverse tunnel retry #{consecutive_fails} in {int(delay)}s (rc={rc}, detail={err_tail[:140]})")
            _tunnel_stop_event.wait(delay)


def _signer_pubkey() -> str:
    """Read-only: the mainnet wallet pubkey from .secrets/.env."""
    return _env_value("MAINNET_SIGNER_PUBKEY")


def gateway_enabled() -> bool:
    """True when the operator turned the public storefront gateway on."""
    return _env_flag("GATEWAY_ENABLED")


# Phase PUB-1 — the public storefront gateway (:8787) is the ONLY revenue
# surface. It is a separate process (scripts/run_gateway.py); until 2026-09-18
# it was started by hand, so a crash or a reboot silently killed every paid
# route while /api/health still reported a perfectly healthy agent — the same
# blind spot that hid the 8-day signer outage. When GATEWAY_ENABLED=true it is
# supervised like the server and the signer.
GATEWAY_SCRIPT = ROOT / "scripts" / "run_gateway.py"
GATEWAY_PORT = int(_env_value("GATEWAY_PORT") or "8787")
# Dedicated local liveness probe handled by the gateway itself (never depends on :8000):
# a restarting admin server must not trick the watchdog into killing a healthy gateway.
GATEWAY_PROBE_URL = f"http://127.0.0.1:{GATEWAY_PORT}/__gateway_health"


def funds_ok() -> bool:
    """True iff the on-chain wallet holds >= WATCHDOG_MIN_SOL. Fail-open on
    RPC errors (an RPC outage must not kill the survival loop itself)."""
    pubkey = _signer_pubkey()
    if not pubkey:
        return True  # cannot prove poverty -> keep surviving
    try:
        import json as _json
        body = _json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "getBalance",
            "params": [pubkey],
        }).encode()
        req = urllib.request.Request(
            MAINNET_RPC, data=body, headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            lamports = _json.loads(resp.read())["result"]["value"]
        return (lamports / 1e9) >= WATCHDOG_MIN_SOL
    except Exception:  # noqa: BLE001 - fail-open, logged
        return True


def rental_verdict() -> dict:
    """Read the creator-rent verdict from agent_core.rental.

    Real death, not simulated: the reference automaton pays its VM with USDC
    and dies when the balance hits zero. Here `agent_core/rental.py` accrues
    the creator's invoice from ledger truth (COMPLETED, non-simulated
    OWNER_PROFIT_WITHDRAWAL inside the window) and THIS watchdog is the hand
    that enforces it — past the grace period it stops restarting the server.

    FAIL-OPEN on every doubt: import/read failure returns {} (never dead),
    because killing is the dangerous action and an unreadable invoice must
    never kill the agent.
    """
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from agent_core.rental import get_rental_status

        verdict = get_rental_status()
        return verdict if isinstance(verdict, dict) else {}
    except Exception as exc:  # noqa: BLE001 - fail-open, never kill on doubt
        log(f"WARN rental_verdict unavailable ({type(exc).__name__}) — treating as alive")
        return {}


def rental_dead(verdict: dict) -> bool:
    """True only on a positively proven, enforced shortfall past grace."""
    return bool(verdict.get("enabled")) and bool(verdict.get("dead"))


_MAX_WATCHDOG_LOG_BYTES = 10 * 1024 * 1024


def log(message: str) -> None:
    """Append a timestamped line to the watchdog log with 10MB rotation."""
    try:
        os.makedirs(LOG_FILE.parent, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size >= _MAX_WATCHDOG_LOG_BYTES:
            rotated = LOG_FILE.with_name(f"{LOG_FILE.name}.1")
            if rotated.exists():
                rotated.unlink()
            LOG_FILE.replace(rotated)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {message}\n")
    except OSError:
        pass


def acquire_lock() -> bool:
    """Bind the lock port; False if another watchdog instance is running.

    On Windows, plain bind() allows double-binding the same port —
    SO_EXCLUSIVEADDRUSE is required for the lock to actually be exclusive.
    """
    global _lock_socket  # noqa: PLW0603
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(
                socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1
            )
        sock.bind(("127.0.0.1", LOCK_PORT))
        sock.listen(0)
        _lock_socket = sock
        return True
    except OSError:
        return False


VERSION_URL = "http://127.0.0.1:8000/api/version"
DEPLOYED_COMMIT_FILE = ROOT / "data" / "deployed_commit.txt"


def server_healthy(timeout_s: float = 15.0) -> bool:
    """True iff the API answers HTTP 200 AND expected components are not STALE."""
    data = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(HEALTH_URL, timeout=timeout_s) as resp:
                if resp.status != 200:
                    log(f"API UNHEALTHY: HTTP {resp.status}")
                    return False
                data = json.loads(resp.read().decode("utf-8"))
                break
        except Exception as exc:
            err_str = str(exc).lower()
            is_timeout = isinstance(exc, TimeoutError) or "timed out" in err_str
            if is_timeout and attempt == 0:
                time.sleep(3)
                continue
            log(f"API UNHEALTHY: Connection failed ({exc})")
            return False
    if data is None:
        return False
        
    # Phase 2G Step 4 Fix: Evaluate component staleness
    # The payload tells us if a component is EXPECTED to be active.
    
    # Scheduler
    sh = data.get("scheduler_health", {})
    sh_state = sh.get("state", "UNKNOWN")
    sh_expected = sh.get("expected_active", False)
    
    if sh_expected and sh_state == "STALE":
        log(f"SCHEDULER STALL DETECTED: Expected active but state is STALE (age={sh.get('age_s')}s)")
        return False
    elif not sh_expected and sh_state == "NOT_STARTED":
        # Logged at debug/trace level in a real system, here we can just pass
        pass

    # Autonomy Loop
    ah = data.get("autonomy_health", {})
    ah_state = ah.get("state", "UNKNOWN")
    ah_expected = ah.get("expected_active", False)
    
    if ah_expected and ah_state == "STALE":
        log(f"AUTONOMY STALL DETECTED: Expected active but state is STALE (age={ah.get('age_s')}s)")
        return False
        
    return True

# ── Scheduler liveness checks ──────────────────────
# (Removed old check_scheduler_health since server_healthy now fully evaluates it)


def verify_deployed_version() -> bool:
    """Compare live /api/version with data/deployed_commit.txt if present."""
    if not DEPLOYED_COMMIT_FILE.exists():
        return True
    try:
        raw = DEPLOYED_COMMIT_FILE.read_bytes()
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            expected = raw.decode("utf-16").strip()
        else:
            expected = raw.decode("utf-8-sig").strip()
        if not expected:
            return True
        with urllib.request.urlopen(VERSION_URL, timeout=5.0) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                actual = (data.get("git_commit") or data.get("deployed_commit") or "").strip()
                if actual and (actual.startswith(expected[:8]) or expected.startswith(actual[:8])):
                    return True
                log(f"WARN version mismatch: expected {expected[:8]}, got {actual[:8]}")
                return False
    except Exception as exc:
        log(f"WARN verify_deployed_version check failed: {exc}")
    return True


def _kill_port_listener(port: int, tool_name: str) -> None:
    """Terminate leftover process listening on ``port``.

    Uses psutil for instant, non-blocking kill (replaces the old PowerShell
    ``netstat`` probe that could hang for 20+ seconds on Windows).
    Falls back to PowerShell only when psutil is unavailable.
    """
    from agent_core.process_gate import assert_process_allowed
    _blocked = assert_process_allowed(
        tool_name=tool_name,
        caller="scripts.watchdog",
        command_class="powershell",
    )
    if _blocked is not None:
        log(f"MOCK_EXTERNAL_PROCESS_BLOCKED: {tool_name} skipped in MOCK mode")
        return

    # --- Fast path: psutil (no subprocess, no shell, no WMI, instant) ---
    try:
        import psutil
        killed: list[int] = []
        for conn in psutil.net_connections(kind="tcp"):
            if (
                conn.laddr
                and conn.laddr.port == port
                and conn.status in ("LISTEN", psutil.CONN_LISTEN)
                and conn.pid
            ):
                try:
                    psutil.Process(conn.pid).kill()
                    killed.append(conn.pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        if killed:
            log(f"{tool_name}: killed PIDs {killed} holding port {port} (psutil)")
        return
    except Exception as exc:
        log(f"WARN {tool_name} (psutil fallback to PS): {exc}")

    # --- Slow fallback: PowerShell with 10s timeout (was 20s) ---
    ps = (
        f"netstat -ano -p TCP | Select-String ':{port}\\s' | "
        "ForEach-Object { if ($_ -match '\\sLISTENING\\s+(\\d+)\\s*$') { "
        "Stop-Process -Id $Matches[1] -Force -ErrorAction SilentlyContinue } }"
    )
    try:
        subprocess.run(
            ["powershell", "-WindowStyle", "Hidden", "-NoProfile", "-Command", ps],
            capture_output=True,
            timeout=10,  # reduzido de 20s → 10s
            check=False,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"WARN {tool_name} (PS fallback) failed: {exc}")


def kill_stale_server() -> None:
    """Terminate leftover server process holding port 8000."""
    _kill_port_listener(8000, "kill_stale_server")


def wait_port_free(port: int = 8000, timeout_s: float = 10.0) -> bool:
    """Ensure port is released before attempting to bind/start new process."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                res = s.connect_ex(("127.0.0.1", port))
                if res != 0:
                    return True
        except OSError:
            return True
        time.sleep(0.5)
    return False


def _detached_creation_flags() -> int:
    """Return Windows creationflags for detached console-free child processes."""
    if NO_WINDOW and hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
        return subprocess.CREATE_NEW_PROCESS_GROUP | NO_WINDOW
    if hasattr(subprocess, "DETACHED_PROCESS"):
        return subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return 0


def start_server() -> None:
    """Start the server pair detached from this process (survives watchdog)."""
    os.makedirs(ROOT / "logs", exist_ok=True)
    flags = _detached_creation_flags()

    from agent_core.process_gate import assert_process_allowed
    _blocked = assert_process_allowed(
        tool_name="start_server",
        caller="scripts.watchdog",
        command_class="subprocess"
    )
    if _blocked is not None:
        log("MOCK_EXTERNAL_PROCESS_BLOCKED: start_server skipped in MOCK mode")
        return

    entry = "run_server.py" if (ROOT / "run_server.py").exists() else "main.py"
    with open(ROOT / "logs" / "server_out.log", "ab") as out, open(ROOT / "logs" / "server_err.log", "ab") as err:
        subprocess.Popen(
            [str(PYTHON), entry],
            cwd=str(ROOT),
            stdout=out,
            stderr=err,
            creationflags=flags,
            close_fds=True,
        )


def restart_server() -> bool:
    """Kill stale processes, wait for port release, start fresh, wait for recovery."""
    log("UNHEALTHY — restarting server")
    if not funds_ok():
        log(
            f"WALLET BELOW MINIMUM ({WATCHDOG_MIN_SOL} SOL) — not spawning "
            "server/children; agent must not work without funds. Waiting."
        )
        return False
    kill_stale_server()
    wait_port_free(8000, timeout_s=5.0)
    time.sleep(1)
    start_server()
    deadline = time.time() + STARTUP_TIMEOUT_S
    while time.time() < deadline:
        time.sleep(5)
        if server_healthy():
            if verify_deployed_version():
                log("RECOVERED — server healthy and version verified after restart")
            else:
                log("RECOVERED — server healthy (version warning logged)")
            return True
    log("ERROR — server still unhealthy after restart window")
    return False


def signer_healthy(timeout_s: float = 5.0) -> bool:
    """True iff the remote signer is SERVING on 127.0.0.1:8443.

    Uses the authenticated JSON-RPC ``health`` method when a signer token is
    configured (eliminating 1/min 401 log spam on signer_supervisor_err.log
    and verifying auth health end-to-end). Any HTTP answer below 500 still
    proves the listener is alive; only transport errors or 5xx mean DOWN.
    """
    try:
        token = _config_value("SIGNER_AUTH_TOKEN") or _config_value("MAINNET_SIGNER_TOKEN")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
            payload = b'{"jsonrpc":"2.0","id":1,"method":"pq_identity"}'
        else:
            payload = b"{}"
        req = urllib.request.Request(SIGNER_URL, method="POST", data=payload, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                return resp.status < 500
        except urllib.error.HTTPError as exc:
            return exc.code < 500  # 401/400/405 = serving; 5xx = broken
    except (urllib.error.URLError, OSError, ValueError):
        return False


def kill_stale_signer() -> None:
    """Terminate leftover signer process holding :8443."""
    _kill_port_listener(SIGNER_PORT, "kill_stale_signer")


_signer_consecutive_fails: int = 0
_signer_backoff_until: float = 0.0
_SIGNER_BACKOFF_S = [60, 120, 300, 600, 1800]


def _rotate_log_if_large(path: Path, max_bytes: int = 10 * 1024 * 1024) -> None:
    try:
        if path.is_file() and path.stat().st_size >= max_bytes:
            backup = path.with_name(f"{path.name}.1")
            if backup.is_file():
                backup.unlink()
            path.replace(backup)
    except OSError:
        pass


def _signer_secrets_isolated(secrets_dir: Path) -> bool:
    """Return True when secrets_dir exists but current user lacks read access (Option B ACL)."""
    try:
        if not secrets_dir.exists():
            return False
        for name in ("signer.key", "signer_pq_transport.json"):
            candidate = secrets_dir / name
            try:
                with open(candidate, "rb"):
                    pass
            except PermissionError:
                return True
            except FileNotFoundError:
                continue
        return False
    except PermissionError:
        return True


def start_signer():
    """Start the remote signer detached, with honest logs.

    No secret is passed here: the signer auto-discovers its key and bearer
    token (CONWAY_SECRETS_DIR / C:\\conway-secrets). The watchdog must never
    touch private key material.
    Returns subprocess.Popen on launch, None if blocked in mock mode, or False
    when Option B ACL blocks this non-privileged user from reading secrets.
    """
    os.makedirs(ROOT / "logs", exist_ok=True)
    flags = _detached_creation_flags()

    from agent_core.process_gate import assert_process_allowed
    _blocked = assert_process_allowed(
        tool_name="start_signer",
        caller="scripts.watchdog",
        command_class="subprocess"
    )
    if _blocked is not None:
        log("MOCK_EXTERNAL_PROCESS_BLOCKED: start_signer skipped in MOCK mode")
        return None

    secrets_dir = Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets")
    if _signer_secrets_isolated(secrets_dir):
        log(
            "SIGNER ACL ISOLATION — current user cannot read C:\\conway-secrets; "
            "skipping :8443 spawn (must run under elevated/SYSTEM/conway-signer supervisor)"
        )
        return False

    env = os.environ.copy()
    if secrets_dir.exists():
        key_path = secrets_dir / "signer.key"
        policy_path = secrets_dir / "signer_policy.json"
        state_replay = secrets_dir / "signer-state" / "replay.db"
        replay_path = state_replay if state_replay.parent.exists() else (secrets_dir / "replay.db")
        pq_path = secrets_dir / "signer_pq_transport.json"
        if not env.get("SIGNER_KEY_FILE") and key_path.exists():
            env["SIGNER_KEY_FILE"] = str(key_path)
        if not env.get("SIGNER_POLICY_FILE") and policy_path.exists():
            env["SIGNER_POLICY_FILE"] = str(policy_path)
        if not env.get("SIGNER_REPLAY_DB"):
            env["SIGNER_REPLAY_DB"] = str(replay_path)
        if not env.get("SIGNER_DEV_ALLOW_ADMIN_ACL") and env.get("SIGNER_POLICY_FILE"):
            env["SIGNER_DEV_ALLOW_ADMIN_ACL"] = "true"
        if not env.get("SIGNER_PQ_TRANSPORT_KEY_FILE") and pq_path.exists():
            env["SIGNER_PQ_TRANSPORT_KEY_FILE"] = str(pq_path)
    if not env.get("SIGNER_PQ_TRANSPORT_REQUIRED") and _env_flag("MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED"):
        env["SIGNER_PQ_TRANSPORT_REQUIRED"] = "true"

    out_log = ROOT / "logs" / "signer_out.log"
    err_log = ROOT / "logs" / "signer_err.log"
    _rotate_log_if_large(out_log)
    _rotate_log_if_large(err_log)
    with open(out_log, "ab") as out, open(err_log, "ab") as err:
        return subprocess.Popen(
            [str(PYTHON), str(SIGNER_SCRIPT)],
            cwd=str(ROOT),
            env=env,
            stdout=out,
            stderr=err,
            creationflags=flags,
            close_fds=True,
        )


def restart_signer() -> bool:
    """Bring :8443 back. Returns True only when the signer is provably serving."""
    global _signer_consecutive_fails, _signer_backoff_until

    log("SIGNER DOWN — restarting remote signer (:8443); agent CANNOT sign until it is up")
    kill_stale_signer()
    time.sleep(1)
    proc = start_signer()
    if proc is False:
        _signer_consecutive_fails += 1
        idx = min(_signer_consecutive_fails - 1, len(_SIGNER_BACKOFF_S) - 1)
        _signer_backoff_until = time.time() + _SIGNER_BACKOFF_S[idx]
        return False

    deadline = time.time() + STARTUP_TIMEOUT_S
    while time.time() < deadline:
        time.sleep(3)
        if signer_healthy():
            log(f"SIGNER RECOVERED — serving on 127.0.0.1:{SIGNER_PORT}")
            _signer_consecutive_fails = 0
            _signer_backoff_until = 0.0
            return True
        if isinstance(proc, _POPEN_TYPE) and proc.poll() is not None:
            _signer_consecutive_fails += 1
            idx = min(_signer_consecutive_fails - 1, len(_SIGNER_BACKOFF_S) - 1)
            _signer_backoff_until = time.time() + _SIGNER_BACKOFF_S[idx]
            log(f"ERROR — signer exited on init; backing off {_SIGNER_BACKOFF_S[idx]}s")
            return False

    _signer_consecutive_fails += 1
    idx = min(_signer_consecutive_fails - 1, len(_SIGNER_BACKOFF_S) - 1)
    _signer_backoff_until = time.time() + _SIGNER_BACKOFF_S[idx]
    log(
        "ERROR — signer still down after the restart window; check "
        "logs/signer_err.log and that CONWAY_SECRETS_DIR holds signer.key"
    )
    return False


def gateway_healthy(timeout_s: float = 10.0) -> bool:
    """True iff the gateway SERVES an allowlisted route on 127.0.0.1:8787.

    Same reasoning as signer_healthy: any answer below 500 proves a live
    listener (a 403 is policy working, not an outage), so a blocked route never
    triggers a restart. Only a transport error or a 5xx means DOWN.
    """
    try:
        with urllib.request.urlopen(GATEWAY_PROBE_URL, timeout=timeout_s) as resp:
            return resp.status < 500
    except urllib.error.HTTPError as exc:
        return exc.code < 500  # 403/404 = serving, blocked by policy
    except (urllib.error.URLError, OSError, ValueError):
        return False


def kill_stale_gateway() -> None:
    """Terminate leftover gateway process holding GATEWAY_PORT."""
    _kill_port_listener(GATEWAY_PORT, "kill_stale_gateway")


def start_gateway():
    """Start the gateway detached; returns the Popen (None when blocked).

    Launched through scripts/run_gateway.py so the gateway reads ONE source of
    truth (config.py -> .secrets/.env) and refuses to start against a dead
    upstream — the same gate the operator would get by hand.
    """
    os.makedirs(ROOT / "logs", exist_ok=True)
    flags = _detached_creation_flags()

    from agent_core.process_gate import assert_process_allowed
    _blocked = assert_process_allowed(
        tool_name="start_gateway",
        caller="scripts.watchdog",
        command_class="subprocess"
    )
    if _blocked is not None:
        log("MOCK_EXTERNAL_PROCESS_BLOCKED: start_gateway skipped in MOCK mode")
        return None

    with open(ROOT / "logs" / "gateway_out.log", "ab") as out, open(ROOT / "logs" / "gateway_err.log", "ab") as err:
        return subprocess.Popen(
            [str(PYTHON), str(GATEWAY_SCRIPT)],
            cwd=str(ROOT),
            stdout=out,
            stderr=err,
            creationflags=flags,
            close_fds=True,
        )


# Real Popen class captured at import: tests may patch subprocess.Popen with a
# mock, which is not a valid isinstance() target.
_POPEN_TYPE = subprocess.Popen

# Gateway consecutive-failure counter + backoff state.
# Module-level so it persists across run_loop iterations.
_gateway_consecutive_fails: int = 0
_gateway_backoff_until: float = 0.0
# Backoff schedule (seconds): [60, 120, 300, 600, 1800, 1800, ...]
_GATEWAY_BACKOFF_S = [60, 120, 300, 600, 1800]
# How many consecutive quick crashes (<5s) before we stop retrying and just
# wait for the operator to fix the config.
_GATEWAY_CRASH_THRESHOLD = 3


def restart_gateway() -> bool:
    """Bring :8787 back. True only when the gateway is provably serving.

    No funds gate here (unlike restart_server): the gateway never signs and
    never spends — it only brokers already-priced requests, so a broke wallet is
    no reason to keep the storefront dark.

    HOTFIX 2026-09-24: added crash detection + exponential backoff.
    A gateway that crashes at import time (e.g. NetworkPolicyError in
    config.py) used to cause an infinite PowerShell-timeout loop every 60s.
    Now: if the gateway dies within 5s of startup it counts as a crash;
    after _GATEWAY_CRASH_THRESHOLD crashes the backoff grows to prevent
    the PowerShell-timeout storm.
    """
    global _gateway_consecutive_fails, _gateway_backoff_until

    log(f"GATEWAY DOWN — restarting public storefront (:{GATEWAY_PORT}); "
        "paid routes are unreachable until it is up")
    kill_stale_gateway()
    wait_port_free(GATEWAY_PORT, timeout_s=12.0)
    time.sleep(2)
    start_time = time.time()
    proc = start_gateway()
    deadline = time.time() + STARTUP_TIMEOUT_S
    while time.time() < deadline:
        time.sleep(5)
        if gateway_healthy():
            log(f"GATEWAY RECOVERED — serving on 127.0.0.1:{GATEWAY_PORT}")
            _gateway_consecutive_fails = 0
            _gateway_backoff_until = 0.0
            return True
        # Crash detection: the launched process already EXITED = init crash
        # (e.g. NetworkPolicyError), not a slow start. Elapsed time alone
        # cannot tell the two apart.
        elapsed = time.time() - start_time
        if isinstance(proc, _POPEN_TYPE) and proc.poll() is not None:
            _gateway_consecutive_fails += 1
            idx = min(_gateway_consecutive_fails - 1, len(_GATEWAY_BACKOFF_S) - 1)
            backoff = _GATEWAY_BACKOFF_S[idx]
            _gateway_backoff_until = time.time() + backoff
            log(
                f"ERROR — gateway crashed at init ({elapsed:.1f}s); "
                f"consecutive_fails={_gateway_consecutive_fails}; "
                f"backing off {backoff}s. Check logs/gateway_err.log — "
                f"likely a config error (NetworkPolicyError, missing flag, etc)."
            )
            return False

    # Still down after the window: back off too, so a gateway that never comes
    # up cannot cause a restart storm every check interval.
    _gateway_consecutive_fails += 1
    idx = min(_gateway_consecutive_fails - 1, len(_GATEWAY_BACKOFF_S) - 1)
    _gateway_backoff_until = time.time() + _GATEWAY_BACKOFF_S[idx]
    log("ERROR — gateway still down after the restart window; check "
        "logs/gateway_err.log and that the admin app is healthy on :8000; "
        f"backing off {_GATEWAY_BACKOFF_S[idx]}s")
    return False


_RESTART_LOCK_FILE = ROOT / "data" / ".conway_restarting.lock"
_RESTART_LOCK_MAX_AGE_S = 180.0


def _restart_lock_active() -> bool:
    """True while scripts/reiniciar_servidor.ps1 holds a fresh controlled restart lock."""
    try:
        st = _RESTART_LOCK_FILE.stat()
        return (time.time() - st.st_mtime) < _RESTART_LOCK_MAX_AGE_S
    except OSError:
        return False


def run_loop() -> None:
    global _gateway_backoff_until, _gateway_consecutive_fails
    global _signer_backoff_until, _signer_consecutive_fails
    if not acquire_lock():
        log("Another watchdog instance already running — exiting.")
        return
    log(f"Watchdog started (pid={os.getpid()}, interval={CHECK_INTERVAL_S}s)")
    if _reverse_tunnel_enabled():
        threading.Thread(target=_reverse_tunnel_worker, name="vps-reverse-tunnel", daemon=True).start()
        threading.Thread(target=_vps_git_sync_worker, name="vps-git-sync", daemon=True).start()
    healthy_streak = 0
    was_server_up = False
    try:
        while True:
            try:
                if _restart_lock_active():
                    log("Controlled restart in progress (.conway_restarting.lock) — skipping supervision cycle")
                    time.sleep(CHECK_INTERVAL_S)
                    continue

                # Survival verdict FIRST: a rented agent that cannot pay the
                # creator does not get restarted. This is the real death.
                verdict = rental_verdict()
                if rental_dead(verdict):
                    log(
                        "RENT DEAD — creator invoice unpaid past grace "
                        f"(unpaid=${verdict.get('unpaid_usdc')} "
                        f"days={verdict.get('unpaid_days')}): "
                        "stopping supervision and killing the server."
                    )
                    kill_stale_server()
                    # Dead agent = no reason for a hot-key signer to keep serving.
                    kill_stale_signer()
                    return

                # 1. Admin server (:8000) FIRST so gateway upstream is ready immediately.
                server_is_up = bool(server_healthy())
                if server_is_up:
                    healthy_streak += 1
                    if healthy_streak == 1:
                        log("OK — server healthy")
                    elif healthy_streak % HEARTBEAT_EVERY == 0:
                        log(f"OK — healthy for {healthy_streak} consecutive checks")
                    if not was_server_up:
                        _gateway_backoff_until = 0.0
                        _gateway_consecutive_fails = 0
                else:
                    healthy_streak = 0
                    server_is_up = bool(restart_server())
                    if server_is_up:
                        _gateway_backoff_until = 0.0
                        _gateway_consecutive_fails = 0
                was_server_up = server_is_up

                # 2. Public storefront gateway (:8788 -> :8000).
                now = time.time()
                if gateway_enabled() and not gateway_healthy():
                    if now < _gateway_backoff_until:
                        remaining = int(_gateway_backoff_until - now)
                        if remaining % 300 == 0 or remaining <= 60:
                            log(
                                f"GATEWAY BACKOFF — consecutive_fails={_gateway_consecutive_fails}; "
                                f"waiting {remaining}s before next restart attempt. "
                                f"Check logs/gateway_err.log for the root cause."
                            )
                    else:
                        restart_gateway()

                # 3. Remote signer (:8443) — note: when C:\conway-secrets ACL requires elevation,
                #    start_signer() skips spawn immediately and backs off so :8000/:8788 aren't starved.
                if signer_healthy():
                    _signer_consecutive_fails = 0
                    _signer_backoff_until = 0.0
                elif now >= _signer_backoff_until:
                    restart_signer()
            except Exception as exc:
                log(f"ERROR in watchdog loop (recovering on next cycle): {exc!r}")
            time.sleep(CHECK_INTERVAL_S)
    finally:
        _tunnel_stop_event.set()
        with _tunnel_proc_lock:
            if _tunnel_proc is not None and _tunnel_proc.poll() is None:
                try:
                    _tunnel_proc.terminate()
                except Exception:
                    pass
        if _lock_socket is not None:
            _lock_socket.close()


if __name__ == "__main__":
    run_loop()
