"""On-chain broadcast gate. Routes confirmation through finance adapters only."""

import math

from finance import get_finance_adapter
from security.network import assert_network_allowed
from config import config


def confirm_transfer(amount: float, recipient: str, *, agent_id: str = "", tx_type: str = "",
                     operation_id: str = "") -> str:
    """
    Confirm a transfer via the active finance backend.

    Guard logic:
    - MockLedger → always allowed (fictitious signatures).
    - SolanaAdapter on Devnet with SIMULATION_MODE=false → allowed (real Devnet broadcast).
    - SolanaAdapter on Devnet with SIMULATION_MODE=true  → returns dry-run signature.
    - Mainnet → ALWAYS BLOCKED regardless of any flag combination.
    """
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(float(amount)) or float(amount) <= 0:
        raise ValueError("Transfer amount must be finite and positive.")
    if not recipient or not str(recipient).strip():
        raise ValueError("Recipient is required.")

    assert_network_allowed(
        config.NETWORK,
        config.SIMULATION_MODE,
        config.ALLOW_ONCHAIN_BROADCAST,
        config.SOLANA_RPC_URL,
        finance_backend=config.FINANCE_BACKEND,
    )

    adapter = get_finance_adapter()

    if adapter.is_real_money:
        # ── MAINNET GATE: fail-closed unless every Phase 6 gate passes ──
        from security.mainnet_gate import assert_mainnet_ready

        assert_mainnet_ready()
        # ── MAINNET PERMANENTLY BLOCKED (unless MAINNET_AUTOMATON_MODE=true) ──
        if not getattr(config, "MAINNET_AUTOMATON_MODE", False):
            if config.NETWORK != "solana-devnet":
                raise RuntimeError(
                    "BLOQUEIO PERMANENTE: Backend real (SolanaAdapter) recusado fora da rede solana-devnet."
                )
            if "mainnet" in config.SOLANA_RPC_URL.lower():
                raise RuntimeError(
                    "PERMANENT BLOCK: RPC contains 'mainnet'. Transaction blocked."
                )
        # ── Devnet real broadcast: allowed only when simulation is OFF ──
        # If simulation is ON with real adapter, return a dry-run signature
        if config.SIMULATION_MODE:
            base_units = int(round(amount * 1_000_000))
            return f"devnet_sim_signature_{base_units}"
            
        if not config.ALLOW_ONCHAIN_BROADCAST:
            raise RuntimeError("Broadcast on-chain bloqueado (ALLOW_ONCHAIN_BROADCAST=false).")

    # Pass tx_type if the adapter supports it
    import inspect
    sig = inspect.signature(adapter.confirm_transfer)
    if "operation_id" in sig.parameters:
        # Block 2: the DB transaction id is the signer operation_id (stable across
        # blockhash rebuilds; operator approvals are bound to it).
        return adapter.confirm_transfer(amount, recipient, agent_id=agent_id, tx_type=tx_type,
                                        operation_id=operation_id)
    if "tx_type" in sig.parameters:
        return adapter.confirm_transfer(amount, recipient, agent_id=agent_id, tx_type=tx_type)
    else:
        return adapter.confirm_transfer(amount, recipient, agent_id=agent_id)


async def broadcast_raw_transaction(tx_bytes: bytes) -> str:
    """Broadcast a PRE-SIGNED raw transaction through the network policy.

    Single raw-broadcast surface for composed transactions (e.g. the agent's
    own-token mint, Phase AUTONOMOUS-TOKEN). The SAME policy gates as the
    adapter-mediated path apply (network policy + mainnet gate + broadcast
    flag), then the already-signed payload is sent as-is. Returns the
    signature string. Fail-closed: any policy miss raises before the RPC.
    """
    if not tx_bytes or not isinstance(tx_bytes, (bytes, bytearray)):
        raise ValueError("Signed transaction bytes required.")
    assert_network_allowed(
        config.NETWORK,
        config.SIMULATION_MODE,
        config.ALLOW_ONCHAIN_BROADCAST,
        config.SOLANA_RPC_URL,
        finance_backend=config.FINANCE_BACKEND,
    )
    if not config.ALLOW_ONCHAIN_BROADCAST:
        raise RuntimeError("Broadcast on-chain bloqueado (ALLOW_ONCHAIN_BROADCAST=false).")
    if config.IS_MAINNET:
        from security.mainnet_gate import assert_mainnet_ready

        assert_mainnet_ready()

    from solana.rpc.async_api import AsyncClient
    from solana.rpc.commitment import Confirmed

    from finance.signing import mark_broadcast, mark_unknown

    client = AsyncClient(config.SOLANA_RPC_URL, commitment=Confirmed)
    try:
        try:
            resp = await client.send_raw_transaction(bytes(tx_bytes))
        except Exception as exc:  # signed and maybe sent: UNKNOWN, never retried
            mark_unknown(bytes(tx_bytes), str(exc))
            raise
        mark_broadcast(bytes(tx_bytes), str(resp.value))
        return str(resp.value)
    finally:
        await client.close()
