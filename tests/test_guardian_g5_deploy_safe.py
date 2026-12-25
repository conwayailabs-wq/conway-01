"""G5 verification: static syntax and contract tests for scripts/deploy_safe.ps1 (never executes deploy)."""
from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEPLOY_SCRIPT = REPO_ROOT / "scripts" / "deploy_safe.ps1"


def test_deploy_safe_ps1_parses_with_zero_powershell_syntax_errors():
    assert DEPLOY_SCRIPT.is_file()
    cmd = [
        "powershell",
        "-NoProfile",
        "-Command",
        (
            f"$tokens = $null; $errors = $null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile('{DEPLOY_SCRIPT}', [ref]$tokens, [ref]$errors) | Out-Null; "
            f"if ($errors.Count -gt 0) {{ $errors | ForEach-Object {{ Write-Error $_.Message }}; exit 1 }}; "
            f"Write-Output 'PARSE_OK'"
        ),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    assert res.returncode == 0, f"Parse failed: {res.stderr}"
    assert "PARSE_OK" in res.stdout


def test_deploy_safe_ps1_enforces_all_safety_contracts():
    src = DEPLOY_SCRIPT.read_text(encoding="utf-8")
    # Admin requirement
    assert "#Requires -RunAsAdministrator" in src
    assert "WindowsBuiltInRole]::Administrator" in src
    # Step 1: zero modified tracked files
    assert "git diff --name-only" in src
    assert "git diff --cached --name-only" in src
    # Step 2: pre-deploy tag
    assert "pre-deploy-" in src
    assert "git tag" in src
    # Step 3: backup_restore.py, never Copy-Item on DB in executable code
    assert "backup_restore.py" in src
    stripped_block = src.split("#>", 1)[1] if ("<#" in src and "#>" in src) else src
    code_only = "\n".join(
        line for line in stripped_block.splitlines()
        if not line.lstrip().startswith("#")
    )
    assert "Copy-Item" not in code_only
    # Step 4: prove_working --compare-golden
    assert "prove_working.py" in src
    assert "--compare-golden" in src
    # Step 5: ConwayAgent_Supervisor scheduled task
    assert "ConwayAgent_Supervisor" in src
    assert "Stop-ScheduledTask" in src
    assert "Start-ScheduledTask" in src
    # Step 6: /api/health polling with 120s default
    assert "/api/health" in src
    assert "120" in src
    # Step 7: readiness_check.py
    assert "readiness_check.py" in src
    # Step 6b (H3): /api/stats must be checked within 5 s after health passes
    assert "/api/stats" in src, "H3: deploy_safe.ps1 must verify /api/stats < 5s"
    assert "StatsUrl" in src or "api/stats" in src, "H3: StatsUrl derivation missing"
    assert "TimeoutSec 5" in src, "H3: Invoke-WebRequest for /api/stats must use TimeoutSec 5"
    # Step 8: explicit -AutoRollback gate and zero destructive git commands
    assert "[switch]$AutoRollback" in src
    assert "if ($AutoRollback.IsPresent)" in src
    assert "git reset --hard" not in src
    assert "git clean" not in src
    assert "git stash" not in src

