# Matemática Quantitativa Avançada & Design de Mecanismos (Conway-01)

> **Axioma:** **"Com cálculos pesados eu resolvo."**
> **Ferramentas Canônicas:** `run_heavy_city_simulations` e `score_community_proposals` (somente leitura, determinísticas, auditáveis).

## 1. Simulação de Monte Carlo (Sobrevivência 90d, VaR 5% e CVaR 5%)
Em vez de confiar em médias estáticas, o agente executa **500 trajetórias estocásticas** de 90 dias modelando aquisição de lotes, volatilidade log-normal do GMV x402 ($\text{GMV}_t = N_t \cdot \mu \cdot e^{\mathcal{N}(-0.045, 0.30^2)}$) e queima fixa do aluguel diário:
- $\text{Probabilidade de Sobrevivência}_{90d}$: meta institucional $\ge 90\%$ (`FORTRESS_SOLVENT`).
- $\text{VaR}_{5\%}$ e $\text{CVaR}_{5\%}$: caixa medido nos 5% piores cenários (cauda de estresse).

## 2. Índice Herfindahl–Hirschman (HHI) e Entropia de Shannon
Mede o risco de concentração de receita entre canais (Lotes, Checkouts x402, Leilões P2P):
$$\text{HHI} = \sum_{i=1}^{n} s_i^2 \in (0,1], \qquad H_{\text{norm}} = -\frac{\sum_{i=1}^{n} s_i \ln s_i}{\ln n} \in [0,1]$$
- $\text{HHI} \le 0.25$: metrópole altamente diversificada.
- $\text{HHI} > 0.50$: alerta de concentração — expandir receitas recorrentes x402 e liquidez secundária.

## 3. Elasticidade-Preço Log-Linear & Reserva Ótima de Leilão (Vickrey)
$$Q(P) = Q_0 \left(\frac{P}{P_0}\right)^{-\varepsilon}$$
- O multiplicador de escassez sobe suavemente conforme a ocupação dos 12 lotes Gênesis cresce, ajustando o preço dinâmico recomendado e fixando a **reserva ótima de leilão P2P em 82%** do valor de mercado dinâmico.

## 4. Critério de Kelly Fracionado (Quarter-Kelly)
$$f^*_{\text{seguro}} = \min\left(0.15,\; 0.25 \cdot \frac{p b - q}{b}\right)$$
Garante matematicamente que **pelo menos 85% do caixa soberano permaneça intocável** como colchão de solvência e reserva de gás.

## 5. Controlador PID Urbano + Governança Quadrática
- **PID em Malha Fechada:** $u(t) = K_p (85 - \text{Score}_t) - K_d \cdot \Delta \text{Score}_t$. Traduz o erro de saúde da Cidade em modo operacional exato (`AGGRESSIVE_ACQUISITION_AND_X402_PUSH` → `BALANCED_GROWTH` → `STEADY_STATE_EXPANSION_SEASON_2`).
- **Governança Quadrática + Wilson 95%:** $W_q = \sqrt{v}$ impede dominação por spam/baleias; o limite inferior de Wilson a 95% + razão `Impacto / Complexidade` ranqueiam automaticamente cada sugestão de `/opinar` e `💡 Votes`.

