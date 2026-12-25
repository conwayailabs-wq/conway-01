# PHASE 2B — FORENSIC VERIFICATION REPORT
**Status:** FORENSIC READ-ONLY
**Target:** Autonomous Runtime & Tool/Authority Security Layer

## 1. HEARTBEAT VS AUTONOMY LOOP
- **Finding:** The runtime is driven by `agent_core/autonomy_loop.py` (`AutonomyLoop`), which orchestrates `ProductionRunner.run_cycle()`. 
- **Legacy Artifact:** `agent_core/heartbeat.py` exists but is deprecated/legacy and not used in the main production path.
- **Heartbeat Nature:** VERIFIED. It is a **process-local** thread (`daemon=True`) spun up by `start()`. It relies on external stimuli (`consume_next_wake_event()`) or elapsed interval time to trigger a production cycle, rather than an external distributed cron.
- **Status:** VERIFIED.

## 2. SCHEDULER (DURABLE_SCHEDULER)
- **Finding:** The system does NOT have a class explicitly named `DurableScheduler`.
- **Mechanism:** Scheduling is achieved via an in-memory loop (`autonomy_loop.py`) combined with KV storage (`autonomy_kv_get("sleep_until")`) and the SQLite-backed event/task queue (`agent_tasks_v2` in `task_engine.py` and `consume_next_wake_event()`).
- **Separation:** VERIFIED. The scheduler is strictly separate from the authorization logic (handled in `policy_engine.py` / `policy/engine.py`).
- **Status:** MISSING (`DurableScheduler` class is absent as requested to mark).

## 3. WATCHDOG
- **Finding:** The watchdog is implemented externally in `scripts/watchdog.py`.
- **Mechanism:** It operates as a separate script that continuously polls `GET /api/health` every 60s. If unhealthy, it kills stale main processes and restarts the server detached.
- **Network & Gateways:** It also actively probes the remote signer (`127.0.0.1:8443`) and the storefront gateway (`:8787`). If the signer goes down, it kills and restarts it, treating a lost signer as a fatal condition for the agent's autonomy.
- **Survival Check:** The watchdog directly evaluates `funds_ok()` and `rental_verdict()`. If the agent is definitively `DEAD` (e.g., unpaid rent), the watchdog stops supervision and intentionally leaves the server dead.
- **Status:** VERIFIED.

## 4. SURVIVAL / IDLE TIER (DEAD HARD-STOP)
- **Finding:** The survival gate is rigorously enforced at the very beginning of the cycle in `autonomy_loop.py` (`_run_cycle()`).
- **Mechanism:** It evaluates `get_survival_state()` and `credits_tier_or_none`. If the agent's tier is `DEAD` or its credit fuel is `DEAD`, the loop short-circuits. It persists a `DEAD` skipped cycle and immediately returns, never instantiating a cognitive context or spending LLM tokens.
- **Status:** VERIFIED.

## 5. TOOL SYSTEM
- **Finding:** The tool environment is locked down in `agent_core/tools.py`.
- **Mechanism:** The `ALLOWED_TOOLS` dictionary is the *single source of truth*.
- **Security:** `BLOCKED_TOOLS` explicitly bans `shell`, `exec`, `eval`, and transaction-signing tools. All tools return dictionaries and are restricted to read-only APIs or strictly guarded local DB writes (e.g., invoices/lessons). Network I/O is allowed only through research tools that implement upstream SSRF protections.
- **Status:** VERIFIED.

## 6. AUTHORITY MATRIX & CREATOR AUTHORITY
- **Finding:** Managed centrally by `agent_core/policy_engine.py` (`PolicyEngine`).
- **Mechanism:**
  - `derive_authority(task_type, source)` maps origins to three tiers: `system`, `agent`, and `external`. Creator/agent tasks are `agent` authority; unknown/autonomous ticks are treated as `external` (least privilege).
  - `tool_risk_level(tool_name)` assigns risk: `LOW`, `MEDIUM`, or `HIGH`.
  - The matrix is enforced in `evaluate_tool()`:
    - **HIGH risk** tools (e.g., `transfer`, `swap`) are quarantined and require staged human approval.
    - **MEDIUM risk** tools called by `external` authority must pass a spend gate (`economic_core.spend.check_limit`) before execution.
- **Status:** VERIFIED.

## CONCLUSION
The Autonomy Runtime and Authority Security Layer match the stated "MASTER PROJECT KNOWLEDGE" invariants. The system relies on a local background thread for its loop, an external `watchdog.py` for process resilience, and a strict `ALLOWED_TOOLS` + `policy_engine.py` matrix to prevent unauthorized or unfunded cognitive/financial actions. `DurableScheduler` as a distinct class does not exist. No code, DB, or production modifications were made during this forensic audit.
