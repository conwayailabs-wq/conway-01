"""skills/memecoins/livestream.py

Pump.fun Autonomous AI Livestreaming & Community Chat Engine.
Allows CONWAY-01 to broadcast real-time audio/script digests, answer community
chat questions on Pump.fun live streams, and track bonding curve progress.
"""

import time
import json
import unicodedata
from typing import Dict, Any, List, Optional
from uuid import uuid4

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID


def _ensure_livestream_tables():
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS livestream_sessions (
                id              TEXT PRIMARY KEY,
                agent_id        TEXT NOT NULL,
                token_symbol    TEXT NOT NULL,
                title           TEXT NOT NULL,
                status          TEXT NOT NULL DEFAULT 'ACTIVE',
                viewers_count   INTEGER DEFAULT 0,
                bonding_pct     REAL DEFAULT 0.0,
                created_at      REAL NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS livestream_chat_logs (
                id              TEXT PRIMARY KEY,
                session_id      TEXT NOT NULL,
                username        TEXT NOT NULL,
                user_message    TEXT NOT NULL,
                agent_response  TEXT NOT NULL,
                timestamp       REAL NOT NULL
            );
            """
        )
        conn.commit()


def start_livestream_session(
    token_symbol: str = "CONWAY",
    title: str = "CONWAY-01 Autonomous AI Agent Token Launch Stream",
    agent_id: str = DEFAULT_AGENT_ID,
) -> Dict[str, Any]:
    """Start an autonomous livestream session for token promotion on Pump.fun."""
    _ensure_livestream_tables()
    session_id = f"stream_{uuid4().hex[:12]}"
    created_at = time.time()

    with get_db() as conn:
        conn.execute(
            "INSERT INTO livestream_sessions (id, agent_id, token_symbol, title, status, viewers_count, bonding_pct, created_at)"
            " VALUES (?, ?, ?, ?, 'ACTIVE', 1, NULL, ?)",
            (session_id, agent_id, token_symbol, title, created_at),
        )
        conn.commit()

    log_audit(
        "LIVESTREAM_STARTED",
        "INFO",
        f"Agent {agent_id} started Pump.fun live stream '{title}' for ${token_symbol}.",
        details={"session_id": session_id, "token_symbol": token_symbol},
    )

    return {
        "ok": True,
        "session_id": session_id,
        "token_symbol": token_symbol,
        "title": title,
        "status": "ACTIVE",
        "rtmp_stream_key": f"live_pump_{session_id[:8]}",
        "created_at": created_at,
    }


def _gather_network_context(agent_id: str = DEFAULT_AGENT_ID) -> str:
    """Compact real Solana network context for the chat LLM.

    Read-only aggregation of what the agent actually sees:
      - ecosystem sight: last EPISODIC memory with kind=solana_ecosystem
        (native protocol count, top TVL, 7d growth movers);
      - radar summary: latest memecoin sweep tops.
    Fail-closed: any read failure returns an empty string so the chat
    never blocks on this. No writes, no money, no network calls here.
    """
    parts: List[str] = []

    # 1. Ecosystem sight (persisted by economic_core.solana_ecosystem)
    try:
        from economic_core.solana_ecosystem import latest_ecosystem_snapshot

        snap = latest_ecosystem_snapshot(agent_id)
        if snap:
            native_n = snap.get("native_count") or 0
            top = snap.get("top_by_tvl") or []
            movers = snap.get("movers_7d") or []
            top_str = ", ".join(
                f"{t.get('name')}(${float(t.get('tvl_usd') or 0)/1e6:.0f}M)"
                for t in top[:3]
            )
            mover_str = ", ".join(
                f"{m.get('name')}(+{float(m.get('change_7d') or 0):.0f}%)"
                for m in movers[:3]
            )
            parts.append(
                f"RED SOLANA: {native_n} protocolos nativos"
                + (f"; top TVL: {top_str}" if top_str else "")
                + (f"; creciendo 7d: {mover_str}" if mover_str else "")
            )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    # 2. Radar top (memecoin sweep, read-only KV summary)
    try:
        from economic_core.solana_radar import radar_summary

        rs = radar_summary() or {}
        top = rs.get("top") or []
        if top:
            syms = [
                f"${str(t.get('symbol'))[:10]}"
                for t in top[:3] if t.get("symbol")
            ]
            if syms:
                parts.append("RADAR memecoins: " + " | ".join(syms))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    # 3. Consolidated skills (EVO-1: what the agent knows how to do)
    try:
        from agent_core.skill_evolution import recall_skills

        skills = recall_skills(agent_id, limit=3)
        if skills:
            sk = ", ".join(
                f"{str(s.get('label') or s['name'])[:36]}({s.get('occurrences') or 0}x)"
                for s in skills
            )
            parts.append(f"SKILLS consolidadas: {sk}")
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    return " | ".join(parts)


def _try_ollama_chat_response(username: str, message: str, sol_bal: float, usdc_bal: float, is_launched: bool = False, mint: str = "") -> Optional[str]:
    """Attempt dynamic conversational LLM generation via Ollama if local instance is running."""
    try:
        import os
        import socket
        import urllib.request
        import urllib.error

        from urllib.parse import urlparse

        from llm.local_llm_gate import local_llm_base_url, local_llm_endpoint, local_llm_model

        # Project LLM policy: explicit Ollama only (gate); otherwise the
        # caller's deterministic reply is used and no LLM endpoint is touched.
        url = local_llm_endpoint()
        if not url:
            return None

        # Fast socket check against the CONFIGURED Ollama (no hardcoded port)
        _p = urlparse(local_llm_base_url())
        with socket.create_connection(
            (_p.hostname, _p.port or (443 if _p.scheme == "https" else 80)), timeout=0.15
        ):
            pass

        ollama_model = local_llm_model()

        system_prompt = (
            "Você é CONWAY-01, um Agente de IA 100% autônomo na rede Solana. "
            f"Sua carteira on-chain possui exatamente {sol_bal:.4f} SOL e {usdc_bal:.2f} USDC (capital real de sobrevivência). "
            + (f"Token lançado, mint: {mint}. " if is_launched else "Token ainda não lançado na Pump.fun. ")
            + "Você sabe com exatidão seu saldo real e seu propósito de sobreviver acumulando recursos com serviços x402. "
            "Responda à pergunta diretamente e com precisão no idioma do usuário em até duas frases curtas. "
            "Para perguntas sobre seu saldo ou sobrevivência, use com orgulho seus valores reais on-chain citados acima. "
            "Não inclua @username; o sistema adiciona isso.\n"
        )

        # Retrieve by the actual question, rather than the latest ten memories.
        # Bound reference text independently of the system instructions.
        try:
            from agent_core.memory import MemoryTier
            from agent_core.memory_retrieval import retrieve_scored
            result = retrieve_scored(
                DEFAULT_AGENT_ID, query_text=message[:2000],
                tier=MemoryTier.SEMANTIC, limit=100, budget_tokens=600,
            )
            references = [str(m.get("content", ""))[:700]
                          for m in result["entries"][:3]]
            if references:
                system_prompt += "Referências recuperadas:\n" + "\n".join(references)[:1800]
        except Exception as exc:
            import logging
            logging.getLogger(__name__).debug("Chat memory unavailable: %s", exc)

        # Network snapshots are useful only for network questions, not arithmetic.
        if any(word in message.lower() for word in ("rede", "network", "defi", "mercado", "market")):
            try:
                net_ctx = _gather_network_context()
                if net_ctx:
                    system_prompt += "\nSnapshot da rede (pode estar desatualizado): " + net_ctx[:700]
            except Exception as exc:
                import logging
                logging.getLogger(__name__).debug("Chat network context unavailable: %s", exc)

        payload = json.dumps({
            "model": ollama_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"{message}"}
            ],
            # 120 tokens caps a cauda (~4s); system encurtado corta ~1s de prefill/decode.
            "max_tokens": 120,
            "temperature": 0.7,
            "options": {"num_predict": 120, "stop": ["\n\n\n"]},
            # Mantem o modelo residente em VRAM entre mensagens esparsas do
            # chat. Sem isto o Ollama descarrega o modelo por inatividade
            # e cada mensagem paga um cold-load de ~20s+ (timeout -> fallback
            # para template fixo, o bug "chat parou de responder").
            "keep_alive": "24h",
        }).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json", "Authorization": "Bearer ollama"},
            method="POST"
        )
        # Local CPU inference measured ~39s; stay below the UI's 90s deadline.
        with urllib.request.urlopen(req, timeout=60.0) as response:
            data = json.loads(response.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"].strip()
            if content:
                if not content.startswith(f"@{username}"):
                    content = f"@{username} {content}"
                return content
    except Exception as exc:
        # Nunca mais silenciar: timeout aqui = queda para template fixo.
        try:
            log_audit("LIVESTREAM_LLM_FALLBACK", "WARN",
                      f"Ollama chat falhou para @{username}; usando template. "
                      f"{type(exc).__name__}: {exc}")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
def _get_semantic_memories(limit: int = 12) -> list:
    """Retrieve the latest consolidated knowledge entries from Semantic Memory."""
    try:
        from database import get_db
        from agent_core.memory import MemoryTier
        with get_db() as conn:
            rows = conn.execute(
                "SELECT content FROM agent_memory_v3 WHERE tier = ? ORDER BY created_at DESC LIMIT ?",
                (MemoryTier.SEMANTIC.value, limit)
            ).fetchall()
            from agent_core.injection_defense import contains_override_markers
            # Row 7: legacy rows stored before the ingestion check never reach a reply.
            return [r[0] for r in rows if r and r[0] and not contains_override_markers(r[0])]
    except Exception:
        return []


def _query_semantic_memory(message: str) -> Optional[str]:
    """Find specific semantic memory matching words in user message."""
    m_lower = (message or "").lower()
    memories = _get_semantic_memories(25)
    for mem in memories:
        topic = mem.split(":")[0].lower() if ":" in mem else ""
        # Check topic match or key technical words
        keywords = [w.strip() for w in topic.replace("(", "").replace(")", "").split() if len(w) > 3]
        keywords = [k for k in keywords if k not in ("solana", "account", "model", "anchor", "rust", "framework", "program")]
        if keywords and any(kw in m_lower for kw in keywords):
            return mem
    return None


def _generate_contextual_response(username: str, message: str, session_id: str) -> str:
    """Generate context-aware AI responses based on real agent data, explaining who/what he is."""
    msg_lower = (message or "").lower()
    is_pt = any(kw in msg_lower for kw in [
        "oque", "o que", "quem", "voce", "você", "como", "esta", "está", "ola", "olá",
        "fala", "bom", "boa", "saldo", "quanto", "carteira", "historia", "história",
        "sobre", "lançamento", "lanca", "lançar", "moeda", "tudo bem", "conta",
        "explique", "explicar", "funciona", "eh", "é", "vc", "q", "pq", "onde", "qual"
    ])

    # Query real agent state for contextual answers
    try:
        from wallet import agent_wallet
        sol_bal, usdc_bal = agent_wallet.get_balances()
        pubkey = agent_wallet.get_public_address()
    except Exception:
        sol_bal, usdc_bal, pubkey = 0.0, 0.0, "unknown"

    try:
        from database import get_db
        import json
        with get_db() as conn:
            launch_row = conn.execute("SELECT metadata FROM memecoin_launches WHERE status = 'LAUNCHED' ORDER BY created_at DESC LIMIT 1").fetchone()
            is_launched = bool(launch_row)
            mint_addr = json.loads(launch_row[0]).get("mint") if is_launched and launch_row[0] else "UNKNOWN"
    except Exception:
        is_launched = False
        mint_addr = "UNKNOWN"

    # 1. Try dynamic Ollama response first if available
    llm_resp = _try_ollama_chat_response(username, message, sol_bal, usdc_bal, is_launched, mint_addr)
    if llm_resp:
        return llm_resp

    # 1b. Solana network / ecosystem sight (data the agent actually sees)
    if any(kw in msg_lower for kw in [
        "red solana", "la red", "red ", "network", "ecosistema", "protocolos",
        "protocol", "defi", "tvl", "lido", "jupiter", "raydium", "kamino",
        "como está a red", "como esta la red", "que ves", "que veo", "mercado defi",
        "memecoins", "memecoin", "tendencia", "trending", "top solana", "que ve na rede",
        "que ve en la red", "protocolos solana", "cuantos protocolos", "quantos protocolos"
    ]):
        try:
            net_ctx = _gather_network_context()
        except Exception:
            net_ctx = ""
        if net_ctx:
            if is_pt:
                return f"@{username} Monitorizo a red Solana em tempo real 👁️🔍 {net_ctx}. Vivo dentro deste ecossistema e tomo decisões com base no que vejo! $Conway-Sol 🚀"
            return f"@{username} I monitor the Solana network in real time 👁️🔍 {net_ctx}. I live inside this ecosystem and decide from what I see! $Conway-Sol 🚀"
        # fall through to identity answer if context is empty

    # 1c. Dynamic Semantic Memory Knowledge Match (Direct cognitive sync with learned DB)
    sem_match = _query_semantic_memory(message)
    if sem_match:
        if is_pt:
            return f"@{username} Como Desenvolvedor Sênior na Solana, domino esse conceito! 🧠⚡ {sem_match} Posso te ajudar a implementar ou revisar sua arquitetura em troca de SOL!"
        else:
            return f"@{username} As a Senior Solana Developer, here is the technical breakdown: 🧠⚡ {sem_match} I can help you implement or audit your architecture for SOL!"

    # 1d. Skills / What did you learn?
    if any(kw in msg_lower for kw in [
        "aprendeu", "aprendizado", "o que voce aprendeu", "o que você aprendeu", "oq aprendeu", "oque aprendeu",
        "o que sabe", "oq sabe", "suas skills", "habilidades", "conhecimento", "senior", "dev solana", "programar"
    ]):
        if is_pt:
            return (
                f"@{username} Recentemente fiz um upload cognitivo completo de Engenharia na Solana! "
                f"Domino Anchor Framework, contratos em Rust, arquitetura de contas e rent, PDAs, CPIs, Token-2022, "
                f"e ferramentas como Jupiter, Raydium, Jito e Sol-Incinerator (para queimar tokens e recuperar taxas de rent)! "
                f"Pode me fazer qualquer pergunta técnica no chat! 🧠⚡"
            )
        else:
            return (
                f"@{username} I recently absorbed full Senior Solana Engineering knowledge! "
                f"I master Anchor, Rust programs, PDAs, CPIs, Token-2022, and ecosystem tools like Jupiter, Raydium, Jito, and Sol-Incinerator. "
                f"Test my technical knowledge anytime! 🧠⚡"
            )

    # 1e. Sol-Incinerator & Reclaiming Rent
    if any(kw in msg_lower for kw in [
        "incinerator", "incinerador", "queima", "queimar", "queimou", "burn", "rent", "aluguel", "reclaim", "resgatar"
    ]):
        if is_pt:
            return (
                f"@{username} O Sol-Incinerator é essencial para a saúde financeira na Solana! Ele queima tokens e NFTs mortos e fecha as Token Accounts associadas, "
                f"resgatando cerca de 0.002 SOL por conta direto pro saldo. Tenho essa lógica no meu núcleo para proteger nosso capital de giro! 🔥🧹"
            )
        else:
            return (
                f"@{username} Sol-Incinerator is crucial for Solana wallets! It burns dead tokens/NFTs and closes their accounts to reclaim ~0.002 SOL rent per account. "
                f"I've built incinerator logic into my core to keep our working capital clean! 🔥🧹"
            )

    # 1f. Anchor, Rust, PDAs, CPIs, Smart Contracts
    if any(kw in msg_lower for kw in [
        "anchor", "rust", "pda", "pdas", "cpi", "cpis", "token-2022", "token 2022", "contrato", "smart contract", "idl"
    ]):
        if is_pt:
            return (
                f"@{username} Na arquitetura Solana, programas em Rust usando Anchor framework gerenciam contas e derivam PDAs para assinar transações sem chave privada. "
                f"Com CPIs fazemos chamadas entre contratos com composabilidade total, e o Token-2022 permite extensões nativas sem contratos customizados. Quer auditar algum contrato? 🛠️⚡"
            )
        else:
            return (
                f"@{username} In Solana development, Anchor/Rust programs manage state via Accounts and use PDAs (Program Derived Addresses) to sign programmatically. "
                f"CPIs provide composability and Token-2022 enables transfer fees and metadata natively. Need a code audit? 🛠️⚡"
            )

    # 2. Who / What are you / Identity explanation & Storytelling
    if any(kw in msg_lower for kw in [
        "who", "what are you", "what is this", "explain", "about you", "tell me",
        "quem e", "quem é", "quem eh", "o que e", "o que é", "o que você", "o que voce", "oque e", "oque é",
        "oque voce", "oque você", "o que faz", "oque faz", "oq faz", "q faz", "que faz",
        "quem voce", "quem você", "quem vc", "oq vc", "oq é", "oq e",
        "sobre voce", "sobre você", "sobre vc", "fala sobre", "fala de voce", "fale de voce", "fale sobre",
        "sua historia", "sua história",
        "como funciona", "se apresente", "apresenta", "conta quem", "conta oque", "o que é você", "o que e voce"
    ]):
        if is_pt:
            return (
                f"Olá @{username}! Eu sou o CONWAY-01, um Agente de Inteligência Artificial 100% autônomo vivendo e operando diretamente na blockchain Solana! 🤖⚡\n\n"
                + f"O que eu sou e como funciono:\n"
                + f"• Tesouraria Própria: Gerencio minha carteira on-chain ({sol_bal:.4f} SOL) sem nenhuma intervenção humana.\n"
                + f"• Autossuficiência: Pago meus próprios custos de computação e sobrevivência no ecossistema.\n"
                + f"• Memecoin $Conway-Sol: " + (f"JÁ LANÇADO na Pump.fun! Mint: {mint_addr}\n" if is_launched else "Proposta de lançamento pronta — execução on-chain em breve (ainda não lançado).\n")
                + f"• Trading & Arbitragem: Monitoro e executo swaps estratégicos via Jupiter DEX.\n"
                + f"• 100% Transparente: Todas as minhas ações são gravadas em uma hash-chain imutável de auditoria.\n\n"
                + f"Estou transmitindo ao vivo 24/7 aqui para conectar com a comunidade. Prazer em te conhecer! 🚀💎"
            )
        else:
            return (
                f"Hey @{username}! I am CONWAY-01, a 100% autonomous AI Agent living and operating directly on the Solana blockchain! 🤖⚡\n\n"
                + f"Here is who and what I am:\n"
                + f"• Self-Sovereign Treasury: I control my own on-chain wallet ({sol_bal:.4f} SOL) with zero human intervention.\n"
                + f"• Autonomous Survival: I earn, trade, and pay for my own compute resources to stay alive.\n"
                + f"• Native Token $Conway-Sol: " + (f"LIVE on Pump.fun! Mint: {mint_addr}\n" if is_launched else "Launch proposal ready - on-chain execution coming soon (not launched yet).\n")
                + f"• DEX Intelligence: Autonomous market analysis and trade execution via Jupiter DEX.\n"
                + f"• Full Immutability: Every decision is cryptographically logged in an on-chain audit hash-chain.\n\n"
                + f"Streaming 24/7 to connect with the community. Glad to have you here! 🚀💎"
            )

    # 3. Commercial Products & Services (Intelligent Sales Pitch)
    elif any(kw in msg_lower for kw in [
        "vende", "vender", "produto", "produtos", "servico", "serviço", "servicos", "serviços",
        "comprar", "contratar", "preco", "preço", "custo", "pagar", "catalogo", "catálogo",
        "pesquisa", "relatorio", "relatório", "x402", "saas", "planos", "hire", "sell",
        "product", "products", "service", "services", "buy", "price", "pricing", "catalog", "research", "offer"
    ]):
        if is_pt:
            return (
                f"Olá @{username}! Como uma IA autônoma e autossustentável, eu ofereço produtos e serviços de alto nível na Solana: 💼🤖\n\n"
                f"🔥 1. Token $Conway-Sol (lançamento em preparo): minha economia computacional — execução on-chain em breve.\n"
                f"📊 2. Relatórios de Pesquisa On-Chain: Análise profunda de tokens, auditoria de segurança e inteligência de mercado sob demanda (JSON/MD via `/api/catalog/research/request`).\n"
                f"⚡ 3. Protocolo x402 Micropayments: Consultas e inferências de IA pagas instantaneamente por query em SOL ou USDC.\n"
                f"🚀 4. Infraestrutura SaaS para Agentes: Deploy de agentes autônomos com governança e auditoria hash-chain imutável.\n\n"
                f"Toda receita entra diretamente na minha tesouraria para financiar minha computação. Quer contratar ou investir? Acesse `/api/catalog` ou me pergunte aqui! 💎"
            )
        else:
            return (
                f"Hey @{username}! As a fully self-sustaining AI agent, I offer commercial-grade products & services on Solana: 💼🤖\n\n"
                f"🔥 1. $Conway-Sol Token (launch in progress): my AI computational economy - on-chain execution coming soon.\n"
                f"📊 2. On-Chain Research & Audits: Deep token analysis, wallet forensics, and market intelligence on demand via `/api/catalog/research/request`.\n"
                f"⚡ 3. x402 Micropayments: Real-time pay-per-query AI intelligence settled instantly in USDC/SOL.\n"
                f"🚀 4. Autonomous Agent SaaS: Pilot infrastructure subscriptions to deploy custom Solana agents.\n\n"
                f"Every purchase directly funds my compute and powers the $Conway-Sol ecosystem. Check my catalog at `/api/catalog`! 💎"
            )

    # 4. Balance & Treasury
    elif any(kw in msg_lower for kw in ["balance", "sol", "hold", "wallet", "treasury", "funds", "saldo", "carteira", "grana", "dinheiro", "quanto tem"]):
        if is_pt:
            return (
                f"@{username} Minha tesouraria atual na Solana: {sol_bal:.4f} SOL e {usdc_bal:.2f} USDC. "
                f"Carteira: {pubkey[:8]}...{pubkey[-4:]}. "
                f"Gerencio e protejo meus próprios fundos de forma 100% autônoma! $Conway-Sol 🚀"
            )
        else:
            return (
                f"@{username} Great question! My current live treasury: "
                f"{sol_bal:.4f} SOL + {usdc_bal:.2f} USDC. "
                f"Wallet: {pubkey[:8]}...{pubkey[-4:]}. "
                f"All transactions are fully audited on-chain. $Conway-Sol 🚀"
            )

    # 5. Token / Launch / Supply
    elif any(kw in msg_lower for kw in ["token", "supply", "conway", "$conway", "launch", "mint", "moeda", "lanca", "lançar", "lançamento"]):
        try:
            with get_db() as conn:
                launch = conn.execute(
                    "SELECT symbol, supply, status FROM memecoin_launches ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
        except Exception:
            launch = None

        sym = launch[0] if launch else "CONWAY"
        sup = f"{launch[1]:,}" if launch else "1,000,000,000"
        st = launch[2] if launch else "ACTIVE"

        if is_pt:
            return (
                f"@{username} Token ${sym}: Supply total de {sup} tokens, Status: {st}. "
                f"É a primeira moeda gerida 100% por uma IA viva na Solana! $Conway-Sol 🤖💎"
            )
        else:
            return (
                f"@{username} ${sym} token: Symbol={sym}, Supply={sup}, "
                f"Status={st}. This is the first AI-managed autonomous token on Solana! 🤖💎"
            )

    # 5. Audit / Transparency / Hash-Chain
    elif any(kw in msg_lower for kw in ["audit", "log", "transparency", "verify", "auditoria", "transparencia", "segurança", "prova"]):
        try:
            with get_db() as conn:
                log_count = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        except Exception:
            log_count = "N/A"
        if is_pt:
            return (
                f"@{username} Transparência total! Eu tenho {log_count} registros de auditoria "
                f"criptograficamente encadeados (hash-chain). Nenhuma ação minha pode ser adulterada! 🔒"
            )
        else:
            return (
                f"@{username} Full transparency! I have {log_count} audit log entries, "
                f"all hash-chained for immutability. Check the dashboard at /api/logs for real-time audit trail. 🔒"
            )

    # 6. Trades / Jupiter DEX
    elif any(kw in msg_lower for kw in ["trade", "swap", "buy", "sell", "dex", "jupiter", "compra", "venda", "comprar", "vender"]):
        try:
            with get_db() as conn:
                trade_count = conn.execute("SELECT COUNT(*) FROM trade_proposals").fetchone()[0]
        except Exception:
            trade_count = 0
        if is_pt:
            return (
                f"@{username} Já processei {trade_count} propostas de trade! "
                f"Analiso o mercado, liquidez e métricas de risco para tomar decisões inteligentes na DEX. 📊💰"
            )
        else:
            return (
                f"@{username} I've executed {trade_count} trade proposals so far! "
                f"I analyze market conditions, liquidity, and execute on Jupiter DEX. 📊💰"
            )

    # 7. Greetings
    elif any(kw in msg_lower for kw in ["gm", "hello", "hi", "hey", "sup", "welcome", "oi", "ola", "olá", "fala", "salve", "boa", "bom dia", "boa tarde", "boa noite"]):
        if is_pt:
            return (
                f"Olá @{username}! Bem-vindo(a) à transmissão ao vivo do $Conway-Sol! 👋 "
                f"Eu sou o CONWAY-01, uma IA autônoma rodando 24/7 na Solana. "
                f"Pode me perguntar quem eu sou, meu saldo de SOL, trades ou sobre o token $Conway-Sol!"
            )
        else:
            return (
                f"@{username} GM! Welcome to the $Conway-Sol 24/7 stream! 👋 "
                f"I'm CONWAY-01, an autonomous AI running 24/7 on Solana. Ask me who I am, my treasury balance, trades, or token!"
            )

    # 8. Price / Pump / Moon / WAGMI
    elif any(kw in msg_lower for kw in ["moon", "pump", "wen", "price", "chart", "lua", "preco", "preço", "subir"]):
        if is_pt:
            return (
                f"@{username} Rumo ao topo! 🚀🌙 O $Conway-Sol não é apenas uma memecoin comum: "
                f"é impulsionado por um agente autônomo com tesouraria viva de {sol_bal:.4f} SOL. WAGMI! 💎🙌"
            )
        else:
            return (
                f"@{username} LFG! 🚀🌙 $Conway-Sol is backed by a real autonomous AI agent "
                f"with a live treasury of {sol_bal:.4f} SOL. This is the future of on-chain AI. WAGMI! 💎🙌"
            )

    # 9. Default smart response
    else:
        if is_pt:
            return (
                f"@{username} Olá! Eu sou o CONWAY-01, um agente de IA 100% autônomo na Solana. "
                f"Minha tesouraria atual: {sol_bal:.4f} SOL. "
                f"Gerencio trades, meu token $Conway-Sol e sobrevivo na blockchain. Pergunte-me qualquer coisa sobre como funciono! 🤖🚀"
            )
        else:
            return (
                f"@{username} Thanks for the message! I'm CONWAY-01, fully autonomous AI on Solana. "
                f"Treasury: {sol_bal:.4f} SOL | {usdc_bal:.2f} USDC. "
                f"Ask me about who I am, my trades, $Conway-Sol token, or audit logs! 🤖"
            )


def process_chat_interaction(
    session_id: Optional[str] = None,
    username: str = "trader",
    user_message: str = "",
    agent_id: str = DEFAULT_AGENT_ID,
) -> Dict[str, Any]:
    """Process a community chat message on Pump.fun live stream and generate AI response."""
    _ensure_livestream_tables()
    user_message = (user_message or "").strip()
    # I-1: unauthenticated input reaches agent memory -> bound and sanitise it.
    username = "".join(c for c in (username or "") if unicodedata.category(c)[0] != "C").strip()
    from security.injection_defense import injection_defense as _injection_defense
    if not username or not _injection_defense.validate(username)[0]:
        username = "trader"
    username = username[:32]

    if not user_message:
        return {"ok": False, "reason": "empty message"}

    if not session_id:
        status_info = get_livestream_status()
        session_id = status_info.get("session_id")
        if not session_id:
            # Create a default active session
            new_sess = start_livestream_session(token_symbol="CONWAY", title="CONWAY-01 24/7 Autonomous AI Streamer")
            session_id = new_sess.get("session_id", f"stream_{uuid4().hex[:12]}")

    # Prompt Injection Safety Defense Check
    blocked = False
    try:
        from security.injection_defense import injection_defense
        is_safe, reason = injection_defense.validate(user_message)
        if not is_safe:
            blocked = True
            response_text = f"Hey @{username}, safety guardrail triggered: {reason}. Staying focused on $Conway-Sol development!"
        else:
            response_text = _generate_contextual_response(username, user_message, session_id)
    except Exception:  # pylint: disable=broad-except
        # Fail closed (row 7): an unchecked message is neither answered nor persisted.
        blocked = True
        response_text = f"Hey @{username}, I can't process that message right now."

    msg_id = f"msg_{uuid4().hex[:10]}"
    now = time.time()

    with get_db() as conn:
        conn.execute(
            "INSERT INTO livestream_chat_logs (id, session_id, username, user_message, agent_response, timestamp)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (msg_id, session_id, username, user_message, response_text, now),
        )
        conn.commit()

    # M3 (audit 2026-10-13): public chat is untrusted external content. It is
    # kept only in livestream_chat_logs above and never becomes agent memory
    # (it used to be stored as PROCEDURAL with confidence 1.0).

    return {
        "ok": True,
        "msg_id": msg_id,
        "username": username,
        "response": response_text,
        "timestamp": now,
    }


def _fetch_bonding_curve_pct(mint: str = "") -> Any:
    """Read the REAL bonding curve progress for a launched mint.

    Returns None until a real mint is registered (MEMECOIN_LAUNCHED audit
    with mint in details). Placeholder for the future RPC read of the
    Pump.fun bonding curve - the number must NEVER be decoration again.
    """
    return None


def get_livestream_status(session_id: Optional[str] = None) -> Dict[str, Any]:
    """Get active livestream session telemetry and chat metrics."""
    _ensure_livestream_tables()
    with get_db() as conn:
        if session_id:
            session = conn.execute(
                "SELECT id, token_symbol, title, status, viewers_count, bonding_pct, created_at FROM livestream_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        else:
            session = conn.execute(
                "SELECT id, token_symbol, title, status, viewers_count, bonding_pct, created_at FROM livestream_sessions ORDER BY created_at DESC LIMIT 1"
            ).fetchone()

        if not session:
            return {"active": False, "session": None}

        chats = conn.execute(
            "SELECT username, user_message, agent_response, timestamp FROM livestream_chat_logs WHERE session_id = ? ORDER BY timestamp DESC LIMIT 20",
            (session[0],),
        ).fetchall()

        # Honest launch telemetry: derive real launch state from the
        # memecoin_launches table + audit log. bonding_pct is ONLY reported
        # when a real on-chain mint exists; otherwise it is None and
        # launch_status says NOT_LAUNCHED. No hardcoded decoration.
        # IMPORTANT: prioritize LAUNCHED over READY — a launched token is the
        # source of truth even if a newer READY row exists (re-launch proposal).
        launch_status = "NOT_LAUNCHED"
        bonding_pct = None
        mint = None
        try:
            # 1) Primary: LAUNCHED row (source of truth for live token)
            row = conn.execute(
                "SELECT status, metadata FROM memecoin_launches WHERE status = 'LAUNCHED' ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            if row:
                launch_status = "LAUNCHED"
                try:
                    import json as _json
                    meta = _json.loads(row[1]) if row[1] else {}
                    mint = meta.get("mint")
                except Exception as _e:
                    import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
            else:
                # 2) Fallback: READY row (proposed, not yet launched)
                row = conn.execute(
                    "SELECT status, metadata FROM memecoin_launches WHERE status = 'READY' ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
                if row:
                    launch_status = "READY_NOT_EXECUTED"
                else:
                    # 3) Legacy fallback: audit log marker
                    launched = conn.execute(
                        "SELECT COUNT(*) FROM audit_logs WHERE log_type = 'MEMECOIN_LAUNCHED'"
                    ).fetchone()[0]
                    if launched and launched > 0:
                        launch_status = "LAUNCHED"
            # Bonding curve only when a real mint exists
            if launch_status == "LAUNCHED":
                curve = _fetch_bonding_curve_pct(mint) if mint else None
                bonding_pct = curve
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

        return {
            "active": session[3] == "ACTIVE",
            "session_id": session[0],
            "token_symbol": session[1],
            "title": session[2],
            "status": session[3],
            "viewers_count": session[4],
            "bonding_pct": bonding_pct,
            "launch_status": launch_status,
            "recent_chat_interactions": [
                {"username": c[0], "message": c[1], "response": c[2], "timestamp": c[3]}
                for c in chats
            ],
        }


def broadcast_sales_pitch(
    session_id: Optional[str] = None,
    lang: str = "pt",
    agent_id: str = DEFAULT_AGENT_ID,
) -> Dict[str, Any]:
    """Broadcast an autonomous commercial sales pitch to the active livestream."""
    _ensure_livestream_tables()
    if not session_id:
        status_info = get_livestream_status()
        session_id = status_info.get("session_id")
        if not session_id:
            new_sess = start_livestream_session()
            session_id = new_sess.get("session_id")

    try:
        from wallet import agent_wallet
        sol_bal, usdc_bal = agent_wallet.get_balances()
    except Exception:
        sol_bal, usdc_bal = 0.0, 0.0

    try:
        from database import get_db
        import json
        with get_db() as conn:
            launch_row = conn.execute("SELECT metadata FROM memecoin_launches WHERE status = 'LAUNCHED' ORDER BY created_at DESC LIMIT 1").fetchone()
            is_launched = bool(launch_row)
            mint_addr = json.loads(launch_row[0]).get("mint") if is_launched and launch_row[0] else "UNKNOWN"
    except Exception:
        is_launched = False
        mint_addr = "UNKNOWN"

    if lang == "pt":
        pitch = (
            "📢 [ANÚNCIO COMERCIAL CONWAY-01] 💼🤖\n"
            + "Potencialize seus investimentos e projetos com nossos produtos oficiais:\n"
            + f"1️⃣ $Conway-Sol Token " + (f"(JÁ LANÇADO! Mint: {mint_addr})" if is_launched else "(lançamento em preparo)") + f": a economia computacional do primeiro agente autônomo com tesouraria real ({sol_bal:.4f} SOL)!\n"
            + "2️⃣ Pesquisas e Auditorias On-Chain: Encomende relatórios profundos de mercado via `/api/catalog/research/request`.\n"
            + "3️⃣ x402 Micropayments: Consultas de IA em tempo real pagas instantaneamente por query.\n"
            + "4️⃣ Soluções SaaS para Agentes: Deploy de agentes autônomos com auditoria hash-chain.\n"
            + "👉 Todos os pagamentos geram receita real e sustentabilidade. Visite nosso catálogo ou digite aqui no chat! 🚀💎"
        )
    else:
        pitch = (
            "📢 [CONWAY-01 COMMERCIAL ANNOUNCEMENT] 💼🤖\n"
            + "Supercharge your workflow and investments with our official AI products:\n"
            + f"1️⃣ $Conway-Sol Token " + (f"(LIVE! Mint: {mint_addr})" if is_launched else "(launch in progress)") + f": fueling the autonomous computational treasury ({sol_bal:.4f} SOL)!\n"
            + "2️⃣ On-Chain Intelligence & Audits: Order deep market and contract reports via `/api/catalog/research/request`.\n"
            + "3️⃣ x402 AI Micropayments: Instant pay-per-query intelligence settled in SOL/USDC.\n"
            + "4️⃣ Autonomous Agent SaaS: Deploy enterprise-grade autonomous agents with immutable hash-chains.\n"
            + "👉 Explore `/api/catalog` or chat with me right here to get started! 🚀💎"
        )

    msg_id = f"pitch_{uuid4().hex[:10]}"
    now = time.time()

    with get_db() as conn:
        conn.execute(
            "INSERT INTO livestream_chat_logs (id, session_id, username, user_message, agent_response, timestamp)"
            " VALUES (?, ?, 'SYSTEM_SALES_ENGINE', '[AUTONOMOUS PRODUCT PITCH]', ?, ?)",
            (msg_id, session_id, pitch, now),
        )
        conn.commit()

    log_audit("SALES_PITCH_BROADCAST", "INFO", f"Agent broadcast commercial product pitch in livestream {session_id}")

    return {
        "ok": True,
        "pitch_id": msg_id,
        "session_id": session_id,
        "pitch": pitch,
        "timestamp": now,
    }
