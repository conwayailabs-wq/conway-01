<#
.SYNOPSIS
    Unified single-entrypoint security, ARTEX adversarial, PQ crypto, claims, and audit test runner for Conway-01.
.DESCRIPTION
    Executes in order (fail-closed on any non-zero exit code):
      1. python scripts/secret_scan.py --tracked --allow-known
      2. python scripts/claims_check.py --strict
      3. python -m pytest tests/audit_new/ -v -p no:hypothesis --timeout=300
      4. python -m pytest <ARTEX + Injection + PQ + Signer security suites> -p no:hypothesis --timeout=300
      5. (Optional -Full) python -m pytest tests/ -p no:hypothesis
#>
param(
    [switch]$Full
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RepoRoot "venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) { $VenvPython } else { "python" }
Push-Location $RepoRoot

function Invoke-AuditStep {
    param(
        [string]$Label,
        [string[]]$CommandArgs
    )
    Write-Host "`n=== [$Label] ===" -ForegroundColor Cyan
    & $PythonExe @CommandArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Audit step '$Label' failed with exit code $LASTEXITCODE"
    }
}

try {
    Invoke-AuditStep -Label "1/4 Secret Scan (tracked)" -CommandArgs @("scripts/secret_scan.py", "--tracked", "--allow-known")
    Invoke-AuditStep -Label "2/4 Public Claims Check (strict)" -CommandArgs @("scripts/claims_check.py", "--strict")
    Invoke-AuditStep -Label "3/4 Audit New Suite (tests/audit_new)" -CommandArgs @("-m", "pytest", "tests/audit_new/", "-v", "-p", "no:hypothesis", "--timeout=300")
    Invoke-AuditStep -Label "4/4 ARTEX Adversarial & Post-Quantum Security Suites" -CommandArgs @(
        "-m", "pytest",
        "tests/test_artex_adversarial_vectors.py",
        ".agents/skills/conway-cognitive-skill/tests/test_injection_containment.py",
        "tests/test_pq_remote_signer_transport.py",
        "tests/test_hybrid_pq_multisig.py",
        "tests/test_hybrid_pq_db_rotation.py",
        "tests/test_pq_db_rotation_cli.py",
        "tests/test_passport_auth.py",
        "tests/test_cartorio_pq_anchor.py",
        "tests/test_remote_signer_auth.py",
        "tests/test_signer_server_policy.py",
        "tests/test_secret_remediation_guards.py",
        "-q", "-p", "no:hypothesis", "--timeout=300"
    )

    if ($Full) {
        Invoke-AuditStep -Label "5/5 Full Repository Suite" -CommandArgs @("-m", "pytest", "tests/", "-p", "no:hypothesis")
    }

    Write-Host "`n[OK] All Conway-01 security, ARTEX & PQ audit checks passed." -ForegroundColor Green
}
finally {
    Pop-Location
}
