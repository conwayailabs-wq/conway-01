import base64
import hmac
import ipaddress
import json
import logging
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from solders.keypair import Keypair
from solders.transaction import VersionedTransaction

# =========================================================================
# ⚠️ AVISO DE SEGURANÇA MÁXIMA ⚠️
# Este é o Servidor Assinador Remoto (Remote Signer).
# Ele é o ÚNICO componente que deve ter acesso à Chave Privada da Mainnet.
# NUNCA rode este script na mesma máquina que o agente se estiver na nuvem.
# Rode isso em um servidor blindado, isolado, e exponha apenas via HTTPS.
#
# SEGURANÇA: a chave privada NUNCA fica hardcoded neste arquivo.
# Ela é carregada EXCLUSIVAMENTE da variável de ambiente SIGNER_PRIVATE_KEY_B64
# (base64 de 64 bytes) ou de um arquivo apontado por SIGNER_KEY_FILE.
#
# FORENSE 2026-09-14 (auditoria sênior, P0-1): este servidor era um oráculo
# de assinatura SEM AUTENTICAÇÃO, escutando em 0.0.0.0. Qualquer processo na
# rede local podia pedir assinaturas. Agora:
#   1. Autenticação Bearer OBRIGATÓRIA (SIGNER_AUTH_TOKEN). Sem o token
#      configurado o servidor RECUSA INICIAR, a menos que
#      SIGNER_ALLOW_NO_AUTH=true seja definido explicitamente (loopback dev).
#   2. Bind restrito a IP loopback IPv4; binds de rede são recusados antes
#      de qualquer credencial ser carregada. Acesso remoto exige proxy HTTPS separado.
#   3. Comparação constant-time do token, corpo limitado a 64 KiB,
#      apenas POST /, e rate limit simples por IP.
# =========================================================================

import os
import pathlib
import sys

MAX_BODY_BYTES = 64 * 1024
RATE_LIMIT_WINDOW_S = 10.0
RATE_LIMIT_MAX_REQS = 30

# ---------------------------------------------------------------------------
# CONFIG BOOTSTRAP — forensic 2026-09-17 ("connection refused" em :8443)
# The signer is a separate trust boundary. Never load the agent repository's
# .secrets/.env here: signer policy and replay-store locations must come from
# the signer-owned service environment, while the key/token are resolved only
# from that environment or canonical CONWAY_SECRETS_DIR files.
# Missing signer control-plane configuration intentionally leaves signing closed.


def _secrets_dir() -> pathlib.Path:
    """Diretório canônico com signer.key / signer_auth_token (uso do operador)."""
    return pathlib.Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets")


def _token_file_value() -> str:
    """Token do arquivo canônico, ou '' — somente leitura, best-effort."""
    try:
        return (_secrets_dir() / "signer_auth_token").read_text(
            encoding="utf-8"
        ).strip()
    except OSError:
        return ""


def _resolve_auth_token():
    """(token, origem). O arquivo é canônico; o env é sinônimo/override.

    MAINNET_SIGNER_TOKEN é aceito como sinônimo de SIGNER_AUTH_TOKEN: é o
    MESMO segredo que o cliente (security/remote_signer.py) envia como bearer,
    então aceitar qualquer um dos dois elimina uma armadilha de drift. Se os
    dois existirem e DIFERIREM não adivinhamos: o env vence e gritamos o drift.
    """
    env_token = (os.getenv("SIGNER_AUTH_TOKEN") or "").strip() or (
        os.getenv("MAINNET_SIGNER_TOKEN") or ""
    ).strip()
    file_token = _token_file_value()
    if env_token and file_token and env_token != file_token:
        # Hardening step 1: never log any part of a token (was a 6-char prefix).
        logging.error(
            "DRIFT: o token do ENV difere do arquivo %s. "
            "O ENV vence; rotacione os dois para convergir.",
            _secrets_dir() / "signer_auth_token",
        )
        return env_token, "env (com drift vs arquivo)"
    if env_token:
        return env_token, "env"
    if file_token:
        return file_token, f"arquivo {_secrets_dir() / 'signer_auth_token'}"
    return "", ""


def _load_auth_token() -> str:
    token, src = _resolve_auth_token()
    if token:
        logging.info("Token de auth resolvido via %s", src)
        return token
    if (os.getenv("SIGNER_ALLOW_NO_AUTH") or "").lower() == "true":
        logging.warning(
            "SIGNER_ALLOW_NO_AUTH=true: signer SEM autenticação. "
            "Aceitável SOMENTE para teste local em loopback."
        )
        return ""
    raise ValueError(
        "ERRO FATAL: nenhum token de autenticação encontrado. O signer recusa "
        "iniciar sem autenticação (foi um oráculo de assinatura aberto — P0-1 "
        "da auditoria 2026-09-14). Defina SIGNER_AUTH_TOKEN no ambiente, ou "
        f"crie {_secrets_dir()}\\signer_auth_token (o script "
        "scripts/start_mainnet_signer.ps1 faz isso), ou use "
        "SIGNER_ALLOW_NO_AUTH=true apenas para teste local."
    )


_AUTH_TOKEN = ""
_RATE: dict = {}


def _rate_limited(ip: str) -> bool:
    now = time.time()
    if ip not in _RATE and len(_RATE) >= 500:
        stale_ips = [k for k, ts in _RATE.items() if not any(now - t < RATE_LIMIT_WINDOW_S for t in ts)]
        for k in stale_ips:
            del _RATE[k]
        if len(_RATE) >= 500:
            del _RATE[next(iter(_RATE))]
    hits = [t for t in _RATE.get(ip, []) if now - t < RATE_LIMIT_WINDOW_S]
    hits.append(now)
    _RATE[ip] = hits
    return len(hits) > RATE_LIMIT_MAX_REQS

def _canonical_key_file() -> pathlib.Path:
    """Chave canônica do operador: SIGNER_KEY_FILE explícito ou o padrão real."""
    explicit = (os.getenv("SIGNER_KEY_FILE") or "").strip().strip("'\"")
    if explicit:
        return pathlib.Path(explicit).expanduser()
    return _secrets_dir() / "signer.key"


def _load_private_bytes() -> bytes:
    """Load signer private key from env/file. Fail-closed: raises if missing."""
    b64 = (os.getenv("SIGNER_PRIVATE_KEY_B64") or "").strip().strip("'\"")
    if not b64:
        key_file = _canonical_key_file()
        if key_file.is_file():
            b64 = key_file.read_text(encoding="utf-8").strip().strip("'\"")
    if not b64:
        raise ValueError(
            f"ERRO FATAL: nenhuma chave do signer encontrada. Esperado "
            f"SIGNER_PRIVATE_KEY_B64 no ambiente, SIGNER_KEY_FILE, ou o "
            f"arquivo canônico {_canonical_key_file()}. "
            f"Gere com: python scripts/generate_mainnet_keypair.py"
        )
    raw = base64.b64decode(b64)
    if len(raw) != 64:
        raise ValueError(
            f"ERRO FATAL: chave do signer inválida ({len(raw)} bytes, esperado 64)."
        )
    return raw


def get_keypair():
    raw = _load_private_bytes()
    return Keypair.from_bytes(raw)

# ---------------------------------------------------------------------------
# HARDENING STEP 1 (2026-09-28): independent signer-side barrier.
# Every request must pass, IN THIS PROCESS: auth -> rate limit -> envelope
# (operation_id/operation_type/approvals) -> transaction inspection -> policy
# -> independent multisig -> replay reservation -> sign. Any failure -> reject.
# Signing needs ALL of: policy file (signing_enabled), replay DB, ACL-hardened
# key, auth, valid metadata matching the decoded tx (see signing_gate).
# ---------------------------------------------------------------------------
from dataclasses import dataclass as _dataclass
from typing import Any as _Any, Callable as _Callable, Mapping as _Mapping, Optional as _Optional, Tuple as _Tuple

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
from security import signer_policy as _policy  # noqa: E402  (signer-side policy scaffolding)
from security import pq_transport as _pq  # noqa: E402


@_dataclass
class SignerDeps:
    """Everything the request pipeline needs. Tests inject fakes; the real
    server builds these in run(). A missing piece is a REJECT, never an allow.
    `key_acl_ok` defaults to False: without a positive ACL check nothing is signed."""

    auth_token: str
    load_policy: _Callable[[], "_policy.SignerPolicyConfig"]
    replay_store: _Optional["_policy.ReplayStore"]
    load_keypair: _Callable[[], _Any]
    rate_limited: _Callable[[str], bool] = _rate_limited
    key_acl_ok: _Callable[[], bool] = lambda: False
    pq_identity: _Optional[_Mapping[str, _Any]] = None
    pq_transport_required: bool = False
    pq_nonce_cache: _Optional[_pq.PQNonceReplayCache] = None


def _json(code: int, obj: dict) -> _Tuple[int, bytes]:
    return code, json.dumps(obj).encode("utf-8")


def sign_message_bytes(kp, message_bytes: bytes) -> bytes:
    """Sign the exact on-wire message bytes (V0 already includes the 0x80 prefix)."""
    return bytes(kp.sign_message(message_bytes))


def _truthy(check: _Callable[[], bool]) -> bool:
    try:
        return check() is True
    except Exception:  # noqa: BLE001 - a failing check is a closed gate
        return False


def _mark(store, fingerprint: str, state: str, detail: str) -> None:
    """Best-effort state change on an error path (the response is a reject anyway)."""
    try:
        store.transition(fingerprint, state, detail=detail)
    except Exception:  # noqa: BLE001
        logging.error("Replay state %s nao registrado para %s", state, fingerprint)


def _process_report(params, deps: SignerDeps) -> _Tuple[int, bytes]:
    """Client reports what happened AFTER signing (BROADCAST / EXPIRED /
    UNKNOWN_RECOVERY). It can only move an operation forward to a terminal or
    halting state; it can never make anything signable again."""
    if deps.replay_store is None:
        return _json(503, {"error": "replay store unavailable"})
    try:
        p = params[0]
        op_id, fp, outcome = str(p["operation_id"]), str(p["fingerprint"]).lower(), str(p["outcome"])
    except Exception:  # noqa: BLE001
        return _json(400, {"error": "malformed request"})
    if outcome not in _policy.CLIENT_REPORTABLE:
        return _json(400, {"error": "outcome not reportable"})
    try:
        deps.replay_store.transition(fp, outcome, operation_id=op_id, detail="client report")
    except _policy.InvalidTransition:
        return _json(409, {"error": "invalid state transition"})
    except Exception:  # noqa: BLE001
        return _json(503, {"error": "replay store unavailable"})
    logging.info("Estado registrado: operation=%s fingerprint=%s state=%s", op_id, fp, outcome)
    return _json(200, {"jsonrpc": "2.0", "result": {"state": outcome}})


def process_sign_request(
    headers: _Mapping[str, str],
    body: bytes,
    client_ip: str,
    deps: SignerDeps,
    path: str = "/",
    _from_pq_envelope: bool = False,
) -> _Tuple[int, bytes]:
    """Pure request pipeline -> (http_status, json_body). Never logs secrets or tx bytes.

    auth -> rate limit -> (optional CONWAY-PQ-RPC-V1 hybrid decrypt) ->
    envelope + strict metadata -> transaction inspection -> policy (claims vs
    decoded tx, allowlists, limits, multisig) -> signing gate
    (policy/replay/ACL/auth) -> replay reservation (PREPARED) -> sign ->
    SIGNED committed -> signature returned. Any failure -> reject."""
    # 1. authentication config + rate limit before token compare/logging (anti-brute-force / log-flood)
    if not deps.auth_token:
        return _json(503, {"error": "signer auth not configured"})
    if not _from_pq_envelope and deps.rate_limited(client_ip):
        return _json(429, {"error": "rate limited"})
    auth_header = next(
        (v for k, v in headers.items() if str(k).lower() == "authorization"),
        "",
    )
    presented = str(auth_header or "").encode()
    if not hmac.compare_digest(presented, f"Bearer {deps.auth_token}".encode()):
        logging.warning("POST recusado: autenticacao invalida (%s)", client_ip)
        return _json(401, {"error": "unauthorized"})
    # 2. routing / size
    if path != "/":
        return _json(404, {"error": "not found"})
    if not body or len(body) > MAX_BODY_BYTES:
        return _json(413, {"error": "body missing or too large"})
    # 3. envelope + strict operation metadata
    try:
        req = json.loads(body)
        method = req.get("method")
        params = req.get("params") or []
    except Exception:  # noqa: BLE001
        return _json(400, {"error": "malformed request"})
    if method == "pq_identity":
        if deps.pq_identity is None:
            return _json(503, {"error": "pq transport not configured"})
        try:
            pub_bundle = _pq.export_public_transport_bundle(deps.pq_identity)
        except _pq.PQTransportError:
            return _json(503, {"error": "pq transport not configured"})
        return _json(200, {"jsonrpc": "2.0", "id": req.get("id"), "result": pub_bundle})
    if method == "pq_envelope":
        if _from_pq_envelope:
            return _json(400, {"error": "nested pq_envelope forbidden"})
        if deps.pq_identity is None:
            return _json(503, {"error": "pq transport not configured"})
        if not isinstance(params, list) or not params or not isinstance(params[0], dict):
            return _json(400, {"error": "malformed pq_envelope"})
        try:
            inner_bytes, resp_ctx = _pq.decrypt_rpc_request(
                deps.pq_identity,
                params[0],
                auth_token=deps.auth_token,
                nonce_cache=deps.pq_nonce_cache,
            )
        except _pq.PQTransportError as exc:
            logging.warning("Envelope PQ recusado (%s): %s", client_ip, exc)
            return _json(401, {"error": "pq_transport_invalid"})
        inner_code, inner_body = process_sign_request(
            headers,
            inner_bytes,
            client_ip,
            deps,
            path=path,
            _from_pq_envelope=True,
        )
        encrypted_outer = _pq.encrypt_rpc_response(resp_ctx, inner_code, inner_body)
        return _json(200, encrypted_outer)
    if deps.pq_transport_required and not _from_pq_envelope:
        logging.warning("Downgrade PQ recusado para metodo plaintext (%s)", method)
        return _json(426, {"error": "pq_transport_required"})
    if method == "report_outcome":
        return _process_report(params, deps)
    if method == "health":
        # Readiness probe for the agent's mainnet checklist: gate state and
        # reasons only — never key material, token, or policy contents.
        try:
            cfg_h = deps.load_policy()
        except Exception:  # noqa: BLE001
            cfg_h = None
        gate_h = _policy.signing_gate(deps.auth_token, cfg_h, deps.replay_store, _truthy(deps.key_acl_ok))
        return _json(200, {"jsonrpc": "2.0", "result": {
            "gate": "OPEN" if not gate_h else "CLOSED", "reasons": list(gate_h),
            "network": getattr(cfg_h, "network", "") if cfg_h else "",
            "signing_enabled": bool(getattr(cfg_h, "signing_enabled", False)) if cfg_h else False}})
    if method != "sign_raw_transaction":
        return _json(400, {"error": "unsupported method"})
    try:
        tx_bytes = base64.b64decode(params[0], validate=True)
    except Exception:  # noqa: BLE001
        return _json(400, {"error": "malformed request"})
    try:
        meta = _policy.parse_request_meta(params[1] if len(params) > 1 else None)
    except _policy.MetadataError as exc:
        err = "missing operation metadata" if str(exc).startswith("missing") else "invalid operation metadata"
        return _json(400, {"error": err, "detail": str(exc)})
    # 4. transaction inspection (the signer's own decoding is the ground truth)
    try:
        inspection = _policy.inspect_transaction(tx_bytes)
    except Exception:  # noqa: BLE001
        return _json(400, {"error": "malformed transaction"})
    # 5. policy (unavailable => reject); includes claims-vs-transaction comparison
    try:
        cfg = deps.load_policy()
        decision = _policy.evaluate(inspection, meta, cfg)
    except Exception:  # noqa: BLE001 - PolicyUnavailable or any policy error
        logging.error("Politica indisponivel: requisicao %s recusada", meta.operation_id)
        return _json(503, {"error": "policy unavailable"})
    if not decision.allow:
        logging.warning("Politica negou %s: %s", meta.operation_id, ",".join(decision.reasons))
        return _json(403, {"error": "policy denied", "reasons": list(decision.reasons),
                           "fingerprint": inspection.fingerprint})
    # 6. signing gate: every server-level precondition, re-checked per request
    gate = _policy.signing_gate(deps.auth_token, cfg, deps.replay_store, _truthy(deps.key_acl_ok))
    if gate:
        logging.warning("Gate de assinatura FECHADO para %s: %s", meta.operation_id, ",".join(gate))
        return _json(503, {"error": "signing gate closed", "reasons": list(gate)})
    # 7. replay + cumulative-limit reservation (PREPARED), atomic, BEFORE signing
    try:
        status = deps.replay_store.reserve(
            inspection.fingerprint,
            meta.operation_id,
            # what it costs the signer: transfers + the maximum fee it pays (H-2)
            amounts=_policy.spend_totals(inspection, cfg.signer_pubkey)[0],
            window_caps=cfg.max_amount_per_window,
            window_seconds=cfg.window_seconds,
        )
    except Exception:  # noqa: BLE001 - ReplayStoreUnavailable or any storage error
        return _json(503, {"error": "replay store unavailable"})
    if status == "duplicate":
        return _json(409, {"error": "duplicate operation or message", "fingerprint": inspection.fingerprint})
    if status == "recovery_pending":
        return _json(423, {"error": "unknown recovery pending: operator resolution required"})
    if status == "cumulative_limit":
        return _json(403, {"error": "policy denied", "reasons": ["cumulative_limit_exceeded"],
                           "fingerprint": inspection.fingerprint})
    if status != "ok":
        return _json(503, {"error": "replay store unavailable"})
    # 8. sign. SIGNED must be committed BEFORE the signature leaves this process.
    fp = inspection.fingerprint
    try:
        kp = deps.load_keypair()
    except Exception:  # noqa: BLE001 - no signature was produced
        _mark(deps.replay_store, fp, _policy.REJECTED, "key unavailable")
        logging.error("Chave indisponivel para %s", meta.operation_id)
        return _json(500, {"error": "signing failed"})
    if str(kp.pubkey()) not in inspection.required_signers:
        _mark(deps.replay_store, fp, _policy.REJECTED, "signer not required")
        return _json(403, {"error": "signer is not a required signer"})
    try:
        sig = sign_message_bytes(kp, inspection.message_bytes)
    except Exception:  # noqa: BLE001 - ambiguous: halt until an operator resolves it
        _mark(deps.replay_store, fp, _policy.UNKNOWN_RECOVERY, "signing raised")
        logging.error("Falha ao assinar %s", meta.operation_id)
        return _json(500, {"error": "signing failed"})
    try:
        deps.replay_store.transition(fp, _policy.SIGNED, operation_id=meta.operation_id)
    except Exception:  # noqa: BLE001 - state not durable => the signature is NOT returned
        _mark(deps.replay_store, fp, _policy.UNKNOWN_RECOVERY, "SIGNED not recorded")
        logging.error("Estado SIGNED nao registrado para %s: assinatura descartada", meta.operation_id)
        return _json(500, {"error": "signing failed"})
    logging.info("Assinado: operation=%s fingerprint=%s", meta.operation_id, fp)
    return _json(200, {"jsonrpc": "2.0", "id": req.get("id"),
                       "result": {"signature": base64.b64encode(sig).decode("ascii"),
                                  "fingerprint": fp, "state": _policy.SIGNED}})


class _CachedCheck:
    """Re-evaluates an expensive non-security check at most every `ttl` seconds."""

    def __init__(self, fn: _Callable[[], bool], ttl: float = 60.0):
        self._fn, self._ttl, self._at, self._val = fn, ttl, 0.0, False

    def __call__(self) -> bool:
        now = time.time()
        if now - self._at >= self._ttl:
            self._val, self._at = _truthy(self._fn), now
        return self._val


def _live_key_acl_ok(key_from_env: bool, key_path: str) -> bool:
    """Never cache the signer key's ACL: permissions can be revoked at runtime."""
    if key_from_env:
        return False
    return _policy.key_acl_status(key_path)[0]


_DEPS: _Optional[SignerDeps] = None


class SignerHandler(BaseHTTPRequestHandler):
    timeout = 10

    def _send(self, code: int, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        client_ip = self.client_address[0] if self.client_address else "?"
        if _DEPS is None:
            self._send(*_json(503, {"error": "signer not initialised"}))
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = -1
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send(*_json(413, {"error": "body missing or too large"}))
            return
        body = self.rfile.read(length)
        self._send(*process_sign_request(dict(self.headers), body, client_ip, _DEPS, self.path))


def _is_loopback_bind(bind: str) -> bool:
    """Accept only literal loopback IPs; DNS names can resolve off-host."""
    raw = (bind or "").strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    try:
        address = ipaddress.ip_address(raw)
        # HTTPServer below uses AF_INET; keep the accepted family explicit
        # instead of accidentally allowing an unsupported IPv6 bind.
        return address.version == 4 and address.is_loopback
    except ValueError:
        return False


def _sandbox_profile_present() -> bool:
    """A committed sandbox profile is a hard stop for the separate signer."""
    return (pathlib.Path(__file__).resolve().parent.parent / "sandbox.env").is_file()


def run(port=8443) -> bool:
    """Sobe o servidor. Retorna True se serviu; False se falhou (nunca mente).

    Forensic 2026-09-17: bootstrap failures must never look like a healthy
    signer process. A present sandbox.env is an explicit prohibition on signer
    startup, regardless of inherited environment variables.
    """
    global _AUTH_TOKEN, _DEPS
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    if _sandbox_profile_present():
        logging.error("sandbox.env is present; remote signer startup is blocked.")
        return False
    bind = (os.getenv("SIGNER_BIND") or "127.0.0.1").strip()
    if not _is_loopback_bind(bind):
        logging.error(
            "SIGNER_BIND must be a loopback IP; refusing startup before loading signer credentials."
        )
        return False
    try:
        _AUTH_TOKEN = _load_auth_token()
        kp = get_keypair()
        # CONTROL PLANE (signer-owned, never the agent's .secrets/.env/DB/API):
        #   SIGNER_POLICY_FILE   absolute path OUTSIDE the agent repo and .secrets
        #   SIGNER_POLICY_SHA256 optional integrity pin of the policy file bytes
        #   SIGNER_REPLAY_DB     absolute path OUTSIDE the agent repo and .secrets
        # The policy is re-read per request; any problem => that request is rejected.
        # `signing_enabled` defaults to false in the policy, so nothing is signed
        # until the operator explicitly enables it in the signer-owned file.
        replay = None
        try:
            replay = _policy.SQLiteReplayStore(os.getenv("SIGNER_REPLAY_DB") or "")
            n = replay.recover_interrupted()
            if n:
                logging.error("%d operacao(oes) PREPARED interrompida(s) -> UNKNOWN_RECOVERY: "
                              "assinaturas BLOQUEADAS ate resolucao do operador.", n)
        except Exception as exc:  # noqa: BLE001 - absent/invalid => fail-closed
            logging.warning("Replay store indisponivel (%s): assinaturas serao RECUSADAS.", type(exc).__name__)
            replay = None
        # Key ACL (Option B): checked on the key FILE's metadata, as THIS process's
        # identity. A key passed via SIGNER_PRIVATE_KEY_B64 cannot be ACL-protected
        # => the gate stays closed.
        key_from_env = bool((os.getenv("SIGNER_PRIVATE_KEY_B64") or "").strip())
        key_path = str(_canonical_key_file())
        # Key ACL is a signing security boundary, not dashboard telemetry:
        # re-read it on every health/sign request so revocation is effective now.
        def acl_ok() -> bool:
            return _live_key_acl_ok(key_from_env, key_path)
        pq_req = (os.getenv("SIGNER_PQ_TRANSPORT_REQUIRED") or "").strip().lower() == "true"
        pq_identity = None
        pq_file_env = (os.getenv("SIGNER_PQ_TRANSPORT_KEY_FILE") or "").strip().strip("'\"")
        pq_path = pathlib.Path(pq_file_env).expanduser() if pq_file_env else (_secrets_dir() / "signer_pq_transport.json")
        if pq_path.is_file():
            try:
                pq_identity = json.loads(pq_path.read_text(encoding="utf-8"))
                _pub_check = _pq.export_public_transport_bundle(pq_identity)
                logging.info(
                    "Transporte PQ carregado: kid=%s fp=%s...",
                    _pub_check["key_id"],
                    _pub_check["fingerprint_sha3_256"][:16],
                )
            except Exception as exc:  # noqa: BLE001 - invalid PQ transport config => fail closed if required
                logging.error("Transporte PQ invalido (%s): %s", type(exc).__name__, exc)
                if pq_req:
                    return False
                pq_identity = None
        elif pq_req:
            logging.error("SIGNER_PQ_TRANSPORT_REQUIRED=true mas arquivo PQ nao encontrado (%s).", pq_path)
            return False

        _DEPS = SignerDeps(
            auth_token=_AUTH_TOKEN,
            load_policy=lambda: _policy.load_policy_config(
                os.getenv("SIGNER_POLICY_FILE"), os.getenv("SIGNER_POLICY_SHA256")),
            replay_store=replay,
            load_keypair=get_keypair,
            key_acl_ok=acl_ok,
            pq_identity=pq_identity,
            pq_transport_required=pq_req,
            pq_nonce_cache=_pq.PQNonceReplayCache() if pq_identity is not None else None,
        )
        _pc = None
        try:
            _pc = _DEPS.load_policy()
            logging.info("Politica carregada: signing_enabled=%s", _pc.signing_enabled)
        except Exception as exc:  # noqa: BLE001
            logging.warning("Politica indisponivel (%s): assinaturas serao RECUSADAS.", type(exc).__name__)
        if not key_from_env:
            _ok, _acl_reasons = _policy.key_acl_status(key_path)
            if not _ok:
                logging.warning("ACL da chave NAO endurecida: %s", ",".join(_acl_reasons))
        gate = _policy.signing_gate(_AUTH_TOKEN, _pc, replay, acl_ok())
        logging.info("GATE DE ASSINATURA: %s", "ABERTO" if not gate else "FECHADO (" + ",".join(gate) + ")")
        logging.info("=====================================================")
        logging.info("SERVIDOR ASSINADOR REMOTO DO CONWAY INICIADO")
        logging.info("=====================================================")
        logging.info(f"Sua PubKey da Mainnet é: {kp.pubkey()}")
        logging.info(f"O agente deve apontar MAINNET_SIGNER_PUBKEY para este valor.")
        auth_state = "ON" if _AUTH_TOKEN else "OFF"  # boolean only; never log the token
        logging.info(f"Ouvindo em {bind}:{port} (auth={auth_state})...")
        logging.info("Remote binding is disabled; use a separately managed HTTPS reverse proxy if needed.")

        server_address = (bind, port)
        httpd = HTTPServer(server_address, SignerHandler)
        httpd.serve_forever()
        return True
    except Exception as e:
        logging.critical(
            "FALHA FATAL ao iniciar o servidor signer: %s: %s",
            type(e).__name__,
            e,
        )
        return False


if __name__ == '__main__':
    # Exit code honesto: um supervisor (watchdog/PS/CI) consegue distinguir
    # "assinador vivo" de "assinador recusou subir".
    sys.exit(0 if run() else 1)
