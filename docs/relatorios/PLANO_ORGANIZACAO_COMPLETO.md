# 🎯 PLANO DE ORGANIZAÇÃO COMPLETO - CONWAY AUTONOMOUS AGENT

**Data:** 21 de Setembro de 2026  
**Auditor:** Desenvolvedor Sênior Full-Stack / DevSecOps  
**Objetivo:** Organizar projeto completo (mock/devnet/mainnet) e garantir operação 100% autônoma sem bugs

---

## 📋 RESUMO EXECUTIVO

O projeto **Conway Autonomous Agent** está **estruturalmente maduro** mas precisa de organização operacional. Já executou transações na mainnet com saldo conservador. Este plano organiza todos os ambientes e elimina pontos de falha.

### Status Atual
- ✅ **Arquitetura sólida**: Remote signer, multisig, caps, whitelist
- ✅ **1.800+ testes**: Cobertura hermética excelente
- ⚠️ **Configuração complexa**: 352 variáveis, alto risco de erro
- ⚠️ **Operando na mainnet**: Já executou transações reais
- 🔴 **Bugs identificados**: Precisam correção antes de autonomia total

---

## 🏗️ ESTRUTURA DO PROJETO - MAPEAMENTO COMPLETO

```
conway-autonomous-agent/
│
├── 🔐 CONFIGURAÇÃO (AMBIENTE)
│   ├── .env                    # Atual (NÃO commitar)
│   ├── .env.devnet             # Devnet seguro
│   ├── .env.mainnet_safe       # Mainnet conservador (atual)
│   ├── .env.example            # Template completo (352 vars)
│   ├── config.py               # Config loader (788 linhas)
│   ├── config_profiles.py      # Profiles pré-configurados ⭐ NOVO
│   └── config_validator.py     # Validação ao boot ⭐ NOVO
│
├── 🤖 CORE DO AGENTE
│   ├── agent.py                # Agente principal (867 linhas)
│   ├── agent_core/             # Módulos de autonomia
│   │   ├── autonomy_loop.py    # Loop autônomo principal
│   │   ├── auto_executor.py    # Execução automática de txs
│   │   ├── learner.py          # Sistema de aprendizado
│   │   ├── memory.py           # Memória episódica
│   │   └── survival_engine.py  # Engine de sobrevivência
│   ├── guardrails.py           # Limitadores de gasto
│   └── main.py                 # Entry point FastAPI
│
├── 💰 FINANÇAS & BLOCKCHAIN
│   ├── wallet.py               # Carteira Solana
│   ├── finance/                # Backends financeiros
│   │   ├── mock_ledger.py      # Mock para testes
│   │   ├── solana_adapter.py   # Adapter real Solana
│   │   └── factory.py          # Factory pattern
│   ├── economic_core/          # Trading & forecasting
│   │   ├── trading_engine.py   # Motor de trading
│   │   ├── position_monitor.py # Monitoramento de posições
│   │   └── runway.py           # Previsão de runway
│   └── chain/                  # Interação blockchain
│       ├── broadcast.py        # Broadcast de transações
│       ├── tx_confirm.py       # Confirmação de txs
│       └── rpc_client.py       # Cliente RPC Solana
│
├── 🔒 SEGURANÇA
│   ├── security/
│   │   ├── auth.py             # Autenticação operadores
│   │   ├── mainnet_gate.py     # Gate mainnet fail-closed
│   │   ├── multisig.py         # Multisig N-of-M
│   │   ├── remote_signer.py    # Remote signer (HSM/KMS)
│   │   ├── rate_limit.py       # Rate limiting
│   │   └── network.py          # Validação de rede
│   └── .secrets/               # Diretório de secrets
│       └── .env                # Secrets isolados
│
├── 🗄️ DADOS & PERSISTÊNCIA
│   ├── database.py             # SQLite wrapper
│   ├── data/                   # Diretório de DBs
│   │   ├── conway_agent.db     # DB principal (produção)
│   │   └── *.db                # DBs de teste/fase
│   ├── models.py               # Modelos Pydantic
│   └── agents_store.py         # Registry multi-agente
│
├── 🌐 API & DASHBOARD
│   ├── api/                    # FastAPI routes modularizadas
│   │   ├── routes_status.py    # Status & health
│   │   ├── routes_economy.py   # Economia & trading
│   │   ├── routes_control.py   # Controle operador
│   │   ├── routes_trading.py   # Propostas de trade
│   │   └── routes_transactions.py # Fila de aprovação
│   ├── static/                 # Dashboard HTML/JS
│   │   └── index.html          # Dashboard principal
│   └── server_out.log          # Log de output (1.3 MB)
│
├── 🧪 TESTES (153 arquivos)
│   ├── tests/
│   │   ├── conftest.py         # Fixtures pytest
│   │   ├── test_autonomy_guardrails.py
│   │   ├── test_automaton_mainnet_mode.py
│   │   ├── test_survival_devnet.py
│   │   └── ... 150+ arquivos
│   └── pytest.ini              # Config pytest
│
├── 🛠️ SCRIPTS UTILITÁRIOS
│   ├── scripts/
│   │   ├── mainnet_preflight.py   # Checklist mainnet
│   │   ├── mainnet_smoke_test.py  # Smoke test mainnet
│   │   ├── public_gateway.py      # Gateway público
│   │   └── backup_db.sh           # Backup DB ⭐ NOVO
│   └── dev_watch.py               # Watch mode dev
│
├── 📚 SKILLS & TOOLS
│   ├── skills/                 # Habilidades aprendidas
│   │   ├── memecoins/          # Análise memecoins
│   │   ├── community/          # Community builder
│   │   └── radar/              # Radar de oportunidades
│   └── tools.py                # Registry de tools
│
├── 📊 MONITORING & AUDITORIA
│   ├── audit/                  # Auditoria
│   │   ├── hash_chain.py       # Hash chain de learnings
│   │   └── verify.py           # Verificador de audit trail
│   ├── metering/               # Metering de recursos
│   │   ├── resource_meter.py   # Medidor de recursos
│   │   └── rpc_counter.py      # Contador de RPCs
│   └── logs/                   # Logs estruturados
│
└── 📖 DOCUMENTAÇÃO
    ├── README.md               # Readme principal
    ├── SECURITY.md             # Políticas de segurança
    ├── AUDITORIA_SENIOR_2026.md # Esta auditoria
    └── docs/                   # Docs estruturados (criar)
```

---

## 🎯 PLANO DE AÇÃO - ORGANIZAÇÃO COMPLETA

### FASE 1: ORGANIZAÇÃO DE CONFIGURAÇÃO (PRIORIDADE MÁXIMA)

#### 1.1 Criar Sistema de Profiles
```python
# config_profiles.py (NOVO)
"""
Profiles pré-configurados para diferentes ambientes.
Elimina erro humano em configuração manual.
"""

PROFILES = {
    "mock": {
        "NETWORK": "solana-devnet",
        "FINANCE_BACKEND": "mock_ledger",
        "SIMULATION_MODE": True,
        "AUTONOMY_ENABLED": False,
        "ALLOW_ONCHAIN_BROADCAST": False,
        # ... 15 vars essenciais
    },
    
    "devnet": {
        "NETWORK": "solana-devnet",
        "FINANCE_BACKEND": "solana_adapter",
        "SIMULATION_MODE": False,
        "AUTONOMY_ENABLED": True,
        "DEVNET_AUTONOMOUS_EXECUTION": True,
        "ALLOW_ONCHAIN_BROADCAST": True,
        "TRADING_ENGINE_ENABLED": True,
        "TRADING_AUTO_EXECUTE": False,
        # ... 30 vars devnet
    },
    
    "mainnet_safe": {
        "NETWORK": "solana-mainnet",
        "FINANCE_BACKEND": "solana_adapter",
        "SIMULATION_MODE": False,
        "MAINNET_EXPLICITLY_APPROVED": True,
        "MAINNET_AUTOMATON_MODE": False,  # Humano no loop
        "REQUIRE_HUMAN_APPROVAL": True,
        "AUTONOMY_ENABLED": True,
        "ALLOW_ONCHAIN_BROADCAST": True,
        "TRADING_ENGINE_ENABLED": True,
        "TRADING_AUTO_EXECUTE": False,  # Manual em mainnet safe
        "PER_TX_LIMIT_USD": 5.0,
        "HOURLY_LIMIT_USD": 10.0,
        "DAILY_LIMIT_USD": 20.0,
        # ... 50+ vars mainnet conservador
    },
    
    "mainnet_autonomous": {
        "NETWORK": "solana-mainnet",
        "FINANCE_BACKEND": "solana_adapter",
        "MAINNET_EXPLICITLY_APPROVED": True,
        "MAINNET_AUTOMATON_MODE": True,  # ⚠️ TOTALMENTE AUTÔNOMO
        "REQUIRE_HUMAN_APPROVAL": False,
        "AUTONOMY_ENABLED": True,
        "DEVNET_AUTONOMOUS_EXECUTION": True,  # Permitido em automaton mode
        "ALLOW_ONCHAIN_BROADCAST": True,
        "TRADING_ENGINE_ENABLED": True,
        "TRADING_AUTO_EXECUTE": True,  # ⚠️ AUTO-EXECUTE ATIVO
        "PROFIT_REMIT_AUTONOMOUS": True,  # ⚠️ Repasse automático
        "GAS_REFILL_ENABLED": True,
        "GAS_REFILL_ALLOW_REAL_SWAP": True,
        "PER_TX_LIMIT_USD": 5.0,
        "HOURLY_LIMIT_USD": 20.0,
        "DAILY_LIMIT_USD": 50.0,
        # SURVIVAL CONTRACT ATIVO
        "RENTAL_ENFORCE": True,
        "RENTAL_DAILY_USDC": 0.50,
        "RENTAL_GRACE_DAYS": 3,
        "CREATOR_GOAL_USDC": 5000.0,
        "CREATOR_GOAL_DAYS": 30,
        # ... 70+ vars mainnet autônomo
    }
}

def apply_profile(profile_name: str) -> dict:
    """Aplica profile e retorna config completo."""
    if profile_name not in PROFILES:
        raise ValueError(f"Profile '{profile_name}' não existe")
    return PROFILES[profile_name]

def generate_env_file(profile_name: str, output_path: str):
    """Gera arquivo .env a partir de um profile."""
    profile = apply_profile(profile_name)
    with open(output_path, 'w') as f:
        f.write(f"# {profile_name.upper()} Profile\n")
        f.write(f"# Generated: {datetime.now()}\n\n")
        for key, value in profile.items():
            if isinstance(value, bool):
                value = "true" if value else "false"
            f.write(f"{key}={value}\n")
```

#### 1.2 Criar Validador de Configuração Robusto
```python
# config_validator.py (EXPANDIR O EXISTENTE)
"""
Valida configuração ao boot. Fail-fast em erros críticos.
"""

class ConfigValidator:
    def __init__(self, config):
        self.config = config
        self.errors = []
        self.warnings = []
    
    def validate_all(self):
        """Executa todas as validações."""
        self.validate_network_consistency()
        self.validate_mainnet_gates()
        self.validate_remote_signer()
        self.validate_multisig()
        self.validate_spend_caps()
        self.validate_autonomous_mode()
        self.validate_rental_contract()
        
    def validate_network_consistency(self):
        """Valida consistência network/rpc/backend."""
        if self.config.IS_MAINNET:
            if "devnet" in self.config.SOLANA_RPC_URL.lower():
                self.errors.append("MAINNET flag with DEVNET RPC URL")
            if self.config.FINANCE_BACKEND == "mock_ledger":
                self.errors.append("MAINNET with mock_ledger backend")
                
    def validate_mainnet_gates(self):
        """Valida gates de segurança mainnet."""
        if self.config.IS_MAINNET:
            if not self.config.MAINNET_EXPLICITLY_APPROVED:
                self.errors.append("MAINNET_EXPLICITLY_APPROVED=false blocks mainnet")
            if not self.config.MAINNET_SIGNER_URL:
                self.errors.append("MAINNET_SIGNER_URL required for mainnet")
            if not self.config.MAINNET_SIGNER_TOKEN:
                self.warnings.append("MAINNET_SIGNER_TOKEN empty (signer may reject)")
                
    def validate_spend_caps(self):
        """Valida caps de gasto."""
        if self.config.PER_TX_LIMIT_USD <= 0:
            self.errors.append("PER_TX_LIMIT_USD must be > 0")
        if self.config.HOURLY_LIMIT_USD < self.config.PER_TX_LIMIT_USD:
            self.errors.append("HOURLY_LIMIT_USD < PER_TX_LIMIT_USD (impossível gastar)")
        if self.config.DAILY_LIMIT_USD < self.config.HOURLY_LIMIT_USD:
            self.errors.append("DAILY_LIMIT_USD < HOURLY_LIMIT_USD")
            
    # ... 20+ validações adicionais
    
    def report(self):
        """Retorna relatório de validação."""
        if self.errors:
            return {
                "valid": False,
                "errors": self.errors,
                "warnings": self.warnings
            }
        return {
            "valid": True,
            "warnings": self.warnings
        }

def validate_config_or_exit(config):
    """Valida config e faz exit se inválido."""
    validator = ConfigValidator(config)
    validator.validate_all()
    report = validator.report()
    
    if not report["valid"]:
        print("❌ CONFIGURATION VALIDATION FAILED\n")
        for error in report["errors"]:
            print(f"  • {error}")
        sys.exit(1)
        
    if report["warnings"]:
        print("⚠️  Configuration warnings:")
        for warning in report["warnings"]:
            print(f"  • {warning}")
```

---

### FASE 2: CORREÇÃO DE BUGS IDENTIFICADOS

#### 2.1 Bug: Lock Contention SQLite
**Status:** Já mitigado com `_SelfClosingConnection` (database.py:66-86)  
**Ação:** ✅ Monitorar logs, adicionar health check

```python
# api/routes_status.py (ADICIONAR)
@router.get("/api/health/db")
def health_check_database():
    """Health check do banco de dados."""
    try:
        with get_db() as conn:
            conn.execute("SELECT 1")
        return {"status": "healthy", "backend": "sqlite"}
    except sqlite3.OperationalError as e:
        log_audit("DB_HEALTH_FAIL", "ERROR", str(e))
        return {"status": "unhealthy", "error": str(e)}, 503
```

#### 2.2 Bug: Mainnet/Devnet Mint Mismatch
**Status:** Corrigido em config.py:144-162 com `IS_MAINNET` property  
**Ação:** ✅ Validar que todos módulos usam `config.USDC_MINT`

```bash
# Verificar uso correto do mint
grep -r "DEVNET_USDC_MINT" --include="*.py" | grep -v "config.py"
# Resultado deve estar vazio (exceto config.py)
```

#### 2.3 Bug: Trailing Sells Desabilitados
**Status:** Corrigido em config.py:231-239  
**Ação:** Testar habilitação em devnet primeiro

```python
# .env.devnet (ADICIONAR)
TRAILING_SELL_ENABLED=true
TRAILING_SELL_MIN_GAIN_PCT=20.0
TRAILING_SELL_PARTIAL_THRESHOLD_PCT=50.0
TRAILING_SELL_PARTIAL_FRACTION=0.5
```

#### 2.4 Bug: Sell Retry Storm
**Status:** Corrigido em config.py:206 `SELL_RETRY_BACKOFF_SECONDS=3600`  
**Ação:** ✅ Monitorar audit_logs para `SELL_PROPOSAL_STAGED`

---

### FASE 3: ORGANIZAÇÃO DE AMBIENTES

#### 3.1 Script de Troca de Ambiente
```python
# scripts/switch_env.py (NOVO)
"""
Switch entre ambientes de forma segura.
"""

import sys
import shutil
from pathlib import Path

PROFILES = ["mock", "devnet", "mainnet_safe", "mainnet_autonomous"]

def switch_environment(target_profile: str):
    """Troca para o ambiente target."""
    if target_profile not in PROFILES:
        print(f"❌ Profile inválido. Opções: {PROFILES}")
        sys.exit(1)
        
    project_root = Path(__file__).parent.parent
    env_file = project_root / ".env"
    backup_file = project_root / f".env.backup.{int(time.time())}"
    target_file = project_root / f".env.{target_profile}"
    
    # Backup do .env atual
    if env_file.exists():
        shutil.copy(env_file, backup_file)
        print(f"✅ Backup: {backup_file.name}")
    
    # Gerar novo .env do profile
    from config_profiles import generate_env_file
    generate_env_file(target_profile, str(env_file))
    print(f"✅ Ambiente trocado para: {target_profile}")
    print(f"⚠️  REINICIE o servidor: python main.py")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python scripts/switch_env.py [mock|devnet|mainnet_safe|mainnet_autonomous]")
        sys.exit(1)
    switch_environment(sys.argv[1])
```

#### 3.2 Arquivo de Secrets Separado
```bash
# .secrets/.env (ATUAL - MANTER)
# Secrets isolados, nunca commitados

# Remote Signer (OBRIGATÓRIO para mainnet)
MAINNET_SIGNER_URL=https://signer.example.com/sign
MAINNET_SIGNER_PUBKEY=<base58_pubkey>
MAINNET_SIGNER_TOKEN=<bearer_token_aqui>

# Operadores Multisig
MT_OPERATOR_PUBKEYS=<pubkey1_base64>,<pubkey2_base64>
OPERATOR_TOKEN=<token_operador>

# Wallet do criador (destino de profit remit)
CREATOR_PAYOUT_WALLET=<solana_address_base58>
TREASURY_OWNER_WALLET=<solana_address_base58>

# LLM Provider (se usando OpenAI)
OPENAI_API_KEY=sk-...
```

---

### FASE 4: PREPARAÇÃO MAINNET AUTÔNOMO

#### 4.1 Checklist Pre-Flight Expandido
```python
# scripts/mainnet_preflight.py (EXPANDIR)
"""
Checklist completo antes de ativar mainnet autônomo.
"""

class MainnetPreflightChecker:
    def __init__(self):
        self.checks = []
        
    def run_all_checks(self):
        """Executa todos os checks."""
        self.check_config_validation()
        self.check_remote_signer()
        self.check_multisig_setup()
        self.check_spend_caps()
        self.check_whitelist()
        self.check_creator_wallet()
        self.check_gas_reserve()
        self.check_rental_contract()
        self.check_database_health()
        self.check_rpc_connectivity()
        self.check_tests_passing()
        
    def check_remote_signer(self):
        """Verifica conectividade com remote signer."""
        try:
            response = requests.get(
                f"{config.MAINNET_SIGNER_URL}/health",
                headers={"Authorization": f"Bearer {config.MAINNET_SIGNER_TOKEN}"},
                timeout=5
            )
            if response.status_code == 200:
                self.checks.append(("Remote Signer", "✅ PASS", ""))
            else:
                self.checks.append(("Remote Signer", "❌ FAIL", f"HTTP {response.status_code}"))
        except Exception as e:
            self.checks.append(("Remote Signer", "❌ FAIL", str(e)))
            
    def check_whitelist(self):
        """Verifica whitelist populada."""
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM whitelisted_addresses")
            count = cursor.fetchone()[0]
            if count > 0:
                self.checks.append(("Whitelist", "✅ PASS", f"{count} addresses"))
            else:
                self.checks.append(("Whitelist", "❌ FAIL", "Empty whitelist blocks all transfers"))
                
    # ... 15+ checks adicionais
    
    def print_report(self):
        """Imprime relatório."""
        print("\n" + "="*60)
        print("MAINNET PREFLIGHT CHECKLIST")
        print("="*60)
        for check_name, status, detail in self.checks:
            print(f"{status} {check_name:30} {detail}")
        print("="*60)
        
        failures = [c for c in self.checks if "FAIL" in c[1]]
        if failures:
            print(f"\n❌ {len(failures)} checks FAILED. MAINNET BLOCKED.")
            sys.exit(1)
        else:
            print("\n✅ All checks PASSED. Mainnet ready.")
```

#### 4.2 Smoke Test Mainnet
```python
# scripts/mainnet_smoke_test.py (JÁ EXISTE - VERIFICAR)
"""
Smoke test em mainnet com valores mínimos.
Testa toda a pipeline sem gastar funds significativos.
"""

def smoke_test_mainnet():
    """Executa smoke test em mainnet."""
    tests = []
    
    # 1. Teste de leitura de balanço (0 custo)
    tests.append(test_balance_read())
    
    # 2. Teste de assinatura (sem broadcast)
    tests.append(test_signing())
    
    # 3. Teste de broadcast mínimo (0.000005 SOL de gas)
    tests.append(test_minimal_broadcast())
    
    # 4. Teste de survival engine
    tests.append(test_survival_calculation())
    
    # 5. Teste de guardrails
    tests.append(test_spend_caps())
    
    print_smoke_report(tests)
    return all(t["passed"] for t in tests)
```

---

### FASE 5: MONITORAMENTO & ALERTING

#### 5.1 Integração Prometheus
```python
# monitoring/prometheus.py (NOVO)
"""
Métricas Prometheus para observabilidade.
"""

from prometheus_client import Counter, Gauge, Histogram, start_http_server

# Métricas core
tx_counter = Counter(
    'conway_transactions_total',
    'Total transactions',
    ['status', 'type', 'network']
)

wallet_balance_usdc = Gauge(
    'conway_wallet_balance_usdc',
    'Current USDC balance'
)

wallet_balance_sol = Gauge(
    'conway_wallet_balance_sol',
    'Current SOL balance'
)

tx_latency = Histogram(
    'conway_tx_latency_seconds',
    'Transaction confirmation latency'
)

autonomous_executions = Counter(
    'conway_autonomous_executions_total',
    'Autonomous executions',
    ['type', 'result']
)

spend_cap_rejections = Counter(
    'conway_spend_cap_rejections_total',
    'Transactions rejected by spend caps',
    ['reason']
)

# Start Prometheus exporter
def init_prometheus(port=9090):
    """Inicia servidor Prometheus."""
    start_http_server(port)
    log_audit("PROMETHEUS_STARTED", "INFO", f"Metrics on :{ port}/metrics")
```

#### 5.2 Alerting Crítico
```python
# alerting.py (EXPANDIR STUB EXISTENTE)
"""
Alerting crítico para PagerDuty/Slack.
"""

def send_critical_alert(title: str, details: Dict[str, Any]):
    """Envia alerta crítico."""
    
    # PagerDuty
    if config.PAGERDUTY_INTEGRATION_KEY:
        payload = {
            "routing_key": config.PAGERDUTY_INTEGRATION_KEY,
            "event_action": "trigger",
            "payload": {
                "summary": title,
                "severity": "critical",
                "source": "conway-agent-mainnet",
                "custom_details": details
            }
        }
        try:
            requests.post(
                "https://events.pagerduty.com/v2/enqueue",
                json=payload,
                timeout=5
            )
        except Exception as e:
            log_audit("PAGERDUTY_ALERT_FAILED", "ERROR", str(e))
    
    # Slack Webhook
    if config.SLACK_CRITICAL_WEBHOOK:
        slack_msg = {
            "text": f"🚨 CRITICAL: {title}",
            "blocks": [
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"*{title}*"}
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": f"*{k}:*\n{v}"}
                        for k, v in details.items()
                    ]
                }
            ]
        }
        try:
            requests.post(config.SLACK_CRITICAL_WEBHOOK, json=slack_msg, timeout=5)
        except Exception as e:
            log_audit("SLACK_ALERT_FAILED", "ERROR", str(e))

# Cenários de alerta
def alert_spend_cap_hit():
    send_critical_alert(
        "Spend Cap Hit",
        {"daily_spent": guardrails.get_daily_spent(), "cap": config.DAILY_LIMIT_USD}
    )

def alert_wallet_near_empty():
    send_critical_alert(
        "Wallet Near Empty",
        {"balance_usdc": agent_wallet.get_usdc_balance(), "threshold": 1.0}
    )

def alert_rental_unpaid():
    send_critical_alert(
        "Rental Unpaid - Agent Will Die",
        {"days_overdue": calculate_overdue_days()}
    )
```

---

### FASE 6: BACKUP & DISASTER RECOVERY

#### 6.1 Backup Automático
```bash
#!/bin/bash
# scripts/backup_db.sh (NOVO)

DB_FILE="data/conway_agent.db"
BACKUP_DIR="backups/$(date +%Y-%m-%d)"
RETENTION_DAYS=30

# Criar diretório de backup
mkdir -p "$BACKUP_DIR"

# Backup SQLite (método seguro)
sqlite3 "$DB_FILE" ".backup '$BACKUP_DIR/conway_$(date +%H%M%S).db'"

# Compactar backup
gzip "$BACKUP_DIR"/conway_*.db

# Limpar backups antigos
find backups/ -name "*.gz" -mtime +$RETENTION_DAYS -delete

echo "✅ Backup concluído: $BACKUP_DIR"
```

#### 6.2 Script de Restore
```bash
#!/bin/bash
# scripts/restore_db.sh (NOVO)

if [ -z "$1" ]; then
    echo "Uso: ./restore_db.sh <arquivo_backup.db.gz>"
    exit 1
fi

BACKUP_FILE="$1"
DB_FILE="data/conway_agent.db"
BACKUP_CURRENT="data/conway_agent.db.before_restore.$(date +%s)"

# Backup do DB atual antes de restore
cp "$DB_FILE" "$BACKUP_CURRENT"
echo "✅ Backup atual salvo: $BACKUP_CURRENT"

# Descompactar e restaurar
gunzip -c "$BACKUP_FILE" > "$DB_FILE"
echo "✅ Database restaurado de: $BACKUP_FILE"
```

---

### FASE 7: DOCUMENTAÇÃO & RUNBOOKS

#### 7.1 Runbook de Incident Response
```markdown
# RUNBOOK: Incident Response

## Incident: Wallet Zerou / Agent Sem Fundos

### Sintomas
- Agent status = "CRITICAL" ou "DEAD"
- Dashboard mostra balance 0
- Logs: "SURVIVAL_CRITICAL"

### Resposta Imediata
1. **PAUSE o agent:**
   ```bash
   curl -X POST http://127.0.0.1:8000/api/control/pause \
     -H "X-Operator-Token: $OPERATOR_TOKEN"
   ```

2. **Verificar balanço on-chain real:**
   ```bash
   python scripts/check_real_wallet.py
   ```

3. **Se wallet zerou:**
   - Transferir fundos emergenciais (USDC + 0.05 SOL gas)
   - Verificar audit_logs para última transação
   - Verificar se rental foi pago

4. **RESUME agent:**
   ```bash
   curl -X POST http://127.0.0.1:8000/api/control/resume \
     -H "X-Operator-Token: $OPERATOR_TOKEN"
   ```

---

## Incident: Loop de Propostas / Spam

### Sintomas
- 100+ proposals em 1 hora
- Mesmo mint proposto repetidamente
- audit_logs cheio de "PROPOSAL_STAGED"

### Resposta Imediata
1. **PAUSE autonomy loop:**
   ```bash
   curl -X POST http://127.0.0.1:8000/api/control/pause
   ```

2. **Clear proposals pendentes:**
   ```bash
   python scripts/clear_proposals.py
   ```

3. **Verificar TRADING_MINT_COOLDOWN_SECONDS:**
   - Deve ser >= 3600 (1 hora)

4. **Verificar TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS:**
   - Deve ser >= 1800 (30 min)

---

## Incident: Remote Signer Down

### Sintomas
- Transações não executam
- Logs: "SIGNER_UNREACHABLE"
- Timeouts HTTP 5xx

### Resposta Imediata
1. **NÃO PARAR o agent** (ele pode propor, só não executa)

2. **Verificar conectividade:**
   ```bash
   curl -H "Authorization: Bearer $TOKEN" \
     https://signer.example.com/health
   ```

3. **Se signer está down:**
   - Escalar para equipe de infra
   - Transações ficam em PENDING_APPROVAL
   - Não há perda de fundos

4. **Quando signer volta:**
   - Transações pendentes serão processadas
   - Nenhuma ação adicional necessária
```

---

## 📊 ORDEM DE EXECUÇÃO RECOMENDADA

### Sprint 1: Organização Base (3-5 dias)
1. ✅ Criar `config_profiles.py` com 4 profiles
2. ✅ Expandir `config_validator.py` com 30+ checks
3. ✅ Criar `scripts/switch_env.py`
4. ✅ Testar troca entre ambientes
5. ✅ Validar que .env.mainnet_safe está correto

### Sprint 2: Bugs & Testes (2-3 dias)
1. ✅ Adicionar health check DB em `/api/health/db`
2. ✅ Verificar correção de todos bugs listados
3. ✅ Rodar `pytest tests/ -q` (deve passar 100%)
4. ✅ Expandir `scripts/mainnet_preflight.py`
5. ✅ Executar smoke test em devnet primeiro

### Sprint 3: Monitoramento (2-3 dias)
1. ✅ Implementar `monitoring/prometheus.py`
2. ✅ Expandir `alerting.py` com PagerDuty/Slack
3. ✅ Criar dashboards Grafana (opcional)
4. ✅ Testar alertas críticos

### Sprint 4: Backup & Docs (2 dias)
1. ✅ Criar `scripts/backup_db.sh` + cron job
2. ✅ Criar `scripts/restore_db.sh` e testar
3. ✅ Escrever runbooks em `docs/runbooks/`
4. ✅ Documentar processo de deploy mainnet

### Sprint 5: Mainnet Autônomo (APÓS TUDO) (1-2 dias)
1. ✅ Executar `mainnet_preflight.py` (deve passar 100%)
2. ✅ Dry-run 24h com `SIMULATION_MODE=true` em mainnet
3. ✅ Switch para `mainnet_autonomous` profile
4. ⚠️ Monitoramento 24/7 primeira semana
5. ✅ Post-mortem semanal

---

## ✅ CHECKLIST FINAL - MAINNET AUTÔNOMO 100%

### Pré-Requisitos (OBRIGATÓRIO)
- [ ] Remote signer rodando e testado
- [ ] 2+ operadores configurados em multisig
- [ ] Whitelist populada (incluindo CREATOR_PAYOUT_WALLET)
- [ ] Secrets em `.secrets/.env` (não em .env raiz)
- [ ] Wallet mainnet com saldo inicial (sugestão: $100 USDC + 0.1 SOL)
- [ ] CREATOR_PAYOUT_WALLET configurado e testado
- [ ] Todos 1.800+ testes passando

### Configuração (OBRIGATÓRIO)
- [ ] Profile `mainnet_autonomous` revisado
- [ ] `config_validator.py` passa sem erros
- [ ] `mainnet_preflight.py` passa 100%
- [ ] Caps configurados: PER_TX ≤ HOURLY ≤ DAILY
- [ ] RENTAL_ENFORCE=true e valores corretos
- [ ] CREATOR_GOAL_USDC=5000, CREATOR_GOAL_DAYS=30

### Monitoramento (OBRIGATÓRIO)
- [ ] Prometheus rodando em :9090
- [ ] Grafana dashboards configurados (opcional)
- [ ] PagerDuty integration key configurado
- [ ] Slack critical webhook configurado
- [ ] Alertas testados manualmente

### Backup & Recovery (OBRIGATÓRIO)
- [ ] Backup automático agendado (cron diário)
- [ ] Restore testado uma vez
- [ ] Runbooks escritos e revisados

### Go-Live
- [ ] Dry-run 24h em mainnet com SIMULATION_MODE=true
- [ ] Smoke test executado com sucesso
- [ ] Equipe de plantão 24/7 primeira semana
- [ ] Processo de escalação definido

---

## 🎯 RESULTADO ESPERADO

Após executar este plano:

✅ **Organização Perfeita:**
- 4 profiles pré-configurados (mock/devnet/mainnet_safe/mainnet_autonomous)
- Troca de ambiente com 1 comando
- Validação automática ao boot
- Zero chance de erro humano em configuração

✅ **Operação 100% Autônoma:**
- Agent roda sem intervenção humana
- Survival contract ativo (paga $0.50/dia ou morre)
- Trading autônomo dentro de caps
- Gas refill automático
- Profit remit automático ao criador

✅ **Observabilidade Enterprise:**
- Métricas Prometheus em tempo real
- Alertas críticos no PagerDuty/Slack
- Health checks automatizados
- Audit trail completo

✅ **Disaster Recovery:**
- Backup automático diário
- Restore testado e documentado
- Runbooks para todos cenários críticos
- SLA mensurável

---

**FIM DO PLANO DE ORGANIZAÇÃO**

Este documento deve ser a **única fonte de verdade** para organizar o projeto.  
Siga a ordem de execução e valide cada sprint antes de avançar.

**Status:** PRONTO PARA EXECUÇÃO  
**Próxima Ação:** Começar Sprint 1 - Criar config_profiles.py
