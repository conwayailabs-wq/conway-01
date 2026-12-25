# PHASE SECURITY — Secret Exposure Remediation / Rotation Execution Plan

Date: 2026-09-28.

**STATUS: SECRET_REMEDIATION_MAPPED**

> **SCOPE UPDATE (operator decision, 2026-09-28):**
> - **WALLET MIGRATION: DEFERRED**
> - **CURRENT WALLET: PRESERVED** (`AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc` stays the project's public identity)
> - **BALANCE MIGRATION: NONE** (no SOL/USDC/USDT/token movement)
>
> No new wallet is generated in this phase. The signer private key **remains classified COMPROMISED**, because its historical exposure (git/origin/main, IDE agent provider, shell history) cannot be undone. Preserving the wallet does **not** make it safe for real money. While the key is compromised: agent OFF, `is_paused=1`, signer OFF, no mainnet, no financial transactions.
>
> §6-D and §7 below are kept as the **deferred** design for when migration is authorized. They are not scheduled.
> Active scope now: (1) post-rotation verification of the tokens; (2) secret cleanup; (3) remote signer audit; (4) authority hardening.

The inventory, the rotation order, the wallet-migration plan, the history-purge plan, a secret scanner and guard tests are all in place. **Nothing was rotated, revoked, moved, rewritten or pushed.** The operational blockers in §12 must be cleared, by the operator, before the agent may run again.

> No secret value appears in this report. Findings are identified only by type, file, line, commit and a truncated SHA-256 fingerprint. Public identifiers (wallet addresses, mints) are not secrets and are shown.
> This report does not claim that secrets are rotated or that the system is secure, production-ready, real-money-ready or mainnet-ready.

---

## 1. Complete secret inventory (metadata only)

Sources scanned:
- the working tree, tracked and untracked (excluding `venv`, `node_modules`, `.git`);
- **every blob reachable from any git ref**: `main`, 3 other local branches, `origin/main`, `refs/stash`, the Cline checkpoint ref and 143 `refs/original/*` refs (1,632 blobs);
- out-of-repo locations: PowerShell history, `C:\conway-secrets`, `~/.gemini` (Antigravity IDE agent data), `~/.cline`, the Cline VS Code storage, `~/.antigravity`, `~/.claude`.

Detection combined two methods: **exact value matching** against the live secrets (each key checked in all common encodings) and pattern rules. Whether a value was real or a placeholder was judged from its shape (charset, entropy, word structure), without printing it.

### 1.1 Credentials that are exposed (ACTIVE or presumed active)

| type | file (repo) | commit(s) | branch/ref | tracked now | in origin/main | first seen | last seen | service / use | status |
|---|---|---|---|---|---|---|---|---|---|
| **SOLANA_PRIVATE_KEY** (mainnet signer wallet; 64-int JSON array) | `scripts/remote_signer_server.py` (history only; line 18 of blob `64dabc8208`) | introduced `e3b8703`, present in every commit through `b83df19` ("remove hardcoded MAINNET private key") | main, audit/phase2a-isolated, audit/quarantine-full-state, hotfix/mock-shell-loop, stash, **origin/main** | no (removed from HEAD on 09/09 18:03) | **yes (history)** | 2026-09-09 03:50 | 2026-09-09 18:03 (in history permanently) | signs **every** mainnet transaction of wallet `AwYd…NaUc` | **ACTIVE, COMPROMISED** |
| OPENAI_API_KEY (project key `sk-proj-`, 164 chars) | `config_dump.txt:105` | `7a460f4` | all branches + origin/main | **yes** | **yes** | 2026-09-17 02:56 | now | OpenAI API (read by `llm_adapter`, `inference_router`, `llm/client`, `production_runner`, `staging_runner`). **Not configured in any current `.env`.** | **UNKNOWN (presume ACTIVE)** |
| OPERATOR_TOKEN (admin API token) | `config_dump.txt:106` | `7a460f4` | all + origin/main | yes | yes | 2026-09-17 | now | `X-Operator-Token` for every mutating and admin route (`security/roles.py`, `auth.py`) | **ACTIVE** (the same value is in `.secrets/.env`) |
| MAINNET_SIGNER_TOKEN = `signer_auth_token` (same value) | `config_dump.txt:87` | `7a460f4` | all + origin/main | yes | yes | 2026-09-17 | now | Bearer auth to the remote signer (:8443) | **ACTIVE** |
| DEV_RESET_TOKEN | `config_dump.txt:49` | `7a460f4` | all + origin/main | yes | yes | 2026-09-17 | now | `/api/reset` header (admin route) | **ACTIVE** |
| TWITTER_API_KEY / TWITTER_API_SECRET / TWITTER_ACCESS_TOKEN / TWITTER_ACCESS_SECRET | `CRITICAL_BUGS_REPORT.md:17-20` | `e45030f` | all + origin/main | yes | yes | 2026-09-21 13:48 | now | X/Twitter bot (`skills/community/twitter_bot.py`) | **ACTIVE** |
| TWITTER_CLIENT_SECRET (OAuth2) | not in the repo (only `.secrets/.env`) | — | — | — | no | — | — | X OAuth2 client | ACTIVE; **exposed outside the repo** (§1.3) |

### 1.2 Items reviewed and classified as not exposed, placeholder or public

| item | where | classification |
|---|---|---|
| `OPERATOR_TOKEN`, `DEV_RESET_TOKEN`, `OPENAI_API_KEY`, `NVIDIA_API_KEY` in `.env.example` (8 historical versions) and `.github/workflows/python-app.yml` | tracked | **PLACEHOLDER** (lower-case dashed words; the `nvapi-` value is a 34-char template) |
| `SOLANA_PRIVATE_KEY`, `TELEGRAM_BOT_TOKEN`, `DISCORD_BOT_TOKEN`, `TWITTER_*` (upper-case words), `TWITTER_BEARER_TOKEN` in `config_dump.txt` | tracked | **PLACEHOLDER** (upper-case descriptive words) |
| 5 × 88-char base58 strings in `scripts/archive/*.py` | tracked | **PUBLIC**: transaction signatures (they fail the Ed25519 keypair test) |
| `SPL_TOKEN_PROGRAM(_ID)` | tracked | **PUBLIC** program IDs |
| `CONWAY_TOKEN_IMAGE`, `CONWAY_TOKEN_TWITTER` | `.env`, `launch_executor.py`, `memory/token_identity.json` | **PUBLIC** token metadata (name contains "TOKEN") |
| `.secrets/agent_wallet.key` (`GrFv…6oaS`) | `.secrets/` only (untracked, gitignored) | **NOT EXPOSED**; 0 SOL / 0 tokens on mainnet; not the runtime signer |
| `C:\conway-secrets\operator_1.key` / `operator_2.key` | outside the repo | **NOT EXPOSED**. They are the 09/09 setup seeds and **do not match** the registered `MT_OPERATOR_PUBKEYS`. The private keys of the registered operators were not found on this machine. |
| `.secrets/sender_keypair.json` (`3r2p…bW27`), `.secrets/.devnet_keypair.json` (`34Pq…isyp`) | `.secrets/` + IDE agent transcripts (§1.3) | devnet keys, 0 mainnet balance: **EXPOSED but no value at risk** |
| `DATABASE_URL`, RPC API-key URLs, GitHub/AWS/Slack/Telegram real tokens | — | **none found** (`DATABASE_URL` is empty; the RPC is the public `api.mainnet-beta`) |
| `.trunk/out/Gu1Xl.yaml`, `.trunk/out/mJiSr.yaml` | untracked linter output | contain **copies of the OpenAI key** (from `config_dump.txt`) |

### 1.3 Exposure outside the repository (not in git, but not private either)

| location | contains | note |
|---|---|---|
| `~/.gemini/antigravity-ide/brain/f2b4be13…/` (transcript, messages, task log) and `conversations/f2b4be13….db` | **mainnet signer private key** | IDE agent conversation. **The key was sent to the IDE's model provider.** |
| `%APPDATA%\Microsoft\Windows\PowerShell\PSReadLine\ConsoleHost_history.txt` | **mainnet signer private key**, OPERATOR_TOKEN | shell history, plaintext |
| `~/.gemini/antigravity-ide/brain/{455a7cd9, 947164e9}/…` and `conversations/455a7cd9….db` | OPERATOR, DEV_RESET and signer tokens, all Twitter credentials | IDE agent conversations |
| `~/.gemini/antigravity-ide/brain/{4ee04eda, 70202d09, 7357cab8}/…`, `conversations/70202d09….db` | devnet keypairs | IDE agent conversations |
| `~/.claude/projects/C--Users-jefra-claude-test/8ab2aaea….jsonl`, `~/.claude/file-history/8ab2aaea…/*` | Twitter credentials | another Claude Code session |
| `~/.claude/file-history/4ab453a8…/ba0777fc6e8a70e5@v1-v3` | full `.secrets/.env` (all tokens) | **created by this session**: Claude Code's automatic backup of `.secrets/.env` each time it was edited here (SELF_CODING and LLM changes). The transcript of this session contains no secret value (only the public `CONWAY_TOKEN_*`). |

## 2. Compromised wallet: **COMPROMISED — MUST ROTATE**

| | |
|---|---|
| Public address | **`AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc`** (= `MAINNET_SIGNER_PUBKEY`) |
| Private key location (live) | `C:\conway-secrets\signer.key` (also loadable via `SIGNER_KEY_FILE` / `SIGNER_PRIVATE_KEY_B64`) |
| Every place the private key appears | `C:\conway-secrets\signer.key`; **git history** (`scripts/remote_signer_server.py`, commits `e3b8703` → just before `b83df19`, in origin/main); **IDE agent conversation f2b4be13** (4 files + conversation DB); **PowerShell history** |
| Exposed since | 2026-09-09 03:50 (git); IDE provider exposure is also from 09/09 |
| Observed on-chain balance (read-only RPC, 2026-09-28) | 0.015609737 SOL; USDC 0.111679; USDT 0.120677; own token `EKQkZN…` 178,803.53; third-party `6VZvVr…` 87.5M; ~12 further Token-2022 memecoin accounts (mostly dust) |
| Authority held | **none found**. Own token `EKQkZN…` (Token-2022): mint, freeze, metadata-pointer and metadata update authorities all `None`. `6VZvVr…`: mint and freeze authority `None`. |
| Project usage | runtime signer for all mainnet actions; 72 EXECUTED/SOLD trades (2026-09-11 → 2026-09-22 03:08); remittances; own-token launch |
| DB references (`data/conway_agent.db`) | `agents.public_key` (1), `agent_state.public_key` (1), `agent_wallets.public_key` (1), `autonomy_kv` (1: `self_wallet_pubkey`), `agent_memory_v3.content` (9), `audit_logs.details_json` (3,617, historical) |
| Runtime references | `security/remote_signer.py` → signer; `scripts/remote_signer_server.py`, `start_mainnet_signer.ps1`, `watchdog.py` (starts the signer), `security/kms.py`, `agent_core/self_wallet.py` (pubkey), `scripts/swap_sol_usdc.py`; `.secrets/.env` `MAINNET_SIGNER_PUBKEY`; root `.env` too |
| Could a future boot use it? | **Yes.** Any boot of the signer loads `signer.key`. The signer is OFF and the watchdog task is disabled, which is why it is contained today. |

The key must be treated as **permanently compromised**. Anyone with access to origin/main, to a clone, to the IDE provider's logs or to this machine's shell history can sign for this address. The funds are small, but everything left there, and anything ever sent there, can be taken at any time.

## 3. OpenAI credential: **COMPROMISED — MUST REVOKE/ROTATE**

| | |
|---|---|
| Type | OpenAI **project** API key (`sk-proj-` format, 164 chars, high entropy); fingerprint `sha256:` shown by `scripts/secret_scan.py` |
| Files / commits | `config_dump.txt:105` (commit `7a460f4`, 2026-09-17, tracked, **in origin/main**); copies in `.trunk/out/Gu1Xl.yaml`, `.trunk/out/mJiSr.yaml` (untracked) |
| Used by code | `OPENAI_API_KEY` in `agent_core/llm_adapter.py`, `inference_router.py`, `production_runner.py`, `staging_runner.py`, `llm/client.py`, `config.py`, `config_validator.py`, `.github/workflows/tests.yml` |
| Current runtime | **not configured**: no `OPENAI_API_KEY` in `.secrets/.env` or `.env`, and `LLM_PROVIDER=mock` |
| Revoke now? | **Yes.** Revocation has no runtime impact (unused), and the key is in a remote. Then review that OpenAI project's usage and billing for abuse since 2026-09-17. |

## 4. Operator / signer / dev-reset / Twitter credentials

| credential | can authenticate | can sign | can move funds | can change authority | can reset environment | exposure | rotation mechanism |
|---|---|---|---|---|---|---|---|
| **Signer private key** (`signer.key`) | — | **yes** | **yes** (directly, without the app) | no token authority found | — | git + IDE provider + shell history | **cannot be rotated**: new keypair plus asset migration (§7) |
| **Signer auth token** (`signer_auth_token` = `MAINNET_SIGNER_TOKEN`) | to the signer (:8443, loopback) | **it asks the signer to sign any tx** (blind signer) | yes, **if** the signer is running and the caller is local | — | — | git + IDE conversations | new random value in both `C:\conway-secrets\signer_auth_token` **and** `.secrets/.env` (`MAINNET_SIGNER_TOKEN`); must match (the signer logs DRIFT otherwise) |
| **OPERATOR_TOKEN** (= admin role; there is no separate admin token) | all operator/admin API routes | indirectly (approve tx, withdrawals, kill/reset) | via approved flows | whitelist, wallets registry | kill switch | git + IDE conversations + shell history | new random value in `.secrets/.env`; restart the app |
| **DEV_RESET_TOKEN** | `/api/reset` (with admin) | — | — | — | **yes** (DB reset path) | git + IDE conversations | new random value in `.secrets/.env` |
| **Operator Ed25519 keys (registered `MT_OPERATOR_PUBKEYS`)** | multisig approvals | approval signatures | only via app policy | — | — | **not found** anywhere on this machine or in git | unaffected; confirm the holders still control them |
| Operator seeds `operator_1/2.key` (unregistered) | none (not registered) | — | — | — | — | not exposed | retire (archive, then delete) |
| **Twitter/X** (API key+secret, access token+secret, OAuth2 client secret) | X API as the bot account | — | — | can post as the project | — | git (4 of 5) + IDE conversations + another Claude session (all 5) | **regenerate in the X Developer Portal**: consumer keys, access token/secret, OAuth2 client secret |
| **OpenAI** | OpenAI API (billing) | — | spend on the OpenAI account | — | — | git | revoke in OpenAI dashboard → API keys; create a new one only if needed |

Additional logging finding: `scripts/remote_signer_server.py:96-101` logs the **first 6 characters** of both signer tokens when the ENV and file values drift. No DRIFT line exists in the current logs. It is pinned by a strict-xfail test and was not fixed here.

## 5. Runtime references: what a future boot could load

- **Secret source chain:**
  - `config.py:14` runs `load_dotenv(<repo>/.secrets/.env)` with override=False, so process env wins.
  - Root `.env` is **not** loaded by `config.py`, but **is** loaded by Docker compose `env_file`.
  - `scripts/remote_signer_server.py` loads `.secrets/.env`, then `C:\conway-secrets\{signer.key, signer_auth_token}`, and `SIGNER_KEY_FILE` / `SIGNER_PRIVATE_KEY_B64`.
  - `scripts/start_mainnet_signer.ps1` writes and reads `C:\conway-secrets`.
  - `scripts/watchdog.py` reads `.secrets/.env` directly, and `Popen` passes its **own inherited environment** to children.
  - `check_config_hard.py` calls a bare `load_dotenv()` (CWD search). `check_rent.py` loads `.secrets/.env`.
- **A future boot would load:** OPERATOR_TOKEN, DEV_RESET_TOKEN, MAINNET_SIGNER_TOKEN and the Twitter credentials (from `.secrets/.env`); the signer private key and signer auth token (from `C:\conway-secrets`); `MAINNET_SIGNER_PUBKEY` = the compromised address.
- **It would not load:** the OpenAI key (not configured), the NVIDIA key (placeholder only), Ollama (`LLM_PROVIDER=mock`, `OLLAMA_MODEL` empty; `llm/local_llm_gate.py`).
- **Stale-environment vector (still relevant):** a long-lived parent process (like the retired watchdog 12976) keeps whatever `load_dotenv` injected into its `os.environ`, and its children inherit it. Values rotated on disk do **not** reach such a process until it restarts.

## 6. Exact rotation order

Global prerequisites:
- agent paused (`is_paused=1`);
- signer OFF;
- watchdog task disabled;
- Docker not running;
- no Python process of the project alive;
- a fresh encrypted backup of `C:\conway-secrets`, `.secrets/` and `data/conway_agent.db` stored **off** the repo.

| step | prerequisite | action | verification | rollback limitation |
|---|---|---|---|---|
| **A1. OpenAI** | none | OpenAI dashboard → revoke the `sk-proj-` key. Review usage since 09-17. | an API call with the old key returns 401 (use the dashboard's key status, not a script that prints the key) | **irreversible** (intended); create a new key only if needed, and never write it to a tracked file |
| **A2. X/Twitter** | none | Developer Portal: regenerate consumer key+secret, access token+secret and OAuth2 client secret. Put the new values **only** in `.secrets/.env`. | the old access token is rejected; the new one works in a read-only call | irreversible; the bot is offline until the new values are in place |
| **B. Signer auth token** | signer OFF | generate a new 256-bit random token and write it to `C:\conway-secrets\signer_auth_token` **and** `MAINNET_SIGNER_TOKEN` in `.secrets/.env` (same value) | when the signer is next started (a later phase): old token → 401, new → 200 on a non-signing probe; no DRIFT log | rollback is possible (old value still in backups), but the old value must be treated as public |
| **C. OPERATOR_TOKEN, DEV_RESET_TOKEN** | app OFF | new random values in `.secrets/.env`; update wherever the operator stores them (dashboard/password manager) | on the next app start: old token → 401 on a mutating route, new → 200 on a read-only role check | as B |
| **C2. Operator Ed25519 keys** | none | confirm the holders of the **registered** `MT_OPERATOR_PUBKEYS` still control them; retire `operator_1/2.key` (unregistered) | multisig approval test on a **devnet** tx | — |
| **D. Wallet** | A–C done; new signer key generated **offline**, never on a machine where IDE agents or shell history can capture it (§7) | migrate assets from `AwYd…NaUc` to the new address (§7), then point the configuration and DB at it | old address ends with 0 SOL and 0 token accounts (all closed); new address holds the assets; signer pubkey = configured pubkey | **irreversible**. The old key stays compromised forever; never reuse the old address |
| **E. Local secret storage** | D done | delete superseded `.secrets/.env.bak*` (they hold old tokens); remove the `signer.key` lines from PSReadLine history; purge the IDE agent conversations/brain folders listed in §1.3; delete the `~/.claude/file-history` backups of `.secrets/.env` and the claude-test transcript lines, or the whole session folders; delete `.trunk/out/*.yaml` copies of the OpenAI key | `scripts/secret_scan.py --tree` clean, **plus** the value-based sweep (scanner and `ext_scan` approach) finding no old values outside the new stores | irreversible (intended) |
| **F. Repository / history** | A–E done (rotating first makes the exposed values worthless before the rewrite) | §8 | §8 | rewriting is irreversible for collaborators; keep the pre-rewrite mirror backup offline |

## 7. New wallet migration plan — **DEFERRED** (design only; nothing created; not scheduled)

1. **Key generation:**
   - Generate the new signer keypair **offline**. Best: an air-gapped machine or a hardware wallet. At minimum, run the generation script from a shell with history disabled, never in an IDE-agent session and never as a command argument.
   - Store it only in `C:\conway-secrets\signer.key` (or a KMS/HSM, as the README intends).
   - Record only the **public** key.
2. **Configuration points:**
   - `MAINNET_SIGNER_PUBKEY` in `.secrets/.env` (and the root `.env` if Docker is ever used);
   - `SIGNER_KEY_FILE` / `C:\conway-secrets\signer.key`;
   - `CREATOR_PAYOUT_WALLET` / `TREASURY_OWNER_WALLET` only if they pointed at the old address (they do not today; verify).
3. **DB references to migrate** (in a transaction, after a backup):
   - `agents.public_key`, `agent_state.public_key`, `agent_wallets.public_key` (mark the old row inactive with the label `compromised-2026-09-09`; do not delete it);
   - `autonomy_kv.self_wallet_pubkey`.
   - Leave `audit_logs` and `agent_memory_v3` as history.
   - `self_wallet.py` refuses when the KV disagrees with the resolved key, so the KV must be updated in the same step.
4. **Assets:**
   - Move SOL, USDC, USDT, the own token `EKQkZN…` (178,803.53) and any memecoin balance worth keeping (third-party `6VZvVr…`).
   - Close the emptied token accounts to reclaim rent (roughly 0.002 SOL each; about 15 accounts).
   - Keep enough SOL on the old address for the fees, and sweep the rest last.
   - Do this **manually and supervised**, not by the agent, with a dry-run simulation first.
   - Consider moving first to a cold address owned by the operator, and funding the new agent wallet from there.
5. **Authority / multisig:**
   - The signer holds no token authority, so there is nothing to transfer.
   - The multisig operators are separate keys and are unaffected.
   - Check that no on-chain program config or program-derived account lists the old address as authority. None is known.
6. **Signer implications:**
   - The new key only becomes live when the signer is restarted with the new file **and** the rotated auth token (step B).
   - The blind-signer policy gap (it signs anything with a valid token) remains, and is to be handled in the Signer Forensic Authority Audit phase.
7. **Verification before reactivating the agent:**
   - signer pubkey = `MAINNET_SIGNER_PUBKEY` = DB `agents.public_key` = KV `self_wallet_pubkey`;
   - old address empty;
   - `secret_scan.py --tracked --history` clean;
   - value sweep clean;
   - scheduled task still disabled until an explicit go decision;
   - `is_paused` cleared only as the last step.

## 8. Git history purge plan (design only; NOT executed)

**What to purge:**
- `config_dump.txt` and `CRITICAL_BUGS_REPORT.md`: remove from all history.
- The key literal inside `scripts/remote_signer_server.py`: replace the text, **keeping** the file, which is live code. Only blob `64dabc8208` carries the key.

**Scope:**
- 205 commits on origin/main, 8 of them touching these files.
- Refs: `main` (1 commit ahead of origin/main), `audit/phase2a-isolated`, `audit/quarantine-full-state`, `hotfix/mock-shell-loop`, `refs/stash`, `refs/cline/checkpoints/*` (1), `refs/original/*` (143, left over from an earlier `git filter-branch`, which also hold the exposed commits).
- No tags.
- The remote has only `main`, and the repository is not publicly visible (an anonymous API call returns 404). Forks and clones are unknown: ask the GitHub owner to check the network/forks page.

**Tool:** `git-filter-repo` 2.47 (already installed in `venv`; `venv/Scripts/git-filter-repo`). Preferred over BFG (no Java) and over `filter-branch`, which is deprecated and is the source of the stale `refs/original`.

**Procedure:**
1. Back up: `git clone --mirror` to an encrypted offline location, and a copy of the working tree including untracked files.
2. Drop the stale refs: `git update-ref -d` for each `refs/original/*` and the `refs/cline/*` ref. Resolve the stash first (apply or save as a patch, then drop).
3. On a fresh mirror clone:
   - `git filter-repo --invert-paths --path config_dump.txt --path CRITICAL_BUGS_REPORT.md`
   - `git filter-repo --replace-text <expressions file>` with the key's literal form. Create that file in a temporary secure location and delete it right after the run.
   - Alternatively, `--strip-blobs-with-ids` on blob `64dabc8208…`. That drops the file from the 09/09 commits in that window.
4. Verify on the rewritten mirror:
   - `python scripts/secret_scan.py --history` → 0 findings;
   - the value-based sweep → 0;
   - `git log --all -- config_dump.txt` → empty.
5. **Force-push** `main` (and any branches you decide to keep) **only with explicit owner approval**. Enable branch protection afterwards.
6. Ask GitHub Support to purge cached views and PR refs of the old commits.
7. Every collaborator and clone (including other machines of the operator) must re-clone. Old clones still contain the secrets.

**Rollback:** only from the offline mirror backup, and rolling back re-publishes the secrets. That is why rotation (§6 A–E) comes **before** the rewrite: once rotated, the history only contains dead values.

## 9. Secret scanner

**New file:** `scripts/secret_scan.py`.

**Modes:** `--tracked`, `--staged` (pre-commit), `--tree` (including untracked) and `--history` (all refs).

**Detects:**
- PEM private keys;
- Solana keypair JSON arrays;
- base58 secret keys, confirmed by an **Ed25519 keypair check**, so public transaction signatures are not flagged;
- base64 Ed25519 seeds and keys;
- OpenAI, NVIDIA, GitHub, AWS, Slack and Telegram tokens;
- URL-embedded credentials;
- `*TOKEN|SECRET|PASSWORD|PRIVATE_KEY|API_KEY*=` assignments with high-entropy, non-placeholder values.

**Output:** only `TYPE  path:line  sha256:<12 hex>  [REDACTED]`. It never prints the matched text. Exit code 1 on findings. `--allow-known` skips the 2 files pending purge, so it can gate *new* leaks in CI or pre-commit right away.

**Validated on this repository:**
- `--tracked`: 9 findings, all in `config_dump.txt` and `CRITICAL_BUGS_REPORT.md`.
- `--tracked --allow-known`: **0**.
- `--history`: 10 findings (the 9 above plus the signer key in `remote_signer_server.py`).
- Zero false positives after the keypair check.
- A value-level check confirmed the scanner output contains **no** live secret.

**Recommended (not installed):**
- a pre-commit hook running `secret_scan.py --staged`;
- a CI step running `--tracked --allow-known`, dropping `--allow-known` after the purge.

## 10. Test status (do not read as a green suite)

| run | result | notes |
|---|---|---|
| Full suite (earlier today, before these phases) | 1790 passed / 59 failed / 15 skipped / 38 errors | pre-existing failures: config drift (`TRADING_MAX_PROPOSE_USDC`, `TRADING_MIN_SELL_USDC`), the `test_conway_handoff.db` import-time leak, scheduler, signature drift |
| LLM-related + safety subset (after the no-Ollama change) | 255 passed / **3 failed** / 1 xfailed | the 3 failures are `test_solana_radar.py` and **already failed before any change today** |
| This phase: `test_secret_remediation_guards.py` + `test_no_local_llm.py` + self-coding isolation + docker hardening | **97 passed / 3 xfailed** | the 3 strict xfails pin open findings: token-prefix logging in the signer, the 2 tracked secret files pending purge, the compose env_file reaching mainnet |

**New tests (`tests/test_secret_remediation_guards.py`):**
- self-coding blocked (config, local-LLM gate, and the durable `.secrets/.env` value);
- the scanner detects every secret type (synthetic secrets generated at runtime, never committed) and ignores public or placeholder values;
- **no-secret logging:** scanner output never contains the value or a prefix of it, and the fingerprint is a truncated hash;
- no secret files tracked;
- tracked files have no *new* secrets;
- strict xfail on the known exposed files;
- strict xfail on the signer token-prefix log.

**None of these numbers is evidence of production readiness.**

## 11. Solana safety

**Solana scope: PRESERVED.**
- No transaction.
- No SOL, USDC or USDT moved.
- No wallet created.
- No multisig, signer or trading change.
- No Jupiter interaction.
- No token published.

On-chain access in this phase was **read-only** JSON-RPC against the public mainnet endpoint: `getBalance`, `getTokenAccountsByOwner` and `getAccountInfo` on public addresses and mints.

## 12. Blockers (the agent must stay OFF until all are cleared)

1. **Signer private key compromised** (git + IDE provider + shell history). Wallet migration is **DEFERRED** by operator decision (current wallet preserved, no balance migration). Until migration is authorized and done, the signer must not start and no mainnet or financial operation may run.
2. **Live credentials in origin/main** (OpenAI, OPERATOR, DEV_RESET, SIGNER_TOKEN, Twitter). Rotate (A–C), then purge (F).
3. **Out-of-repo copies** of the key and tokens (IDE agent data, PowerShell history, Claude file-history). Local cleanup (E).
4. **Compose `env_file` reaches mainnet** (Docker phase; strict xfail).
5. **Blind signer.** It signs any transaction presented with a valid token. Next phase: Signer Forensic Authority Audit.
6. **Signer logs token prefixes on drift** (strict xfail).
7. `.secrets/.env` network incoherence (`NETWORK=solana-mainnet`, `MAINNET_AUTOMATON_MODE=false`): `config.py` cannot import. This is an operator decision.

## 13. Exact next operational actions (for the operator, in order)

1. **Today, no code needed:** revoke the OpenAI project key (OpenAI dashboard) and regenerate all X/Twitter credentials (Developer Portal). Do not paste the new values into any IDE chat or terminal command line.
2. Rotate the signer auth token, OPERATOR_TOKEN and DEV_RESET_TOKEN locally (§6 B–C), writing them directly into the files with an editor, not through an AI agent session.
3. ~~Wallet migration~~ **DEFERRED** by operator decision: the current wallet and balance are preserved; no new key is generated. The key stays COMPROMISED, so the agent, signer and mainnet all stay OFF.
4. Local cleanup (§6-E): IDE agent conversation folders listed in §1.3, PowerShell history lines, `~/.claude/file-history` backups, `.env.bak*`, `.trunk/out` copies.
5. Approve (or not) the history rewrite plus force-push (§8). Back up first.
6. Install the scanner as a pre-commit hook and CI gate (§9).
7. Then the **Signer Forensic Authority Audit** phase.
