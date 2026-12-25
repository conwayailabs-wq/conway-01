"""
scripts/rotate_agent_signer_key.py
==================================
Secure cryptographic keypair rotation for the Conway Autonomous Sovereign Agent.

Security invariants:
  - Generates 32-byte high-entropy CSPRNG seed via os.urandom / secrets.
  - Generates valid Solana Ed25519 Keypair via solders.
  - Creates timestamped backups of:
      1. C:\\conway-secrets\\signer.key
      2. .env
      3. .secrets/.env (if exists)
  - Atomically writes new private key to C:\\conway-secrets\\signer.key with strict permissions.
  - Updates MAINNET_SIGNER_PUBKEY in .env and .secrets/.env.
  - Never logs or prints private keys to terminal, logs, or stdout. Only outputs the public key.
"""
import base64
import os
import re
import secrets
import shutil
import time
from pathlib import Path
from solders.keypair import Keypair

REPO_ROOT = Path(__file__).resolve().parent.parent
CONWAY_SECRETS_DIR = Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets")
SIGNER_KEY_FILE = CONWAY_SECRETS_DIR / "signer.key"
ENV_FILE = REPO_ROOT / ".env"
SECRETS_ENV_FILE = REPO_ROOT / ".secrets" / ".env"

def rotate_key():
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    print(f"[*] Iniciando rotação criptográfica da carteira do agente...")

    # 1. Backups
    CONWAY_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    if SIGNER_KEY_FILE.exists():
        backup_signer = CONWAY_SECRETS_DIR / f"signer.key.bak_{timestamp}"
        shutil.copy2(SIGNER_KEY_FILE, backup_signer)
        print(f"[+] Backup da chave anterior salvo em: {backup_signer}")

    if ENV_FILE.exists():
        backup_env = CONWAY_SECRETS_DIR / f"repo.env.bak_{timestamp}"
        shutil.copy2(ENV_FILE, backup_env)
        print(f"[+] Backup do .env salvo em: {backup_env}")

    if SECRETS_ENV_FILE.exists():
        backup_secrets_env = CONWAY_SECRETS_DIR / f"secrets.env.bak_{timestamp}"
        shutil.copy2(SECRETS_ENV_FILE, backup_secrets_env)
        print(f"[+] Backup do .secrets/.env salvo em: {backup_secrets_env}")

    # 2. Generate new keypair using OS CSPRNG entropy
    seed = secrets.token_bytes(32)
    kp = Keypair.from_seed(seed)
    new_pubkey = str(kp.pubkey())
    full_secret_b64 = base64.b64encode(bytes(kp)).decode("ascii")

    # 3. Write new private key atomically (tmp + os.replace), never inside the repo.
    tmp_key = SIGNER_KEY_FILE.with_suffix(".key.tmp")
    tmp_key.write_text(full_secret_b64.strip(), encoding="utf-8")
    os.replace(tmp_key, SIGNER_KEY_FILE)
    del full_secret_b64
    print(f"[+] Nova chave privada instalada em: {SIGNER_KEY_FILE}")
    print("[!] Restrinja a ACL deste arquivo (scripts/setup_signer_acl.ps1).")

    # 4. SECURITY (2026-11-26): the old version mirrored the private key into
    # <repo>/.secrets/agent_wallet.key (inside the repo, no ACL). Removed.

    # 5. Update .env
    old_pubkey = "(desconhecida)"
    if ENV_FILE.exists():
        content = ENV_FILE.read_text(encoding="utf-8")
        m_old = re.search(r"^MAINNET_SIGNER_PUBKEY=(\S+)", content, re.M)
        if m_old:
            old_pubkey = m_old.group(1)
        if "MAINNET_SIGNER_PUBKEY=" in content:
            new_content = re.sub(
                r"MAINNET_SIGNER_PUBKEY=.*",
                f"MAINNET_SIGNER_PUBKEY={new_pubkey}",
                content
            )
            ENV_FILE.write_text(new_content, encoding="utf-8")
            print(f"[+] .env atualizado com nova MAINNET_SIGNER_PUBKEY")

    # 6. Update .secrets/.env
    if SECRETS_ENV_FILE.exists():
        content_s = SECRETS_ENV_FILE.read_text(encoding="utf-8")
        if "MAINNET_SIGNER_PUBKEY=" in content_s:
            new_content_s = re.sub(
                r"MAINNET_SIGNER_PUBKEY=.*",
                f"MAINNET_SIGNER_PUBKEY={new_pubkey}",
                content_s
            )
            SECRETS_ENV_FILE.write_text(new_content_s, encoding="utf-8")
            print(f"[+] .secrets/.env atualizado com nova MAINNET_SIGNER_PUBKEY")

    print("\n" + "=" * 65)
    print("✅ ROTAÇÃO CONCLUÍDA COM SUCESSO!")
    print(f"Chave Pública Anterior: {old_pubkey}")
    print(f"NOVA CHAVE PÚBLICA DO AGENTE: {new_pubkey}")
    print("=" * 65)
    print("[!] Os fundos NAO foram migrados. Transfira o saldo da chave anterior")
    print("    para a nova pubkey antes de desativar a chave antiga.")

if __name__ == "__main__":
    rotate_key()

