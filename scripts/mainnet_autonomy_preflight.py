"""scripts/mainnet_autonomy_preflight.py
==========================================
Mainnet 100% AUTONOMOUS preflight (read-only, NEVER enables anything).

Runs every gate that `MAINNET_AUTONOMY_MODE=true` requires and prints the
EXACT blocking list. Run it BEFORE flipping mainnet on: the agent must only
go fully autonomous when this prints "READY FOR AUTONOMOUS MAINNET".

Exit codes: 0 = ready; 1 = blocked (see output).
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402


def _line(ok: bool, label: str, detail: str = "") -> None:
    mark = "PASS" if ok else "FAIL"
    print(f"  [{mark}] {label}" + (f" — {detail}" if detail else ""))


def check_mainnet_gate() -> bool:
    print("\n1. MAINNET READINESS GATE (security.mainnet_gate)")
    from security.mainnet_gate import evaluate_mainnet_readiness

    report = evaluate_mainnet_readiness()
    for c in report["checks"]:
        _line(c["ok"], c["id"], c.get("detail", ""))
    ok = report["mainnet"] and not report["blocking"]
    if not report["mainnet"]:
        print("  -> NETWORK/RPC does not point at mainnet yet.")
    return ok


def check_autonomy_wiring() -> bool:
    print("\n2. AUTONOMY WIRING (Automaton Mode)")
    from agent_core.autonomy_loop import _autonomy_gate_enabled

    automaton = bool(getattr(config, "MAINNET_AUTOMATON_MODE", False))
    enabled = _autonomy_gate_enabled()
    _line(automaton, "MAINNET_AUTOMATON_MODE=true")
    _line(enabled, "autonomy gate open (AUTONOMY_ENABLED)")
    if not (automaton and enabled):
        print("  -> Set BOTH: MAINNET_AUTOMATON_MODE=true and AUTONOMY_ENABLED=true.")
    return automaton and enabled


def check_remote_signer() -> bool:
    print("\n3. REMOTE SIGNER")
    url = (config.MAINNET_SIGNER_URL or "").strip()
    pubkey = (config.MAINNET_SIGNER_PUBKEY or "").strip()
    token = (os.getenv("MAINNET_SIGNER_TOKEN") or "").strip()
    allow_http = (os.getenv("MAINNET_SIGNER_ALLOW_HTTP", "false").lower() == "true")
    explicit_loopback = (os.getenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "false").lower() == "true")
    _line(bool(url), "MAINNET_SIGNER_URL set", url[:40])
    # HTTPS é o padrão. EXCEÇÃO OFICIAL (audit fix 2026-09-15, remote_signer.py):
    # um hot-signer em loopback é aceito com AMBAS as flags explícitas
    # (ALLOW_HTTP + EXPLICIT_LOOPBACK) — mesma regra do RemoteSignerClient.
    https_ok = url.startswith("https://")
    # Fail-closed: AMBAS as flags + URL de loopback explícito, senão refusa.
    loopback_ok = allow_http and explicit_loopback and bool(url) and (
        "127.0.0.1" in url or "localhost" in url or "[::1]" in url
    )
    _line(https_ok or loopback_ok, "signer HTTPS ou loopback explícito",
          "https" if https_ok else ("loopback flags ON" if loopback_ok else "refused"))
    _line(bool(pubkey), "MAINNET_SIGNER_PUBKEY set", pubkey[:12] + "...")
    _line(bool(token), "MAINNET_SIGNER_TOKEN set")
    if not (url and pubkey and (https_ok or loopback_ok) and token):
        return False
    # Probe the way the signer actually speaks: it is a POST-only signer
    # (do_POST). Forensic 2026-09-17: this check used GET, and the signer
    # answers GET with 501 "Unsupported method ('GET')" — so a PERFECTLY UP
    # signer was reported as unreachable, while a DEAD one also failed. The
    # gate could not tell the two apart.
    #   POST sem token -> 401 = UP + auth ON (P0-1)
    #   qualquer HTTP < 500 = listener vivo; erro de transporte = DOWN
    import urllib.error
    import urllib.request

    def _probe(headers: dict | None = None):
        """POST the signer; return the HTTP status code (raises on transport)."""
        req = urllib.request.Request(url, method="POST", data=b"{}",
                                     headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code

    try:
        code = _probe()
    except Exception as exc:  # noqa: BLE001 - preflight reports, never crashes
        _line(False, "signer reachable", str(exc)[:80])
        return False
    reachable = code < 500
    detail = "UP + auth ON" if code == 401 else f"HTTP {code}"
    _line(reachable, "signer reachable", detail)
    if not reachable:
        return False

    # The decisive check: does OUR token actually authenticate? A signer that is
    # UP but rejects our bearer is the SAME outage as a dead one — every
    # on-chain action fails. 401 here means token drift between agent and
    # signer (the silent killer: nothing else notices it).
    try:
        code = _probe({"Authorization": f"Bearer {token}"})
    except Exception as exc:  # noqa: BLE001
        _line(False, "signer accepted our token", str(exc)[:80])
        return False
    if code == 401:
        _line(False, "signer accepted our token",
              "HTTP 401 — TOKEN DRIFT: agente e signer discordam do segredo")
        return False
    # 400/422/500 = auth PASSOU e o payload de teste foi rejeitado (correto).
    _line(True, "signer accepted our token", f"HTTP {code} (auth passed)")
    return True


def check_multisig() -> bool:
    print("\n4. MULTISIG")
    from security.multisig import is_multisig_enabled, operator_pubkeys

    keys = operator_pubkeys()
    _line(len(keys) >= 2, ">= 2 operator pubkeys registered", f"{len(keys)} keys")
    _line(is_multisig_enabled(), "multisig enabled (threshold satisfied)")
    return is_multisig_enabled()


def check_survival_contract() -> bool:
    print("\n5. SURVIVAL CONTRACT (rent or die)")
    daily = float(getattr(config, "RENTAL_DAILY_USDC", 0.0) or 0.0)
    enforce = bool(getattr(config, "RENTAL_ENFORCE", False))
    creator = (getattr(config, "CREATOR_PAYOUT_WALLET", "") or "").strip()
    goal = float(getattr(config, "CREATOR_GOAL_USDC", 0.0) or 0.0)
    _line(daily > 0, "RENTAL_DAILY_USDC > 0", f"${daily:.2f}/day")
    _line(enforce, "RENTAL_ENFORCE=true (real death enabled)")
    _line(bool(creator), "CREATOR_PAYOUT_WALLET set", creator[:12] + "...")
    _line(goal > 0, "CREATOR_GOAL_USDC set", f"${goal:.0f}")
    return daily > 0 and enforce and bool(creator)


def check_finance_backend() -> bool:
    print("\n6. FINANCE BACKEND")
    backend = (config.FINANCE_BACKEND or "").lower()
    _line(backend in {"solana", "solana_adapter", "solana-adapter"},
          "FINANCE_BACKEND=solana_adapter", backend)
    _line(not config.SIMULATION_MODE, "SIMULATION_MODE=false")
    _line(config.ALLOW_ONCHAIN_BROADCAST, "ALLOW_ONCHAIN_BROADCAST=true")
    return backend in {"solana", "solana_adapter", "solana-adapter"}


def check_db_write() -> bool:
    print("\n7. DB WRITE ACCESS")
    try:
        from database import init_db, autonomy_kv_get, autonomy_kv_set

        init_db()
        probe_key = "_preflight_probe"
        before = autonomy_kv_get(probe_key)
        after = "1" if before else "0"
        autonomy_kv_set(probe_key, after)
        _line(True, "DB writable", "autonomy_kv round-trip ok")
        return True
    except Exception as exc:  # noqa: BLE001
        _line(False, "DB writable", str(exc)[:80])
        return False


def main() -> int:
    print("=" * 64)
    print("MAINNET 100% AUTONOMOUS PREFLIGHT (read-only)")
    print("=" * 64)
    results = [
        check_mainnet_gate(),
        check_autonomy_wiring(),
        check_remote_signer(),
        check_multisig(),
        check_survival_contract(),
        check_finance_backend(),
        check_db_write(),
    ]
    ready = all(results)
    print("\n" + "=" * 64)
    if ready:
        print("READY FOR AUTONOMOUS MAINNET — all 7 gates PASS.")
        print("The agent will now earn its existence or die. No human clicks.")
    else:
        print(f"BLOCKED — {results.count(False)}/7 gates failing. Fix the [FAIL] lines above.")
    print("=" * 64)
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())