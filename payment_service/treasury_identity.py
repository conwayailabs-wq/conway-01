"""
payment_service/treasury_identity.py — Phase 5 Treasury Identity & On-Chain Verification

READ-ONLY module. No signing, no broadcasting, no key loading.

Provides:
  - get_treasury_identity()        → validate config and derive ATA
  - observe_onchain_usdc_balance() → read USDC balance via JSON-RPC

Network posture (audit fix 2026-09-14): the mint and the RPC guard are
NETWORK-AWARE. The live deployment runs on Mainnet (Automaton Mode) while this
module used to hardcode the devnet mint and refuse any RPC containing
"mainnet" — so treasury identity was permanently UNAVAILABLE/RPC_UNAVAILABLE on
the real server. Devnet behavior is unchanged.
"""

import json
import logging
import os
import urllib.request
import urllib.error
from typing import Optional, Dict, Any

from security.network import NetworkPolicyError, assert_readonly_rpc_allowed
from security.network import urlopen_no_redirect  # L-7: RPC never follows redirects

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
# Devnet-only constant, kept for backwards compatibility (scripts/tests import
# it). The EFFECTIVE mint is resolved per-network by _default_mint().
DEVNET_USDC_MINT: str = os.getenv(
    "DEVNET_USDC_MINT", "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
)
TREASURY_OWNER_WALLET: str = os.getenv("TREASURY_OWNER_WALLET", "")
SOLANA_RPC_URL: str = os.getenv("SOLANA_RPC_URL", "https://api.devnet.solana.com")

# SPL Token Program IDs
SPL_TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"


def _default_mint() -> str:
    """The USDC mint that exists on the CONFIGURED network (devnet or mainnet)."""
    from config import config

    return config.USDC_MINT


def _default_rpc() -> str:
    """The configured RPC endpoint (falls back to the env constant)."""
    try:
        from config import config

        return config.SOLANA_RPC_URL or SOLANA_RPC_URL
    except Exception:  # noqa: BLE001 - config unavailable: use the env value
        return SOLANA_RPC_URL


def _treasury_owner() -> str:
    """Treasury owner wallet, resolved through config (monkeypatch-friendly).

    Falls back to the module constant so direct env-only imports keep working.
    """
    try:
        from config import config

        w = (config.TREASURY_OWNER_WALLET or "").strip()
        if not w and getattr(config, "IS_MAINNET", False):
            w = (getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "").strip()
        return w or TREASURY_OWNER_WALLET.strip()
    except Exception:  # noqa: BLE001 - config unavailable: use the env value
        return TREASURY_OWNER_WALLET.strip()


def _network_label() -> str:
    """'solana-mainnet' / 'solana-devnet' — never a hardcoded devnet claim."""
    try:
        from config import config

        return config.PAYMENT_NETWORK
    except Exception:  # noqa: BLE001 - config unavailable: derive from the RPC
        return "solana-mainnet" if "mainnet" in SOLANA_RPC_URL.lower() else "solana-devnet"


def _assert_devnet(rpc_url: str) -> None:
    """Fail-closed RPC guard (kept under its historical name).

    Mainnet is refused unless the deployment is in Automaton Mode and the
    endpoint is the official allowlisted one — the same contract already used
    by chain.rpc._assert_rpc_safe. Raises RuntimeError so callers keep their
    existing ``except RuntimeError`` handlers.
    """
    try:
        assert_readonly_rpc_allowed(rpc_url)
    except NetworkPolicyError as exc:
        raise RuntimeError(f"MAINNET BLOQUEADA: {exc} ({rpc_url})") from exc


def _rpc_post(method: str, params: list, rpc_url: str) -> Any:
    """Generic JSON-RPC POST helper. Read-only methods only."""
    if not (rpc_url or "").strip():
        raise RuntimeError("RPC_UNAVAILABLE: RPC URL is empty")
    _assert_devnet(rpc_url)
    max_bytes = 1_048_576
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    ).encode()
    req = urllib.request.Request(
        rpc_url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urlopen_no_redirect(req, timeout=10) as resp:
            try:
                raw = resp.read(max_bytes + 1)
            except TypeError:
                raw = resp.read()
        if len(raw) > max_bytes:
            raise RuntimeError("RPC_UNAVAILABLE: response exceeded 1 MB cap")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise RuntimeError("RPC_UNAVAILABLE: response is not a JSON object")
        return data
    except urllib.error.URLError as exc:
        raise RuntimeError(f"RPC_UNAVAILABLE: {exc}") from exc


def derive_ata(owner: str = "", mint: str = "") -> Optional[str]:
    """
    Derive the Associated Token Account address for owner + mint.
    Pure local computation — no network, no key loading, no state mutation.
    Returns None if inputs are missing or invalid.
    """
    _owner = owner or _treasury_owner()
    _mint = mint or _default_mint()
    if not _owner or not _mint:
        return None
    try:
        from solders.pubkey import Pubkey
        from spl.token.instructions import get_associated_token_address
        ata = get_associated_token_address(Pubkey.from_string(_owner), Pubkey.from_string(_mint))
        return str(ata)
    except Exception as exc:
        logger.warning("ATA derivation failed: %s", exc)
        return None


def get_treasury_identity(rpc_url: str = "") -> Dict[str, Any]:
    """
    Validate treasury configuration and return identity snapshot.
    Makes ONE RPC call (getParsedAccountInfo on the ATA) if ATA can be derived.
    Returns a dict with all status fields.

    This function never loads private keys, signs, or sends transactions.
    """
    effective_rpc = rpc_url or _default_rpc()
    owner = _treasury_owner()
    mint = _default_mint()
    ata = derive_ata(owner, mint)

    result: Dict[str, Any] = {
        "owner_wallet": owner or None,
        "owner_configured": bool(owner),
        "mint": mint,
        "treasury_usdc_ata": ata,
        "ata_derived": ata is not None,
        "ata_exists_onchain": False,
        "ata_owner_valid": False,
        "ata_mint_valid": False,
        "on_chain_usdc_balance_bu": None,
        "on_chain_usdc_balance": None,
        "rpc_status": "NOT_CALLED",
        "treasury_status": "UNCONFIGURED",
        "network": _network_label(),
    }

    if not owner:
        result["treasury_status"] = "UNCONFIGURED"
        result["rpc_status"] = "SKIPPED"
        return result

    if ata is None:
        result["treasury_status"] = "ATA_DERIVATION_FAILED"
        result["rpc_status"] = "SKIPPED"
        return result

    # Read-only RPC: getParsedAccountInfo on the ATA
    try:
        resp = _rpc_post("getParsedAccountInfo", [ata, {"encoding": "jsonParsed"}], effective_rpc)
        val = (resp.get("result") or {}).get("value")
        result["rpc_status"] = "OK"

        if val is None:
            result["ata_exists_onchain"] = False
            result["treasury_status"] = "ATA_NOT_FOUND"
            return result

        result["ata_exists_onchain"] = True
        data = val.get("data") or {}

        if isinstance(data, dict) and data.get("program") == "spl-token":
            parsed_info = (data.get("parsed") or {}).get("info") or {}
            ata_mint = parsed_info.get("mint")
            ata_owner = parsed_info.get("owner")
            amount_str = (parsed_info.get("tokenAmount") or {}).get("amount", "0")

            result["ata_mint_valid"] = (ata_mint == mint)
            result["ata_owner_valid"] = (ata_owner == owner)
            result["on_chain_usdc_balance_bu"] = int(amount_str)
            result["on_chain_usdc_balance"] = round(int(amount_str) / 1_000_000, 6)

            if result["ata_mint_valid"] and result["ata_owner_valid"]:
                result["treasury_status"] = "VALID"
            elif not result["ata_mint_valid"]:
                result["treasury_status"] = "INVALID_MINT"
            else:
                result["treasury_status"] = "INVALID_OWNER"
        else:
            result["treasury_status"] = "UNKNOWN_ACCOUNT_TYPE"

    except RuntimeError as exc:
        result["rpc_status"] = str(exc)
        result["treasury_status"] = "RPC_UNAVAILABLE"

    return result


def observe_onchain_usdc_balance(rpc_url: str = "") -> Dict[str, Any]:
    """
    Read the current USDC balance of the Treasury ATA via getTokenAccountBalance.
    READ-ONLY. Returns a dict with balance info and status.
    Returns None balance if treasury is not configured or RPC fails (fail-closed).
    """
    effective_rpc = rpc_url or _default_rpc()
    ata = derive_ata()

    base: Dict[str, Any] = {
        "ata": ata,
        "balance_bu": None,
        "balance_usdc": None,
        "rpc_status": "NOT_CALLED",
        "observation_status": "UNCONFIGURED",
    }

    if not _treasury_owner():
        return base

    if ata is None:
        base["observation_status"] = "ATA_DERIVATION_FAILED"
        return base

    try:
        _assert_devnet(effective_rpc)
        resp = _rpc_post("getTokenAccountBalance", [ata], effective_rpc)
        val = (resp.get("result") or {}).get("value")
        base["rpc_status"] = "OK"

        if val is None:
            base["observation_status"] = "ATA_NOT_FOUND"
            return base

        amount_str = val.get("amount", "0")
        base["balance_bu"] = int(amount_str)
        base["balance_usdc"] = round(int(amount_str) / 1_000_000, 6)
        base["observation_status"] = "OBSERVED"

    except RuntimeError as exc:
        base["rpc_status"] = str(exc)
        base["observation_status"] = "RPC_UNAVAILABLE"

    return base
