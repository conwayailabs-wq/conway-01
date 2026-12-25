"""Read-only on-chain verifier for Jupiter Lock escrows and $Conway-Sol mint supply.

Designed to be run directly on the owner's machine (where Solana public RPC and
https://conwayagent.net are reachable). Uses only Python stdlib + project constants
from agent_core.onchain_telemetry (no keys, no wallet access, no writes to DB).

Prints:
    endereco | saldo | total_acumulado
and compares on-chain totals against docs/public_claims.json and /api/stats.
Missing fields or network errors are reported as NAO_VERIFICADO (never PASS).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agent_core.onchain_telemetry import (  # noqa: E402
    INITIAL_SUPPLY,
    JUPITER_LOCK_PROGRAM_ID,
    TOKEN_MINT,
    VERIFIED_BASELINE_LOCKS,
)

DEFAULT_RPC_URL = os.getenv("CONWAY_SOLANA_PUBLIC_RPC", "https://api.mainnet-beta.solana.com")
DEFAULT_BASE_URL = os.getenv("CONWAY_READINESS_BASE_URL", "https://conwayagent.net").rstrip("/")
CLAIMS_PATH = REPO_ROOT / "docs" / "public_claims.json"
REPORTS_DIR = REPO_ROOT / "reports"
HTTP_TIMEOUT_SEC = 20.0


def rpc_call(rpc_url: str, method: str, params: List[Any], timeout: float = HTTP_TIMEOUT_SEC) -> Tuple[Optional[Any], Optional[str]]:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    req = urllib.request.Request(
        rpc_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "ConwayVerifyOnchain/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if "error" in data and data["error"]:
            return None, f"RPC error: {data['error']}"
        return data.get("result"), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def fetch_json_get(url: str, timeout: float = HTTP_TIMEOUT_SEC) -> Tuple[Optional[int], Optional[Dict[str, Any]], Optional[str]]:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "ConwayVerifyOnchain/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(resp.status), json.loads(raw), None
    except Exception as exc:
        return None, None, f"{type(exc).__name__}: {exc}"


def load_claims(path: Path = CLAIMS_PATH) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def verify_onchain(
    rpc_url: str = DEFAULT_RPC_URL,
    base_url: str = DEFAULT_BASE_URL,
    claims_path: Path = CLAIMS_PATH,
) -> Dict[str, Any]:
    escrow_rows: List[Dict[str, Any]] = []
    running_total = 0.0
    escrows_all_verified = True

    for lock in VERIFIED_BASELINE_LOCKS:
        escrow_addr = str(lock.get("escrow") or "")
        vault_ata = str(lock.get("vault_ata") or "")
        label = str(lock.get("label") or escrow_addr)
        if not vault_ata:
            escrows_all_verified = False
            escrow_rows.append({
                "label": label,
                "escrow": escrow_addr,
                "vault_ata": vault_ata,
                "balance_tokens": None,
                "running_total_tokens": round(running_total, 6),
                "status": "NAO_VERIFICADO",
                "error": "vault_ata ausente",
            })
            continue

        res, err = rpc_call(rpc_url, "getTokenAccountBalance", [vault_ata])
        ui_str = ((res or {}).get("value") or {}).get("uiAmountString") if isinstance(res, dict) else None
        if err or ui_str is None:
            escrows_all_verified = False
            escrow_rows.append({
                "label": label,
                "escrow": escrow_addr,
                "vault_ata": vault_ata,
                "balance_tokens": None,
                "running_total_tokens": round(running_total, 6),
                "status": "NAO_VERIFICADO",
                "error": err or "campo uiAmountString ausente",
            })
        else:
            bal = float(ui_str)
            running_total = round(running_total + bal, 6)
            escrow_rows.append({
                "label": label,
                "escrow": escrow_addr,
                "vault_ata": vault_ata,
                "balance_tokens": round(bal, 6),
                "running_total_tokens": running_total,
                "status": "OK",
                "error": None,
            })

    onchain_locked_total = round(running_total, 6) if escrows_all_verified else None

    # Mint supply & calculated burn
    sup_res, sup_err = rpc_call(rpc_url, "getTokenSupply", [TOKEN_MINT])
    sup_ui_str = ((sup_res or {}).get("value") or {}).get("uiAmountString") if isinstance(sup_res, dict) else None
    if sup_err or sup_ui_str is None:
        onchain_supply = None
        onchain_burned = None
        supply_err = sup_err or "campo uiAmountString ausente"
    else:
        onchain_supply = round(float(sup_ui_str), 6)
        onchain_burned = round(float(INITIAL_SUPPLY) - onchain_supply, 6)
        supply_err = None

    claims, claims_err = load_claims(claims_path)
    claims_burn: Optional[float] = None
    claims_lock: Optional[float] = None
    if isinstance(claims, dict):
        burns_blk = claims.get("burns") if isinstance(claims.get("burns"), dict) else {}
        locks_blk = claims.get("jupiter_locks") if isinstance(claims.get("jupiter_locks"), dict) else {}
        raw_cb = burns_blk.get("total_supply_burned", burns_blk.get("total_tokens"))
        raw_cl = locks_blk.get("announced_total_tokens")
        claims_burn = float(raw_cb) if raw_cb is not None else None
        claims_lock = float(raw_cl) if raw_cl is not None else None

    stats_code, stats_json, stats_err = fetch_json_get(f"{base_url}/api/stats")
    stats_burn: Optional[float] = None
    stats_lock: Optional[float] = None
    if stats_code == 200 and isinstance(stats_json, dict):
        tr = stats_json.get("treasury") if isinstance(stats_json.get("treasury"), dict) else {}
        jup = tr.get("jupiter_lock") if isinstance(tr.get("jupiter_lock"), dict) else {}
        raw_sb = tr.get("total_supply_burned") if tr.get("total_supply_burned") is not None else tr.get("conway_sol_burned")
        raw_sl = jup.get("total_locked_tokens") if jup.get("total_locked_tokens") is not None else jup.get("locked_tokens")
        stats_burn = float(raw_sb) if raw_sb is not None else None
        stats_lock = float(raw_sl) if raw_sl is not None else None

    def _compare(a: Optional[float], b: Optional[float], tol: float = 1.0) -> str:
        if a is None or b is None:
            return "NAO_VERIFICADO"
        return "PASS" if abs(a - b) <= tol else "FAIL"

    comparisons = {
        "locks_onchain_vs_claims": _compare(onchain_locked_total, claims_lock, tol=0.05),
        "locks_onchain_vs_stats": _compare(onchain_locked_total, stats_lock, tol=0.05),
        "burns_onchain_vs_claims": _compare(onchain_burned, claims_burn, tol=1.0),
        "burns_onchain_vs_stats": _compare(onchain_burned, stats_burn, tol=1.0),
    }

    return {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rpc_url": rpc_url,
        "base_url": base_url,
        "mint": TOKEN_MINT,
        "jupiter_lock_program": JUPITER_LOCK_PROGRAM_ID,
        "escrows": escrow_rows,
        "onchain": {
            "locked_total_tokens": onchain_locked_total,
            "mint_supply_tokens": onchain_supply,
            "burned_tokens": onchain_burned,
            "supply_error": supply_err,
        },
        "public_claims": {
            "locked_total_tokens": claims_lock,
            "burned_tokens": claims_burn,
            "error": claims_err,
        },
        "api_stats": {
            "http_status": stats_code,
            "locked_total_tokens": stats_lock,
            "burned_tokens": stats_burn,
            "error": stats_err,
        },
        "comparisons": comparisons,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Jupiter Lock escrows and mint supply via public Solana RPC.")
    parser.add_argument("--rpc", default=DEFAULT_RPC_URL, help="Solana public RPC URL")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Public site base URL for /api/stats")
    parser.add_argument("--no-save", action="store_true", help="Do not write JSON report into reports/")
    args = parser.parse_args(argv)

    result = verify_onchain(rpc_url=args.rpc, base_url=args.base_url)

    print("endereco | saldo | total")
    for row in result["escrows"]:
        bal_s = f"{row['balance_tokens']:.6f}" if row["balance_tokens"] is not None else "NAO_VERIFICADO"
        tot_s = f"{row['running_total_tokens']:.6f}"
        print(f"{row['escrow']} | {bal_s} | {tot_s}")

    on = result["onchain"]
    cl = result["public_claims"]
    st = result["api_stats"]
    print("---")
    print(f"MINT_SUPPLY | {on['mint_supply_tokens'] if on['mint_supply_tokens'] is not None else 'NAO_VERIFICADO'} | burned={on['burned_tokens'] if on['burned_tokens'] is not None else 'NAO_VERIFICADO'}")
    print(f"LOCK_TOTAL  | onchain={on['locked_total_tokens']} | claims={cl['locked_total_tokens']} | api_stats={st['locked_total_tokens']}")
    print(f"BURN_TOTAL  | onchain={on['burned_tokens']} | claims={cl['burned_tokens']} | api_stats={st['burned_tokens']}")
    for k, v in result["comparisons"].items():
        print(f"COMPARE | {k} | {v}")

    if not args.no_save:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        date_tag = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        out_path = REPORTS_DIR / f"verify_onchain_{date_tag}.json"
        out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    return 1 if any(v == "FAIL" for v in result["comparisons"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())

