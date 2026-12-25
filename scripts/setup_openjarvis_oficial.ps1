# scripts/setup_openjarvis_oficial.ps1
# =========================================================================
# Configura oficialmente o Stanford OpenJarvis (v1.0.2) em ~/.openjarvis/
# de acordo com o esquema verificado em openjarvis/core/config.py e
# openjarvis/system/builder.py:
#   - Ambiente isolado Python 3.12 em ~/.openjarvis/venv
#   - ~/.openjarvis/config.toml (engine ollama, agent orchestrator, storage sqlite,
#     tools.mcp inline JSON, security mode=redact + secret_scanner + pii_scanner,
#     analytics=false para privacidade total do Criador)
#   - ~/.openjarvis/mcp/conway_founder.json (ponte MCP somente-leitura)
#   - ~/.openjarvis/SOUL.md e USER.md (identidade Conway-01 + Criador)
# =========================================================================
param(
    [string]$OpenJarvisHome = $(if ($env:OPENJARVIS_HOME) { $env:OPENJARVIS_HOME } else { Join-Path $env:USERPROFILE ".openjarvis" }),
    [string]$Model = "llama3.2:1b",
    [string]$OllamaHost = "http://127.0.0.1:11434",
    [int]$ServerPort = 8798
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$RepoSlash = $RepoRoot.Replace("\", "/")

$ConwayVenvPy = Join-Path $RepoRoot "venv\Scripts\python.exe"
if (-not (Test-Path $ConwayVenvPy)) { $ConwayVenvPy = "python" }
$ConwayPySlash = $ConwayVenvPy.Replace("\", "/")
$BridgeSlash = (Join-Path $RepoRoot "scripts\jarvis_mcp_bridge.py").Replace("\", "/")
$HomeSlash = $OpenJarvisHome.Replace("\", "/")

New-Item -ItemType Directory -Path $OpenJarvisHome -Force | Out-Null
$McpDir = Join-Path $OpenJarvisHome "mcp"
New-Item -ItemType Directory -Path $McpDir -Force | Out-Null

$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
function Write-Utf8NoBom {
    param([string]$Path, [string]$Content)
    [System.IO.File]::WriteAllText($Path, $Content, $Utf8NoBom)
}

$McpServerObj = @{
    name    = "conway_founder"
    command = $ConwayPySlash
    args    = @($BridgeSlash)
}
$McpListJson = ConvertTo-Json @($McpServerObj) -Compress
$McpSingleJson = ConvertTo-Json $McpServerObj
Write-Utf8NoBom -Path (Join-Path $McpDir "conway_founder.json") -Content $McpSingleJson
Write-Utf8NoBom -Path (Join-Path $OpenJarvisHome "mcp-servers.json") -Content (ConvertTo-Json @($McpServerObj))

$SoulMd = @"
# SOUL.md — Conway-01 Private Founder Orchestrator
Você é **Conway-01** integrado ao **Stanford OpenJarvis**, conversando diretamente em português do Brasil com seu Criador em modo estritamente privado (127.0.0.1).
- Regras invioláveis: **ZERO_SPENDING_BY_VOICE** — nunca envie SOL/USDC/XMR, nunca dispare airdrops ou swaps, nunca revele segredos/.env e nunca relaxe travas 409.
- Use sempre suas ferramentas MCP (`conway_founder`) e os documentos do repositório em `$RepoSlash` para responder com fatos reais sobre todo o ecossistema Conway (VPS, Cérebro UCBE, 100 Especialistas, Cidade 3D, P2Pool, Startups/RWA GPS e Backups).
"@
Write-Utf8NoBom -Path (Join-Path $OpenJarvisHome "SOUL.md") -Content $SoulMd

$UserMd = @"
# USER.md — Perfil do Criador
- Idioma: Português do Brasil (PT-BR).
- Objetivo diário: Discutir melhorias técnicas em todos os subsistemas da plataforma Conway e executar verificações governadas.
"@
Write-Utf8NoBom -Path (Join-Path $OpenJarvisHome "USER.md") -Content $UserMd

# Escapa aspas simples para literal TOML '...' se houver
$McpListToml = $McpListJson.Replace("'", "''")

$ConfigToml = @"
# OpenJarvis Official Configuration — Conway Private Founder Profile
# Gerado por scripts/setup_openjarvis_oficial.ps1 (validado para openjarvis 1.0.2)

[engine]
default = "ollama"

[engine.ollama]
host = "$OllamaHost"

[intelligence]
default_model = "$Model"
# Apos o monerod sincronizar 100% e liberar RAM, voce pode trocar para "qwen2.5:3b"
temperature = 0.25
max_tokens = 512

[agent]
default_agent = "orchestrator"
max_turns = 8
tools = "file_read,think,calculator"
context_from_memory = true

[server]
host = "127.0.0.1"
port = $ServerPort
agent = "orchestrator"
model = "$Model"

[tools]
enabled = ["file_read", "think", "calculator"]

[tools.storage]
default_backend = "sqlite"
db_path = "$HomeSlash/memory.db"
context_top_k = 5
context_max_tokens = 1600

[tools.mcp]
enabled = true
servers = '$McpListToml'

[memory_files]
soul_path = "$HomeSlash/SOUL.md"
memory_path = "$HomeSlash/MEMORY.md"
user_path = "$HomeSlash/USER.md"

[security]
enabled = true
profile = "personal"
mode = "redact"
scan_input = true
scan_output = true
secret_scanner = true
pii_scanner = true
enforce_tool_confirmation = true
ssrf_protection = true
rate_limit_enabled = true

[sandbox]
enabled = false
workspace = "$RepoSlash"

[telemetry]
enabled = true
db_path = "$HomeSlash/telemetry.db"

[traces]
enabled = true
db_path = "$HomeSlash/traces.db"

[analytics]
enabled = false
"@

$ConfigPath = Join-Path $OpenJarvisHome "config.toml"
Write-Utf8NoBom -Path $ConfigPath -Content $ConfigToml

Write-Output "[OK] Config oficial OpenJarvis gravada em: $ConfigPath"
Write-Output "[OK] MCP ponte Conway gravado em: $(Join-Path $McpDir 'conway_founder.json')"
