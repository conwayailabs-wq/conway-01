"""
scripts/run_gateway.py
======================
Phase PUB-1 — Launch supervisor for the public storefront gateway.

Thin wrapper around the existing scripts/public_gateway.py that:
  1. Wires the gateway's runtime flags FROM config.py (single source of truth —
     the operator sets them once in .secrets/.env and never again here).
  2. Asserts the admin app is listening on loopback BEFORE the gateway starts,
     so the tunnel target is never empty.
  3. Binds loopback-only by default (GATEWAY_BIND=127.0.0.1) regardless of
     ALLOW_PUBLIC_BIND — the gateway is the tunnel termination, not the app.
  4. Logs startup + audit event (STOREFRONT_GATEWAY_START) so the income-learner
     can see the channel open.

Usage:
    python scripts/run_gateway.py            # discovery-only (default)
    GATEWAY_PAID_ROUTES_ENABLED=true python scripts/run_gateway.py

The operator points their reverse tunnel (cloudflared / ngrok) at the gateway
port (:8787), NEVER at the admin app's :8000 — golden rule in
docs/GO_PUBLIC_RUNBOOK.md.
"""
from __future__ import annotations

import os
import sys
import time
import urllib.request
from contextlib import suppress

# Make the project root importable for `python scripts/run_gateway.py`.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402
from security.network import urlopen_no_redirect  # noqa: E402
import scripts.public_gateway as pg  # noqa: E402

# ---------------------------------------------------------------------------
# Wire gateway runtime from config (operator sets .secrets/.env once).
# ---------------------------------------------------------------------------
pg.UPSTREAM = config.GATEWAY_UPSTREAM
pg.BIND_HOST = config.GATEWAY_BIND
pg.PORT = config.GATEWAY_PORT
pg.MAX_BODY_BYTES = config.GATEWAY_MAX_BODY
pg.RATE_PER_MIN = config.GATEWAY_RATE_PER_MIN
pg.PAID_ROUTES_ENABLED = config.GATEWAY_PAID_ROUTES_ENABLED


def _upstream_alive(attempts: int = 20, timeout_s: float = 8.0) -> bool:
    """Probe the admin app is up on loopback before exposing the gateway."""
    upstream = config.GATEWAY_UPSTREAM.rstrip("/")
    # Try the lightweight /health endpoint first, then /api/health and /api/version.
    for attempt in range(max(1, attempts)):
        for path in ("/health", "/api/health", "/api/version"):
            try:
                req = urllib.request.Request(f"{upstream}{path}", method="GET")
                with urlopen_no_redirect(req, timeout=timeout_s) as r:
                    if r.status == 200:
                        return True
            except Exception:  # noqa: BLE001 — probe must never crash the launcher
                continue
        if attempt + 1 < attempts:
            time.sleep(2.0)
    return False


def main() -> int:
    # Gate: never start a public-facing gateway into a dead upstream.
    if not _upstream_alive():
        print(
            "[public-gateway] FATAL: admin app not reachable at "
            f"{config.GATEWAY_UPSTREAM}. Start the agent first.",
            file=sys.stderr,
            flush=True,
        )
        return 1

    # Fail-closed: refuse non-loopback binds. The gateway is tunnel termination;
    # a public bind here would bypass the allowlist's network posture.
    if config.GATEWAY_BIND not in ("127.0.0.1", "localhost", "::1"):
        print(
            "[public-gateway] FATAL: GATEWAY_BIND must be loopback (127.0.0.1). "
            "Bind externally via a reverse tunnel only.",
            file=sys.stderr,
            flush=True,
        )
        return 1

    mode = "DISCOVERY" if not config.GATEWAY_PAID_ROUTES_ENABLED else "DISCOVERY+PAYMENT"
    print(
        f"[public-gateway] {mode} mode | loopback {config.GATEWAY_BIND}:"
        f"{config.GATEWAY_PORT} -> {config.GATEWAY_UPSTREAM} "
        f"(allowlist-only, {config.GATEWAY_RATE_PER_MIN} req/min per IP)",
        flush=True,
    )

    # Best-effort audit + episodic memory so the income-learner sees the channel.
    with suppress(Exception):  # noqa: BLE001
        from database import log_audit

        log_audit(
            "STOREFRONT_GATEWAY_START",
            "INFO",
            f"[PUB-1] public gateway started in {mode} mode on "
            f"{config.GATEWAY_BIND}:{config.GATEWAY_PORT}",
            details={
                "mode": mode,
                "bind": config.GATEWAY_BIND,
                "port": config.GATEWAY_PORT,
                "upstream": config.GATEWAY_UPSTREAM,
                "paid_routes_enabled": config.GATEWAY_PAID_ROUTES_ENABLED,
            },
        )

    # Delegate to the existing gateway entry point (runs forever).
    pg.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
