# Operator security actions (Block 4)

Only the operator can do these steps. Claude did not do them. No command here prints a secret value: keys and tokens are read only inside the commands, and only public keys, signatures and hashes are shown.

Run the steps in order. Each one is a precondition checked by `scripts/mainnet_readiness.py`.

---

## 1. ACL of the signer key (Administrator PowerShell)

Run this in a plain elevated PowerShell, not an IDE or agent terminal.

- The operator is a member of Administrators, and the initial owner of `signer_auth_token` is the current user. That is why ownership moves to Administrators first.
- Both operator keys sit next to the signer key. They are locked down here, and step 4 moves them off this machine.

```powershell
$d = 'C:\conway-secrets'
icacls $d /save "$env:USERPROFILE\Documents\conway-secrets-acl-backup.txt" /T /C
net user conway-signer * /add /passwordchg:no /comment:"Conway remote signer (no interactive logon)"
icacls $d /setowner "*S-1-5-32-544" /T /C
icacls $d /inheritance:r
icacls $d /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "conway-signer:(OI)(CI)RX"
icacls $d /remove:g "*S-1-5-11" "*S-1-5-32-545" "$env:USERNAME"
Get-ChildItem $d -Force | ForEach-Object { icacls $_.FullName /reset /C }
icacls "$d\operator_1.key" /inheritance:r /grant:r "*S-1-5-18:F" "*S-1-5-32-544:F"
icacls "$d\operator_2.key" /inheritance:r /grant:r "*S-1-5-18:F" "*S-1-5-32-544:F"
New-Item -ItemType Directory "$d\signer-state" | Out-Null
icacls "$d\signer-state" /grant "conway-signer:(OI)(CI)M"
icacls $d; icacls "$d\signer.key"; icacls "$d\signer_auth_token"; icacls "$d\signer-state"
```

Then deny interactive logon:

1. Open `secpol.msc` → User Rights Assignment.
2. Add `conway-signer` to "Deny log on locally".
3. Add `conway-signer` to "Deny log on through Remote Desktop Services".

To roll back: `icacls C:\ /restore "$env:USERPROFILE\Documents\conway-secrets-acl-backup.txt"`.

**Verification.** In a non-elevated shell, `venv\Scripts\python.exe -m pytest tests/test_signer_key_acl.py` must turn its 3 strict xfails into XPASS. When that happens, remove the `PENDING` marker.

## 2. Signer deployment readable by `conway-signer` only

The repository lives under the operator's workspace, which `conway-signer` cannot read.

1. Copy the signer code and a venv to a directory of your choice, `<SIGNER_APP_DIR>`. It must be readable by `conway-signer` and **not writable by the operator** (same `icacls` pattern as step 1, with RX for `conway-signer`). The signer needs `scripts\remote_signer_server.py` and `security\signer_policy.py`.
2. Create a Scheduled Task that runs **as `conway-signer`** ("run whether user is logged on or not"):
   - start disabled;
   - environment: `SIGNER_POLICY_FILE=C:\conway-secrets\signer_policy.json`, `SIGNER_REPLAY_DB=C:\conway-secrets\signer-state\replay.db`, `SIGNER_POLICY_SHA256=<value from step 3>`.
3. The watchdog must never start the signer.

## 3. Signer policy and replay DB (elevated shell)

```powershell
cd <REPO_DIR>
Copy-Item security\signer_policy.example.json C:\conway-secrets\signer_policy.json
notepad C:\conway-secrets\signer_policy.json
venv\Scripts\python.exe scripts\signer_control_plane.py init-replay-db --replay-db C:\conway-secrets\signer-state\replay.db
venv\Scripts\python.exe scripts\signer_control_plane.py policy-sha256 --policy C:\conway-secrets\signer_policy.json
```

Fill in the policy yourself:

- `network`
- `signer_pubkey`
- `allowed_programs`, `allowed_instruction_kinds`, `allowed_recipients`, `allowed_source_accounts`, `allowed_mints`, `allowed_operation_types`
- `max_amount_per_tx`, `max_amount_per_window`, `window_seconds`
- `approval_threshold` (≥ 2), `operator_pubkeys_b64`, `approval_max_ttl_seconds`

Keep `"signing_enabled": false` until step 8.

**Verification.** Run this as `conway-signer`, or elevated. It must list only the reasons you still expect:

```powershell
venv\Scripts\python.exe scripts\signer_control_plane.py gate --policy C:\conway-secrets\signer_policy.json --replay-db C:\conway-secrets\signer-state\replay.db
```

## 4. Operator approval keys off this machine

Each operator keeps their own Ed25519 key on their own device.

1. Get each public key for `operator_pubkeys_b64`. This prints only the public key:

   ```powershell
   venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'scripts'); from approve_operation import load_operator_key, public_b64; print(public_b64(load_operator_key(r'<PATH_TO_OPERATOR_KEY>')))"
   ```

2. Move `operator_1.key` and `operator_2.key` to the operators' devices, then delete them from `C:\conway-secrets`.

To approve one operation (the tool shows the intent first and asks for `YES`):

```powershell
venv\Scripts\python.exe scripts\approve_operation.py --list
venv\Scripts\python.exe scripts\approve_operation.py --operation-id <OP_ID> --operator-key <PATH_TO_OPERATOR_KEY>
```

## 5. Credential rotation and revocation (outside Claude)

- **`OPERATOR_TOKEN` and `DEV_RESET_TOKEN`** (exposed in a Claude transcript):

  ```powershell
  venv\Scripts\python.exe scripts\rotate_local_tokens.py OPERATOR_TOKEN DEV_RESET_TOKEN
  ```

- **Signer auth token.** After step 1 only Administrators can write `C:\conway-secrets\signer_auth_token`. Generate a new value in the elevated shell. Set the same value as `MAINNET_SIGNER_TOKEN` in `.secrets\.env`; edit it yourself and do not paste it anywhere.
- **X/Twitter.** Regenerate the API key/secret and the access token/secret in the developer portal, then update `.secrets\.env`.
- **OpenAI.** Revoke the old key in the OpenAI dashboard. The runtime no longer uses it.

## 6. Git exposure

This only covers what can be cleaned. It does not decide the wallet question.

```powershell
git rm --cached config_dump.txt CRITICAL_BUGS_REPORT.md
git commit -m "Remove files that embedded credential values"
git rev-list --objects --all | Select-String 64dabc8208
```

The last line prints the blob id and path only, never content.

A history rewrite needs `git filter-repo` plus a force-push, and every clone becomes stale. Decide it deliberately: `--invert-paths --path config_dump.txt --path CRITICAL_BUGS_REPORT.md`, plus `--strip-blobs-with-ids` for the full blob id. Check whether the GitHub repository is private.

**The wallet key stays COMPROMISED in any case.** A rewrite does not undo past exposure. This phase keeps the same wallet, as decided.

## 7. Reconciliation decisions (`UNKNOWN_ORIGIN` and baseline)

Record your decision for each of the 8 operations listed in the attribution report:

```powershell
venv\Scripts\python.exe scripts\record_operator_decision.py --signature <SIG> --decision AGENT|EXTERNAL|UNKNOWN --note "<who/why>"
```

Optionally, accept an accounting **baseline** (opening balance). History stays recorded exactly as reconciled, and profit after the baseline must be proven from zero:

```powershell
venv\Scripts\python.exe scripts\record_operator_decision.py --baseline --note "<who/why>"
venv\Scripts\python.exe scripts\reconcile_onchain.py --apply
```

## 8. Controlled mainnet

Only after steps 1–7 **and** the checklist `venv\Scripts\python.exe scripts\mainnet_readiness.py` reports `READY`:

- set `signing_enabled: true` in the signer policy and re-pin `SIGNER_POLICY_SHA256`;
- enable the signer task;
- apply the mainnet environment yourself.

Every financial path still requires operator approvals per operation. Swaps stay refused by the signer, because no Jupiter decoder or allowlist exists.
