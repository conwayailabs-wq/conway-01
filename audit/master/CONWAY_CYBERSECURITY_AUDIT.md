# CONWAY-01 — AUDITORIA DE CIBERSEGURANÇA

**Módulos Analisados:** `security/`, `api/`, `payment_service/`, `agent_core/policy_engine.py`, `agent_core/injection_defense.py`, `scripts/public_gateway.py`

## 1. Controles Existentes Validados
- **Autenticação (`security/auth.py:8-22`)**: `require_operator` usa `hmac.compare_digest` (tempo constante) e falha fechado (`503`) se `OPERATOR_TOKEN` estiver vazio.
- **Defesa contra Prompt Injection (`security/injection_defense.py`, `agent_core/injection_defense.py`)**: Bloqueia regex de jailbreak, tokens de controle (`<system>`, `<<SYS>>`, `<|im_start|>`) e argumentos perigosos na fronteira de `execute_tool()`.
- **Proteção SSRF (`security/network.py:323-431`)**: `is_internal_network_url()` resolve DNS e bloqueia RFC-1918, loopback, link-local e NAT64; `urlopen_no_redirect()` recusa qualquer `3xx`.
- **Cyber Defense Skill**: Integrada na branch `security/conway-cyber-defense-skill` (`consult_cyber_defense`, `triage_vulnerability`, `validate_prompt_safety`) com risco `LOW`.

## 2. Achados SAST (AST + Bandit 1.9.4)
- **AST (219 arquivos)**: `0` usos de `eval()`, `exec()`, `pickle.loads()`, `os.system()` ou `shell=True`.
- **Git Secrets (`git ls-files`)**: `0` chaves privadas ou `.env` rastreados.
- **Bandit `B310` (4 ocorrências Medium)**: `urllib.request.urlopen` em `payment_service/x402_buyer.py:171,210` e `api/routes_storefront_api.py:56,93` — já remediado para `urlopen_no_redirect` na branch `security/conway-cyber-defense-skill`.
- **Bandit `B608` (6 ocorrências Medium)**: f-strings SQL em `api/routes_cognitive.py:312,314`, `api/routes_economy.py:182,193,220`, `api/storefront_page.py:124` (inspeção manual em `routes_economy.py` confirma uso de constantes internas `_invoice_asset_sql`, não input do usuário).

## 3. Riscos Remanescentes
1. **ACL de Chave no Windows**: `scripts/setup_signer_acl.ps1` ainda pendente de execução como Administrador (`3 xfailed` em `tests/test_signer_key_acl.py`).
2. **DNS Rebinding / SSRF em `x402_buyer.py`**: `_is_public_https_url()` valida literais IP, mas não resolve DNS via `is_internal_network_url()`.
3. **Header `Access-Control-Allow-Origin: *`**: Presente em `CARD_HEADERS` (`api/routes_x402.py:32`) — aceitável apenas para endpoints públicos de descoberta read-only, devendo permanecer restrito a rotas não autenticadas.
