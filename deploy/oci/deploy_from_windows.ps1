<#
.SYNOPSIS
    Phase 4/5 helper: Bootstrap and deploy ConwayAI to an OCI Always Free ARM64 Ubuntu VM from Windows.
.EXAMPLE
    .\deploy\oci\deploy_from_windows.ps1 -OciHost "129.x.x.x" -SshKey "$env:USERPROFILE\.ssh\oci_conway_ed25519"
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$OciHost,

    [Parameter(Mandatory = $true)]
    [string]$SshKey,

    [string]$OciUser = "ubuntu",
    [string]$RepoUrl = "https://github.com/jefersonramos1987/conway-autonomous-agent.git",
    [string]$Branch = "feat/cognitive-reasoning-index"
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $SshKey)) {
    throw "SSH key not found: $SshKey"
}

$sshTarget = "$OciUser@$OciHost"
$sshOpts = @("-i", $SshKey, "-o", "StrictHostKeyChecking=accept-new")

Write-Host "[1/5] Testing SSH connection to $sshTarget ..." -ForegroundColor Cyan
ssh @sshOpts $sshTarget "uname -m && lsb_release -ds"

Write-Host "[2/5] Running setup_oci_arm64.sh on OCI host ..." -ForegroundColor Cyan
$setupScript = Join-Path $PSScriptRoot "setup_oci_arm64.sh"
Get-Content -Raw $setupScript | ssh @sshOpts $sshTarget "sudo bash -s"

Write-Host "[3/5] Syncing repository into /opt/conway-ai ..." -ForegroundColor Cyan
$syncCmd = @"
sudo mkdir -p /opt/conway-ai && sudo chown -R ${OciUser}:${OciUser} /opt/conway-ai
if [ ! -d /opt/conway-ai/.git ]; then
    git clone --branch $Branch $RepoUrl /opt/conway-ai
else
    cd /opt/conway-ai && git fetch origin && git checkout $Branch && git pull --ff-only origin $Branch
fi
"@
ssh @sshOpts $sshTarget $syncCmd

Write-Host "[4/5] Checking deploy/oci/.env.oci on OCI host ..." -ForegroundColor Cyan
$hasEnv = ssh @sshOpts $sshTarget "test -f /opt/conway-ai/deploy/oci/.env.oci && echo YES || echo NO"
if ($hasEnv.Trim() -ne "YES") {
    ssh @sshOpts $sshTarget "cp /opt/conway-ai/deploy/oci/env.oci.example /opt/conway-ai/deploy/oci/.env.oci && chmod 600 /opt/conway-ai/deploy/oci/.env.oci"
    Write-Host "ACTION REQUIRED: Edit /opt/conway-ai/deploy/oci/.env.oci on the OCI server with real secrets, then re-run:" -ForegroundColor Yellow
    Write-Host "  ssh -i `"$SshKey`" $sshTarget `"cd /opt/conway-ai && docker compose -f deploy/oci/docker-compose.oci.yml up -d --build && bash deploy/oci/validate_oci.sh`"" -ForegroundColor Yellow
    exit 0
}

Write-Host "[5/5] Starting OCI Compose stack and running Phase 5 validation ..." -ForegroundColor Cyan
ssh @sshOpts $sshTarget "cd /opt/conway-ai && docker compose -f deploy/oci/docker-compose.oci.yml up -d --build && bash deploy/oci/validate_oci.sh"

