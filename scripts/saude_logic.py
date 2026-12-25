#!/usr/bin/env python3
"""Pure decision functions for Conway health panel (scripts/saude.ps1).

Separates data collection (PowerShell / network / OS) from decision logic
so every ALERTA and NAO_VERIFICADO rule is unit-tested in pytest.
"""
from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

# Output statuses
OK = "OK"
ALERTA = "ALERTA"
NAO_VERIFICADO = "NAO_VERIFICADO"

# Thresholds
MIN_DISK_FREE_PCT = 10.0
MIN_RAM_FREE_GB = 1.5
MAX_LATENCY_MS = 5000.0
MAX_BACKUP_AGE_HOURS = 26.0

# Forbidden terms in public storefront HTML
FORBIDDEN_RAW_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("Visa", re.compile(r"\bVisa\b")),
    ("Apple Pay", re.compile(r"Apple Pay")),
    ("cartorio_", re.compile(r"cartorio_")),
    (":3334", re.compile(r":3334\b")),
    ("27 SERVICES", re.compile(r"27 SERVICES")),
    ("ML-DSA-65+ML-KEM-768", re.compile(r"ML-DSA-65\+ML-KEM-768")),
)

# Standalone "2035" in visible text (not inside longer numbers or hex/base58 hashes)
_VISIBLE_2035_RE = re.compile(r"(?<![0-9A-Za-z])2035(?![0-9A-Za-z])")


class _VisibleTextExtractor(HTMLParser):
    """Extract visible text from HTML, skipping <script>, <style>, and <noscript>."""

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self.chunks: List[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() in ("script", "style", "noscript"):
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self.chunks.append(data)


def extract_visible_text(html: str) -> str:
    parser = _VisibleTextExtractor()
    parser.feed(html)
    parser.close()
    return " ".join(parser.chunks)


def decide_git_clean(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, data.get("error", "git nao verificado") if data else "sem dados"
    dirty = list(data.get("dirty_tracked") or [])
    if dirty:
        sample = ", ".join(dirty[:5])
        more = f" (+{len(dirty) - 5})" if len(dirty) > 5 else ""
        return ALERTA, f"{len(dirty)} arquivo(s) rastreado(s) sujo(s): {sample}{more}"
    return OK, "arvore rastreada limpa"


def decide_backend_fresh(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, data.get("error", "nao verificado") if data else "sem dados"
    proc_ts = data.get("process_start_ts")
    commit_ts = data.get("last_commit_ts")
    if proc_ts is None or commit_ts is None:
        return NAO_VERIFICADO, data.get("detail", "timestamp indisponivel")
    if float(proc_ts) >= float(commit_ts):
        diff_min = round((float(proc_ts) - float(commit_ts)) / 60.0, 1)
        return OK, f"backend iniciado {diff_min}min apos ultimo commit"
    behind_min = round((float(commit_ts) - float(proc_ts)) / 60.0, 1)
    return ALERTA, f"backend {behind_min}min mais antigo que ultimo commit"


def decide_port_loopback(port: int, data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, data.get("error", "nao verificado") if data else "sem dados"
    addrs: List[str] = [str(a) for a in (data.get("addresses") or [])]
    if not addrs:
        return ALERTA, f"porta {port} sem listener"
    exposed = [a for a in addrs if a in ("0.0.0.0", "::", "*")]
    if exposed:
        return ALERTA, f"porta {port} exposta em {','.join(exposed)} (esperado 127.0.0.1)"
    if "127.0.0.1" in addrs or "::1" in addrs:
        return OK, f"escutando em {','.join(addrs)}:{port}"
    return ALERTA, f"porta {port} em endereco inesperado: {','.join(addrs)}"


def decide_port_3333_safe(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, data.get("error", "nao verificado") if data else "sem dados"
    addrs: List[str] = [str(a) for a in (data.get("addresses") or [])]
    exposed = [a for a in addrs if a in ("0.0.0.0", "::", "*")]
    if exposed:
        return ALERTA, f"porta 3333 exposta em {','.join(exposed)}"
    if not addrs:
        return OK, "porta 3333 fechada"
    return OK, f"porta 3333 restrita a {','.join(addrs)}"


def decide_scheduled_task(name: str, data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, data.get("error", f"tarefa {name} nao verificada") if data else "sem dados"
    state = data.get("state")
    if not state:
        return NAO_VERIFICADO, f"tarefa {name} nao encontrada/acessivel"
    if str(state).lower() == "running":
        return OK, f"{name} Running"
    return ALERTA, f"{name} em estado '{state}' (esperado Running)"


def decide_disk_free(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error") or data.get("free_pct") is None:
        return NAO_VERIFICADO, (data or {}).get("error", "disco nao verificado")
    pct = float(data["free_pct"])
    free_gb = data.get("free_gb", "?")
    if pct < MIN_DISK_FREE_PCT:
        return ALERTA, f"disco livre {pct:.1f}% ({free_gb} GB) < {MIN_DISK_FREE_PCT:.0f}%"
    return OK, f"disco livre {pct:.1f}% ({free_gb} GB)"


def decide_ram_free(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error") or data.get("free_gb") is None:
        return NAO_VERIFICADO, (data or {}).get("error", "RAM nao verificada")
    free_gb = float(data["free_gb"])
    if free_gb < MIN_RAM_FREE_GB:
        return ALERTA, f"RAM livre {free_gb:.2f} GB < {MIN_RAM_FREE_GB:.1f} GB"
    return OK, f"RAM livre {free_gb:.2f} GB"


def decide_latency(label: str, data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, (data or {}).get("error", f"latencia {label} nao verificada")
    probes = data.get("probes") or []
    if not probes:
        return NAO_VERIFICADO, f"sem medicoes para {label}"
    failures: List[str] = []
    slow: List[str] = []
    max_ms = 0.0
    for p in probes:
        ep = p.get("endpoint", "?")
        code = int(p.get("code", 0))
        ms = float(p.get("ms", 0.0))
        if ms > max_ms:
            max_ms = ms
        if code != 200:
            failures.append(f"{ep}=HTTP {code}")
        elif ms > MAX_LATENCY_MS:
            slow.append(f"{ep}={ms:.0f}ms")
    if failures:
        return ALERTA, f"{label} falhou: {'; '.join(failures[:4])}"
    if slow:
        return ALERTA, f"{label} > 5s: {'; '.join(slow[:4])}"
    return OK, f"{label} 3x3 probes OK (max={max_ms:.0f}ms)"


def decide_survival(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, (data or {}).get("error", "survival nao verificado")
    payload = data.get("payload")
    if not isinstance(payload, dict):
        return NAO_VERIFICADO, "payload /api/x402/survival ausente"
    emancipated = bool(payload.get("emancipated"))
    bal = float(payload.get("total_available_usd") or 0.0)
    src = str(payload.get("liquidity_source") or "")
    if emancipated and bal <= 0.0:
        return ALERTA, f"emancipated=true com saldo={bal}"
    if emancipated and src != "onchain":
        return ALERTA, f"emancipated=true com liquidity_source='{src}' (!= onchain)"
    if src and src != "onchain":
        return ALERTA, f"liquidity_source='{src}' (!= onchain)"
    return OK, f"emancipated={emancipated}, usd={bal:.2f}, source={src or 'n/a'}"


def decide_storefront_clean(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, (data or {}).get("error", "pagina publica nao verificada")
    html = data.get("html")
    if html is None:
        return NAO_VERIFICADO, "HTML da pagina publica ausente"
    hits: List[str] = []
    for label, pattern in FORBIDDEN_RAW_PATTERNS:
        if pattern.search(html):
            hits.append(label)
    visible = extract_visible_text(html)
    if _VISIBLE_2035_RE.search(visible):
        hits.append("2035(visivel)")
    if hits:
        return ALERTA, f"termos proibidos encontrados: {', '.join(hits)}"
    return OK, "pagina publica sem termos proibidos"


def decide_telegram_heartbeat(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, (data or {}).get("error", "/api/health inacessivel")
    health = data.get("health")
    if not isinstance(health, dict):
        return NAO_VERIFICADO, "payload /api/health ausente"
    if "telegram_bot_health" not in health:
        return ALERTA, "campo 'telegram_bot_health' ausente em /api/health"
    tg = health.get("telegram_bot_health") or {}
    state = str(tg.get("state") or "UNKNOWN")
    age_s = tg.get("age_s")
    if state == "FRESH":
        return OK, f"telegram_bot_health=FRESH (age_s={age_s})"
    return ALERTA, f"telegram_bot_health={state} (age_s={age_s})"


def decide_gitleaks(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, (data or {}).get("error", "gitleaks nao verificado")
    rc = data.get("exit_code")
    if rc is None:
        return NAO_VERIFICADO, "gitleaks exit_code ausente"
    if int(rc) == 0:
        return OK, "gitleaks sem achados novos vs baseline"
    new_count = data.get("new_count")
    suffix = f" ({new_count} novo(s))" if new_count is not None else ""
    return ALERTA, f"gitleaks detectou achados novos{suffix} (exit={rc})"


def decide_backup_fresh(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, (data or {}).get("error", "backup nao verificado")
    if not data.get("exists"):
        return ALERTA, "nenhum backup SQLite encontrado em backups/"
    age_h = data.get("age_hours")
    if age_h is None:
        return NAO_VERIFICADO, "idade do backup desconhecida"
    age_h = float(age_h)
    name = data.get("latest_name", "?")
    if age_h >= MAX_BACKUP_AGE_HOURS:
        return ALERTA, f"ultimo backup '{name}' tem {age_h:.1f}h (>= {MAX_BACKUP_AGE_HOURS:.0f}h)"
    return OK, f"ultimo backup '{name}' ha {age_h:.1f}h"


def decide_vps_no_agent(data: Dict[str, Any]) -> Tuple[str, str]:
    if not data or data.get("error"):
        return NAO_VERIFICADO, (data or {}).get("error", "VPS nao verificada")
    services = data.get("vps_services")
    if isinstance(services, dict) and services:
        normalized = {
            str(svc): str(st or "").strip().lower()
            for svc, st in services.items()
        }
        active_list = [svc for svc, st in normalized.items() if st in ("active", "activating")]
        if active_list:
            return ALERTA, f"servicos ativos na VPS (risco split-brain): {', '.join(active_list)}"
        allowed_inactive = ("inactive", "dead", "failed", "unknown")
        if all(st in allowed_inactive for st in normalized.values()):
            return OK, f"VPS servicos inativos ({', '.join(sorted(normalized.keys()))})"
        unexpected = [
            f"{svc}={st or 'empty'}"
            for svc, st in normalized.items()
            if st not in allowed_inactive
        ]
        return NAO_VERIFICADO, f"VPS estados inesperados: {', '.join(unexpected)}"
    state = data.get("conway_agent_state")
    if not state:
        return NAO_VERIFICADO, "estado do conway-agent na VPS desconhecido"
    norm = str(state).strip().lower()
    if norm == "active":
        return ALERTA, "conway-agent ativo na VPS (risco de conflito)"
    if norm in ("inactive", "dead", "failed", "unknown"):
        return OK, f"VPS conway-agent={norm}"
    return NAO_VERIFICADO, f"VPS conway-agent estado='{state}'"


def evaluate_all(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate all panel checks from a collected snapshot dict."""
    checks: List[Tuple[str, str, str]] = []

    def add(cid: str, res: Tuple[str, str]) -> None:
        checks.append((cid, res[0], res[1]))

    add("GIT_CLEAN", decide_git_clean(snapshot.get("git_clean") or {}))
    add("BACKEND_FRESH", decide_backend_fresh(snapshot.get("backend_fresh") or {}))
    ports = snapshot.get("ports") or {}
    add("PORT_8000", decide_port_loopback(8000, ports.get("8000") or {}))
    add("PORT_8788", decide_port_loopback(8788, ports.get("8788") or {}))
    add("PORT_8443", decide_port_loopback(8443, ports.get("8443") or {}))
    add("PORT_3333_SAFE", decide_port_3333_safe(ports.get("3333") or {}))
    tasks = snapshot.get("tasks") or {}
    add("TASK_SUPERVISOR", decide_scheduled_task("Supervisor", tasks.get("supervisor") or {}))
    add("TASK_WATCHDOG", decide_scheduled_task("Watchdog", tasks.get("watchdog") or {}))
    add("DISK_FREE", decide_disk_free(snapshot.get("disk") or {}))
    add("RAM_FREE", decide_ram_free(snapshot.get("ram") or {}))
    add("LATENCY_LOCAL", decide_latency("local", snapshot.get("latency_local") or {}))
    add("LATENCY_PUBLIC", decide_latency("public", snapshot.get("latency_public") or {}))
    add("SURVIVAL_SANE", decide_survival(snapshot.get("survival") or {}))
    add("STOREFRONT_CLEAN", decide_storefront_clean(snapshot.get("storefront") or {}))
    add("TELEGRAM_HEARTBEAT", decide_telegram_heartbeat(snapshot.get("telegram_health") or {}))
    add("GITLEAKS_CLEAN", decide_gitleaks(snapshot.get("gitleaks") or {}))
    add("BACKUP_FRESH", decide_backup_fresh(snapshot.get("backup") or {}))
    add("VPS_NO_AGENT", decide_vps_no_agent(snapshot.get("vps") or {}))

    rows = [{"id": cid, "status": st, "detail": det} for cid, st, det in checks]
    alerta_count = sum(1 for r in rows if r["status"] == ALERTA)
    naov_count = sum(1 for r in rows if r["status"] == NAO_VERIFICADO)
    ok_count = sum(1 for r in rows if r["status"] == OK)
    pronto = (alerta_count == 0) and (naov_count == 0)

    return {
        "rows": rows,
        "summary": {"ok": ok_count, "alerta": alerta_count, "nao_verificado": naov_count},
        "pronto": pronto,
        "exit_code": 1 if alerta_count > 0 else 0,
    }


_STATUS_RANK = {OK: 0, NAO_VERIFICADO: 1, ALERTA: 2}


def parse_panel_table(text: str) -> Dict[str, Tuple[str, str]]:
    """Parse 'ID | STATUS | detail' lines from saude.ps1 output."""
    parsed: Dict[str, Tuple[str, str]] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("ID |") or line.startswith("PRONTO") or line.startswith("NAO_PRONTO"):
            continue
        parts = [p.strip() for p in line.split("|", 2)]
        if len(parts) >= 2 and parts[1] in _STATUS_RANK:
            detail = parts[2] if len(parts) > 2 else ""
            parsed[parts[0]] = (parts[1], detail)
    return parsed


def compare_panel_outputs(before_text: str, after_text: str) -> List[Dict[str, str]]:
    """Return list of checks whose status worsened between before and after."""
    before = parse_panel_table(before_text)
    after = parse_panel_table(after_text)
    regressions: List[Dict[str, str]] = []
    for cid, (after_st, after_det) in after.items():
        before_st = before.get(cid, (NAO_VERIFICADO, ""))[0]
        if _STATUS_RANK.get(after_st, 2) > _STATUS_RANK.get(before_st, 2):
            regressions.append({
                "id": cid,
                "before": before_st,
                "after": after_st,
                "detail": after_det,
            })
    return regressions


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--compare":
        from pathlib import Path
        before_txt = Path(sys.argv[2]).read_text(encoding="utf-8", errors="replace")
        after_txt = Path(sys.argv[3]).read_text(encoding="utf-8", errors="replace")
        regs = compare_panel_outputs(before_txt, after_txt)
        if regs:
            for r in regs:
                print(f"PIOROU: {r['id']} | {r['before']} -> {r['after']} | {r['detail']}")
            return 1
        print("SEM_REGRESSOES")
        return 0
    raw = sys.stdin.read().lstrip("\ufeff")
    snapshot = json.loads(raw) if raw.strip() else {}
    result = evaluate_all(snapshot)
    print(json.dumps(result, ensure_ascii=False))
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())

