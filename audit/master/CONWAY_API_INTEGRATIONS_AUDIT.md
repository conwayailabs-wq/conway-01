# CONWAY-01 — AUDITORIA DE APIS, INTEGRAÇÕES E SERVIÇOS EXTERNOS

**Módulos Analisados:** `main.py`, `scripts/public_gateway.py`, `scripts/run_gateway.py`, `api/routes_control.py`, `api/routes_storefront_api.py`, `api/routes_catalog.py`

## 1. Superfície de Exposição e Roteamento
- **171 rotas FastAPI** inspecionadas em `api/` + `main.py`.
- **Gateway Público (`scripts/public_gateway.py:33-90`)**:
  - Escuta apenas em loopback (`127.0.0.1:8787` / `:8788`), encaminha apenas rotas em `_ALLOWED_EXACT` e `_PUBLIC_GET_PREFIXES`, bloqueia `Authorization`/cookies, limita corpo em `64 KB` (`GATEWAY_MAX_BODY=65536`) e aplica rate limit (`240 req/min` por IP).
  - Tudo fora da allowlist recebe `403` sem tocar o upstream (`127.0.0.1:8000`).
- **Controle Administrativo (`api/routes_control.py:8`)**: `router = APIRouter(dependencies=[Depends(require_operator)])` protege todas as rotas de controle, com `require_admin` adicional em `/api/kill`.

## 2. Problemas Identificados
1. **Probe de Startup em `scripts/run_gateway.py:56`**: Usa `urllib.request.urlopen(f"{upstream}{path}", timeout=timeout_s)` direto (embora apenas contra `GATEWAY_UPSTREAM` local, padrozinar com `urlopen_no_redirect` mantém consistência SAST).
2. **Rotas `POST` Públicas vs Autenticadas**: Rotas `POST /api/cri/sessions`, `POST /api/livestream/chat` e `POST /api/x402/...` devem manter validação estrita de payload e rate limit para evitar abuso de CPU do Ollama ou spam de DB.

## 3. Recomendações
- Garantir `RateLimitMiddleware` ativo com limites específicos para endpoints `POST` abertos no gateway.
- Padronizar timeouts explícitos e `urlopen_no_redirect` em todos os clientes HTTP restantes (`run_gateway.py`).
