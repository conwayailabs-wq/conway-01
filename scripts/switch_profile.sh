#!/bin/bash
# Conway Agent Profile Switcher
#
# Troca rapidamente entre profiles de configuração (mock, devnet, mainnet)
# sem erros e com validação automática.
#
# Usage:
#   ./switch_profile.sh mock          # Modo simulação (testes)
#   ./switch_profile.sh devnet        # Devnet Solana (dev)
#   ./switch_profile.sh mainnet_safe  # Mainnet conservador
#   ./switch_profile.sh mainnet_auto  # Mainnet autônomo (⚠️ RISCO)

set -e

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

PROFILE=$1

if [ -z "$PROFILE" ]; then
    echo "❌ Uso: $0 <profile>"
    echo ""
    echo "Profiles disponíveis:"
    echo "  mock             - Simulação completa (testes/CI)"
    echo "  devnet           - Devnet Solana (desenvolvimento)"
    echo "  mainnet_safe     - Mainnet conservador (produção segura)"
    echo "  mainnet_autonomous - Mainnet autônomo (⚠️ RISCO MÁXIMO)"
    exit 1
fi

echo "========================================================================"
echo "  CONWAY AGENT - PROFILE SWITCHER"
echo "========================================================================"
echo "Profile selecionado: $PROFILE"
echo ""

# Gerar .env para o profile
echo "📝 Gerando configuração para profile '$PROFILE'..."
cd "$PROJECT_ROOT"
python config_profiles.py --generate "$PROFILE" --output ".env.generated"

if [ $? -ne 0 ]; then
    echo "❌ Erro ao gerar profile"
    exit 1
fi

# Validar configuração
echo ""
echo "🔍 Validando configuração..."
python config_profiles.py --validate "$PROFILE"

if [ $? -ne 0 ]; then
    echo "❌ Profile inválido - NÃO aplicado"
    exit 1
fi

# Backup do .env atual
if [ -f ".env" ]; then
    echo ""
    echo "💾 Backup do .env atual..."
    TIMESTAMP=$(date +%Y%m%d_%H%M%S)
    cp .env ".env.backup.$TIMESTAMP"
    echo "  → .env.backup.$TIMESTAMP"
fi

# Aplicar novo profile
echo ""
echo "✅ Aplicando profile '$PROFILE'..."
cp .env.generated .env

# Validar config final com config_validator
echo ""
echo "🔍 Validação final com config_validator..."
python << 'EOF'
from config import config
from config_validator import ConfigValidator, Severity

validator = ConfigValidator(config)
issues = validator.validate_all()

blockers = [i for i in issues if i.severity == Severity.BLOCKER]
errors = [i for i in issues if i.severity == Severity.ERROR]

if blockers:
    print(f"❌ {len(blockers)} BLOCKER(S) encontrado(s):")
    for issue in blockers:
        print(f"\n{issue}")
    exit(1)
elif errors:
    print(f"⚠️  {len(errors)} ERROR(S) encontrado(s) (não bloqueadores)")
else:
    print("✅ Configuração válida")
EOF

if [ $? -ne 0 ]; then
    echo ""
    echo "❌ Configuração final inválida"
    echo "Restaurando backup..."
    if [ -f ".env.backup.$TIMESTAMP" ]; then
        cp ".env.backup.$TIMESTAMP" .env
        echo "✅ Backup restaurado"
    fi
    exit 1
fi

# Mostrar resumo
echo ""
echo "========================================================================"
echo "✅ PROFILE APLICADO COM SUCESSO"
echo "========================================================================"
python << 'EOF'
from config import config

print(f"Network: {config.NETWORK}")
print(f"Finance Backend: {config.FINANCE_BACKEND}")
print(f"IS_MAINNET: {config.IS_MAINNET}")
print(f"Simulation Mode: {config.SIMULATION_MODE}")
print(f"Autonomy Enabled: {config.AUTONOMY_ENABLED}")
print(f"Trading Auto Execute: {config.TRADING_AUTO_EXECUTE}")

if config.IS_MAINNET:
    print("")
    print("⚠️  MAINNET ATIVO - Operando com dinheiro real")
    print(f"  Remote Signer: {(config.MAINNET_SIGNER_URL or 'NÃO CONFIGURADO')[:50]}")
    print(f"  Multisig Required: {config.MT_MULTISIG_REQUIRED}")
    print(f"  Per TX Limit: ${config.PER_TX_LIMIT_USD:.2f}")
    print(f"  Daily Limit: ${config.DAILY_LIMIT_USD:.2f}")
EOF

echo ""
echo "🔄 Próximo passo: Reinicie o servidor para aplicar mudanças"
echo "   python main.py"
echo "========================================================================"
