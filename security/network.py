"""Hard network policy. Updated for Automaton Mode: Mainnet is only
allowed when MAINNET_AUTOMATON_MODE=true, otherwise always blocked."""

import logging
from typing import Optional

_log = logging.getLogger(__name__)


class NetworkPolicyError(PermissionError):
    pass


DEVNET_RPC_ALLOWLIST = {
    "https://api.devnet.solana.com",
    "http://127.0.0.1:8899", # Allow local test validator
}

# SECURITY: Hardcoded allowlist to prevent RPC injection
MAINNET_RPC_ALLOWLIST = {
    "https://api.mainnet-beta.solana.com",
}


#: Providers whose HTTPS endpoints are accepted for Mainnet. A host matches
#: only when it IS the domain or a subdomain of it ("<label>.<domain>"):
#: "evilhelius-rpc.com" or "helius-rpc.com.evil.io" never match.
MAINNET_RPC_PROVIDER_DOMAINS = ("helius-rpc.com", "quiknode.pro", "rpcpool.com", "alchemy.com")


def redact_rpc_url(rpc_url: str) -> str:
    """scheme://host[:port] only, for logs and API output (M2).

    Providers put the API key in the query (Helius ?api-key=) or the path
    (QuickNode /<token>/), so path, query, fragment and userinfo never leave
    the process. Unparseable input becomes "[unparseable-rpc-url]"."""
    from urllib.parse import urlsplit

    if not rpc_url:
        return ""
    if not isinstance(rpc_url, str):
        return "[unparseable-rpc-url]"
    raw = rpc_url.strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return "[unparseable-rpc-url]"
    host = parts.hostname or ""
    if parts.scheme.lower() not in ("http", "https") or not host:
        return "[unparseable-rpc-url]"
    return f"{parts.scheme.lower()}://{host}" + (f":{port}" if port else "")


def _parse_rpc_url(rpc_url: str):
    """Strictly parsed (scheme, host, port) or None when the URL is unusable.

    Rejects whitespace/control characters, embedded credentials, missing host,
    malformed ports and anything that is not http(s)."""
    from urllib.parse import urlsplit

    if not isinstance(rpc_url, str) or not rpc_url:
        return None
    raw = rpc_url.strip()
    if not raw or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw) or "\\" in raw:
        return None
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or parts.username is not None             or parts.password is not None or "@" in parts.netloc:
        return None
    host = (parts.hostname or "").lower()
    if not host or host.endswith(".") or ".." in host:
        return None
    return parts.scheme.lower(), host, port


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def is_allowed_mainnet_rpc(rpc_url: str) -> bool:
    """Is this an authorized Mainnet JSON-RPC endpoint? (exact host rules)

    HTTPS only, default port only, no credentials in the URL. Allowed hosts:
    the hosts of MAINNET_RPC_ALLOWLIST (exact) and the provider domains in
    MAINNET_RPC_PROVIDER_DOMAINS (exact or a dot-delimited subdomain).
    An empty URL is NOT an endpoint and is never allowed."""
    parsed = _parse_rpc_url(rpc_url)
    if parsed is None:
        return False
    scheme, host, port = parsed
    if scheme != "https" or port not in (None, 443):
        return False
    allowlisted_hosts = {_parse_rpc_url(u)[1] for u in MAINNET_RPC_ALLOWLIST}
    if host in allowlisted_hosts:
        return True
    return any(_host_matches(host, d) for d in MAINNET_RPC_PROVIDER_DOMAINS)


def is_allowed_devnet_rpc(rpc_url: str) -> bool:
    """Exact DEVNET_RPC_ALLOWLIST membership (scheme + host + port, no path tricks)."""
    parsed = _parse_rpc_url(rpc_url)
    if parsed is None:
        return False
    for allowed in DEVNET_RPC_ALLOWLIST:
        if parsed == _parse_rpc_url(allowed):
            return True
    return False


def is_mainnet(network: str = "", rpc_url: str = "") -> bool:
    """SINGLE SOURCE OF TRUTH: does this deployment point at Solana Mainnet?

    Before this helper existed, five modules re-implemented the same check with
    slightly different rules (``security.mainnet_gate._is_mainnet``,
    ``chain.rpc._assert_rpc_safe``, ``api.routes_status.get_wallet_capability``,
    ``finance.solana_adapter`` ...). That divergence is exactly how a DEVNET
    mint leaked into a Mainnet payment path. Every layer MUST call this.

    The rule is intentionally "contains mainnet" on either the network label or
    the RPC URL, so a half-configured environment (NETWORK=devnet but an RPC
    pointing at mainnet-beta) is still treated as Mainnet — fail-safe.
    """
    name = (network or "").strip().lower()
    rpc = (rpc_url or "").strip().lower()
    if "mainnet" in name or "mainnet" in rpc:
        return True
    # A Mainnet provider endpoint without the word "mainnet" in its URL
    # (e.g. https://<id>.quiknode.pro/<token>) is still Mainnet unless it
    # says devnet/testnet: the same rule the read-only RPC guard applies.
    return bool(rpc) and is_allowed_mainnet_rpc(rpc) and "devnet" not in rpc and "testnet" not in rpc


def automaton_mode_enabled() -> bool:
    """True when ``MAINNET_AUTOMATON_MODE=true`` (the live automaton deployment).

    Falls back to the raw environment when ``config`` is not importable yet:
    config.py imports this module while it is still initializing, so a hard
    module-level import here would create a circular import.
    """
    try:
        from config import config as _cfg  # local import: avoid circular import
        return bool(getattr(_cfg, "MAINNET_AUTOMATON_MODE", False))
    except Exception:  # noqa: BLE001 - config not ready yet: read the env
        import os
        return os.getenv("MAINNET_AUTOMATON_MODE", "false").lower() == "true"


def receive_only_enabled() -> bool:
    """True when ``MAINNET_RECEIVE_ONLY=true`` (receive-only Mainnet deployment).

    Falls back to the raw environment when ``config`` is not importable yet.
    """
    try:
        from config import config as _cfg  # local import: avoid circular import
        return bool(getattr(_cfg, "MAINNET_RECEIVE_ONLY", False))
    except Exception:  # noqa: BLE001 - config not ready yet: read the env
        import os
        return os.getenv("MAINNET_RECEIVE_ONLY", "false").lower() == "true"


def assert_readonly_rpc_allowed(rpc_url: str) -> None:
    """Fail-closed guard for READ-ONLY JSON-RPC callers.

    Devnet and the local test validator are always allowed (same allowlist as
    ``assert_network_allowed``). Mainnet is allowed ONLY in Automaton Mode or
    Receive-Only Mode, and ONLY against the official allowlisted endpoint — the
    identical posture already implemented by ``chain.rpc._assert_rpc_safe``.

    This exists so observability / invoicing / reconciliation modules can read a
    Mainnet account without being hard-blocked by stale devnet-only checks,
    while a bare devnet deployment still cannot talk to Mainnet.
    """
    rpc = (rpc_url or "").strip().lower().rstrip("/")
    if not rpc:
        return  # no endpoint configured: callers fall back to their own default
    if not is_mainnet("", rpc):
        # Not Mainnet: only the exact devnet / local-validator endpoints.
        # (An arbitrary host could feed forged balances or payment statuses.)
        if not is_allowed_devnet_rpc(rpc):
            raise NetworkPolicyError(f"RPC endpoint not allowlisted: {redact_rpc_url(rpc)}")
        return
    if not (automaton_mode_enabled() or receive_only_enabled()):
        raise NetworkPolicyError("Mainnet RPC blocked (devnet-only deployment).")
    if not is_allowed_mainnet_rpc(rpc):
        raise NetworkPolicyError(
            f"Unknown Mainnet RPC endpoint: {redact_rpc_url(rpc)}. Only official or verified HTTPS endpoints are allowed."
        )


def assert_network_allowed(
    network: str,
    simulation_mode: bool,
    allow_onchain_broadcast: bool,
    rpc_url: str = "",
    finance_backend: str = "mock_ledger",
    automaton_mode: bool = False,
) -> None:
    if not automaton_mode:
        try:
            from config import config as _cfg2
            automaton_mode = bool(getattr(_cfg2, "MAINNET_AUTOMATON_MODE", False))
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    ro_mode = receive_only_enabled()
    name = (network or "").strip().lower()
    rpc = (rpc_url or "").strip().lower().rstrip('/')
    backend = (finance_backend or "").strip().lower()

    # Automaton Mode or Receive-Only: MAINNET is allowed (agent can survive and pay the creator
    # autonomously IF the mainnet gate is satisfied).
    if is_mainnet(name, rpc):
        if not (automaton_mode or ro_mode):
            raise NetworkPolicyError(
                "MAINNET BLOCKED by product policy. Use mock or solana-devnet for testing."
            )
        if ro_mode and not automaton_mode:
            if backend in {"solana", "solana_adapter", "solana-adapter"}:
                raise NetworkPolicyError("SolanaAdapter is blocked in receive-only mode.")
            if allow_onchain_broadcast:
                raise NetworkPolicyError("Broadcast is blocked in receive-only mode.")
            if not rpc or not is_allowed_mainnet_rpc(rpc):
                raise NetworkPolicyError(
                    "Mainnet RPC endpoint not authorized: a concrete, allowlisted HTTPS endpoint is required; empty or unknown RPC is blocked."
                )
            return

        if not rpc or not is_allowed_mainnet_rpc(rpc):
            raise NetworkPolicyError(
                "Mainnet RPC endpoint not authorized: a concrete, allowlisted HTTPS endpoint is required; empty or unknown RPC is blocked."
            )
        return  # Mainnet + Automaton Mode: network check passes

    if "mainnet-beta" in rpc or "api.mainnet" in rpc:
        if not automaton_mode:
            raise NetworkPolicyError("Mainnet RPC blocked.")

    backend = (finance_backend or "").strip().lower()
    if backend in {"solana", "solana_adapter", "solana-adapter"}:
        if automaton_mode:
            # Automaton Mode on mainnet: the adapter is the real backend.
            if rpc and not is_allowed_mainnet_rpc(rpc):
                raise NetworkPolicyError(
                    f"Unknown RPC endpoint for Automaton Mode: {redact_rpc_url(rpc)}"
                )
            return
        if name not in {"solana-devnet", "devnet"}:
            raise NetworkPolicyError("The network must be DEVNET to use the SolanaAdapter.")

        # Strict Devnet Allowlist check
        if rpc not in DEVNET_RPC_ALLOWLIST:
            raise NetworkPolicyError(f"Unknown RPC endpoint or not allowed for Devnet: {redact_rpc_url(rpc)}")

    if allow_onchain_broadcast:
        if simulation_mode:
            raise NetworkPolicyError("ALLOW_ONCHAIN_BROADCAST requires SIMULATION_MODE=false.")
        if name not in {"solana-devnet", "devnet"}:
            raise NetworkPolicyError("On-chain broadcast can only be enabled on solana-devnet.")
        if backend == "mock_ledger":
            raise NetworkPolicyError("On-chain broadcast is not enabled yet in this version with mock_ledger.")

def assert_autonomy_allowed(
    network: str,
    autonomy_enabled: bool,
    rpc_url: str = ""
) -> None:
    """Enforce strict boundaries for Autonomy execution.

    In normal mode (MAINNET_AUTOMATON_MODE=false) only DEVNET is allowed.
    In Automaton Mode (MAINNET_AUTOMATON_MODE=true) Mainnet is also allowed
    so the agent can survive and pay the creator autonomously.
    """
    if not autonomy_enabled:
        raise NetworkPolicyError("Autonomy blocked by the kill switch (DEVNET_AUTONOMY_ENABLED=False).")

    name = (network or "").strip().lower()
    rpc = (rpc_url or "").strip().lower().rstrip('/')

    # Import here to avoid circular import at module level
    try:
        from config import config as _cfg
        automaton_mode = bool(getattr(_cfg, "MAINNET_AUTOMATON_MODE", False))
    except Exception:
        automaton_mode = False

    if is_mainnet(name, rpc):
        if not automaton_mode:
            raise NetworkPolicyError(
                "Mainnet blocked during autonomy. Enable MAINNET_AUTOMATON_MODE to allow."
            )
        # Automaton Mode: mainnet is allowed only with a concrete allowlisted RPC.
        if not rpc or not is_allowed_mainnet_rpc(rpc):
            raise NetworkPolicyError(
                "Mainnet RPC endpoint is not authorized: a concrete, allowlisted HTTPS RPC endpoint is required."
            )
        return  # Mainnet + Automaton Mode: OK

    # Devnet path (unchanged)
    if name not in {"solana-devnet", "devnet"}:
        raise NetworkPolicyError("Autonomy is only allowed on the DEVNET network.")

    if rpc not in DEVNET_RPC_ALLOWLIST:
        raise NetworkPolicyError(f"RPC endpoint not authorized for Devnet Autonomy: {redact_rpc_url(rpc)}")


# Backwards-compatible alias (used extensively in existing tests)
assert_devnet_autonomy_allowed = assert_autonomy_allowed

# ---------------------------------------------------------------------------
# SSRF guard (DNS-aware) for read-only web fetch tools.
#
# This is the SINGLE source of truth for "is this URL safe to fetch?".
# Previously duplicated (byte-for-byte) in:
#   - agent_core/skills/research_skills.py  (the gold-standard impl)
#   - tools.py (root)                        (stale duplicate)
# and a weaker string-prefix variant lived in skills/memecoins/tools.py.
# All callers now import from here.
# ---------------------------------------------------------------------------
import ipaddress
import socket
from urllib.parse import urlparse


_NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")


def is_blocked_ip(ip: "ipaddress._BaseAddress") -> bool:
    """Return True when an IP is loopback/private/link-local/multicast/etc.

    Covers RFC-1918 (10/8, 172.16/12, 192.168/16), RFC-3927 link-local
    (169.254/16), IPv6 loopback (::1) / link-local, multicast, and the
    unspecified address (0.0.0.0, ::).
    """
    # Well-known NAT64 (64:ff9b::/96) is flagged is_reserved, which blocked every
    # dual-stack host on a DNS64 network: judge ONLY the embedded IPv4 instead.
    if ip.version == 6 and ip in _NAT64_PREFIX:
        return is_blocked_ip(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    # Anything that is not globally routable is blocked: besides the ranges above
    # this covers CGNAT / shared address space (100.64/10, where some clouds
    # serve metadata), benchmarking, reserved and documentation ranges.
    if (not ip.is_global or ip.is_loopback or ip.is_link_local or ip.is_private
            or ip.is_multicast or ip.is_unspecified or ip.is_reserved):
        return True
    if ip.version == 6:
        # IPv6 forms that carry an IPv4 destination: judge the embedded address.
        embedded = []
        if ip.ipv4_mapped is not None:
            embedded.append(ip.ipv4_mapped)
        if ip.sixtofour is not None:
            embedded.append(ip.sixtofour)
        if ip.teredo is not None:
            embedded.extend(ip.teredo)
        return any(is_blocked_ip(e) for e in embedded)
    return False


def is_internal_network_url(url: str) -> bool:
    """Reject URLs that target loopback / private / link-local / .local hosts.

    SSRF guard, DNS-aware: hostnames are resolved and EVERY resolved address is
    validated -- this closes literal bypasses such as 127.0.0.1.nip.io or a
    private-CNAME. If the hostname cannot be resolved we fail CLOSED (block),
    because we cannot prove the target is public. Residual risk is limited to a
    DNS-rebinding window between this check and the actual fetch (mitigated
    here by fail-closed behaviour + the caller's hard timeout; every redirect
    hop is independently re-checked).
    """
    if not url or not isinstance(url, str):
        return True
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url) or "\\" in url:
        return True
    try:
        parsed = urlparse(url)
    except ValueError:
        return True
    if parsed.scheme not in ("http", "https"):
        return True
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return True
    if host in ("localhost",) or host.endswith((".local", ".internal")):
        return True

    # Fast path: host is already an IP literal.
    try:
        ip = ipaddress.ip_address(host)
    except ValueError as exc:
        _log.debug("network: host %r is not an IP literal (%s); resolving DNS", host, exc)
    else:
        return is_blocked_ip(ip)

    # DNS-aware path: resolve the hostname and validate every candidate address.
    try:
        addrinfo = socket.getaddrinfo(host, 0, proto=socket.IPPROTO_TCP)
    except OSError:  # includes socket.gaierror -> unresolvable == fail-closed
        return True
    candidates = {
        entry[4][0].split("%", 1)[0] for entry in addrinfo if len(entry) >= 5
    }
    if not candidates:
        # Empty resolution result: cannot prove public, so block.
        return True
    for addr in candidates:
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return True
        if is_blocked_ip(ip):
            return True
    return False


# ── RPC transport: redirects are never followed (L-7, 2026-10) ───────────────
#
# urllib follows 301/302/303 for a POST by re-issuing it as a GET to ANY
# Location, keeping headers such as Authorization, and the caller then parses
# the redirect target's answer as the RPC result. Every JSON-RPC / signer call
# goes through urlopen_no_redirect: the endpoint was validated before the call
# (allowlist, scheme, host, port) and a redirect would replace it with an
# unvalidated one, so any 3xx is an HTTPError and nothing is sent or read
# from the new location.

import math as _math
import urllib.error as _urlerror
import urllib.request as _urlrequest


class _RefuseRedirects(_urlrequest.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise _urlerror.HTTPError(req.full_url, code, f"redirect refused ({code})", headers, fp)


_NO_REDIRECT_OPENER = _urlrequest.build_opener(_RefuseRedirects)


def urlopen_no_redirect(req, timeout: float):
    """urllib.request.urlopen that raises HTTPError on any redirect."""
    target_url = req.full_url if hasattr(req, "full_url") else str(req)
    scheme = (urlparse(target_url).scheme or "").lower()
    if scheme not in ("http", "https"):
        raise NetworkPolicyError(f"Unsupported URL scheme {scheme!r} (only http/https allowed).")
    t = float(timeout)
    if not _math.isfinite(t) or t <= 0:
        raise ValueError(f"timeout must be finite and positive, got {timeout!r}")
    return _NO_REDIRECT_OPENER.open(req, timeout=t)
