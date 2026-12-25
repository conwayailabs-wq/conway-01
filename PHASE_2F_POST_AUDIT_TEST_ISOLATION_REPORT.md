# PHASE 2F-POST-AUDIT — Test Isolation / Self-Coding Guardrail

Date: 2026-09-28
Scope: test-suite hardening only. No production code changed.

**STATUS: BLOCKED**

Test isolation itself is in place and verified (§2–§8). The phase is BLOCKED
by a runtime finding outside the test suite (§9a): a live agent process is
running self-coding right now with `SELF_CODING_ENABLED=true` loaded in memory
since before the containment. Stopping it needs an operator decision.

> This report does not claim production, real-money or mainnet readiness.

---

## 1. Files changed

| File | Change |
|---|---|
| `tests/conftest.py` | +74 lines. The env pin runs before any project import. Also adds the `_self_coding_guard` autouse fixture and the sandbox cleanup. |
| `tests/test_phase2f_post_audit_self_coding_isolation.py` | New file, 17 tests. |
| `PHASE_2F_POST_AUDIT_TEST_ISOLATION_REPORT.md` | This report. |

Previous step (emergency containment, recorded here for traceability): `.secrets/.env` was set to `SELF_CODING_ENABLED=false`. This step does not touch `.secrets/.env`.

Nothing else was modified. `agent_core/`, `economic_core/`, `finance/`, `skills/`, `wallet.py`, `config.py`, the signer, the scheduler and trading were all left alone.

## 2. How pytest forces `SELF_CODING_ENABLED=false`

`config.py` calls `load_dotenv(.secrets/.env)` with `override=False`. The dotenv file therefore only fills keys that are **absent** from `os.environ`. `Config.SELF_CODING_ENABLED` is a class attribute, evaluated once at import time.

The guard has two layers:

1. **Process pin, before any project import** (`tests/conftest.py`, near the top, right after `TEST_ENV`):
   ```python
   os.environ["SELF_CODING_ENABLED"] = "false"
   os.environ["SELF_CODING_INTERVAL_SECONDS"] = "86400"
   ```
   This runs before `from database import init_db`, which is the first project import and pulls in `config`. `config.py` therefore always reads `"false"`, whatever `.env`, `.secrets/.env` or the shell say.
2. **Per-test re-force** (`_self_coding_guard`, autouse, function scope):
   - `monkeypatch.setenv("SELF_CODING_ENABLED", "false")`
   - `monkeypatch.setattr(config, "SELF_CODING_ENABLED", False)`

   An env var or attribute that an earlier test changed cannot carry over into the next test. A test that genuinely needs the flag ON has to set it explicitly inside its own body, and it still runs sandboxed (see §4).

Restoration works as follows:
- `monkeypatch` undoes the per-test changes after each test.
- The existing `_isolate_env_vars` fixture restores `os.environ` to its baseline snapshot, which includes `SELF_CODING_ENABLED=false`.
- The module-level pin only affects the pytest process's own environment. It never writes to the user or machine environment, or to any file.

## 3. Call graph (static search, excluding `tests/`)

Search terms: `run_self_coding_safe`, `propose_and_apply_fix`, `self_coding`, `SELF_CODING`, plus equivalents (`py_compile`, `importlib.reload`, writing `.py` files, `exec(compile`, `os.execv`, `sys.exit`, `os._exit`) across `agent_core, economic_core, finance, skills, api, payment_service, policy, security, llm, chain`, `scripts/` and the root modules.

```
AutonomyLoop.start()                         autonomy_loop.py:266  (daemon thread "conway-autonomy-loop")
 └─ AutonomyLoop._run()                      autonomy_loop.py:446
     └─ AutonomyLoop._run_cycle()            autonomy_loop.py:547 → 611
         └─ AutonomyLoop._after_cycle()      autonomy_loop.py:756 → 785
             └─ if config.SELF_CODING_ENABLED:            autonomy_loop.py:1097  ← GATE 1
                 └─ run_self_coding_safe()                self_coding.py:166
                     ├─ if not SELF_CODING_ENABLED: return False   self_coding.py:172  ← GATE 2
                     └─ propose_and_apply_fix(random target)       self_coding.py:203
                         ├─ if not SELF_CODING_ENABLED: return False   self_coding.py:72  ← GATE 3
                         ├─ urllib → Ollama (LLM)
                         ├─ tmp.write_text + subprocess py_compile
                         └─ shutil.copy2 → real file
                 └─ if True: sys.exit(0)                  autonomy_loop.py:1103
```

- **Only one runtime caller** exists: `autonomy_loop.py:1097`.
- No API route, scheduler (`durable_scheduler.py`, `scheduler_handlers.py`), script or root module calls self-coding.
- The only other `sys.exit` hits outside `scripts/` are `agent_core/learner.py:407,419`. They belong to a read-only CLI verification path and are unrelated to self-coding.
- No other module writes or reloads `.py` source.
- Every path to execution requires `config.SELF_CODING_ENABLED == True`, at three independent gates.

## 4. Real-repository write protection

`agent_core/self_coding.py` derives every path from the module constant `ROOT`: target files, the `.tmp.py` staging file and `.secrets/.last_self_code`. That constant is the existing parametrization point, so no production code had to change.

During every test the `_self_coding_guard` fixture does two things:
- It sets `self_coding.ROOT` to a throwaway sandbox (`tempfile.mkdtemp(prefix="conway_self_coding_sandbox_")`), which is removed in `pytest_sessionfinish`. Target files resolve inside the sandbox, where they do not exist, so self-coding returns `False` before it reads, calls the LLM or writes anything.
- As defense in depth, it replaces `self_coding.shutil` with a proxy. Its `copy2` raises `SelfCodingRepoWriteBlocked` (a `RuntimeError`) for any destination that resolves inside the real repository, including dotted `..` escapes, unless the destination is inside the sandbox. Paths that cannot be resolved are blocked (fail-closed).

Protected by construction: `agent_core/`, `economic_core/`, `finance/`, `skills/`, `wallet.py`, `finance/jupiter_swap.py`, `economic_core/trading_engine.py`, `economic_core/position_monitor.py`, and in fact the whole repository.

## 5. Restart-safety finding (`agent_core/autonomy_loop.py:1103`). Documented only, NOT fixed.

- **Context:** inside `_after_cycle`, if `run_self_coding_safe()` returns `True` ("code modified"), the loop logs a warning and calls `sys.exit(0)` so that the "watchdog restarts" the process.
- **Runs in a thread:** yes. `_after_cycle` is reached via `_run` → `_run_cycle`, which runs in the daemon thread `conway-autonomy-loop` (`autonomy_loop.py:266-271`), not in the main thread.
- **Effect:**
  - `sys.exit` raises `SystemExit`, a `BaseException`.
  - Every handler on the path is `except Exception` (lines 1104, 581, …), so none catches it.
  - The exception unwinds and ends **only the autonomy thread**. Python's `threading.excepthook` ignores `SystemExit` silently.
  - The uvicorn/FastAPI process keeps serving. The watchdog restart never happens.
  - The rest of the cycle, including `_persist_last_cycle`, is skipped. The productive-cycle lock is already released by the `finally` at lines 743-753.
- **Healthy API with dead autonomy:**
  - **Yes.** `/api/health` (`api/routes_status.py:23-79`) always returns `"ok": true`.
  - Autonomy death only shows up as `autonomy_health.state = "STALE"` once `last_cycle_at` is more than 180s old.
  - A watchdog that checks only HTTP 200 / `ok` sees a healthy agent.
- **Test needed in the future (not written in this step):** drive `_after_cycle` inside a real `threading.Thread` with `SELF_CODING_ENABLED=True`, `run_self_coding_safe` stubbed to return `True`, and `sys.exit` left real. Then assert the chosen contract, either:
  - (a) the process-level shutdown hook is invoked (not a bare thread `sys.exit`), or
  - (b) the loop survives and records the restart request.

  In both cases `/api/health` must report `ok: false` (or an explicit degraded state) once the autonomy thread is dead.
- The present suite already pins the **disabled** side: `test_self_coding_disabled_cannot_restart_process`, plus its positive control `test_restart_probe_reaches_self_coding_branch_when_forced_on`, which proves that the probe does reach the branch and its `sys.exit`, with the exit trapped.

## 6. `log_audit` argument-order finding (`agent_core/self_coding.py:159`). Documented only, NOT fixed.

| | Value |
|---|---|
| Current call | `log_audit("conway-01", "SELF_CODING", f"Senior dev improved {target_file}")` |
| Signature | `database.log_audit(log_type: str, level: str, message: str, details: Optional[Dict] = None)` |
| What gets stored | `log_type="conway-01"`, `level="SELF_CODING"`, `message=...` |
| Expected | `log_audit("SELF_CODING", "WARN" or "INFO", f"Senior dev improved {target_file}", details={"agent_id": "conway-01", "target_file": target_file})` |
| Impact | Self-modification events land under a bogus type/level. Filtering audit logs by `log_type="SELF_CODING"` or by severity will **not** find them, so evidence of code self-modification is effectively hidden. |
| Test needed | With the flag forced ON, sandboxed, and the LLM and compile check mocked, run `propose_and_apply_fix` to success and assert that `log_audit` was called with `log_type == "SELF_CODING"`, a valid level, and `details` containing `target_file`. The existing `test_self_coding_forced_on_only_touches_sandbox` already exercises that success path with `log_audit` stubbed, so it is the natural place to add the assertion together with the fix. |

## 7. Specific tests

`tests/test_phase2f_post_audit_self_coding_isolation.py` has 17 tests, all passing. Every external effect (LLM `urlopen`, `subprocess.run`, `shutil.copy2`, `Path.write_text`, `random.choice`, `sys.exit`) is replaced by a trap that records the call **and raises**, so a triggered side effect can never succeed.

| Test | Proves |
|---|---|
| `test_pytest_forces_self_coding_disabled` | env is `"false"`, `config.SELF_CODING_ENABLED is False`, `ROOT` is the sandbox (outside the repo), `copy2` is the guarded proxy |
| `test_env_reactivation_does_not_enable_self_coding` | `setenv("SELF_CODING_ENABLED","true")` mid-test does not re-enable it |
| `test_self_coding_disabled_cannot_select_file` | `random.choice` is never called and `.last_self_code` is never written |
| `test_self_coding_disabled_cannot_call_llm` ×5 | no LLM call for each protected file |
| `test_self_coding_disabled_cannot_write_file` ×5 | no copy, write or subprocess; SHA-256 of each protected file unchanged |
| `test_self_coding_disabled_cannot_restart_process` | `_after_cycle` never calls `run_self_coding_safe` (sentinel returning `True`) and never reaches `sys.exit` |
| `test_restart_probe_reaches_self_coding_branch_when_forced_on` | positive control: the same probe DOES reach the branch and `sys.exit` (trapped) when forced ON, so the test above cannot pass vacuously |
| `test_guarded_copy_blocks_every_protected_location` | the proxy blocks every protected file and dir, including `..` escapes; nothing is created and hashes are unchanged |
| `test_self_coding_forced_on_only_touches_sandbox` | worst case (flag ON, mocked LLM returns valid code): the write lands only in the sandbox and real files keep identical hashes |

## 8. Full-suite result

Command: `pytest tests -q -p no:cacheprovider -rfE --basetemp=<scratch>` (patched conftest, 26m51s).

| passed | failed | skipped | errors | deselected |
|---|---|---|---|---|
| 1790 | 59 | 15 | 38 | 15 (`-m "not net"`) |

**Attribution (A/B on the 19 affected files, same order):**
- A = patched `conftest.py`. B = the exact pre-patch `conftest.py`, verified identical to HEAD plus the pre-existing 4-line hotfix.
- Both runs gave `47 failed, 144 passed, 16 errors`, with **identical** failing test IDs.
- **0 failures are attributable to this patch.** The subset counts are lower than the full run because some failures depend on test order.

Pre-existing failure groups, unrelated to the patch and not fixed:

| Cause | Count |
|---|---|
| `AttributeError: Config has no attribute 'TRADING_MAX_PROPOSE_USDC'` (code/config drift; `test_trading_engine`, `test_phase38_*`, `test_routes_trading`, …) | 38 |
| `AttributeError: ... 'TRADING_MIN_SELL_USDC'` | 8 |
| `PermissionError [WinError 32] 'test_conway_handoff.db'` (`test_phase2g_step6_handoff`, import-time DB leak, §11.1) | 22 |
| `'SCHEDULED' == 'DEAD'` / `UNKNOWN_RECOVERY` (`test_phase2g_step3`, `test_phase2g_scheduler_repo`) | ~8 |
| `ImportError: convert_debt_to_usdc` from `agent_core.debt_service_converter` | 2 |
| `test_agent::test_pytest_uses_isolated_database` (DB leak §11.1) | 1 |
| Misc. signature and assertion drift (`execute_arbitrage_route()` arity, `casino trades disabled` reason, `test_watchdog` ×3, `test_solana_radar` ×3, `test_phase35_autonomy_loop` ×4, `test_phase2d_execution_boundary` ×3, …) | rest |

The 17 new tests pass both alone and inside the full suite.

## 9. Processes verified (before the full suite)

| Check | Result |
|---|---|
| Earlier pytest processes | 0 alive (my stale run from 06:20, PIDs 27724/5248, was stopped during containment) |
| Project servers (`main.py`, uvicorn, `remote_signer`, gateway) | 0 running |
| Listeners on :8000 / :8443 / :8787 | 0 |
| Watchdog (`scripts/watchdog.py`, PIDs 460/12976) | running in MOCK mode; external process start is blocked (`MOCK_EXTERNAL_PROCESS_BLOCKED`). Not touched. |
| `SELF_CODING_ENABLED` in a fresh pytest process | `false` (asserted by `test_pytest_forces_self_coding_disabled`) |
| SHA-256 of all 123 protected `.py` files (`agent_core, economic_core, finance, skills, wallet.py`) | **identical** before and after the full suite; no `*.tmp.py` left behind |
| `.secrets/.last_self_code` (real repo) | **changed**: 06:54:17, 07:49:15, and again 08:17:13 **with zero pytest processes alive**. Not written by pytest; see §9a. |

### 9a. RUNTIME FINDING: live agent is running self-coding (supersedes the containment claim)

The containment step concluded "agent not running" because nothing listens on :8000/:8443. **That conclusion was wrong.** The agent runs headless:

- **Live autonomy loop in production:** the production DB (`data/conway_agent.db`, read-only query) shows `AUTONOMY_CYCLE_COMPLETE cycle=1924` at 08:11:33, then `RADAR_SWEEP` and `TRADE_PROPOSE_MICRO` ($0.025 cap) at 08:12:30. The WAL was written at 08:16.
- **Prime suspect, PID 6528** (`python.exe`, started 2026-09-22 01:57:25, about 15.4 h CPU; its parent PID 25732 no longer exists):
  - its command line and modules cannot be read by this user, which suggests an elevated or other-context process;
  - it has an ESTABLISHED connection to Ollama `127.0.0.1:11434`;
  - it has sockets to external HTTPS hosts (172.66.0.227:443, 188.125.95.250:443).
- **Self-coding model in use:** Ollama had `llama3.2:3b`, the self-coding model, loaded with a recent keep-alive.
- **Self-coding is executing:** `.secrets/.last_self_code` is written only by `self_coding.run_self_coding_safe()`, and only when the flag is True. It advanced at 08:17:13 with no pytest running. That process loaded `SELF_CODING_ENABLED=true` before the `.secrets/.env` edit, and the flag is read only once, at import.
- **No code was modified in the observed window:** all 123 protected files are hash-identical and their mtimes are unchanged (22–26/09). The most likely reason is that `propose_and_apply_fix` rejects the 3B model's output as "suspiciously short" for 17–47 KB files. **This is luck, not a control.**
- **Needed:** an operator decision to stop the live process gracefully (state-preserving, with no financial operation during stop). The disk config already has `SELF_CODING_ENABLED=false`. Note, however, that a restart with the current `.secrets/.env` will fail at `config.py` (`NetworkPolicyError`, §11.5).

## 10. Solana scope

**Solana scope: PRESERVED.**
- No Solana adapter, financial execution path, signer, trading module, scheduler or mainnet setting was changed.
- The existing test baseline is kept: `FINANCE_BACKEND=mock_ledger`, `ALLOW_ONCHAIN_BROADCAST=false`, `MAINNET_AUTOMATON_MODE=false`, `TRADING_ENGINE_ENABLED=false`, and `chain.broadcast.confirm_transfer` mocked.
- The conftest pins `SIMULATION_MODE=false` (a pre-existing value, deliberately not changed in this step), and the zero-external-subprocess guarantee comes from the existing `process_gate` and mock fixtures.
- No trade, swap, launch, payout or on-chain operation was executed.

## 11. Remaining blockers (not addressed here, by design)

0. **Live self-coding runtime (§9a):** a running process still has self-coding enabled in memory. This is the BLOCKED reason and needs an operator decision.
1. **Test DB isolation leak (pre-existing):**
   - `tests/test_phase2g_step6_handoff.py:7` sets `os.environ["CONWAY_DB_PATH"] = "test_conway_handoff.db"` at **import time**.
   - During collection this retargets every later test to a relative DB file in the repo root.
   - `test_agent.py::test_pytest_uses_isolated_database` fails because of it.
   - Fix: move it into a fixture with `monkeypatch.setenv`.
2. **Restart safety (§5):** a thread-level `sys.exit` can leave the API "healthy" while autonomy is dead.
3. **`log_audit` argument order (§6):** self-modification events are hidden from type/severity filters.
4. **Self-coding design itself:**
   - The whole-file rewrite by a 3B model is validated only by a syntax check.
   - It has no tests, no review and no VCS commit.
   - Its targets are mainnet trading and swap files.
   - It should stay disabled until redesigned, for example proposals as reviewed patches only.
5. **`.secrets/.env` network incoherence:** `NETWORK=solana-mainnet` with `MAINNET_AUTOMATON_MODE=false` makes `config.py` raise `NetworkPolicyError` at import, so the agent cannot boot. This is an operator decision.
6. **DurableScheduler handlers are stubs:**
   - `scheduler_handlers.handle_cycle_autonomous_execution` returns `SUCCESS` without executing anything.
   - Under `AUTONOMY_SCHEDULING_MODE=DURABLE` the `AutonomyLoop` goes passive, so autonomy would silently do nothing while reporting success.
7. **Environment:**
   - `%TEMP%\pytest-of-jefra\pytest-current` is not deletable (`WinError 5`). This breaks `tmp_path` teardown for runs without `--basetemp`.
   - The full suite here ran with `--basetemp` in the session scratchpad.
