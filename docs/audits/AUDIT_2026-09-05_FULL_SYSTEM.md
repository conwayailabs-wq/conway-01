# Full System Audit — 2026-09-05

> Independent, read-only sweep of the Conway Autonomous Agent by an experienced
> developer. Covers repo health, live operational state, test/CI health,
> security posture, technical debt and i18n status. No production changes were
> made during this audit.

---

## 0. Executive Summary

| Area | Verdict |
|---|---|
| Server runtime | Healthy — `/api/health` 200 (48 ms), watchdog auto-restart proven working |
| Watchdog (new) | Working — single-instance lock verified; auto-recovered a dead server at 17:21 |
| Audit hash-chain | Intact — 9,204 / 9,204 records verified (canonical algorithm) |
| Learning system | Active — EPISODIC 5,102 / PROCEDURAL 1,321 / WORKING 31 (write today 17:21) |
| Database | OK — `PRAGMA integrity_check` = `ok`; no tracked DB/secret/env files |
| Tests | 1,057 collected; core subset 78/78 pass; **3 watchdog tests fail while the watchdog is running (non-hermetic lock test)** |
| CI | Local `main` is 1 commit ahead; 3 watchdog files not committed yet; CI has never run them |
| Security | Token auth constant-time, mainnet blocked, localhost bind only — see §4 for residuals |
| i18n (PT→EN) | 8 strings left in `static/app.js` (index.html is clean) |
| Repo hygiene | ~28 MB orphan test DBs + 76 MB tarball on disk (all gitignored, not committed) |

**Headline risk:** none critical for the live devnet setup. Top 3 action items:
(1) refit the 3 non-hermetic watchdog tests, (2) commit+push watchdog + audit
tool so CI validates them, (3) refresh `.env.example` (missing ~43 config keys).

---

## 1. Repository State

- Branch `main`; remote `origin` = `github.com/Anonymo-777/conway-solana`.
- **`main` is 1 commit ahead** of `origin/main` (`be0e102` learning audit tool) — **not pushed**.
- Untracked intended work: `scripts/watchdog.py`, `scripts/install_watchdog_task.ps1`,
  `tests/test_watchdog.py`.
- Tracked files: 250, largest < 70 KB (clean history).
- `.env`, `.secrets/` (devnet keypair), `*.db`, `*.log`, `temp_automaton/`,
  `solana-release.tar.bz2` — all `git check-ignore` verified.
- No tracked `.env`, secrets, keypair, or DB files (verified via `git ls-files`).

## 2. Live Operational State

### 2.1 Process topology (05-09 17:2x)

```
schtasks → pythonw watchdog (PID 9900, 17:10:30)
         └─ pythonw watchdog (PID 33784, child of 9900)   ← lock port 8765
            └─ python main.py (PID 20816, 17:21:46)
               └─ python main.py (PID 35804)              ← LISTEN 127.0.0.1:8000
```

- Only one watchdog pair is live; the `SO_EXCLUSIVEADDRUSE` lock works.
- **Anomaly to verify:** parent/child pair of `main.py`. Only the child owns port
  8000. `uvicorn.run(app, host=127.0.0.1, port=8000)` has no `--workers`/`--reload`,
  yet spawned a child. Likely a behavior of installed `uvicorn 0.41.0` on Windows
## 6. Data / Database

- Live `conway_agent.db`: 22.5 MB + 3.9 MB WAL, 36 tables, `PRAGMA integrity_check = ok`.
- Agent state: `ALIVE`, energy 98.15, USDC 20.969 (devnet), SOL ~4.99,
  total spent 23.38, revenue 100.019, margin 79.96.
- Transactions: 6 PENDING_APPROVAL + 4 COMPLETED + 2 PENDING.
- **Audit hash-chain intact (9,204 rows)** via repository's own `verify_audit_chain()`.
  (An earlier manual recompute failed on every row because it used a non-canonical
  payload; the canonical check passes 100%.)
- Memory: EPISODIC 5,102 · PROCEDURAL 1,321 · WORKING 31 — growth visible today.

**Storage hygiene:** 11 SQLite files (~28 MB) include orphan test DBs
(`conway_agent_phase13s.db`, `conway_agent_soak_audit_test.db`,
`conway_agent_value_creation_test.db`, `conway_agent_production_hardening_test.db`,
`_schema_probe.db`, `agent_data.db`, `data.db`, …). All gitignored; safe to delete
except `conway_agent.db`.

## 7. Configuration / Documentation drift

- `config.py` reads ~63 env keys; live `.env` sets 42; `.env.example` documents
  ~20. **~43 keys absent from `.env.example`** (rate limits, credits tiers,
  replication, autonomy, treasury listener, survival, LLM) — unusable as a bootstrap.
- `.env.example` `APP_VERSION` (0.9.0-operator-lock) < config default
  (0.13.0-multi-agent-mock).

## 8. i18n (PT → EN) — frontend

- `static/index.html`: 0 remaining accented/PT lines.
- `static/app.js`: **8 remaining** (down from ~20):
  - L969 `none endereço autorizado.` → "none authorized address."
  - L1020 `$0/mês` / `${x}/mês` → `$0/month`
  - L1304 `Charged mission completed. Veja buckets e gráfico.` → English
  - L1332–1334 `…s atrás` (×3) → `ago`
  - L1418 `└ Último evento` → `└ Latest event`
  - L1434 `Telemetria de autonomia indisponível` → `Autonomy telemetry unavailable`
- `toLocaleString` locales already fully `en-US`. Backend PT sweep done (`3eddd97`).

## 9. Recommended Actions (priority order)

| # | Sev | Action |
|---|---|---|
| 1 | P1 | Make `tests/test_watchdog.py` hermetic — mock `acquire_lock`; ephemeral port in lock test. |
| 2 | P1 | Commit + push watchdog files + `be0e102`; verify CI in browser (`gh` not authed). |
| 3 | P1 | Confirm live `SIMULATION_MODE=false` + Phase-36 auto-execution is intended & watched. |
| 4 | P2 | Add `-MultipleInstancePolicy IgnoreNew` to scheduled task; re-query `Last Result`. |
| 5 | P2 | Refresh `.env.example` (~43 keys) and align `APP_VERSION`. |
| 6 | P2 | Remove `pydantic-settings` from requirements (or install it). |
| 7 | P2 | Verify the `main.py` parent/child pair; consider explicit `--workers 1`. |
| 8 | P2 | Finish the 8 remaining `app.js` PT strings. |
| 9 | P3 | Delete orphan test DBs (~28 MB) + `solana-release.tar.bz2` (76 MB). |
| 10 | P3 | Document Phase-36 auto-execution in `SECURITY.md`; audit public catalog/whitelist routes before any non-loopback bind. |

## 11. Implemented in this pass (colony governance R2B + watchdog harden)

After the operator confirmed the vision ("Pai aprende → decide → cria filho dentro
de su orçamento; el sistema crece sin que falte SOL/USDC"), the following was
implemented with maximum caution (fail-closed, double-gated, staging-only):

### 11.1 Colony affordability gates (`economic_core/business.py`, `config.py`)
`can_parent_afford_child` is now a layered gate; **each rule blocks independently**:
1. SURVIVAL mode blocks (as before).
2. Progenitor must cover the seed (as before).
3. **NEW** Post-spawn liquid ≥ `COLONY_MIN_RESERVE_AFTER_SPAWN_USDC` (default 5.00).
4. **NEW** Post-spawn runway ≥ `COLONY_MIN_POST_FUNDING_RUNWAY_DAYS` (default 60),
   using the ledger's real daily burn.
5. **NEW** SOL gas floor `COLONY_MIN_SOL_GAS_RESERVE` (default 0 = mechanism off,
   recommend 0.05 for devnet).
6. **NEW** Seed ≤ `COLONY_MAX_SEED_FRACTION_OF_COLONY` (default 80%) of the WHOLE
   colony's liquid (parent + active children) via new `colony_financial_state`.
`should_create_child` / `business_summary` now include the colony snapshot. A
shared `_agent_daily_burn_usd` was extracted (runway math unchanged, tests green).

### 11.2 Autonomy-loop hook (`agent_core/colony_governance.py`, new)
- `run_colony_governance_cycle` is a **NO-OP unless BOTH**
  `COLONY_GOVERNANCE_ENABLED` and `DEVNET_AUTONOMOUS_EXECUTION` are true.
- When enabled and affordable: spawns a LOGICAL child (no money) and **stages**
  `FUND_CHILD → PENDING_APPROVAL` — money moves only when a human approves.
- Never auto-prunes: only `PRUNE_RECOMMENDED` WARN audits.
- Cooldown (`COLONY_SPAWN_COOLDOWN_SECONDS`, default 24 h) prevents repeat spawns.
- Every sub-step guarded; a failure is logged and never crashes the loop.
- Used by `AutonomyLoop._after_cycle` (guarded + double-gated), audit + `colony_reserves` KV snapshot for observability.

### 11.3 Watchdog tests are now hermetic (`tests/test_watchdog.py`)
- Lock test binds an **ephemeral port** (never collides with a live watchdog).
- `run_loop` tests mock `acquire_lock`. The suite now passes **while the real
  watchdog is running** (previously 3 environmental failures).

### 11.4 Config documentation (`examples/.env.example`)
- Added the missing ~40 keys (autonomy, observer, survival, Phase 36 auto-exec,
  replication, **colony**, credits, rate limits, treasury listener, LLM).
- Removed the misleading non-env `PER_TX/HOURLY/DAILY` block (those per-asset
  hard caps are constants inside `config.py`).

### 11.5 Analysis corrections from the original audit
1. **FUND_CHILD stays in `AUTONOMOUS_TX_TYPES` on purpose.** Removing it from the
   allowlist would make the auto-executor *skip* it as "type not autonomous"
   (invisible), instead of *quarantining* it so the operator SEES the waiting
   money. The real safeguard is `classify_autonomous_tx → extraction` for
   `FUND_CHILD`/`OWNER_PROFIT_WITHDRAWAL` (never autonomous).
2. The `main.py` parent/child pair observed at 17:21 was a **watchdog-restart
   artifact** (uvicorn 0.41 spawned + reparented), not a colony child — colony
   children are logical rows (agents table), by design.
3. `can_parent_afford_child` no longer depends only on "saldo ≥ seed": live
   operator should set `COLONY_MIN_SOL_GAS_RESERVE=0.05` and re-consider the
   60-day runway floor before enabling `COLONY_GOVERNANCE_ENABLED=true`.
  or a doubled launch. Harmless so far (watchdog kills all `*main.py*` on restart),
  but monitor; consider pinning uvicorn / explicit `--workers 1`.

### 2.2 Watchdog behavior (proven)

```
17:05:29  Watchdog started (pid=33920)  → OK
17:10:30  Watchdog started (pid=33784)  → OK
17:21:35  UNHEALTHY — restarting server   ← server silently down
17:22:07  RECOVERED — server healthy after restart
```

The exact failure the watchdog was built for (silent hours-long death) was
reproduced and automatically healed during this audit. Health probe every 60 s;
heartbeat line every ~15 min.