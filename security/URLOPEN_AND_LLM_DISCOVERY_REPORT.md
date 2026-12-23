# BEFORE-AND-AFTER SECURITY REPORT: `urlopen_no_redirect` & CENTRAL LLM SKILL DISCOVERY

**Date:** 2026-11-17  
**Branch:** `security/conway-cyber-defense-skill`  
**Scope:** Individual inspection of 4 `urllib.request.urlopen` occurrences, migration to `security.network.urlopen_no_redirect()`, and central Ollama/AgentCore LLM discovery & invocation of the 3 `conway-cyber-defense` capabilities.

---

## 1. Individual Inspection of `urllib.request.urlopen` Occurrences

All 4 occurrences flagged by Bandit `B310` were inspected against `security/network.py:urlopen_no_redirect(req, timeout)`:

| # | File & Line | Purpose | URL / SSRF Guard | Redirect Risk (Before) | TLS & Timeout | Response Size | After Patch |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `payment_service/x402_buyer.py:171` | Initial x402 probe `POST` | `_is_public_https_url()` (HTTPS only, blocks localhost/private IPs; no DNS resolution) | **Vulnerable**: 301/302/307 followed automatically | Standard TLS cert check; `timeout=15` | Unbounded `resp.read()` (kept for `_FakeResp.read()` mock compat) | `urlopen_no_redirect(req, timeout=15)` — 3xx raises `HTTPError` |
| 2 | `payment_service/x402_buyer.py:210` | Paid x402 `POST` with `PAYMENT-SIGNATURE` | `_is_public_https_url()` | **High Risk**: redirect could leak `PAYMENT-SIGNATURE` header | Standard TLS cert check; `timeout=20` | Unbounded `paid_resp.read()` (kept for mock compat) | `urlopen_no_redirect(paid_req, timeout=20)` — 3xx raises `HTTPError` |
| 3 | `api/routes_storefront_api.py:56` | Solana RPC `getSlot` telemetry | `config.SOLANA_RPC_URL` (trusted config) | Could follow malicious RPC redirect | Standard TLS cert check; `timeout=1.5` | Small JSON RPC response | `urlopen_no_redirect(req, timeout=1.5)` |
| 4 | `api/routes_storefront_api.py:93` | Solana RPC `getLatestBlockhash` | `config.SOLANA_RPC_URL` (trusted config) | Could follow malicious RPC redirect | Standard TLS cert check; `timeout=4.0` | Small JSON RPC response | `urlopen_no_redirect(req, timeout=4.0)` |

### `security.network.urlopen_no_redirect` Verification
- **Redirect behavior**: `_RefuseRedirects` (`HTTPRedirectHandler`) raises `urllib.error.HTTPError(req.full_url, code, f"redirect refused ({code})", headers, fp)` on any `3xx` response.
- **TLS validation**: Uses `urllib.request.build_opener(_RefuseRedirects)` which retains Python's default `HTTPSHandler` (full certificate & hostname verification).
- **x402 Flow Compatibility**: `402 Payment Required` continues to raise `urllib.error.HTTPError` with `err.code == 402`, preserving exact `parse_402_payment_required()` flow. Verified via `tests/test_x402_buyer.py` (including new `test_execute_x402_purchase_refuses_redirect`).

---

## 2. Central Ollama LLM Discovery & Invocation

### Before
- `consult_cyber_defense`, `triage_vulnerability`, and `validate_prompt_safety` were only registered if `register_cyber_defense_skills()` was called manually.
- `AgentCore._build_tool_schemas()` (which feeds tool schemas to `OllamaAdapter` / `FakeLLMAdapter`) only iterates `ALLOWED_TOOLS`, and `agent_core/policy_engine.py` defaulted unknown tools to `HIGH` risk (filtered out).

### After
- Added `_cyber_defense_bridge` and registered all 3 read-only tools in `agent_core/tools.py` (`ALLOWED_TOOLS` + `_ensure_registry()`).
- Marked all 3 tools as `"LOW"` risk in `agent_core/policy_engine.py:_TOOL_RISK`.
- Updated `tests/test_trust_provenance_and_isolation.py:260` (`len(ALLOWED_TOOLS) == 26`).
- Verified in `tests/test_cyber_defense_skill.py::test_agent_core_llm_discovery_and_invocation`:
  - `AgentCore._build_tool_schemas()` exposes all 3 tools with rich `input_schema`.
  - `execute_tool()` invokes all 3 tools cleanly; malicious injection passed to `validate_prompt_safety` is additionally intercepted at the policy boundary (`ToolBlockedError`).

---

## 3. Before-and-After Evidence

| Metric | Before | After |
| :--- | :--- | :--- |
| **Bandit (`x402_buyer.py` + `routes_storefront_api.py`, 921 LOC)** | 4 Medium (`B310`), 0 High | **0 Medium, 0 High** (`No issues identified`) |
| **Core Regression + Isolation + Cyber Defense Suites** | 110 passed | **115 passed, 51 subtests passed (24.07s)** |
| **Institutional Claims (`scripts/claims_check.py`)** | 10 OK, 0 FAIL | **10 OK, 0 PENDING, 0 FAIL** |
| **x402 Redirect Refusal Test** | Not tested | `test_execute_x402_purchase_refuses_redirect` **PASSED** |
| **Central LLM Tool Discovery & Execution** | Not discoverable by `AgentCore` | `test_agent_core_llm_discovery_and_invocation` **PASSED** |

---

## 4. Remaining Risks & Rollback Instructions

### Remaining Risks
1. **Unbounded `.read()` in `x402_buyer.py`**: Mock `_FakeResp.read()` in `test_x402_buyer.py` takes 0 args, so bounded `resp.read(max_bytes)` was deferred to avoid breaking existing mock contracts.
2. **DNS-based SSRF in `_is_public_https_url`**: `_is_public_https_url` checks IP literals and hostnames (`localhost`, `.local`), but does not resolve DNS like `security.network.is_internal_network_url`.
3. **`test_native_card_multirail.py` / `test_solana_hardening_improvements.py`**: Timed out / hung during combined run and was cancelled; not claimed as executed.

### Rollback Instructions
All changes are isolated on branch `security/conway-cyber-defense-skill`. To revert:
```bash
git checkout feat/cognitive-reasoning-index
git branch -D security/conway-cyber-defense-skill
```
Or to revert only this patch commit on `security/conway-cyber-defense-skill`:
```bash
git revert HEAD
```
