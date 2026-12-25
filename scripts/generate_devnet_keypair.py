"""
Generate a disposable Solana Devnet keypair OUTSIDE the running agent.

This script never enables broadcast and never prints a private key to the
dashboard. Prefer the Solana CLI when available.

Usage:
  python scripts/generate_devnet_keypair.py
"""

from __future__ import annotations

import json
import secrets
import shutil
import subprocess
import sys
from pathlib import Path


OUT_DIR = Path(__file__).resolve().parents[1] / ".secrets"
OUT_JSON = OUT_DIR / "devnet-keypair.instructions.json"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gitignore = OUT_DIR / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text("*\n!.gitignore\n", encoding="utf-8")

    solana = shutil.which("solana-keygen")
    keypair_path = OUT_DIR / "devnet-discard-keypair.json"

    if solana:
        if keypair_path.exists():
            print(f"Keypair já existe: {keypair_path}")
            print("NÃO copie isso para o frontend. NÃO use em mainnet.")
            return 0
        cmd = [
            solana,
            "new",
            "--no-bip39-passphrase",
            "--outfile",
            str(keypair_path),
            "--force",
        ]
        print("Gerando keypair com solana-keygen (somente Devnet/teste)...")
        subprocess.check_call(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        print(f"Salvo em {keypair_path}")
        print("Coloque o path/secret apenas no .env local se for integrar depois.")
        print("ALLOW_ONCHAIN_BROADCAST deve permanecer false até o checklist completo.")
        return 0

    # Fallback: write operator instructions without fabricating a fake Solana secret.
    nonce = secrets.token_hex(8)
    payload = {
        "purpose": "disposable-devnet-only",
        "nonce": nonce,
        "mainnet_forbidden": True,
        "broadcast_still_disabled": True,
        "install": "Instale o Solana CLI e rode: solana-keygen new --outfile .secrets/devnet-discard-keypair.json",
        "rules": [
            "Nunca use carteira principal",
            "Nunca cole seed no dashboard",
            "Nunca aponte SOLANA_RPC_URL para mainnet",
            "Mantenha SIMULATION_MODE=true até o Go explícito",
        ],
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("solana-keygen não encontrado no PATH.")
    print(f"Instruções gravadas em {OUT_JSON}")
    print("Instale o Solana CLI e rode este script de novo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
