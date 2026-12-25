# CONWAY-01 — AUDITORIA DE MINERAÇÃO MONERO

**Módulos Analisados:** `scripts/conway_supervisor.ps1`, `miner_onboarding/stratum_proxy.py`

## 1. Integração Atual no Ambiente
- **Nó Monero (`monerod.exe` em `:18081/:18083`)**: Gerenciado por `scripts/conway_supervisor.ps1:73-96` com `--prune-blockchain --sync-pruned-blocks` e prioridade de processo forçada para `BelowNormal` (linha 81) para proteger CPU/IO do FastAPI e Ollama.
- **XMRig (`xmrig.exe`)**:
  - Durante sincronização do `monerod` (`$isMoneroSynced = $false`): roda com `-t 1 --cpu-priority=0 --randomx-mode=light` (~256 MB RAM) apontando para `gulf.moneroocean.stream:10001`.
  - Após sincronização 100%: migra automaticamente para P2Pool Mini local (`127.0.0.1:3333`) com `-t 2 --randomx-mode=auto --cpu-priority=0`.
- **Stratum Onboarding Proxy (`miner_onboarding/stratum_proxy.py`)**: Escuta em `:3334`, encaminha para P2Pool `:3333` e contabiliza shares para quitação de onboarding de máquinas externas.

## 2. Riscos de Concorrência e Desempenho (16 GB RAM, Ryzen 5)
1. **Transição Pós-Sync (100%)**: Quando `monerod` atingir 100%, `conway_supervisor.ps1:106-112` iniciará `p2pool.exe` (~2+ GB RAM) e `xmrig` mudará para `--randomx-mode=auto` (dataset ~2+ GB RAM) + `-t 2`. Em 16 GB RAM compartilhados com Windows 11, Ollama (`llama3.2:1b`), FastAPI e `monerod` LMDB, a pressão de memória aumentará significativamente.
2. **Sem Limite de Payload por Linha em `stratum_proxy.py:38`**: `await self.reader.readline()` não impõe `limit` explícito no buffer de entrada para conexões TCP em `:3334`.

## 3. Recomendações (Sem Alterar Minerador Ativo)
- Monitorar consumo de RAM livre (`logs/supervisor.log`) no momento da transição automática para P2Pool.
- Em revisão futura autorizada, adicionar validação de tamanho máximo de linha JSON no `StratumClientSession.handle()` para prevenir exaustão de memória por clientes `:3334`.
