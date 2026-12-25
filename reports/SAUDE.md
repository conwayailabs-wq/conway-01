# Painel de Saúde Conway (`scripts/saude.ps1`)

Painel de verificação somente leitura implementado em [`scripts/saude.ps1`](../scripts/saude.ps1) com lógica pura de decisão em [`scripts/saude_logic.py`](../scripts/saude_logic.py) (testada em [`tests/test_saude_panel.py`](../tests/test_saude_panel.py)) e integrado ao deploy em [`scripts/go_live.ps1`](../scripts/go_live.ps1).

Formato da saída: `ID | OK/ALERTA/NAO_VERIFICADO | detalhe`.
A linha final `PRONTO` só é emitida quando há **0 `ALERTA`** e **0 `NAO_VERIFICADO`**. Qualquer `ALERTA` retorna código de saída diferente de zero (`1`).

---

## O que o painel COBRE

| ID | O que verifica | Regra de `ALERTA` |
| --- | --- | --- |
| `GIT_CLEAN` | Árvore git rastreada (`git diff` e staged) | Qualquer arquivo rastreado modificado/staged |
| `BACKEND_FRESH` | Processo escutando na porta `8000` vs último commit | Processo iniciado antes do último commit |
| `PORT_8000` | Porta `8000` (API FastAPI) em loopback | Sem listener ou exposta em `0.0.0.0`/`::` |
| `PORT_8788` | Porta `8788` (gateway) em loopback | Sem listener ou exposta em `0.0.0.0`/`::` |
| `PORT_8443` | Porta `8443` (signer) em loopback | Sem listener ou exposta em `0.0.0.0`/`::` |
| `PORT_3333_SAFE` | Porta `3333` (stratum P2Pool) | Exposta em `0.0.0.0` ou `::` |
| `TASK_SUPERVISOR` | Tarefa agendada `Supervisor` | Estado diferente de `Running` |
| `TASK_WATCHDOG` | Tarefa agendada `Watchdog` | Estado diferente de `Running` |
| `DISK_FREE` | Espaço livre no drive do repositório | `< 10%` livre |
| `RAM_FREE` | Memória física livre | `< 1,5 GB` livre |
| `LATENCY_LOCAL` | 3 medições de `/api/health`, `/api/stats`, `/api/x402/survival` em `127.0.0.1:8000` | Qualquer HTTP != 200 ou latência `> 5000 ms` |
| `LATENCY_PUBLIC` | 3 medições dos mesmos 3 endpoints em `https://conwayagent.net` | Qualquer HTTP != 200 ou latência `> 5000 ms` |
| `SURVIVAL_SANE` | Consistência de `/api/x402/survival` | `emancipated=true` com saldo `<= 0` ou `liquidity_source != "onchain"` |
| `STOREFRONT_CLEAN` | HTML público (`https://conwayagent.net/`) | Presença de `Visa`, `Apple Pay`, `cartorio_`, `:3334`, `27 SERVICES`, `ML-DSA-65+ML-KEM-768` ou `2035` em texto visível |
| `TELEGRAM_HEARTBEAT` | Campo `telegram_bot_health` em `/api/health` | Campo ausente ou `state != "FRESH"` |
| `GITLEAKS_CLEAN` | `gitleaks detect` com `reports/gitleaks-baseline.json` | Exit code != 0 (achados novos) |
| `BACKUP_FRESH` | Backup SQLite mais recente em `backups/` (`conway_agent_*.db`) | Ausente ou com idade `>= 26 h` |
| `VPS_NO_AGENT` | Serviço `conway-agent` na VPS via SSH `BatchMode=yes` | `conway-agent` com estado `active` na VPS |

---

## O que o painel NÃO cobre

1. **Verificações dependentes de rede/CIM dentro de sandbox restrito**: dentro do sandbox sem rede externa ou CIM (`Get-ScheduledTask`), `LATENCY_PUBLIC`, `SURVIVAL_SANE`, `STOREFRONT_CLEAN`, `TELEGRAM_HEARTBEAT`, `TASK_SUPERVISOR`, `TASK_WATCHDOG` e `VPS_NO_AGENT` são marcados honestamente como `NAO_VERIFICADO` e devem ser executados pelo dono fora do sandbox (`.\scripts\saude.ps1`).
2. **Checkout end-to-end real com pagamento on-chain**: o painel não executa compras reais nem assina transações x402 na Solana Mainnet.
3. **Integridade semântica profunda de `data/conway_agent.db`**: verifica apenas a idade do último backup em `backups/`, sem abrir `data/conway_agent.db` nem rodar `PRAGMA integrity_check` no banco vivo.
4. **Regras de Firewall do Windows e ACLs de disco/segredos**: checa se a porta `3333` está escutando em `0.0.0.0`, mas não audita regras do Windows Defender Firewall nem permissões NTFS em `.env`/`C:\conway-secrets\`.
5. **Estado de mineração P2Pool/Monero e saldo on-chain no Solscan**: não consulta explorers externos nem valida blocos/shares na rede Monero.
6. **Entrega real de mensagens no Telegram**: verifica apenas o heartbeat (`telegram_bot_health`) reportado por `/api/health`.

---

## SÓ O DONO PODE FAZER

1. **Reiniciar os serviços como Administrador** (`Supervisor`, `Watchdog`, FastAPI `:8000` e Signer `:8443` via `.\scripts\go_live.ps1 -Apply` em PowerShell elevado).
2. **Configurar o Firewall da porta `3333`** para garantir que não haja exposição externa indesejada em `0.0.0.0`.
3. **Limpeza de disco** (C: atualmente abaixo de 10% livres) removendo arquivos/logs/backups antigos excedentes com segurança.
4. **Configurar a chave SSH da VPS** (`ssh-copy-id` / `BatchMode=yes` para `138.124.86.95`) para destravar `VPS_NO_AGENT` sem senha interativa.
5. **Revogar chaves antigas** (tokens de API, chaves SSH antigas ou segredos rotacionados fora do repositório).
6. **Conferir a tesouraria na Solscan** diretamente on-chain para validar saldos, burns e locks do Jupiter.
7. **Comprar cada serviço x402 uma vez** em produção para validar o fluxo completo de pagamento e entrega.
8. **Rodar o painel completo fora do sandbox**:
   ```powershell
   .\scripts\saude.ps1
   ```

