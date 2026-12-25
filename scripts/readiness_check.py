"""Offline+online readiness verification script against https://conwayagent.net.

Creates a JSON report in reports/readiness_<YYYY-MM-DD>.json and prints:
    ID | PASS/FAIL/NAO_VERIFICADO | valor encontrado | valor esperado

Exit code 1 if any check evaluates to FAIL.
Uses only Python stdlib + requests, read-only local checks, 20s max timeout per check.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import requests


BASE_URL = os.getenv("CONWAY_READINESS_BASE_URL", "https://conwayagent.net").rstrip("/")
SOLANA_MAINNET_RPC = os.getenv("CONWAY_SOLANA_PUBLIC_RPC", "https://api.mainnet-beta.solana.com")
CHECK_TIMEOUT_SEC = 20.0

REPO_ROOT = Path(__file__).resolve().parents[1]
CLAIMS_PATH = REPO_ROOT / "docs" / "public_claims.json"
PQ_PASSPORT_PATH = REPO_ROOT / "security" / "pq_passport.py"
DB_PATH = REPO_ROOT / "data" / "conway_agent.db"
REPORTS_DIR = REPO_ROOT / "reports"

DISABLED_C8_KEYS = (
    "virtual_card_issuance",
    "neural_continuity_attestation",
    "flash_compute_arbitrage",
    "synaptic_experience_exchange",
    "synthetic_legal_anchor",
    "agent_malpractice_underwrite",
    "cartorio_agent_registration",
    "cartorio_memory_notarization",
    "cartorio_reputation_attestation",
    "cartorio_contract_seal",
    "cartorio_lineage_proof",
    "cartorio_soul_certificate",
)


def _sha256_file_readonly(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """Compute SHA-256 of a file without modifying it, supporting Windows shared locks."""
    if not path.is_file():
        return None, f"arquivo ausente: {path}"
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        return h.hexdigest(), None
    except OSError as exc:
        if os.name != "nt":
            return None, f"{type(exc).__name__}: {exc}"
        try:
            k32 = ctypes.windll.kernel32
            generic_read = 0x80000000
            file_share_all = 0x00000001 | 0x00000002 | 0x00000004
            open_existing = 3
            handle = k32.CreateFileW(
                str(path), generic_read, file_share_all, None, open_existing, 0, None
            )
            if handle in (-1, 0xFFFFFFFFFFFFFFFF):
                return None, f"Win32 CreateFileW erro {ctypes.get_last_error()}"
            try:
                h = hashlib.sha256()
                buf = ctypes.create_string_buffer(65536)
                bytes_read = wintypes.DWORD()
                while k32.ReadFile(handle, buf, 65536, ctypes.byref(bytes_read), None) and bytes_read.value > 0:
                    h.update(buf.raw[: bytes_read.value])
                return h.hexdigest(), None
            finally:
                k32.CloseHandle(handle)
        except Exception as w_exc:
            return None, f"{type(w_exc).__name__}: {w_exc}"


def _http_get_json(
    url: str,
    timeout: float = CHECK_TIMEOUT_SEC,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[int], Any, Optional[str]]:
    try:
        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        resp = requests.get(url, timeout=timeout, headers=req_headers)
        try:
            data = resp.json()
        except Exception as exc:
            return resp.status_code, None, f"JSON invalido ({exc})"
        return resp.status_code, data, None
    except Exception as exc:
        return None, None, f"{type(exc).__name__}: {exc}"


def _http_get_text(url: str, timeout: float = CHECK_TIMEOUT_SEC) -> Tuple[Optional[int], Optional[str], Optional[str]]:
    try:
        resp = requests.get(url, timeout=timeout)
        return resp.status_code, resp.text, None
    except Exception as exc:
        return None, None, f"{type(exc).__name__}: {exc}"


def _load_public_claims() -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        return json.loads(CLAIMS_PATH.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _extract_html_runway_usd(html: str) -> Optional[float]:
    m = re.search(
        r"RUNWAY:\s*[A-Z_]+\s*\(\$([0-9,]+(?:\.[0-9]+)?)\)",
        html,
    )
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


def _extract_html_burn_total(html: str) -> Optional[int]:
    m = re.search(
        r'id="usinaCardBurned"[^>]*>\s*([0-9,]+)\s+CONWAY\s*<',
        html,
    )
    if not m:
        return None
    return int(m.group(1).replace(",", ""))


def _extract_html_buyback_total(html: str) -> Optional[int]:
    m = re.search(
        r"Remaining:\s*[0-9.,]+M\s*(?:&middot;|·)\s*([0-9,]+)\s+Via Historical Buybacks",
        html,
    )
    if not m:
        return None
    return int(m.group(1).replace(",", ""))


def _extract_html_jupiter_lock_total(html: str) -> Optional[float]:
    for pattern in (
        r'id="storefrontJupLockTotal"[^>]*>\s*([0-9,]+(?:\.[0-9]+)?)\s*(?:&nbsp;|\s)*\$?Conway-Sol\s*<',
        r'id="storefrontFooterLocked"[^>]*>\s*([0-9,]+(?:\.[0-9]+)?)\s*(?:&nbsp;|\s)*\$?Conway-Sol\s*<',
        r'id="locked-tokens-display"[^>]*>\s*([0-9,]+(?:\.[0-9]+)?)\s*<',
        r"([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]{1,6})?)\s*(?:&nbsp;|\s)*\$?Conway-Sol",
    ):
        m = re.search(pattern, html, flags=re.IGNORECASE)
        if m:
            return float(m.group(1).replace(",", ""))
    m_pill = re.search(
        r'id="storefrontLockPillVal"[^>]*>\s*([0-9]+(?:\.[0-9]+)?)\s*M\b',
        html,
        flags=re.IGNORECASE,
    )
    if m_pill:
        return round(float(m_pill.group(1)) * 1_000_000.0, 2)
    return None


def _extract_visible_service_keys(html: str) -> List[str]:
    seen: List[str] = []
    for match in re.finditer(r"selectService\(\s*['\"]([A-Za-z0-9_:-]+)['\"]", html):
        key = match.group(1).strip()
        if key and key not in seen:
            seen.append(key)
    return seen


def _extract_html_service_badge_count(html: str) -> Optional[int]:
    m = re.search(r'class="hub-tab-badge">\s*(\d+)\s+SERVICES\s*<', html)
    return int(m.group(1)) if m else None


_OFFLINE_MINING_STATUSES = {"", "OFFLINE", "STANDBY", "PAUSED", "UNAVAILABLE", "INACTIVE", "STOPPED"}


def _extract_html_mining_state(html: str) -> Dict[str, Any]:
    def _tag_text(elem_id: str) -> Optional[str]:
        m = re.search(
            rf'id="{re.escape(elem_id)}"[^>]*>(.*?)</[a-zA-Z0-9]+>',
            html,
            flags=re.S | re.IGNORECASE,
        )
        if not m:
            return None
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()

    card_hr = _tag_text("usinaCardHashrate")
    banner_shares = _tag_text("usinaBannerShares")
    banner_sync = _tag_text("usinaBannerSyncPct")

    parsed_hps: Optional[float] = None
    for txt in (card_hr, banner_shares):
        if not txt:
            continue
        m_hr = re.search(r"([0-9,]+(?:\.[0-9]+)?)\s*([kKmMgG]?H/s)\b", txt)
        if m_hr:
            val = float(m_hr.group(1).replace(",", ""))
            unit = m_hr.group(2).upper()
            mult = 1.0
            if unit.startswith("K"):
                mult = 1_000.0
            elif unit.startswith("M"):
                mult = 1_000_000.0
            elif unit.startswith("G"):
                mult = 1_000_000_000.0
            parsed_hps = val * mult
            break

    combined_upper = " ".join(x for x in (card_hr, banner_shares) if x).upper()
    claims_active = bool(parsed_hps is not None and parsed_hps > 0.0)
    claims_offline = bool(
        (parsed_hps is not None and parsed_hps == 0.0)
        or any(tok in combined_upper for tok in ("OFFLINE", "PAUSED", "STANDBY"))
    )
    return {
        "usinaCardHashrate": card_hr,
        "usinaBannerShares": banner_shares,
        "usinaBannerSyncPct": banner_sync,
        "parsed_hps": parsed_hps,
        "claims_active": claims_active,
        "claims_offline": claims_offline,
    }


def _count_db_passports_ro() -> Tuple[Optional[int], Optional[str]]:
    if not DB_PATH.is_file():
        return None, f"DB nao encontrado: {DB_PATH}"
    try:
        ro_uri = f"file:{DB_PATH.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(ro_uri, uri=True, timeout=CHECK_TIMEOUT_SEC)
        try:
            row = conn.execute("SELECT COUNT(*) FROM sovereign_agent_passports").fetchone()
            return int(row[0] if row else 0), None
        finally:
            conn.close()
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _read_code_pq_algorithm() -> Tuple[Optional[str], Optional[str]]:
    try:
        src = PQ_PASSPORT_PATH.read_text(encoding="utf-8")
        m = re.search(r'^ML_DSA_65_ALGORITHM\s*=\s*["\']([^"\']+)["\']', src, flags=re.MULTILINE)
        if not m:
            return None, "ML_DSA_65_ALGORITHM nao encontrado em security/pq_passport.py"
        return m.group(1), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _make_row(cid: str, status: str, found: Any, expected: Any, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "id": cid,
        "status": status,
        "found": found,
        "expected": expected,
    }
    if extra:
        row["details"] = extra
    return row


def main() -> int:
    results: List[Dict[str, Any]] = []
    hash_before, hash_before_err = _sha256_file_readonly(DB_PATH)

    claims, claims_err = _load_public_claims()

    # Shared public fetches (each bounded by 20s timeout)
    surv_code, surv_json, surv_err = _http_get_json(f"{BASE_URL}/api/x402/survival")
    stats_code, stats_json, stats_err = _http_get_json(f"{BASE_URL}/api/stats")
    page_code, page_html, page_err = _http_get_text(f"{BASE_URL}/")

    # C1: /api/x402/survival: liquidity_source == "onchain" e tier != "UNKNOWN"
    if surv_err or surv_code != 200 or not isinstance(surv_json, dict):
        results.append(_make_row(
            "C1",
            "NAO_VERIFICADO",
            f"HTTP={surv_code}, err={surv_err}",
            'liquidity_source == "onchain" e tier != "UNKNOWN"',
        ))
    else:
        liq_src = surv_json.get("liquidity_source")
        tier = str(surv_json.get("tier") or "UNKNOWN").upper()
        ok_c1 = (liq_src == "onchain") and (tier != "UNKNOWN")
        results.append(_make_row(
            "C1",
            "PASS" if ok_c1 else "FAIL",
            f"liquidity_source={liq_src}, tier={tier}",
            'liquidity_source == "onchain" e tier != "UNKNOWN"',
        ))

    # C2: total_available_usd do survival == liquidez de /api/stats == pagina == dashboard (tolerancia US0.05 USDC)
    dash_headers: Dict[str, str] = {}
    op_tok = os.getenv("CONWAY_OPERATOR_TOKEN", "").strip()
    if op_tok:
        dash_headers["Authorization"] = f"Bearer {op_tok}"
    dash_code, dash_json, dash_err = _http_get_json(f"{BASE_URL}/api/economy/dashboard/v2", headers=dash_headers)
    surv_usd: Optional[float] = None
    if surv_code == 200 and isinstance(surv_json, dict) and surv_json.get("total_available_usd") is not None:
        try:
            surv_usd = float(surv_json["total_available_usd"])
        except (TypeError, ValueError):
            surv_usd = None

    stats_usd: Optional[float] = None
    if stats_code == 200 and isinstance(stats_json, dict):
        s_block = stats_json.get("survival")
        if isinstance(s_block, dict) and s_block.get("total_available_usd") is not None:
            try:
                stats_usd = float(s_block["total_available_usd"])
            except (TypeError, ValueError):
                stats_usd = None

    html_usd: Optional[float] = _extract_html_runway_usd(page_html) if (page_code == 200 and page_html) else None

    dash_usd: Optional[float] = None
    if dash_code == 200 and isinstance(dash_json, dict) and dash_json.get("available_real_liquidity_usdc") is not None:
        try:
            dash_usd = float(dash_json["available_real_liquidity_usdc"])
        except (TypeError, ValueError):
            dash_usd = None

    dash_status_desc = (
        f"HTTP={dash_code} (protegido por auth operador)"
        if dash_code in (401, 403)
        else f"HTTP={dash_code}, err={dash_err}"
    )
    found_c2 = (
        f"survival={surv_usd} (HTTP={surv_code}), stats={stats_usd} (HTTP={stats_code}), "
        f"html={html_usd} (HTTP={page_code}), dashboard={dash_usd} ({dash_status_desc})"
    )
    expected_c2 = "todos os valores alcancaveis iguais com tolerancia <= 0.05 USD"
    reachable_vals = [v for v in (surv_usd, stats_usd, html_usd, dash_usd) if v is not None]
    if len(reachable_vals) >= 2 and (max(reachable_vals) - min(reachable_vals) > 0.05):
        results.append(_make_row("C2", "FAIL", found_c2, expected_c2))
    elif None in (surv_usd, stats_usd, html_usd) or (dash_usd is None):
        results.append(_make_row("C2", "NAO_VERIFICADO", found_c2, expected_c2))
    else:
        all_four = [surv_usd, stats_usd, html_usd, dash_usd]
        ok_c2 = (max(all_four) - min(all_four)) <= 0.05  # type: ignore[type-var]
        results.append(_make_row("C2", "PASS" if ok_c2 else "FAIL", found_c2, expected_c2))

    # C3: /api/stats: burns e Jupiter Lock iguais ao de public_claims.json e ao do HTML da pagina
    if claims_err or not isinstance(claims, dict) or stats_err or stats_code != 200 or not isinstance(stats_json, dict) or page_err or page_code != 200 or not page_html:
        results.append(_make_row(
            "C3",
            "NAO_VERIFICADO",
            f"claims_err={claims_err}, stats_HTTP={stats_code}/{stats_err}, html_HTTP={page_code}/{page_err}",
            "burns e jupiter_lock em /api/stats == public_claims.json == HTML",
        ))
    else:
        c_burn = int(claims["burns"]["total_tokens"])
        c_buyback = int(claims["burns"]["autonomous_buyback_tokens"])
        c_lock = float(claims["jupiter_locks"]["announced_total_tokens"])

        tr = stats_json.get("treasury") or {}
        jup = tr.get("jupiter_lock") or {}
        s_burn = tr.get("conway_sol_burned")
        s_buyback = tr.get("itemized_burned")
        s_lock = jup.get("total_locked_tokens") if jup.get("total_locked_tokens") is not None else jup.get("locked_tokens")

        h_burn = _extract_html_burn_total(page_html)
        h_buyback = _extract_html_buyback_total(page_html)
        h_lock = _extract_html_jupiter_lock_total(page_html)

        found_c3 = (
            f"claims=(burn={c_burn}, buyback={c_buyback}, lock={c_lock:.2f}) | "
            f"stats=(burn={s_burn}, buyback={s_buyback}, lock={s_lock}) | "
            f"html=(burn={h_burn}, buyback={h_buyback}, lock={h_lock})"
        )
        expected_c3 = f"burn={c_burn}, buyback={c_buyback}, lock={c_lock:.2f} identicos nas 3 fontes"

        if None in (s_burn, s_buyback, s_lock, h_burn, h_buyback, h_lock):
            results.append(_make_row("C3", "FAIL", found_c3, expected_c3))
        else:
            ok_c3 = (
                int(float(s_burn)) == c_burn
                and int(h_burn) == c_burn
                and int(float(s_buyback)) == c_buyback
                and int(h_buyback) == c_buyback
                and abs(float(s_lock) - c_lock) <= 0.05
                and abs(float(h_lock) - round(c_lock, 2)) <= 0.05
            )
            results.append(_make_row("C3", "PASS" if ok_c3 else "FAIL", found_c3, expected_c3))

    # C4: Consistencia de mineracao entre /api/stats e HTML publico (offline+offline=PASS; ativo no HTML com API offline=FAIL)
    if (
        stats_err
        or stats_code != 200
        or not isinstance(stats_json, dict)
        or page_err
        or page_code != 200
        or page_html is None
    ):
        results.append(_make_row(
            "C4",
            "NAO_VERIFICADO",
            f"stats_HTTP={stats_code}/{stats_err}, html_HTTP={page_code}/{page_err}",
            "consistencia entre stats.(node,mining) e html#usinaCardHashrate/#usinaBannerShares",
        ))
    else:
        node = stats_json.get("node") or {}
        mining = stats_json.get("mining") or {}
        synced = node.get("synced") is True
        p2_status = str(mining.get("p2pool_daemon_status") or "OFFLINE").upper()
        hr_hps = float(mining.get("hashrate_hps") or 0.0)
        measured = mining.get("measured") is True
        html_mining = _extract_html_mining_state(page_html)

        api_online = synced and (p2_status not in _OFFLINE_MINING_STATUSES) and measured and (hr_hps > 0.0)
        if api_online:
            ok_c4 = not html_mining["claims_offline"]
        else:
            ok_c4 = (hr_hps == 0.0) and (not html_mining["claims_active"])

        results.append(_make_row(
            "C4",
            "PASS" if ok_c4 else "FAIL",
            f"stats.node.synced={node.get('synced')}, stats.mining.p2pool_daemon_status={p2_status}, "
            f"stats.mining.hashrate_hps={hr_hps}, stats.mining.measured={mining.get('measured')} | "
            f"html#usinaCardHashrate={html_mining['usinaCardHashrate']!r}, "
            f"html#usinaBannerShares={html_mining['usinaBannerShares']!r}, "
            f"html_claims_active={html_mining['claims_active']}",
            "consistencia: API offline+HTML offline/0 H/s = PASS; API offline+HTML ativo ou hr>0 = FAIL; API online+HTML coerente = PASS",
            extra={"html_mining": html_mining, "api_online": api_online},
        ))

    # C5: Consistencia entre /api/pool/stats e /api/stats (+ /api/miner/leaderboard)
    pool_code, pool_json, pool_err = _http_get_json(f"{BASE_URL}/api/pool/stats")
    if pool_err or pool_code != 200 or not isinstance(pool_json, dict) or stats_err or stats_code != 200 or not isinstance(stats_json, dict):
        results.append(_make_row(
            "C5",
            "NAO_VERIFICADO",
            f"pool_HTTP={pool_code}/{pool_err}, stats_HTTP={stats_code}/{stats_err}",
            "pool.(hashrate,miners_count,status) coerente com stats.mining.(hashrate_hps,p2pool_daemon_status,leaderboard)",
        ))
    else:
        pool = pool_json.get("pool") or {}
        mining = stats_json.get("mining") or {}
        p_hr = float(pool.get("hashrate") or 0.0)
        s_hr = float(mining.get("hashrate_hps") or 0.0)
        p_miners = int(pool.get("miners_count") or 0)
        s_lb = mining.get("leaderboard")
        s_workers = len(s_lb) if isinstance(s_lb, list) else None
        lb_source = "stats.mining.leaderboard"
        if s_workers is None:
            lb_code, lb_json, lb_err = _http_get_json(f"{BASE_URL}/api/miner/leaderboard")
            if not lb_err and lb_code == 200 and isinstance(lb_json, dict) and isinstance(lb_json.get("leaderboard"), list):
                s_workers = len(lb_json["leaderboard"])
                lb_source = "api/miner/leaderboard.leaderboard"
        p_status = str(pool.get("status") or "").upper()
        s_status = str(mining.get("p2pool_daemon_status") or "").upper()

        p_is_off = p_status in _OFFLINE_MINING_STATUSES
        s_is_off = s_status in _OFFLINE_MINING_STATUSES

        if p_is_off and s_is_off:
            ok_c5 = (p_hr == 0.0) and (s_hr == 0.0) and (p_miners == 0) and (s_workers in (None, 0))
            status_c5 = "PASS" if ok_c5 else "FAIL"
        elif p_is_off != s_is_off:
            status_c5 = "FAIL"
        elif s_workers is None:
            status_c5 = "NAO_VERIFICADO" if (abs(p_hr - s_hr) <= 1e-6 and p_status == s_status) else "FAIL"
        else:
            ok_c5 = (
                abs(p_hr - s_hr) <= 1e-6
                and p_miners == s_workers
                and p_status == s_status
            )
            status_c5 = "PASS" if ok_c5 else "FAIL"
        results.append(_make_row(
            "C5",
            status_c5,
            f"pool.hashrate={p_hr}, pool.miners_count={p_miners}, pool.status={p_status} | "
            f"stats.mining.hashrate_hps={s_hr}, {lb_source}_len={s_workers}, stats.mining.p2pool_daemon_status={s_status}",
            "consistencia entre /api/pool/stats e /api/stats (ambos offline+0=PASS; divergencia de status/hashrate/miners=FAIL)",
        ))

    # C6: HTML publico NAO pode conter termos proibidos
    if page_err or page_code != 200 or page_html is None:
        results.append(_make_row(
            "C6",
            "NAO_VERIFICADO",
            f"HTTP={page_code}, err={page_err}",
            'sem "ML-DSA-65+ML-KEM-768", "Visa", "Apple Pay", "cartorio_", "2035", ":3334", "27 SERVICES"',
        ))
    else:
        checks_c6 = [
            ("ML-DSA-65+ML-KEM-768", "ML-DSA-65+ML-KEM-768" in page_html),
            ("Visa", bool(re.search(r"\bVisa\b", page_html, flags=re.IGNORECASE))),
            ("Apple Pay", bool(re.search(r"\bApple\s+Pay\b", page_html, flags=re.IGNORECASE))),
            ("cartorio_", "cartorio_" in page_html),
            ("2035", "2035" in page_html),
            (":3334", ":3334" in page_html),
            ("27 SERVICES", "27 SERVICES" in page_html),
        ]
        hits_c6 = [label for label, matched in checks_c6 if matched]
        ui_only_html = re.sub(
            r'<pre id="technicalPaper(?:RawSource|ModalPre)"[^>]*>.*?</pre>',
            "",
            page_html,
            flags=re.S,
        )
        ui_hits_c6 = [
            label
            for label in hits_c6
            if (
                bool(re.search(r"\bVisa\b", ui_only_html, flags=re.I))
                if label == "Visa"
                else (
                    bool(re.search(r"\bApple\s+Pay\b", ui_only_html, flags=re.I))
                    if label == "Apple Pay"
                    else label in ui_only_html
                )
            )
        ]
        results.append(_make_row(
            "C6",
            "PASS" if not hits_c6 else "FAIL",
            f"encontrados={hits_c6}" if hits_c6 else "nenhum termo proibido encontrado",
            '0 ocorrencias de ["ML-DSA-65+ML-KEM-768", "Visa", "Apple Pay", "cartorio_", "2035", ":3334", "27 SERVICES"]',
            extra={"hits_fora_technical_paper": ui_hits_c6} if hits_c6 else None,
        ))

    # C7: Contagem de servicos no HTML == catalogo da API (/api/x402/work e /api/v1/services/catalog)
    work_code, work_json, work_err = _http_get_json(f"{BASE_URL}/api/x402/work")
    cat_code, cat_json, cat_err = _http_get_json(f"{BASE_URL}/api/v1/services/catalog")
    work_services = work_json.get("services") if (work_code == 200 and isinstance(work_json, dict) and isinstance(work_json.get("services"), list)) else None
    v1_services = cat_json.get("services") if (cat_code == 200 and isinstance(cat_json, dict) and isinstance(cat_json.get("services"), list)) else None

    if page_err or page_code != 200 or page_html is None or (work_services is None and v1_services is None):
        results.append(_make_row(
            "C7",
            "NAO_VERIFICADO",
            f"html_HTTP={page_code}/{page_err}, work_HTTP={work_code}/{work_err}, catalog_v1_HTTP={cat_code}/{cat_err}",
            "contagem e chaves de servicos no HTML == catalogo da API",
        ))
    else:
        visible_keys = _extract_visible_service_keys(page_html)
        badge_count = _extract_html_service_badge_count(page_html)
        if work_services is not None:
            api_ids = [str(s.get("service_id") or "") for s in work_services if isinstance(s, dict)]
            api_count = len(api_ids)
            ok_c7 = (
                api_count > 0
                and len(visible_keys) == api_count
                and visible_keys == api_ids
                and (badge_count is None or badge_count == api_count)
            )
            results.append(_make_row(
                "C7",
                "PASS" if ok_c7 else "FAIL",
                f"html_cards={len(visible_keys)}, html_badge={badge_count}, x402_work_services={api_count}, api_catalog_v1={len(v1_services) if v1_services is not None else None}",
                "html_cards == html_badge == len(/api/x402/work.services) e service_ids identicos",
            ))
        else:
            api_count = len(v1_services) if v1_services is not None else -1
            ok_c7 = (
                api_count > 0
                and len(visible_keys) == api_count
                and (badge_count is None or badge_count == api_count)
            )
            results.append(_make_row(
                "C7",
                "PASS" if ok_c7 else "FAIL",
                f"html_cards={len(visible_keys)}, html_badge={badge_count}, x402_work_services=ausente, api_catalog_v1={api_count}",
                "html_cards == html_badge == catalogo da API",
            ))

    # C8: POST /api/x402/work com cada chave desabilitada SEM header de pagamento -> HTTP 410
    c8_outcomes: Dict[str, Any] = {}
    c8_non_410: Dict[str, Any] = {}
    c8_rate_limited: Dict[str, int] = {}
    c8_errors: Dict[str, str] = {}
    c8_start = time.monotonic()
    with requests.Session() as sess:
        for idx, key in enumerate(DISABLED_C8_KEYS):
            if idx > 0:
                time.sleep(0.35)
            remaining = CHECK_TIMEOUT_SEC - (time.monotonic() - c8_start)
            if remaining <= 0.2:
                c8_errors[key] = "timeout global de 20s excedido"
                continue
            try:
                r = sess.post(
                    f"{BASE_URL}/api/x402/work",
                    json={"kind": key, "request": f"[Service: {key}] readiness probe"},
                    timeout=min(5.0, remaining),
                )
                if r.status_code == 429 and (CHECK_TIMEOUT_SEC - (time.monotonic() - c8_start)) > 2.0:
                    time.sleep(1.1)
                    remaining2 = CHECK_TIMEOUT_SEC - (time.monotonic() - c8_start)
                    if remaining2 > 0.2:
                        r = sess.post(
                            f"{BASE_URL}/api/x402/work",
                            json={"kind": key, "request": f"[Service: {key}] readiness probe"},
                            timeout=min(5.0, remaining2),
                        )
                c8_outcomes[key] = r.status_code
                if r.status_code == 429:
                    c8_rate_limited[key] = 429
                elif r.status_code != 410:
                    c8_non_410[key] = r.status_code
            except Exception as exc:
                c8_errors[key] = f"{type(exc).__name__}: {exc}"

    if c8_non_410:
        results.append(_make_row(
            "C8",
            "FAIL",
            f"non_410={c8_non_410}, rate_limited_429={c8_rate_limited}, errors={c8_errors}",
            "HTTP 410 para todas as 12 chaves desabilitadas",
            extra={"statuses": c8_outcomes},
        ))
    elif c8_errors or c8_rate_limited or len(c8_outcomes) != len(DISABLED_C8_KEYS):
        ok_410_cnt = sum(1 for v in c8_outcomes.values() if v == 410)
        results.append(_make_row(
            "C8",
            "NAO_VERIFICADO",
            f"ok_410={ok_410_cnt}/{len(DISABLED_C8_KEYS)}, rate_limited_429={c8_rate_limited}, errors={c8_errors}",
            "HTTP 410 para todas as 12 chaves desabilitadas",
            extra={"statuses": c8_outcomes},
        ))
    else:
        results.append(_make_row(
            "C8",
            "PASS",
            "12/12 retornaram HTTP 410",
            "HTTP 410 para todas as 12 chaves desabilitadas",
            extra={"statuses": c8_outcomes},
        ))

    # C9: /api/cartorio/ledger: sem card_id "PENDING_AAC_CARD" e algoritmo declarado == algoritmo real do codigo
    ledger_code, ledger_json, ledger_err = _http_get_json(f"{BASE_URL}/api/cartorio/ledger")
    code_algo, code_algo_err = _read_code_pq_algorithm()
    if ledger_err or ledger_code != 200 or not isinstance(ledger_json, dict) or code_algo_err or not code_algo:
        results.append(_make_row(
            "C9",
            "NAO_VERIFICADO",
            f"ledger_HTTP={ledger_code}/{ledger_err}, code_algo_err={code_algo_err}",
            f'sem card_id="PENDING_AAC_CARD" e pq_algorithm == "{code_algo}"',
        ))
    else:
        records = ledger_json.get("records") or []
        if len(records) == 0:
            db_passports, db_passports_err = _count_db_passports_ro()
            if db_passports is not None and db_passports > 0:
                results.append(_make_row(
                    "C9",
                    "FAIL",
                    f"api/cartorio/ledger.records=0, sqlite(?mode=ro).sovereign_agent_passports={db_passports} (possivel erro silenciado)",
                    f'records>0, 0 PENDING_AAC_CARD e pq_algorithm == "{code_algo}"',
                    extra={"db_passports": db_passports},
                ))
            else:
                results.append(_make_row(
                    "C9",
                    "NAO_VERIFICADO",
                    f"api/cartorio/ledger.records=0, sqlite(?mode=ro).sovereign_agent_passports={db_passports} ({db_passports_err})",
                    f'records>0, 0 PENDING_AAC_CARD e pq_algorithm == "{code_algo}"',
                ))
        else:
            pending_cards = [r.get("id") for r in records if isinstance(r, dict) and r.get("card_id") == "PENDING_AAC_CARD"]
            bad_algos = sorted({
                str(r.get("pq_algorithm") or "")
                for r in records
                if isinstance(r, dict) and str(r.get("pq_algorithm") or "") != code_algo
            })
            ok_c9 = (not pending_cards) and (not bad_algos)
            results.append(_make_row(
                "C9",
                "PASS" if ok_c9 else "FAIL",
                f"api/cartorio/ledger.records={len(records)}, pending_aac_card={len(pending_cards)}, mismatched_algos={bad_algos}, code_algo={code_algo}",
                f'0 PENDING_AAC_CARD e pq_algorithm == "{code_algo}" em todos os registros',
            ))

    # C10: Ordens reais em work_orders (?mode=ro): para cada servico visivel, contar DELIVERED; 0 = FAIL
    ro_hash_before: Optional[str] = None
    ro_hash_after: Optional[str] = None
    if page_err or page_code != 200 or page_html is None:
        results.append(_make_row(
            "C10",
            "NAO_VERIFICADO",
            f"html_HTTP={page_code}/{page_err}",
            "ao menos 1 ordem DELIVERED em work_orders por servico visivel",
        ))
    elif not DB_PATH.is_file():
        results.append(_make_row(
            "C10",
            "NAO_VERIFICADO",
            f"DB nao encontrado: {DB_PATH}",
            "ao menos 1 ordem DELIVERED em work_orders por servico visivel",
        ))
    else:
        visible_keys = _extract_visible_service_keys(page_html)
        if not visible_keys:
            results.append(_make_row(
                "C10",
                "FAIL",
                "0 servicos visiveis encontrados no HTML",
                "servicos visiveis com >= 1 ordem DELIVERED em work_orders",
            ))
        else:
            try:
                ro_hash_before, _ = _sha256_file_readonly(DB_PATH)
                ro_uri = f"file:{DB_PATH.resolve().as_posix()}?mode=ro"
                conn = sqlite3.connect(ro_uri, uri=True, timeout=CHECK_TIMEOUT_SEC)
                try:
                    counts: Dict[str, int] = {}
                    for svc in visible_keys:
                        row = conn.execute(
                            "SELECT COUNT(*) FROM work_orders WHERE status = 'DELIVERED' "
                            "AND LOWER(request) LIKE ?",
                            (f"%[service: {svc.lower()}]%",),
                        ).fetchone()
                        counts[svc] = int(row[0] if row else 0)
                finally:
                    conn.close()
                ro_hash_after, _ = _sha256_file_readonly(DB_PATH)
                zeros = [k for k, v in counts.items() if v == 0]
                ok_c10 = len(zeros) == 0
                results.append(_make_row(
                    "C10",
                    "PASS" if ok_c10 else "FAIL",
                    f"visiveis={len(visible_keys)}, sem_ordens_delivered={len(zeros)} {zeros}",
                    "0 servicos visiveis com 0 ordens DELIVERED",
                    extra={"counts": counts},
                ))
            except Exception as exc:
                results.append(_make_row(
                    "C10",
                    "NAO_VERIFICADO",
                    f"erro SQLite read-only: {type(exc).__name__}: {exc}",
                    "ao menos 1 ordem DELIVERED em work_orders por servico visivel",
                ))

    # C11: Burns on-chain: getTokenSupply(mint) vs total de burns declarado
    if claims_err or not isinstance(claims, dict):
        results.append(_make_row(
            "C11",
            "NAO_VERIFICADO",
            f"claims_err={claims_err}",
            "initial_supply - onchain_supply == total_supply_burned declarado",
        ))
    else:
        mint = str(claims["token"]["mint"])
        initial_supply = float(claims["burns"].get("initial_supply", 1_000_000_000))
        declared_claims_burn = float(claims["burns"].get("total_supply_burned", claims["burns"]["total_tokens"]))
        declared_stats_burn = (
            float((stats_json.get("treasury") or {}).get("total_supply_burned"))
            if (stats_code == 200 and isinstance(stats_json, dict) and (stats_json.get("treasury") or {}).get("total_supply_burned") is not None)
            else None
        )
        try:
            rpc_resp = requests.post(
                SOLANA_MAINNET_RPC,
                json={"jsonrpc": "2.0", "id": 1, "method": "getTokenSupply", "params": [mint]},
                timeout=CHECK_TIMEOUT_SEC,
            )
            rpc_data = rpc_resp.json()
            ui_amt = float(rpc_data["result"]["value"]["uiAmountString"])
            onchain_burned = round(initial_supply - ui_amt, 6)
            diff_claims = abs(onchain_burned - declared_claims_burn)
            diff_stats = abs(onchain_burned - declared_stats_burn) if declared_stats_burn is not None else None
            ok_c11 = (diff_claims <= 1.0) and (diff_stats is None or diff_stats <= 1.0)
            results.append(_make_row(
                "C11",
                "PASS" if ok_c11 else "FAIL",
                f"onchain_supply={ui_amt:.6f}, onchain_burned={onchain_burned:.6f}, "
                f"claims_burned={declared_claims_burn}, stats_burned={declared_stats_burn}",
                "onchain_burned == claims_burned e stats_burned (tolerancia <= 1.0)",
            ))
        except Exception as exc:
            results.append(_make_row(
                "C11",
                "NAO_VERIFICADO",
                f"erro RPC Solana getTokenSupply: {type(exc).__name__}: {exc}",
                "initial_supply - onchain_supply == total_supply_burned declarado",
            ))

    # C12: git: .env/.env.* e llm.env NAO rastreados; branch atual; arquivos nao commitados
    try:
        tracked_out = subprocess.check_output(
            ["git", "ls-files"], cwd=REPO_ROOT, text=True, timeout=CHECK_TIMEOUT_SEC
        ).splitlines()
        tracked_secrets = [
            f for f in tracked_out
            if (
                Path(f).name == ".env"
                or (Path(f).name.startswith(".env.") and Path(f).name != ".env.example")
                or Path(f).name == "llm.env"
            )
        ]
        branch = subprocess.check_output(
            ["git", "branch", "--show-current"], cwd=REPO_ROOT, text=True, timeout=CHECK_TIMEOUT_SEC
        ).strip()
        status_lines = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True, timeout=CHECK_TIMEOUT_SEC
        ).splitlines()
        ok_c12 = (len(tracked_secrets) == 0) and (len(status_lines) == 0)
        results.append(_make_row(
            "C12",
            "PASS" if ok_c12 else "FAIL",
            f"branch={branch}, tracked_env_or_llm={tracked_secrets}, uncommitted_count={len(status_lines)}",
            "tracked_env_or_llm=[], uncommitted_count=0",
            extra={"uncommitted": status_lines},
        ))
    except Exception as exc:
        results.append(_make_row(
            "C12",
            "NAO_VERIFICADO",
            f"erro git: {type(exc).__name__}: {exc}",
            "tracked_env_or_llm=[], uncommitted_count=0",
        ))

    # C13: INFO — Hash SHA-256 de data/conway_agent.db no inicio e fim do script (com origem exata dos campos)
    hash_after, hash_after_err = _sha256_file_readonly(DB_PATH)
    if hash_before_err or hash_after_err or not hash_before or not hash_after:
        results.append(_make_row(
            "C13",
            "NAO_VERIFICADO",
            f"sha256({DB_PATH.name})[start]={hash_before} ({hash_before_err}), "
            f"sha256({DB_PATH.name})[end]={hash_after} ({hash_after_err})",
            "INFO: registro somente-leitura do hash de data/conway_agent.db (servidor ativo pode gravar)",
        ))
    else:
        changed = hash_before != hash_after
        ro_unchanged = (ro_hash_before == ro_hash_after) if (ro_hash_before and ro_hash_after) else None
        results.append(_make_row(
            "C13",
            "INFO",
            f"sha256({DB_PATH.name})[start]={hash_before}, sha256({DB_PATH.name})[end]={hash_after}, "
            f"changed={changed}, c10_ro_unchanged={ro_unchanged}",
            "INFO: observacao da origem sha256(data/conway_agent.db) inicio/fim (nao reprova se daemon ativo gravar)",
            extra={"changed": changed, "c10_ro_unchanged": ro_unchanged, "source_path": str(DB_PATH)},
        ))

    for row in results:
        print(f"{row['id']} | {row['status']} | {row['found']} | {row['expected']}")

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    date_tag = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    report_path = REPORTS_DIR / f"readiness_{date_tag}.json"
    report_payload = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "base_url": BASE_URL,
        "summary": {
            "pass": sum(1 for r in results if r["status"] == "PASS"),
            "fail": sum(1 for r in results if r["status"] == "FAIL"),
            "nao_verificado": sum(1 for r in results if r["status"] == "NAO_VERIFICADO"),
            "info": sum(1 for r in results if r["status"] == "INFO"),
        },
        "checks": results,
    }
    report_path.write_text(json.dumps(report_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return 1 if any(r["status"] == "FAIL" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())

