# Runbook — Expondo a Vitrine do Agente (x402) para a Internet

## Publicação parcial observada — 2026-09-17

- Gateway em `127.0.0.1:8787`; aplicação administrativa em `127.0.0.1:8000`.
- Quick Tunnel instalado no diretório de ferramentas (`cloudflared` com assinatura válida).
- URL temporária: `https://gospel-artists-doll-created.trycloudflare.com`.
- Apresentação: `/.well-known/agent-card.json` retornou JSON HTTP 200; `/admin`, `/api/status` e `/docs` retornaram 403. A ferramenta web também confirmou o manifesto e o 403 de `/admin`.
- **Somente descoberta**: `GATEWAY_PAID_ROUTES_ENABLED=false` (padrão). Contratação e consulta de resultados retornam 403. O manifesto do upstream ainda anuncia `paidWork`; isso NÃO indica disponibilidade comercial.
- Antes de liberar pedidos: validar pagamento (destinatário, ativo, valor, vínculo ao pedido), autorização de resultados e entrega de ponta a ponta.
- Processos iniciados nesta sessão: gateway PID 29700; túnel PID 30272. Não são serviços persistentes e não há garantia de uptime; a URL muda ao recriar o Quick Tunnel.
- Logs: `./scratch/cloudflared_live.err.log` e `./scratch/public_gateway_live.err.log`.
- A aplicação principal não foi reiniciada nesta publicação. Não houve teste com pagamento real.

As orientações abaixo continuam sendo critérios para liberar a **contratação**, não para a descoberta parcial acima.

## Ativação da cadeia de receita — 2026-09-18

Operador autorizou ligar o canal. Estado aplicado no `.secrets/.env` (segredos,
não versionado) e validado nesta data:

- `GATEWAY_ENABLED=true` + `GATEWAY_PAID_ROUTES_ENABLED=true` — gateway em
  `DISCOVERY+PAYMENT` (log de startup), loopback `127.0.0.1:8787`, allowlist de
  4 rotas. `ALLOW_PUBLIC_BIND` **permanece `false`**: quem recebe o túnel é o
  gateway, nunca o app administrativo (regra de ouro).
- `WORK_FULFILLMENT_ENABLED=true` — ordens pagas viram trabalho entregue pelo
  loop de autonomia, com inferência local (Ollama em `127.0.0.1:11434`).
- `ARBITRAGE_AUTO_EXECUTE=true` com `ARBITRAGE_MAX_SOL_PER_TRADE=0.002` —
  cap reserve-aware: a carteira tem ~0.012 SOL e `GAS_MIN_RESERVE_SOL=0.01`,
  então o próprio scanner recusa notional acima de ~0.0023 e o gate de lucro
  líquido (gas + slippage + 10 bps) impede trade no prejuízo.

Validação observada:

- `python scripts/storefront_probe.py http://127.0.0.1:8787` → **4/4,
  `buyable: true`**.
- `python scripts/storefront_probe.py https://<túnel>` → **4/4,
  `buyable: true`** de fora da máquina.
- `/admin`, `/docs`, `/api/status`, `/api/audit/logs`,
  `/api/economy/creator-goal`, `/api/wallets` pelo túnel → **403**.
- Primeiro contato sem `X-Order-Key` → **402** com preço, `payTo` e o header a
  gerar; nenhuma ordem criada.

### Bug de funil corrigido nesta ativação

O probe reportava `2/4` num funil sadio. Duas causas, ambas de contrato:

1. **`POST /api/x402/work` exigia `X-Order-Key` e respondia 400 sem detalhe
   acionável** para um cliente de primeiro contato (sem preço, sem `payTo`, sem
   protocolo) — um dead end: nenhum cliente externo conseguiria descobrir como
   comprar. Agora responde **402** com `accepts[]` e `orderKeyRequired`
   (a exigência continua: sem chave não existe ordem e o memo vinculante só é
   emitido com a chave).
2. **O agent-card era mudo** sobre o header obrigatório e sobre os `kind`
   vendáveis. Passou a anunciar `requestHeaders` + `pricing.kinds` (tarifário
   em fonte única, `api/routes_x402.TARIFFS`).

O `scripts/storefront_probe.py` também passou a se comportar como cliente real
(gera `X-Order-Key`, usa um `kind` do tarifário) e a anexar a mensagem do
servidor no `hint` — é isso que faz um funil quebrado se explicar sozinho.

### Uptime do gateway (implementado nesta ativação)

O gateway era iniciado à mão: se ele morresse — ou a máquina reiniciasse — todas
as rotas pagas ficavam inalcançáveis enquanto `/api/health` continuava
respondendo 200. É exatamente o ponto cego que escondeu o apagão de 8 dias do
signer (`:8443`). Agora, com `GATEWAY_ENABLED=true`, o `scripts/watchdog.py`
supervisiona o gateway igual ao servidor e ao signer:

- sonda uma rota **da allowlist** (`/.well-known/agent-card.json`) a cada ciclo;
- um 403/404 conta como **vivo** (política funcionando não é queda); só erro de
  transporte ou 5xx significam DOWN;
- ao cair: mata processo zumbi, libera a porta, sobe `scripts/run_gateway.py`
  destacado e espera até 90s pela recuperação;
- não há gate de saldo para o gateway (ele nunca assina nem gasta: só intermedeia
  requisições já precificadas), então carteira pobre não deixa a vitrine escura.

Prova observada em 2026-09-18 (queda provocada de propósito):

```
04:30:42 GATEWAY DOWN — restarting public storefront (:8787); paid routes are unreachable until it is up
04:31:02 GATEWAY RECOVERED — serving on 127.0.0.1:8787
```

Depois da recuperação automática: probe local 4/4 e probe público 4/4
(`buyable: true`). Cobertura: 12 testes em `tests/test_watchdog.py`.

O túnel (cloudflared) continua sendo responsabilidade do operador: um Quick
Tunnel não é serviço persistente.

### Pendências que só o operador resolve

- **URL estável**: Quick Tunnel muda de endereço a cada recriação; reputação
  x402 exige domínio fixo (Cloudflare conta própria / ngrok reservado).
- **Registro em diretórios**: submeter a URL aos registries de agent-card
  (ver Passo 3) — requer conta nos diretórios.
- **Demanda**: a ativação torna a receita *possível*; ela não cria clientes.
  Até o momento **não houve nenhuma ordem paga real** (o `work_orders` só tem
  ordens de teste), e o contrato de aluguel (`RENTAL_DAILY_USDC=166.67`) segue
  atrás (`BEHIND`) com ~27 dias de graça.


**Objetivo:** publicar uma vitrine isolada da aplicação administrativa.
Os componentes de catálogo, pagamento e entrega existem, mas a prontidão pública
exige validação do fluxo completo, privacidade das ordens e isolamento de rotas.
Escutar em loopback não prova ausência de túneis ou proxies externos.

## Regra de ouro (segurança)

**Publicação bloqueada até existir um gateway com lista explícita de rotas.**
Não abrir o bind para `0.0.0.0`, não liberar portas no firewall e não apontar
um túnel diretamente para a aplicação administrativa na porta 8000.
`ALLOW_PUBLIC_BIND` não constitui um controle de acesso às rotas.

Um túnel reverso publica tudo que seu upstream atende. `REQUIRE_OPERATOR_AUTH`
pode exigir credenciais, mas NÃO mantém essas rotas no loopback. HTTPS protege
apenas os trechos onde TLS está efetivamente configurado; não cria isolamento.

O gateway deverá permitir somente os métodos e caminhos necessários:
- `GET /.well-known/agent-card.json`
- `GET /api/x402/payto`
- `POST /api/x402/work`
- `GET /api/x402/work/{order_id}` (revisar autorização de leitura do resultado)

Todos os demais caminhos/métodos devem ser negados, incluindo painel,
controles de operador, documentação interativa e assinatura. Antes de publicar,
validar limites de requisição, autenticação/autorização, privacidade das ordens
e entrega real em ambiente isolado. O gateway ainda precisa ser implementado e
validado; os comandos abaixo são referências, não instruções prontas de deploy.

## Passo 1 — Preparar o gateway antes de escolher o túnel

Não executar publicação neste estado. Primeiro implementar e testar o gateway
restrito descrito acima, em uma porta separada da aplicação administrativa.
Só depois configurar Cloudflare ou ngrok para esse gateway, nunca diretamente
para a porta 8000. Uma URL fixa exige a configuração apropriada de conta/domínio;
um túnel temporário não comprova prontidão para receber clientes pagantes.

## Passo 2 — Validar a vitrine com o probe

Com o túnel de pé:
```
python scripts/storefront_probe.py https://<url-do-tunel>
```
Espera-se `buyable: true` com 4/4 checks:
1. `agent_card_discovery` — manifesto acessível
2. `payto_requirements` — requisitos de pagamento disponíveis
3. `unpaid_post_rejected_402` — pedido sem pagamento rejeitado
4. `fake_payment_rejected_402` — assinatura inválida de teste rejeitada

Esses checks não comprovam pagamento válido, entrega, privacidade ou ausência de
outras falhas. `buyable: true` é o nome do campo do probe, não certificação de
prontidão. Validar o ciclo completo separadamente antes de aceitar clientes.

O resultado é gravado como memória EPISODIC (`storefront_probe`) + evento de
auditoria (`STOREFRONT_PROBE`) — o income-learner enxerga a mudança de canal.

## Passo 3 — Registrar a URL nos diretórios de agentes x402

Submeter a URL do túnel aos diretórios/registries que indexam agent-cards
(x402 agent registries, llms.txt hubs). É o equivalente on-chain de "anúncio":
a partir daí, clientes automáticos descobrem a vitrine e começam a pingar.

## Passo 4 — Manter o uptime (reputação de máquina)

- O `watchdog.py` já reinicia o par uvicorn+worker se morrer.
- O túnel deve ser reiniciado junto (mesma task do watchdog ou serviço separado).
- Para x402, **uptime é reputação**: cada minuto fora é receita perdida e
  confiança destruída. Monitorar com o próprio probe em cron:
  `python scripts/storefront_probe.py <url>` a cada 15 min (fail = alerta).

## Checklist final

- [✓] **Gateway implementado e testado** (`scripts/public_gateway.py` + `scripts/run_gateway.py`): allowlist-only reverse proxy (:8787 → :8000), 4 routes, tudo não-listado → 403 sem contatar upstream, headers de auth/cookie dropados, body cap 64KB, rate-limit 60/min/IP. Cobertura: `tests/test_public_gateway.py` (7 tests) + `tests/test_proposal_policy_diagnostics.py` (fail-closed defaults).
- [✓] Servidor vivo em `127.0.0.1:8000` (uvicorn via `main.py` / watchdog)
- [✓] Loop de autonomia ligado (`AUTONOMY_ENABLED=true`) — é ele quem entrega
- [✓] `WORK_FULFILLMENT_ENABLED=true` — ordens pagas viram trabalho entregue
- [✓] Túnel apontando somente para o gateway (:8787), nunca diretamente para a porta 8000
- [~] Pagamento, entrega e privacidade das ordens: funil (402/quote/chave) e
      mecânica de entrega/privacidade cobertos por testes e validados no ar;
      **ainda não houve nenhuma ordem paga real** — o ciclo com dinheiro real
      só se prova no primeiro cliente pagante
- [✓] Probe 4/4 `buyable: true` contra a URL pública
- [ ] URL registrada em pelo menos 1 diretório de agentes x402 (requer conta no diretório)
