"""
security/resilient_rpc.py
=========================
Resilient Solana RPC dispatcher with transparent fallback on HTTP 429,
5xx errors, and connection timeouts (SEC-03 Compliance).
"""
from __future__ import annotations

import json
import logging
import math
import urllib.request
import urllib.error
from typing import Any, Dict, List, Optional, Tuple

from config import config
from security.network import redact_rpc_url, urlopen_no_redirect, assert_readonly_rpc_allowed

logger = logging.getLogger("ResilientRPC")

_MAX_RPC_RESPONSE_BYTES = 1_048_576  # 1 MiB cap per RPC response


class ResilientRPCError(RuntimeError):
    pass


def get_configured_rpc_endpoints() -> List[str]:
    """
    Returns an ordered list of allowed RPC endpoints.
    Primary comes from SOLANA_RPC_URL, followed by SOLANA_RPC_FALLBACK_URLS.
    """
    primary = getattr(config, "SOLANA_RPC_URL", "") or "https://api.devnet.solana.com"
    raw_fallbacks = getattr(config, "SOLANA_RPC_FALLBACK_URLS", "")
    
    endpoints = [primary.strip()]
    if raw_fallbacks:
        for u in raw_fallbacks.split(","):
            u_clean = u.strip()
            if u_clean and u_clean not in endpoints:
                endpoints.append(u_clean)

    return endpoints


def rpc_call_with_fallback(
    method: str,
    params: List[Any],
    endpoints: Optional[List[str]] = None,
    timeout: float = 10.0
) -> Dict[str, Any]:
    """
    Dispatches a JSON-RPC request to Solana nodes with automatic failover.
    Catches HTTP 429 (Rate Limit), 5xx server errors, and network timeouts.
    """
    t = float(timeout)
    if not math.isfinite(t) or t <= 0:
        raise ValueError(f"timeout must be finite and positive, got {timeout!r}")

    target_endpoints = endpoints or get_configured_rpc_endpoints()
    errors_encountered = []

    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params
    }).encode("utf-8")

    for idx, rpc_url in enumerate(target_endpoints):
        redacted = redact_rpc_url(rpc_url)
        if not str(rpc_url or "").strip().lower().startswith(("http://", "https://")):
            errors_encountered.append(f"{redacted}: unsupported_scheme")
            continue
        try:
            req = urllib.request.Request(
                rpc_url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            with urlopen_no_redirect(req, timeout=t) as resp:
                try:
                    raw_bytes = resp.read(_MAX_RPC_RESPONSE_BYTES + 1)
                except TypeError:
                    raw_bytes = resp.read()
                if len(raw_bytes) > _MAX_RPC_RESPONSE_BYTES:
                    errors_encountered.append(f"{redacted}: response_too_large")
                    continue
                data = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(data, dict):
                    errors_encountered.append(f"{redacted}: invalid_json_response")
                    continue
                if "error" in data:
                    err_val = data["error"]
                    err_code = err_val.get("code", 0) if isinstance(err_val, dict) else 0
                    # Solana RPC -32429 is rate limit inside JSON body
                    if err_code in (-32429, 429):
                        logger.warning(f"RPC {redacted} retornou rate-limit no corpo: {err_val}. Tentando fallback...")
                        errors_encountered.append(f"{redacted}: {err_val}")
                        continue
                    return data
                return data

        except urllib.error.HTTPError as http_err:
            if http_err.code in (429, 502, 503, 504):
                logger.warning(f"RPC {redacted} falhou com HTTP {http_err.code}. Comutando para próximo provedor...")
                errors_encountered.append(f"{redacted}: HTTP {http_err.code}")
                continue
            else:
                errors_encountered.append(f"{redacted}: HTTP {http_err.code}")
                continue
        except (TimeoutError, urllib.error.URLError, Exception) as net_err:
            logger.warning(f"RPC {redacted} timeout/erro de rede: {net_err}. Comutando para próximo provedor...")
            errors_encountered.append(f"{redacted}: {net_err}")
            continue

    raise ResilientRPCError(f"Todos os provedores RPC falharam (SEC-03). Erros: {errors_encountered}")

