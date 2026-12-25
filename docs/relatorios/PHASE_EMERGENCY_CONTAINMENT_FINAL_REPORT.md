# PHASE — Emergency Containment: FINAL REPORT

Date: 2026-09-28. Written about 08:55. This phase was read-only.

**STATUS: CONTAINED**

- No agent process is alive.
- The only automatic launcher, the scheduled task `\ConwayAgentWatchdog`, is disabled, and the watchdog that carried the stale `SELF_CODING_ENABLED=true` is gone.
- Self-coding is `false` on disk, and the agent row is still paused.
- No **CONFIRMED** additional auto-start mechanism was found. Two **POSSIBLE** paths remain: the Docker compose service, which cannot be verified without starting Docker, and manual or IDE-agent launches. Both are listed below and were not changed.

> This report does not claim production, real-money or mainnet readiness.

In this phase nothing was disabled, started, edited or written: no process, task, service, `.env`, DB, code, signer, trading or scheduler change, and `is_paused` was not cleared.

---

## A. Containment state (verified 08:5x)

| Check | Result |
|---|---|
| `SELF_CODING_ENABLED` on disk | `.secrets/.env:295` → **`false`**. That is the only env file `config.py` loads. Not set in the user or machine environment. |
| Agent processes | **none.** The only Python processes are 20636 and 21952 (Antigravity Pylint LSP, left untouched). 6528, 3600, 460 and 12976 are gone. |
| Listeners :8000 / :8443 / :8787 / :8765 (watchdog lock) | **0** |
| Remote signer | **stopped** (nothing listening on :8443; no signer process) |
| `\ConwayAgentWatchdog` | **Disabled** (`Settings.Enabled=False`). `Get-ScheduledTaskInfo` still prints a stale NextRunTime; disabled tasks do not fire, and `schtasks` on the host reports N/A. |
| `agents('conway-01')` | `is_paused=1`, `is_killed=0`, `status=ALIVE` (unchanged) |
| `.secrets/.last_self_code` | 08:23:06, frozen since the pause |
| Protected code | 123 `.py` files in `agent_core, economic_core, finance, skills, wallet.py`, hash-identical to the 06:55 snapshot (last verified 08:30) |
| Docker daemon | not running (`\\.\pipe\dockerDesktopLinuxEngine` absent) |

## B. Zero new on-chain operations during the containment (06:00 → now)

- `trade_proposals` created: **0**. `transactions` created: **0**.
- Audit events of type SWAP, EXEC, BROADCAST, LAUNCH, REMIT, PAYOUT, SIGN or TRANSFER: **0**.
- No audit rows at all after 08:26:06 (the last event of the in-flight cycle 1927, an eligibility check with no proposal).
- Last balance snapshot 08:22:54: 0.015609737 SOL / 0.111679 USDC, unchanged afterwards.
- The signer was down for the whole window, so no transaction could be signed.

## C. Auto-start sweep: findings

Legend: **NONE** = no path to start the agent. **POSSIBLE** = a path exists but is not armed or not verified. **CONFIRMED** = armed and able to start the agent now.

| # | Mechanism | Path / command | Trigger | Can start the agent? | Inherits old env? | Risk of `SELF_CODING_ENABLED=true` | Rating |
|---|---|---|---|---|---|---|---|
| 1 | Scheduled task `\ConwayAgentWatchdog` | `venv\Scripts\pythonw.exe scripts\watchdog.py` → `restart_server()` → `Popen([venv\Scripts\python.exe, "main.py"])` (+ signer, gateway) | every 5 min (10 years), StartWhenAvailable | Only if re-enabled. The watchdog also needs `import config` to succeed (§D). | A **new** watchdog reads the current `.secrets/.env` (`false`). The stale-env carrier (12976) is gone. | Low: only if the task is re-enabled **and** the flag is set back to `true` | **POSSIBLE** (disabled) |
| 2 | Other scheduled tasks | all tasks, all folders, filtered for conway, main.py, main:app, uvicorn, watchdog, remote_signer, gateway, `antigravity-ide\scratch`, deploy_mainnet, and any non-Microsoft task running python, pythonw, powershell, pwsh, cmd, wscript, cscript or mshta | — | No. Only #1 matched. (OpenClaw Gateway tasks: another project; their `.cmd` targets do not exist.) | — | — | **NONE** |
| 3 | Windows services | all `Win32_Service.PathName` values checked for python, pythonw, nssm, pm2, winsw and the project patterns | — | No, zero matches | — | — | **NONE** |
| 4 | Registry autoruns | HKCU and HKLM `Run`/`RunOnce`, WOW6432Node `Run`, `Policies\Explorer\Run` (HKCU/HKLM), `Windows NT\...\Windows`, `Winlogon` | logon | No, zero project or Python entries | — | — | **NONE** |
| 5 | Startup folders | user: `Ollama.lnk` → `ollama app.exe`; common: empty | logon | No. Ollama is the LLM server; it does not start the agent. | — | — | **NONE** |
| 6 | WMI permanent subscriptions | `root\subscription` has only the default `SCM Event Log Consumer` | — | No | — | — | **NONE** |
| 7 | **Docker compose service `conway-agent`** | `docker-compose.yml`: `restart: unless-stopped`, `CMD uvicorn main:app`, `env_file: .env`, with compose overrides `NETWORK=solana-devnet`, `SIMULATION_MODE=true`, `ALLOW_ONCHAIN_BROADCAST=false`. Docker Desktop autostarts from `HKCU\...\Run`. | Docker Desktop start at logon, **if** a `conway-agent` container already exists | **Only if a container was ever created.** No evidence: PSReadLine history has no `docker compose up`, build or run for this project (Docker usage there is n8n and bunker-engine, March 2026), and Docker Desktop logs have no `conway` string. It cannot be verified without starting the daemon, which was not done. | Yes, the one baked in at image build. `.dockerignore` excludes root `.env`, `*.env` and `*.key` **at the root only**, so `.secrets/` (`.secrets/.env`, `agent_wallet.key`) would be **copied into the image** if one were built. | If an image was built between about 21/09 and 06:39 today, its baked `.secrets/.env` would carry `SELF_CODING_ENABLED=true`. The compose overrides force devnet and simulation, and that config gates any on-chain effect. | **POSSIBLE** (unverified; no evidence of use) |
| 8 | Launcher scripts (.ps1/.bat/.cmd/.vbs/.sh) | `scripts/deploy_mainnet.ps1:61` (`Start-Process $Python main.py`), `scripts/install_watchdog_task.ps1` (**re-registers** the watchdog task with `-Force`, which would re-enable #1), `scratch/restart_server.ps1`, `scratch/_restart_server.ps1`, `scratch/_restart_uvicorn.ps1`, `scratch/restart_clean.ps1` (also starts `watchdog.py`), `scratch/check_state.ps1` (also starts `watchdog.py`) | manual only (no scheduler, hook or autorun references any of them) | Only when a human or an IDE agent runs them | Inherit the launching shell's env; `main.py` then loads `.secrets/.env` (`false`) | Low: only if the shell env carries `SELF_CODING_ENABLED=true` | **POSSIBLE** (manual) |
| 9 | Python code that launches `main.py` or `watchdog.py` | only `scripts/watchdog.py:355` (covered by #1). The `scripts/archive/_translate_*` hits are string keys, not launches. | — | via #1 only | — | — | covered by #1 |
| 10 | Antigravity / IDE | no `.vscode` / `.antigravity` / `.agent` / `.cline` workspace config in the project; no `tasks.json` with `runOn: folderOpen`; no IDE `settings.json` auto-run keys referencing the project; MCP configs (`~/.gemini/config/mcp_config.json`, both `cline_mcp_settings.json`) only launch `npx` and `node`, with no Conway reference | IDE start or folder open | **No automatic path found.** The IDE's **AI agent or terminal can launch it on request**: this is how PID 6528 was most likely started (manual `python main.py` from an elevated IDE session, see the forensic report). | the IDE shell's env (the IDE appears to run elevated) | Low now (disk is `false`), but it runs **elevated** | **POSSIBLE** (human or agent initiated) |
| 11 | Claude Code hooks | `~/.claude/settings.json` has no `hooks`; no project `.claude/` | — | No | — | — | **NONE** |
| 12 | Git hooks | `.git/hooks` has only `*.sample`; `core.hooksPath` unset | — | No | — | — | **NONE** |
| 13 | GitHub Actions | `pylint.yml`, `python-app.yml`, `tests.yml`: `runs-on: ubuntu-latest` (GitHub-hosted); no self-hosted runner service or directory on this host; none runs `main.py` or the watchdog | push / PR | No: they run on GitHub, not on this host | — | — | **NONE** |

**No CONFIRMED auto-start mechanism.** Nothing that is armed right now can start the agent.

## D. Notes on the watchdog path (#1), which would matter if it were re-enabled

- It is gated by `agent_core/process_gate.is_mock_mode()`. That function counts "`import config` failed" as MOCK, and that is the only reason relaunches were blocked today (`NetworkPolicyError` from `NETWORK=solana-mainnet` with `MAINNET_AUTOMATON_MODE=false`). The block is accidental, not a control.
- `start_server()` passes no `env=`, so the child inherits the watchdog's environment. `load_dotenv(override=False)` in the child does not override inherited keys. The retired watchdog 12976 held `SELF_CODING_ENABLED=true` for exactly this reason (forensic report §6).
- Running `scripts/install_watchdog_task.ps1` (with `-Force`) silently re-creates and re-enables the task.

## E. Recommended next steps (not applied, for the next phase)

1. Keep `\ConwayAgentWatchdog` disabled, and do not run `install_watchdog_task.ps1`, `deploy_mainnet.ps1` or the `scratch/*restart*` / `check_state.ps1` scripts until relaunch is a deliberate decision.
2. Docker (#7), verified safely at a planned moment:
   - With the network isolated, start Docker Desktop and run `docker ps -a --filter name=conway-agent` and `docker images conway-agent`.
   - If anything exists, remove it before it can restart.
   - Separately, fix `.dockerignore` to exclude `.secrets/` and `**/*.key` (latent secret-leak risk).
3. Make the watchdog's relaunch gate explicit instead of relying on a failed config import, and pass an explicit, minimal `env=` to `Popen` so stale environments cannot propagate.
4. Stop running the IDE elevated, or at least do not launch `main.py` from an elevated IDE terminal or agent session.
5. Keep `agents.is_paused=1` until a deliberate resume decision.
6. Open items carried from earlier phases:
   - `.secrets/.env` network incoherence;
   - the thread-level `sys.exit`;
   - `/api/health` staying `ok:true` when autonomy is dead;
   - `log_audit` argument order;
   - signer policy;
   - the `trade_execution` idempotency gate;
   - scheduler stubs;
   - the pre-existing test failures and the test DB leak;
   - the 107 suppressed errors;
   - P&L.

## F. Related reports

- `PHASE_EMERGENCY_CONTAINMENT_REPORT.md`: pause source, the pause mutation, drain evidence
- `PHASE_EMERGENCY_AUTO_START_FORENSIC_REPORT.md`: PID 6528 lineage, watchdog analysis, env origin, stale-env carrier
- `PHASE_2F_POST_AUDIT_TEST_ISOLATION_REPORT.md`: pytest self-coding isolation
