"""Phase AUTONOMOUS-TOKEN — the agent creates and owns its OWN SPL token.

The Conway Automaton contract (Conway-Research/automaton) requires the agent
to own its means of survival. This module lets the agent CREATE its own SPL
token on Solana (SPL Token Program, classic mint) where:

  - the MINT AUTHORITY and FREEZE AUTHORITY are the agent's own on-chain
    identity (the resolved key manager: loopback signer on mainnet, devnet
    KMS key on devnet);
  - the FULL INITIAL SUPPLY is minted to the agent's own ATA;
  - the mint address is persisted in autonomy_kv("own_token_mint") and the
    flow is IDEMPOTENT — a second call with a live mint is a no-op.

This is a real-money operation (rent + fees), therefore it is fail-closed:

  1. ``OWN_TOKEN_ENABLED`` must be explicitly true;
  2. ``ALLOW_ONCHAIN_BROADCAST`` must be true;
  3. on Mainnet the FULL mainnet gate (``assert_mainnet_ready``) must pass;
  4. the rent cost is capped by ``OWN_TOKEN_MAX_RENT_SOL``.

Signing note (2-signer transaction): creating a mint requires the new mint
account to sign ``create_account``. The resolved KeyManager only ever signs
index 0 (the payer). This module therefore:
  a. builds the message with signers ordered [payer, mint];
  b. obtains the payer signature via the KeyManager (key never leaves the
     KMS / remote signer);
  c. signs with the LOCAL mint keypair over the exact same payload
     (``to_bytes_versioned(msg)``) and recomposes BOTH signatures.
The mint keypair exists only inside this function scope and is never
persisted or logged — once the mint is initialized the authority is the
agent identity, so the ephemeral mint key is disposable by design.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from config import config
from database import autonomy_kv_get, autonomy_kv_set, log_audit

MINT_KV_KEY = "own_token_mint"
MINT_CREATED_AT_KV_KEY = "own_token_mint_created_at"

# Classic SPL mint account size (serde layout): 4 + 36 + 36 + 1 + 1 + 1 = 82.
_MINT_SPACE = 82


class OwnTokenError(RuntimeError):
    """Raised when the agent's own-token operation is not allowed."""


def _gate() -> None:
    """Fail-closed preconditions for creating the own token."""
    if not config.OWN_TOKEN_ENABLED:
        raise OwnTokenError(
            "OWN_TOKEN_ENABLED=false — the agent's own token creation is "
            "disabled (fail-closed)."
        )
    if not config.ALLOW_ONCHAIN_BROADCAST:
        raise OwnTokenError(
            "ALLOW_ONCHAIN_BROADCAST=false — cannot broadcast a mint tx."
        )
    if config.IS_MAINNET:
        from security.mainnet_gate import assert_mainnet_ready

        assert_mainnet_ready()
        # Defense in depth: the broadcast RPC itself must be the official
        # allowlisted endpoint (mirrors security.network.assert_readonly_rpc_allowed).
        from security.network import MAINNET_RPC_ALLOWLIST

        rpc = (config.SOLANA_RPC_URL or "").strip().lower().rstrip("/")
        if rpc not in MAINNET_RPC_ALLOWLIST:
            raise OwnTokenError(
                f"Unknown Mainnet RPC endpoint: {rpc}. Only official "
                "endpoint is allowed for the own-token creation tx."
            )


def _get_key_manager():
    """Same resolution rule as finance.solana_adapter.SolanaAdapter."""
    from security.network import is_mainnet

    if is_mainnet(getattr(config, "NETWORK", ""), getattr(config, "SOLANA_RPC_URL", "")):
        from security.remote_signer import get_mainnet_signer

        return get_mainnet_signer()
    from security.kms import DevnetEphemeralKeyManager

    return DevnetEphemeralKeyManager()


def get_own_token_mint() -> Optional[str]:
    """Persisted mint address of the agent's own token (None if not created)."""
    raw = autonomy_kv_get(MINT_KV_KEY)
    return raw or None


def build_and_sign_mint_tx(
    instructions: list,
    payer_pubkey: "Pubkey",
    key_manager: Any,
    blockhash: "Hash",
    mint_kp: "Keypair",
):
    """Compose the 2-signer mint transaction WITHOUT touching the RPC.

    Signer order in the message is [payer, mint] (payer appears first in
    ``create_account``). The KeyManager only signs index 0 and — important
    forensic detail — ``DevnetEphemeralKeyManager.sign_transaction`` REPLACES
    the whole signature vector, so we extract the payer signature from its
    output and recompose BOTH signatures over the identical message payload
    (``to_bytes_versioned(msg)``). Raises OwnTokenError if the KeyManager
    produced no real payer signature (fail-closed).
    """
    from solders.message import Message, to_bytes_versioned
    from solders.signature import Signature
    from solders.transaction import VersionedTransaction

    msg = Message.new_with_blockhash(instructions, payer_pubkey, blockhash)
    n_sigs = int(msg.header.num_required_signatures)
    unsigned = VersionedTransaction.populate(msg, [Signature.default()] * n_sigs)

    # Payer signs index 0 via the KMS/remote signer (key never leaves it).
    # Block 2: single signing boundary (lifecycle, metadata, approvals, policy).
    from finance.signing import sign_for_operation

    partially = sign_for_operation(key_manager, bytes(unsigned), operation_type="token_mint")
    signed_payer = VersionedTransaction.from_bytes(partially)
    payer_sig = signed_payer.signatures[0]
    if payer_sig == Signature.default():
        raise OwnTokenError(
            "KeyManager did not produce a payer signature (fail-closed)."
        )

    # Local mint keypair signs the SAME payload (index 1).
    mint_sig = mint_kp.sign_message(to_bytes_versioned(msg))
    return VersionedTransaction.populate(msg, [payer_sig, mint_sig]), msg


def create_own_token(agent_id: str = "conway-01") -> Dict[str, Any]:
    """Create (once) the agent's own SPL token. Idempotent, fail-closed.

    Returns a summary dict; raises OwnTokenError when not allowed and
    propagates RPC/build errors so the caller can surface them.
    """
    from solders.hash import Hash
    from solders.keypair import Keypair
    from solders.pubkey import Pubkey

    from spl.token.constants import TOKEN_PROGRAM_ID
    from spl.token.instructions import (
        create_idempotent_associated_token_account,
        get_associated_token_address,
        initialize_mint,
        mint_to,
    )
    from spl.token.models import InitializeMintParams, MintToParams
    from solders.system_program import CreateAccountParams, create_account

    # Idempotency FIRST: a live mint means the work is already done.
    existing = get_own_token_mint()
    if existing:
        return {
            "mint": existing,
            "already_existed": True,
            "network": config.NETWORK,
        }

    _gate()

    key_manager = _get_key_manager()
    payer = Pubkey.from_string(key_manager.get_public_key())

    decimals = int(config.OWN_TOKEN_DECIMALS)
    supply_base_units = int(
        round(float(config.OWN_TOKEN_INITIAL_SUPPLY) * (10 ** decimals))
    )
    max_rent_lamports = int(
        round(float(config.OWN_TOKEN_MAX_RENT_SOL) * 1_000_000_000)
    )

    # Fresh local mint keypair (disposable; authority becomes the payer).
    mint_kp = Keypair()
    mint_pubkey = mint_kp.pubkey()
    ata = get_associated_token_address(payer, mint_pubkey, TOKEN_PROGRAM_ID)

    import asyncio

    from solana.rpc.async_api import AsyncClient
    from solana.rpc.commitment import Confirmed

    async def _execute() -> Dict[str, Any]:
        client = AsyncClient(config.SOLANA_RPC_URL, commitment=Confirmed)
        try:
            blockhash_resp = await client.get_latest_blockhash()
            blockhash: Hash = blockhash_resp.value.blockhash

            rent_resp = await client.get_minimum_balance_for_rent_exemption(
                _MINT_SPACE
            )
            rent_lamports = int(rent_resp.value)
            if rent_lamports > max_rent_lamports:
                raise OwnTokenError(
                    f"Mint rent {rent_lamports} lamports exceeds the configured "
                    f"cap OWN_TOKEN_MAX_RENT_SOL={config.OWN_TOKEN_MAX_RENT_SOL}."
                )

            instructions = [
                create_account(
                    CreateAccountParams(
                        from_pubkey=payer,
                        to_pubkey=mint_pubkey,
                        lamports=rent_lamports,
                        space=_MINT_SPACE,
                        owner=TOKEN_PROGRAM_ID,
                    )
                ),
                initialize_mint(
                    InitializeMintParams(
                        decimals=decimals,
                        program_id=TOKEN_PROGRAM_ID,
                        mint=mint_pubkey,
                        mint_authority=payer,
                        freeze_authority=payer,
                    )
                ),
                create_idempotent_associated_token_account(
                    payer, payer, mint_pubkey, TOKEN_PROGRAM_ID
                ),
                mint_to(
                    MintToParams(
                        program_id=TOKEN_PROGRAM_ID,
                        mint=mint_pubkey,
                        dest=ata,
                        mint_authority=payer,
                        amount=supply_base_units,
                    )
                ),
            ]

            final_tx, _ = build_and_sign_mint_tx(
                instructions, payer, key_manager, blockhash, mint_kp
            )
            if not config.ALLOW_ONCHAIN_BROADCAST:  # defensive re-check
                raise OwnTokenError("Broadcast flag flipped mid-flight.")

        finally:
            await client.close()

        # Broadcast through the AUDITED single surface (chain.broadcast):
        # the AF/AH security scanners only allow raw-send calls in
        # broadcast.py/launch_executor.py, so the raw RPC call lives THERE —
        # preserving the zero-broadcast invariant for every other module.
        from chain.broadcast import broadcast_raw_transaction
        
        # --- EXECUTION BOUNDARY ---
        from security.multisig import require_multisig
        from finance.spend_valuation import value_lamports
        # The rent is paid in lamports; no fresh strict quote => ValuationError
        # (fail-closed, never a guessed price).
        require_multisig("own_token_create", value_lamports(int(rent_lamports)))
        # --------------------------

        signature = await broadcast_raw_transaction(bytes(final_tx))
        return {
            "mint": str(mint_pubkey),
            "ata": str(ata),
            "signature": signature,
            "rent_lamports": rent_lamports,
        }

    result = asyncio.run(_execute())

    # Persist ONLY after the broadcast returned successfully.
    import time

    autonomy_kv_set(MINT_KV_KEY, result["mint"])
    autonomy_kv_set(MINT_CREATED_AT_KV_KEY, str(time.time()))
    log_audit(
        "OWN_TOKEN_CREATED",
        "WARN",
        f"Agent created its OWN token mint {result['mint'][:12]}... "
        f"(network={config.NETWORK}, supply={config.OWN_TOKEN_INITIAL_SUPPLY}, "
        f"decimals={decimals}, authority={key_manager.get_public_key()[:12]}...).",
        details={
            "agent_id": agent_id,
            "mint": result["mint"],
            "ata": result["ata"],
            "signature": result["signature"],
            "rent_lamports": result["rent_lamports"],
            "network": config.NETWORK,
        },
    )
    return {
        "mint": result["mint"],
        "ata": result["ata"],
        "signature": result["signature"],
        "already_existed": False,
        "network": config.NETWORK,
    }


def get_own_token_status() -> Dict[str, Any]:
    """Read-only status for the dashboard / autonomy briefing."""
    mint = get_own_token_mint()
    return {
        "enabled": bool(config.OWN_TOKEN_ENABLED),
        "network": config.NETWORK,
        "mint": mint,
        "created": bool(mint),
    }


__all__ = [
    "OwnTokenError",
    "create_own_token",
    "get_own_token_mint",
    "get_own_token_status",
]
