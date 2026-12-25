# PHASE SIGNER HARDENING — Verify Manual Rotation + ACL

Date: 2026-09-29. Verified from metadata and hashes only.

**STATUS: BLOCKED**

All 10 credentials are still `OLD_REFERENCE`. The signer-key ACL is unchanged, and the `conway-signer` account does not exist. This is the same state as the previous verification (2026-09-28).

> Method: each value was compared as SHA-256, in memory, against `.secrets/old_credential_hashes.json` (hashes of the exposed pre-rotation values). Only the status is shown. The key file was never opened for reading its content: access checks open and close the handle only. Nothing was started, signed, broadcast or queried over RPC.

---

## 1–6. Credentials

| # | credential | location | status |
|---|---|---|---|
| 1 | signer auth token | `C:\conway-secrets\signer_auth_token` (mtime **2026-09-14 22:59**) | **OLD_REFERENCE** |
| 2 | `MAINNET_SIGNER_TOKEN` | `.secrets\.env` | **OLD_REFERENCE** (server vs client: MATCH, both old) |
| 3 | `OPERATOR_TOKEN` | `.secrets\.env` | **OLD_REFERENCE** |
| 4 | `DEV_RESET_TOKEN` | `.secrets\.env` | **OLD_REFERENCE** |
| 5 | `TWITTER_API_KEY` | `.secrets\.env` | **OLD_REFERENCE** |
| 5 | `TWITTER_API_SECRET` | `.secrets\.env` | **OLD_REFERENCE** |
| 5 | `TWITTER_ACCESS_TOKEN` | `.secrets\.env` | **OLD_REFERENCE** |
| 5 | `TWITTER_ACCESS_SECRET` | `.secrets\.env` | **OLD_REFERENCE** |
| 5 | `TWITTER_CLIENT_SECRET` | `.secrets\.env` | **OLD_REFERENCE** |
| 6 | `OPENAI_API_KEY` | `.secrets\.env` / runtime config | UNSET (not loaded by config; no runtime dependency) |
| 6 | `OPENAI_API_KEY` | **Windows user environment** | **OLD_REFERENCE** (still present) |

**File timestamps:**
- `.secrets\.env`: last modified **2026-09-28 15:39:51**. That edit was this assistant's LLM-policy comment change, not an operator rotation.
- `.env`: 2026-09-28 14:30:45 (also this assistant's edit).

**Other copies on this machine:** a search of the user profile and `C:\` (depth 6; key names and timestamps only) for `.env` files changed in the last two days that contain the token keys found **only** those two files. There is no other copy of the repo or secrets directory with rotated values.

## 7. Signer key ACL

| object | owner | inheritance | FullControl | Write (Modify) | Read |
|---|---|---|---|---|---|
| `C:\conway-secrets\` | Administradores | **inherited from `C:\`** (not protected) | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |
| `signer.key` | Administradores | inherited | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |
| `signer_auth_token` | jefra | inherited | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |

| account | expected | observed |
|---|---|---|
| signer service account `conway-signer` | exists, Read | **does not exist** |
| agent account (`jefra`) | no access | **Read ALLOWED, Write ALLOWED** (key and token) |
| IDE / AI agents (run as `jefra`) | no access | **Read and Write** |
| other local users (`CodexSandboxOffline` / `CodexSandboxOnline`) | no access | **Modify** via Authenticated Users |
| ACL backup file from §4 step 0 | present | **absent** |

Classification: **CRITICAL (unchanged)**.

## 8. Secret scanner (`scripts/secret_scan.py`)

`--tracked`: 9 findings, all in the two files pending purge. `--history`: 10 findings. The fingerprints are identical to the previous verification.

```
CREDENTIAL_ASSIGNMENT:TWITTER_ACCESS_SECRET  CRITICAL_BUGS_REPORT.md:18  sha256:eecd2e503aa8  blob:0db74c1eda (e45030f)  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_ACCESS_TOKEN   CRITICAL_BUGS_REPORT.md:17  sha256:ff38f6a981a7  blob:0db74c1eda (e45030f)  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_API_KEY        CRITICAL_BUGS_REPORT.md:19  sha256:168833540891  blob:0db74c1eda (e45030f)  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_API_SECRET     CRITICAL_BUGS_REPORT.md:20  sha256:1bd396f5a052  blob:0db74c1eda (e45030f)  [REDACTED]
CREDENTIAL_ASSIGNMENT:DEV_RESET_TOKEN        config_dump.txt:49          sha256:b214eeceb50d  blob:5fe2e6c4e1 (7a460f4)  [REDACTED]
CREDENTIAL_ASSIGNMENT:MAINNET_SIGNER_TOKEN   config_dump.txt:87          sha256:a836d5ff0a33  blob:5fe2e6c4e1 (7a460f4)  [REDACTED]
CREDENTIAL_ASSIGNMENT:OPENAI_API_KEY         config_dump.txt:105         sha256:d19a8b522f25  blob:5fe2e6c4e1 (7a460f4)  [REDACTED]
CREDENTIAL_ASSIGNMENT:OPERATOR_TOKEN         config_dump.txt:106         sha256:807e550fb580  blob:5fe2e6c4e1 (7a460f4)  [REDACTED]
OPENAI_API_KEY                               config_dump.txt:105         sha256:d19a8b522f25  blob:5fe2e6c4e1 (7a460f4)  [REDACTED]
SOLANA_KEYPAIR_JSON                          scripts/remote_signer_server.py:18  sha256:adc308e8a523  blob:64dabc8208 (e3b8703…)  [REDACTED]   (history only)
```

## 9. Runtime state

| check | result |
|---|---|
| Agent | **OFF** (nothing on :8000; only the IDE Pylint LSP Python pair running) |
| `is_paused` | **1** (`agents.conway-01`: paused=1, killed=0) |
| Watchdog | **Disabled** (`ConwayAgentWatchdog`) |
| Signer | **OFF** (nothing on :8443). The hardened server would reject any signing request anyway. |
| Wallet | **CURRENT WALLET PRESERVED** `AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc`; **WALLET KEY = COMPROMISED** |
| On-chain activity | **zero** since 2026-09-28 06:00: 0 trade proposals, 0 transactions, 0 audit events after the 2026-09-28 08:26:06 pause |

## 10. Tests (safe subset)

Files run:
- `test_signer_key_acl.py`
- `test_signer_server_policy.py`
- `test_secret_remediation_guards.py`
- `test_no_local_llm.py`
- `test_phase2f_post_audit_self_coding_isolation.py`
- `test_docker_secret_hardening.py`
- `test_phase5_hardening.py`
- `test_llm.py`

| passed | failed | skipped | errors | xfail |
|---|---|---|---|---|
| 169 | 0 | 0 | 0 | 5 |

The xfails are open findings:
- `test_signer_key_acl` ×3: the ACL is not applied, the agent account can read and write the key, and the `conway-signer` account is missing.
- `test_known_exposed_files_purged`: the two tracked secret files.
- `test_compose_effective_env_not_mainnet`: the compose `env_file`.

No XPASS, which would have indicated a change.

## 11. Why nothing is detected, and what to check

The changes described are not present **in the files and on the machine this verification reads**:
- `C:\conway-secrets\*`
- `<OPERATOR_HOME>\.gemini\antigravity-ide\scratch\conway-autonomous-agent\.secrets\.env`
- the Windows user environment
- the local accounts and ACLs

Things to check on the operator side:
1. **Was the rotation script run against this exact path?** `$envFile` must be `<OPERATOR_HOME>\.gemini\antigravity-ide\scratch\conway-autonomous-agent\.secrets\.env`, and the token file `C:\conway-secrets\signer_auth_token`. Writing the token file as `jefra` works *before* Option B.
2. **Did the snippet error?** Common causes:
   - running it in a window where the `function` definitions were not pasted first;
   - an execution-policy block;
   - the Option B ACL having been applied first, so `jefra` can no longer write `C:\conway-secrets`.
3. **Was Option B run in an elevated window?** `New-LocalUser` and `icacls /inheritance:r` fail without elevation. Look for red error text, and check `Test-Path "$env:USERPROFILE\Documents\conway-secrets-acl-backup.txt"`: it should be `True` after step 0.
4. **Is it the same machine and the same Windows user?** This host is `ADMODEUS77`, user `jefra`.
5. The OpenAI user variable is removed via System Properties → Environment Variables → *User variables* (not System variables). New terminals then no longer see it.

Error messages can be shared, without any token or key values. After the steps succeed, the same verification will show `NEW` per credential, `UNKNOWN (access denied)` for the server token file from the agent account (expected after Option B), and XPASS on the 3 ACL tests.
