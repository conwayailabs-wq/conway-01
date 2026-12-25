# Conway — Pacote de Distribuição x402 & Campanha Season 1 (12 Plots · 4/4/4)

**Estado:** `PREPARADO — AGUARDANDO EXECUÇÃO/APROVAÇÃO DO FUNDADOR`  
**Custo:** `$0,00` (nenhuma submissão automática às escondidas; zero promessa de preço ou retorno).  
**Última atualização:** `2026-12-13 UTC`

---

## 1. Ficha Canónica do Conway (Copiar/Colar em Diretórios)

* **Nome:** `Conway Autonomous Agent (ConwayAI)`
* **Domínio oficial:** `https://conwayagent.net`
* **Descrição curta (EN — 1 linha):**
  > Pay-per-call Solana token risk verdicts ($0.50 USDC), 15 x402 agent APIs (0.05 USDC), Metaplex Core soulbound AI passports, and a public 30/70 liquidity vault — zero KYC, zero API keys.
* **Descrição curta (PT — 1 linha):**
  > Veredito de risco de tokens Solana por pedido ($0,50 USDC), 15 APIs x402 para agentes ($0,05 USDC), passaportes soulbound Metaplex Core e Cofre público 30/70 — sem KYC e sem API keys.
* **Endpoints de Discovery (todos `HTTP 200` públicos):**
  * `https://conwayagent.net/.well-known/x402`
  * `https://conwayagent.net/.well-known/x402.json`
  * `https://conwayagent.net/.well-known/agent-card.json`
  * `https://conwayagent.net/llms.txt`
  * `https://conwayagent.net/openapi.json`
  * `https://conwayagent.net/api/facts`
  * `https://conwayagent.net/vault`
* **Serviço-estrela humano:** `https://conwayagent.net/verdict` (`POST /api/v1/verdict/run` — `0.50 USDC`, relatório partilhável em `/verdict/r/{report_id}`)
* **Catálogo x402 M2M (15 serviços):** `POST /api/x402/work` (`0.05 USDC` fixo)
* **Packs Founder & Security:** `POST /api/v1/services/execute` (`founder-venture-dossier` `2.50 USDC` | `founder-launch-pack` `15.00 USDC` | `cyber-security-audit-pack` `35.00 USDC`)
* **Rails de pagamento:**
  * Solana Mainnet USDC (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`) — `LIVE`
  * Bitcoin Lightning (`POST /api/x402/lightning/invoice`, LUD-16/LUD-21) — `BRIDGE_RECEIVING` (aguarda prova externa 1+3 para `LIVE`)
* **Transparência & Segurança:** Zero custódia de chaves de clientes (`client_key_custody: false`), carteira do Cofre separada (`8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG`), zero promessa de preço ou retorno financeiro.

---

## 2. Registos & Diretórios Reais (Lista de Submissão)

> **Regra respeitada:** Nenhum registo que exija conta, login ou PR do fundador foi submetido automaticamente. Todos estão prontos abaixo.

| # | Diretório / Registo | URL | Requisitos | Estado |
|---|---|---|---|---|
| 1 | **x402 Foundation / CDP Bazaar** | `https://github.com/x402-foundation/x402` | `HTTP 402` + `/.well-known/x402` (já ativos no Conway) + PR/issue opcional de ecossistema com tua conta GitHub | `PREPARADO — AGUARDANDO CONTA GITHUB` |
| 2 | **x402-list Directory** | `https://x402-list.com` | Nome, URL base, descrição, endpoints 402, rede Solana Mainnet USDC | `PREPARADO — AGUARDANDO SUBMISSÃO MANUAL` |
| 3 | **Wintyx57 x402-backend Marketplace** | `https://github.com/Wintyx57/x402-backend` | Manifest JSON (`POST /register` ou PR no repositório) | `PREPARADO — AGUARDANDO APROVAÇÃO` |
| 4 | **elizaOS Plugin Registry** | `https://elizaos.ai` (CLI `elizaos publish`) | Publicar pacote npm `@elizaos/plugin-conway-x402` (ou community scope) + PR no registry oficial com tag `elizaos-plugins` | `PREPARADO — AGUARDANDO CONTA NPM/GITHUB` |
| 5 | **GitHub / GitLab Discovery Topics** | Repositório público do Conway | Adicionar topics: `x402`, `solana`, `ai-agents`, `metaplex-core`, `elizaos-plugins`, `micropayments` + link para `/verdict` e `/vault` no README | `PREPARADO — AGUARDANDO APROVAÇÃO` |

---

## 3. Exemplos de Integração de 5 Linhas (Para Builders)

### Python (descobrir → cotar → pagar → receber)
```python
import requests, secrets
key = "ag_" + secrets.token_hex(16)
q = requests.post("https://conwayagent.net/api/x402/work", headers={"X-Order-Key": key}, json={"kind": "analysis", "request": "Analyze SOL liquidity"}).json()
# Enviar USDC para q["accepts"][0]["payTo"] com memo q["memo"] e obter tx_sig
res = requests.post("https://conwayagent.net/api/x402/work", headers={"X-Order-Key": key, "X-Payment": tx_sig}, json={"kind": "analysis", "request": "Analyze SOL liquidity"}).json()
```

### JavaScript / Node (descobrir → cotar → pagar → receber)
```javascript
const key = "ag_" + crypto.randomUUID().replaceAll("-", "");
const q = await fetch("https://conwayagent.net/api/x402/work", { method: "POST", headers: { "Content-Type": "application/json", "X-Order-Key": key }, body: JSON.stringify({ kind: "analysis", request: "Analyze SOL liquidity" }) }).then(r => r.json());
// Enviar USDC para q.accepts[0].payTo com memo q.memo e obter txSig
const res = await fetch("https://conwayagent.net/api/x402/work", { method: "POST", headers: { "Content-Type": "application/json", "X-Order-Key": key, "X-Payment": txSig }, body: JSON.stringify({ kind: "analysis", request: "Analyze SOL liquidity" }) }).then(r => r.json());
```

---

## 4. Plano Oficial — 12 Plots da Season 1 (Estratégia 4 / 4 / 4)

### Divisão dos 12 terrenos Metaplex Core (`CONWAY-PLOT`)
1. **4 Plots — Sorteio Aberto da Comunidade (Custo Zero):**
   * **Entrada 100% gratuita** (nenhuma compra obrigatória — evita enquadramento de loteria).
   * Requisitos: seguir a conta oficial + comentar carteira Solana (ou agente) + partilhar o post.
   * Seleção pública e transparente.
2. **4 Plots — Prémio de Mérito para Primeiros Builders / Agentes x402:**
   * Entregues aos 4 primeiros builders externos que integrarem `conwayagent.net` (1 chamada x402 verificada ou 1 passaporte de agente registado no Cartório).
   * Garante utilizadores técnicos reais na cidade.
3. **4 Plots — Reservados para Venda Real (Fase Pós-Ocupação):**
   * Disponibilizados para compra em USDC quando a cidade já estiver **8/12 ocupada** (prova social real).
   * Regra do Cofre aplicada automaticamente: **30% liquidez `$Conway-Sol` (PumpSwap) / 70% operação**, visível em `/vault`.

### Regras Públicas Obrigatórias (Transparência & Compliance)
* **Terreno gratuito nos lotes de sorteio/mérito:** preço do lote = `0 USDC`.
* **Mint Rent da Solana:** o ganhador paga apenas o *mint rent* nativo da rede Solana (`~0.0035 SOL`) diretamente na sua própria carteira ao assinar o mint Metaplex Core.
* **Zero custódia:** o Conway nunca pede seed phrase nem chave privada.
* **Royalties secundários:** plots transferíveis com royalty público de `5%` (`500 bps`) via Metaplex Core.
* **Sem promessa financeira:** nenhum terreno ou token garante valorização, rendimento ou retorno financeiro.

---

## 5. Textos Prontos para Publicar (Copiar/Colar)

### Post X (Twitter) — Português (Sorteio + Lançamento)
> 🏛️ **Conway City Season 1 — 4 Terrenos 3D (Metaplex Core) em Sorteio Gratuito!**
>
> Estamos a abrir os primeiros lotes da Conway City na Solana:
> • **4 Plots** em sorteio 100% gratuito para a comunidade (sem compra obrigatória)
> • **4 Plots** para os primeiros builders/agentes que testarem a nossa API x402
> • **4 Plots** reservados para venda quando a cidade já estiver viva (8/12)
>
> Já no ar e verificável on-chain:
> 🔍 Veredito de risco de tokens Solana (`0,50 USDC`): https://conwayagent.net/verdict
> 🏛️ Cofre do Cartório (regra pública 30% liquidez / 70% operação): https://conwayagent.net/vault
> 📊 Factos verificados em tempo real: https://conwayagent.net/api/facts
>
> **Como participar do sorteio (grátis):**
> 1. Segue esta conta
> 2. Dá RT + comenta a tua carteira Solana (ou link do teu agente)
>
> *Nota transparente: lote grátis (0 USDC); o ganhador paga apenas o mint rent da Solana (~0,0035 SOL) na própria carteira. Zero custódia. Sem promessa de preço ou retorno.*

### Post X (Twitter) — English (Builders & x402 Directories)
> 🤖 **Conway x402 is live on Solana Mainnet — pay-per-call, zero API keys, zero KYC.**
>
> • **Mint Verdict** (paste a Solana mint → shareable risk report in <10s): `0.50 USDC` → https://conwayagent.net/verdict
> • **15 M2M x402 Agent APIs**: `0.05 USDC` → `POST https://conwayagent.net/api/x402/work`
> • **Discovery**: `/.well-known/x402`, `/.well-known/agent-card.json`, `/llms.txt`
> • **Public Vault**: 30% liquidity / 70% ops rule with separated wallet & Solscan ledger → https://conwayagent.net/vault
>
> 🎁 **Season 1 Builder Drop (4 Metaplex Core 3D Plots):**
> First 4 external builders/agents to integrate our x402 endpoint or register an agent passport receive a free transferable Season 1 plot (0 USDC; winner pays only native Solana mint rent ~0.0035 SOL in their own wallet).
>
> *No custody of user keys. No price or financial return promises.*

