"""Community manager — the agent builds its own community autonomously.

Responsibilities:
    - Post generated content to the configured webhook (Discord/Telegram/Slack).
    - Track livestream chat interactions and reply via the existing chat endpoint.
    - Run a daily digest that audits the network and tells the community what it saw.
    - Reward engagement (track viewers, count interactions, persist leaderboards).

Every operation is fail-closed and rate-gated. The manager never blocks the autonomy loop.
"""
from __future__ import annotations

import logging
import math
import time
from typing import Any, Dict, Optional

from config import config
from database import get_db, log_audit

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configurable gates (fail-closed — all OFF unless explicitly enabled).
# ---------------------------------------------------------------------------
def _flag(name: str, default: str = "false") -> bool:
    raw = getattr(config, name, None)
    if raw is None:
        raw = default
    return str(raw).lower() == "true"


ENABLED = _flag("COMMUNITY_ENABLED", "false")
WEBHOOK = (config.AUTONOMOUS_NOTIFY_WEBHOOK or "").strip()
MAX_POSTS_PER_HOUR = int(getattr(config, "COMMUNITY_MAX_POSTS_HOUR", "6"))
DIGEST_INTERVAL_S = float(getattr(config, "COMMUNITY_DIGEST_INTERVAL_S", "86400"))


# ---------------------------------------------------------------------------
# DB helpers (community_kv table)
# ---------------------------------------------------------------------------
def _kv_get(key: str, default: str = "") -> str:
    try:
        with get_db() as conn:
            row = conn.execute("SELECT value FROM community_kv WHERE key = ?", (key,)).fetchone()
            return row[0] if row else default
    except Exception:
        return default


def _kv_set(key: str, value: str) -> None:
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO community_kv (key, value, updated_at) VALUES (?, ?, ?)",
                (key, value, time.time()),
            )
            conn.commit()
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


def _safe_kv_int(key: str, default: int = 0) -> int:
    raw = _kv_get(key, str(default))
    try:
        val = int(float(raw))
        return val
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_kv_float(key: str, default: float = 0.0) -> float:
    raw = _kv_get(key, str(default))
    try:
        val = float(raw)
        return val if math.isfinite(val) else default
    except (TypeError, ValueError):
        return default


def _kv_inc(key: str) -> int:
    cur = _safe_kv_int(key, 0) + 1
    _kv_set(key, str(cur))
    return cur


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def post_to_community(text: str, event: str = "community_post") -> bool:
    """Post a generated message to the configured webhook. Returns True if sent."""
    if not ENABLED or not WEBHOOK:
        return False
    # rate gate
    hour_key = f"posts_{int(time.time()) // 3600}"
    if _safe_kv_int(hour_key, 0) >= MAX_POSTS_PER_HOUR:
        log.info("community.post_to_community rate-gated (%d/h)", MAX_POSTS_PER_HOUR)
        return False

    from alerting import send_alert

    sent = send_alert(event, text)
    if sent:
        _kv_inc(hour_key)
        _kv_inc("total_posts_sent")
        log_audit("COMMUNITY_POST", "INFO", f"post sent ({len(text)} chars)")
    return sent


def record_viewer_interaction(username: str) -> int:
    """Record a viewer chat interaction. Returns total interactions for that viewer."""
    clean_user = str(username or "").strip()[:64]
    if not clean_user:
        return 0
    key = f"viewer_{clean_user}"
    total = _kv_inc(key)
    _kv_inc("total_interactions")
    # top-viewer tracking
    top_count = _safe_kv_int("top_viewer_count", 0)
    if total > top_count:
        _kv_set("top_viewer", clean_user)
        _kv_set("top_viewer_count", str(total))
    return total


def record_holder(address: str) -> int:
    """Record a unique $CONWAY holder. Returns total unique holders."""
    clean_addr = str(address or "").strip()
    if not clean_addr:
        return 0
    key = f"holder_{clean_addr}"
    existed = _kv_get(key, "0") != "0"
    count = _kv_inc(key)
    if not existed:
        _kv_inc("unique_holders")
    return count


def should_run_digest() -> bool:
    """True iff at least DIGEST_INTERVAL_S elapsed since the last digest."""
    last = _safe_kv_float("last_digest_at", 0.0)
    return (time.time() - last) >= DIGEST_INTERVAL_S


def mark_digest_run() -> None:
    _kv_set("last_digest_at", str(time.time()))


def get_stats() -> Dict[str, Any]:
    """Return community stats for the dashboard."""
    return {
        "enabled": ENABLED,
        "webhook_configured": bool(WEBHOOK),
        "total_posts_sent": _safe_kv_int("total_posts_sent", 0),
        "total_interactions": _safe_kv_int("total_interactions", 0),
        "unique_holders": _safe_kv_int("unique_holders", 0),
        "top_viewer": _kv_get("top_viewer", ""),
        "top_viewer_count": _safe_kv_int("top_viewer_count", 0),
        "last_digest_at": _safe_kv_float("last_digest_at", 0.0),
        "max_posts_per_hour": MAX_POSTS_PER_HOUR,
    }


def ensure_tables() -> None:
    """Create community_kv table if missing. Idempotent."""
    try:
        with get_db() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS community_kv (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("community.ensure_tables falhou: %s", exc)


# ---------------------------------------------------------------------------
# Lifecycle (called from main.py startup)
# ---------------------------------------------------------------------------
def init_community() -> None:
    """Idempotent initialization. Safe to call multiple times."""
    ensure_tables()
    log.info("Community manager initialized (enabled=%s, webhook=%s)", ENABLED, bool(WEBHOOK))
