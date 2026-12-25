"""Mainnet preflight — fail-loud validation of the full readiness gate.

Run before (or after) starting the agent on mainnet:
    python scripts/mainnet_preflight.py

Exits non-zero when any gate check fails, so an operator (or a CI job /
scheduler) notices a missing .env key (e.g. MT_OPERATOR_PUBKEYS) BEFORE
trades start getting rejected with "MAINNET GATE BLOCKED".
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from security.mainnet_gate import evaluate_mainnet_readiness  # noqa: E402


def main() -> int:
    report = evaluate_mainnet_readiness()
    print("=== MAINNET PREFLIGHT ===")
    print(f"network:   {report['network']}")
    print(f"mainnet:   {report['mainnet']}")
    for c in report["checks"]:
        mark = "OK " if c["ok"] else "FAIL"
        print(f"  [{mark}] {c['id']}: {c['detail']}")
    if not report["mainnet"]:
        print("\nNOT targeting mainnet — nothing to preflight (exit 0).")
        return 0
    if report["blocking"]:
        print(f"\nBLOCKING: {', '.join(report['blocking'])}")
        print("Fix the config (usually a missing .secrets/.env key) and re-run.")
        return 1
        
    print("\n=== RUNNING CONFIG VALIDATOR ===")
    from config import config
    from config_validator import ConfigValidator, Severity
    validator = ConfigValidator(config)
    issues = validator.validate_all()
    validator.print_report()
    blockers = [i for i in issues if i.severity == Severity.BLOCKER]
    if blockers:
        print("\nBLOCKING CONFIG ISSUES DETECTED.")
        return 1
        
    print("\nREADY: mainnet gate fully green and config valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
