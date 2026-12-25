"""Swap SOL -> USDC on mainnet via Jupiter (manual, operator-triggered).

FAIL-CLOSED + DRY-RUN FIRST:
  --dry-run   : fetch Jupiter quote only, print expected USDC out, NO sign, NO broadcast.
  (default)   : full flow — quote -> swap tx -> remote-signer sign -> broadcast,
                guarded by the mainnet readiness gate + SOL gas reserve.

Usage:
  python scripts/swap_sol_usdc.py --amount 0.01 --dry-run   # quote only
  python scripts/swap_sol_usdc.py --amount 0.01             # REAL broadcast

Env needed (same as agent):
  SIGNER_KEY_FILE=C:\\conway-secrets\\signer.key   (signer must be UP on :8443)
  .secrets/.env with NETWORK=solana-mainnet, MAINNET_AUTOMATON_MODE=true,
  MAINNET_EXPLICITLY_APPROVED=true, SIMULATION_MODE=false,
  FINANCE_BACKEND=solana_adapter, ALLOW_ONCHAIN_BROADCAST=true,
  GAS_REFILL_ALLOW_REAL_SWAP=true
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
QUOTE_API = "https://lite-api.jup.ag/swap/v1/quote"


def fetch_quote(amount_sol: float) -> dict:
    lamports = int(round(amount_sol * 1_000_000_000))
    if lamports <= 0:
        raise ValueError("Amount must be greater than 0.")
    url = (
        f"{QUOTE_API}?inputMint={SOL_MINT}&outputMint={USDC_MINT}"
        f"&amount={lamports}&slippageBps=50"
    )
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_gate() -> dict:
    from security.mainnet_gate import evaluate_mainnet_readiness

    report = evaluate_mainnet_readiness()
    print(json.dumps(report, indent=1))
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Swap SOL -> USDC via Jupiter (mainnet).")
    ap.add_argument("--amount", type=float, default=0.01, help="SOL amount (e.g. 0.01)")
    ap.add_argument("--dry-run", action="store_true", help="Quote only, no sign/broadcast.")
    args = ap.parse_args()

    print("=== SWAP SOL -> USDC ===")
    print(f"amount: {args.amount} SOL | dry-run: {args.dry_run}")

    print("\n[1/4] Mainnet readiness gate:")
    report = check_gate()
    if not report.get("ready") and not args.dry_run:
        print("GATE CLOSED — refusing real broadcast. Fix 'blocking' first.")
        print("(Tip: --dry-run still works for a quote.)")
        return 2

    print("\n[2/4] Current balances:")
    try:
        from finance import get_finance_adapter

        adapter = get_finance_adapter()
        sol = float(adapter.get_sol_balance() or 0.0)
        usdc = float(adapter.get_usdc_balance() or 0.0)
        print(f"  SOL:  {sol:.6f}")
        print(f"  USDC: {usdc:.4f}")
        from config import config

        reserve = float(getattr(config, "GAS_MIN_RESERVE_SOL", 0.01) or 0.01)
        print(f"  gas reserve floor: {reserve:.6f} SOL")
        if sol - args.amount < reserve and not args.dry_run:
            print(
                f"  REFUSED: swap would leave {sol - args.amount:.6f} SOL "
                f"below reserve {reserve:.6f}."
            )
            return 2
    except Exception as exc:  # noqa: BLE001
        print(f"  balance read failed: {exc}")
        if not args.dry_run:
            return 2

    print("\n[3/4] Jupiter quote (SOL -> USDC):")
    try:
        quote = fetch_quote(args.amount)
    except Exception as exc:  # noqa: BLE001
        print(f"  quote FAILED: {exc}")
        return 1
    if "error" in quote:
        print(f"  quote ERROR: {quote['error']}")
        return 1
    out_usdc = int(quote.get("outAmount", 0) or 0) / 1_000_000.0
    price_impact = quote.get("priceImpactPct", "?")
    print(f"  in:  {args.amount} SOL")
    print(f"  out: ~{out_usdc:.6f} USDC (priceImpactPct={price_impact})")

    if args.dry_run:
        print("\n[4/4] DRY-RUN: no sign, no broadcast. Done.")
        return 0

    print("\n[4/4] REAL BROADCAST via remote signer:")
    try:
        result = adapter.swap_sol_to_usdc(float(args.amount))
    except Exception as exc:  # noqa: BLE001
        print(f"  swap FAILED (nothing moved, fail-closed): {exc}")
        return 1
    print(f"  OK: {result}")
    try:
        print(f"  after SOL:  {float(adapter.get_sol_balance() or 0.0):.6f}")
        print(f"  after USDC: {float(adapter.get_usdc_balance() or 0.0):.4f}")
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    print(f"  Solscan: https://solscan.io/tx/{result.get('txid')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
