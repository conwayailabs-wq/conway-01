"""Devnet readiness checklist. Does not enable signing or broadcast."""

from __future__ import annotations

from typing import Any, Dict, List

from audit import verify_audit_chain
from chain.rpc import check_rpc_health
from config import config
from database import get_whitelisted_addresses
from security.network import redact_rpc_url


def build_devnet_readiness(probe_rpc: bool = True) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, blocking: bool = True) -> None:
        checks.append({"id": name, "ok": ok, "detail": detail, "blocking": blocking})

    add(
        "simulation_mode",
        config.SIMULATION_MODE is True,
        "SIMULATION_MODE=true (required at this phase)",
    )
    add(
        "broadcast_disabled",
        config.ALLOW_ONCHAIN_BROADCAST is False,
        "ALLOW_ONCHAIN_BROADCAST=false",
    )
    add(
        "human_approval",
        config.REQUIRE_HUMAN_APPROVAL is True,
        "REQUIRE_HUMAN_APPROVAL=true",
    )
    add(
        "operator_auth",
        bool(config.REQUIRE_OPERATOR_AUTH and config.OPERATOR_TOKEN and config.DEV_RESET_TOKEN),
        "OPERATOR_TOKEN and DEV_RESET_TOKEN configured",
    )
    add(
        "network_is_devnet",
        (config.NETWORK or "").lower() in {"solana-devnet", "devnet"},
        f"NETWORK={config.NETWORK}",
    )
    add(
        "rpc_not_mainnet",
        "mainnet" not in (config.SOLANA_RPC_URL or "").lower(),
        f"RPC={redact_rpc_url(config.SOLANA_RPC_URL)}",
    )
    add(
        "no_mainnet_private_key_hint",
        "mainnet" not in (config.SOLANA_PRIVATE_KEY or "").lower(),
        "SOLANA_PRIVATE_KEY does not look like mainnet (leave empty in mock)",
        blocking=False,
    )

    whitelist = get_whitelisted_addresses()
    add(
        "whitelist_seeded",
        len(whitelist) > 0,
        f"{len(whitelist)} address(es) in whitelist",
    )

    audit = verify_audit_chain()
    add(
        "audit_chain",
        bool(audit.get("ok")),
        audit.get("message", "auditoria"),
        blocking=False,
    )

    rpc_report: Dict[str, Any]
    if probe_rpc:
        rpc_report = check_rpc_health(config.SOLANA_RPC_URL)
        add(
            "rpc_reachable",
            bool(rpc_report.get("reachable")),
            "RPC Devnet reachable (read-only only)" if rpc_report.get("reachable") else f"RPC unavailable: {rpc_report.get('error')}",
            blocking=False,
        )
    else:
        rpc_report = {"ok": None, "reachable": None, "skipped": True, "broadcast": False}
        add("rpc_reachable", True, "RPC probe skipped in this context", blocking=False)

    blocking_failed = [c for c in checks if c["blocking"] and not c["ok"]]
    optional_failed = [c for c in checks if not c["blocking"] and not c["ok"]]

    go_for_devnet_real = False  # explicit: never auto-greenlight broadcast in 0.10
    return {
        "phase": "devnet-prep",
        "version": config.APP_VERSION,
        "simulation_mode": config.SIMULATION_MODE,
        "broadcast_enabled": False,
        "mainnet_blocked": True,
        "go_for_devnet_broadcast": go_for_devnet_real,
        "go_for_mainnet": False,
        "ready_for_local_mock": len(blocking_failed) == 0,
        "blocking_failures": [c["id"] for c in blocking_failed],
        "optional_failures": [c["id"] for c in optional_failed],
        "checks": checks,
        "rpc": rpc_report,
        "next_step": (
            "Local mock OK. Next human step: generate a disposable Devnet keypair "
            "(scripts/generate_devnet_keypair.py), and only then discuss broadcast."
            if len(blocking_failed) == 0
            else "Fix blocking checks before any real Devnet."
        ),
    }
