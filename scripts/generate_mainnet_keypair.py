"""Generate a new mainnet signer keypair and write it straight to a protected file.

SECURITY (2026-11-26): the previous version printed the private key to stdout, which
lands in terminal scrollback, IDE transcripts and AI-agent logs. This version:
  - never prints the private key;
  - refuses to overwrite an existing key file (O_EXCL);
  - on Windows, restricts the file ACL to the current user (icacls);
  - prints only the public key.

Usage:
    python scripts/generate_mainnet_keypair.py [--out C:\\conway-secrets\\signer.key.new]
"""
import argparse
import base64
import os
import secrets
import subprocess
import sys
from pathlib import Path

from solders.keypair import Keypair

DEFAULT_OUT = Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets") / "signer.key.new"
REPO_ROOT = Path(__file__).resolve().parent.parent


def _restrict_acl(path: Path) -> None:
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    user = os.environ.get("USERNAME", "")
    if not user:
        raise RuntimeError("USERNAME not set; cannot restrict ACL")
    subprocess.run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
        check=True,
        capture_output=True,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    out: Path = args.out.resolve()

    try:
        out.relative_to(REPO_ROOT)
        print(f"[ERRO] Recusado: {out} esta dentro do repositorio. Use um caminho fora do repo.")
        return 2
    except ValueError:
        pass

    out.parent.mkdir(parents=True, exist_ok=True)
    kp = Keypair.from_seed(secrets.token_bytes(32))
    secret_b64 = base64.b64encode(bytes(kp)).decode("ascii")

    try:
        fd = os.open(str(out), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(f"[ERRO] {out} ja existe. Nao sobrescrevo chaves. Escolha outro --out.")
        return 2
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(secret_b64)
    del secret_b64
    _restrict_acl(out)

    print(f"[OK] Chave privada gravada em: {out} (ACL restrita ao usuario atual)")
    print(f"[OK] Chave publica: {kp.pubkey()}")
    print("Proximos passos:")
    print("  1. Mova os fundos da carteira antiga para esta chave publica.")
    print("  2. Aponte SIGNER_KEY_FILE para este arquivo e MAINNET_SIGNER_PUBKEY para a pubkey acima.")
    print("  3. NUNCA importe esta chave em carteira de navegador (Phantom etc.).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
