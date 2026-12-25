# PHASE SECURITY — Remote Signer Authority Forensic

Date: 2026-09-28. Static, read-only audit.

**STATUS: SIGNER_AUTHORITY_MAPPED**

The signer's authority is fully mapped. The result is **CRITICAL**: the signer enforces **no transaction policy at all**. It is a blind signing oracle, whose only barrier is a bearer token on a loopback port, and its key file is readable and writable by every authenticated local user.

What was **not** done in this phase:
- the signer was not started, nothing was signed, and there was no RPC or broadcast;
- the wallet (`AwYd…NaUc`, preserved), the scheduler and trading were not touched;
- no secret value was read into this report.

> This report does not claim a secure signer, a clean security state, or production, real-money or mainnet readiness.

---

## 1. Call graph (real paths)

```
AGENT SIDE (same process as the autonomy loop / API)
  finance/solana_adapter.py  (SOL/USDC transfer 314, 361; swaps 526/583 → jupiter; arbitrage 785)
  finance/jupiter_swap.py    (5 sign sites: 150, 234, 313, 405, 533 — tx BUILT BY JUPITER API)
  finance/jito_client.py:217 (tip tx)
  agent_core/own_token.py:121 (own token mint tx)
  skills/memecoins/launch_executor.py:421 (Pump.fun create tx, sign_transaction_at_index(0))
  wallet.py / economic_core/trade_execution.py / gas_refill / auto_buyback / debt_service_converter
      │   agent-side gates BEFORE signing (all in-process Python):
      │     spend caps (economic_core/spend.py), whitelist (guardrails.py),
      │     require_multisig(id, usd) (security/multisig.py), human approval, mainnet_gate
      ▼
  security/remote_signer.py  RemoteSignerClient
      .sign_transaction(tx_bytes)            → circuit breaker → _sign_transaction_impl
      .sign_transaction_at_index(tx, i)      (checks required signer[i] == MAINNET_SIGNER_PUBKEY — CLIENT side only)
      POST {MAINNET_SIGNER_URL}  JSON-RPC {"method":"sign_raw_transaction","params":[b64(tx)]}
      Header: Authorization: Bearer <MAINNET_SIGNER_TOKEN>
      ▼
SIGNER SIDE  scripts/remote_signer_server.py  (http.server, single-threaded)
  endpoint   POST /  on SIGNER_BIND (default 127.0.0.1) : 8443, plain HTTP
  auth       if _AUTH_TOKEN: hmac.compare_digest("Bearer <token>")  else → no auth   (L190-196)
  ratelimit  30 req / 10 s per client IP, in-memory                                  (L198)
  parsing    path == "/"; 0 < Content-Length ≤ 64 KiB; json.loads; method == sign_raw_transaction; params[0] base64 (L202-218)
  validation VersionedTransaction.from_bytes(tx_bytes)  ← STRUCTURAL parse only       (L224)
  policy     — NONE —
  signing    kp = get_keypair() (reads key file per request); sign_bytes = 0x80+bytes(msg) (V0) or to_bytes_versioned/bytes(msg) (legacy); kp.sign_message(sign_bytes)  (L221-243)
  response   {"jsonrpc":"2.0","id":<caller id>,"result":{"signature":b64}}  HTTP 200 (L245-256)
      ▼
AGENT SIDE  client re-inserts the signature at index 0 (or i), re-parses, returns signed bytes → broadcast (agent)
```

Launchers of the signer:
- `scripts/start_mainnet_signer.ps1`: sets `SIGNER_KEY_FILE` and `SIGNER_AUTH_TOKEN` in the environment.
- `scripts/watchdog.py:start_signer` (task disabled): `Popen` with **no `env=`**, so it inherits the watchdog's environment.
- A manual `python scripts/remote_signer_server.py`.

## 2. Authentication

| aspect | finding |
|---|---|
| Received as | HTTP header `Authorization: Bearer <token>` |
| Compared | `hmac.compare_digest` over the whole header string (constant time) |
| Enforced only if configured | yes. `SIGNER_ALLOW_NO_AUTH=true` starts the server with **no auth** (an explicit escape hatch; L116-121) |
| Expiration | **none** |
| Rotation | manual only. Delete or replace `C:\conway-secrets\signer_auth_token` and `.secrets/.env MAINNET_SIGNER_TOKEN`, then restart (`start_mainnet_signer.ps1`: "rotation = delete the file") |
| Replay protection | **none** (the token is static; the request id is caller-chosen and ignored) |
| Rate limit | 30 requests / 10 s per IP, in memory, applied **after** auth. It resets on restart, and all loopback callers share it. |
| Stored | plaintext in `C:\conway-secrets\signer_auth_token` **and** `.secrets/.env` (`MAINNET_SIGNER_TOKEN`); env `SIGNER_AUTH_TOKEN` / `MAINNET_SIGNER_TOKEN` when launched (env wins over file) |
| In logs or console | **TOKEN_PARTIAL_DISCLOSURE**: on env/file drift the server logs the first 6 characters of *both* tokens (L96-101). **TOKEN_FULL_DISCLOSURE (launcher):** `start_mainnet_signer.ps1` L51-52 prints `MAINNET_SIGNER_TOKEN=<full token>` to the console on every run, which is the likely origin of the token copies found in IDE agent transcripts. |

## 3. What the signer accepts

A JSON-RPC body whose `params[0]` is the base64 of a **complete serialized Solana transaction** (legacy or versioned/V0, including address-lookup-table V0). It is not a message, an instruction list or an index.

## 4. Transaction parsing

It **is** parsed (`VersionedTransaction.from_bytes`), but **only for structure**, in order to extract the message bytes to sign and apply the correct V0 `0x80` prefix. No field of the parsed message is inspected afterwards. The signer does **not** even check that its own pubkey is one of the required signers (it would produce a useless signature, but it signs anyway). Address-lookup-table accounts are not resolved.

## 5. Signer policy (inside the signer process)

| # | control | status |
|---|---|---|
| A | program IDs | **NOT_ENFORCED** |
| B | instruction types | **NOT_ENFORCED** |
| C | recipient accounts | **NOT_ENFORCED** |
| D | mint | **NOT_ENFORCED** |
| E | source account | **NOT_ENFORCED** |
| F | amount | **NOT_ENFORCED** |
| G | token account | **NOT_ENFORCED** |
| H | fee payer | **NOT_ENFORCED** |
| I | account metas | **NOT_ENFORCED** |
| J | compute budget | **NOT_ENFORCED** |
| K | arbitrary CPI | **NOT_ENFORCED** (not even observable without simulation) |
| L | authority-changing instructions | **NOT_ENFORCED** |
| M | SOL transfer | **NOT_ENFORCED** |
| N | SPL transfer | **NOT_ENFORCED** |
| O | Jupiter | **NOT_ENFORCED** (Jupiter-built transactions are signed as-is) |
| P | Pump.fun / token launch | **NOT_ENFORCED** |
| Q | close account | **NOT_ENFORCED** |
| R | delegate / approve | **NOT_ENFORCED** |
| S | mint authority | **NOT_ENFORCED** |
| T | freeze authority | **NOT_ENFORCED** |
| U | upgrade authority | **NOT_ENFORCED** |

What *is* enforced by the signer: bearer token (when configured), per-IP rate limit, path, body size, JSON-RPC method name, a structurally valid transaction.

## 6. Multisig: **SIGNER DOES NOT ENFORCE MULTISIG**

The signer checks no multisig address, threshold, identities, approvals, proposal ID, approved-transaction fingerprint or signer count. Multisig exists only in the agent (`security/multisig.require_multisig`), with these weaknesses:

- **Not bound to the transaction that gets signed.** Approvals are stored per `tx_id` string, and several callers pass **fixed IDs**: `"auto_buyback"`, `"debt_convert_auto"`, `"own_token_create"`, `"arbitrage_auto"`, `"adapter_swap_usdc_to_sol"`, `"adapter_swap_sol_to_usdc"`. One approval set for such an ID would authorize **every future** operation with that ID. The signed payload binds `tx_id|amount|recipient|created_at`, not the Solana message bytes.
- It only applies when `amount_usd >= MT_MULTISIG_THRESHOLD_USD` (10), which equals `PER_TX_LIMIT_USD` (10).
- It is an in-process Python call. Code running in the agent process can skip it and call the signer directly.

## 7. Value limits: **SIGNER LIMITS DEPEND ON AGENT**

The signer has no per-transaction, daily, per-recipient, per-program, per-asset or per-operation-type limit. Every limit (`economic_core/spend.py`, `PER_TX/HOURLY/DAILY_LIMIT_USD`, per-agent budgets in `agents_store`, trading caps) lives in the agent process.

## 8. Allowlists

**None in the signer**: no allowed programs, recipients, mints, source accounts or instruction types. The only address whitelist is the agent's (`guardrails.py` → `whitelisted_addresses`, DB-backed).

## 9. Signer key isolation

| aspect | finding |
|---|---|
| Loaded from | `SIGNER_PRIVATE_KEY_B64` env, else `SIGNER_KEY_FILE`, else `C:\conway-secrets\signer.key`. Read **on every request** (`get_keypair()` inside `do_POST`). |
| Process with access | the signer process, but in practice **any process of any local user** (see ACL) |
| **Filesystem ACL** | `signer.key`, `signer_auth_token` and `operator_*.key` (and the folder) grant **`Modify` to *Authenticated Users*** and `ReadAndExecute` to *Users* (inherited defaults for a folder created under `C:\`). Any local account can **read the key** and **replace the key or token**. |
| Operator keys on the same machine | the 2 local seeds (`operator_1/2.key`, **not** the registered `MT_OPERATOR_PUBKEYS`) sit in the same folder; the registered operators' private keys were not found on this host |
| Wallet key on the same machine | yes: the signer key **is** the wallet key (`AwYd…NaUc`) |
| Signer token and key on the same host | yes, same folder, same ACL |
| Separation | **none in practice**: same machine, same Windows user as the agent, plain loopback HTTP. It is just another local process. |
| Historical exposure | the key is already compromised (git history / IDE provider / shell history; see the security reports) |

## 10. Network boundary

- Bind: `SIGNER_BIND` env, default `127.0.0.1`. Port **8443**, **plain HTTP**.
- No TLS, no mTLS, no reverse proxy.
- No Windows Firewall rule for 8443.
- The client requires `MAINNET_SIGNER_ALLOW_HTTP=true` plus `MAINNET_SIGNER_EXPLICIT_LOOPBACK=true` to talk to it; both are set in `.secrets/.env`.

**`127.0.0.1` plus the bearer token is the only barrier**, and the token is a static plaintext file that every local user can read. Setting `SIGNER_BIND=0.0.0.0` would expose the oracle to the LAN behind the same single token.

## 11. Replay

Nothing is deduplicated:
- the same request, serialized transaction, message, operation ID or token can be signed **any number of times**;
- the client's "idempotency" id is a fresh `uuid4` per call, and the server ignores it;
- no signed-message ledger exists.

The recent blockhash only makes an identical transaction invalid **on chain** after it lands or expires. It gives no protection at the application level: signing new transactions, re-signing within the blockhash window, signing a durable-nonce transaction.

## 12. Logging

| item | logged? |
|---|---|
| Token | **partial**: 6-char prefix on drift (server). **Full**: printed by `start_mainnet_signer.ps1`. |
| Private key | not logged (good) |
| Serialized transaction | not logged by the signer |
| Account addresses | server startup logs the signer **pubkey** (public); `get_mainnet_signer()` audit-logs the pubkey (public) |
| Signatures | not logged; only "signature generated for request ID <caller id>" |
| Errors | `Erro ao assinar transação: {e}` logs the exception text (parse errors, not secrets) |
| Access log | `BaseHTTPRequestHandler` default access log to stderr: client IP, method, path, status |

## 13. Failure modes (signer side unless stated)

| case | outcome |
|---|---|
| invalid or missing token | **REJECT** (401), when auth is configured |
| malformed transaction | **FAIL-CLOSED** (500 `internal error`) |
| unsupported program | **ALLOW (signs)** |
| unauthorized recipient | **ALLOW (signs)** |
| excessive amount | **ALLOW (signs)** |
| unknown mint | **ALLOW (signs)** |
| unknown instruction | **ALLOW (signs)** |
| duplicate request | **ALLOW (signs again)** |
| policy unavailable | there is no policy, so **ALLOW (signs)** |
| DB unavailable | **ALLOW (signs)** (the signer uses no DB) |
| key file missing or corrupt | **FAIL-CLOSED** (startup refuses; per request → 500) |
| signer unavailable | **FAIL-CLOSED on the agent side** (`RemoteSignerError`; circuit breaker) |

**CRITICAL BLOCKER:** every policy-relevant error class results in a signature. There is no fail-closed policy because there is no policy.

## 14. Threat model

| scenario | outcome |
|---|---|
| A. attacker has only the signer token | **neither**: any transaction is signed (requires reaching loopback:8443 while the signer runs) |
| B. attacker has only the operator token | **blocked only by agent**: only agent API flows (approvals, whitelist, withdrawals to the creator wallet, tasks) under the agent's caps, whitelist and multisig |
| C. attacker controls the agent process | **neither**: the process holds the signer token and can POST any transaction |
| D. attacker controls localhost (any local user) | **neither**: can read `signer.key` directly (ACL), bypassing the signer entirely |
| E. attacker can submit a serialized transaction (with token) | **neither** |
| F. SOL transfer | via the signer: **neither**; via agent flows: **blocked only by agent** |
| G. SPL transfer | via the signer: **neither**; via agent flows: **blocked only by agent** |
| H. Jupiter swap | via the signer: **neither**. Via the agent: amount and multisig gates only; **the Jupiter-built transaction itself is never inspected**, by the agent or the signer. |
| I. Pump.fun launch | via the signer: **neither**. Via the agent: launch gates plus a client-side index check; the create transaction is PumpPortal-built. |
| J. authority change | **neither** (no agent flow emits it, but the signer would sign it) |

No scenario is blocked by the signer, and none is blocked by both.

## 15. Q1

> "Quem possui SOMENTE o signer token consegue fazer o signer assinar uma transação Solana arbitrária?"

**YES.**

Call path: POST `/` to `127.0.0.1:8443` with `Authorization: Bearer <token>` and `{"method":"sign_raw_transaction","params":[b64(any valid tx)]}` → auth passes → `VersionedTransaction.from_bytes` (structure only) → `kp.sign_message(...)` → signature returned. The holder can then broadcast it: for example a SOL, SPL or Token-2022 transfer draining `AwYd…NaUc`, or a close-account.

Precondition: network reach to the signer's bind address while it runs. Loopback by default, which means any local process.

## 16. Q2

> "Quem controla o processo do agent, mas não possui as chaves externas de multisig, consegue obter assinatura suficiente para mover fundos?"

**YES** (whenever the signer is running).

Call path:
- The agent process has `config.MAINNET_SIGNER_TOKEN` (from `.secrets/.env`) and `MAINNET_SIGNER_URL`.
- It can call `RemoteSignerClient().sign_transaction(any_tx)` directly, or POST to the signer, **without passing through `require_multisig`**, which is only an in-process Python check.
- The signer verifies no approvals.
- Even within the normal flows, multisig applies only at ≥ $10, and several flows use reusable fixed approval IDs.

Additionally, the same OS user can read the key file itself (§9). Multisig keys are therefore **not** a barrier against a compromised agent process.

## 17. Current security rating: **CRITICAL**

Factual basis:
1. The signer enforces no transaction policy (§5), no multisig (§6), no limits (§7), no allowlists (§8) and no replay protection (§11).
2. The only barrier is a static plaintext bearer token on loopback HTTP, and the token has been printed in full by the launcher.
3. The key file is readable **and writable** by every authenticated local user (§9).
4. The signer key is already publicly compromised (git history since 2026-09-09).
5. Every agent-side protection (caps, whitelist, multisig, human approval) can be bypassed by anything that runs in, or as, the agent's user.

## 18. Existing tests

| file | tests | proves | does NOT prove |
|---|---|---|---|
| `tests/test_phase6_mainnet_prep.py::TestRemoteSigner` | `test_refuses_http`, `test_refuses_empty_config`, `test_ssrf_guard_blocks_private_targets`, `test_holds_no_private_key_attribute`, `test_sign_roundtrip_via_mock_http`, `test_error_response_raises` | **client** config guards (HTTPS, SSRF, empty config), no key attribute on the client, signature re-insertion with a mocked HTTP server, error propagation | anything about the **server**: auth, policy, limits, replay |
| `tests/test_phase6_mainnet_prep.py::TestMultisig` | `test_add_and_check_two_of_two`, `test_tampered_payload_rejected`, `test_unregistered_operator_rejected`, … | agent-side Ed25519 approval storage and verification | binding to the signed Solana message; enforcement by the signer; that callers cannot bypass it |
| `tests/test_phase6_mainnet_prep.py::TestMainnetGate` | readiness gates | agent-side readiness checks | signer behaviour |
| `tests/test_self_wallet_and_token.py::test_remote_signer_client_sends_bearer_token` | — | the client sends the Bearer header | that the server rejects a wrong or absent token |
| `tests/test_phase38_launch_executor.py` | gates, happy path, blockhash retry | launch flow with a mocked signer | signer-side validation of the create transaction |
| `tests/test_phase38_v0_signer_prefix.py::test_signer_branch_matches_onwire_message_bytes` | — | V0 `0x80` prefix correctness | skipped unless `CONWAY_LIVE_JUPITER_TESTS=1`; no security property |
| `tests/test_jito_bundle_safety.py` | tip bounds, canonical tip accounts, no re-broadcast | Jito path safety | signer policy |
| `tests/test_phase2f_launch_authority.py`, `tests/test_phase2f_idempotency.py` | multisig gate on launch; crash idempotency | agent-side gating and idempotency | signer-side replay or policy |
| `tests/test_secret_remediation_guards.py::test_signer_drift_log_does_not_print_token_prefix` | strict xfail | documents the 6-character token prefix log | — |

**No test exercises `remote_signer_server.SignerHandler`**: not the 401 path, rate limit, body size, method check, or any policy.

## 19. Hardening design (not implemented)

**Where the policy must live:** **inside the signer process** (or an HSM or KMS policy engine in front of the key), as the independent barrier. It must be configured from a policy file owned by the signer's own OS account, **not** from the agent's `.env`, DB or API. The agent's checks remain as a first layer only.

1. **Isolation first**
   - Run the signer under a dedicated OS account (ideally a dedicated host, VM or HSM).
   - Key file ACL restricted to that account only (remove *Authenticated Users* and *Users*).
   - The agent's user must not be able to read the key or the policy.
2. **Transport**
   - Use a named pipe or Unix socket with an ACL, or mTLS. Keep a bearer token only as a second factor.
   - Short-lived tokens with an expiry, and a rotation procedure.
   - Never print tokens (remove the launcher `Write-Host`, remove the prefix log).
3. **Decode before signing** (fail-closed on anything not understood)
   - Parse the message; require the signer pubkey to be a required signer at an expected index.
   - **Reject address-lookup-table V0 messages unless every lookup table is allowlisted and resolved from a pinned RPC**, because otherwise account keys cannot be verified.
   - Reject unknown programs, and unknown instruction discriminators within allowed programs.
4. **Program allowlist:** an explicit set, for example System (transfer only), SPL Token and Token-2022 (TransferChecked, ATA create, sync-native), Compute Budget, and Jupiter / Pump.fun programs only if their operations are explicitly approved. Everything else is rejected.
5. **Recipient allowlist, mint allowlist and source-account allowlist**, per operation type.
6. **Instruction-type denylist:** SetAuthority, Approve / Delegate, CloseAccount to a non-allowlisted destination, Upgrade / SetAuthority on BPF loaders, InitializeMint authorities → always reject.
7. **Amount limits** computed **by the signer** from the decoded instructions (lamports; token amount × decimals per mint), per transaction and per rolling window, in the signer's own append-only ledger. Values are to be decided by the operator; none are invented here.
8. **Operation types:** each request declares an operation type (transfer, swap, launch, remit, …), and the signer validates that the decoded instructions match that type's template.
9. **Transaction fingerprint and approval binding:** fingerprint = SHA-256(message bytes as signed). Above an operator-set threshold, the signer requires N-of-M Ed25519 approvals **over that fingerprint** (plus expiry), with operator pubkeys configured **in the signer**. This removes the reusable fixed-ID approvals.
10. **Replay protection:** persist each signed fingerprint and request nonce; refuse duplicates. Require a request nonce and timestamp inside the authenticated envelope; reject stale requests; reject durable-nonce transactions unless explicitly allowed.
11. **Fail-closed:** policy file missing or invalid, ledger unavailable, lookup table unresolvable, or any decode error → **reject**. Use a signer-side kill switch file.
12. **Observability:** log the fingerprint, operation type, decoded summary and decision. Never log tokens, keys or full transactions.

## 20. Solana scope

- **Solana only.** No other chain appears in the signer or its callers.
- Legacy and **versioned V0** transactions are handled; the V0 `0x80` signing prefix is correct.
- Assets: SOL, SPL Token and Token-2022.
- Flows: Jupiter swaps (API-built V0 transactions with lookup tables), Jito tips, Pump.fun / PumpPortal launches (two-signer create transaction), own-token mint.
- This phase changed nothing. Solana scope: **PRESERVED**.

## 21. Blockers (the signer must stay OFF)

1. **No signer-side policy** (§5–§8, §13). Blind signing oracle.
2. **Key and token files world-writable for authenticated users** (§9).
3. **Signer key already compromised** (wallet preserved and migration deferred by operator decision). Signing must stay disabled.
4. **No replay protection** (§11).
5. **Multisig bypassable and not transaction-bound** (fixed reusable IDs; agent-side only) (§6).
6. **Token disclosure:** full token printed by `start_mainnet_signer.ps1`; 6-character prefix logged on drift. Tokens are not yet rotated (post-rotation verification: BLOCKED).
7. **No automated tests of the signer server** (§18).
8. Jupiter- and PumpPortal-built transactions are signed without content inspection, by the agent or the signer.
