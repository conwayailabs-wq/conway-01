# Secrets Management & Credential Hygiene

## 1. Secrets Management Rules
1. **Never Commit Secrets to Version Control**: `.secrets/`, `.env`, `*.key`, `*.pem`, `id.json` are strictly barred by `.gitignore`.
2. **Dedicated Isolated Loading**: `config.py` loads secrets exclusively from `.secrets/.env` pinned to an absolute path, preventing CWD injection where a rogue `.env` file in a working directory could hijack runtime configuration.
3. **Environment Separation**: Non-secret LLM configuration lives in `llm.env` using strict key allowlisting, separate from cryptographic secrets.
4. **Log Redaction**: All audit logging (`database.py:log_audit`) sanitizes dictionaries, stripping sensitive fields (`private_key`, `seed_phrase`, `operator_token`, `authorization_header`).

## 2. Windows-Specific Secret Protection
- Secret directory `C:\conway-secrets` permissions locked down with Access Control Lists (ACLs) via `scripts/setup_signer_acl.ps1`.
- Access restricted to `SYSTEM` and dedicated service account `conway-signer`, denying access to general user and sandbox processes.
- Memory dumping defenses: Python key strings are purged or garbage-collected promptly to minimize memory persistence windows.

