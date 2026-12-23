"""Phase 6 / Automaton — Mainnet readiness gate (boot-time, fail-closed).

The SINGLE place that decides "is this deployment allowed to touch
Mainnet?". It is consulted by chain.broadcast and wallet.execute before any
real-money transfer.

On devnet/mock this module reports ready=False WITHOUT raising (so CI and
the devnet phase keep flowing); the moment config.NETWORK references
mainnet, every check becomes a hard block and assert_mainnet_ready() raises
with the full list of failures.

Phase Automaton: when MAINNET_AUTOMATON_MODE=true the agent is allowed to
run autonomously on Mainnet (Automaton-style survival + creator payments).
The REQUIRE_HUMAN_APPROVAL and autonomy-off checks are relaxed in that
mode. All other gates (explicit_approval, remote_signer, spend_caps,
broadcast_flag) remain mandatory.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List

from config import config


def _is_mainnet() -> bool:
    """Kept for backwards compatibility — delegates to the single source of truth.

    Audit fix 2026-09-14: this used to test ``"api.mainnet" in rpc`` only, so an
    RPC such as ``https://mainnet.helius-rpc.com`` was classified as Devnet.
    ``security.network.is_mainnet`` is now the ONLY implementation of this rule.
    """
    from security.network import is_mainnet as _is_mainnet_deployment

    return _is_mainnet_deployment(config.NETWORK, config.SOLANA_RPC_URL)


def evaluate_mainnet_readiness() -> Dict[str, Any]:
    """Return {ready, checks, blocking, network} — never raises."""
    checks: List[Dict[str, Any]] = []
    mainnet = _is_mainnet()
    automaton_mode = bool(getattr(config, "MAINNET_AUTOMATON_MODE", False))

    def check(check_id: str, ok: bool, detail: str) -> None:
        checks.append({"id": check_id, "ok": bool(ok), "detail": detail})

    backend_ok = (config.FINANCE_BACKEND or "").lower() in {
        "solana", "solana_adapter", "solana-adapter",
    }
    # Remote signer: HTTPS by default. MAINNET_SIGNER_ALLOW_HTTP=true is an
    # EXPLICIT opt-in for a loopback hot-signer.
    # Audit fix 2026-09-15: ALLOW_HTTP and SSRF guard are now decoupled in
    # remote_signer.py. A loopback signer additionally requires
    # MAINNET_SIGNER_EXPLICIT_LOOPBACK=true (separate flag, separate intent).
    signer_url = (config.MAINNET_SIGNER_URL or "").strip()
    allow_signer_http = os.getenv("MAINNET_SIGNER_ALLOW_HTTP", "false").lower() == "true"
    explicit_loopback = os.getenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "false").lower() == "true"
    signer_token = (os.getenv("MAINNET_SIGNER_TOKEN") or "").strip()
    # HTTPS signer OR explicitly-declared loopback with ALLOW_HTTP
    remote_ok = bool(signer_url.startswith("https://")) or bool(
        allow_signer_http and explicit_loopback and signer_url
    )
    from security.multisig import is_multisig_enabled

    check("explicit_approval",
          config.MAINNET_EXPLICITLY_APPROVED,
          "MAINNET_EXPLICITLY_APPROVED=true required to OPEN mainnet")
    check("real_backend", backend_ok,
          "FINANCE_BACKEND must be solana_adapter")
    check("simulation_off", not config.SIMULATION_MODE,
          "SIMULATION_MODE must be false")

    # Phase Automaton: in Automaton Mode the agent runs autonomously on Mainnet
    # (Automaton-style: survive + pay creator without human clicks).
    # The human_approval and autonomy_off gates are relaxed — all other
    # gates (explicit_approval, remote_signer, spend_caps) remain mandatory.
    if automaton_mode:
        check("human_approval", not config.REQUIRE_HUMAN_APPROVAL,
              "MAINNET_AUTOMATON_MODE=true: REQUIRE_HUMAN_APPROVAL must be explicitly false (do not self-authorize)")
        check("autonomy_off", config.AUTONOMY_ENABLED,
              "MAINNET_AUTOMATON_MODE=true: AUTONOMY_ENABLED must be true to allow autonomous operation")
    else:
        check("human_approval", config.REQUIRE_HUMAN_APPROVAL,
              "REQUIRE_HUMAN_APPROVAL must be true (no autonomous money)")
        check("autonomy_off",
              not config.DEVNET_AUTONOMOUS_EXECUTION and not config.AUTONOMY_ENABLED,
              "DEVNET_AUTONOMOUS_EXECUTION/AUTONOMY_ENABLED must be false")
    check("remote_signer", remote_ok,
          "MAINNET_SIGNER_URL (https) required — for loopback: "
          "MAINNET_SIGNER_ALLOW_HTTP=true AND MAINNET_SIGNER_EXPLICIT_LOOPBACK=true")
    check("signer_token_set", bool(signer_token),
          "MAINNET_SIGNER_TOKEN must be set — signer must require authentication (P0-1)")
    check("multisig", is_multisig_enabled(),
          "MT_OPERATOR_PUBKEYS + MT_MULTISIG_REQUIRED>=2 required")
    check("broadcast_flag", config.ALLOW_ONCHAIN_BROADCAST,
          "ALLOW_ONCHAIN_BROADCAST must be true")
    def _pos_finite(val: Any) -> bool:
        if isinstance(val, bool):
            return False
        try:
            f = float(val)
        except (TypeError, ValueError):
            return False
        return math.isfinite(f) and f > 0

    check("spend_caps",
          _pos_finite(config.PER_TX_LIMIT_USD)
          and _pos_finite(config.HOURLY_LIMIT_USD)
          and _pos_finite(config.DAILY_LIMIT_USD),
          "PER_TX/HOURLY/DAILY limit caps must be finite and > 0")

    req_auth = bool(getattr(config, "REQUIRE_OPERATOR_AUTH", False))
    op_token = str(getattr(config, "OPERATOR_TOKEN", None) or os.getenv("OPERATOR_TOKEN") or "").strip()
    op_auth_ok = req_auth and len(op_token) >= 32
    check(
        "operator_auth",
        op_auth_ok,
        "REQUIRE_OPERATOR_AUTH=true and strong OPERATOR_TOKEN (>=32 chars) required",
    )

    # Block 6: on mainnet the deterministic controlled-mainnet checklist must
    # be re-evaluated at every execution boundary. A cached green result could
    # outlive a revoked/expired scheduler lease, stale reconciliation, or a new
    # in-flight financial operation. Any failure blocks — no override flag.
    if mainnet:
        try:
            import security.mainnet_readiness as _mr

            if hasattr(_mr, "cached_controlled_mainnet"):
                cm = _mr.cached_controlled_mainnet()
            else:
                cm = _mr.evaluate_controlled_mainnet()
            cm_checks = list(cm.get("checks") or []) if isinstance(cm, dict) else []
            if not cm_checks:
                # An empty / missing checklist proves nothing: blocked.
                raise RuntimeError("controlled-mainnet checklist is empty")
            failed = [c["id"] for c in cm_checks if not c["ok"]]
            check("controlled_mainnet_checklist", not failed,
                  "controlled-mainnet checklist: " + (", ".join(failed) if failed else "all checks passed"))
        except Exception as exc:  # noqa: BLE001 - checklist unavailable => blocked
            check("controlled_mainnet_checklist", False, f"checklist unavailable: {type(exc).__name__}")

    blocking = [c["id"] for c in checks if not c["ok"]]
    ready = mainnet and not blocking
    return {
        "network": config.NETWORK,
        "mainnet": mainnet,
        "ready": ready,
        "blocking": blocking,
        "checks": checks,
    }


def assert_mainnet_ready() -> Dict[str, Any]:
    """Raise RuntimeError on any blocking failure when mainnet is targeted.

    On non-mainnet deployments this is a no-op (report, no raise) so
    devnet/mock flows are unaffected.
    """
    report = evaluate_mainnet_readiness()
    if not report["mainnet"]:
        return report
    if report["blocking"]:
        missing = ", ".join(sorted(report["blocking"]))
        raise RuntimeError(f"MAINNET GATE BLOCKED — missing: {missing}")
    return report


__all__ = ["assert_mainnet_ready", "evaluate_mainnet_readiness"]
