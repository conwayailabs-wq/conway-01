# PHASE SIGNER HARDENING — Post-Rotation / ACL Verification

Date: 2026-09-28. Verified from metadata and hashes only.

**STATUS: BLOCKED**

The machine shows **no trace** of the credential rotation or of the Option B ACL having been applied:
- every credential still hashes to a pre-rotation (exposed) value;
- the key ACL is unchanged;
- the `conway-signer` account does not exist;
- the plan's ACL backup file does not exist;
- none of the plan's commands appear in the PowerShell history.

Possible explanations: the steps were run on another machine or profile, against another path, or failed silently. From this host's perspective, the old credentials are **still operational**.

In this phase: no signer or agent started, no signing, no RPC, no broadcast, no Solana transaction. No secret value was displayed. Comparisons were SHA-256 in memory against `.secrets/old_credential_hashes.json`.

> This report does not claim a secure signer, or production, real-money or mainnet readiness.

---

## 1. Signer token

| copy | location | status |
|---|---|---|
| server | `C:\conway-secrets\signer_auth_token` (mtime **2026-09-14 22:59**, unchanged) | **OLD_REFERENCE** |
| client | `.secrets\.env` `MAINNET_SIGNER_TOKEN` | **OLD_REFERENCE** |
| server alternative | `.secrets\.env` `SIGNER_AUTH_TOKEN` | UNSET |
| server vs client | — | MATCH (both the old value) |

The old token **is still the operational credential**.

## 2. Operator token

`.secrets\.env` `OPERATOR_TOKEN` → **OLD_REFERENCE**

## 3. DEV_RESET_TOKEN

`.secrets\.env` `DEV_RESET_TOKEN` → **OLD_REFERENCE**

## 4. Twitter/X (5 credentials, `.secrets\.env`)

| variable | status |
|---|---|
| `TWITTER_API_KEY` | **OLD_REFERENCE** |
| `TWITTER_API_SECRET` | **OLD_REFERENCE** |
| `TWITTER_ACCESS_TOKEN` | **OLD_REFERENCE** |
| `TWITTER_ACCESS_SECRET` | **OLD_REFERENCE** |
| `TWITTER_CLIENT_SECRET` | **OLD_REFERENCE** |

If they were regenerated in the X Developer Portal, the stored values are now dead, but they were not replaced locally. Whether they were revoked cannot be verified without authenticating, which is not allowed here.

## 5. OpenAI

| check | result |
|---|---|
| `OPENAI_API_KEY` in `.secrets\.env` / `.env` | UNSET |
| `config` loads `OPENAI_API_KEY` | **no** (removed; tested) |
| runtime modules depending on it | **none** (Ollama-only policy; static test) |
| Windows **user** environment variable | **still present, OLD_REFERENCE** (the exposed `sk-proj-` key) → **not removed** |
| revocation at OpenAI | cannot be verified from here |

## 6. Signer key ACL (metadata only)

| object | owner | inheritance | FullControl | Write (Modify) | Read |
|---|---|---|---|---|---|
| `C:\conway-secrets\` | Administradores | **inherited from `C:\`** | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |
| `signer.key` | Administradores | inherited | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |
| `signer_auth_token` | jefra | inherited | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |
| `operator_1.key` | Administradores | inherited | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |

Access tests (the file was opened and closed immediately; no content read):

| check | expected | observed |
|---|---|---|
| signer service account can read | yes | **account `conway-signer` does not exist** |
| agent account (`jefra`) cannot read `signer.key` | denied | **READ ALLOWED** |
| agent account cannot write `signer.key` | denied | **WRITE ALLOWED** |
| agent account cannot read `signer_auth_token` | denied | **READ ALLOWED** |
| IDE account (same `jefra`) has no access | none | **has read and write** |
| unauthorized users (including `CodexSandboxOffline` / `CodexSandboxOnline`) have no write | none | **Modify, via Authenticated Users** |
| ACL backup from plan step 0 | exists | **not found** |
| Security log account creation (4720) today | present | none |

Classification: **CRITICAL (unchanged)**.

## 7. Wallet

- **CURRENT WALLET PRESERVED**: `AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc`
- **WALLET KEY = COMPROMISED**
- No new wallet, no balance movement, no change of public address.

## 8. Secret scanner (`scripts/secret_scan.py`)

`--tracked`: 9 findings, **all in the two files pending purge**:

```
CREDENTIAL_ASSIGNMENT:TWITTER_ACCESS_SECRET  CRITICAL_BUGS_REPORT.md:18  sha256:eecd2e503aa8  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_ACCESS_TOKEN   CRITICAL_BUGS_REPORT.md:17  sha256:ff38f6a981a7  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_API_KEY        CRITICAL_BUGS_REPORT.md:19  sha256:168833540891  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_API_SECRET     CRITICAL_BUGS_REPORT.md:20  sha256:1bd396f5a052  [REDACTED]
CREDENTIAL_ASSIGNMENT:DEV_RESET_TOKEN        config_dump.txt:49          sha256:b214eeceb50d  [REDACTED]
CREDENTIAL_ASSIGNMENT:MAINNET_SIGNER_TOKEN   config_dump.txt:87          sha256:a836d5ff0a33  [REDACTED]
CREDENTIAL_ASSIGNMENT:OPENAI_API_KEY         config_dump.txt:105         sha256:d19a8b522f25  [REDACTED]
CREDENTIAL_ASSIGNMENT:OPERATOR_TOKEN         config_dump.txt:106         sha256:807e550fb580  [REDACTED]
OPENAI_API_KEY                               config_dump.txt:105         sha256:d19a8b522f25  [REDACTED]
```

`--history`: the same 9, in blobs `0db74c1eda` (commit `e45030f`) and `5fe2e6c4e1` (commit `7a460f4`), plus:

```
SOLANA_KEYPAIR_JSON  scripts/remote_signer_server.py:18  sha256:adc308e8a523  blob:64dabc8208  [REDACTED]
```

The fingerprints are **identical to the previous verification**, which is consistent with no rotation having happened.

## 9. Signer state

**OFF**:
- nothing listening on :8443;
- the only Python processes are the IDE Pylint LSP pair;
- `ConwayAgentWatchdog` is Disabled.

Even if started, the hardened server rejects every signing request (no policy file and no replay store; hardening step 1).

## 10. Tests (safe subset)

Files run:
- `test_signer_key_acl.py` (**new**)
- `test_signer_server_policy.py`
- `test_secret_remediation_guards.py`
- `test_no_local_llm.py`
- `test_phase2f_post_audit_self_coding_isolation.py`
- `test_docker_secret_hardening.py`
- `test_phase5_hardening.py`
- `test_llm.py`

| passed | failed | skipped | errors | xfailed |
|---|---|---|---|---|
| 169 | 0 | 0 | 0 | 5 |

The 5 strict xfails are **open findings**, not passes:
- `test_signer_key_acl.py` ×3 (new, pending operator action):
  - broad groups are still on the signer secrets;
  - the agent account can still read and write the key;
  - the `conway-signer` account is missing.
  - They flip to XPASS (and fail the run) once Option B is applied, at which point the markers are removed.
- `test_known_exposed_files_purged`: the two tracked secret files.
- `test_compose_effective_env_not_mainnet`: compose `env_file`.

No financial runtime test was executed.

## 11. What clears BLOCKED (operator, on THIS machine)

1. Run the rotation snippet from `PHASE_SIGNER_HARDENING_STEP1_REPORT.md` §6 in a plain PowerShell window, **before** the ACL change. It writes the new signer token to `C:\conway-secrets\signer_auth_token` and the same value to `.secrets\.env`, plus new `OPERATOR_TOKEN` / `DEV_RESET_TOKEN`.
2. Put the regenerated X/Twitter credentials into `.secrets\.env` with an editor.
3. Delete the Windows **user** variable `OPENAI_API_KEY` (System Properties → Environment Variables → User), after revoking the key in the OpenAI dashboard.
4. In an **Administrator** PowerShell, run §4 Option B (ACL backup → `New-LocalUser conway-signer` → `icacls` → deny-logon rights).
5. Ask for this verification again. It will report `NEW` / `MISMATCH` per credential and re-run `test_signer_key_acl.py`. After Option B, the server-side token file will read `UNKNOWN (access denied)` from the agent account, which is the expected result; the client/server match is then confirmed from the elevated side or by the signer's startup log (auth ON, no DRIFT).
