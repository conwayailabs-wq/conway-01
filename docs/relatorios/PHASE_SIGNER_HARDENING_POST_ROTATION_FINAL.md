# PHASE SIGNER HARDENING — Verify Existing Manual Rotation (Final)

Date: 2026-09-29. Read-only verification from metadata and hashes.

**STATUS: BLOCKED**

None of the required conditions is met on this machine:
- the signer token, `MAINNET_SIGNER_TOKEN`, `OPERATOR_TOKEN`, `DEV_RESET_TOKEN` and all 5 `TWITTER_*` are **OLD_REFERENCE**;
- the `OPENAI_API_KEY` user variable is **still present**;
- the ACL is **not secure**.

> This report does not claim a secure signer, or production, real-money or mainnet readiness.
>
> **Method (no value displayed, no secret leaves memory):**
> - Each current value was hashed with SHA-256 and compared against (a) `.secrets/old_credential_hashes.json` and (b) **independent, dated evidence**: the git blobs `7a460f4:config_dump.txt` (committed 2026-09-17) and `e45030f:CRITICAL_BUGS_REPORT.md` (committed 2026-09-21).
> - Source (b) rules out the possibility that the registry wrongly captured already-rotated values: a value identical to one committed on 09-17 or 09-21 **cannot** be a rotation performed afterwards.

---

## 1–3. Credentials

| credential | location | status | also identical to the dated git value of |
|---|---|---|---|
| signer auth token | `C:\conway-secrets\signer_auth_token` (mtime 2026-09-14 22:59) | **OLD_REFERENCE** | 2026-09-17 (`7a460f4`) |
| `MAINNET_SIGNER_TOKEN` | `.secrets\.env` | **OLD_REFERENCE** | 2026-09-17 |
| `OPERATOR_TOKEN` | `.secrets\.env` | **OLD_REFERENCE** | 2026-09-17 |
| `DEV_RESET_TOKEN` | `.secrets\.env` | **OLD_REFERENCE** | 2026-09-17 |
| `TWITTER_API_KEY` | `.secrets\.env` | **OLD_REFERENCE** | 2026-09-21 (`e45030f`) |
| `TWITTER_API_SECRET` | `.secrets\.env` | **OLD_REFERENCE** | 2026-09-21 |
| `TWITTER_ACCESS_TOKEN` | `.secrets\.env` | **OLD_REFERENCE** | 2026-09-21 |
| `TWITTER_ACCESS_SECRET` | `.secrets\.env` | **OLD_REFERENCE** | 2026-09-21 |
| `TWITTER_CLIENT_SECRET` | `.secrets\.env` | **OLD_REFERENCE** | (not in git; matches the pre-rotation registry) |

**Signer token server vs client:** **MATCH**. The server file equals `MAINNET_SIGNER_TOKEN`, but both are the old value.

**File timestamps:**
- `.secrets\.env` last modified **2026-09-28 15:39:51**, by this assistant (LLM-policy comment), before any claimed rotation.
- `C:\conway-secrets\signer_auth_token`: **2026-09-14 22:59:28**.
- A search of the user profile and `C:\` found no other `.env` with these keys modified in the last two days.

## 4. OpenAI

| check | result |
|---|---|
| loaded by runtime `config` | **no** (the attribute was removed; tested) |
| in `.secrets\.env` / `.env` | UNSET |
| runtime OpenAI callers | **none** (Ollama-only LLM policy; static test passes) |
| Windows **user** environment `OPENAI_API_KEY` | **PRESENT, OLD_REFERENCE**: identical to the key committed in `config_dump.txt` on 2026-09-17 |
| Windows machine environment | absent |
| Revoked at OpenAI | cannot be verified without authenticating (not allowed) |

Required status "ABSENT/REVOKED": **not met** (the variable is still present).

## 5. Signer key ACL

| object | owner | inheritance | FullControl | Write | Read |
|---|---|---|---|---|---|
| `C:\conway-secrets\` | Administradores | inherited from `C:\` | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |
| `signer.key` | Administradores | inherited | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |
| `signer_auth_token` | jefra | inherited | Administradores, SYSTEM | **Authenticated Users** | Authenticated Users, **Users** |

| account | result |
|---|---|
| signer service account `conway-signer` | **does not exist** |
| agent / IDE / operator user `jefra` | `signer.key` **Read ALLOWED, Write ALLOWED**; token **Read ALLOWED, Write ALLOWED** |
| other local users (Codex sandbox accounts) | **Modify** via Authenticated Users |
| ACL backup from the plan (§4 step 0) | absent |

ACL status: **NOT SECURE (CRITICAL)**.

## 6. Secret scanner

The `--tracked` and `--history` output is identical to the previous runs:
- 9 tracked findings, all in `config_dump.txt` and `CRITICAL_BUGS_REPORT.md`;
- 10 history findings, the same 9 plus the signer key in blob `64dabc8208`.

```
CREDENTIAL_ASSIGNMENT:TWITTER_ACCESS_SECRET  CRITICAL_BUGS_REPORT.md:18  sha256:eecd2e503aa8  blob:0db74c1eda  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_ACCESS_TOKEN   CRITICAL_BUGS_REPORT.md:17  sha256:ff38f6a981a7  blob:0db74c1eda  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_API_KEY        CRITICAL_BUGS_REPORT.md:19  sha256:168833540891  blob:0db74c1eda  [REDACTED]
CREDENTIAL_ASSIGNMENT:TWITTER_API_SECRET     CRITICAL_BUGS_REPORT.md:20  sha256:1bd396f5a052  blob:0db74c1eda  [REDACTED]
CREDENTIAL_ASSIGNMENT:DEV_RESET_TOKEN        config_dump.txt:49          sha256:b214eeceb50d  blob:5fe2e6c4e1  [REDACTED]
CREDENTIAL_ASSIGNMENT:MAINNET_SIGNER_TOKEN   config_dump.txt:87          sha256:a836d5ff0a33  blob:5fe2e6c4e1  [REDACTED]
CREDENTIAL_ASSIGNMENT:OPENAI_API_KEY         config_dump.txt:105         sha256:d19a8b522f25  blob:5fe2e6c4e1  [REDACTED]
CREDENTIAL_ASSIGNMENT:OPERATOR_TOKEN         config_dump.txt:106         sha256:807e550fb580  blob:5fe2e6c4e1  [REDACTED]
OPENAI_API_KEY                               config_dump.txt:105         sha256:d19a8b522f25  blob:5fe2e6c4e1  [REDACTED]
SOLANA_KEYPAIR_JSON                          scripts/remote_signer_server.py:18  sha256:adc308e8a523  blob:64dabc8208  [REDACTED]
```

## 7. Runtime

| check | result |
|---|---|
| Agent | **OFF** (nothing on :8000) |
| `is_paused` | **1** |
| Watchdog | **Disabled** |
| Signer | **OFF** (nothing on :8443) |
| Docker | **OFF** (no engine pipe) |
| On-chain activity | **none**: 0 proposals, 0 transactions since 2026-09-28 06:00; 0 audit events after the 2026-09-28 08:26 pause |
| Wallet | **CURRENT WALLET PRESERVED** (`AwYd…NaUc`); **WALLET KEY = COMPROMISED** |

## 8. Tests (safe subset)

| passed | failed | skipped | errors | xfail |
|---|---|---|---|---|
| 169 | 0 | 0 | 0 | 5 |

xfails (open findings):
- `test_signer_key_acl` ×3: ACL not applied, agent account can read and write the key, `conway-signer` missing;
- `test_known_exposed_files_purged`;
- `test_compose_effective_env_not_mainnet`.

## 9. Conditions for `SIGNER_CREDENTIALS_VERIFIED`

| condition | met? |
|---|---|
| signer token = NEW | **no** (OLD_REFERENCE) |
| `MAINNET_SIGNER_TOKEN` = NEW | **no** |
| `OPERATOR_TOKEN` = NEW | **no** |
| `DEV_RESET_TOKEN` = NEW | **no** |
| 5 × `TWITTER_*` = NEW | **no** (0 of 5) |
| `OPENAI_API_KEY` = ABSENT/REVOKED | **no** (user variable present) |
| ACL = SECURE | **no** |

## 10. Assessment

The files this runtime reads still contain the **exact values committed to git on 2026-09-17 and 2026-09-21**. This is the same result as the two previous verifications, and nothing on disk has changed since 2026-09-28 15:39. Whatever rotation was performed, it did not reach these files, this Windows user environment or these ACLs:

- `C:\conway-secrets\signer_auth_token`
- `<OPERATOR_HOME>\.gemini\antigravity-ide\scratch\conway-autonomous-agent\.secrets\.env`

If new credentials were generated elsewhere (the X portal, a different file or a different machine), the old ones remain the **operational** credentials here, and the agent or signer would use them on the next start. The signer and agent must remain OFF.
