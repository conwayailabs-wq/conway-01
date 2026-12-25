"""
scripts/setup_receive_only.py
=============================
Writes the receive-only Mainnet .env (docs/MAINNET_RECEIVE_ONLY.env.example)
for the operator. OPERATOR_TOKEN is generated here and never printed: read it
from the file when you need it.

    python scripts/setup_receive_only.py --pubkey <treasury public address>

Refuses to overwrite an existing file and to accept anything but a valid
Solana public key (32 bytes, base58). Never asks for or touches a private key.
"""
from __future__ import annotations

import argparse
import pathlib
import secrets
import sys

import base58

_ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATE = _ROOT / "docs" / "MAINNET_RECEIVE_ONLY.env.example"
DEFAULT_OUT = _ROOT / ".secrets" / ".env"


def _valid_pubkey(value: str) -> bool:
    if not 32 <= len(value) <= 44:
        return False
    try:
        return len(base58.b58decode(value)) == 32
    except ValueError:
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    ap.add_argument("--pubkey", required=True, help="treasury PUBLIC address clients pay")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args(argv)

    pubkey = args.pubkey.strip()
    if not _valid_pubkey(pubkey):
        print("ERRO: --pubkey nao e um endereco publico Solana valido.", file=sys.stderr)
        return 2
    out = pathlib.Path(args.out)
    if out.exists():
        print(f"ERRO: {out} ja existe; nada foi alterado.", file=sys.stderr)
        return 1

    text = TEMPLATE.read_text(encoding="utf-8")
    text = text.replace("MAINNET_SIGNER_PUBKEY=<endereco-publico-da-tesouraria>",
                        f"MAINNET_SIGNER_PUBKEY={pubkey}")
    text = text.replace("OPERATOR_TOKEN=<token-forte-aleatorio-min-32-chars>",
                        f"OPERATOR_TOKEN={secrets.token_urlsafe(48)}")
    if "=<" in text:
        print("ERRO: o template tem campos novos sem preencher; nada foi escrito.", file=sys.stderr)
        return 3

    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "x", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"OK: {out} criado (receive-only, gateway :8788). OPERATOR_TOKEN gerado e NAO exibido.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
