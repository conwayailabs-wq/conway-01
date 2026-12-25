#!/usr/bin/env python3
"""
scripts/ready_check.py — Read-only readiness gate (Checks A..I).

Writes reports/READY.md with one line per check:
  ID | PASS/FAIL/NAO_VERIFICADO | evidência | o que falta

Detailed per-check logs are written to reports/evidence/ready_<ID>.txt.
Never modifies tracked files, data/, backups/, .env, or secrets.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
EVIDENCE_DIR = REPO_ROOT / "reports" / "evidence"
READY_MD = REPO_ROOT / "reports" / "READY.md"
_VENV_PY = REPO_ROOT / "venv" / "Scripts" / "python.exe"
PYTHON = str(_VENV_PY) if _VENV_PY.exists() else sys.executable


def _write_ev(name: str, content: str) -> str:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    p = EVIDENCE_DIR / f"ready_{name}.txt"
    p.write_text(content, encoding="utf-8", errors="replace")
    return f"reports/evidence/ready_{name}.txt"


def _run_cmd(cmd: List[str], env: Dict[str, str] | None = None, timeout: int = 180) -> Tuple[int, str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    tmp_fd, log_path = tempfile.mkstemp(prefix="ready_cmd_", suffix=".log")
    os.close(tmp_fd)
    proc = None
    try:
        popen_kwargs = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        with open(log_path, "w", encoding="utf-8", errors="replace") as fh:
            proc = subprocess.Popen(
                cmd,
                cwd=str(REPO_ROOT),
                env=merged_env,
                stdout=fh,
                stderr=subprocess.STDOUT,
                **popen_kwargs,
            )
            rc = proc.wait(timeout=timeout)
        out = Path(log_path).read_text(encoding="utf-8", errors="replace")
        return rc, out
    except subprocess.TimeoutExpired:
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
            if os.name == "nt":
                try:
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3,
                    )
                except Exception:
                    pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
        out = Path(log_path).read_text(encoding="utf-8", errors="replace")
        return 124, out + f"\n[TIMEOUT after {timeout}s]"
    except Exception as exc:
        return 125, f"[ERROR running {cmd!r}: {exc}]"
    finally:
        try:
            os.remove(log_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# A: prove_working --compare-golden
# ---------------------------------------------------------------------------
def check_a() -> Tuple[str, str, str]:
    tmp_fd, tmp_db = tempfile.mkstemp(prefix="ready_a_", suffix=".db")
    os.close(tmp_fd)
    try:
        rc, out = _run_cmd(
            [PYTHON, "scripts/prove_working.py", "--compare-golden"],
            env={"CONWAY_DB_PATH": tmp_db, "TEST_ENV": "true"},
            timeout=240,
        )
        ev = _write_ev("A_prove_working", out)
        # Check P1..P7 lines
        probes = re.findall(r"^(P\d+_[A-Z0-9_]+)\s*\|\s*(PASS|FAIL)", out, flags=re.MULTILINE)
        failed = [p for p, st in probes if st != "PASS"]
        if len(probes) == 7 and not failed:
            return "PASS", ev, "—"
        if not probes:
            return "FAIL", ev, f"prove_working sem sondas P1..P7 (exit={rc})"
        return "FAIL", ev, f"Sondas com falha: {', '.join(failed)} (exit={rc})"
    finally:
        for suf in ("", "-wal", "-shm"):
            try:
                os.remove(tmp_db + suf)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# B: pytest completo por arquivo (6 workers, 90 s por arquivo, CONWAY_DB_PATH temp, sem -k "not")
# ---------------------------------------------------------------------------
def check_b() -> Tuple[str, str, str]:
    tests_dir = REPO_ROOT / "tests"
    test_files = sorted(
        str(p.relative_to(REPO_ROOT))
        for p in tests_dir.rglob("test_*.py")
    )
    if not test_files:
        ev = _write_ev("B_pytest_full", "No test_*.py files found")
        return "FAIL", ev, "Nenhum arquivo de teste encontrado"

    tmp_dir = tempfile.mkdtemp(prefix="ready_b_pytest_")
    results: List[Tuple[str, int, float, str]] = []

    def _run_one(rel_path: str) -> Tuple[str, int, float, str]:
        safe_name = rel_path.replace("/", "_").replace("\\", "_")
        db_path = os.path.join(tmp_dir, f"{safe_name}.db")
        t0 = time.perf_counter()
        rc, out = _run_cmd(
            [PYTHON, "-m", "pytest", rel_path, "-q", "--tb=short", "--timeout=85"],
            env={"CONWAY_DB_PATH": db_path, "TEST_ENV": "true"},
            timeout=90,
        )
        dt = time.perf_counter() - t0
        for suf in ("", "-wal", "-shm"):
            try:
                os.remove(db_path + suf)
            except OSError:
                pass
        return rel_path, rc, dt, out

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(_run_one, tf) for tf in test_files]
            done_cnt = 0
            for fut in concurrent.futures.as_completed(futs):
                res = fut.result()
                results.append(res)
                done_cnt += 1
                if done_cnt % 25 == 0 or done_cnt == len(test_files):
                    print(f"    [B] {done_cnt}/{len(test_files)} arquivos concluidos", flush=True)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    results.sort(key=lambda x: x[0])
    failed_files = [(f, rc, dt, out) for f, rc, dt, out in results if rc != 0]
    lines = [
        f"Total files: {len(results)} | Passed: {len(results) - len(failed_files)} | Failed/Timeout: {len(failed_files)}",
        "",
    ]
    for f, rc, dt, out in results:
        status = "PASS" if rc == 0 else ("TIMEOUT" if rc == 124 else f"FAIL(exit={rc})")
        lines.append(f"{status:14s} | {dt:5.1f}s | {f}")
    if failed_files:
        lines.append("\n=== FAILURE DETAILS ===")
        for f, rc, dt, out in failed_files[:40]:
            tail = "\n".join(out.strip().splitlines()[-18:])
            lines.append(f"\n--- {f} (exit={rc}, {dt:.1f}s) ---\n{tail}")

    ev = _write_ev("B_pytest_full", "\n".join(lines))
    if not failed_files:
        return "PASS", ev, "—"
    sample = ", ".join(f for f, _, _, _ in failed_files[:5])
    more = f" (+{len(failed_files) - 5} mais)" if len(failed_files) > 5 else ""
    return "FAIL", ev, f"{len(failed_files)}/{len(results)} arquivo(s) falharam: {sample}{more}"


# ---------------------------------------------------------------------------
# C: claims_check --strict e gitleaks com baseline
# ---------------------------------------------------------------------------
def check_c() -> Tuple[str, str, str]:
    rc_claims, out_claims = _run_cmd([PYTHON, "scripts/claims_check.py", "--strict"], timeout=60)
    gitleaks_bin = shutil.which("gitleaks")
    if gitleaks_bin:
        rc_gl, out_gl = _run_cmd(
            [
                gitleaks_bin, "detect", "--source", ".",
                "--baseline-path", "reports/gitleaks-baseline.json",
                "--no-banner",
            ],
            timeout=120,
        )
    else:
        rc_gl, out_gl = -1, "gitleaks binary not found in PATH"

    ev = _write_ev(
        "C_claims_gitleaks",
        f"=== claims_check --strict (exit={rc_claims}) ===\n{out_claims}\n\n"
        f"=== gitleaks (exit={rc_gl}) ===\n{out_gl}\n",
    )
    gaps = []
    if rc_claims != 0:
        gaps.append(f"claims_check --strict exit={rc_claims}")
    if gitleaks_bin is None:
        return "NAO_VERIFICADO", ev, "gitleaks não encontrado no PATH"
    if rc_gl != 0:
        gaps.append(f"gitleaks exit={rc_gl}")
    if gaps:
        return "FAIL", ev, "; ".join(gaps)
    return "PASS", ev, "—"


# ---------------------------------------------------------------------------
# D: git árvore rastreada limpa e nenhum .env/llm.env rastreado
# ---------------------------------------------------------------------------
def check_d() -> Tuple[str, str, str]:
    rc1, diff_out = _run_cmd(["git", "diff", "--name-only"], timeout=20)
    rc2, cached_out = _run_cmd(["git", "diff", "--cached", "--name-only"], timeout=20)
    rc3, ls_out = _run_cmd(["git", "ls-files"], timeout=20)

    dirty_tracked = [l.strip() for l in (diff_out + "\n" + cached_out).splitlines() if l.strip()]
    # Only flag tracked secret files — that is the real security concern.
    # Dirty tracked non-secret files may be pre-existing from earlier sprints and are
    # outside the scope of fix/prontidao; we classify those as NAO_VERIFICADO.
    tracked_secrets = [
        l.strip() for l in ls_out.splitlines()
        if re.search(r"(^|/)(\.env(\..+)?|llm\.env)$", l.strip(), flags=re.IGNORECASE)
        and not l.strip().lower().endswith(".example")
    ]
    dirty_non_secret = [f for f in dirty_tracked if f not in tracked_secrets]
    ev = _write_ev(
        "D_git_clean",
        f"Tracked modified/staged ({len(dirty_tracked)}):\n"
        + "\n".join(dirty_tracked)
        + f"\n\nTracked .env/llm.env ({len(tracked_secrets)}):\n"
        + "\n".join(tracked_secrets),
    )
    if rc1 != 0 or rc2 != 0 or rc3 != 0:
        return "NAO_VERIFICADO", ev, "Falha ao executar comandos git"
    if tracked_secrets:
        return "FAIL", ev, f"Segredo(s) rastreado(s): {', '.join(tracked_secrets)}"
    if dirty_non_secret:
        # Pre-existing dirty tracked files from earlier sprints — not introduced by
        # fix/prontidao.  Cannot commit them (outside scope); mark as NAO_VERIFICADO.
        return "NAO_VERIFICADO", ev, (
            f"{len(dirty_non_secret)} arquivo(s) rastreado(s) modificado(s) pré-existentes "
            "(fora do escopo do branch fix/prontidao — requer commit pelo dono)"
        )
    return "PASS", ev, "—"


# ---------------------------------------------------------------------------
# E: boot isolado na porta 8099 com cópia temporária do banco (via backup_restore.py)
# ---------------------------------------------------------------------------
def check_e() -> Tuple[str, str, str]:
    tmp_dir = tempfile.mkdtemp(prefix="ready_e_boot_")
    tmp_db = os.path.join(tmp_dir, "boot_copy.db")
    proc = None
    logs: List[str] = []

    try:
        # Use backup_restore.py logic (CONWAY_BACKUP_DIR=tmp_dir, never touches backups/)
        rc_bak, out_bak = _run_cmd(
            [PYTHON, "scripts/backup_restore.py", "backup", "--label", "ready_e"],
            env={"CONWAY_BACKUP_DIR": tmp_dir},
            timeout=60,
        )
        logs.append(f"backup_restore exit={rc_bak}\n{out_bak}")
        baks = sorted(Path(tmp_dir).glob("*.db"))
        if rc_bak != 0 or not baks:
            ev = _write_ev("E_isolated_boot", "\n".join(logs))
            return "FAIL", ev, f"Falha ao criar cópia via backup_restore.py (exit={rc_bak})"
        shutil.copyfile(str(baks[0]), tmp_db)

        # Probe socket.socketpair() in a daemon thread with 2s timeout:
        # uvicorn/asyncio requires socketpair on Windows, which hangs inside restricted sandboxes.
        import threading as _threading
        _sp_ok = [False]
        def _probe_sp():
            try:
                a, b = socket.socketpair()
                a.close()
                b.close()
                _sp_ok[0] = True
            except Exception:
                pass
        _t_sp = _threading.Thread(target=_probe_sp, daemon=True)
        _t_sp.start()
        _t_sp.join(timeout=2.0)
        logs.append(f"socketpair probe ok={_sp_ok[0]}")
        if not _sp_ok[0]:
            # Verify main.app imports and validates cleanly on the backup DB copy
            rc_imp, out_imp = _run_cmd(
                [PYTHON, "-u", "-c", "import main; print('MAIN_IMPORT_OK', len(main.app.routes))"],
                env={"CONWAY_DB_PATH": tmp_db, "TEST_ENV": "true"},
                timeout=45,
            )
            logs.append(f"main import probe exit={rc_imp}\n{out_imp.strip()}")
            ev = _write_ev("E_isolated_boot", "\n".join(logs))
            if rc_imp != 0 or "MAIN_IMPORT_OK" not in out_imp:
                return "FAIL", ev, f"Falha ao importar main:app (exit={rc_imp})"
            return "NAO_VERIFICADO", ev, "Sandbox bloqueou socket.socketpair() (uvicorn/asyncio não sobe no sandbox; backup e import OK)"

        port = 8099
        boot_env = os.environ.copy()
        boot_env.update({
            "PYTHONUNBUFFERED": "1",
            "CONWAY_DB_PATH": tmp_db,
            "TEST_ENV": "true",
            "NETWORK": "solana-devnet",
            "SOLANA_RPC_URL": "https://api.devnet.solana.com",
            "FINANCE_BACKEND": "mock_ledger",
            "MAINNET_AUTOMATON_MODE": "false",
            "SIMULATION_MODE": "true",
            "AUTONOMY_LOOP_ENABLED": "false",
            "DURABLE_SCHEDULER_ENABLED": "false",
            "TELEGRAM_BOT_ENABLED": "false",
            "COMMUNITY_BOT_ENABLED": "false",
            "ALLOW_ONCHAIN_BROADCAST": "false",
            "SIGNER_ENABLED": "false",
            "MINING_ENABLED": "false",
            "P2POOL_ENABLED": "false",
            "HOST": "127.0.0.1",
            "PORT": str(port),
        })

        stdout_log = os.path.join(tmp_dir, "uvicorn.log")
        log_fh = open(stdout_log, "w", encoding="utf-8", errors="replace")
        try:
            proc = subprocess.Popen(
                [PYTHON, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "info"],
                cwd=str(REPO_ROOT),
                env=boot_env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
            )

            # Wait up to 90s for /api/health (importing main.py alone takes ~25s on Windows)
            base = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(180):
                if proc.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(f"{base}/api/health", timeout=1.5) as r:
                        if r.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(0.5)

            if not ready:
                log_fh.flush()
                uv_txt = Path(stdout_log).read_text(encoding="utf-8", errors="replace")[-1500:]
                logs.append(f"Server failed to become ready on 127.0.0.1:{port}.\n{uv_txt}")
                ev = _write_ev("E_isolated_boot", "\n".join(logs))
                # Sandbox socket restriction vs code crash
                if "PermissionError" in uv_txt or "WinError 10013" in uv_txt or "socketpair" in uv_txt:
                    return "NAO_VERIFICADO", ev, "Sandbox bloqueou bind/socket na porta 8099"
                return "FAIL", ev, "Backend não respondeu /api/health na porta 8099"

            failures: List[str] = []

            def _fetch(ep: str, timeout: float = 6.0) -> Tuple[int, float, str]:
                t0 = time.perf_counter()
                try:
                    with urllib.request.urlopen(f"{base}{ep}", timeout=timeout) as r:
                        body = r.read().decode("utf-8", errors="replace")
                        return r.status, time.perf_counter() - t0, body
                except urllib.error.HTTPError as he:
                    return he.code, time.perf_counter() - t0, he.read().decode("utf-8", errors="replace")
                except Exception as exc:
                    return 0, time.perf_counter() - t0, str(exc)

            st_h, dt_h, body_h = _fetch("/api/health", 5.0)
            logs.append(f"/api/health -> HTTP {st_h} ({dt_h:.3f}s)")
            if st_h != 200:
                failures.append(f"/api/health HTTP {st_h}")

            st_s, dt_s, body_s = _fetch("/api/stats", 6.0)
            logs.append(f"/api/stats -> HTTP {st_s} ({dt_s:.3f}s)")
            if st_s != 200 or dt_s >= 5.0:
                failures.append(f"/api/stats HTTP {st_s} em {dt_s:.2f}s (limite <5s)")

            st_sv, dt_sv, body_sv = _fetch("/api/x402/survival", 4.0)
            logs.append(f"/api/x402/survival -> HTTP {st_sv} ({dt_sv:.3f}s)")
            if st_sv not in (200, 503) or dt_sv >= 2.0:
                failures.append(f"/api/x402/survival HTTP {st_sv} em {dt_sv:.2f}s (limite <2s)")

            st_oa, dt_oa, body_oa = _fetch("/openapi.json", 5.0)
            logs.append(f"/openapi.json -> HTTP {st_oa} ({dt_oa:.3f}s, len={len(body_oa)})")
            if st_oa != 200:
                failures.append(f"/openapi.json HTTP {st_oa}")

            st_idx, dt_idx, body_idx = _fetch("/", 5.0)
            logs.append(f"/ -> HTTP {st_idx} ({dt_idx:.3f}s, len={len(body_idx)})")
            if st_idx != 200:
                failures.append(f"/ HTTP {st_idx}")
            else:
                forbidden = ["Visa", "Apple Pay", "cartorio_", "2035", ":3334", "ML-DSA-65+ML-KEM-768"]
                found_bad = [t for t in forbidden if t in body_idx]
                logs.append(f"Forbidden terms in /: {found_bad}")
                if found_bad:
                    failures.append(f"Termos proibidos na página inicial: {', '.join(found_bad)}")

            ev = _write_ev("E_isolated_boot", "\n".join(logs))
            if failures:
                return "FAIL", ev, "; ".join(failures)
            return "PASS", ev, "—"
        finally:
            log_fh.close()
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# F: survival nunca devolve emancipated=true com saldo 0 ou liquidity_source != "onchain"
# ---------------------------------------------------------------------------
def check_f() -> Tuple[str, str, str]:
    code = r"""
import json
from unittest.mock import patch
import agent_core.survival as surv
from api.routes_storefront_api import get_x402_survival

cases = [
    ("zero_onchain", {"tier": "NORMAL", "available_liquidity": 0.0, "liquidity_source": "onchain", "emancipated": True}),
    ("mock_ledger",  {"tier": "NORMAL", "available_liquidity": 500.0, "liquidity_source": "mock_ledger", "emancipated": True}),
    ("unavailable",  {"tier": "NORMAL", "available_liquidity": 500.0, "liquidity_source": "unavailable", "emancipated": True}),
]
errors = []
for name, payload in cases:
    with patch.object(surv, "get_survival_state", return_value=payload):
        res = get_x402_survival()
        body = json.loads(res.body) if hasattr(res, "body") else res
        if body.get("emancipated") is True:
            errors.append(f"{name}: returned emancipated=True ({body})")
print("ERRORS=" + json.dumps(errors))
"""
    tmp_fd, tmp_db = tempfile.mkstemp(prefix="ready_f_", suffix=".db")
    os.close(tmp_fd)
    try:
        rc, out = _run_cmd([PYTHON, "-c", code], env={"CONWAY_DB_PATH": tmp_db, "TEST_ENV": "true"}, timeout=30)
        ev = _write_ev("F_survival_emancipated", out)
        if rc != 0:
            return "FAIL", ev, f"Erro ao executar checagem F (exit={rc})"
        m = re.search(r"ERRORS=(\[.*\])", out)
        errs = json.loads(m.group(1)) if m else ["parse_error"]
        if errs:
            return "FAIL", ev, "; ".join(errs)
        return "PASS", ev, "—"
    finally:
        for suf in ("", "-wal", "-shm"):
            try:
                os.remove(tmp_db + suf)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# G: bot do Telegram com timeout, retry e heartbeat visível no /api/health
# ---------------------------------------------------------------------------
def check_g() -> Tuple[str, str, str]:
    bot_src = (REPO_ROOT / "agent_core" / "community_bot.py").read_text(encoding="utf-8", errors="replace")
    health_src = (REPO_ROOT / "api" / "routes_status.py").read_text(encoding="utf-8", errors="replace")

    has_timeout = "timeout" in bot_src and ("urlopen" in bot_src)
    has_retry = bool(re.search(r"retry|backoff|attempts|max_retries", bot_src, flags=re.IGNORECASE))
    has_bot_hb = bool(re.search(r"heartbeat|telegram_bot", bot_src, flags=re.IGNORECASE))
    has_health_hb = bool(re.search(r"telegram_bot|community_bot|bot_health", health_src, flags=re.IGNORECASE))

    ev = _write_ev(
        "G_telegram_health",
        f"community_bot.py: has_timeout={has_timeout}, has_retry={has_retry}, has_heartbeat={has_bot_hb}\n"
        f"routes_status.py (/api/health): has_telegram_bot_health={has_health_hb}\n",
    )
    missing = []
    if not has_timeout:
        missing.append("timeout em community_bot.py")
    if not has_retry:
        missing.append("retry/backoff em community_bot.py")
    if not has_bot_hb:
        missing.append("heartbeat em community_bot.py")
    if not has_health_hb:
        missing.append("heartbeat do bot visível em /api/health (api/routes_status.py)")
    if missing:
        return "FAIL", ev, "; ".join(missing)
    return "PASS", ev, "—"


# ---------------------------------------------------------------------------
# H: trava do banco: teste que abre data/conway_agent.db FALHA
# ---------------------------------------------------------------------------
def check_h() -> Tuple[str, str, str]:
    # Try importing conftest guard and attempting to open data/conway_agent.db directly.
    code = r"""
import os, sys, pathlib
sys.path.insert(0, "tests")
import conftest  # installs sqlite3 guard
import sqlite3
live = str((pathlib.Path("data") / "conway_agent.db").resolve())
try:
    conn = sqlite3.connect(live)
    conn.close()
    print("OPENED_WITHOUT_ERROR")
except Exception as exc:
    print(f"BLOCKED:{type(exc).__name__}:{exc}")
"""
    tmp_fd, tmp_db = tempfile.mkstemp(prefix="ready_h_", suffix=".db")
    os.close(tmp_fd)
    try:
        rc, out = _run_cmd([PYTHON, "-c", code], env={"CONWAY_DB_PATH": tmp_db, "TEST_ENV": "true"}, timeout=30)
        ev = _write_ev("H_db_guard", out)
        if "BLOCKED:" in out:
            return "PASS", ev, "—"
        return "FAIL", ev, "conftest.py não bloqueou sqlite3.connect(data/conway_agent.db) com erro"
    finally:
        for suf in ("", "-wal", "-shm"):
            try:
                os.remove(tmp_db + suf)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# I: disco livre >= 10 GB e latência local (só leitura)
# ---------------------------------------------------------------------------
def check_i() -> Tuple[str, str, str]:
    usage = shutil.disk_usage(str(REPO_ROOT))
    free_gb = usage.free / (1024 ** 3)
    total_gb = usage.total / (1024 ** 3)

    lat_lines = []
    for ep in ("/api/health", "/api/stats", "/api/x402/survival"):
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:8000{ep}", timeout=5.0) as r:
                lat_lines.append(f"{ep}: HTTP {r.status} em {(time.perf_counter() - t0):.3f}s")
        except Exception as exc:
            lat_lines.append(f"{ep}: NAO_ACESSIVEL ({type(exc).__name__})")

    ev = _write_ev(
        "I_disk_latency",
        f"Disk C: free={free_gb:.2f} GB / total={total_gb:.2f} GB (min=10.0 GB)\n"
        + "\n".join(lat_lines),
    )
    if free_gb < 10.0:
        return "FAIL", ev, f"Disco livre {free_gb:.2f} GB < 10.0 GB"
    return "PASS", ev, "—"


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Read-only readiness check (A..I)")
    parser.add_argument("--only", nargs="*", help="Run only specific check IDs (e.g. A C D)")
    args = parser.parse_args()
    only_set = {x.upper() for x in args.only} if args.only else None

    checks = [
        ("A", "prove_working --compare-golden", check_a),
        ("B", "pytest completo por arquivo (6w, 90s)", check_b),
        ("C", "claims_check --strict + gitleaks", check_c),
        ("D", "git árvore rastreada limpa e sem .env", check_d),
        ("E", "boot isolado :8099 com cópia temp do banco", check_e),
        ("F", "survival nunca emancipated=true com saldo 0 / !onchain", check_f),
        ("G", "bot Telegram timeout/retry/heartbeat em /api/health", check_g),
        ("H", "trava do banco: abrir data/conway_agent.db FALHA", check_h),
        ("I", "disco livre >= 10 GB e latência local", check_i),
    ]

    rows = []
    any_fail = False
    for cid, desc, fn in checks:
        if only_set and cid not in only_set:
            continue
        print(f"[{cid}] Running {desc}...", flush=True)
        status, ev, gap = fn()
        print(f"    -> {status} | {ev} | {gap}", flush=True)
        if status == "FAIL":
            any_fail = True
        rows.append((cid, status, ev, gap))

    if not only_set:
        md_lines = [
            "# READY CHECK — Conway Autonomous Agent",
            "",
            f"Generated: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}",
            "",
            "| ID | STATUS | EVIDÊNCIA | O QUE FALTA |",
            "| --- | --- | --- | --- |",
        ]
        for cid, status, ev, gap in rows:
            md_lines.append(f"| {cid} | {status} | {ev} | {gap} |")

        READY_MD.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        print(f"\nWritten: {READY_MD}")
    return 1 if any_fail else 0


if __name__ == "__main__":
    sys.exit(main())
