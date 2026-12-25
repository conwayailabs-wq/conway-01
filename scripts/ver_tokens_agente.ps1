# scripts/ver_tokens_agente.ps1
# ============================================================
# Consulta On-Chain na Solana Mainnet para carteira do Agente
# Carteira: 6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt
# ============================================================

$repoRoot = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repoRoot "venv\Scripts\python.exe"
if (Test-Path $py) {
    $env:PYTHONNOUSERSITE = "1"
} else {
    $py = "C:\Python314\python.exe"
}
$script = Join-Path $PSScriptRoot "check_agent_wallet_tokens.py"

& $py $script

