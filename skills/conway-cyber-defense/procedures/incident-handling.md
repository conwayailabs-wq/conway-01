# Procedure: Incident Handling & Containment Playbook

## Objective
Standardized operational steps for Conway-01 and the human operator when a live security incident or high-severity anomaly is detected.

## Phase 1: Detection & Immediate Containment
1. **Tripping the Circuit Breaker**:
   - If repeated failed signatures or anomalies are detected, the autonomous runner immediately halts transaction generation.
2. **Setting Fail-Closed State**:
   - Mutating routes reject incoming work requests with `503 Service Unavailable (Security Quarantine Active)`.
3. **Preserving Active Workloads**:
   - DO NOT terminate Monero mining or local Ollama processes unless explicitly ordered by human operator.
   - Keep network audit logs intact.

## Phase 2: Evidence Collection & Preservation
1. Query `audit_logs` for entries within the incident window:
   ```sql
   SELECT timestamp, event, level, message, details FROM audit_logs
   WHERE timestamp >= datetime('now', '-2 hours')
   ORDER BY id DESC;
   ```
2. Capture system resource snapshots (CPU, active sockets, gateway logs).
3. Export cryptographic audit hash bundle using `audit/hash_chain.py:export_audit_bundle()`.

## Phase 3: Root Cause Analysis
1. Reconstruct the attack sequence (IP origin, headers, parameter payloads).
2. Identify the specific code path or configuration weakness exploited.

## Phase 4: Recovery & Restoration
1. Apply targeted patch in a dedicated hotfix branch.
2. Validate with automated regression tests (`pytest`).
3. Require explicit human operator approval before clearing quarantine and restoring normal autonomous operation.

