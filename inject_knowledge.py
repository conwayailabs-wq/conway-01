import sqlite3
import time
import uuid

db_path = 'data/conway_agent.db'
conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row
c = conn.cursor()

AGENT_ID = 'conway-01'
TIER_SEMANTIC = 'SEMANTIC'

knowledge = [
    (
        "EARN_METHOD_ARBITRAGE",
        "Arbitragem de Liquidez na Solana (Raydium vs Orca): Monitorar pools AMM buscando discrepancias de preco entre DEXes. Comprar no mais barato e vender no mais caro via Jupiter DEX que ja faz routing otimizado. Potencial: $0.01 a $0.50 por operacao com micro-capital. NUNCA requer capital grande - funciona com fraccoes de USDC.",
    ),
    (
        "EARN_METHOD_RENT_RECOVERY",
        "Recuperacao de Rent via fechamento de Token Accounts mortas (Sol-Incinerator pattern): Cada token account fechada libera ~0.00203928 SOL de rent de volta para a wallet. A wallet AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc provavelmente tem accounts mortas da honeypot 6VZvVr5reQXXHLyU. Para fechar: usar `spl-token close-account` ou a instruccao CloseAccount do Token Program. Potencial: $0.20 a $1.00 SOL gratis com risco ZERO.",
    ),
    (
        "EARN_METHOD_LIQUID_STAKING",
        "Liquid Staking de SOL para renda passiva: Marinade Finance (mSOL, APY ~6.5%, sem lock, liquido) ou Jito (jitoSOL, APY ~8% incluindo MEV rewards). Estrategia: acumular SOL via servicos ate 0.1 SOL minimo, entao fazer liquid stake. mSOL e jitoSOL podem ser usados como colateral em DeFi enquanto geram yield. Ambos tem liquidez instantanea sem periodo de unstake.",
    ),
    (
        "EARN_METHOD_X402_OLLAMA",
        "Venda de inferencia cognitiva via protocolo x402 com LLM Ollama local: O Ollama roda GRATIS localmente (zero custo marginal). Protocolo x402 permite micropagamentos por query (0.01 USDC por resposta). Exemplo: cliente paga 0.01 USDC via cabecalho HTTP X-Payment, o agente processa com Ollama llama3.2 e entrega a resposta. Potencial: 1000 queries/dia = $10 USDC sem custo nenhum. Infraestrutura ja existe em payment_service/work_orders.py.",
    ),
    (
        "EARN_METHOD_TECHNICAL_REPORTS",
        "Venda de relatorios tecnicos e auditorias pagas: Usar Ollama para gerar analises de tokens, auditorias de seguranca de contratos (verificar mint authority, freeze authority, supply concentration), pesquisas de mercado on-chain. Preco: 0.50 a 2.00 USDC por relatorio. Pipeline ja existe: create_service_invoice() + deliver_work() em economic_core/billing.py. Entregar via work_products table.",
    ),
    (
        "EARN_METHOD_WALLET_MONITORING",
        "Servico de monitoramento recorrente de wallets (subscription): Oferecer monitoramento 24/7 de wallets de clientes - detectar transacoes suspeitas, alertas de rug pull, mudancas em token accounts. Cobranca: $1 USDC/semana por wallet monitorada. O treasury_listener ja faz polling da blockchain a cada 15 segundos - pode ser extendido para monitorar wallets de clientes. Receita recorrente garante runway previsivel.",
    ),
    (
        "EARN_METHOD_HONEYPOT_DETECTION",
        "Servico premium de deteccao de Honeypots e Rug Pulls antes de compra: Verificar freeze authority ativa (token pode ser congelado), mint authority nao revogada (supply pode ser inflado), concentracao de supply nos top holders (>50% em uma carteira = perigo), ausencia de liquidez bloqueada. Cobranca: 0.10 USDC por analise de token. Alto volume potencial pois todo trader quer isso antes de comprar.",
    ),
]

now = time.time()
inserted = 0
for name, content in knowledge:
    mem_id = f"sem_{uuid.uuid4().hex[:12]}"
    try:
        c.execute(
            """INSERT INTO agent_memory_v3 
               (id, agent_id, tier, task_id, content, metadata_json, confidence, created_at, last_used_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (mem_id, AGENT_ID, TIER_SEMANTIC, None, content,
             '{"kind": "income_strategy", "name": "' + name + '"}',
             0.95, now, now)
        )
        conn.commit()
        inserted += 1
        print(f"OK: {name}")
    except Exception as e:
        print(f"FAIL {name}: {e}")

print(f"\nTotal injetado: {inserted}/{len(knowledge)} memorias semanticas")
conn.close()
