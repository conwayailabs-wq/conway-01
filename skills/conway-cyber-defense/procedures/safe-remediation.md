# Procedure: Safe & Non-Breaking Security Remediation

## Objective
Establish engineering rules for authoring security patches in Conway-01 to ensure that fixes never introduce operational regressions or financial instability.

## Core Rules for Security Patches

### 1. Fail-Closed Default
- If an authorization, signature, or payment verification check encounters an unhandled exception or malformed payload, it MUST fail closed (reject access / refuse payment).
- Never use fallback values that inadvertently grant administrative or spending privileges.

### 2. Backward Compatibility & Test Isolation
- All unit, integration, and property tests must pass before a remediation branch can be merged.
- In-memory mock profiles and test isolation fixtures (`conftest.py`) must remain hermetic and NEVER connect to live Solana Mainnet or rewrite production databases.

### 3. Step-by-Step Remediation Workflow
1. **Branch Creation**: Always work on a separate branch (`security/<issue-description>`).
2. **Reproducible Test First**: Write a failing regression test in `tests/` capturing the exact vulnerability scenario.
3. **Targeted Minimal Edit**: Apply the simplest defensive fix directly addressing the root cause (e.g., parameterizing query, adding constant-time comparison).
4. **Test Verification**: Verify the regression test passes, along with the full canonical test suite (46+ tests).
5. **Human Review & Approval**: Present the git diff, test evidence, and risk analysis to the human operator for explicit merge consent.

