"""Controlled-mainnet readiness checklist (Block 6). Read-only; prints no secret.

  venv\\Scripts\\python.exe scripts\\mainnet_readiness.py

Evaluates the configuration of THIS environment. It contacts the signer only
through its authenticated `health` method (gate state + reasons). Exit code 0
only when every check passes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    from security.mainnet_readiness import evaluate_controlled_mainnet

    res = evaluate_controlled_mainnet()
    for c in res["checks"]:
        print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['id']}: {c['detail']}")
    print("CONTROLLED_MAINNET:", "READY" if res["ready"] else "BLOCKED")
    return 0 if res["ready"] else 2


if __name__ == "__main__":
    sys.exit(main())
