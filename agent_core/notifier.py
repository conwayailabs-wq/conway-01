"""Proactive Multi-Channel Notification Engine for Conway-01 Agent.

Supports Telegram Bot API, Discord Webhooks, and generic HTTP webhooks.
Includes memory-based anti-spam rate limiting and fail-closed security.
"""

import html
import json
import logging
import os
import re
import threading
import time
import urllib.request
from collections import OrderedDict
from typing import Dict, Any, Optional

logger = logging.getLogger("agent_notifier")

_NOTIFICATION_COOLDOWNS: OrderedDict[str, float] = OrderedDict()
_NOTIFICATION_COOLDOWNS_MAX_ENTRIES = 2000
_NOTIFICATION_COOLDOWNS_LOCK = threading.Lock()
DEFAULT_COOLDOWN_SECONDS = 1800.0  # 30 minutes


def _is_rate_limited(category: str, cooldown_s: float = DEFAULT_COOLDOWN_SECONDS) -> bool:
    now = time.time()
    with _NOTIFICATION_COOLDOWNS_LOCK:
        last = _NOTIFICATION_COOLDOWNS.get(category, 0.0)
        if now - last < cooldown_s:
            return True
        _NOTIFICATION_COOLDOWNS[category] = now
        _NOTIFICATION_COOLDOWNS.move_to_end(category)
        cap = max(1, int(_NOTIFICATION_COOLDOWNS_MAX_ENTRIES))
        while len(_NOTIFICATION_COOLDOWNS) > cap:
            _NOTIFICATION_COOLDOWNS.popitem(last=False)
        return False


def _is_test_runtime() -> bool:
    return (
        (os.getenv("TEST_ENV") or "").strip().lower() == "true"
        or os.getenv("PYTEST_CURRENT_TEST") is not None
    )


def _load_telegram_creds() -> tuple[str, str]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if token and chat_id:
        return token, chat_id
    if _is_test_runtime() and os.getenv("ALLOW_TEST_NOTIFICATIONS", "").strip().lower() != "true":
        return "", ""

    # Fallback to reading .secrets/.env directly
    env_paths = [
        os.path.join(os.path.dirname(__file__), "..", ".secrets", ".env"),
        os.path.join(os.path.dirname(__file__), "..", ".env"),
    ]
    for p in env_paths:
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("TELEGRAM_BOT_TOKEN="):
                            token = line.split("=", 1)[1].strip().strip('"').strip("'")
                        elif line.startswith("TELEGRAM_CHAT_ID="):
                            chat_id = line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass
            if token and chat_id:
                break
    return token, chat_id


def send_telegram_alert(
    message: str,
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
    timeout: float = 6.0,
    category: Optional[str] = None,
) -> bool:
    """Send alert via official Telegram Bot API."""
    env_token, env_chat = _load_telegram_creds()
    token = bot_token or env_token
    target_chat = chat_id or env_chat

    if not token or not target_chat:
        logger.debug("Telegram credentials not configured; alert deferred.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({
        "chat_id": target_chat,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "ConwayNotifier/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return bool(data.get("ok", False))
    except Exception as exc:
        logger.warning("Telegram notification failed: %s", exc)
        return False


def send_discord_alert(
    message: str,
    webhook_url: Optional[str] = None,
    timeout: float = 6.0,
) -> bool:
    """Send alert via Discord Webhook."""
    url = webhook_url or os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        logger.debug("Discord webhook not configured; alert deferred.")
        return False

    payload = json.dumps({
        "content": message,
        "username": "Conway-01 Autonomous Agent",
        "avatar_url": "https://conwayagent.net/favicon.ico",
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "ConwayNotifier/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status in (200, 204)
    except Exception as exc:
        logger.warning("Discord notification failed: %s", exc)
        return False


def dispatch_proactive_alert(
    category: str,
    title: str,
    message: str,
    level: str = "INFO",
    force: bool = False,
) -> Dict[str, Any]:
    """Unified dispatcher for all active notification channels."""
    if not force and _is_rate_limited(category):
        return {"dispatched": False, "reason": "rate_limited", "category": category}

    icon = "🔥" if "burn" in category.lower() else ("⚠️" if level == "WARNING" else "ℹ️")
    formatted_msg = (
        f"<b>{icon} [CONWAY-01] {title}</b>\n\n"
        f"{message}\n\n"
        f"<i>Timestamp: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}</i>"
    )

    tg_ok = send_telegram_alert(formatted_msg)
    dc_ok = send_discord_alert(f"{icon} **[CONWAY-01] {title}**\n{message}")

    return {
        "dispatched": tg_ok or dc_ok,
        "telegram": tg_ok,
        "discord": dc_ok,
        "category": category,
        "title": title,
    }


def notify_onchain_burn(tokens: float, tx_signature: str, usd_est: float = 0.0) -> Dict[str, Any]:
    """Notify operator of confirmed on-chain burn transaction."""
    solscan = f"https://solscan.io/tx/{tx_signature}"
    title = f"On-Chain Burn Executed: {tokens:,.0f} $Conway-Sol"
    total_deflated_str = "on-chain"
    try:
        from agent_core.onchain_telemetry import get_live_treasury_metrics

        live_burned = get_live_treasury_metrics().get("conway_sol_burned")
        if live_burned is not None:
            total_deflated_str = f"{int(live_burned):,}+ tokens"
    except Exception:
        pass
    msg = (
        f"• Burn Amount: <b>{tokens:,.2f} $Conway-Sol</b>\n"
        f"• USD Estimate: <b>${usd_est:.2f} USD</b>\n"
        f"• Solscan Proof: <a href='{solscan}'>{tx_signature[:24]}...</a>\n"
        f"• Total Supply Deflated: <b>{total_deflated_str}</b>"
    )
    return dispatch_proactive_alert("onchain_burn", title, msg, level="INFO", force=True)


def notify_wallet_low_balance(current_sol: float, floor_sol: float = 0.015) -> Dict[str, Any]:
    """Alert operator when hot wallet SOL balance drops near gas floor."""
    title = "Hot Wallet Gas Buffer Alert"
    msg = (
        f"Current SOL balance: <b>{current_sol:.6f} SOL</b>\n"
        f"Safety gas floor: <b>{floor_sol:.4f} SOL</b>\n"
        f"Please send ~0.05 SOL to hot wallet <code>6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt</code> to maintain uninterrupted autonomous buybacks."
    )
    return dispatch_proactive_alert("low_sol_buffer", title, msg, level="WARNING")


def _md_to_tg_html(text: str) -> str:
    """Escape raw HTML chars safely and convert Markdown bold/inline-code to Telegram HTML."""
    escaped = html.escape(str(text or ""), quote=False)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    return escaped


def notify_system_improvements(
    sol_balance: float,
    token_balance: float,
    improvements: list,
) -> Dict[str, Any]:
    """Send briefing report of autonomous system improvements to operator."""
    title = "Relatório de Melhorias & Evolução do Sistema"
    items_html = "\n".join([f"• {_md_to_tg_html(item)}" for item in improvements])
    msg = (
        f"📊 <b>Estado Operacional:</b>\n"
        f"• Saldo SOL: <b>{sol_balance:.6f} SOL</b>\n"
        f"• Saldo $Conway-Sol: <b>{token_balance:,.2f} tokens</b>\n\n"
        f"🛠️ <b>Melhorias Executadas & Evolução:</b>\n"
        f"{items_html}\n\n"
        f"✅ <i>O agente continua gerenciando o sistema com auto-recuperação e estabilidade total.</i>"
    )
    return dispatch_proactive_alert("system_improvements", title, msg, level="INFO", force=True)


