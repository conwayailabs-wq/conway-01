# scripts/start_ollama_now.ps1
# ============================================================
# Inicia o Ollama manualmente e verifica llama3.2:1b
# Execute no PowerShell como Administrador:
#   powershell -ExecutionPolicy Bypass -File .\scripts\start_ollama_now.ps1
# ============================================================

$OllamaExe = "C:\Users\jefra\AppData\Local\Programs\Ollama\ollama.exe"
$OllamaUrl = "http://127.0.0.1:11434"

Write-Host "=== [CONWAY] Iniciando Ollama LLM Daemon ===" -ForegroundColor Cyan

# 1. Verificar se já está rodando
$already = $false
try {
    $r = Invoke-WebRequest -Uri "$OllamaUrl/api/tags" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
    if ($r.StatusCode -eq 200) { $already = $true }
} catch {}

if ($already) {
    Write-Host "[OK] Ollama já está rodando em $OllamaUrl" -ForegroundColor Green
} else {
    Write-Host "[->] Iniciando 'ollama serve'..." -ForegroundColor Yellow
    Start-Process -FilePath $OllamaExe -ArgumentList "serve" -WindowStyle Hidden

    # Retry loop — Ollama pode demorar 30-60s no primeiro arranque no Windows
    $maxWait = 60
    $waited  = 0
    $ready   = $false
    Write-Host "[->] Aguardando Ollama ficar pronto (até ${maxWait}s)..." -ForegroundColor Yellow
    while ($waited -lt $maxWait) {
        Start-Sleep -Seconds 5
        $waited += 5
        try {
            $probe = Invoke-WebRequest -Uri "$OllamaUrl/api/tags" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
            if ($probe.StatusCode -eq 200) { $ready = $true; break }
        } catch {}
        Write-Host "   ... ${waited}s aguardados" -ForegroundColor DarkGray
    }
    if (-not $ready) {
        Write-Host "[ERRO] Ollama nao respondeu em ${maxWait}s." -ForegroundColor Red
        Write-Host "       Tente: ollama serve  (num terminal separado)" -ForegroundColor Yellow
        Write-Host "       Depois: ollama pull llama3.2:1b" -ForegroundColor Yellow
        exit 1
    }
    Write-Host "[OK] Ollama respondendo em $OllamaUrl" -ForegroundColor Green
}

# 2. Verificar/pull modelo llama3.2:1b
Write-Host "[->] Verificando modelos disponíveis..." -ForegroundColor Cyan
try {
    $tags  = Invoke-RestMethod -Uri "$OllamaUrl/api/tags" -TimeoutSec 10
    $model = $tags.models | Where-Object { $_.name -like "llama3.2*" }
    if ($model) {
        Write-Host "[OK] Modelo encontrado: $($model.name)" -ForegroundColor Green
    } else {
        Write-Host "[->] llama3.2:1b nao encontrado. Fazendo pull (pode demorar ~5min)..." -ForegroundColor Yellow
        Write-Host "     (deixe o terminal aberto ate concluir)" -ForegroundColor DarkGray
        & $OllamaExe pull llama3.2:1b
    }
} catch {
    Write-Host "[ERRO] Nao foi possivel verificar modelos: $_" -ForegroundColor Red
    exit 1
}

# 3. Teste rápido de inferência
Write-Host "[->] Testando inferencia rapida..." -ForegroundColor Cyan
$body = @{ model = "llama3.2:1b"; prompt = "O que e x402? Responda em 5 palavras."; stream = $false } | ConvertTo-Json
try {
    $resp = Invoke-RestMethod -Uri "$OllamaUrl/api/generate" -Method POST -Body $body -ContentType "application/json" -TimeoutSec 90
    $preview = $resp.response.Substring(0, [Math]::Min(100, $resp.response.Length))
    Write-Host "[OK] LLM respondeu: $preview" -ForegroundColor Green
} catch {
    Write-Host "[AVISO] Inferencia falhou (modelo ainda carregando?): $_" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host " [PRONTO] Ollama em $OllamaUrl" -ForegroundColor Green
Write-Host " Conway agora usa LLM real (llama3.2:1b) no boot!" -ForegroundColor Green
Write-Host " O supervisor SYSTEM mantem o Ollama vivo automaticamente." -ForegroundColor Gray
Write-Host "==================================================" -ForegroundColor Cyan

