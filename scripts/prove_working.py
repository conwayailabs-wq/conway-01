"""Executable proof suite for Passo 0 and regression verification loop.

Verifies:
  P1: Stable non-socketpair pytest baseline (using temporary CONWAY_DB_PATH)
  P2: Real delivered work orders (wo_d499b14b8274, wo_5837fca76d4d) in ?mode=ro
  P3: HTTP 402 challenge from POST /api/x402/work
  P4: OpenAPI schema (/openapi.json)
  P5: Agent Card (/.well-known/agent-card.json)
  P6: Core JSON endpoints (/api/stats, /api/health, /health, /api/cartorio/ledger,
      /api/pool/stats, /api/x402/survival, /api/v1/services/catalog, /api/x402/specs,
      /api/x402/work GET, / metadata) + golden snapshot capture/comparison
  P7: US$5.00/tx spend cap enforcement

Usage:
  python scripts/prove_working.py --save-golden
  python scripts/prove_working.py --compare-golden
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import types
from typing import Any, Dict, List, Optional, Tuple


REPO_ROOT = Path(__file__).resolve().parents[1]
PROD_DB_PATH = REPO_ROOT / "data" / "conway_agent.db"
GOLDEN_DIR = REPO_ROOT / "reports" / "golden"

STABLE_PYTEST_FILES = (
    "tests/test_item1_disabled_services.py",
    "tests/test_item2_survival_fail_closed.py",
    "tests/test_item3_self_sync_and_spend_cap.py",
    "tests/test_auto_learner_and_self_sync.py",
    "tests/test_gas_refill_spend_caps.py",
    "tests/test_trade_spend_windows_med2.py",
    "tests/test_survival_devnet.py",
    "tests/test_audit_phase2_lote1.py",
    "tests/test_passport_auth.py",
)

VOLATILE_KEYS = frozenset({
    "timestamp",
    "last_sync_timestamp",
    "observed_at",
    "generated_at",
    "synced_at",
    "last_ping_at",
    "last_cycle_at",
    "age_s",
    "elapsed_s",
    "epoch_id",
    "start_ts",
    "end_ts",
    "seconds_remaining",
    "hours_remaining",
})


def _step_coro(coro: Any) -> Any:
    """Drive an async coroutine cleanly without creating an event-loop socketpair."""
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        return exc.value


def _call_route(fn: Any, *args: Any, **kwargs: Any) -> Any:
    res = fn(*args, **kwargs)
    if inspect.iscoroutine(res):
        res = _step_coro(res)
    return res


def _response_payload(res: Any) -> Tuple[int, Any]:
    if hasattr(res, "status_code") and hasattr(res, "body"):
        code = int(res.status_code)
        raw = bytes(res.body).decode("utf-8", errors="replace")
        try:
            return code, json.loads(raw)
        except Exception:
            return code, raw
    return 200, res


def _diff_json(old: Any, new: Any, path: str = "$") -> List[str]:
    diffs: List[str] = []
    if type(old) is not type(new):
        diffs.append(f"{path}: type {type(old).__name__} -> {type(new).__name__} ({old!r} -> {new!r})")
        return diffs
    if isinstance(old, dict):
        keys = sorted(set(old.keys()) | set(new.keys()))
        for k in keys:
            sub = f"{path}.{k}"
            if k in VOLATILE_KEYS:
                continue
            if k not in old:
                diffs.append(f"{sub}: +added {new[k]!r}")
            elif k not in new:
                diffs.append(f"{sub}: -removed {old[k]!r}")
            else:
                diffs.extend(_diff_json(old[k], new[k], sub))
        return diffs
    if isinstance(old, list):
        if len(old) != len(new):
            diffs.append(f"{path}: len {len(old)} -> {len(new)}")
        for idx, (a, b) in enumerate(zip(old, new)):
            diffs.extend(_diff_json(a, b, f"{path}[{idx}]"))
        return diffs
    if old != new:
        diffs.append(f"{path}: {old!r} -> {new!r}")
    return diffs


class _MockReq:
    def __init__(self, json_body: Any = None, headers: Optional[Dict[str, str]] = None, host: str = "127.0.0.1"):
        self._json_body = json_body
        self.headers = dict(headers or {})
        self.client = types.SimpleNamespace(host=host)
        self.url = "http://127.0.0.1:8000/api/x402/work"

    async def json(self) -> Any:
        return self._json_body


def prove_p1_pytest(temp_db_file: Path) -> Tuple[bool, str]:
    env = os.environ.copy()
    env["CONWAY_DB_PATH"] = str(temp_db_file)
    cmd = [sys.executable, "-m", "pytest", *STABLE_PYTEST_FILES, "-q", "--tb=short"]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [ln for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
    summary = lines[-1] if lines else f"exit={proc.returncode}"
    ok = proc.returncode == 0
    if not ok:
        tail = "\n".join(lines[-15:])
        return False, f"exit={proc.returncode} | {summary}\n{tail}"
    return True, f"{len(STABLE_PYTEST_FILES)} files | {summary}"


def prove_p2_work_orders_ro() -> Tuple[bool, str]:
    if not PROD_DB_PATH.is_file():
        return False, f"missing DB: {PROD_DB_PATH}"
    uri = f"file:{PROD_DB_PATH.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        target_ids = ("wo_d499b14b8274", "wo_5837fca76d4d")
        found_details: List[str] = []
        for wid in target_ids:
            row = conn.execute(
                "SELECT id, status, price_usd, payment_signature, request FROM work_orders WHERE id = ?",
                (wid,),
            ).fetchone()
            if not row:
                return False, f"order {wid} not found"
            if row["status"] != "DELIVERED" or not str(row["payment_signature"] or "").strip():
                return False, f"order {wid} invalid state={row['status']}"
            found_details.append(f"{wid}(status={row['status']}, usd={row['price_usd']}, sig={row['payment_signature'][:16]}...)")
        return True, "; ".join(found_details)
    finally:
        conn.close()


def _bootstrap_hermetic_env(temp_db_file: Path) -> None:
    os.environ["TEST_ENV"] = "true"
    os.environ["CONWAY_DB_PATH"] = str(temp_db_file)
    os.environ["SIMULATION_MODE"] = "false"
    os.environ["NETWORK"] = "solana-devnet"
    os.environ["SOLANA_RPC_URL"] = "https://api.devnet.solana.com"
    os.environ["FINANCE_BACKEND"] = "mock_ledger"
    os.environ["ALLOW_ONCHAIN_BROADCAST"] = "false"
    os.environ["MAINNET_AUTOMATON_MODE"] = "false"
    os.environ["MAINNET_EXPLICITLY_APPROVED"] = "false"
    os.environ["MEMECOIN_LAUNCH_ENABLED"] = "false"
    os.environ["SELF_CODING_ENABLED"] = "false"
    os.environ["SOL_PRICE_LIVE_ENABLED"] = "false"
    os.environ["GATEWAY_ENABLED"] = "false"
    os.environ["TRADING_ENGINE_ENABLED"] = "false"
    os.environ["DEVNET_AUTONOMY_ENABLED"] = "false"
    os.environ["RATE_LIMIT_MAX_REQUESTS"] = "100000"
    os.environ["RATE_LIMIT_BURST"] = "100000"
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from database import init_db
    init_db()


def _collect_snapshots(temp_db_file: Path) -> Tuple[Dict[str, Tuple[int, Any]], List[str]]:
    _bootstrap_hermetic_env(temp_db_file)
    import main
    import api.routes_status as r_status
    import api.routes_storefront_api as r_sf
    import api.routes_agent_services as r_svc
    import api.routes_x402 as r_x402
    import re

    snapshots: Dict[str, Tuple[int, Any]] = {}
    errors: List[str] = []

    checks = [
        ("health", main.health_check, ()),
        ("api_health", r_status.healthcheck, ()),
        ("api_stats", main.p2pool_live_stats, ()),
        ("api_cartorio_ledger", r_sf.cartorio_ledger, ()),
        ("api_pool_stats", main.pool_directory_stats, ()),
        ("api_x402_survival", r_sf.get_x402_survival, ()),
        ("api_v1_services_catalog", r_svc.get_services_catalog, ()),
        ("api_x402_specs", r_x402.get_protocol_specs, ()),
        ("api_x402_work_spec", r_x402.get_work_specification, ()),
        ("well_known_agent_card", r_x402.agent_card, ()),
        ("openapi", main.app.openapi, ()),
        ("api_x402_work_402", r_x402.request_work, (_MockReq({"kind": "analysis", "request": "analyze SOL"}),)),
    ]

    for name, fn, args in checks:
        try:
            raw = _call_route(fn, *args)
            code, payload = _response_payload(raw)
            snapshots[name] = (code, payload)
        except Exception as exc:
            errors.append(f"{name}: {type(exc).__name__}: {exc}")

    # Storefront root metadata summary
    try:
        root_resp = _call_route(main.read_root)
        html_bytes = bytes(root_resp.body).decode("utf-8", errors="replace") if hasattr(root_resp, "body") else str(root_resp)
        svcs = []
        for m in re.finditer(r"selectService\(\s*['\"]([A-Za-z0-9_:-]+)['\"]", html_bytes):
            k = m.group(1)
            if k not in svcs:
                svcs.append(k)
        badge = re.search(r'class="hub-tab-badge">\s*(\d+)\s+SERVICES\s*<', html_bytes)
        snapshots["storefront_root_meta"] = (
            200,
            {
                "service_keys": svcs,
                "service_count": len(svcs),
                "badge_count": int(badge.group(1)) if badge else None,
                "has_27_services": "27 SERVICES" in html_bytes,
                "has_2035": "2035" in html_bytes,
                "has_visa": bool(re.search(r"\bVisa\b", html_bytes, re.I)),
                "has_apple_pay": bool(re.search(r"\bApple\s+Pay\b", html_bytes, re.I)),
                "has_3334": ":3334" in html_bytes,
                "has_cartorio_prefix": "cartorio_" in html_bytes,
                "has_mldsa_kem_roadmap": "ML-DSA-65+ML-KEM-768" in html_bytes,
            },
        )
    except Exception as exc:
        errors.append(f"storefront_root_meta: {type(exc).__name__}: {exc}")

    return snapshots, errors


def prove_p7_five_dollar_cap(temp_db_file: Path) -> Tuple[bool, str]:
    _bootstrap_hermetic_env(temp_db_file)
    from config import config
    from guardrails import guardrails

    old_sim = config.SIMULATION_MODE
    old_per_tx = config.PER_TX_LIMIT_USD
    old_hr = config.HOURLY_LIMIT_USD
    old_day = config.DAILY_LIMIT_USD
    try:
        config.SIMULATION_MODE = False
        config.PER_TX_LIMIT_USD = 5.0
        config.HOURLY_LIMIT_USD = 50.0
        config.DAILY_LIMIT_USD = 200.0
        ok_at_5 = guardrails.spend_cap_violation(5.00, "USDC_TRANSFER", token="USDC")
        over_5 = guardrails.spend_cap_violation(5.01, "USDC_TRANSFER", token="USDC")
        if ok_at_5 is not None:
            return False, f"$5.00 rejected unexpectedly: {ok_at_5}"
        if not over_5 or "Per-transaction limit of $5.00 exceeded!" not in over_5:
            return False, f"$5.01 not blocked: {over_5!r}"
        return True, f"PER_TX_LIMIT_USD=5.0 | $5.00=OK | $5.01={over_5}"
    finally:
        config.SIMULATION_MODE = old_sim
        config.PER_TX_LIMIT_USD = old_per_tx
        config.HOURLY_LIMIT_USD = old_hr
        config.DAILY_LIMIT_USD = old_day


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Conway executable proofs & golden snapshot checks.")
    parser.add_argument("--save-golden", action="store_true", help="Write/overwrite reports/golden/*.json snapshots")
    parser.add_argument("--compare-golden", action="store_true", help="Compare current responses against reports/golden/*.json")
    args = parser.parse_args()

    work_dir = Path(tempfile.mkdtemp(prefix="conway_prove_"))
    overall_fail = False
    try:
        p1_ok, p1_detail = prove_p1_pytest(work_dir / "pytest_prove.db")
        print(f"P1_PYTEST_STABLE | {'PASS' if p1_ok else 'FAIL'} | {p1_detail}")
        if not p1_ok:
            overall_fail = True

        p2_ok, p2_detail = prove_p2_work_orders_ro()
        print(f"P2_WORK_ORDERS_RO | {'PASS' if p2_ok else 'FAIL'} | {p2_detail}")
        if not p2_ok:
            overall_fail = True

        snaps, snap_errs = _collect_snapshots(work_dir / "routes_prove.db")

        # P3: HTTP 402 challenge
        c402_code, c402_body = snaps.get("api_x402_work_402", (0, {}))
        p3_ok = c402_code == 402 and isinstance(c402_body, dict) and ("accepts" in c402_body or "error" in c402_body)
        print(f"P3_X402_402_CHALLENGE | {'PASS' if p3_ok else 'FAIL'} | status={c402_code}")
        if not p3_ok:
            overall_fail = True

        # P4: OpenAPI
        oa_code, oa_body = snaps.get("openapi", (0, {}))
        oa_paths = set((oa_body or {}).get("paths", {}).keys()) if isinstance(oa_body, dict) else set()
        req_paths = {"/api/x402/work", "/api/stats", "/api/health", "/api/cartorio/ledger", "/api/x402/survival"}
        p4_ok = oa_code == 200 and req_paths.issubset(oa_paths)
        print(f"P4_OPENAPI | {'PASS' if p4_ok else 'FAIL'} | paths={len(oa_paths)} missing={sorted(req_paths - oa_paths)}")
        if not p4_ok:
            overall_fail = True

        # P5: Agent Card
        ac_code, ac_body = snaps.get("well_known_agent_card", (0, {}))
        p5_ok = ac_code == 200 and isinstance(ac_body, dict) and ac_body.get("x402Support") is True and bool(ac_body.get("services"))
        print(f"P5_AGENT_CARD | {'PASS' if p5_ok else 'FAIL'} | status={ac_code} services={len((ac_body or {}).get('services', []))}")
        if not p5_ok:
            overall_fail = True

        # P6: Endpoints & Golden Snapshots
        p6_ok = (len(snap_errs) == 0) and (len(snaps) >= 12)
        for name, (code, _) in snaps.items():
            if name != "api_x402_work_402" and code != 200:
                p6_ok = False
                snap_errs.append(f"{name}: status={code}")
        print(f"P6_ENDPOINTS_JSON | {'PASS' if p6_ok else 'FAIL'} | captured={len(snaps)} errors={snap_errs}")
        if not p6_ok:
            overall_fail = True

        if args.save_golden:
            GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
            for name, (code, body) in snaps.items():
                out_f = GOLDEN_DIR / f"{name}.json"
                out_f.write_text(json.dumps({"status_code": code, "body": body}, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
            print(f"GOLDEN_SAVED | PASS | {len(snaps)} snapshots in {GOLDEN_DIR.relative_to(REPO_ROOT).as_posix()}")

        if args.compare_golden:
            if not GOLDEN_DIR.is_dir():
                print("GOLDEN_DIFF | FAIL | reports/golden directory missing")
                overall_fail = True
            else:
                total_diffs: List[str] = []
                for name, (code, body) in sorted(snaps.items()):
                    gf = GOLDEN_DIR / f"{name}.json"
                    if not gf.is_file():
                        total_diffs.append(f"{name}: missing baseline snapshot")
                        continue
                    old_obj = json.loads(gf.read_text(encoding="utf-8"))
                    diffs = _diff_json(old_obj, {"status_code": code, "body": body}, path=name)
                    total_diffs.extend(diffs)
                print(f"GOLDEN_DIFF | INFO | {len(total_diffs)} structural/value difference(s)")
                for d in total_diffs:
                    print(f"  DIFF: {d}")

        # P7: $5/tx spend cap
        p7_ok, p7_detail = prove_p7_five_dollar_cap(work_dir / "cap_prove.db")
        print(f"P7_FIVE_DOLLAR_CAP | {'PASS' if p7_ok else 'FAIL'} | {p7_detail}")
        if not p7_ok:
            overall_fail = True

        return 1 if overall_fail else 0
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

