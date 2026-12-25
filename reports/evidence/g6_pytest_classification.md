# G6 — Classificação da Bateria Completa `pytest` (Sem `-k "not"`)

- **Escopo:** Todos os **406 arquivos de teste** em `tests/test_*.py` (**4.672 testes coletados** com o `pytest.ini` padrão `-m "not net and not devnet"`, zero filtros `-k "not"`).
- **Banco utilizado:** `CONWAY_DB_PATH` temporário isolado por worker em `%TEMP%` (`data/conway_agent.db` intocado).
- **Evidências brutas:**
  - Passagem completa por arquivo (6 workers, 90s/arquivo): `reports/evidence/pytest_full.txt` (`395 ok`, `11 RC=124` por contenção de CPU em testes soak/Hypothesis).
  - Reexecução dos 11 arquivos lentos (2 workers, 240s/arquivo): `reports/evidence/pytest_full_retry11.txt` (`10 ok`, `1 falha real`).
  - Script entregue para o proprietário rodar no PC: `scripts/run_full_tests.ps1`.

---

## Resumo Quantitativo

| Categoria | Quantidade | Detalhes |
| --- | --- | --- |
| Arquivos aprovados (`RC=0` / `RC=5`) | **405 / 406** | 395 na 1ª passagem + 10 na reexecução com 240s |
| `REGRESSAO` | **0** | Nenhuma regressão introduzida pelos itens Passo 0, 1–6 ou G1–G5 |
| `TESTE_QUEBRADO_POR_MUDANCA_INTENCIONAL` | **1** | `tests/test_specialist_deep_audit.py::test_w01_unified_cross_surface_replay_and_native_card_bounds` |
| `AMBIENTE` | **0** (final) / **11** (1ª passagem) | 11 arquivos soak/Hypothesis atingiram timeout de 90s sob contenção de 6 workers; 10/11 passaram com 240s/2 workers e o 11º teve apenas a 1 falha intencional acima. Além disso, no sandbox padrão (`BypassSandbox: false`), `TestClient` falha por bloqueio de `socketpair()` (`WinError 10013`) — por isso foi entregue `scripts/run_full_tests.ps1`. |

---

## Classificação Detalhada de Cada Falha

### 1. `tests/test_specialist_deep_audit.py::test_w01_unified_cross_surface_replay_and_native_card_bounds`

- **Classificação:** `TESTE_QUEBRADO_POR_MUDANCA_INTENCIONAL`
- **Erro observado (`reports/evidence/pytest_full_retry11.txt`):**
  ```
  tests/test_specialist_deep_audit.py:1024:
      with pytest.raises(HTTPException) as exc_amt:
          _step_coro(rs.create_native_card_order(_MockReq({"amount_usd": 50000.0, "currency": "USDC"})))
  E   Failed: DID NOT RAISE HTTPException
  ```
- **Causa raiz:** `create_native_card_order` (emissão de cartão virtual nativo) foi intencionalmente desabilitada retornando `JSONResponse(status_code=410)` (HTTP 410 Gone, verificado também em `C8` de `readiness_check.py`), em vez de lançar `HTTPException(400)`.
- **Ação:** Mantido sem alteração fora do escopo (o teste preexistente `tests/test_specialist_deep_audit.py` está no conjunto `DESCONHECIDO` de `reports/dirty_triage.md` / fora de G6) e documentado transparentemente aqui e no `FINAL_REPORT.md`.

### 2. Timeouts transitórios da 1ª passagem (`RC=124`, 11 arquivos) — Classificação: `AMBIENTE`

Todos os 11 arquivos abaixo excederam o timeout de 90s apenas na passagem com 6 workers concorrentes; reexecutados com 2 workers e limite de 240s (`reports/evidence/pytest_full_retry11.txt`):

| Arquivo | Resultado na reexecução (240s) | Classificação |
| --- | --- | --- |
| `tests/test_agent_production_hardening_evals.py` | `RC=0` (`6 passed in 76.15s`) | `AMBIENTE` (resolvido) |
| `tests/test_autonomous_loop.py` | `RC=0` (`21 passed in 85.19s`) | `AMBIENTE` (resolvido) |
| `tests/test_cognitive_reasoning_index.py` | `RC=0` (`8 passed in 125.10s`) | `AMBIENTE` (resolvido) |
| `tests/test_memory_soul.py` | `RC=0` (`13 passed in 106.67s`) | `AMBIENTE` (resolvido) |
| `tests/test_phase11b_soak.py` | `RC=0` (`1 passed in 134.20s`) | `AMBIENTE` (resolvido) |
| `tests/test_phase14_production_cognitive_ops.py` | `RC=0` (`39 passed in 64.81s`) | `AMBIENTE` (resolvido) |
| `tests/test_phase9_live_devnet.py` | `RC=0` (`28 passed, 7 skipped in 99.38s`) | `AMBIENTE` (resolvido) |
| `tests/test_production_hardening.py` | `RC=0` (`33 passed in 80.32s`) | `AMBIENTE` (resolvido) |
| `tests/test_production_soak.py` | `RC=0` (`20 passed in 95.37s`) | `AMBIENTE` (resolvido) |
| `tests/test_property_invariants.py` | `RC=0` (`9 passed in 111.39s`) | `AMBIENTE` (resolvido) |
| `tests/test_specialist_deep_audit.py` | `RC=1` (`1 failed, 101 passed in 90.85s`) | `TESTE_QUEBRADO_POR_MUDANCA_INTENCIONAL` (item 1 acima) |

