# setup_signer_acl.ps1 — Passo 3: Option B ACL hardening para C:\conway-secrets
# REQUER: PowerShell como Administrador
# Uso: powershell -ExecutionPolicy Bypass -File scripts\setup_signer_acl.ps1

$ErrorActionPreference = "Stop"
$SECRETS_DIR = "C:\conway-secrets"

Write-Host "`n=== PASSO 3: Isolamento de Chave (Option B) ===" -ForegroundColor Cyan

# --- 1. Criar conta de serviço conway-signer (sem senha, conta local) ---
Write-Host "`n[1] Criando conta de servico conway-signer..." -ForegroundColor Yellow
try {
    $existing = Get-LocalUser -Name "conway-signer" -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "    Conta ja existe: $($existing.Name) (SID vai ser re-usado)" -ForegroundColor Green
    } else {
        New-LocalUser -Name "conway-signer" `
                      -Description "Conway agent signer" `
                      -NoPassword `
                      -AccountNeverExpires `
                      -UserMayNotChangePassword
        Write-Host "    Conta conway-signer criada com sucesso." -ForegroundColor Green
    }
    $signerSid = ([Security.Principal.NTAccount]"conway-signer").Translate([Security.Principal.SecurityIdentifier]).Value
    Write-Host "    SID conway-signer: $signerSid"
} catch {
    Write-Host "ERRO ao criar conta: $_" -ForegroundColor Red
    exit 1
}

# --- 2. Desativar herança e remover grupos amplos ---
Write-Host "`n[2] Removendo heranca e grupos amplos de $SECRETS_DIR..." -ForegroundColor Yellow

# Desativar herança (preserva as ACEs copiadas)
icacls $SECRETS_DIR /inheritance:d | Out-Null

# Remover Utilizadores Autenticados (S-1-5-11)
icacls $SECRETS_DIR /remove "NT AUTHORITY\Utilizadores Autenticados" 2>&1 | Out-Null
# Remover BUILTIN\Utilizadores (S-1-5-32-545)
icacls $SECRETS_DIR /remove "BUILTIN\Utilizadores" 2>&1 | Out-Null
# Também remover variantes em inglês caso existam
icacls $SECRETS_DIR /remove "NT AUTHORITY\Authenticated Users" 2>&1 | Out-Null
icacls $SECRETS_DIR /remove "BUILTIN\Users" 2>&1 | Out-Null

Write-Host "    Grupos amplos removidos." -ForegroundColor Green

# --- 3. Garantir SYSTEM e Administradores com Full Control ---
Write-Host "`n[3] Garantindo SYSTEM e Administradores com FullControl..." -ForegroundColor Yellow
icacls $SECRETS_DIR /grant "NT AUTHORITY\SYSTEM:(OI)(CI)F" | Out-Null
icacls $SECRETS_DIR /grant "BUILTIN\Administradores:(OI)(CI)F" | Out-Null
Write-Host "    SYSTEM e Administradores configurados." -ForegroundColor Green

# --- 4. Dar acesso READ ONLY para conway-signer nos arquivos de chave ---
Write-Host "`n[4] Concedendo Read para conway-signer nos arquivos de chave..." -ForegroundColor Yellow
$keyFile   = "$SECRETS_DIR\signer.key"
$tokenFile = "$SECRETS_DIR\signer_auth_token"
$pqFile    = "$SECRETS_DIR\signer_pq_transport.json"

foreach ($f in @($keyFile, $tokenFile, $pqFile)) {
    if (Test-Path $f) {
        # Desativar herança no arquivo
        icacls $f /inheritance:d | Out-Null
        icacls $f /remove "NT AUTHORITY\Utilizadores Autenticados" 2>&1 | Out-Null
        icacls $f /remove "BUILTIN\Utilizadores" 2>&1 | Out-Null
        icacls $f /remove "NT AUTHORITY\Authenticated Users" 2>&1 | Out-Null
        icacls $f /remove "BUILTIN\Users" 2>&1 | Out-Null
        # Garantir SYSTEM e Administradores
        icacls $f /grant "NT AUTHORITY\SYSTEM:(F)" | Out-Null
        icacls $f /grant "BUILTIN\Administradores:(F)" | Out-Null
        # conway-signer: somente leitura
        icacls $f /grant "conway-signer:(R)" | Out-Null
        Write-Host "    ACL aplicada em: $f" -ForegroundColor Green
    } else {
        Write-Host "    AVISO: arquivo nao encontrado: $f" -ForegroundColor Yellow
    }
}

# Copiar apenas o bundle PUBLICO de transporte PQ para .secrets\ (sem segredos; permite que agente nao-admin valide)
$pqPubSrc = "$SECRETS_DIR\signer_pq_transport_pub.json"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$pqPubDst = Join-Path $RepoRoot ".secrets\signer_pq_transport_pub.json"
if (Test-Path $pqPubSrc) {
    Copy-Item -Path $pqPubSrc -Destination $pqPubDst -Force
    Write-Host "    Bundle publico PQ sincronizado para uso nao-admin: $pqPubDst" -ForegroundColor Green
}

# --- 5. Verificação Final ---
Write-Host "`n=== ACL FINAL ===" -ForegroundColor Cyan
Write-Host "`n--- $SECRETS_DIR ---"
icacls $SECRETS_DIR

Write-Host "`n--- $keyFile ---"
if (Test-Path $keyFile) { icacls $keyFile }

Write-Host "`n--- $tokenFile ---"
if (Test-Path $tokenFile) { icacls $tokenFile }

# --- 6. Verificar que o usuario atual NAO consegue mais ler a chave ---
Write-Host "`n=== TESTE DE ACESSO (usuario atual) ===" -ForegroundColor Cyan
$whoami = whoami
Write-Host "Usuario atual: $whoami"

try {
    $null = [System.IO.File]::OpenRead($keyFile)
    Write-Host "FALHA: usuario atual AINDA consegue ler signer.key — ACL insuficiente!" -ForegroundColor Red
    Write-Host "NOTA: Se o usuario atual for Administrador, ele sempre pode ler (bypass). Execute o agente como conta nao-admin." -ForegroundColor Yellow
} catch [System.UnauthorizedAccessException] {
    Write-Host "OK: PermissionError ao tentar ler signer.key — isolamento correto!" -ForegroundColor Green
} catch {
    Write-Host "AVISO: outro erro ao testar leitura: $_" -ForegroundColor Yellow
}

Write-Host "`n=== Passo 3 concluido! ===" -ForegroundColor Green
Write-Host "Agora rode: venv\Scripts\python.exe -m pytest tests\test_signer_key_acl.py -v"
Write-Host "(Os 3 testes vao de xfailed para passed/xpass)"

