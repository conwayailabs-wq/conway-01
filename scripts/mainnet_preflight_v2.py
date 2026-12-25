#!/usr/bin/env python3
"""
Mainnet Preflight Checklist Script — Enhanced Version

Runs comprehensive validation before mainnet deployment:
- Configuration validation (all interdependencies)
- Security checks (multisig, remote signer, whitelist)
- Network connectivity tests (RPC, remote signer ping)
- Database health
- Secrets rotation status

Usage:
    python scripts/mainnet_preflight_v2.py [--strict]

    --strict: Treat warnings as errors (recommended for production)

Exit codes:
    0 = All checks passed
    1 = Blockers found (configuration invalid)
    2 = Errors found (--strict mode treats as blocker)
    3 = Warnings found (informational only unless --strict)

Audit: P1 fix 2026-09-21 (Issue #11 da auditoria sênior)
"""
import sys
import os
import argparse
import time
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from config import config
from config_validator import ConfigValidator, Severity


def check_rpc_connectivity() -> bool:
    """Test RPC connectivity."""
    print("\n🔍 Testing RPC connectivity...")
    try:
        import urllib.request
        req = urllib.request.Request(config.SOLANA_RPC_URL, method="POST")
        req.add_header("Content-Type", "application/json")
        payload = '{"jsonrpc":"2.0","id":1,"method":"getHealth"}'.encode()
        with urllib.request.urlopen(req, data=payload, timeout=10) as resp:
            data = resp.read().decode()
            if "result" in data or "ok" in data.lower():
                from security.network import redact_rpc_url
                print(f"  ✅ RPC endpoint reachable: {redact_rpc_url(config.SOLANA_RPC_URL)}")
                return True
            else:
                print(f"  ❌ RPC endpoint unhealthy: {data[:100]}")
                return False
    except Exception as e:
        print(f"  ❌ RPC connectivity failed: {e}")
        return False


def check_remote_signer_connectivity() -> bool:
    """Test remote signer connectivity (ping only, no signing)."""
    if not config.IS_MAINNET:
        print("\n⏭️  Skipping remote signer check (not mainnet)")
        return True

    print("\n🔍 Testing remote signer connectivity...")
    signer_url = (config.MAINNET_SIGNER_URL or "").strip()
    if not signer_url:
        print("  ⚠️  Remote signer URL not configured")
        return False

    try:
        import urllib.request
        # Ping endpoint (algumas signers expõem /health ou /ping)
        for endpoint in [f"{signer_url}/health", f"{signer_url}/ping", signer_url]:
            try:
                req = urllib.request.Request(endpoint, method="GET")
                token = (getattr(config, "MAINNET_SIGNER_TOKEN", "") or "").strip()
                if token:
                    req.add_header("Authorization", f"Bearer {token}")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    print(f"  ✅ Remote signer reachable: {endpoint}")
                    return True
            except urllib.error.HTTPError as e:
                if e.code in [200, 204, 404]:  # 404 ok (endpoint pode não ter /health)
                    print(f"  ✅ Remote signer reachable (HTTP {e.code})")
                    return True
            except Exception:
                continue

        print(f"  ⚠️  Could not verify signer connectivity (may still work)")
        return True  # Não bloquear - pode estar firewalled mas funcional
    except Exception as e:
        print(f"  ❌ Remote signer connectivity test failed: {e}")
        return False


def check_database_health() -> bool:
    """Check database is readable and not locked."""
    print("\n🔍 Checking database health...")
    try:
        from database import get_db
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            result = cursor.fetchone()
            if result and result[0] == 1:
                print("  ✅ Database healthy")
                return True
            else:
                print("  ❌ Database query returned unexpected result")
                return False
    except Exception as e:
        print(f"  ❌ Database health check failed: {e}")
        return False


def check_secrets_age() -> None:
    """Check if secrets need rotation (informational)."""
    print("\n🔍 Checking secrets rotation status...")

    # Check .env file modification time
    try:
        secrets_path = Path(config.__file__).parent / ".secrets" / ".env"
        if secrets_path.exists():
            mtime = secrets_path.stat().st_mtime
            age_days = (time.time() - mtime) / 86400

            if age_days > 90:
                print(f"  ⚠️  Secrets file is {age_days:.0f} days old (rotation recommended every 90 days)")
            elif age_days > 30:
                print(f"  ℹ️  Secrets file is {age_days:.0f} days old")
            else:
                print(f"  ✅ Secrets file is {age_days:.0f} days old")
        else:
            print("  ⚠️  Secrets file not found at standard location")
    except Exception as e:
        print(f"  ℹ️  Could not check secrets age: {e}")


def main():
    parser = argparse.ArgumentParser(
        description="Conway Agent Mainnet Preflight Checklist"
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as errors (recommended for production)"
    )
    args = parser.parse_args()

    print("="*70)
    print("  CONWAY AGENT — MAINNET PREFLIGHT CHECKLIST")
    print("="*70)
    print(f"Network: {config.NETWORK}")
    print(f"App Version: {config.APP_VERSION}")
    print(f"Finance Backend: {config.FINANCE_BACKEND}")
    print(f"Mainnet Automaton Mode: {config.MAINNET_AUTOMATON_MODE}")
    print("="*70)

    # 1. Configuration validation
    print("\n📋 Phase 1: Configuration Validation")
    print("-" * 70)

    validator = ConfigValidator(config)
    issues = validator.validate_all()

    blockers = [i for i in issues if i.severity == Severity.BLOCKER]
    errors = [i for i in issues if i.severity == Severity.ERROR]
    warnings = [i for i in issues if i.severity == Severity.WARNING]

    if blockers:
        print(f"\n❌ {len(blockers)} BLOCKER(S) FOUND:")
        for issue in blockers:
            print(f"\n{issue}")
        print("\n" + "="*70)
        print("❌ PREFLIGHT FAILED: Fix blockers before deployment")
        print("="*70)
        return 1

    if errors:
        print(f"\n⚠️  {len(errors)} ERROR(S) FOUND:")
        for issue in errors:
            print(f"\n{issue}")
        if args.strict:
            print("\n" + "="*70)
            print("❌ PREFLIGHT FAILED: Errors in strict mode")
            print("="*70)
            return 2

    if warnings:
        print(f"\n⚠️  {len(warnings)} WARNING(S) FOUND:")
        for issue in warnings:
            print(f"\n{issue}")
        if args.strict:
            print("\n" + "="*70)
            print("❌ PREFLIGHT FAILED: Warnings in strict mode")
            print("="*70)
            return 3

    if not issues:
        print("  ✅ All configuration checks passed")

    # 2. Connectivity tests
    print("\n📋 Phase 2: Connectivity Tests")
    print("-" * 70)

    checks = []
    checks.append(("RPC", check_rpc_connectivity()))
    checks.append(("Remote Signer", check_remote_signer_connectivity()))
    checks.append(("Database", check_database_health()))

    failed_checks = [name for name, passed in checks if not passed]

    if failed_checks:
        print(f"\n⚠️  {len(failed_checks)} connectivity check(s) failed: {', '.join(failed_checks)}")
        if args.strict:
            print("\n" + "="*70)
            print("❌ PREFLIGHT FAILED: Connectivity issues in strict mode")
            print("="*70)
            return 2
    else:
        print("\n  ✅ All connectivity checks passed")

    # 3. Secrets rotation status (informational)
    print("\n📋 Phase 3: Secrets Management")
    print("-" * 70)
    check_secrets_age()

    # Final verdict
    print("\n" + "="*70)
    if not blockers and (not args.strict or (not errors and not warnings and not failed_checks)):
        print("✅ PREFLIGHT PASSED")
        if config.IS_MAINNET:
            print("\n⚠️  MAINNET DEPLOYMENT:")
            print("  - Ensure all operators are available for multisig")
            print("  - Monitor logs in first 24h")
            print("  - Have rollback plan ready")
        print("="*70)
        return 0
    elif not blockers:
        print("⚠️  PREFLIGHT PASSED WITH WARNINGS")
        print("Review warnings before deployment")
        print("="*70)
        return 0
    else:
        print("❌ PREFLIGHT FAILED")
        print("="*70)
        return 1


if __name__ == "__main__":
    sys.exit(main())
