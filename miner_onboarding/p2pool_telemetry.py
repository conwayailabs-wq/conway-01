"""Read-only P2Pool Mini Stratum telemetry reader (local + community VPS).

Reads P2Pool's `local/stratum` JSON file from:
  1. Local `P2POOL_DATA_API_DIR` (if configured and present)
  2. Remote community VPS via SSH (`CONWAY_VPS_P2POOL_HOST`, opt-in, cached 30s)

Security guarantees:
  - Strictly read-only (`cat /var/lib/p2pool/local/stratum` via BatchMode SSH).
  - Strict SSH target validation (rejects leading '-' or shell metacharacters).
  - Strips raw worker IPs and worker identifiers from public telemetry.
  - Zero subprocess calls when `CONWAY_VPS_P2POOL_HOST` is unset.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)

_SAFE_SSH_TARGET_RE = re.compile(r"^(?:[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}@)?[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
_SAFE_WORKER_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$")
_VPS_CACHE_TTL_SEC = 30.0
_VPS_STALE_MAX_SEC = 300.0
_VPS_CACHE: Dict[str, Any] = {
    "host": "",
    "data": None,
    "raw": "",
    "extended": None,
    "ts": 0.0,
    "last_success_ts": 0.0,
}
_SNAPSHOT_CACHE: Dict[str, Any] = {"data": None, "ts": 0.0}
_SNAPSHOT_CACHE_TTL_SEC = 30.0

STATUS_ONLINE = "ONLINE"
STATUS_DEGRADED = "DEGRADED"
STATUS_OFFLINE = "OFFLINE"
STATUS_UNKNOWN = "UNKNOWN"
STATUS_NOT_CONFIGURED = "NOT_CONFIGURED"

OPERATOR_MONERO_WALLET = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
_VPS_LOCK = threading.Lock()
_VPS_REFRESH_IN_PROGRESS = False
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def is_valid_vps_host(raw: str) -> bool:
    """Validate optional user@host or hostname target (no flags, spaces, or metacharacters)."""
    target = (raw or "").strip()
    if not target or target.startswith("-"):
        return False
    return bool(_SAFE_SSH_TARGET_RE.match(target))


def _nonneg_int(val: Any) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        return 0
    return num if num > 0 else 0


def _nonneg_float(val: Any) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(num) or num < 0.0:
        return 0.0
    return num


def parse_p2pool_stratum_json(raw_text: str) -> Optional[Dict[str, Any]]:
    """Parse P2Pool `local/stratum` JSON safely without exposing worker IPs."""
    if not raw_text or not raw_text.strip():
        return None
    try:
        data = json.loads(raw_text)
    except Exception as exc:
        _log.debug("p2pool stratum json parse failed: %s", exc)
        return None
    if not isinstance(data, dict):
        return None

    def _opt(key: str) -> Optional[float]:
        if key not in data:
            return None
        try:
            num = float(data.get(key))
        except (TypeError, ValueError):
            return None
        return round(num, 1) if math.isfinite(num) and num >= 0.0 else None

    hps_15m, hps_1h, hps_24h = _opt("hashrate_15m"), _opt("hashrate_1h"), _opt("hashrate_24h")
    connections = _nonneg_int(data.get("connections"))
    shares_found = _nonneg_int(data.get("shares_found"))
    shares_failed = _nonneg_int(data.get("shares_failed"))
    return {
        # P2Pool stratum has no instantaneous rate: the shortest window (15m) is
        # the closest "current" value. NEVER fall back to 1h/24h averages.
        "hashrate_hps": hps_15m if hps_15m is not None else 0.0,
        "hashrate_window": "15m" if hps_15m is not None else "UNAVAILABLE",
        "hashrate_15m_hps": hps_15m,
        "hashrate_1h_hps": hps_1h,
        "hashrate_24h_hps": hps_24h,
        "workers_connected": connections,
        "shares_accepted": shares_found,
        "shares_rejected": shares_failed,
    }


def _is_raw_wallet_prefix(tag: str, pool_wallet: str) -> bool:
    """Return True when a worker tag is actually a truncated Monero address."""
    if not tag:
        return True
    if pool_wallet and len(tag) >= 16 and pool_wallet.startswith(tag):
        return True
    if len(tag) >= 28 and tag[0] in ("4", "8") and tag.isalnum():
        return True
    return False


def parse_p2pool_worker_contributions(raw_text: str) -> List[Dict[str, Any]]:
    """Parse sanitized worker telemetry from P2Pool `local/stratum` JSON.

    Never exposes worker IP addresses or ports. Ignores default `"x"` passwords
    and truncated Monero wallet addresses; aggregates multiple rigs sharing the
    same normalized worker tag.
    """
    if not raw_text or not raw_text.strip():
        return []
    try:
        data = json.loads(raw_text)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []

    raw_workers = data.get("workers")
    if not isinstance(raw_workers, list):
        return []
    pool_wallet = str(data.get("wallet") or "").strip()

    agg: Dict[str, Dict[str, Any]] = {}
    for entry in raw_workers:
        if not isinstance(entry, str):
            continue
        parts = entry.split(",", 4)
        if len(parts) < 5:
            continue
        uptime_s = _nonneg_int(parts[1])
        difficulty = _nonneg_int(parts[2])
        hps = _nonneg_float(parts[3])
        raw_tag = parts[4].strip()
        if not raw_tag or raw_tag.lower() == "x":
            continue
        if _is_raw_wallet_prefix(raw_tag, pool_wallet):
            continue
        if not _SAFE_WORKER_TAG_RE.match(raw_tag):
            continue

        norm = raw_tag.lower()
        cur = agg.get(norm)
        if cur is None:
            agg[norm] = {
                "worker_tag": norm,
                "display_tag": raw_tag,
                "uptime_s": uptime_s,
                "difficulty": difficulty,
                "hashrate_hps": round(hps, 1),
            }
        else:
            cur["uptime_s"] = max(cur["uptime_s"], uptime_s)
            cur["difficulty"] = max(cur["difficulty"], difficulty)
            cur["hashrate_hps"] = round(cur["hashrate_hps"] + hps, 1)

    return sorted(agg.values(), key=lambda x: (-x["hashrate_hps"], x["worker_tag"]))


def _read_local_stratum() -> Optional[Dict[str, Any]]:
    data_dir = (os.getenv("P2POOL_DATA_API_DIR") or "").strip()
    if not data_dir:
        return None
    stratum_path = os.path.join(data_dir, "local", "stratum")
    if not os.path.isfile(stratum_path):
        return None
    try:
        with open(stratum_path, "r", encoding="utf-8", errors="ignore") as f:
            return parse_p2pool_stratum_json(f.read(65536))
    except Exception as exc:
        _log.debug("local p2pool stratum read failed: %s", exc)
        return None


_VPS_BATCH_CMD = (
    "printf '===STRATUM===\\n'; cat /var/lib/p2pool/local/stratum 2>/dev/null || true; "
    "printf '\\n===POOL===\\n'; cat /var/lib/p2pool/pool/stats 2>/dev/null || true; "
    "printf '\\n===P2P===\\n'; cat /var/lib/p2pool/local/p2p 2>/dev/null || true; "
    "printf '\\n===NETWORK===\\n'; cat /var/lib/p2pool/network/stats 2>/dev/null || true"
)


def _safe_json_loads(raw_text: str) -> Optional[Dict[str, Any]]:
    if not raw_text or not raw_text.strip():
        return None
    try:
        obj = json.loads(raw_text.strip())
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _parse_vps_batch_output(stdout: str) -> Dict[str, Any]:
    """Parse either delimited 4-file P2Pool batch output or single-JSON stratum fallback."""
    text = stdout or ""
    if "===STRATUM===" not in text:
        return {
            "stratum_raw": text,
            "stratum": _safe_json_loads(text),
            "pool": None,
            "p2p": None,
            "network": None,
        }
    sections: Dict[str, str] = {}
    markers = ("===STRATUM===", "===POOL===", "===P2P===", "===NETWORK===")
    positions = [(text.find(m), m) for m in markers if text.find(m) != -1]
    positions.sort()
    for idx, (pos, marker) in enumerate(positions):
        start = pos + len(marker)
        end = positions[idx + 1][0] if idx + 1 < len(positions) else len(text)
        sections[marker] = text[start:end].strip()
    s_raw = sections.get("===STRATUM===", "")
    return {
        "stratum_raw": s_raw,
        "stratum": _safe_json_loads(s_raw),
        "pool": _safe_json_loads(sections.get("===POOL===", "")),
        "p2p": _safe_json_loads(sections.get("===P2P===", "")),
        "network": _safe_json_loads(sections.get("===NETWORK===", "")),
    }


def _infer_sidechain_name(pool_obj: Optional[Dict[str, Any]]) -> str:
    """Infer P2Pool sidechain name from pool/stats without hardcoding."""
    if not isinstance(pool_obj, dict):
        return "UNKNOWN"
    pool_stats = pool_obj.get("pool_statistics") if isinstance(pool_obj.get("pool_statistics"), dict) else pool_obj
    explicit = str(pool_stats.get("sidechain") or pool_obj.get("sidechain") or "").strip().lower()
    if explicit in ("main", "default"):
        return "P2Pool Main"
    if explicit == "mini":
        return "P2Pool Mini"
    if explicit == "nano":
        return "P2Pool Nano"
    diff = _nonneg_float(pool_stats.get("sidechainDifficulty") or pool_stats.get("sidechain_difficulty"))
    win = _nonneg_int(pool_stats.get("pplnsWindowSize") or pool_stats.get("pplns_window_size"))
    if diff <= 0:
        return "UNKNOWN"
    if win > 0 and win < 1000 and diff >= 1_000_000_000:
        return "P2Pool Main"
    if diff >= 200_000_000:
        return "P2Pool Mini"
    return "P2Pool Nano"


def _read_local_p2pool_extended() -> Optional[Dict[str, Any]]:
    data_dir = (os.getenv("P2POOL_DATA_API_DIR") or "").strip()
    if not data_dir:
        return None
    mapping = {
        "stratum": os.path.join(data_dir, "local", "stratum"),
        "pool": os.path.join(data_dir, "pool", "stats"),
        "p2p": os.path.join(data_dir, "local", "p2p"),
        "network": os.path.join(data_dir, "network", "stats"),
    }
    out: Dict[str, Any] = {}
    found_any = False
    for key, fpath in mapping.items():
        if os.path.isfile(fpath):
            try:
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    parsed = _safe_json_loads(f.read(65536))
                    if parsed is not None:
                        out[key] = parsed
                        found_any = True
            except Exception as exc:
                __import__("logging").getLogger(__name__).debug("p2pool_telemetry: unreadable file %s: %s", fpath, exc)
    return out if found_any else None


def _is_loopback_http_url(url: str) -> bool:
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
    except Exception:
        return False
    return parsed.scheme in ("http", "https") and (parsed.hostname in ("127.0.0.1", "localhost", "::1"))


def _read_local_xmrig_http_stats(timeout: float = 0.4) -> Dict[str, Any]:
    """Read-only loopback XMRig HTTP API (/2/summary) reader. Disabled unless XMRIG_HTTP_URL is set."""
    import urllib.request

    url = (os.getenv("XMRIG_HTTP_URL") or "").strip()
    if not url:
        return {
            "configured": False,
            "status": STATUS_NOT_CONFIGURED,
            "algorithm": None,
            "randomx_mode": "UNKNOWN",
            "hashrate_10s": None,
            "hashrate_60s": None,
            "hashrate_15m": None,
            "hugepages_allocated": None,
            "hugepages_total": None,
            "donate_level": None,
            "shares_accepted": None,
            "shares_rejected": None,
        }
    if not _is_loopback_http_url(url):
        _log.warning("XMRIG_HTTP_URL rejected (must be loopback 127.0.0.1/localhost)")
        return {
            "configured": False,
            "status": STATUS_OFFLINE,
            "algorithm": None,
            "randomx_mode": "UNKNOWN",
            "hashrate_10s": None,
            "hashrate_60s": None,
            "hashrate_15m": None,
            "hugepages_allocated": None,
            "hugepages_total": None,
            "donate_level": None,
            "shares_accepted": None,
            "shares_rejected": None,
        }
    endpoint = url.rstrip("/")
    if not endpoint.endswith("/summary"):
        endpoint = f"{endpoint}/2/summary"
    headers = {"Accept": "application/json"}
    token = (os.getenv("XMRIG_HTTP_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        req = urllib.request.Request(endpoint, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if not isinstance(data, dict):
            raise ValueError("invalid xmrig summary json")
        hr = (data.get("hashrate") or {}).get("total") or [None, None, None]
        hp = data.get("hugepages") or [None, None]
        res = data.get("results") or {}
        rx_mode = str(data.get("randomx_mode") or "").strip().lower()
        if not rx_mode:
            # Infer from hugepages_total when XMRig exposes dataset allocation (>=1024 pages = fast)
            if isinstance(hp, list) and len(hp) >= 2 and isinstance(hp[1], (int, float)):
                rx_mode = "fast" if int(hp[1]) >= 1024 else "light"
            else:
                rx_mode = "UNKNOWN"
        return {
            "configured": True,
            "status": STATUS_ONLINE,
            "algorithm": str(data.get("algo") or "") or None,
            "randomx_mode": rx_mode,
            "hashrate_10s": round(_nonneg_float(hr[0]), 2) if len(hr) > 0 and hr[0] is not None else None,
            "hashrate_60s": round(_nonneg_float(hr[1]), 2) if len(hr) > 1 and hr[1] is not None else None,
            "hashrate_15m": round(_nonneg_float(hr[2]), 2) if len(hr) > 2 and hr[2] is not None else None,
            "hugepages_allocated": _nonneg_int(hp[0]) if isinstance(hp, list) and len(hp) > 0 and hp[0] is not None else None,
            "hugepages_total": _nonneg_int(hp[1]) if isinstance(hp, list) and len(hp) > 1 and hp[1] is not None else None,
            "donate_level": _nonneg_int(data.get("donate_level")) if data.get("donate_level") is not None else None,
            "shares_accepted": _nonneg_int(res.get("shares_good")) if res.get("shares_good") is not None else None,
            "shares_rejected": max(0, _nonneg_int(res.get("shares_total")) - _nonneg_int(res.get("shares_good"))) if res.get("shares_total") is not None else None,
        }
    except Exception as exc:
        _log.debug("xmrig http summary probe failed: %s", exc)
        return {
            "configured": True,
            "status": STATUS_OFFLINE,
            "algorithm": None,
            "randomx_mode": "UNKNOWN",
            "hashrate_10s": None,
            "hashrate_60s": None,
            "hashrate_15m": None,
            "hugepages_allocated": None,
            "hugepages_total": None,
            "donate_level": None,
            "shares_accepted": None,
            "shares_rejected": None,
        }


def _fetch_vps_stratum_sync(target: str) -> Optional[Dict[str, Any]]:
    """Run BatchMode SSH telemetry read (stratum + pool/stats + local/p2p + network/stats) and update _VPS_CACHE."""
    try:
        res = subprocess.run(
            [
                "ssh",
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=3",
                "-o", "StrictHostKeyChecking=accept-new",
                target,
                _VPS_BATCH_CMD,
            ],
            capture_output=True,
            text=True,
            timeout=4.0,
            creationflags=_CREATE_NO_WINDOW,
        )
    except Exception as exc:
        _log.debug("vps p2pool ssh telemetry skipped: %s", exc)
        _VPS_CACHE["host"] = target
        _VPS_CACHE["ts"] = time.time()
        return _VPS_CACHE.get("data")

    if res.returncode != 0:
        _log.debug("vps p2pool ssh exited with code %s", res.returncode)
        _VPS_CACHE["host"] = target
        _VPS_CACHE["ts"] = time.time()
        return _VPS_CACHE.get("data")

    batch = _parse_vps_batch_output(res.stdout)
    stratum_raw = str(batch.get("stratum_raw") or "")
    parsed = parse_p2pool_stratum_json(stratum_raw)
    _VPS_CACHE["host"] = target
    _VPS_CACHE["ts"] = time.time()
    if parsed is not None:
        _VPS_CACHE["data"] = parsed
        _VPS_CACHE["raw"] = stratum_raw
        _VPS_CACHE["extended"] = batch
        _VPS_CACHE["last_success_ts"] = _VPS_CACHE["ts"]
        return parsed
    return _VPS_CACHE.get("data")


def _read_vps_stratum(host: str, use_cache: bool = True) -> Optional[Dict[str, Any]]:
    global _VPS_REFRESH_IN_PROGRESS

    target = (host or "").strip()
    if not is_valid_vps_host(target):
        return None

    now = time.time()
    age = now - float(_VPS_CACHE.get("ts") or 0.0)
    if use_cache and _VPS_CACHE.get("host") == target:
        cached = _VPS_CACHE.get("data")
        if age < _VPS_CACHE_TTL_SEC:
            return cached
        # Serve stale cached telemetry non-blocking and refresh in background so HTTP threads never stall 4s on SSH.
        if cached is not None and age < _VPS_STALE_MAX_SEC and os.getenv("TEST_ENV") != "true":
            with _VPS_LOCK:
                if not _VPS_REFRESH_IN_PROGRESS:
                    _VPS_REFRESH_IN_PROGRESS = True

                    def _bg_refresh() -> None:
                        global _VPS_REFRESH_IN_PROGRESS
                        try:
                            _fetch_vps_stratum_sync(target)
                        finally:
                            with _VPS_LOCK:
                                _VPS_REFRESH_IN_PROGRESS = False

                    threading.Thread(target=_bg_refresh, daemon=True, name="vps-p2pool-refresh").start()
            return cached

    with _VPS_LOCK:
        if use_cache and _VPS_CACHE.get("host") == target:
            if (time.time() - float(_VPS_CACHE.get("ts") or 0.0)) < _VPS_CACHE_TTL_SEC:
                return _VPS_CACHE.get("data")
        elif _VPS_CACHE.get("host") != target:
            _VPS_CACHE["data"] = None
            _VPS_CACHE["raw"] = ""
            _VPS_CACHE["extended"] = None
            _VPS_CACHE["ts"] = 0.0
            _VPS_CACHE["last_success_ts"] = 0.0
        return _fetch_vps_stratum_sync(target)


def read_vps_worker_contributions(use_cache: bool = True) -> List[Dict[str, Any]]:
    """Read sanitized worker contributions from local and/or cached VPS stratum JSON.

    Zero subprocess calls when `CONWAY_VPS_P2POOL_HOST` is unset.
    """
    merged: Dict[str, Dict[str, Any]] = {}

    def _merge(items: List[Dict[str, Any]]) -> None:
        for item in items:
            norm = item["worker_tag"]
            cur = merged.get(norm)
            if cur is None:
                merged[norm] = dict(item)
            else:
                cur["uptime_s"] = max(cur["uptime_s"], item["uptime_s"])
                cur["difficulty"] = max(cur["difficulty"], item["difficulty"])
                cur["hashrate_hps"] = round(cur["hashrate_hps"] + item["hashrate_hps"], 1)

    data_dir = (os.getenv("P2POOL_DATA_API_DIR") or "").strip()
    if data_dir:
        stratum_path = os.path.join(data_dir, "local", "stratum")
        if os.path.isfile(stratum_path):
            try:
                with open(stratum_path, "r", encoding="utf-8", errors="ignore") as f:
                    _merge(parse_p2pool_worker_contributions(f.read(65536)))
            except Exception as exc:
                _log.debug("local p2pool workers read failed: %s", exc)

    vps_host = (os.getenv("CONWAY_VPS_P2POOL_HOST") or "").strip()
    if vps_host:
        _read_vps_stratum(vps_host, use_cache=use_cache)
        if _VPS_CACHE.get("host") == vps_host and _VPS_CACHE.get("raw"):
            _merge(parse_p2pool_worker_contributions(str(_VPS_CACHE["raw"])))

    return sorted(merged.values(), key=lambda x: (-x["hashrate_hps"], x["worker_tag"]))


def _read_local_xmrig_log_stats(max_age_sec: float = 180.0) -> Optional[Dict[str, Any]]:
    """Read live hashrate and accepted shares from local xmrig_supervisor.log when fresh.

    Returns None if the log file does not exist or has not been updated within
    `max_age_sec` seconds (ensuring stopped miners always report 0 H/s).
    """
    log_path = (os.getenv("XMRIG_LOG_PATH") or "").strip()
    if not log_path:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        log_path = os.path.join(repo_root, "logs", "xmrig_supervisor.log")
    if not os.path.isfile(log_path):
        return None
    try:
        age = time.time() - os.path.getmtime(log_path)
        if age > max_age_sec:
            return None
        size = os.path.getsize(log_path)
        with open(log_path, "rb") as f:
            if size > 16384:
                f.seek(size - 16384)
            tail = f.read().decode("utf-8", errors="ignore")
    except Exception as exc:
        _log.debug("xmrig log telemetry read failed: %s", exc)
        return None

    # Example: miner    speed 10s/60s/15m 541.1 442.6 465.1 H/s max 1036.9 H/s
    speed_matches = re.findall(
        r"speed\s+10s/60s/15m\s+([0-9.]+|n/a)\s+([0-9.]+|n/a)\s+([0-9.]+|n/a)\s+H/s",
        tail,
    )
    hps = 0.0
    if speed_matches:
        s10, s60, s15 = speed_matches[-1]
        for cand in (s60, s10, s15):
            if cand != "n/a":
                val = _nonneg_float(cand)
                if val > 0.0:
                    hps = round(val, 1)
                    break

    # Example: cpu      accepted (672/0) diff 12781 (123 ms)
    acc_matches = re.findall(r"accepted\s+\((\d+)/(\d+)\)", tail)
    accepted = _nonneg_int(acc_matches[-1][0]) if acc_matches else 0
    rejected = _nonneg_int(acc_matches[-1][1]) if acc_matches else 0

    if hps <= 0.0 and accepted <= 0:
        return None
    return {
        "hashrate_hps": hps,
        "workers_connected": 1 if hps > 0.0 else 0,
        "shares_accepted": accepted,
        "shares_rejected": rejected,
    }


def read_combined_p2pool_stratum_stats(use_cache: bool = True) -> Dict[str, Any]:
    """Combine measured local + community VPS P2Pool Mini stratum stats."""
    sources: List[str] = []
    total_hps = 0.0
    total_workers = 0
    total_accepted = 0
    total_rejected = 0

    local_stats = _read_local_stratum()
    if local_stats is not None:
        sources.append("local")
        total_hps += local_stats["hashrate_hps"]
        total_workers += local_stats["workers_connected"]
        total_accepted += local_stats["shares_accepted"]
        total_rejected += local_stats["shares_rejected"]

    vps_host = (os.getenv("CONWAY_VPS_P2POOL_HOST") or "").strip()
    if vps_host:
        vps_stats = _read_vps_stratum(vps_host, use_cache=use_cache)
        if vps_stats is not None:
            sources.append("vps")
            total_hps += vps_stats["hashrate_hps"]
            total_workers += vps_stats["workers_connected"]
            total_accepted += vps_stats["shares_accepted"]
            total_rejected += vps_stats["shares_rejected"]

    if not sources:
        xmrig_stats = _read_local_xmrig_log_stats()
        if xmrig_stats is not None:
            sources.append("xmrig_local")
            total_hps += xmrig_stats["hashrate_hps"]
            total_workers += xmrig_stats["workers_connected"]
            total_accepted += xmrig_stats["shares_accepted"]
            total_rejected += xmrig_stats["shares_rejected"]

    return {
        "measured": bool(sources),
        "hashrate_hps": round(total_hps, 1),
        "workers_connected": total_workers,
        "shares_accepted": total_accepted,
        "shares_rejected": total_rejected,
        "sources": sources,
    }


def _probe_local_monerod(
    rpc_url: str = "http://127.0.0.1:18081/json_rpc",
    log_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Read-only probe of local monerod RPC (127.0.0.1:18081) with optional MONEROD_LOG_PATH fallback."""
    import urllib.request

    if log_path is None:
        log_path = (os.getenv("MONEROD_LOG_PATH") or "").strip()

    try:
        rpc_payload = json.dumps({"jsonrpc": "2.0", "id": "0", "method": "get_info"}).encode("utf-8")
        req = urllib.request.Request(rpc_url, data=rpc_payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=0.35) as resp:
            r_data = json.loads(resp.read().decode("utf-8")).get("result", {})
            h = r_data.get("height")
            th = r_data.get("target_height") or h
            if h is not None:
                h_int = int(h)
                th_int = int(th or h_int)
                sync_pct = round((h_int / th_int) * 100, 1) if th_int > 0 else 0.0
                synced = bool(r_data.get("synchronized", False)) or (th_int > 0 and sync_pct >= 99.9)
                return {
                    "status": STATUS_ONLINE if synced else STATUS_DEGRADED,
                    "synced": synced,
                    "height": h_int,
                    "target_height": th_int,
                    "sync_pct": sync_pct,
                    "source": "monerod_rpc",
                }
    except Exception as exc:
        _log.debug("monerod RPC probe failed: %s", exc)

    try:
        if log_path and os.path.exists(log_path):
            with open(log_path, "rb") as lf:
                lf.seek(max(0, os.path.getsize(log_path) - 8000))
                tail = lf.read().decode("utf-8", errors="ignore")
                m = re.findall(r"Synced (\d+)/(\d+)", tail)
                if m:
                    last_h, last_th = int(m[-1][0]), int(m[-1][1])
                    sync_pct = round((last_h / last_th) * 100, 1) if last_th > 0 else 0.0
                    synced = (last_th > 0 and last_h >= last_th) or (sync_pct >= 99.9)
                    return {
                        "status": STATUS_ONLINE if synced else STATUS_DEGRADED,
                        "synced": synced,
                        "height": last_h,
                        "target_height": last_th,
                        "sync_pct": sync_pct,
                        "source": "bitmonero_log",
                    }
    except Exception as exc:
        _log.debug("monero log sync parse skipped: %s", exc)

    return {
        "status": STATUS_OFFLINE,
        "synced": False,
        "height": None,
        "target_height": None,
        "sync_pct": None,
        "source": "unavailable",
    }


def _query_verified_operator_payouts() -> Dict[str, Any]:
    """Read-only query for verified ConwayAI operator XMR payouts (excludes community payouts and simulated rows)."""
    verified_xmr = 0.0
    pending_xmr = 0.0
    source = "unavailable"
    try:
        from database import get_db

        with get_db() as conn:
            tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "xmr_operator_payouts" in tbls:
                from miner_onboarding.xmr_watchonly import summarize_operator_payouts

                summary = summarize_operator_payouts(conn)
                verified_xmr = float(summary["verified_xmr"])
                pending_xmr = float(summary["pending_maturity_xmr"])
                source = "xmr_watchonly_ledger"
            elif "miner_variance_reconciliation" in tbls:
                row = conn.execute(
                    "SELECT COALESCE(SUM(actual_p2pool_reward_xmr), 0.0) FROM miner_variance_reconciliation"
                ).fetchone()
                verified_xmr = round(float(row[0] or 0.0), 8) if row else 0.0
                source = "miner_variance_reconciliation"
    except Exception as exc:
        _log.debug("verified operator payout query skipped: %s", exc)

    return {
        "verified_xmr": verified_xmr,
        "pending_maturity_xmr": pending_xmr,
        "community_payouts_excluded": True,
        "verification_source": source,
    }


def _check_wallet_rpc_status() -> Dict[str, Any]:
    """Check whether watch-only monero-wallet-rpc is configured (never starts RPC or reads keys)."""
    from miner_onboarding.xmr_watchonly import is_watchonly_enabled

    rpc_url = (os.getenv("CONWAY_MONERO_WALLET_RPC_URL") or "").strip()
    if not rpc_url:
        return {
            "address": OPERATOR_MONERO_WALLET,
            "role": "OPERATOR_TREASURY",
            "wallet_rpc_status": STATUS_NOT_CONFIGURED,
            "monitoring_available": False,
        }
    if not is_watchonly_enabled():
        return {
            "address": OPERATOR_MONERO_WALLET,
            "role": "OPERATOR_TREASURY",
            "wallet_rpc_status": STATUS_OFFLINE,
            "monitoring_available": False,
        }
    return {
        "address": OPERATOR_MONERO_WALLET,
        "role": "OPERATOR_TREASURY",
        "wallet_rpc_status": STATUS_ONLINE,
        "monitoring_available": True,
    }


def _query_watchonly_reconciliation_state(network_height: Optional[int] = None) -> Dict[str, Any]:
    """Read-only query of xmr_watchonly_state reconciliation height and lag."""
    last_h: Optional[int] = None
    last_ts: Optional[float] = None
    try:
        from database import get_db

        with get_db() as conn:
            tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "xmr_watchonly_state" in tbls:
                row = conn.execute(
                    "SELECT last_reconciled_height, last_sync_ts FROM xmr_watchonly_state WHERE id = 'operator_wallet'"
                ).fetchone()
                if row:
                    last_h = int(row[0] or 0)
                    last_ts = float(row[1] or 0.0) if row[1] else None
    except Exception as exc:
        _log.debug("watchonly reconciliation state query skipped: %s", exc)

    lag_blocks: Optional[int] = None
    if last_h is not None and network_height is not None and network_height > 0:
        lag_blocks = max(0, int(network_height) - int(last_h))
    return {
        "last_reconciled_height": last_h,
        "last_sync_ts": last_ts,
        "lag_blocks": lag_blocks,
        "stale": bool(lag_blocks is not None and lag_blocks > 720),
    }


def build_mining_state_snapshot(
    use_cache: bool = True,
    max_stale_sec: float = 120.0,
    now_ts: Optional[float] = None,
    db_registered_miners: Optional[int] = None,
) -> Dict[str, Any]:
    """Build the single authoritative MiningStateSnapshot (m1.2) for ConwayAI's Monero infrastructure."""
    import datetime

    now = float(now_ts if now_ts is not None else time.time())
    monerod_info = _probe_local_monerod()
    local_stratum = _read_local_stratum()
    xmrig_http = _read_local_xmrig_http_stats()

    vps_host = (os.getenv("CONWAY_VPS_P2POOL_HOST") or "").strip()
    vps_configured = bool(vps_host) and is_valid_vps_host(vps_host)
    vps_stratum: Optional[Dict[str, Any]] = None
    vps_last_success_ts: Optional[float] = None
    vps_age_sec: Optional[float] = None
    vps_stale = False

    if not vps_configured:
        vps_status = STATUS_NOT_CONFIGURED
    else:
        vps_stratum = _read_vps_stratum(vps_host, use_cache=use_cache)
        raw_success_ts = float(_VPS_CACHE.get("last_success_ts") or 0.0)
        if vps_stratum is not None and raw_success_ts > 0.0:
            vps_last_success_ts = raw_success_ts
            vps_age_sec = round(max(0.0, now - raw_success_ts), 1)
            vps_stale = vps_age_sec > max_stale_sec
            vps_status = STATUS_DEGRADED if vps_stale else STATUS_ONLINE
        elif vps_stratum is not None:
            vps_last_success_ts = now
            vps_age_sec = 0.0
            vps_status = STATUS_ONLINE
        else:
            vps_status = STATUS_OFFLINE

    workers_list: List[Dict[str, Any]] = []
    if vps_configured:
        workers_list = read_vps_worker_contributions(use_cache=use_cache)
    elif local_stratum is not None:
        data_dir = (os.getenv("P2POOL_DATA_API_DIR") or "").strip()
        if data_dir:
            try:
                with open(os.path.join(data_dir, "local", "stratum"), "r", encoding="utf-8", errors="ignore") as f:
                    workers_list = parse_p2pool_worker_contributions(f.read(65536))
            except Exception:
                workers_list = []

    stratum_hps = 0.0
    stratum_workers = 0
    stratum_accepted = 0
    stratum_rejected = 0
    data_sources: List[str] = []
    if monerod_info["source"] != "unavailable":
        data_sources.append(monerod_info["source"])
    if local_stratum is not None:
        data_sources.append("local_stratum")
        stratum_hps += float(local_stratum.get("hashrate_hps") or 0.0)
        stratum_workers += int(local_stratum.get("workers_connected") or 0)
        stratum_accepted += int(local_stratum.get("shares_accepted") or 0)
        stratum_rejected += int(local_stratum.get("shares_rejected") or 0)
    if vps_stratum is not None:
        data_sources.append("vps_stratum")
        stratum_hps += float(vps_stratum.get("hashrate_hps") or 0.0)
        stratum_workers += int(vps_stratum.get("workers_connected") or 0)
        stratum_accepted += int(vps_stratum.get("shares_accepted") or 0)
        stratum_rejected += int(vps_stratum.get("shares_rejected") or 0)

    xmrig_log_stats: Optional[Dict[str, Any]] = None
    if local_stratum is None and vps_stratum is None:
        xmrig_log_stats = _read_local_xmrig_log_stats()
        if xmrig_log_stats is not None:
            data_sources.append("xmrig_local_log_estimate")

    hashrate_verified = (local_stratum is not None) or (vps_stratum is not None and not vps_stale)
    effective_hps = round(
        stratum_hps if (local_stratum is not None or vps_stratum is not None)
        else float((xmrig_log_stats or {}).get("hashrate_hps") or 0.0),
        1,
    )
    effective_accepted = stratum_accepted if (local_stratum is not None or vps_stratum is not None) else int((xmrig_log_stats or {}).get("shares_accepted") or 0)
    effective_rejected = stratum_rejected if (local_stratum is not None or vps_stratum is not None) else int((xmrig_log_stats or {}).get("shares_rejected") or 0)
    shares_source = "p2pool_stratum" if (local_stratum is not None or vps_stratum is not None) else ("xmrig_local_log" if xmrig_log_stats else "unavailable")

    worker_map = {str(w.get("worker_tag") or "").lower(): w for w in workers_list if isinstance(w, dict)}
    pc1_w = worker_map.get("conway_agent_01")
    pc2_w = worker_map.get("pc2_celeron_p2pool")
    detected_rx_mode = str(xmrig_http.get("randomx_mode") or "UNKNOWN")

    if pc1_w is not None:
        pc1_info = {
            "status": STATUS_DEGRADED if vps_stale else STATUS_ONLINE,
            "worker_tag": "conway_agent_01",
            "hashrate_hps": float(pc1_w.get("hashrate_hps") or 0.0),
            "mode": detected_rx_mode,
            "hashrate_classification": "ESTIMATED" if vps_stale else "LIVE_VERIFIED",
        }
    elif xmrig_http.get("status") == STATUS_ONLINE and (xmrig_http.get("hashrate_60s") or xmrig_http.get("hashrate_10s")):
        pc1_info = {
            "status": STATUS_DEGRADED,
            "worker_tag": "conway_agent_01",
            "hashrate_hps": float(xmrig_http.get("hashrate_60s") or xmrig_http.get("hashrate_10s") or 0.0),
            "mode": detected_rx_mode,
            "hashrate_classification": "ESTIMATED",
        }
    elif xmrig_log_stats is not None:
        pc1_info = {
            "status": STATUS_DEGRADED,
            "worker_tag": "conway_agent_01",
            "hashrate_hps": float(xmrig_log_stats.get("hashrate_hps") or 0.0),
            "mode": detected_rx_mode,
            "hashrate_classification": "ESTIMATED",
        }
    else:
        pc1_info = {
            "status": STATUS_OFFLINE,
            "worker_tag": "conway_agent_01",
            "hashrate_hps": 0.0,
            "mode": detected_rx_mode,
            "hashrate_classification": "UNAVAILABLE",
        }

    if pc2_w is not None:
        pc2_info = {
            "status": STATUS_DEGRADED if vps_stale else STATUS_ONLINE,
            "worker_tag": "pc2_celeron_p2pool",
            "hashrate_hps": float(pc2_w.get("hashrate_hps") or 0.0),
            "hashrate_classification": "ESTIMATED" if vps_stale else "LIVE_VERIFIED",
        }
    else:
        pc2_info = {
            "status": STATUS_UNKNOWN if not vps_configured and local_stratum is None else STATUS_OFFLINE,
            "worker_tag": "pc2_celeron_p2pool",
            "hashrate_hps": 0.0,
            "hashrate_classification": "UNAVAILABLE",
        }

    if db_registered_miners is None:
        db_registered_miners = 0
        try:
            from database import get_db

            with get_db() as conn:
                tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "miner_machines" in tbls:
                    db_registered_miners = int(conn.execute("SELECT COUNT(*) FROM miner_machines").fetchone()[0] or 0)
        except Exception:
            db_registered_miners = 0

    if vps_status == STATUS_ONLINE or (local_stratum is not None and (local_stratum.get("hashrate_hps", 0.0) > 0 or local_stratum.get("workers_connected", 0) > 0 or monerod_info["status"] == STATUS_ONLINE)):
        overall_status = STATUS_ONLINE
    elif vps_status == STATUS_DEGRADED or monerod_info["status"] == STATUS_DEGRADED or xmrig_log_stats is not None:
        overall_status = STATUS_DEGRADED
    elif monerod_info["status"] == STATUS_OFFLINE and vps_status in (STATUS_OFFLINE, STATUS_NOT_CONFIGURED):
        overall_status = STATUS_OFFLINE
    else:
        overall_status = STATUS_UNKNOWN

    last_ts = vps_last_success_ts or (now if (local_stratum is not None or monerod_info["source"] == "monerod_rpc") else None)
    last_utc = datetime.datetime.fromtimestamp(last_ts, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if last_ts else None

    # Extended P2Pool API sources (pool/stats, local/p2p, network/stats)
    ext = _VPS_CACHE.get("extended") if (vps_configured and _VPS_CACHE.get("host") == vps_host and isinstance(_VPS_CACHE.get("extended"), dict)) else _read_local_p2pool_extended()
    ext = ext or {}
    ext_stratum = ext.get("stratum") if isinstance(ext.get("stratum"), dict) else {}
    ext_pool_root = ext.get("pool") if isinstance(ext.get("pool"), dict) else {}
    ext_pool = ext_pool_root.get("pool_statistics") if isinstance(ext_pool_root.get("pool_statistics"), dict) else ext_pool_root
    ext_p2p = ext.get("p2p") if isinstance(ext.get("p2p"), dict) else {}
    ext_net = ext.get("network") if isinstance(ext.get("network"), dict) else {}

    net_height = _nonneg_int(ext_net.get("height")) or (monerod_info.get("height") if isinstance(monerod_info.get("height"), int) else None)
    net_diff = _nonneg_int(ext_net.get("difficulty")) or None
    net_reward_pico = _nonneg_int(ext_net.get("reward"))
    net_reward_xmr = round(net_reward_pico / 1_000_000_000_000, 12) if net_reward_pico > 0 else None

    last_share_ts = _nonneg_int(ext_stratum.get("last_share_found_time"))
    last_share_utc = (
        datetime.datetime.fromtimestamp(last_share_ts, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if last_share_ts > 0
        else None
    )
    sidechain_name = _infer_sidechain_name(ext_pool_root)
    reconciliation_info = _query_watchonly_reconciliation_state(network_height=net_height)

    if xmrig_http.get("status") == STATUS_ONLINE and "xmrig_http" not in data_sources:
        data_sources.append("xmrig_http")
    if ext_pool and "p2pool_pool_stats" not in data_sources:
        data_sources.append("p2pool_pool_stats")
    if ext_p2p and "p2pool_p2p" not in data_sources:
        data_sources.append("p2pool_p2p")
    if ext_net and "p2pool_network" not in data_sources:
        data_sources.append("p2pool_network")

    if hashrate_verified and bool(ext_pool) and not vps_stale:
        confidence = "HIGH"
    elif hashrate_verified and not vps_stale:
        confidence = "MEDIUM"
    elif vps_stale or overall_status == STATUS_DEGRADED:
        confidence = "STALE"
    else:
        confidence = "LOW"

    snap = {
        "schema_version": "m1.2",
        "overall_status": overall_status,
        "local_monerod": monerod_info,
        "pc1_miner": pc1_info,
        "pc2_miner": pc2_info,
        "vps_p2pool": {
            "status": vps_status,
            "endpoint": "pool.conwayagent.net:3333",
            "host_configured": vps_configured,
            "hashrate_hps": float((vps_stratum or {}).get("hashrate_hps") or 0.0),
            "stale": vps_stale,
            "age_sec": vps_age_sec,
            "last_success_ts": vps_last_success_ts,
        },
        "p2pool_sidechain": {
            "name": sidechain_name,
            "sidechain_height": _nonneg_int(ext_pool.get("sidechainHeight") or ext_pool.get("sidechain_height")) or None,
            "sidechain_difficulty": _nonneg_int(ext_pool.get("sidechainDifficulty") or ext_pool.get("sidechain_difficulty")) or None,
            "pool_hashrate_hps": _nonneg_float(ext_pool.get("hashRate") or ext_pool.get("hashrate")) or None,
            "pplns_window_size": _nonneg_int(ext_pool.get("pplnsWindowSize") or ext_pool.get("pplns_window_size")) or None,
            "miners": _nonneg_int(ext_pool.get("miners")) or None,
            "blocks_found": _nonneg_int(ext_pool.get("totalBlocksFound") or ext_pool.get("total_blocks_found")) or None,
            "peers_total": _nonneg_int(ext_p2p.get("connections")) if "connections" in ext_p2p else None,
            "peers_in": _nonneg_int(ext_p2p.get("incoming_connections")) if "incoming_connections" in ext_p2p else None,
            "peers_out": (
                max(0, _nonneg_int(ext_p2p.get("connections")) - _nonneg_int(ext_p2p.get("incoming_connections")))
                if "connections" in ext_p2p and "incoming_connections" in ext_p2p
                else None
            ),
            "zmq_last_active_s": _nonneg_int(ext_p2p.get("zmq_last_active")) if "zmq_last_active" in ext_p2p else None,
            "last_share_found_time": last_share_ts,
            "last_share_found_utc": last_share_utc,
            "current_effort_pct": round(_nonneg_float(ext_stratum.get("current_effort")), 3) if "current_effort" in ext_stratum else None,
        },
        "monero_network": {
            "height": net_height,
            "difficulty": net_diff,
            "reward_xmr": net_reward_xmr,
        },
        "xmrig_http": xmrig_http,
        "reconciliation": reconciliation_info,
        "live_workers": {
            "connected_count": stratum_workers,
            "workers": workers_list,
            "db_registered_miners": db_registered_miners,
        },
        "shares": {
            "accepted": effective_accepted,
            "rejected": effective_rejected,
            "source": shares_source,
            "attribution_note": "Stratum shares are not P2Pool block rewards or confirmed XMR payouts.",
        },
        "operator_wallet": _check_wallet_rpc_status(),
        "verified_operator_payouts": _query_verified_operator_payouts(),
        "hashrate_hps": effective_hps,
        "hashrate_verified": hashrate_verified,
        "data_source": data_sources,
        "source_health": {
            "confidence": confidence,
            "vps_stratum": vps_status,
            "p2pool_extended_api": STATUS_ONLINE if bool(ext_pool) else STATUS_OFFLINE,
            "local_monerod": monerod_info["status"],
            "xmrig_http": xmrig_http["status"],
            "watchonly_reconciliation": STATUS_DEGRADED if reconciliation_info["stale"] else (STATUS_ONLINE if reconciliation_info["last_reconciled_height"] else STATUS_NOT_CONFIGURED),
        },
        "last_successful_update_ts": last_ts,
        "last_successful_update_utc": last_utc,
        "stale": vps_stale or (overall_status == STATUS_DEGRADED),
    }
    snap["p2pool_intelligence"] = _compute_p2pool_intelligence(snap)
    _snap = snap

    # CONWAY_POOL_RECONCILE_V1: o daemon P2Pool corre neste VPS e o
    # data-api local (/var/lib/p2pool/local/stratum) e a fonte de verdade.
    # A probe remota separada falhava e marcava OFFLINE um daemon vivo;
    # e havia 3 hashes (snapshot suavizado, pc1/live instantaneo, facts).
    # Uma so fonte: stratum_hps do data-api local para todos os campos.
    try:
        if local_stratum is not None:
            _vp = _snap.get("vps_p2pool")
            if isinstance(_vp, dict):
                _vp["status"] = "ONLINE"
                _vp["hashrate_hps"] = _snap.get("hashrate_hps")
                _vp["stale"] = False
                _vp["source"] = "local_data_api"
            _sh = _snap.get("source_health")
            if isinstance(_sh, dict):
                _sh["vps_stratum"] = "ONLINE"
            # CONWAY_POOL_RECONCILE_V2: workers unicos != conexoes stratum.
            # O total (data-api 15m) fica so no snapshot; cada worker mantem
            # o seu hashrate instantaneo de heartbeat, nunca copia do total.
            _lw = _snap.get("live_workers")
            if isinstance(_lw, dict):
                _workers = [w for w in (_lw.get("workers") or []) if isinstance(w, dict)]
                _tags = []
                for _w in _workers:
                    _t = str(_w.get("worker_tag") or _w.get("display_tag") or "")
                    if _t and _t not in _tags:
                        _tags.append(_t)
                _conns = None
                _raw = []
                try:
                    _raw = (local_stratum or {}).get("workers") or []
                    if not _raw:
                        import json as _json
                        with open("/var/lib/p2pool/local/stratum", encoding="utf-8") as _fh:
                            _api = _json.load(_fh)
                        _raw = _api.get("workers") or []
                        _conns = _api.get("connections")
                    if _conns is None:
                        _conns = (local_stratum or {}).get("connections")
                except Exception:
                    _raw = []
                _raw_tags = []
                for _r in _raw:
                    _parts = str(_r).rsplit(",", 1)
                    if len(_parts) == 2 and _parts[1] and _parts[1] not in _raw_tags:
                        _raw_tags.append(_parts[1])
                if _conns is None:
                    _conns = len(_raw) if _raw else _lw.get("connected_count")
                _unique = len(_tags) if _tags else len(_raw_tags)
                _lw["connected_count"] = _unique
                _lw["unique_workers"] = _unique
                _lw["stratum_connections"] = int(_conns or _unique)
                _snap["stratum_connections"] = int(_conns or _unique)
                _snap["unique_workers"] = _unique
                for _w in _workers:
                    _w["hashrate_kind"] = "instant_heartbeat"
                for _key in ("pc1_miner", "pc2_miner"):
                    _m = _snap.get(_key)
                    if isinstance(_m, dict):
                        _m["hashrate_kind"] = "instant_heartbeat"
            _shares = _snap.get("shares")
            if isinstance(_shares, dict):
                # shares_found do data-api = shares da sidechain P2Pool
                # (raras: ~1 por 44 dias a este hash), NAO shares stratum
                # aceites do xmrig, que o data-api nao conta.
                _shares["kind"] = "p2pool_sidechain_shares_found"
                _shares["attribution_note"] = (
                    "Sidechain shares found (data-api shares_found), not "
                    "stratum job shares and not confirmed XMR payouts."
                )
    except Exception:
        pass
    return _snap
    return snap


def _compute_p2pool_intelligence(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    from miner_onboarding.p2pool_intelligence import evaluate_snapshot_p2pool_intelligence

    return evaluate_snapshot_p2pool_intelligence(snapshot)


def get_mining_state_snapshot(use_cache: bool = True, max_stale_sec: float = 120.0) -> Dict[str, Any]:
    """Cached wrapper around build_mining_state_snapshot (30s TTL)."""
    now = time.time()
    cached = _SNAPSHOT_CACHE.get("data")
    if use_cache and isinstance(cached, dict) and (now - float(_SNAPSHOT_CACHE.get("ts") or 0.0)) < _SNAPSHOT_CACHE_TTL_SEC:
        return cached
    snap = build_mining_state_snapshot(use_cache=use_cache, max_stale_sec=max_stale_sec, now_ts=now)
    _SNAPSHOT_CACHE["data"] = snap
    _SNAPSHOT_CACHE["ts"] = now
    return snap

