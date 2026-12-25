"""Signer key ACL verification (operator machine only; metadata only, never content).

Target (Option B, PHASE_SIGNER_HARDENING_STEP1_REPORT.md §4):
  C:\\conway-secrets and its files grant access ONLY to SYSTEM, Administrators and
  the dedicated `conway-signer` account; no inherited Authenticated Users / Users;
  the agent/IDE account cannot open the key for read or write.
"""

import os
import sys
from pathlib import Path

import pytest

SECRETS_DIR = Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets")
KEY = SECRETS_DIR / "signer.key"
TOKEN = SECRETS_DIR / "signer_auth_token"

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="Windows ACL check"),
    pytest.mark.skipif(not KEY.exists(), reason="no signer key on this machine"),
]

BROAD_SIDS = {"S-1-5-11", "S-1-5-32-545", "S-1-1-0"}  # Authenticated Users, Users, Everyone


def _acl_sids(path: Path):
    import subprocess

    # .NET instead of Get-Acl: the Microsoft.PowerShell.Security module cannot load here
    ps = (
        f"(Get-Item -LiteralPath '{path}' -Force).GetAccessControl()"
        ".GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | ForEach-Object { "
        "$_.IdentityReference.Value + '|' + $_.FileSystemRights + '|' + $_.IsInherited }"
    )
    env = {k: v for k, v in os.environ.items() if k != "PSModulePath"}  # pwsh-7 parent breaks PS 5.1
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                         timeout=60, env=env)
    if "UnauthorizedAccessException" in (out.stderr or ""):
        pytest.skip("Administrator elevation required to inspect C:\\conway-secrets DACL after Option B ACL hardening")
    rows = [line.split("|") for line in out.stdout.splitlines() if "|" in line]
    assert out.returncode == 0 and rows, "ACL query failed: an empty answer must not count as 'no access'"
    return rows


def _can_open(path: Path, mode: str) -> bool:
    try:
        with open(path, mode):
            pass  # opened and closed immediately; nothing is read or written
        return True
    except PermissionError:
        return False


PENDING = pytest.mark.xfail(
    strict=True,
    reason="PENDING OPERATOR ACTION: Option B ACL (conway-signer only) not applied yet. "
    "Flips to XPASS once applied — then remove this marker.",
)


def test_no_broad_groups_on_signer_secrets():
    for p in (SECRETS_DIR, KEY, TOKEN):
        sids = {row[0] for row in _acl_sids(p)}
        assert not sids & BROAD_SIDS, f"{p.name}: broad group has access"


@PENDING
def test_agent_account_cannot_read_or_write_signer_key():
    """This test runs as the agent/IDE account (the operator's normal user)."""
    assert not _can_open(KEY, "rb")
    assert not _can_open(KEY, "r+b")
    assert not _can_open(TOKEN, "rb")


def test_signer_service_account_exists_with_read_access():
    import subprocess

    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "try { ([Security.Principal.NTAccount]'conway-signer')"
         ".Translate([Security.Principal.SecurityIdentifier]).Value } catch { }"],
        capture_output=True, text=True, timeout=60,
        env={k: v for k, v in os.environ.items() if k != "PSModulePath"},
    ).stdout.strip()
    assert out, "conway-signer account missing"
    rights = {row[0]: row[1] for row in _acl_sids(KEY)}
    assert out in rights and ("Read" in rights[out] or "FullControl" in rights[out])
