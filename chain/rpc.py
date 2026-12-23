"""Read-only Solana JSON-RPC helpers. Never signs or sends transactions."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Dict, Sequence

from security.network import NetworkPolicyError, assert_readonly_rpc_allowed, redact_rpc_url
from security.network import urlopen_no_redirect  # L-7: RPC never follows redirects


def _assert_rpc_safe(rpc_url: str) -> str:
    """HTTPS + read-only RPC policy (delegated to security.network).

    Audit fix 2026-09-14: this duplicated the Mainnet/devnet decision logic
    (and even re-read MAINNET_AUTOMATON_MODE from the environment when config
    was unavailable). It now delegates to the single source of truth:
      * devnet / local validator / any non-Mainnet URL → allowed;
      * Mainnet → allowed ONLY in Automaton Mode AND ONLY on the official
        allowlisted endpoint, otherwise NetworkPolicyError.
    """
    url = (rpc_url or "").strip()
    if not url.startswith("https://"):
        raise NetworkPolicyError("RPC must use HTTPS.")
    assert_readonly_rpc_allowed(url)
    return url


_MAX_RPC_RESPONSE_BYTES = 1_048_576  # 1 MiB cap for read-only RPC responses


def rpc_call(rpc_url: str, method: str, params: list | None = None, timeout: float = 8.0) -> Dict[str, Any]:
    url = _assert_rpc_safe(rpc_url)
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params or [],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen_no_redirect(req, timeout=timeout) as resp:
            try:
                raw_bytes = resp.read(_MAX_RPC_RESPONSE_BYTES + 1)
            except TypeError:
                raw_bytes = resp.read()
        if len(raw_bytes) > _MAX_RPC_RESPONSE_BYTES:
            return {"ok": False, "error": f"response_too_large: >{_MAX_RPC_RESPONSE_BYTES}", "method": method}
        body = json.loads(raw_bytes.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"HTTP {exc.code}", "method": method}
    except Exception as exc:  # noqa: BLE001 - surface RPC outages cleanly
        return {"ok": False, "error": str(exc), "method": method}

    if not isinstance(body, dict):
        return {"ok": False, "error": "invalid_json_response", "method": method}
    if "error" in body:
        return {"ok": False, "error": body["error"], "method": method}
    return {"ok": True, "result": body.get("result"), "method": method}


def get_configured_rpc_urls(
    primary_url: str,
    fallback_urls: Sequence[str] | str | None = None,
) -> list[str]:
    """Return deduplicated, ordered [primary, *fallbacks] RPC URL list."""
    raw: list[str] = []
    if primary_url and str(primary_url).strip():
        raw.append(str(primary_url).strip())
    if isinstance(fallback_urls, str):
        raw.extend(u.strip() for u in fallback_urls.split(",") if u.strip())
    elif fallback_urls is not None:
        raw.extend(str(u).strip() for u in fallback_urls if u and str(u).strip())

    seen: set[str] = set()
    ordered: list[str] = []
    for u in raw:
        if u not in seen:
            seen.add(u)
            ordered.append(u)
    return ordered


def rpc_call_with_fallback(
    rpc_urls: Sequence[str],
    method: str,
    params: list | None = None,
    timeout: float = 8.0,
) -> Dict[str, Any]:
    """Read-only JSON-RPC call across ordered allowlisted endpoints.

    Security contract:
      - Every candidate URL is validated upfront by `_assert_rpc_safe` (HTTPS,
        exact Mainnet/Devnet allowlist, Automaton policy). A disallowed fallback
        raises `NetworkPolicyError` immediately — never bypassed.
      - Redacts API keys/tokens via `redact_rpc_url` in return metadata.
      - Fails closed (`ok=False`) when all endpoints fail.
    """
    candidates = get_configured_rpc_urls("", rpc_urls)
    if not candidates:
        raise NetworkPolicyError("No RPC URLs configured.")

    safe_urls = [_assert_rpc_safe(u) for u in candidates]
    last_error: Any = "no_response"
    for attempt, url in enumerate(safe_urls, start=1):
        res = rpc_call(url, method, params=params, timeout=timeout)
        if res.get("ok"):
            out = dict(res)
            out["rpc_url"] = redact_rpc_url(url)
            out["attempts"] = attempt
            return out
        last_error = res.get("error") or "rpc_error"

    return {
        "ok": False,
        "error": last_error,
        "method": method,
        "attempts": len(safe_urls),
    }


def check_rpc_health(rpc_url: str, timeout: float = 8.0) -> Dict[str, Any]:
    """Probe Devnet RPC without broadcasting."""
    try:
        _assert_rpc_safe(rpc_url)
    except NetworkPolicyError as exc:
        return {
            "ok": False,
            "reachable": False,
            "rpc_url": redact_rpc_url(rpc_url),
            "error": str(exc),
            "broadcast": False,
        }

    health = rpc_call(rpc_url, "getHealth", timeout=timeout)
    version = rpc_call(rpc_url, "getVersion", timeout=timeout)
    reachable = bool(health.get("ok") or version.get("ok"))
    return {
        "ok": reachable,
        "reachable": reachable,
        "rpc_url": redact_rpc_url(rpc_url),
        "health": health.get("result") if health.get("ok") else None,
        "version": version.get("result") if version.get("ok") else None,
        "error": None if reachable else (health.get("error") or version.get("error")),
        "broadcast": False,
        "mode": "read-only-probe",
    }
# ---------------------------------------------------------------------------
# solana-py typed read-only helper (ADDITIVE — rpc_call contract unchanged)
# ---------------------------------------------------------------------------

def _default_solana_client(rpc_url: str, timeout: float):
    """Return an AsyncClient from solana-py. Lazy import keeps the module
    importable even if the SDK is absent; failures surface as ok=False."""
    from solana.rpc.async_api import AsyncClient
    return AsyncClient(rpc_url)


def rpc_get_balance_solana_py(
    rpc_url: str,
    address: str,
    timeout: float = 8.0,
    *,
    _client_factory=None,
) -> Dict[str, Any]:
    """
    Read-only lamports balance via the official solana-py AsyncClient.

    Security contract (identical to rpc_call):
      - HTTPS + non-mainnet enforced by _assert_rpc_safe (raises NetworkPolicyError,
        matching rpc_call semantics for blocked URLs).
      - NEVER signs, NEVER broadcasts, NEVER touches key material.
      - Fail-open READ: transport errors return ``ok=False`` so callers degrade soft.

    Additive: replaces no existing code path; ``_client_factory`` is an injection
    seam for hermetic tests (no network required).
    """
    url = _assert_rpc_safe(rpc_url)
    factory = _client_factory or _default_solana_client

    # Validate the address BEFORE any I/O (solders is a solana-py dependency).
    try:
        from solders.pubkey import Pubkey
        Pubkey.from_string(address)
    except Exception as exc:  # noqa: BLE001 - invalid address / missing SDK
        return {
            "ok": False,
            "error": str(exc),
            "method": "get_balance",
            "address": address,
        }

    import asyncio

    async def _get_lamports() -> int:
        client = factory(url, timeout)
        try:
            resp = await client.get_balance(Pubkey.from_string(address))
            # solana-py responses are Mapping-like; tolerate both access styles.
            result = resp.get("result") if isinstance(resp, dict) else getattr(resp, "value", resp)
            if isinstance(result, dict):
                return int(result.get("value", 0))
            return int(result or 0)
        finally:
            close = getattr(client, "close", None)
            if close is not None:
                await close()

    try:
        lamports = asyncio.run(_get_lamports())
        return {
            "ok": True,
            "lamports": lamports,
            "sol": round(lamports / 1_000_000_000.0, 9),
            "method": "get_balance",
            "address": address,
        }
    except Exception as exc:  # noqa: BLE001 - surface RPC outages cleanly
        return {
            "ok": False,
            "error": str(exc),
            "method": "get_balance",
            "address": address,
        }
