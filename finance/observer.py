"""Read-only chain observer (devnet OR mainnet).

The "LIVE OBSERVER" concept demands that the autonomy loop keeps watching the
REAL on-chain balances even when the accounting backend is the mock ledger.
This module reads balances via JSON-RPC only:

  - NEVER imports or loads key material (the owner is a public address);
  - NEVER signs, broadcasts or sends any transaction;
  - `chain.rpc.rpc_call` itself enforces HTTPS + the read-only RPC policy, and
    the caller (autonomy_loop snapshot) re-runs the full network policy asserts;
  - the USDC mint follows the CONFIGURED network (``config.USDC_MINT``). Before
    the 2026-09-14 audit fix this read ``config.DEVNET_USDC_MINT`` on every
    deployment, so a Mainnet agent always observed 0 USDC — a false
    near-death signal feeding the survival tier;
  - Fails soft: any RPC error is reported via `ok=False` so the caller can
    fall back to the last persisted DB value (never $0 — false-death guard).
"""

from typing import Any, Dict

from config import config
from security.network import redact_rpc_url


def _owner_address() -> str:
    """Public address to observe. Public material only — never a key."""
    from security.kms import AUTHORIZED_PUBKEY

    return AUTHORIZED_PUBKEY


def read_devnet_balances(owner: str = "") -> Dict[str, Any]:
    """Read SOL + USDC balances for `owner` (read-only JSON-RPC).

    Mirrors SolanaAdapter's canonical read paths (getBalance +
    getTokenAccountsByOwner jsonParsed) without requiring a FinanceAdapter
    or any signer. Never raises: transport errors come back as `ok=False`.

    The function name is kept for backwards compatibility (it is referenced by
    the autonomy loop and the test-suite); the mint it queries is
    network-aware — ``config.USDC_MINT``.
    """
    from chain.rpc import rpc_call

    usdc_mint = config.USDC_MINT
    owner_addr = (owner or _owner_address()).strip()
    out: Dict[str, Any] = {
        "ok": False,
        "owner": owner_addr,
        "sol_balance": 0.0,
        "usdc_balance": 0.0,
        "usdc_mint": usdc_mint,
        "error": None,
        "network": config.NETWORK,
        "rpc": redact_rpc_url(config.SOLANA_RPC_URL),
    }
    try:
        bal = rpc_call(
            config.SOLANA_RPC_URL, "getBalance", [owner_addr], timeout=8.0
        )
        if not bal.get("ok"):
            raise RuntimeError(f"getBalance failed: {bal.get('error')}")
        lamports = int(((bal.get("result") or {}).get("value")) or 0)
        out["sol_balance"] = lamports / 1_000_000_000.0

        tok = rpc_call(
            config.SOLANA_RPC_URL,
            "getTokenAccountsByOwner",
            [owner_addr, {"mint": usdc_mint}, {"encoding": "jsonParsed"}],
            timeout=8.0,
        )
        if not tok.get("ok"):
            raise RuntimeError(f"getTokenAccountsByOwner failed: {tok.get('error')}")
        total = 0.0
        for acc in ((tok.get("result") or {}).get("value") or []):
            info = (acc.get("account") or {}).get("data", {}).get("parsed", {}).get("info", {})
            total += float((info.get("tokenAmount") or {}).get("uiAmount") or 0.0)
        out["usdc_balance"] = total
        out["ok"] = True
    except Exception as exc:  # noqa: BLE001 - observer never propagates RPC noise
        out["error"] = str(exc)
    return out


# Network-neutral alias (new callers should prefer this name).
read_balances = read_devnet_balances


__all__ = ["read_devnet_balances", "read_balances"]