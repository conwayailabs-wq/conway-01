# PHASE SECURITY — Post-Rotation Verification

Date: 2026-09-28 (verification run at about 15:xx).

**STATUS: BLOCKED**

**Every locally configured credential still equals its pre-rotation (exposed) value.** The compromised mainnet signer key is still the configured signer key. The exposed OpenAI project key is still set as a Windows user environment variable.

External revocations (OpenAI dashboard, X Developer Portal) cannot be confirmed from here without authenticating, which this phase forbids. Even if they were done, the **local** credentials (operator, dev-reset, signer auth token, signer private key) exist only on this machine, so they can only be rotated by changing these files, and they have not changed.

> **Method (no secret was displayed, logged or tested against any service):**
> - Current values were compared **in memory by SHA-256** against values that are provably pre-rotation:
>   - git blobs `7a460f4:config_dump.txt` and `e45030f:CRITICAL_BUGS_REPORT.md`;
>   - `.secrets/.env.bak*` (14–16/09);
>   - Claude Code's automatic backups of `.secrets/.env`: `@v1` (2026-09-22) and `@v2` (2026-09-28 06:39).
> - Only `NEW` / `OLD_REFERENCE` / `UNSET` was printed.
> - `@v3` (14:30:42) was excluded. It matches the current file because the 14:30 edit of `.secrets/.env` and `.env` was **this assistant's** LLM→mock change, not an operator rotation. There has been no change to either file since then.
>
> This report does not claim a clean, production-ready, real-money-ready or mainnet-ready state.

---

## 1. Secret references

| type | source file | config variable | status |
|---|---|---|---|
| Operator/admin API token | `.secrets/.env` | `OPERATOR_TOKEN` | **OLD_REFERENCE** (= value in `config_dump.txt`, all `.env.bak*`, `@v1`, `@v2`) |
| Dev reset token | `.secrets/.env` | `DEV_RESET_TOKEN` | **OLD_REFERENCE** |
| Signer auth token (agent side) | `.secrets/.env` | `MAINNET_SIGNER_TOKEN` | **OLD_REFERENCE** |
| Signer auth token (signer side) | `C:\conway-secrets\signer_auth_token` (mtime 2026-09-14) | file | **OLD_REFERENCE** (identical to `MAINNET_SIGNER_TOKEN`; no drift) |
| Signer private key | `C:\conway-secrets\signer.key` (mtime 2026-09-09) | `SIGNER_KEY_FILE` default | **OLD_REFERENCE**: derives to the compromised `AwYd…NaUc` |
| X/Twitter API key and secret | `.secrets/.env` | `TWITTER_API_KEY`, `TWITTER_API_SECRET` | **OLD_REFERENCE** |
| X/Twitter access token and secret | `.secrets/.env` | `TWITTER_ACCESS_TOKEN`, `TWITTER_ACCESS_SECRET` | **OLD_REFERENCE** |
| X/Twitter OAuth2 client secret | `.secrets/.env` | `TWITTER_CLIENT_SECRET` | **OLD_REFERENCE** |
| OpenAI project key | **Windows USER environment** (also inherited by processes) | `OPENAI_API_KEY` | **OLD_REFERENCE**: equals the `sk-proj-` key exposed in `config_dump.txt`. Not in any `.env`. |
| OpenAI / NVIDIA key | `.secrets/.env`, `.env` | `OPENAI_API_KEY`, `NVIDIA_API_KEY` | UNSET |
| Root `.env` tokens | `.env` | `OPERATOR_TOKEN`, `DEV_RESET_TOKEN`, `TWITTER_*` | UNSET (empty) |

**Precedence note:** `config.py` uses `load_dotenv(override=False)`, so **process and user environment variables win** over `.secrets/.env`. The user-level `OPENAI_API_KEY` would reach any agent process. With `LLM_PROVIDER=mock` no code path uses it: only the `openai` branches of `production_runner`, `inference_router` and `llm/client` do, and `skills/community/content` returns early in mock. It is still exposed to every program on this machine.

## 2. Old credential references (paths only; content not opened in this report)

| path | classification |
|---|---|
| `.secrets/.env` | **operational**: old tokens and Twitter credentials |
| `C:\conway-secrets\signer_auth_token`, `C:\conway-secrets\signer.key` | **operational**: old signer token and the compromised key |
| Windows user env `OPENAI_API_KEY` | **operational**: exposed OpenAI key |
| `.secrets/.env.bak`, `.env.bak_beforefix`, `.env.bak_directive`, `.env.bak_remitfix`, `.env.bak_solprice` | stale copies of the old tokens |
| `config_dump.txt`, `CRITICAL_BUGS_REPORT.md` (tracked) | old values in git and origin/main |
| git blob `64dabc8208` (`scripts/remote_signer_server.py`, history) | compromised signer key |
| `.trunk/out/Gu1Xl.yaml`, `.trunk/out/mJiSr.yaml` | OpenAI key copies |
| `~/.claude/file-history/4ab453a8…/ba0777fc6e8a70e5@v1..v3` | snapshots of `.secrets/.env` (created by this assistant's edits) |
| `~/.claude/projects/C--Users-jefra-claude-test/8ab2aaea….jsonl`, `~/.claude/file-history/8ab2aaea…/*` | Twitter credentials |
| `~/.gemini/antigravity-ide/brain/{f2b4be13, 455a7cd9, 947164e9, 4ee04eda, 70202d09, 7357cab8}/…`, `~/.gemini/antigravity-ide/conversations/{f2b4be13, 455a7cd9, 70202d09, 4926d778}.db` | IDE agent data: signer key, tokens, devnet keys |
| `%APPDATA%\Microsoft\Windows\PowerShell\PSReadLine\ConsoleHost_history.txt` | signer key and OPERATOR_TOKEN |

No code or documentation file references old credentials other than those listed.

### 2a. Secret cleanup performed (operator-approved scope, 2026-09-28)

**Hash registry (before deleting any copy):**
- `.secrets/old_credential_hashes.json` holds **SHA-256 hashes only** of 12 pre-rotation credential names (14 hashes). No plaintext.
- It is gitignored, and excluded from Docker (`.secrets`).
- From now on it is the reference for "is this value old?" checks, replacing the deleted backups.

| scope | action | result |
|---|---|---|
| Project copies | deleted `.secrets/.env.bak`, `.env.bak_beforefix`, `.env.bak_directive`, `.env.bak_remitfix`, `.env.bak_solprice`, `.trunk/out/Gu1Xl.yaml`, `.trunk/out/mJiSr.yaml` | 7 files deleted; each was confirmed to contain a secret before deletion |
| Claude Code backups | deleted `~/.claude/file-history/4ab453a8…/ba0777fc6e8a70e5@v1..v3`, `~/.claude/file-history/8ab2aaea…/c4e737e665d9053b@v2`, `…/ef0a2d79ef511801@v2` | 5 files deleted |
| claude-test transcript | removed the 6 of 222 JSONL records that contained credentials from `~/.claude/projects/C--Users-jefra-claude-test/8ab2aaea….jsonl` | 0 secrets remain in the file |
| PowerShell history | removed the 3 of 19,594 history entries that contained the signer key or OPERATOR_TOKEN from `ConsoleHost_history.txt`. PSReadLine separates entries with CRLF, so whole commands were removed and no neighbouring command was touched. The encoding and BOM were preserved. | 0 secrets remain in the file |
| **Not in scope (kept by operator decision)** | Antigravity IDE agent data: `~/.gemini/antigravity-ide/brain/{455a7cd9, 4ee04eda, 70202d09, 7357cab8, 947164e9, f2b4be13}/…` and `conversations/{455a7cd9, 70202d09, f2b4be13}.db` | still contain: the **signer private key** (f2b4be13), operator, dev-reset and signer tokens, Twitter credentials, devnet keypairs |
| **Not in scope (git purge pending)** | `config_dump.txt`, `CRITICAL_BUGS_REPORT.md` (tracked, origin/main); blob `64dabc8208` | unchanged |
| **Operational (not copies)** | `.secrets/.env`, `C:\conway-secrets\*`, Windows user env `OPENAI_API_KEY` | unchanged; these await the operator's rotation (§9) |

Post-cleanup value sweep: of the out-of-repo locations, only the Antigravity IDE agent data still contains secrets. In the repo tree, only the two tracked files and the operational `.secrets/` files do.

## 3. Wallet

| | |
|---|---|
| Configured public address | `AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc` |
| Referenced by | `.secrets/.env` `MAINNET_SIGNER_PUBKEY`; root `.env` `MAINNET_SIGNER_PUBKEY`; `C:\conway-secrets\signer.key` (derives to it); DB `agents.public_key`, `agent_state.public_key`, `agent_wallets.public_key`, `autonomy_kv.self_wallet_pubkey` |
| Runtime still references the compromised wallet? | **YES.** Configuration, key file and DB all still point at `AwYd…NaUc`. |

No transaction was executed and nothing was transferred.

**Scope update (operator decision):**
- **WALLET MIGRATION: DEFERRED**
- **CURRENT WALLET: PRESERVED**
- **BALANCE MIGRATION: NONE**

The key remains **COMPROMISED**, so the agent, signer and mainnet stay OFF.

## 4. Git

| | |
|---|---|
| `config_dump.txt` | tracked **yes**; in working tree **yes**; in `origin/main` HEAD **yes** |
| `CRITICAL_BUGS_REPORT.md` | tracked **yes**; in working tree **yes**; in `origin/main` HEAD **yes** |
| Signer key in history (blob `64dabc8208`) | still reachable **yes** |
| History rewrite | not performed (as instructed) |

## 5. Secret scanner (`scripts/secret_scan.py`, output = TYPE / FILE / COMMIT / REDACTED HASH)

`--tracked`: 9 findings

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

`--history`: 10 findings. These are the same 9 in blobs `0db74c1eda` (`CRITICAL_BUGS_REPORT.md`, commit `e45030f`) and `5fe2e6c4e1` (`config_dump.txt`, commit `7a460f4`), plus:

```
SOLANA_KEYPAIR_JSON  scripts/remote_signer_server.py:18  sha256:adc308e8a523  blob:64dabc8208 (commits e3b8703 … before b83df19)  [REDACTED]
```

No plaintext secret appears in the scanner output.

## 6. Docker

- `.dockerignore`: unchanged since the hardening. `.secrets` and every key, env and token pattern are excluded at any depth.
- `Dockerfile`: the build-time secret guard is still present.
- Docker is not running (no engine pipe, no processes), and there is no container or image data store on disk.
- `docker-compose.yml` `environment:` still only overrides `REQUIRE_OPERATOR_AUTH`, `NETWORK=solana-devnet`, `SIMULATION_MODE=true` and `ALLOW_ONCHAIN_BROADCAST=false`.

**`env_file: .env` (root) still supplies:**

| key | value | overridden by compose? |
|---|---|---|
| `NETWORK` | solana-mainnet | yes, forced to `solana-devnet` |
| `SOLANA_RPC_URL` | api.mainnet-beta | **no** |
| `MAINNET_AUTOMATON_MODE` | true | **no** |
| `FINANCE_BACKEND` | solana_adapter | **no** |
| `SIMULATION_MODE` | false | yes, forced to `true` |
| `ALLOW_ONCHAIN_BROADCAST` | true | yes, forced to `false` |
| `TRADING_ENGINE_ENABLED` / `TRADING_AUTO_EXECUTE` | true / true | **no** |
| `PROFIT_REMIT_AUTONOMOUS` | true | **no** |
| `MEMECOIN_LAUNCH_ENABLED` | true | **no** |
| `ARBITRAGE_AUTO_EXECUTE` | true | **no** |
| `LLM_PROVIDER` | mock | — |

`NETWORK=solana-mainnet` itself cannot take effect, because it is overridden. But the mainnet RPC together with `MAINNET_AUTOMATON_MODE=true` passes the network gate, so a container would run the `solana_adapter` against mainnet with trading, remittance, launch and arbitrage enabled. What blocks signing is only the missing signer inside the container. The combination is **DANGEROUS** and remains a residual risk (strict xfail `test_compose_effective_env_not_mainnet`). It is harmless only while no container is ever created.

## 7. Runtime

| check | result |
|---|---|
| Agent process | **none** (the only Python processes are 20636/21952, the Antigravity Pylint LSP) |
| Signer | **not running** (nothing on :8443) |
| Watchdog | **not running** (no process; lock port :8765 free) |
| Automatic start | `\ConwayAgentWatchdog` **Disabled** (`Enabled=False`); **0** other scheduled tasks reference the project; no services, Run keys or Startup entries (Ollama only) |
| Listeners :8000 / :8443 / :8787 / :8765 | 0 |
| `SELF_CODING_ENABLED` | `false` (`.secrets/.env:299`); not set in the user or machine environment |
| LLM | `LLM_PROVIDER=mock`, `OLLAMA_MODEL` empty; local-LLM gate off |

## 8. Tests (safe subset only)

Files run:
- `tests/test_secret_remediation_guards.py`
- `tests/test_no_local_llm.py`
- `tests/test_phase2f_post_audit_self_coding_isolation.py`
- `tests/test_docker_secret_hardening.py`
- `tests/test_phase5_hardening.py`

| passed | failed | skipped | errors | xfailed |
|---|---|---|---|---|
| 124 | 0 | 0 | 0 | 3 |

The 3 strict xfails are open findings, not passes:
- the signer logs token prefixes on drift;
- the two tracked files still hold secrets;
- the compose `env_file` reaches mainnet.

No test that starts the agent runtime, the signer, financial execution or mainnet was run. The full suite is **not** green (earlier today: 1790 passed / 59 failed / 15 skipped / 38 errors, all pre-existing).

## 9. Why BLOCKED, and what clears it

The following old secrets remain **operationally configured**, and any future start of the app or the signer would use them:

1. `C:\conway-secrets\signer.key` is the **compromised** key (`AwYd…NaUc`). Wallet migration is **DEFERRED** by operator decision (wallet and balance preserved). This item therefore stays open **by design**. It blocks any signer start or mainnet or financial operation, but not the token rotation, secret cleanup, signer audit or authority hardening that are now in scope.
2. `C:\conway-secrets\signer_auth_token` and `.secrets/.env` `MAINNET_SIGNER_TOKEN` are unchanged. Write a new random value to both (the same value), directly in an editor.
3. `.secrets/.env` `OPERATOR_TOKEN` and `DEV_RESET_TOKEN` are unchanged. Write new random values.
4. `.secrets/.env` `TWITTER_*` (5 keys) are unchanged. After regenerating them in the X Developer Portal, place the new values here. If they were already regenerated externally, the values on disk are now dead but still need replacing.
5. The Windows **user** environment variable `OPENAI_API_KEY` is the exposed key. Revoke it in the OpenAI dashboard (if not done) and **delete the user variable** (System Properties → Environment Variables), or replace it with a new key only if something outside this project needs one.
6. Still pending, and not required for this verification, but blocking any restart:
   - git purge of `config_dump.txt` and `CRITICAL_BUGS_REPORT.md` and of blob `64dabc8208`;
   - local cleanup of the stale copies listed in §2;
   - compose `env_file` pinning.

When items 2–5 are done, re-run this verification. The same hash comparison will show `NEW` for each item, and no value will be displayed. Item 1 is verified by the wallet-migration phase.
