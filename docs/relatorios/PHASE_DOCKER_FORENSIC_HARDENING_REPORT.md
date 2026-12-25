# PHASE — Docker Forensic + Secret Build Hardening

Date: 2026-09-28.

**STATUS: DOCKER_CONTAINED**

- **No Docker container or image of this project exists on this host.** The daemon could not be queried (it was not started, by design), but the Docker data store itself is absent from disk (§1–§2).
- **Secret leak into the build context: CONFIRMED and FIXED** (`.dockerignore` plus a build-time guard in `Dockerfile`), and proven statically.
- **Residual risks remain.** The compose file's `env_file` passes mainnet RPC and automaton flags into a container (§4, §10). Separately, two tracked files carry live secrets in `origin/main` (§6.4). This is not a Docker issue, but it is a **critical finding for the next phase**.

This phase did not start Docker or run `docker compose up/run/build`, did not remove containers, volumes or images, did not change compose, did not rotate or move any secret, did not start the agent or the signer, and did no Solana operation.

> This report does not claim production, real-money or mainnet readiness.

---

## 1. Docker daemon status: **UNKNOWN (not accessible; not started)**

| Probe | Result |
|---|---|
| Docker CLI | `C:\Program Files\Docker\Docker\resources\bin\docker.exe` present |
| Engine pipes `\\.\pipe\dockerDesktopLinuxEngine` and `\\.\pipe\docker_engine` | absent |
| Processes `Docker Desktop`, `com.docker.backend`, `dockerd` | none |
| `wsl -l -v` | `docker-desktop` **Stopped** |
| WSL registration (`HKCU\...\Lxss`) | `docker-desktop` → `BasePath = <OPERATOR_HOME>\AppData\Local\Docker\wsl\main` |
| **That BasePath on disk** | **does not exist.** `%LOCALAPPDATA%\Docker\wsl` is absent, and no `.vhdx` exists under `%LOCALAPPDATA%\Docker`, `%ProgramData%\DockerDesktop` or `%ProgramData%\Docker` |
| Docker Desktop settings (`%APPDATA%\Docker\settings*.json`) | absent (only `cagent`) |
| Last Docker Desktop activity | `docker-desktop.exe.log` last line 2026-09-10 14:59 (IPC only); no `conway` string in any Docker log |

## 2. Container inventory: **NONE** (by absence of the data store)

Docker Desktop (WSL2 backend) keeps **every** container, image, volume and network inside the distro's disk image. That disk and its directory do not exist, so **no `conway-agent` container, image, volume (`conway-data`) or compose project can exist on this host**. Supporting evidence:
- The PSReadLine history has no `docker compose up`, `docker build` or `docker run` for this project. The only Docker usage there is n8n and bunker-engine, March 2026.
- No project script calls `docker build`, `docker compose` or `docker run`. The only reference is a static test reading `docker-compose.yml`.

## 3. Restart policies and auto-start

| Item | Finding |
|---|---|
| `docker-compose.yml` → `conway-agent` | `restart: unless-stopped` (unchanged, per instruction) |
| Docker Desktop autostart | `HKCU\...\Run\Docker Desktop` → `C:\Program Files\Docker\Docker\Docker Desktop.exe` (exists). It **will start at next logon**. |
| Can an existing container come back on its own? | **No.** No container exists (§2). A Docker Desktop start would initialize an empty engine. |
| Trigger that would arm it | Someone runs `docker compose up` (or `docker run --restart ...`). After that, `unless-stopped` restarts the service on every Docker Desktop start, meaning every logon. |
| Rating | **POSSIBLE** only after a manual `compose up`; **NONE** today |

## 4. Compose audit (`docker-compose.yml`, the only compose file; no `docker-compose.*.yml` or override files)

| Field | Value |
|---|---|
| service | `conway-agent` (`build: .`, `image: conway-agent:latest`, `container_name: conway-agent`) |
| command | from Dockerfile: `uvicorn main:app --host 0.0.0.0 --port 8000` (user `conway`, non-root) |
| restart | `unless-stopped` |
| ports | `127.0.0.1:8000:8000` (host loopback only) |
| env_file | **`.env`** (repo root) |
| environment (explicit) | `REQUIRE_OPERATOR_AUTH=true`, `NETWORK=solana-devnet`, `SIMULATION_MODE=true`, `ALLOW_ONCHAIN_BROADCAST=false` |
| volumes | named volume `conway-data:/app/data` (`CONWAY_DB_PATH=/app/data/conway_agent.db` from the Dockerfile) |
| network | default compose bridge network (none declared) |
| healthcheck | `curl -fsS http://127.0.0.1:8000/api/health` every 30s (also in the Dockerfile) |
| depends_on | none |

**Does compose really force DEVNET plus SIMULATION? No, only partially.**
- Compose `environment:` overrides `env_file` for the same keys, so `NETWORK`, `SIMULATION_MODE`, `ALLOW_ONCHAIN_BROADCAST` and `REQUIRE_OPERATOR_AUTH` are forced.
- Every **other** key from the root `.env` passes through unchanged. Today that includes:
  - `SOLANA_RPC_URL=https://api.mainnet-beta.solana.com`
  - `MAINNET_AUTOMATON_MODE=true`, `MAINNET_EXPLICITLY_APPROVED=true`
  - `FINANCE_BACKEND=solana_adapter`
  - `TRADING_ENGINE_ENABLED=true`, `TRADING_AUTO_EXECUTE=true`
  - `ARBITRAGE_AUTO_EXECUTE=true`
  - `PROFIT_REMIT_AUTONOMOUS=true`
  - `MEMECOIN_LAUNCH_ENABLED=true`
  - `REQUIRE_HUMAN_APPROVAL=false`
  - `MAINNET_SIGNER_URL=http://127.0.0.1:8443`
- `security.network.assert_network_allowed` then sees `"mainnet" in rpc` together with `automaton_mode=True`, and **allows** it (`network.py:124-133`). A container would therefore import config successfully and run the `solana_adapter` against the **mainnet RPC**.
- **Signing inside the container:** `MAINNET_SIGNER_URL=127.0.0.1:8443` resolves to the container's own loopback, where no signer runs. The agent never signs locally with `agent_wallet.key`: `self_wallet.py` only derives the pubkey, and signing is delegated to the remote signer.
- Net effect today: mainnet **reads** are possible, and signing is blocked by the missing signer. This is a residual risk, not an active one (§10). It is pinned by the strict-xfail test `test_compose_effective_env_not_mainnet`.

## 5. Build context (static analysis; no build executed)

`Dockerfile` does `COPY . .`, so what enters the image is exactly the build context filtered by `.dockerignore`.

**How the context was evaluated:** with Docker/BuildKit `.dockerignore` semantics (moby `patternmatcher`):
- `*` does not cross `/`, and `**` spans directories;
- a pattern matching a parent directory excludes everything below it;
- the last matching pattern wins.

The evaluation walks this checkout. The evaluator is embedded in `tests/test_docker_secret_hardening.py`.

| | Before (HEAD `.dockerignore`) | After (hardened) |
|---|---|---|
| Files in context | 27,532 | 7,089 |
| Secret-looking paths in context | 720 | **0** |
| **Context files containing a live secret VALUE** | **9** | **0** |
| Runtime files kept (`main.py`, `config.py`, `database.py`, `wallet.py`, `requirements.txt`, `SOUL.md`, `static/*`, `skills/memecoins/skill.yaml`, `agent_core/*`, `economic_core/*`, `finance/*`, `api/*`, `security/*`) | yes | **yes** (unchanged) |

**How the value scan worked:** it read the 13 live secret values (from `.secrets/.env`: operator, dev-reset, signer and Twitter tokens; from `C:\conway-secrets`: `signer.key`, `operator_1.key`, `operator_2.key`, `signer_auth_token`; and `.secrets/agent_wallet.key`) and searched every context file for them. Only the file path and key name were printed, never a value.

## 6. Secret leak analysis

### 6.1 Root cause (proven)

- The original `.dockerignore` has `.env`, `*.env`, `*.key`, `devnet-keypair*.json` and `*_seed.txt`. All of these patterns are **root-level only**.
- `.secrets/` was never excluded, so **`.secrets/` in full was in the build context**.
- The previous test (`test_phase5_hardening::test_dockerignore_blocks_secrets`) only checked that such substrings appear in the file, which gave false assurance.

### 6.2 Files that would have been baked into an image (before the fix)

| File | Live secrets inside |
|---|---|
| `.secrets/.env` | OPERATOR_TOKEN, DEV_RESET_TOKEN, MAINNET_SIGNER_TOKEN (= signer_auth_token), TWITTER_API_KEY/API_SECRET/ACCESS_TOKEN/ACCESS_SECRET/CLIENT_SECRET |
| `.secrets/.env.bak`, `.env.bak_beforefix`, `.env.bak_remitfix` | OPERATOR_TOKEN, DEV_RESET_TOKEN, MAINNET_SIGNER_TOKEN |
| `.secrets/.env.bak_directive`, `.env.bak_solprice` | OPERATOR_TOKEN, DEV_RESET_TOKEN |
| `.secrets/agent_wallet.key` | **agent wallet private key** |
| `.secrets/sender_keypair.json`, `.secrets/.devnet_keypair.json` | keypairs (path-matched) |
| `config_dump.txt` (repo root) | OPERATOR_TOKEN, DEV_RESET_TOKEN, MAINNET_SIGNER_TOKEN / signer_auth_token |
| `CRITICAL_BUGS_REPORT.md` (repo root) | TWITTER_API_KEY, TWITTER_API_SECRET, TWITTER_ACCESS_TOKEN, TWITTER_ACCESS_SECRET |
| test artifacts `.tmp/pytest_bt*/…/agent_wallet.key`, `*.key` | throwaway test keys (path-matched) |

`C:\conway-secrets` (signer key, operator keys) is **outside** the build context and was never at risk from Docker.

### 6.3 Was an image ever built?

No evidence of any build (§2). **No image containing these secrets exists on this host.**

### 6.4 CRITICAL, outside Docker scope: live secrets committed to git and pushed

- `config_dump.txt`: committed in `7a460f4` (2026-09-17). It contains live OPERATOR_TOKEN, DEV_RESET_TOKEN, MAINNET_SIGNER_TOKEN and signer_auth_token.
- `CRITICAL_BUGS_REPORT.md`: committed in `e45030f` (2026-09-21). It contains live Twitter API credentials.
- Both are present in **`origin/main`** (`https://github.com/Anonymo-777/conway-solana.git`). A full sweep of every blob reachable from `origin/main` found live values **only** in these two paths.
- An anonymous GitHub API request for the repo returns **HTTP 404**, so the repo is not publicly visible (private, renamed or deleted). It is still stored on GitHub and in every clone.
- **Not rotated or rewritten in this phase**, per instruction. Required next steps:
  - rotate the operator token, dev-reset token, signer auth token and Twitter credentials;
  - remove the files from tracking;
  - decide on a history rewrite.

## 7. Files changed

| File | Change |
|---|---|
| `.dockerignore` | +49 lines, appended **last**. Covers `.secrets` at any depth, `**/.env`, `**/.env.*`, `**/*.env`, `**/*.key`, `**/*.pem`, `**/*.p12`, `**/*.pfx`, `**/*keypair*.json`, `**/id.json`, `**/*_seed.txt`, `**/credentials*`, `**/signer_auth_token`, `**/*.token`, `**/.last_self_code`, `config_dump.txt`, `CRITICAL_BUGS_REPORT.md`, DBs, WAL and SQLite files, logs, backups, `_*.txt`, `logs/`, `scratch/`, `.tmp/`, `%BT%/`, `_btmp*/`, `venv/`, `node_modules/`, `.trunk/`. Original entries kept. No `!` negations. |
| `Dockerfile` | +13 lines after `COPY . .`: a build-time `RUN` guard that `find`s `.secrets`, `.env*`, `*.env`, `*.key`, `*.pem`, `*keypair*.json`, `signer_auth_token`, `.last_self_code` and `config_dump.txt` under `/app` and **fails the build** if any exist. `CMD`, `USER`, `ENV` and `HEALTHCHECK` are unchanged. |
| `tests/test_docker_secret_hardening.py` | new file (§8) |
| `docker-compose.yml` | **unchanged** (restart policy and env documented only) |

No secret file was deleted, moved or regenerated, and no image was rebuilt.

## 8. Tests

`tests/test_docker_secret_hardening.py`: static only; nothing builds or runs Docker.

| Test | Purpose |
|---|---|
| `test_dockerignore_blocks_secrets` (×36 paths) | evaluates `.dockerignore` with Docker semantics for every secret class: nested `.secrets/`, `.env` variants, `*.key`, `*.pem`, keypairs, `id.json`, seeds, credentials, tokens, the two tracked leak files, DBs, logs, backups, scratch, venv |
| `test_dockerignore_secret_rules_cannot_be_negated` | no `!` re-include can reopen a secret |
| `test_dockerignore_keeps_runtime_files` (×12) | the hardening does not remove files the app needs |
| `test_real_build_context_contains_no_secret_files` | walks **this checkout** as a build would; zero secret-bearing paths |
| `test_dockerfile_does_not_copy_secrets` | no COPY/ADD of secret sources, no credential in ENV/ARG, `COPY . .` guarded by the build-time refusal |
| `test_dockerfile_runtime_unchanged` | same CMD and non-root user |
| `test_compose_not_mainnet` | the explicit compose env pins `NETWORK=solana-devnet` and `ALLOW_ONCHAIN_BROADCAST=false` |
| `test_compose_simulation_enabled` | `SIMULATION_MODE=true`, `REQUIRE_OPERATOR_AUTH=true` |
| `test_compose_ports_loopback_only` | `127.0.0.1:8000:8000` |
| `test_compose_effective_env_not_mainnet` | **strict xfail**: documents the §4 residual risk. It XPASSes (and fails the suite) once compose pins `SOLANA_RPC_URL`, `MAINNET_AUTOMATON_MODE` and `FINANCE_BACKEND`. Skipped when there is no local `.env`. |

**Results:**
- `tests/test_docker_secret_hardening.py` + `tests/test_phase5_hardening.py`: **82 passed, 1 xfailed**.
- **Mutation proof:** against the HEAD (pre-fix) `.dockerignore`, the `.dockerignore` tests give **35 failed / 2 passed** (the 2 passes are root-level paths the old file did cover). The hardened file was restored and verified byte-identical afterwards.

## 9. Solana scope

- Compose, Dockerfile and image are **Solana only**. There is no other chain, and none was added.
- The compose explicit env pins `solana-devnet`, simulation on and broadcast off.
- **But** `env_file` passes `SOLANA_RPC_URL` (mainnet-beta) and `MAINNET_AUTOMATON_MODE=true`, so the effective container config would read Solana **mainnet** (§4). This was documented, not changed.
- No adapter, signer, trading, scheduler or mainnet setting was modified.

## 10. Residual risks

1. **Committed and pushed secrets (§6.4): CRITICAL, next phase.** Rotate the tokens and Twitter credentials, untrack `config_dump.txt` and `CRITICAL_BUGS_REPORT.md`, and consider a history rewrite of `origin/main`.
2. **Compose effective env reaches mainnet (§4).** Pin in `environment:` `SOLANA_RPC_URL=https://api.devnet.solana.com`, `MAINNET_AUTOMATON_MODE=false`, `FINANCE_BACKEND=mock_ledger`, `TRADING_*`/`ARBITRAGE_*`/`PROFIT_REMIT_*`/`MEMECOIN_LAUNCH_ENABLED=false` and `SELF_CODING_ENABLED=false`, or stop using the operator's mainnet `.env` as `env_file`. The strict-xfail test flips when this is done.
3. **`restart: unless-stopped` plus Docker Desktop autostart at logon.** Harmless today (no container). A single `docker compose up` would make the service come back at every logon. Consider `restart: "no"` for this service.
4. **Daemon inventory is inferred, not queried.** Confirm at a planned moment with the network isolated: `docker ps -a`, `docker images`, `docker volume ls`. Expected empty.
5. The `.dockerignore` and Dockerfile guard only protect **future** builds. The secrets themselves still sit in plaintext in `.secrets/`, `config_dump.txt` and `CRITICAL_BUGS_REPORT.md` on disk. That is out of scope here, but relevant to the signer and authority phase.
