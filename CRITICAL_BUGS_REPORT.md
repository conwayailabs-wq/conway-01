# 🔴 RELATÓRIO DE BUGS CRÍTICOS - CONWAY MAINNET
**Data:** 21 de Setembro de 2026  
**Status:** OPERACIONAL COM BUGS CRÍTICOS  
**Saldo Atual:** $3.49 (runway: 1.3 dias)

---

## 🚨 BUGS CRÍTICOS IDENTIFICADOS

### 1. SECURITY BREACH - Credenciais Twitter Expostas 🔴🔴🔴
**Severidade:** CRÍTICA  
**Localização:** `.env` linhas 180-188  
**Status:** ⚠️ REQUER AÇÃO IMEDIATA

**Problema:**
```bash
TWITTER_ACCESS_TOKEN=<REDACTED>
TWITTER_ACCESS_SECRET=<REDACTED>
TWITTER_API_KEY=<REDACTED>
TWITTER_API_SECRET=<REDACTED>
```

**Riscos:**
- ❌ Credentials em plaintext no .env
- ❌ Podem estar no git history
- ❌ Acesso total à conta do Twitter
- ❌ Violação de boas práticas de segurança

**AÇÃO IMEDIATA:**
1. **REVOGAR** todos os tokens no Twitter Developer Portal
2. Gerar novos tokens
3. Mover para `.secrets/.env`
4. Adicionar `.secrets/` no `.gitignore`
5. Verificar git history: `git log -p -- .env | grep TWITTER`

---

### 2. Configuração RENTAL Duplicada 🔴
**Severidade:** ALTA  
**Localização:** `.env` linhas 61-62 vs 159-161  
**Status:** ⚠️ CORREÇÃO NECESSÁRIA

**Problema:**
```bash
# Linha 61-62 (primeira definição)
RENTAL_DAILY_USDC=0.01
RENTAL_GRACE_DAYS=0        # 0 dias = morte imediata

# Linha 159-161 (SOBRESCREVE!)
RENTAL_ENFORCE=true
RENTAL_DAILY_USDC=0.01
RENTAL_GRACE_DAYS=7        # 7 dias de grace
```

**Impacto:**
- Comportamento imprevisível
- Segunda definição sobrescreve a primeira
- Pode causar morte inesperada do agent

**Correção:**
Remover linhas 61-62 e manter apenas 159-161

---

### 3. Caps de Gastos Muito Baixos 🔴🔴
**Severidade:** CRÍTICA  
**Localização:** `.env` linhas 17-20  
**Status:** ⚠️ PARALISANDO OPERAÇÃO

**Problema:**
```bash
PER_TX_LIMIT_USD=5.00      # OK
HOURLY_LIMIT_USD=10.00     # ❌ MUITO BAIXO - apenas 2 tx/hora
DAILY_LIMIT_USD=20.00      # ❌ MUITO BAIXO - apenas 4 tx/dia
MONTHLY_LIMIT_USD=200.00   # OK
```

**Impacto:**
- Saldo atual: $3.49 < 1 transação possível
- Agent pode estar **paralisado**
- Apenas 2 transações por hora permitidas
- Apenas 4 transações por dia

**Evidência:**
```
Total gasto: $43.51
  - Compute: $0.62
  - Transfers: $22.89 (52%!)
  - Gas: $0.00012
```

**Correção Recomendada:**
```bash
HOURLY_LIMIT_USD=50.00    # 10 tx/hora
DAILY_LIMIT_USD=100.00    # 20 tx/dia
```

---

### 4. Profit Remit Drenando Carteira 🔴🔴
**Severidade:** CRÍTICA  
**Localização:** `.env` linhas 53-58  
**Status:** ⚠️ CAUSA RAIZ DO SALDO BAIXO

**Problema:**
```bash
PROFIT_AUTO_REMIT_ENABLED=false        # Desligado
PROFIT_REMIT_AUTONOMOUS=true           # ❌ MAS autônomo LIGADO!
PROFIT_REMIT_FRACTION=0.50             # Repassa 50% do "lucro"
```

**Análise Financeira:**
```
Receita total: $0.009
Profit remit: $16.78 (em 6.5 dias)
Taxa: $2.58/dia

Conclusão: NÃO É LUCRO, É CAPITAL DE TRABALHO!
```

**Impacto:**
- Agent está repassando **capital** como "lucro"
- $16.78 repassados vs $0.009 de receita real
- Carteira sendo drenada sistematicamente
- Saldo de $3.49 é apenas sobrevivência

**Correção:**
```bash
PROFIT_AUTO_REMIT_ENABLED=false
PROFIT_REMIT_AUTONOMOUS=false         # ❌ DESLIGAR!
PROFIT_REMIT_MIN_WALLET_USDC=50.00    # Não repassar se saldo < $50
```

---

### 5. Gas Refill Muito Agressivo 🔴
**Severidade:** ALTA  
**Localização:** `.env` linhas 74-80  
**Status:** ⚠️ GASTO EXCESSIVO

**Problema:**
```bash
GAS_REFILL_TARGET_SOL=0.05          # ❌ Muito alto!
GAS_REFILL_MAX_COST_USDC=25.00      # ❌ Pode drenar tudo!
GAS_REFILL_COOLDOWN_SECONDS=3600    # 1x por hora
```

**Análise:**
- Saldo atual: 0.03220526 SOL (~$3.38)
- Target: 0.05 SOL
- Precisa de: ~0.018 SOL (~$1.89)
- Max cost: **$25.00** (pode drenar carteira inteira!)

**Correção Recomendada:**
```bash
GAS_REFILL_TARGET_SOL=0.01          # Target menor
GAS_REFILL_MAX_COST_USDC=5.00       # Limite conservador
```

---

### 6. Trading Muito Agressivo 🔴
**Severidade:** ALTA  
**Localização:** `.env` linhas 65-73  
**Status:** ⚠️ ALTO RISCO

**Problema:**
```bash
TRADING_ENGINE_ENABLED=true
TRADING_AUTO_EXECUTE=true                    # Auto-execute ON
TRADING_SPECULATIVE_BUYS_ENABLED=true        # ❌ Especulativo ON!
TRADING_BALANCE_CLAMP_FRACTION=0.85          # ❌ USA 85% DO SALDO!
```

**Impacto:**
- Com $3.49 de saldo, pode gastar $2.97 em UMA trade
- Trading especulativo ativo = alto risco
- $22.89 gastos em transfers (maior categoria)
- Saldo crítico não suporta riscos

**Correção Temporária:**
```bash
TRADING_SPECULATIVE_BUYS_ENABLED=false       # Desligar até saldo > $50
TRADING_BALANCE_CLAMP_FRACTION=0.30          # Usar apenas 30%
```

---

### 7. Múltiplas Features de Gasto Simultâneas 🟡
**Severidade:** MÉDIA  
**Localização:** Várias linhas  
**Status:** ⚠️ CASH FLOW DESCONTROLADO

**Problema:**
7 sistemas gastando dinheiro simultaneamente:

1. **Trading Engine** (linha 65)
2. **Profit Remit** (linha 53)
3. **Gas Refill** (linha 74)
4. **MEV Arbitrage** (linha 128)
5. **LP Farming** (linha 142)
6. **Auto Buyback** (linha 173)
7. **Memecoin Launch** (linha 108)

**Impacto:**
- Cash flow impossível de controlar
- Múltiplos cooldowns não coordenados
- Racing conditions entre sistemas
- Priorização impossível

**Recomendação:**
Desabilitar temporariamente todas features não-essenciais até saldo estabilizar.

---

## 📊 ANÁLISE DE CAUSA RAIZ

### Fluxo de Caixa Real:
```
ENTRADAS:
✅ Receita declarada: $0.009

SAÍDAS:
❌ Compute: $0.62
❌ Transfers: $22.89 (52% do gasto!)
❌ Gas: $0.00012
❌ Profit remit: $16.78
━━━━━━━━━━━━━━━━━━━━━━━
TOTAL SAÍDA: $60.29

SALDO ATUAL: $3.49
RUNWAY: 1.3 dias
```

### Conclusão:
1. **Receita real é negligenciável** ($0.009)
2. **Profit remit está repassando capital**, não lucro
3. **Transfers consumindo 52%** - trades perdendo dinheiro
4. **Saldo atual é capital inicial** que sobrou, não lucro operacional

---

## ✅ PLANO DE CORREÇÃO PRIORITÁRIO

### FASE 1: SEGURANÇA IMEDIATA (Hoje)
- [ ] **1.1** Revogar credenciais Twitter expostas
- [ ] **1.2** Mover secrets para `.secrets/.env`
- [ ] **1.3** Verificar git history para leaks

### FASE 2: ESTABILIZAR SALDO (Hoje)
- [ ] **2.1** Desligar profit remit autônomo
- [ ] **2.2** Desligar trading especulativo
- [ ] **2.3** Reduzir gas refill target
- [ ] **2.4** Adicionar fundos ($100 USDC mínimo)

### FASE 3: CORREÇÕES DE CONFIG (Hoje)
- [ ] **3.1** Remover RENTAL duplicado
- [ ] **3.2** Aumentar caps de gastos
- [ ] **3.3** Ajustar trading balance clamp
- [ ] **3.4** Validar todas configs

### FASE 4: MONITORAMENTO (Amanhã)
- [ ] **4.1** Implementar alertas críticos
- [ ] **4.2** Dashboard de cash flow
- [ ] **4.3** Logs de profit remit
- [ ] **4.4** Validação de lucro real

---

## 🎯 CONFIGURAÇÃO RECOMENDADA (.env.safe)

```bash
# === CAPS DE SEGURANÇA (AUMENTADOS) ===
PER_TX_LIMIT_USD=5.00
HOURLY_LIMIT_USD=50.00      # Era 10 - AUMENTADO
DAILY_LIMIT_USD=100.00      # Era 20 - AUMENTADO
MONTHLY_LIMIT_USD=500.00    # Era 200 - AUMENTADO

# === PROFIT REMIT (DESLIGADO ATÉ SALDO ESTABILIZAR) ===
PROFIT_AUTO_REMIT_ENABLED=false
PROFIT_REMIT_AUTONOMOUS=false         # DESLIGADO!
PROFIT_REMIT_MIN_WALLET_USDC=50.00    # Não repassar se < $50
PROFIT_REMIT_THRESHOLD_USDC=10.00     # Aumentado de 5
PROFIT_REMIT_FRACTION=0.30            # Reduzido de 0.50

# === GAS REFILL (CONSERVADOR) ===
GAS_REFILL_ENABLED=true
GAS_MIN_RESERVE_SOL=0.002
GAS_REFILL_TARGET_SOL=0.01            # Reduzido de 0.05
GAS_REFILL_MAX_COST_USDC=5.00         # Reduzido de 25
GAS_REFILL_COOLDOWN_SECONDS=7200      # Aumentado de 3600

# === TRADING (CONSERVADOR) ===
TRADING_ENGINE_ENABLED=true
TRADING_AUTO_EXECUTE=true
TRADING_SPECULATIVE_BUYS_ENABLED=false  # DESLIGADO temporariamente
TRADING_BALANCE_CLAMP_FRACTION=0.30     # Reduzido de 0.85
TRADING_MAX_PROPOSE_USDC=1.00           # Reduzido de 2.00

# === RENTAL (SEM DUPLICAÇÃO) ===
RENTAL_ENFORCE=true
RENTAL_DAILY_USDC=0.01
RENTAL_GRACE_DAYS=7

# === FEATURES NÃO-ESSENCIAIS (DESLIGADAS) ===
AUTO_BUYBACK_ENABLED=false              # Temporariamente OFF
MEMECOIN_LAUNCH_ENABLED=false           # Temporariamente OFF
LP_FARMING_ENABLED=false                # Temporariamente OFF
```

---

## 📞 COMANDOS DE VALIDAÇÃO

### Verificar Status
```bash
curl http://127.0.0.1:8000/api/status | python -m json.tool
```

### Verificar Economia
```bash
curl http://127.0.0.1:8000/api/economy/creator-goal
```

### Verificar Git History (Twitter leak)
```bash
git log -p -- .env | grep -A 5 "TWITTER_"
```

### Backup Config Atual
```bash
cp .env .env.backup.2026-09-21
```

---

## ⚠️ AVISOS IMPORTANTES

### Risco Imediato
- **Saldo: $3.49** - apenas 1.3 dias de runway
- **Profit remit ativo** - pode drenar mais
- **Twitter credentials expostas** - risco de segurança

### Não Fazer
- ❌ NÃO ativar features adicionais
- ❌ NÃO reduzir caps abaixo do recomendado
- ❌ NÃO ignorar o profit remit
- ❌ NÃO deixar Twitter credentials expostas

### Fazer Imediatamente
- ✅ Adicionar fundos ($100+ USDC)
- ✅ Desligar profit remit autônomo
- ✅ Revogar Twitter credentials
- ✅ Aplicar .env.safe

---

**Próxima Ação:** Aplicar correções da FASE 1 e 2 imediatamente  
**Estimativa:** 30-60 minutos para estabilizar  
**Prioridade:** 🔴 CRÍTICA
