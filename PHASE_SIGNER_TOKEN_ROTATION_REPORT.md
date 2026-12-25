# PHASE SECURITY — Rotate Local Auth Tokens

Date: 2026-09-29.

**STATUS: BLOCKED**

The rotation itself is **technically verified**:
- all four values are NEW;
- signer file == `MAINNET_SIGNER_TOKEN`;
- the three tokens are pairwise distinct;
- `OPENAI_API_KEY` is absent.

However, **the new `OPERATOR_TOKEN` and `DEV_RESET_TOKEN` were exposed** in this Claude Code session's transcript immediately after the write (§5), so they must be rotated once more, outside this session. The new signer token was **not** exposed.

> No value was printed by any command in this phase. Everything below is status or metadata only.
> This report does not claim a secure signer, or production, real-money or mainnet readiness.

---

## 1. Files changed

| file | change |
|---|---|
| `.secrets\.env` | values of `MAINNET_SIGNER_TOKEN`, `OPERATOR_TOKEN` and `DEV_RESET_TOKEN` replaced in place. **Exactly 3 of 318 lines changed**; CRLF line endings, no BOM, comments and structure preserved. |
| `C:\conway-secrets\signer_auth_token` | new value, identical to `MAINNET_SIGNER_TOKEN`; same format as before (64 characters, no newline, no BOM); file ACL untouched |
| `.secrets\old_credential_hashes.json` | SHA-256 of the **pre-rotation** values appended (hashes only) |
| `.secrets\current_credential_hashes.json` | **new**: SHA-256 of the new values (hashes only; gitignored, excluded from Docker) |
| Windows **user** environment | `OPENAI_API_KEY` removed (`SetEnvironmentVariable(…, $null, 'User')`); the old value was never printed |
| `scripts\rotate_local_tokens.py` | **new**: reusable rotation tool (status-only output) |
| `tests\test_rotate_local_tokens.py` | **new**: 3 tests of the tool on fake files |

Generation: `secrets.token_urlsafe(48)` (CSPRNG, 64 characters). Each new value was checked against every recorded old hash and against the other new values before being written. No temporary file ever held a token.

## 2. Credentials rotated (fingerprint verification)

| credential | status | matches current-hash registry |
|---|---|---|
| `MAINNET_SIGNER_TOKEN` (`.secrets\.env`) | **NEW** | yes |
| `signer_auth_token` (`C:\conway-secrets`) | **NEW** | yes |
| `OPERATOR_TOKEN` | **NEW** (but **EXPOSED**, §5) | yes |
| `DEV_RESET_TOKEN` | **NEW** (but **EXPOSED**, §5) | yes |
| `OPENAI_API_KEY` (Windows user env) | **ABSENT** | — |

## 3. Signer token equality

`C:\conway-secrets\signer_auth_token` == `.secrets\.env MAINNET_SIGNER_TOKEN`: **MATCH** (SHA-256).

## 4. Divergence from old values

- Every new value's SHA-256 is absent from `old_credential_hashes.json`. That registry now includes the values committed to git on 2026-09-17 and 2026-09-21 and the values in place just before this rotation.
- The three tokens are pairwise distinct.

## 5. Exposure incident during this rotation (why BLOCKED)

**What happened:**
- The rotation script wrote `.secrets\.env` without printing anything.
- Claude Code (the harness hosting this session) then automatically injected a "file changed on disk" notice into the model context, because the assistant had read parts of `.secrets\.env` earlier in the same session.
- That notice contained the file's content up to line 191, which includes lines 108–109, the **new `OPERATOR_TOKEN` and `DEV_RESET_TOKEN`**.
- `MAINNET_SIGNER_TOKEN` is on line 218, in the truncated part, so it was **not** shown.

**Confirmed by a value-level sweep of `~/.claude`:** the only file containing a new token is this session's transcript, `~/.claude/projects/C--Users-jefra/4ab453a8-c150-47e0-877d-fea0530f7633.jsonl`, which contains `OPERATOR_TOKEN` and `DEV_RESET_TOKEN`. No file-history backups contain a new token (the write was done through Python, not the editor tool).

**Consequence:**
- These two values are in the session transcript on disk and were sent to the model provider as conversation context.
- They must be treated as **exposed**.
- The signer token is unaffected.

**Why the assistant did not re-rotate them itself:** any further write to `.secrets\.env` in this session would trigger the same notice and expose the new values again.

## 6. Required next steps (operator)

1. **Close this Claude Code session.**
2. In a **plain terminal** (not an AI-assistant session that has read `.secrets\.env`), from the repo root:

   ```
   venv\Scripts\python.exe scripts\rotate_local_tokens.py OPERATOR_TOKEN DEV_RESET_TOKEN
   ```

   The expected output is only `OPERATOR_TOKEN: NEW` and `DEV_RESET_TOKEN: NEW`. No value is printed. Do **not** run it with `--signer`: the signer token is fine.
3. Delete this session's transcript: `~/.claude/projects/C--Users-jefra/4ab453a8-c150-47e0-877d-fea0530f7633.jsonl`.
4. Update wherever the operator keeps `OPERATOR_TOKEN` for the dashboard.
5. Revoke the old OpenAI key in the OpenAI dashboard. Removing the local variable does not revoke it.
6. Optionally, verify from a **new** session. The verification only hashes values and must not open `.secrets\.env` with the file-reading tool.

**Lesson for future sessions:** assistants must never use the file-read or edit tools on `.secrets\.env`. They should only access it through scripts that hash in memory. Otherwise the harness can echo later changes into the conversation.

## 7. Tests

Files run:
- `test_rotate_local_tokens.py` (new)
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
| 172 | 0 | 0 | 0 | 5 |

xfails (open findings):
- ACL Option B not applied (×3);
- the two tracked secret files;
- the compose `env_file`.

No financial runtime test was executed.

## 8. Unchanged / still pending

- **Twitter/X credentials:** still OLD_REFERENCE. They must be regenerated in the X Developer Portal; this cannot be done locally.
- **Signer key ACL (Option B):** not applied. `jefra` and the Codex sandbox accounts can still read and write the key (§4 of the step-1 report; needs an Administrator shell).
- **Git history:** `config_dump.txt` / `CRITICAL_BUGS_REPORT.md` still tracked; signer key in history; purge pending.
- **Wallet:** CURRENT WALLET PRESERVED (`AwYd…NaUc`), WALLET KEY = COMPROMISED. No movement.
- **Runtime:** agent OFF, `is_paused=1`, watchdog Disabled, signer OFF, Docker OFF. Nothing was started, and no RPC, signing, broadcast, trade, swap, launch or payout took place.
