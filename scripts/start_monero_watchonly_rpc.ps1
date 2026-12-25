<#
.SYNOPSIS
  Start monero-wallet-rpc.exe strictly in watch-only loopback mode (127.0.0.1:18084).
.DESCRIPTION
  Reuses the existing binary under C:\Users\jefra\.gemini\antigravity\scratch\monero-node.
  Fails closed if the watch-only wallet file does not exist or RPC credentials are unset.
  Never creates wallets, never accepts spend keys, and never binds to external interfaces.
#>
param(
    [string]$MoneroBinDir = "C:\Users\jefra\.gemini\antigravity\scratch\monero-node\monero-x86_64-w64-mingw32-v0.18.5.4",
    [string]$WalletFile = "C:\Users\jefra\.gemini\antigravity\scratch\monero-node\watchonly\conway_operator_watchonly",
    [string]$DaemonAddress = "127.0.0.1:18081",
    [int]$RpcPort = 18084,
    [switch]$PromptForPassword
)

$ErrorActionPreference = "Stop"
$RpcExe = Join-Path $MoneroBinDir "monero-wallet-rpc.exe"
if (-not (Test-Path -LiteralPath $RpcExe)) {
    throw "monero-wallet-rpc.exe not found at $RpcExe"
}
if (-not (Test-Path -LiteralPath "${WalletFile}.keys")) {
    throw "Watch-only wallet keys file not found: ${WalletFile}.keys. Create it locally with monero-wallet-cli.exe --generate-from-view-key first."
}

$rpcUser = ($env:CONWAY_MONERO_WALLET_RPC_USER | Out-String).Trim()
$rpcPass = ($env:CONWAY_MONERO_WALLET_RPC_PASS | Out-String).Trim()
if (-not $rpcUser -or -not $rpcPass) {
    throw "CONWAY_MONERO_WALLET_RPC_USER and CONWAY_MONERO_WALLET_RPC_PASS must be set in environment (fail-closed)."
}

$rpcArgs = @(
    "--daemon-address", $DaemonAddress,
    "--wallet-file", $WalletFile,
    "--rpc-bind-ip", "127.0.0.1",
    "--rpc-bind-port", "$RpcPort",
    "--rpc-login", "${rpcUser}:${rpcPass}",
    "--non-interactive",
    "--disable-rpc-ban"
)
if ($PromptForPassword) {
    $rpcArgs += "--prompt-for-password"
} else {
    $passFile = "${WalletFile}.pass"
    if (-not (Test-Path -LiteralPath $passFile)) {
        throw "Watch-only password file not found: $passFile. Pass -PromptForPassword or create $passFile manually with restricted NTFS ACLs (never auto-create empty password files)."
    }
    $rpcArgs += @("--password-file", $passFile)
}

Write-Host "Starting watch-only monero-wallet-rpc on 127.0.0.1:$RpcPort (daemon $DaemonAddress)..."
& $RpcExe @rpcArgs

