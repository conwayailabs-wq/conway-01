# PHASE — Emergency Auto-Start Forensic (PID 6528)

Date: 2026-09-28. Written 08:45. Read-only investigation.

**STATUS: AUTO_START_IDENTIFIED**

- There is an auto-start mechanism that can relaunch the agent: the scheduled task `ConwayAgentWatchdog` → `scripts/watchdog.py` → `start_server()` → `venv\Scripts\python.exe main.py`.
- It is currently **suppressed only by accident**. The process gate treats "config import failed" as MOCK.
- The mechanism did **not** create PID 6528. That process was launched manually, outside the watchdog (§1).
- Auto-restart risk: **POSSIBLE** (§9).
- **Aggravating finding:** the running watchdog (PID 12976) holds a stale `SELF_CODING_ENABLED=true` in its own environment. Any agent it spawned would inherit it and boot with self-coding ON, whatever `.secrets/.env` says (§6, §9).

In this phase nothing was killed, started, disabled, edited or written: no process, task, `.env`, code or DB change, and no signer contact.

---

## 1. PID 6528 lineage

| PID | What | Created | Parent | Status now |
|---|---|---|---|---|
| 25732 | launching shell (unknown; gone) | before 2026-09-22 01:57:24 | ? | gone |
| 3600 | `venv\Scripts\python.exe` launcher | 2026-09-22 01:57:24 | 25732 | gone |
| **6528** | real interpreter running `main.py` (the agent) | 2026-09-22 01:57:25 | 3600 | **gone**. Died between 08:33:03 and 08:44:11 on 2026-09-28, not by this session |

**Lifetime evidence (production DB, read-only):**
- `AUTONOMY_CYCLE_COMPLETE cycle=1` at **2026-09-22 01:58:39**, counting up **monotonically, with zero counter resets**, to `cycle=1927` at 2026-09-28 08:23:05.
- One `AutonomyLoop` instance, so one process, ran every cycle since 22/09.
- The `:8000` server that the watchdog called healthy between 22/09 and 27/09 **was PID 6528 itself**. After about 27/09 19:00 its uvicorn stopped listening, while the daemon autonomy thread kept running headless for about 13 more hours: 138 cycles, #1790–#1927.

**How it was started (best reconstruction):**
- **Not the watchdog.** The watchdog log for 2026-09-22 01:49–02:06 shows **no server restart**, only `OK — healthy 360 → 375` and a gateway restart at 01:57:36. The watchdog always redirects the server's output to `logs/server_{out,err}.log`, and neither file has `Started server process [6528]`.
- **Manual launch.** The user's PSReadLine history (`ConsoleHost_history.txt`, no timestamps) has this exact pattern:
  - L31327: `... Activate.ps1 && Stop-Process -Id (Get-NetTCPConnection -LocalPort 8000 ...)` (kill the running server)
  - L31332: `... Activate.ps1 && python main.py 2>&1 | Out-File -FilePath log_debug.txt -Append; Start-Sleep 45; curl .../api/health`
- **Why this fits:**
  - Under an activated venv, `python` is the venv launcher (3600), which spawns the interpreter (6528).
  - Kill and restart happened between two 60 s watchdog probes, so the watchdog's healthy counter never reset.
  - `log_debug.txt` no longer exists, and `%TEMP%\cline` is empty, so the launch cannot be tied to that line by timestamp. **Inference, not proof.**
- **Elevation:**
  - 6528 refused `Stop-Process` (`Access denied`), and its command line was unreadable.
  - The Antigravity IDE (16804) and its Pylint LSP children (20636/21952) are equally unreadable from this non-elevated session.
  - The watchdog (460/12976) is readable.
  - Most consistent explanation: the launch came from a terminal or AI-agent session inside an **elevated IDE**.
- Security event 4688 (process creation) is not recorded: no events, since the audit policy is off.

## 2. Scheduled tasks (read-only, filtered for python/conway/main.py/watchdog/signer/gateway)

| TaskName | Path | State | Author | Trigger | Action | Principal / RunLevel |
|---|---|---|---|---|---|---|
| **ConwayAgentWatchdog** | `\` | **Running** | (empty) | Time, start 2026-09-05 17:05:28, **repeat every 5 min for 10 years**; StartWhenAvailable=True | `...\venv\Scripts\pythonw.exe "...\scripts\watchdog.py"` (wd = project root) | jefra, Interactive, **Limited** |
| OpenClaw Gateway | `\` | Disabled | <OPERATOR_USER> | Logon | `<OPERATOR_HOME>\.openclaw\gateway.cmd` (file not present) | jefra, Limited |
| OpenClaw Gateway (dev) | `\` | Ready | <OPERATOR_USER> | Logon | `<OPERATOR_HOME>\.openclaw-dev\gateway.cmd` (file not present) | jefra, Limited |

**ConwayAgentWatchdog details:**
- MultipleInstances=IgnoreNew; LastRun 08:35:29; LastResult 0x800710E0 (instance already running, so the new one was ignored); NextRun every 5 min.
- It was registered by `scripts/install_watchdog_task.ps1`.
- The OpenClaw tasks belong to a different project, and their launchers do not exist. They are not related to Conway.

## 3. Services

No Windows service has a `PathName` matching python, pythonw, conway, antigravity, nssm, main.py or watchdog.

## 4. Startup / Run keys

- HKCU `Run` and `RunOnce`, HKLM `Run` and `RunOnce`, and WOW6432Node `Run`: **no Python or Conway entries** (HP, OneDrive, Opera, Brave, Docker, Claude Code Router, Steam, Chrome, SecurityHealth, Realtek, Edge cleanup).
- Startup folders: user folder has `Ollama.lnk` only, and the common folder is empty. Ollama is the LLM server, not the agent.

## 5. Launcher scripts that can start the agent (not executed)

| File | What it starts |
|---|---|
| `scripts/watchdog.py` | `venv\Scripts\python.exe main.py`, detached (§6) |
| `scripts/install_watchdog_task.ps1` | registers the `ConwayAgentWatchdog` task |
| `scripts/deploy_mainnet.ps1:61` | `Start-Process $Python main.py -WindowStyle Hidden` (after killing main.py/uvicorn :8000) |
| `scratch/restart_server.ps1:22` | `python main.py` |
| `scratch/_restart_server.ps1`, `scratch/_restart_uvicorn.ps1`, `scratch/restart_clean.ps1:23`, `scratch/check_state.ps1:16` | `python -m uvicorn main:app --port 8000`; `restart_clean.ps1:27` and `check_state.ps1:23` also start `watchdog.py` |
| PSReadLine history L31332 | manual `python main.py 2>&1 \| Out-File log_debug.txt` |

All of these are manual or on-demand, with no automatic trigger, except the watchdog through its scheduled task.

## 6. Watchdog relationship

The running instance is PIDs 460 → 12976, started 2026-09-27 17:50 by the task. The file's mtime is 27/09 14:54, so it runs the current working-tree `scripts/watchdog.py`.

| Question | Answer (from code) |
|---|---|
| Can it start the agent? | **Yes.** `run_loop()` → health probe `GET 127.0.0.1:8000/api/health` fails → `restart_server()` → `funds_ok()` (wallet ≥ `WATCHDOG_MIN_SOL` = 0.002 SOL via mainnet RPC; the wallet last read about 0.0156 SOL) → `kill_stale_server()` → `start_server()` |
| Command line | `subprocess.Popen([ROOT\venv\Scripts\python.exe, "main.py"], cwd=ROOT, stdout=logs/server_out.log, stderr=logs/server_err.log, creationflags=DETACHED_PROCESS\|CREATE_NEW_PROCESS_GROUP\|CREATE_NO_WINDOW)` |
| Env | **Inherited** from the watchdog process, with no `env=` argument. That environment is the task's user environment **plus whatever `config.py`'s `load_dotenv(.secrets/.env)` has already injected into the watchdog's `os.environ`**. The child `main.py` then runs its own `load_dotenv(.secrets/.env, override=False)`. |
| Also restarts | the remote signer (:8443) and the gateway (:8787), with the same gate |
| Restart in MOCK? | **No.** `start_server`, `kill_stale_server`, `start_signer` and `start_gateway` all call `agent_core.process_gate.assert_process_allowed()` first and return in MOCK. Log: `MOCK_EXTERNAL_PROCESS_BLOCKED: start_server skipped in MOCK mode` (latest 08:40:59). |
| **Why it is "MOCK" now** | `process_gate.is_mock_mode()` does `from config import config`. **That import currently raises `NetworkPolicyError`** (`NETWORK=solana-mainnet` with `MAINNET_AUTOMATON_MODE=false`), and the `except` returns `True` (fail-closed). The real config is **not** mock: `FINANCE_BACKEND=solana_adapter`, `SIMULATION_MODE=false`. The block is an **accidental side effect** of the broken config, not an intentional MOCK. |
| Could it relaunch with `SELF_CODING_ENABLED=true`? | **YES: the running watchdog carries `true`.** Its process environment, read with `psutil.Process(12976).environ()` (read-only), contains `SELF_CODING_ENABLED=true`, `SELF_CODING_INTERVAL_SECONDS=300`, `MAINNET_AUTOMATON_MODE=false`, `NETWORK=solana-mainnet`, `FINANCE_BACKEND=solana_adapter`, `SIMULATION_MODE=false` and `TRADING_ENGINE_ENABLED=true`. The launcher PID 460 has none of them. These values were injected by `config.py`'s `load_dotenv(.secrets/.env)` during 12976's first (failed) config import, **before** the 06:39 edit. Because `start_server()` passes no `env=`, a child `main.py` spawned by 12976 **inherits `SELF_CODING_ENABLED=true`**, and the child's own `load_dotenv(override=False)` does **not** override it. **Such an agent would boot with self-coding ON even though `.secrets/.env` says `false`.** What prevents it today is the same stale environment: `MAINNET_AUTOMATON_MODE=false` makes every config import in 12976 raise, so the gate stays "MOCK" and `start_server` is skipped. A **fresh** watchdog (new process) would read the current file (`false`). |

## 7. `SELF_CODING_ENABLED=true` origin for PID 6528

- **Code path:** `ed11174:config.py:14` → `load_dotenv(<repo>/.secrets/.env)` (override=False), then `config.py:563` → `SELF_CODING_ENABLED = os.getenv("SELF_CODING_ENABLED","false") == "true"`, evaluated **once**, at import on 2026-09-22 01:57.
- **Source file:** `.secrets/.env`, which had `SELF_CODING_ENABLED=true` and `SELF_CODING_INTERVAL_SECONDS=300` (set to `false` at 06:39 today during containment).
  - The key is **absent** from every `.secrets/.env.bak*` (the latest is 2026-09-16 02:55).
  - `agent_core/self_coding.py` was added in commit `e45030f` (2026-09-21 13:48).
  - So the flag was added to `.secrets/.env` between 16/09 and 22/09 01:57, most likely together with `e45030f`.
- **Ruled out:**
  - root `.env` (not loaded by `config.py`; it does not contain the key);
  - user and machine environment (unset);
  - runtime mutation (`git grep` on ed11174, non-test: nothing assigns `SELF_CODING_ENABLED` or sets it in the environment);
  - the parent shell adding it (the history line sets no env var). This last point cannot be fully excluded, but nothing supports it.

## 8. Historical activity of PID 6528 (DB and files, read-only)

| Item | Value |
|---|---|
| Start | 2026-09-22 01:57:25 (process); first cycle 01:58:39 |
| API serving :8000 | 22/09 → about 27/09 19:00 (watchdog last healthy 27/09 18:58) |
| Headless period | about 27/09 19:00 → 28/09 08:33 (autonomy thread only, no listener) |
| Last cycle | #1927 at 2026-09-28 08:23:05 (started before the pause) |
| Paused | 08:23:07 (`agents.is_paused=1`); no audit activity after 08:26:06 |
| End | died between 08:33:03 and 08:44:11 today. It was **not** killed by this session: the Stop-Process attempt at 08:33:01 was denied. Most likely the operator stopped it from an elevated shell. There is no shutdown audit event, which is consistent with a hard termination. |
| Cycles executed | **1927** |
| Last self-coding | `.secrets/.last_self_code` = **08:23:06** (1790580186.58), still unchanged. **No file was ever rewritten**: the 123 protected `.py` files are hash-identical to the 06:55 snapshot, and there are no `SELF_CODING` audit rows (which would have landed under log_type `conway-01`: 0 rows). |
| Financial execution since start | `trade_proposals` created since 22/09 01:57: **1 EXECUTED** (`sel_3ab2cacb27a2`, SELL_TOKEN, 22/09 03:08:41, $0.0613) and **1 FAILED** (`sel_727ed5579781`, SELL, 22/09 02:03:05, preflight failure). **No proposals after 22/09 03:08. No `transactions` rows since start. No SWAP, EXEC, BUY, SELL, LAUNCH, REMIT or PAYOUT audit events after 27/09 19:00.** |
| Child processes | none seen during the live inspection (08:32) |
| Final DB state | `agents('conway-01').is_paused = 1`, `is_killed = 0`, `status = ALIVE` |

## 9. Auto-restart risk: **POSSIBLE**

- **Mechanism:** the scheduled task `ConwayAgentWatchdog` (every 5 min, forever) keeps `scripts/watchdog.py` alive. The watchdog sees `/api/health` down and calls `restart_server()` → `Popen(venv\Scripts\python.exe main.py)`, detached. It also restarts the signer and the gateway.
- **Why it is not happening now:** only because `is_mock_mode()` returns True when `import config` raises. That is an accidental suppression, not a control.
- **What would un-suppress it:** any change that makes `config.py` importable in the watchdog process. For example, setting `MAINNET_AUTOMATON_MODE=true`, or changing `NETWORK`, in `.secrets/.env`.
  - Caveat: `load_dotenv(override=False)` already injected the current values into the **running** watchdog's `os.environ` at its first failed import. So the running watchdog (460/12976) would likely stay blocked until it is restarted.
  - A reboot or logon, or the task relaunching after the watchdog exits, starts a fresh watchdog. That one would read the fixed file, pass the gate (`solana_adapter` means not MOCK), and **relaunch the agent automatically within about 1–5 minutes**, together with the signer and the gateway.
- **Latent carrier (the running watchdog 12976):**
  - Its environment holds `SELF_CODING_ENABLED=true` (§6). If it ever got past the gate, the agent it spawned would run self-coding again.
  - Its pinned `MAINNET_AUTOMATON_MODE=false` keeps its config import failing, and that is the only thing holding it back. Editing `.secrets/.env` does **not** change 12976's environment, because `override=False` means the existing keys win.
  - Any code change to `process_gate.is_mock_mode()` or to the watchdog's gating would therefore let the **stale `true`** through.
  - Retiring this process is part of the containment.
- **What an agent relaunched by a fresh watchdog would look like today:**
  - `SELF_CODING_ENABLED=false`, read from `.secrets/.env` by the new process.
  - `agents.is_paused=1`, so its loop would idle. No boot path resets `is_paused`; only `/api/resume` does. But the API, gateway and signer (hot key) would be back up, and `/api/resume` would be reachable with the operator token.
- **Not CONFIRMED:**
  - No relaunch is currently possible without a config change.
  - PID 6528 itself was **not** created by this mechanism.
- **Not NONE:** the mechanism is fully armed and depends on an unrelated config fix.

## 10. Recommended containment point (identified only, NOT applied)

1. **Primary: the scheduled task `\ConwayAgentWatchdog`, then the running watchdog pair 460/12976.**
   - Disable the task (`Disable-ScheduledTask -TaskName ConwayAgentWatchdog`) so it cannot respawn a watchdog.
   - Then stop 460/12976. 12976 carries a stale `SELF_CODING_ENABLED=true` in its environment, which any `main.py` it spawns would inherit (§6).
   - This is the only automatic path that can start `main.py`, the signer or the gateway.
   - Do it **before** anyone fixes `.secrets/.env` or touches `process_gate` or the watchdog code.
2. **Secondary: make the gate explicit.** `process_gate.is_mock_mode()` should not use "config import failed" as the reason relaunch is blocked. A deliberate kill switch for watchdog relaunch (for example a `WATCHDOG_RESTART_ENABLED=false` flag read directly from `.secrets/.env`) would make the containment intentional and visible. Code change for a later phase.
3. **Keep `agents.is_paused=1`** until a deliberate resume decision.
4. **Operator hygiene:** avoid launching `main.py` from an elevated IDE terminal. It produced an agent that a normal session cannot inspect or stop. Also review how the AI agent inside the IDE is allowed to start long-running processes.
5. Carried over (not in scope): the thread-level `sys.exit`, `/api/health` staying `ok:true` with dead autonomy, the `log_audit` argument order, the signer policy, and the fail-open `get_agent()` pause read.
