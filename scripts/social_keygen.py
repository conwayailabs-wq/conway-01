"""Operator script - create the agent's dedicated SOCIAL Ed25519 key (row 22).

Writes SOCIAL_KEY_PATH (default .secrets/social_ed25519.key) once, never
overwrites, and prints only the public key. This key is NOT the treasury,
self-wallet or remote-signer key and must never receive funds.

    python scripts/social_keygen.py [path]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_core.social.identity import generate_social_key  # noqa: E402
from config import config  # noqa: E402


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else config.SOCIAL_KEY_PATH
    try:
        pubkey = generate_social_key(path)
    except FileExistsError:
        print(f"refused: {path} already exists (never overwritten)")
        return 1
    print(f"social pubkey: {pubkey}")
    print("give this pubkey to approved peers; it holds no funds.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
