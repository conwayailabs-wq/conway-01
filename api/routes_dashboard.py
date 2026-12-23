"""
Dashboard helper routes — balance history chart + radar summary + live system summary.

These endpoints are read-only and safe. They expose persisted snapshots
for the CONWAY-01 frontend dashboard without touching wallet/sign/broadcast.
"""
from fastapi import APIRouter, Depends, Query
from typing import Optional
import time

from security.auth import require_operator

router = APIRouter()


def _safe_envelope(ok: bool, payload: dict) -> dict:
    """Uniform error/success envelope for the dashboard."""
    return {"ok": ok, **payload}


@router.get("/api/balance/history")
def balance_history(limit: int = Query(default=50, ge=1, le=500)):
    """Return the most recent SOL/USDC balance snapshots for charting."""
    try:
        from agents_store import DEFAULT_AGENT_ID
        from database import get_balance_history

        agent_id = DEFAULT_AGENT_ID
        rows = get_balance_history(agent_id, limit=limit)
        return _safe_envelope(True, {
            "agent_id": agent_id,
            "count": len(rows),
            "rows": rows,
        })
    except Exception as exc:  # noqa: BLE001 — never 500 the dashboard
        return _safe_envelope(False, {"error": str(exc), "rows": [], "count": 0})


@router.get("/api/radar/summary")
def radar_summary():
    """Return the latest Solana radar activity snapshot for the dashboard panel."""
    try:
        from economic_core.solana_radar import radar_summary as _radar_summary

        data = _radar_summary()
        if not isinstance(data, dict):
            data = {"raw": data}
        return _safe_envelope(True, {"radar": data})
    except Exception as exc:  # noqa: BLE001 — never 500 the dashboard
        return _safe_envelope(False, {"error": str(exc), "radar": {}})


@router.get("/api/security/posture")
def security_posture():
    """Read-only mainnet security posture snapshot for the dashboard.

    Aggregates the fail-closed state that protects real funds on mainnet:
    readiness gate, whitelist coverage of the payout wallet, spend caps,
    autonomous remit cap, multisig config and the signer scheme (HTTPS vs
    loopback-HTTP). Never signs, never broadcasts.
    """
    try:
        from config import config
        from database import get_whitelisted_addresses
        from security.mainnet_gate import evaluate_mainnet_readiness
        from security.multisig import is_multisig_enabled, operator_pubkeys

        gate = evaluate_mainnet_readiness()
        wl = get_whitelisted_addresses()
        payout = getattr(config, "CREATOR_PAYOUT_WALLET", "") or ""
        signer_url = getattr(config, "MAINNET_SIGNER_URL", "") or ""
        # MAINNET_SIGNER_ALLOW_HTTP is read via os.getenv (not exposed on config).
        import os as _os
        allow_http = _os.getenv("MAINNET_SIGNER_ALLOW_HTTP", "false").lower() == "true"
        ops = operator_pubkeys()

        posture = {
            "readiness": {
                "ready": bool(gate.get("ready")),
                "blocking": gate.get("blocking") or [],
            },
            "flags": {
                "network": getattr(config, "NETWORK", ""),
                "simulation_mode": bool(getattr(config, "SIMULATION_MODE", False)),
                "broadcast_enabled": bool(getattr(config, "ALLOW_ONCHAIN_BROADCAST", False)),
                "automaton_mode": bool(getattr(config, "MAINNET_AUTOMATON_MODE", False)),
                "human_approval_required": bool(getattr(config, "REQUIRE_HUMAN_APPROVAL", True)),
            },
            "spend_caps_usd": {
                "per_tx": getattr(config, "PER_TX_LIMIT_USD", 0),
                "hourly": getattr(config, "HOURLY_LIMIT_USD", 0),
                "daily": getattr(config, "DAILY_LIMIT_USD", 0),
                "monthly": getattr(config, "MONTHLY_LIMIT_USD", 0),
            },
            "remit": {
                "autonomous": bool(getattr(config, "PROFIT_REMIT_AUTONOMOUS", False)),
                "max_usd_autonomous": getattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 0),
                "threshold_usdc": getattr(config, "PROFIT_REMIT_THRESHOLD_USDC", 0),
            },
            "multisig": {
                "enabled": is_multisig_enabled(),
                "required": int(getattr(config, "MT_MULTISIG_REQUIRED", 0)),
                "threshold_usd": getattr(config, "MT_MULTISIG_THRESHOLD_USD", 0),
                "operators": len(ops),
            },
            "signer": {
                "scheme": "https" if signer_url.lower().startswith("https://") else "http",
                "allow_http_loopback": bool(allow_http),
                "pubkey": getattr(config, "MAINNET_SIGNER_PUBKEY", "")[:12],
            },
            "whitelist": {
                "total": len(wl),
                "payout_whitelisted": bool(payout and payout in wl),
                "entries": wl,
            },
            "learning_anchor": {
                "enabled": bool(getattr(config, "LEARNING_ANCHOR_ENABLED", False)),
                "max_sol_daily": getattr(config, "LEARNING_ANCHOR_MAX_SOL_DAILY", 0),
            },
        }
        return _safe_envelope(True, {"posture": posture})
    except Exception as exc:  # noqa: BLE001 — never 500 the dashboard
        return _safe_envelope(False, {"error": str(exc), "posture": {}})


@router.get("/api/dashboard/live-summary")
def live_summary(_auth: None = Depends(require_operator)):
    """
    Aggregated live health snapshot for the CONWAY-01 operator dashboard.

    Returns:
      - claims: 10-point integrity check results
      - lessons: total learned lessons count
      - kv_snapshot: latest autonomy KV entries (balances, stress test)
      - scheduler_jobs: count of registered job handler types
      - bot_status: community bot readiness
      - monero_sync: last 3 lines of bitmonero.log (if accessible)
      - generated_at: unix timestamp
    """
    report: dict = {"generated_at": int(time.time()), "ok": True}

    # -- Claims integrity check (offline, no network) --
    try:
        import subprocess, sys, os
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "scripts", "claims_check.py")
        res = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=20)
        lines = res.stdout.strip().splitlines()
        summary_line = next((l for l in lines if "OK" in l and "PENDING" in l), "")
        report["claims"] = {
            "summary": summary_line,
            "passed": res.returncode == 0,
            "lines": lines[-5:],
        }
    except Exception as exc:
        report["claims"] = {"error": str(exc), "passed": False}

    # -- Learned lessons count --
    try:
        import json, os
        lessons_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "memory", "learned_lessons.json"
        )
        with open(lessons_path, "r", encoding="utf-8") as f:
            lessons = json.load(f)
        report["lessons"] = {"count": len(lessons)}
    except Exception as exc:
        report["lessons"] = {"error": str(exc), "count": 0}

    # -- Autonomy KV snapshot --
    try:
        from database import get_db
        with get_db() as conn:
            rows = conn.execute(
                "SELECT key, value FROM autonomy_kv WHERE key IN "
                "('balance_history_sol','balance_history_usdc','balance_history_conway',"
                "'stress_test_pass','own_token_mint','last_daily_report') "
                "ORDER BY key"
            ).fetchall()
        report["kv_snapshot"] = {r[0]: r[1] for r in rows}
    except Exception as exc:
        report["kv_snapshot"] = {"error": str(exc)}

    # -- Registered scheduler job handler types --
    try:
        from agent_core.scheduler_handlers import _HANDLERS
        report["scheduler_jobs"] = {
            "handler_count": len(_HANDLERS),
            "handlers": sorted(_HANDLERS.keys()),
        }
    except Exception as exc:
        report["scheduler_jobs"] = {"error": str(exc)}

    # -- Community bot readiness (from config/env, never reading .secrets/.env directly) --
    try:
        import os
        from config import config as _cfg
        has_token = bool((getattr(_cfg, "TELEGRAM_BOT_TOKEN", "") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip())
        has_chat = bool((getattr(_cfg, "TELEGRAM_CHAT_ID", "") or os.getenv("TELEGRAM_CHAT_ID") or "").strip())
        comm_chat = (os.getenv("TELEGRAM_COMMUNITY_CHAT_ID") or "").strip()
        community_configured = bool(comm_chat) and "CHANGE_ME" not in comm_chat
        report["bot_status"] = {
            "token_configured": has_token,
            "operator_chat_configured": has_chat,
            "community_chat_configured": community_configured,
            "bot_handle": "@conway_alerts_bot",
        }
    except Exception:
        report["bot_status"] = {"error": "unavailable"}

    # -- Monero node sync (last 3 log lines) --
    try:
        import os
        log_path = r"C:\Users\jefra\.gemini\antigravity\scratch\monero-node\data\bitmonero.log"
        if os.path.exists(log_path):
            with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
            report["monero_sync"] = {
                "available": True,
                "last_lines": [l.strip() for l in lines[-3:]],
            }
        else:
            report["monero_sync"] = {"available": False, "last_lines": []}
    except Exception as exc:
        report["monero_sync"] = {"error": str(exc), "available": False}

    return report
