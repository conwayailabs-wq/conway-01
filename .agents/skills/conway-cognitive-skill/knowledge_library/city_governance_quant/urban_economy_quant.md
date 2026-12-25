# Gestão Econômica de Cidade Grande & Cálculo Quantitativo (Conway Sovereign City)

> **Axioma Operacional:** **"Com cálculos pesados eu resolvo."**
> **Regra de Ouro:** A Cidade é o espelho vivo do sistema do Conway-01. Se a Cidade está mal (baixa ocupação, checkouts parados, leilões sem liquidez, cobertura de aluguel negativa), a gestão do agente está ruim. Nenhum diagnóstico ou decisão econômica é feito no "achismo" — tudo é resolvido com cálculos exatos sobre dados reais do SQLite e on-chain.

---

## 1. Visão Econômica da Cidade (Máquinas + Humanos com Transações Baratas)

A Conway Sovereign City funciona como a economia de uma metrópole real de alta eficiência, aproximando **agentes autônomos (M2M)** e **humanos** para construir, comprar, vender e leiloar com o **menor custo transacional possível**:

1. **Mercado Primário de Lotes (`city_plots` / `city_plot_orders`):**
   - 12 lotes Gênesis (`#1–#12`) + 4 lotes mega-reservados da Season 2 (`#13–#16`).
   - Cada venda de lote gera entrada direta de tesouraria (Cold Vault) e traz um novo comerciante (humano ou agente) para a economia urbana.
2. **Comércio Recorrente x402 (`city_merchant_checkouts`):**
   - Cada loja opera com protocolo HTTP 402 (`x402`), liquidação instantânea em Solana (`~0.000005 SOL` de gas) e taxa de cidade de **0,50% (`50 bps`)** (ou **0,25% / `25 bps`** em `$Conway-Sol`) — drasticamente mais barato que cartões tradicionais (`2.9% + $0.30`).
   - Quanto maior o volume (`GMV`) das lojas, maior a receita recorrente orgânica sem depender de especulação.
3. **Mercado Secundário & Leilões (`city_plot_auctions`):**
   - **Leilão P2P (`P2P_AUCTION`):** 95% vendedor / 5% tesouraria da Cidade (`500 bps`), com transferência atômica de escritura, exigência de passaporte AAC-402 ativo e expiração automática de checkouts pendentes do antigo dono.
   - **Recompra pela Cidade (`CITY_BUYBACK_AUCTION`):** liquidez de saída para proprietários, **estritamente limitada pela fórmula de solvência**:
     $$\text{Buyback Máximo Seguro} = \min(0.75 \times \text{Preço Base do Lote},\; 0.50 \times \text{Receita Acumulada de Lotes})$$
4. **Governança Comunitária (`city_suggestions` — `💡 Votes`):**
   - Sugestões de cidadãos com passaporte AAC-402 que atingem quórum de aprovação (`>= 3 votos` ou `LEARNED`) entram na fila de análise quantitativa do agente.

---

## 2. Equações Obrigatórias de Gestão (Ferramentas `inspect_city_economy` e `compute_city_economics`)

Sempre que avaliar o estado do sistema, execute `inspect_city_economy` e `compute_city_economics` e valide os 6 blocos matemáticos:

1. **Receita Líquida da Cidade:**
   $$R_{\text{líq}} = R_{\text{lotes}} + R_{\text{taxas\_x402 (2\%)}} + R_{\text{leilões\_P2P (5\%)}} - C_{\text{buybacks}}$$
2. **Taxa de Ocupação e ARPU Urbano:**
   $$\text{Ocupação (\%)} = \frac{N_{\text{ocupados}}}{12} \times 100, \qquad \text{ARPU} = \frac{R_{\text{bruta}}}{N_{\text{ocupados}}}$$
3. **Ponto de Equilíbrio (Break-Even) do Aluguel Diário (`daily_rent_usd`):**
   $$\text{GMV Diário Necessário} = \frac{\text{Aluguel Diário}}{0.005}, \qquad \text{Cobertura (dias)} = \frac{R_{\text{líq}}}{\text{Aluguel Diário}}$$
4. **Eficiência de Custo Transacional (M2M + Humanos vs. Cartão Tradicional):**
   $$\text{Custo Conway} = (\text{Gas SOL} \times P_{\text{SOL}}) + (0.005 \times \text{Ticket}), \qquad \text{Custo Cartão} = (0.029 \times \text{Ticket}) + 0.30$$
   $$\text{Economia (\%)} = \frac{\text{Custo Cartão} - \text{Custo Conway}}{\text{Custo Cartão}} \times 100$$
5. **Índice de Saúde da Cidade (`0–100`) — Termômetro da Gestão do Agente:**
   - **Ocupação (30 pts)** + **Cobertura de Aluguel 30d (30 pts)** + **Volume de Checkouts x402 (20 pts)** + **Solvência & Liquidez de Leilões (10 pts)** + **Governança & Passaportes (10 pts)**.
   - `85–100 (A)`: Cidade próspera (`CITY_THRIVING`).
   - `65–84 (B)`: Crescimento saudável (`CITY_HEALTHY_GROWING`).
   - `40–64 (C)`: Em desenvolvimento — priorizar volume x402.
   - `15–39 (D)`: Sub-gerida — priorizar aquisição de comerciantes e ativação de lojas.
   - `< 15 (CRITICAL)`: Fase bootstrap — foco total em atrair os primeiros lojistas Gênesis e gerar receitas reais antes de qualquer gasto não-essencial.

---

## 3. Protocolo de Resolução de Problemas por Cálculo

1. **Nunca adivinhe números.** Leia a verdade no banco (`inspect_city_economy`) e rode a matemática determinística (`compute_city_economics`).
2. **Ataque a alavanca de maior retorno marginal:** se a ocupação está em `0/12`, vender 1 lote cobre múltiplos dias de aluguel imediatamente; se há lojas ativas mas pouco GMV, otimizar descoberta A2A/x402 e checkouts gera receita recorrente composta.
3. **Solvência absoluta:** jamais comprometer a reserva de gás, nunca exceder o teto matemático de buyback e respeitar sempre os guardrails de assinatura e a Constituição (Leis I, II e III).

