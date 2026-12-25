# API Security & FastAPI Endpoint Hardening

## 1. OWASP API Security Top 10 Mapping for Conway-01

### API1:2023 - Broken Object Level Authorization (BOLA / IDOR)
- **Risk**: Client querying an arbitrary order, task, or payment receipt.
- **Defense**: Order token hashing and client secret validation (`payment_service/work_orders.py`). Orders can only be fetched with the client-generated `X-Order-Key` or operator token.

### API2:2023 - Broken Authentication
- **Risk**: Attacker brute-forcing operator endpoints (`/api/control/*`, `/api/admin/*`).
- **Defense**: Constant-time HMAC comparison via `hmac.compare_digest()` in `security/auth.py:require_operator`. No timing side-channels. If `OPERATOR_TOKEN` is not configured, endpoints fail-closed with 503 Service Unavailable.

### API3:2023 - Broken Object Property Level Authorization
- **Risk**: Mass assignment where incoming JSON overrides internal state fields (`status`, `is_paused`, `is_killed`).
- **Defense**: Strict Pydantic models with `extra = "forbid"` and explicit schema definitions in `models.py`.

### API4:2023 - Unrestricted Resource Consumption
- **Risk**: Flooding endpoints with multi-megabyte payloads or high request rates to exhaust CPU/memory.
- **Defense**: In-process `RateLimitMiddleware` with sliding window tokens; reverse-proxy payload limits capped at 1 MB; timeout enforcement on all downstream RPC calls.

### API5:2023 - Broken Function Level Authorization
- **Risk**: Unauthenticated callers triggering administrative actions (`reset_agent`, `reconcile_wallets`).
- **Defense**: FastAPI dependency injection enforcing `Depends(require_operator)` on all state-mutating management routers.

### API7:2023 - Server Side Request Forgery
- **Risk**: Cognitive research skills or webhook handlers reaching internal RPC ports (Monero `:18081`, Ollama `:11434`, Signer `:8443`).
- **Defense**: DNS and IP parsing blocks all loopback (`127.0.0.0/8`, `::1`) and RFC 1918 private subnets (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`).
