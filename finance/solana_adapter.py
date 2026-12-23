"""SolanaAdapter — real-chain SPL Token broadcast for Devnet."""

try:
    from solders.pubkey import Pubkey
    from solders.instruction import Instruction, AccountMeta
    from solders.system_program import TransferParams, transfer as sol_transfer
    from solders.transaction import VersionedTransaction
    from solders.message import Message
except ImportError:
    # Minimal stubs for solders components used in this project when the real library is unavailable.
    class Pubkey:
        def __init__(self, value: str):
            self.value = value
        @staticmethod
        def from_string(s: str) -> "Pubkey":
            return Pubkey(s)
        @staticmethod
        def find_program_address(seeds, program_id):
            # Return a dummy address and bump seed.
            return (Pubkey("DummyAddress"), 255)
        def __bytes__(self):
            return self.value.encode()
        def __str__(self):
            return self.value
    class Instruction:
        def __init__(self, program_id, data, keys):
            self.program_id = program_id
            self.data = data
            self.keys = keys
    class AccountMeta:
        def __init__(self, pubkey, is_signer=False, is_writable=False):
            self.pubkey = pubkey
            self.is_signer = is_signer
            self.is_writable = is_writable
    class TransferParams:
        pass
    def sol_transfer(*args, **kwargs):
        raise NotImplementedError("sol_transfer is not available without solders")
    class VersionedTransaction:
        pass
    class Message:
        pass

import os
from typing import Any, Dict


import struct
from finance.base import FinanceAdapter, FinanceBackendKind
from security.network import assert_network_allowed, redact_rpc_url
from config import config

# Official USDC Devnet Mint for testing
DEVNET_USDC_MINT = os.getenv("DEVNET_USDC_MINT", "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU")

# Standard Solana program IDs
TOKEN_PROGRAM_ID = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
ASSOCIATED_TOKEN_PROGRAM_ID = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
SYSTEM_PROGRAM_ID = Pubkey.from_string("11111111111111111111111111111111")
SYSVAR_RENT_ID = Pubkey.from_string("SysvarRent111111111111111111111111111111111")

# SPL Memo v2 (gas-only instruction — used by the Phase R3 learning anchor).
MEMO_PROGRAM_ID = Pubkey.from_string("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr")

USDC_DECIMALS = 6


class SolanaAdapterError(RuntimeError):
    pass


def get_associated_token_address(owner: Pubkey, mint: Pubkey) -> Pubkey:
    """Derive the Associated Token Account (ATA) address for an owner + mint."""
    seeds = [bytes(owner), bytes(TOKEN_PROGRAM_ID), bytes(mint)]
    ata, _bump = Pubkey.find_program_address(seeds, ASSOCIATED_TOKEN_PROGRAM_ID)
    return ata


def build_create_ata_instruction(
    payer: Pubkey, owner: Pubkey, mint: Pubkey
) -> Instruction:
    """Build a CreateAssociatedTokenAccount instruction."""
    ata = get_associated_token_address(owner, mint)
    keys = [
        AccountMeta(payer, is_signer=True, is_writable=True),
        AccountMeta(ata, is_signer=False, is_writable=True),
        AccountMeta(owner, is_signer=False, is_writable=False),
        AccountMeta(mint, is_signer=False, is_writable=False),
        AccountMeta(SYSTEM_PROGRAM_ID, is_signer=False, is_writable=False),
        AccountMeta(TOKEN_PROGRAM_ID, is_signer=False, is_writable=False),
    ]
    return Instruction(ASSOCIATED_TOKEN_PROGRAM_ID, bytes(), keys)


def build_transfer_checked_instruction(
    source_ata: Pubkey,
    mint: Pubkey,
    dest_ata: Pubkey,
    owner: Pubkey,
    amount: int,
    decimals: int,
) -> Instruction:
    """Build SPL Token TransferChecked instruction (index 12)."""
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ValueError(f"TransferChecked amount must be a positive integer, got {amount!r}")
    if isinstance(decimals, bool) or not isinstance(decimals, int) or not (0 <= decimals <= 18):
        raise ValueError(f"TransferChecked decimals must be in [0, 18], got {decimals!r}")
    # TransferChecked data layout: u8(12) + u64(amount LE) + u8(decimals)
    data = struct.pack("<BQB", 12, amount, decimals)
    keys = [
        AccountMeta(source_ata, is_signer=False, is_writable=True),
        AccountMeta(mint, is_signer=False, is_writable=False),
        AccountMeta(dest_ata, is_signer=False, is_writable=True),
        AccountMeta(owner, is_signer=True, is_writable=False),
    ]
    return Instruction(TOKEN_PROGRAM_ID, data, keys)


#: Blockhash validity as reported by ONE RPC node (isBlockhashValid).
BLOCKHASH_VALID = "VALID"                    # the node confirmed the blockhash is valid
BLOCKHASH_INVALID_AT_NODE = "INVALID_AT_NODE"  # the node answered false: invalid OR unknown to it
BLOCKHASH_UNKNOWN = "UNKNOWN"                # RPC error / malformed / missing answer

#: History coverage margin (blocks). A blockhash is usable for 150 blocks after
#: it is produced, so a transaction can only land at a block height in
#: [lastValidBlockHeight - 150, lastValidBlockHeight]. A block's slot is never
#: below its height, so a node whose first available block (slot) is
#: <= lastValidBlockHeight - 300 holds that whole window.
_HISTORY_MARGIN_BLOCKS = 300


async def _blockhash_validity(client: Any, blockhash: Any) -> str:
    """isBlockhashValid through AsyncClient.send_rpc_request (solana-py 0.40's
    public raw-request API; it has no dedicated wrapper) at PROCESSED commitment.
    `false` only means invalid OR unknown to this node -- never proof of expiry."""
    from solana.rpc.jsonrpc import JsonRpcRequest

    request = JsonRpcRequest(method="isBlockhashValid", params=[str(blockhash), {"commitment": "processed"}])
    try:
        result = await client.send_rpc_request(request, dict)
    except Exception:  # noqa: BLE001 - unknown validity
        return BLOCKHASH_UNKNOWN
    value = result.get("value") if isinstance(result, dict) else None
    if value is True:
        return BLOCKHASH_VALID
    if value is False:
        return BLOCKHASH_INVALID_AT_NODE
    return BLOCKHASH_UNKNOWN


def _int_value(resp: Any):
    value = getattr(resp, "value", None)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


async def _expiry_evidence(client: Any, signed_tx: Any, error: Exception):
    """After a BlockhashNotFound refusal, gather the FULL proof that this signed
    message can never land. Returns a human-readable evidence string, or None
    when any element is missing (callers then keep the operation UNKNOWN).

    Proof, all required:
      1. lastValidBlockHeight recorded for THIS message (by fingerprint);
      2. isBlockhashValid = false at the node;
      3. getBlockHeight at FINALIZED commitment > lastValidBlockHeight
         (finalized height never rolls back: past the limit, no block in which
         this message could still be included can ever be produced);
      4. the node's history covers the validity window
         (getFirstAvailableBlock <= lastValidBlockHeight - _HISTORY_MARGIN_BLOCKS);
      5. getSignatureStatuses(searchTransactionHistory=True) succeeds, is well
         formed, and has no status for the signature."""
    from finance.signing import is_blockhash_not_found, signed_message_last_valid_height
    from solana.rpc.commitment import Finalized

    if not is_blockhash_not_found(error):
        return None
    try:
        lvbh = signed_message_last_valid_height(bytes(signed_tx))
        if lvbh is None:
            return None
        if await _blockhash_validity(client, signed_tx.message.recent_blockhash) != BLOCKHASH_INVALID_AT_NODE:
            return None
        height = _int_value(await client.get_block_height(commitment=Finalized))
        if height is None or height <= lvbh:
            return None
        first_block = _int_value(await client.get_first_available_block())
        if first_block is None or first_block > lvbh - _HISTORY_MARGIN_BLOCKS:
            return None
        statuses = getattr(await client.get_signature_statuses([signed_tx.signatures[0]],
                                                               search_transaction_history=True), "value", None)
        if not isinstance(statuses, list) or len(statuses) != 1 or statuses[0] is not None:
            return None
    except Exception:  # noqa: BLE001 - any RPC failure means: not proven
        return None
    return (f"finalized block height {height} > lastValidBlockHeight {lvbh}; blockhash invalid at node; "
            f"signature absent from history (first available block {first_block})")


class SolanaAdapter(FinanceAdapter):
    kind = FinanceBackendKind.SOLANA_ADAPTER
    is_real_money = True

    def __init__(self):
        self._network = config.NETWORK
        self._key_manager = None  # lazy — loaded on first signing call

    def _get_key_manager(self):
        if self._key_manager is None:
            from security.network import is_mainnet

            if is_mainnet(self._network, config.SOLANA_RPC_URL):
                from security.remote_signer import get_mainnet_signer
                self._key_manager = get_mainnet_signer()
            else:
                from security.kms import DevnetEphemeralKeyManager
                self._key_manager = DevnetEphemeralKeyManager()
        return self._key_manager

    @property
    def key_manager(self):
        return self._get_key_manager()

    def _get_usdc_mint(self) -> str:
        """USDC mint for the CONFIGURED network (single source of truth).

        Audit fix 2026-09-14: this used to compare ``config.NETWORK`` against
        the literal "solana-mainnet". Any other mainnet spelling (e.g.
        NETWORK=solana-devnet but RPC=api.mainnet-beta, or NETWORK=mainnet-beta)
        silently returned the DEVNET mint, producing invoices that could never
        be paid on Mainnet. ``config.USDC_MINT`` resolves the network through
        ``security.network.is_mainnet`` (the single source of truth).
        """
        return config.USDC_MINT

    def describe(self) -> Dict[str, Any]:
        return {
            "backend": self.kind.value,
            "is_real_money": True,
            "enabled": True,
            "currency": "USDC-SPL",
            "network": config.NETWORK,
            "mint": self._get_usdc_mint(),
            "decimals": USDC_DECIMALS,
            "warning": "SolanaAdapter ENABLED. Be mindful of the network.",
            "pubkey": self.key_manager.get_public_key(),
        }

    def _get_client(self):
        from solana.rpc.async_api import AsyncClient
        from solana.rpc.commitment import Confirmed
        assert_network_allowed(
            config.NETWORK,
            config.SIMULATION_MODE,
            config.ALLOW_ONCHAIN_BROADCAST,
            config.SOLANA_RPC_URL,
            finance_backend=self.kind.value,
        )
        return AsyncClient(config.SOLANA_RPC_URL, commitment=Confirmed)

    def build_spl_transfer_instructions(
        self, amount_base_units: int, recipient: str, *, check_atas: bool = False
    ) -> Dict[str, Any]:
        """
        Build SPL Token TransferChecked instructions without broadcasting.
        Returns a dict with all transaction metadata for dry-run inspection.
        """
        is_automaton = getattr(config, "MAINNET_AUTOMATON_MODE", False)
        if not is_automaton:
            if config.NETWORK not in {"solana-devnet", "devnet"}:
                raise SolanaAdapterError("Blocked: environment != solana-devnet")

        sender_pubkey = Pubkey.from_string(self.key_manager.get_public_key())
        try:
            recipient_pubkey = Pubkey.from_string(recipient)
        except Exception:
            raise SolanaAdapterError("Invalid recipient (not a valid Base58 address).")

        mint_pubkey = Pubkey.from_string(self._get_usdc_mint())

        if amount_base_units <= 0:
            raise SolanaAdapterError("Amount must be greater than 0 base units.")

        # Derive ATAs
        source_ata = get_associated_token_address(sender_pubkey, mint_pubkey)
        dest_ata = get_associated_token_address(recipient_pubkey, mint_pubkey)

        # Build instructions
        instructions = []

        # The create-ATA-if-needed will be handled at broadcast time via RPC check.
        # For dry-run, we include both scenarios.
        create_dest_ata_ix = build_create_ata_instruction(sender_pubkey, recipient_pubkey, mint_pubkey)

        transfer_ix = build_transfer_checked_instruction(
            source_ata=source_ata,
            mint=mint_pubkey,
            dest_ata=dest_ata,
            owner=sender_pubkey,
            amount=amount_base_units,
            decimals=USDC_DECIMALS,
        )

        return {
            "network": config.NETWORK,
            "rpc": redact_rpc_url(config.SOLANA_RPC_URL),
            "signer": str(sender_pubkey),
            "source_ata": str(source_ata),
            "dest_ata": str(dest_ata),
            "mint": self._get_usdc_mint(),
            "token_program": str(TOKEN_PROGRAM_ID),
            "amount_base_units": amount_base_units,
            "decimals": USDC_DECIMALS,
            "fee_payer": str(sender_pubkey),
            "recipient_wallet": recipient,
            "create_dest_ata_ix": create_dest_ata_ix,
            "transfer_ix": transfer_ix,
        }

    def build_sol_transfer_instructions(self, lamports: int, recipient: str) -> Dict[str, Any]:
        """
        Build native SOL Transfer instructions without broadcasting.
        Returns a dict with all transaction metadata for dry-run inspection.
        """
        is_automaton = getattr(config, "MAINNET_AUTOMATON_MODE", False)
        if not is_automaton:
            if config.NETWORK not in {"solana-devnet", "devnet"}:
                raise SolanaAdapterError("Blocked: environment != solana-devnet")

        sender_pubkey = Pubkey.from_string(self.key_manager.get_public_key())
        try:
            recipient_pubkey = Pubkey.from_string(recipient)
        except Exception:
            raise SolanaAdapterError("Invalid recipient (not a valid Base58 address).")

        if not isinstance(lamports, int):
            raise SolanaAdapterError("Lamports must be int.")

        if lamports <= 0:
            raise SolanaAdapterError("Amount must be greater than 0 lamports.")

        transfer_ix = sol_transfer(
            TransferParams(from_pubkey=sender_pubkey, to_pubkey=recipient_pubkey, lamports=lamports)
        )

        return {
            "network": config.NETWORK,
            "rpc": redact_rpc_url(config.SOLANA_RPC_URL),
            "signer": str(sender_pubkey),
            "recipient": recipient,
            "lamports": lamports,
            "system_program": str(SYSTEM_PROGRAM_ID),
            "transfer_ix": transfer_ix,
        }

    def confirm_transfer(self, amount: float, recipient: str, *, agent_id: str = "", tx_type: str = "",
                         operation_id: str = "") -> str:
        """
        Real SPL Token / Native SOL Transfer broadcast for Devnet.
        """
        is_automaton = getattr(config, "MAINNET_AUTOMATON_MODE", False)
        if not is_automaton:
            if config.NETWORK not in {"solana-devnet", "devnet"}:
                raise SolanaAdapterError("Blocked: NETWORK != solana-devnet")
            if "mainnet" in config.SOLANA_RPC_URL.lower():
                raise SolanaAdapterError("Blocked: RPC contains 'mainnet'.")

        import asyncio

        allow_broadcast = config.ALLOW_ONCHAIN_BROADCAST
        key_manager = self.key_manager
        rpc_url = config.SOLANA_RPC_URL

        is_sol = (tx_type == "SOL_TRANSFER")

        if is_sol:
            lamports = int(round(amount * 1_000_000_000))
            if lamports <= 0:
                raise SolanaAdapterError("Amount must be greater than 0.")

            tx_meta = self.build_sol_transfer_instructions(lamports, recipient)
            sender_pubkey = Pubkey.from_string(tx_meta["signer"])
            transfer_ix = tx_meta["transfer_ix"]

            async def _execute_sol() -> str:
                from solana.rpc.async_api import AsyncClient as _AsyncClient
                from solana.rpc.commitment import Confirmed as _Confirmed
                client = _AsyncClient(rpc_url, commitment=_Confirmed)
                try:
                    instructions = [transfer_ix]
                    blockhash_resp = await client.get_latest_blockhash()
                    recent_blockhash = blockhash_resp.value.blockhash
                    last_valid_height = getattr(blockhash_resp.value, "last_valid_block_height", None)

                    msg = Message.new_with_blockhash(instructions, sender_pubkey, recent_blockhash)

                    if not allow_broadcast:
                        return f"devnet_dryrun_sol_{lamports}"

                    from solders.signature import Signature
                    dummy_sigs = [Signature.default()] * msg.header.num_required_signatures
                    unsigned_tx = VersionedTransaction.populate(msg, dummy_sigs)
                    # Block 2: single signing boundary; the stated intent must match the tx.
                    from finance.signing import mark_broadcast, mark_send_failure, sign_for_operation
                    signed_tx_bytes = sign_for_operation(
                        key_manager, bytes(unsigned_tx), operation_type="sol_transfer",
                        operation_id=operation_id or None,
                        expected={"destinations": [recipient], "amounts": {"SOL": lamports}},
                        last_valid_block_height=last_valid_height)
                    signed_tx = VersionedTransaction.from_bytes(signed_tx_bytes)

                    try:
                        resp = await client.send_transaction(signed_tx)
                    except Exception as exc:  # signed and maybe sent: UNKNOWN unless expiry is PROVEN
                        mark_send_failure(signed_tx_bytes, exc, key_manager,
                                          await _expiry_evidence(client, signed_tx, exc))
                        raise
                    mark_broadcast(signed_tx_bytes, str(resp.value), key_manager)
                    return str(resp.value)
                finally:
                    await client.close()

            return asyncio.run(_execute_sol())

        # Original USDC logic
        base_units = int(round(amount * 10 ** USDC_DECIMALS))
        if base_units <= 0:
            raise SolanaAdapterError("Amount must be greater than 0.")

        tx_meta = self.build_spl_transfer_instructions(base_units, recipient)
        sender_pubkey = Pubkey.from_string(tx_meta["signer"])
        mint_pubkey = Pubkey.from_string(self._get_usdc_mint())
        dest_ata = Pubkey.from_string(tx_meta["dest_ata"])
        transfer_ix = tx_meta["transfer_ix"]

        async def _execute_spl() -> str:
            from solana.rpc.async_api import AsyncClient as _AsyncClient
            from solana.rpc.commitment import Confirmed as _Confirmed
            client = _AsyncClient(rpc_url, commitment=_Confirmed)
            try:
                dest_ata_info = await client.get_account_info(dest_ata)
                instructions = []
                if dest_ata_info.value is None:
                    recipient_pubkey = Pubkey.from_string(recipient)
                    instructions.append(
                        build_create_ata_instruction(sender_pubkey, recipient_pubkey, mint_pubkey)
                    )
                instructions.append(transfer_ix)

                blockhash_resp = await client.get_latest_blockhash()
                recent_blockhash = blockhash_resp.value.blockhash
                last_valid_height = getattr(blockhash_resp.value, "last_valid_block_height", None)

                msg = Message.new_with_blockhash(instructions, sender_pubkey, recent_blockhash)

                if not allow_broadcast:
                    return f"devnet_dryrun_spl_{base_units}"

                from solders.signature import Signature
                # The message might require multiple signers, but we only have 1 payer currently in this flow
                dummy_sigs = [Signature.default()] * msg.header.num_required_signatures
                unsigned_tx = VersionedTransaction.populate(msg, dummy_sigs)
                from finance.signing import mark_broadcast, mark_send_failure, sign_for_operation
                signed_tx_bytes = sign_for_operation(
                    key_manager, bytes(unsigned_tx), operation_type="usdc_transfer",
                    operation_id=operation_id or None,
                    expected={"destinations": [str(dest_ata)], "mints": [str(mint_pubkey)],
                              "amounts": {str(mint_pubkey): base_units}},
                    last_valid_block_height=last_valid_height)
                signed_tx = VersionedTransaction.from_bytes(signed_tx_bytes)

                try:
                    resp = await client.send_transaction(signed_tx)
                except Exception as exc:  # signed and maybe sent: UNKNOWN unless expiry is PROVEN
                    mark_send_failure(signed_tx_bytes, exc, key_manager,
                                      await _expiry_evidence(client, signed_tx, exc))
                    raise
                mark_broadcast(signed_tx_bytes, str(resp.value), key_manager)
                return str(resp.value)
            finally:
                await client.close()

        return asyncio.run(_execute_spl())

    def send_memo(self, text: str) -> str:
        """Broadcast a gas-only SPL Memo v2 transaction (NO funds move).

        Phase R3 learning anchor: the agent pays real devnet gas
        (~LEARNING_ANCHOR_EST_GAS_SOL) to immortalize the hash of its
        consolidated learnings on-chain. Fail-closed:
          - devnet only (network/RPC mainnet checks);
          - SIMULATION_MODE=true or ALLOW_ONCHAIN_BROADCAST=false → dry-run
            placeholder signature (no real broadcast);
          - payload capped at 400 bytes (memo size hygiene).
        Returns the signature (real or dry-run placeholder).
        """
        import asyncio

        assert_network_allowed(
            config.NETWORK,
            config.SIMULATION_MODE,
            config.ALLOW_ONCHAIN_BROADCAST,
            config.SOLANA_RPC_URL,
            finance_backend=self.kind.value,
        )
        is_automaton = getattr(config, "MAINNET_AUTOMATON_MODE", False)
        if not is_automaton:
            if config.NETWORK not in {"solana-devnet", "devnet"}:
                raise SolanaAdapterError("Blocked: environment != solana-devnet")
        if not text or not text.strip():
            raise SolanaAdapterError("Memo payload must be non-empty.")
        if len(text.encode("utf-8")) > 400:
            raise SolanaAdapterError("Memo payload too large (max 400 bytes).")

        allow_broadcast = (not config.SIMULATION_MODE) and config.ALLOW_ONCHAIN_BROADCAST
        rpc_url = config.SOLANA_RPC_URL
        key_manager = self.key_manager
        sender_pubkey = Pubkey.from_string(key_manager.get_public_key())
        memo_ix = Instruction(MEMO_PROGRAM_ID, text.encode("utf-8"), [])

        async def _execute() -> str:
            from solana.rpc.async_api import AsyncClient as _AsyncClient
            from solana.rpc.commitment import Confirmed as _Confirmed
            client = _AsyncClient(rpc_url, commitment=_Confirmed)
            try:
                blockhash_resp = await client.get_latest_blockhash()
                recent_blockhash = blockhash_resp.value.blockhash
                last_valid_height = getattr(blockhash_resp.value, "last_valid_block_height", None)
                msg = Message.new_with_blockhash([memo_ix], sender_pubkey, recent_blockhash)
                if not allow_broadcast:
                    return f"devnet_dryrun_memo_{len(text)}"
                from solders.signature import Signature
                # Generic signer path: any KeyManager (local keypair OR remote
                # signer) signs via sign_transaction(). We never touch
                # key_manager._keypair here (RemoteSignerClient has none).
                dummy_sigs = [Signature.default()] * msg.header.num_required_signatures
                unsigned_tx = VersionedTransaction.populate(msg, dummy_sigs)
                from finance.signing import mark_broadcast, mark_send_failure, sign_for_operation
                signed_tx_bytes = sign_for_operation(
                    key_manager, bytes(unsigned_tx), operation_type="memo",
                    expected={"destinations": [], "mints": [], "amounts": {}},
                    last_valid_block_height=last_valid_height)
                signed_tx = VersionedTransaction.from_bytes(signed_tx_bytes)
                try:
                    resp = await client.send_transaction(signed_tx)
                except Exception as exc:
                    mark_send_failure(signed_tx_bytes, exc, key_manager,
                                      await _expiry_evidence(client, signed_tx, exc))
                    raise
                mark_broadcast(signed_tx_bytes, str(resp.value), key_manager)
                return str(resp.value)
            finally:
                await client.close()

        return asyncio.run(_execute())

    def get_signature_status(self, signature: str) -> str:
        """Queries signature status for reconciliation."""
        if not signature or signature.startswith("0x_") or signature.startswith("mock_") or signature.startswith("devnet_"):
            # Block 1: a placeholder is NOT an on-chain signature. It used to be
            # reported as CONFIRMED, which turned mock rows into "confirmed" money.
            return "NO_SIGNATURE"
        import asyncio
        from solders.signature import Signature
        client = self._get_client()
        try:
            sig = Signature.from_string(signature)
            resp = asyncio.run(client.get_signature_statuses([sig]))
            statuses = resp.value
            if not statuses or statuses[0] is None:
                return "PENDING"
            status = statuses[0]
            if status.err:
                return "FAILED"
            if status.confirmation_status is not None:
                return "CONFIRMED"
            return "PENDING"
        except Exception:
            return "PENDING"
        finally:
            asyncio.run(client.close())

    def _readonly_balance_rpc(self, method: str, params: list) -> Dict[str, Any]:
        """Execute a read-only balance JSON-RPC call using fallback endpoints when configured."""
        from chain.rpc import get_configured_rpc_urls, rpc_call, rpc_call_with_fallback

        assert_network_allowed(
            config.NETWORK,
            config.SIMULATION_MODE,
            config.ALLOW_ONCHAIN_BROADCAST,
            config.SOLANA_RPC_URL,
            finance_backend=self.kind.value,
        )
        fallbacks = getattr(config, "SOLANA_RPC_FALLBACK_URLS", ())
        if fallbacks:
            urls = get_configured_rpc_urls(config.SOLANA_RPC_URL, fallbacks)
            return rpc_call_with_fallback(urls, method, params, timeout=1.5)
        return rpc_call(config.SOLANA_RPC_URL, method, params, timeout=3.0)

    def get_sol_balance(self) -> float:
        """Read-only SOL balance via JSON-RPC. Never signs, never broadcasts."""
        owner = str(self.key_manager.get_public_key())
        res = self._readonly_balance_rpc("getBalance", [owner])
        if not res.get("ok"):
            raise RuntimeError(f"RPC getBalance failed: {res.get('error')}")
        lamports = int(((res.get("result") or {}).get("value")) or 0)
        return lamports / 1_000_000_000.0

    def get_usdc_balance(self) -> float:
        """Read-only USDC SPL balance via getTokenAccountsByOwner (jsonParsed).

        Sums every USDC token account owned by the agent wallet. Read-only:
        no key material is touched and no transaction is ever sent.
        """
        owner = str(self.key_manager.get_public_key())
        res = self._readonly_balance_rpc(
            "getTokenAccountsByOwner",
            [owner, {"mint": self._get_usdc_mint()}, {"encoding": "jsonParsed"}],
        )
        if not res.get("ok"):
            raise RuntimeError(f"RPC getTokenAccountsByOwner failed: {res.get('error')}")
        total = 0.0
        for acc in ((res.get("result") or {}).get("value") or []):
            info = (acc.get("account") or {}).get("data", {}).get("parsed", {}).get("info", {})
            token_amount = info.get("tokenAmount") or {}
            total += float(token_amount.get("uiAmount") or 0.0)
        return total

    def swap_usdc_to_sol(self, amount_usdc: float, *, agent_id: str = "") -> Dict[str, Any]:
        """Swap USDC to SOL using Jupiter V6 API.

        This is the real on-chain swap for gas refill. Uses Jupiter Aggregator
        for optimal routing.

        FAIL-CLOSED: requires GAS_REFILL_ALLOW_REAL_SWAP=true in config.
        """
        if not getattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", False):
            raise SolanaAdapterError(
                "GAS_REFILL_ALLOW_REAL_SWAP=false — swap blocked by policy. "
                "Enable in .env to allow USDC→SOL conversion."
            )

        from finance.jupiter_swap import execute_jupiter_swap, JupiterSwapError
        from database import log_audit
        from security.mainnet_gate import assert_mainnet_ready
        from security.multisig import require_multisig

        pubkey = str(self.key_manager.get_public_key())
        
        # --- EXECUTION BOUNDARY ---
        assert_mainnet_ready()
        from finance.spend_valuation import value_usdc
        require_multisig("adapter_swap_usdc_to_sol", value_usdc(amount_usdc))
        # --------------------------

        try:
            txid = execute_jupiter_swap(amount_usdc, pubkey, self.key_manager)
            log_audit(
                "JUPITER_SWAP_EXECUTED",
                "INFO",
                f"Jupiter swap: {amount_usdc} USDC → SOL. TXID: {txid[:16]}...",
                details={"amount_usdc": amount_usdc, "txid": txid, "agent_id": agent_id},
            )
            return {"ok": True, "txid": txid, "amount_usdc": amount_usdc}
        except JupiterSwapError as e:
            log_audit(
                "JUPITER_SWAP_FAILED",
                "ERROR",
                f"Jupiter swap failed: {e}",
                details={"amount_usdc": amount_usdc, "error": str(e), "agent_id": agent_id},
            )
            raise

    def swap_sol_to_usdc(self, amount_sol: float, *, agent_id: str = "") -> Dict[str, Any]:
        """Swap SOL to USDC using Jupiter V6 API.

        Real on-chain swap for building a USDC position (enables trading,
        profit remittance, gas accounting). Uses Jupiter Aggregator.

        FAIL-CLOSED:
          - requires GAS_REFILL_ALLOW_REAL_SWAP=true in config
            (same explicit opt-in as USDC->SOL — real Jupiter path);
          - requires the mainnet readiness gate to be open;
          - keeps a minimum SOL reserve for gas (GAS_MIN_RESERVE_SOL);
          - every execution (ok or failed) is hash-chained via log_audit.
        """
        from finance.jupiter_swap import execute_jupiter_swap_sol_to_usdc, JupiterSwapError
        from database import log_audit
        from security.mainnet_gate import assert_mainnet_ready

        if not getattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", False):
            raise SolanaAdapterError(
                "GAS_REFILL_ALLOW_REAL_SWAP=false — swap blocked by policy. "
                "Enable in .env to allow SOL→USDC conversion."
            )

        if amount_sol <= 0:
            raise SolanaAdapterError("Amount must be greater than 0.")

        # Fail-closed: never swap on mainnet while the readiness gate is closed.
        assert_mainnet_ready()
        
        # --- MULTISIG EXECUTION BOUNDARY ---
        from security.multisig import require_multisig
        from finance.spend_valuation import value_sol
        # Spends SOL: exact amount, fresh strict quote, else ValuationError.
        require_multisig("adapter_swap_sol_to_usdc", value_sol(amount_sol))
        # -----------------------------------

        # Keep gas reserve: never drain SOL below GAS_MIN_RESERVE_SOL.
        min_reserve = float(getattr(config, "GAS_MIN_RESERVE_SOL", 0.01) or 0.01)
        try:
            current_sol = float(self.get_sol_balance() or 0.0)
        except Exception:
            current_sol = 0.0
        if current_sol - float(amount_sol) < min_reserve:
            raise SolanaAdapterError(
                f"Swap refused: would leave {current_sol - float(amount_sol):.6f} SOL "
                f"below gas reserve {min_reserve:.6f} SOL "
                f"(balance={current_sol:.6f}, requested={float(amount_sol):.6f})."
            )

        pubkey = str(self.key_manager.get_public_key())

        try:
            txid = execute_jupiter_swap_sol_to_usdc(float(amount_sol), pubkey, self.key_manager)
            log_audit(
                "JUPITER_SWAP_EXECUTED",
                "INFO",
                f"Jupiter swap: {amount_sol} SOL → USDC. TXID: {txid[:16]}...",
                details={"amount_sol": amount_sol, "txid": txid, "agent_id": agent_id},
            )
            return {"ok": True, "txid": txid, "amount_sol": amount_sol}
        except JupiterSwapError as e:
            log_audit(
                "JUPITER_SWAP_FAILED",
                "ERROR",
                f"Jupiter swap failed: {e}",
                details={"amount_sol": amount_sol, "error": str(e), "agent_id": agent_id},
            )
            raise

    def execute_lp_deposit(self, pool_address: str, amount_atomic: int, agent_id: str = "") -> Dict[str, Any]:
        """Execute a Meteora DLMM deposit via unsigned build + signer boundary.

        FAIL-CLOSED: raises RuntimeError when LP_FARMING_ENABLED is false
        (default). When explicitly enabled, delegates to `finance.lp_executor`
        so private key material never leaves the signer boundary.
        """
        if not getattr(config, "LP_FARMING_ENABLED", False):
            raise RuntimeError(
                "LP deposit disabled (fail-closed): LP_FARMING_ENABLED=false. "
                "Requires an unsigned-build + signer-based flow; "
                "see finance/solana_adapter.execute_lp_deposit."
            )
        from finance.lp_executor import execute_dlmm_deposit

        return execute_dlmm_deposit(self, pool_address, amount_atomic, agent_id=agent_id)

    def execute_arbitrage_route(
        self,
        opportunity: Dict[str, Any],
        *,
        agent_id: str = "",
        quote_fn: Any = None,
        swap_executor: Any = None,
        balance_probe: Any = None,
    ) -> Dict[str, Any]:
        """Execute a profitable triangular route found by the MEV scanner.

        This is the delegated signing-boundary executor the Phase 41 scanner
        contract requires. FAIL-CLOSED contract:

          * Real broadcast only: assert_network_allowed must pass
            (SIMULATION_MODE / ALLOW_ONCHAIN_BROADCAST gates).
          * NOTIONAL CAP: start_amount_atomic may never exceed
            ARBITRAGE_MAX_SOL_PER_TRADE.
          * EDGE RE-PROOF: leg 1 is only signed after the FULL route is
            re-quoted fresh and still nets > 0 after gas AND clears
            ARBITRAGE_MIN_PROFIT_BPS. If the edge vanished between scan and
            execution, abort with capital 100% untouched.
          * EXIT LEGS: once capital is committed (leg 1 broadcast), legs 2..N
            are stop-loss exits — they always execute back to the base mint,
            even at a small loss, to avoid a stranded token position.
          * MID-ROUTE FAILURE: abort immediately, report the exact stranded
            position via log_audit. Never re-enter on the same tick.
          * DAILY CAP: at most ARBITRAGE_MAX_TRADES_PER_DAY executions per
            UTC day (audit-trail count). -1 disables the check (tests only).

        Injection seams (quote_fn / swap_executor / balance_probe) exist for
        OFFLINE tests only; production callers omit them.

        Residual risk (documented, bounded): legs are sequential transactions,
        so a mid-route failure can strand capital — bounded by the notional
        cap (~$1 at 0.005 SOL). This is why the cap exists.
        """
        from finance.jupiter_swap import JupiterSwapError
        from database import log_audit

        LAMPORTS = 1_000_000_000

        def _refuse(status: str, message: str, **extra: Any) -> Dict[str, Any]:
            log_audit(
                f"ARBITRAGE_{status.upper()}",
                "WARN",
                message,
                details={"agent_id": agent_id, "status": status, **extra},
            )
            return {"ok": False, "status": status, "message": message, **extra}

        # --- Gate 1: broadcast policy -----------------------------------------
        if config.SIMULATION_MODE or not config.ALLOW_ONCHAIN_BROADCAST:
            return _refuse(
                "refused",
                "SIMULATION_MODE=true or ALLOW_ONCHAIN_BROADCAST=false — "
                "arbitrage execution blocked (no staging for swaps).",
            )
        try:
            assert_network_allowed(
                config.NETWORK,
                config.SIMULATION_MODE,
                config.ALLOW_ONCHAIN_BROADCAST,
                config.SOLANA_RPC_URL,
                finance_backend=self.kind.value,
            )
        except Exception as exc:
            return _refuse("refused", f"Broadcast policy blocks execution: {exc}")

        hops = list(opportunity.get("hops") or [])
        start_atomic = int(opportunity.get("start_amount_atomic") or 0)
        gas_atomic = int(opportunity.get("gas_atomic") or 0)
        if len(hops) < 2 or start_atomic <= 0:
            return _refuse("refused", f"Malformed opportunity: {len(hops)} hops, start={start_atomic}")

        # --- Gate 2: notional cap --------------------------------------------
        max_sol = float(getattr(config, "ARBITRAGE_MAX_SOL_PER_TRADE", 0.01) or 0.01)
        if start_atomic > int(round(max_sol * LAMPORTS)):
            return _refuse(
                "refused",
                f"Notional {start_atomic} lamports exceeds cap {max_sol} SOL.",
                notional_sol=start_atomic / LAMPORTS,
            )

        # --- Gate 3: daily trade cap (audit-trail based) ----------------------
        max_trades = int(getattr(config, "ARBITRAGE_MAX_TRADES_PER_DAY", 20))
        if max_trades >= 0:
            try:
                import time as _time

                from database import get_db

                day_start = _time.time() - (_time.time() % 86400)
                with get_db() as conn:
                    row = conn.execute(
                        "SELECT COUNT(*) FROM audit_logs "
                        "WHERE log_type = 'ARBITRAGE_EXECUTED' AND timestamp >= ?",
                        (day_start,),
                    ).fetchone()
                done_today = int(row[0]) if row else 0
                if done_today >= max_trades:
                    return _refuse(
                        "refused",
                        f"Daily arbitrage cap reached ({done_today}/{max_trades} trades today).",
                        trades_today=done_today,
                    )
            except Exception as exc:
                return _refuse("refused", f"Daily-cap check failed (fail-closed): {exc}")

        # --- Gate 4: gas reserve ----------------------------------------------
        try:
            probe = balance_probe or self.get_sol_balance
            current_sol = float(probe() or 0.0)
        except Exception as exc:
            return _refuse("refused", f"Balance probe failed: {exc}")
        min_reserve = float(getattr(config, "GAS_MIN_RESERVE_SOL", 0.01) or 0.01)
        if current_sol - (start_atomic / LAMPORTS) < min_reserve:
            return _refuse(
                "refused",
                f"Insufficient SOL: have {current_sol:.6f}, need notional + {min_reserve:.6f} reserve.",
                available_sol=current_sol,
            )

        # --- Gate 4.5: EXECUTION BOUNDARY -------------------------------------
        try:
            from security.mainnet_gate import assert_mainnet_ready
            from security.multisig import require_multisig
            assert_mainnet_ready()
            
            from finance.spend_valuation import value_lamports
            # The arbitrage leg spends start_atomic lamports: value exactly
            # those (fresh strict quote, else ValuationError => refused).
            require_multisig("arbitrage_auto", value_lamports(int(start_atomic)))
        except Exception as exc:
            return _refuse("refused", f"Execution boundary blocked: {exc}")

        # --- Gate 5: fresh edge re-proof (nothing signed yet) -------------------
        from finance.jupiter_swap import get_jupiter_quote, execute_jupiter_route_hop

        slippage_bps = int(getattr(config, "ARBITRAGE_SLIPPAGE_BPS", 50))
        min_profit_bps = float(getattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 15))
        min_profit_atomic = max(1, int(round(start_atomic * min_profit_bps / 10_000.0)))
        live_quote = quote_fn or (
            lambda src, dst, amt: get_jupiter_quote(src, dst, amt, slippage_bps=slippage_bps)
        )
        fresh_quotes = []
        amount = start_atomic
        try:
            for hop in hops:
                q = live_quote(hop["input_mint"], hop["output_mint"], int(hop["in_amount"]))
                out = int(q["outAmount"])
                if out <= 0:
                    raise JupiterSwapError(
                        f"Fresh quote {hop['input_mint'][:6]}->{hop['output_mint'][:6]} gave {out}"
                    )
                fresh_quotes.append(q)
                amount = out
        except Exception as exc:
            return _refuse("edge_gone", f"Fresh re-quote failed before signing (capital untouched): {exc}")
        fresh_net = amount - start_atomic - gas_atomic
        if fresh_net <= 0 or fresh_net < min_profit_atomic:
            return _refuse(
                "edge_gone",
                f"Edge vanished between scan and execution: fresh net {fresh_net} "
                f"lamports < floor {min_profit_atomic}. Capital untouched.",
                fresh_net_atomic=fresh_net,
            )

        # --- Execute legs (leg 0 = entry; legs 1+ = stop-loss exits) ------------
        if swap_executor is None:
            wallet = str(self.key_manager.get_public_key())
        else:
            wallet = "test-wallet"  # offline tests never touch the signer

        txids: list = []
        try:
            for i, (hop, q) in enumerate(zip(hops, fresh_quotes)):
                txid = (
                    swap_executor(q)
                    if swap_executor is not None
                    else execute_jupiter_route_hop(q, wallet, self.key_manager)
                )
                txids.append(str(txid))
                log_audit(
                    "ARBITRAGE_LEG_EXECUTED",
                    "INFO",
                    f"Leg {i + 1}/{len(hops)} {hop['input_mint'][:6]}->{hop['output_mint'][:6]} "
                    f"broadcast: {str(txid)[:16]}...",
                    details={
                        "agent_id": agent_id,
                        "leg_index": i,
                        "in_amount": int(hop["in_amount"]),
                        "out_amount_scanned": int(hop["out_amount"]),
                        "txid": str(txid),
                    },
                )
        except Exception as exc:
            stranded = hops[len(txids)] if len(txids) < len(hops) else None
            return _refuse(
                "route_aborted",
                f"Leg {len(txids) + 1} failed after {len(txids)} broadcast(s): {exc}",
                txids=txids,
                stranded_position=(
                    {"mint": stranded["output_mint"], "amount_atomic": stranded["out_amount"]}
                    if stranded
                    else None
                ),
                entry_txid=txids[0] if txids else None,
            )

        receipt = {
            "ok": True,
            "status": "executed",
            "txids": txids,
            "route_label": opportunity.get("route_label", ""),
            "estimated_final_sol": amount / LAMPORTS,
            "estimated_net_profit_sol": fresh_net / LAMPORTS,
        }
        log_audit(
            "ARBITRAGE_EXECUTED",
            "INFO",
            f"Arbitrage route executed: {receipt['route_label']} "
            f"(est. net +{receipt['estimated_net_profit_sol']:.9f} SOL).",
            details={"agent_id": agent_id, **receipt},
        )
        return receipt

    def credit_client_payment(self, amount: float, *, agent_id: str, note: str = "") -> Dict[str, Any]:
        raise NotImplementedError("On-chain reception requires a webhook (helius) for reconciliation. Blocked.")

    def make_mock_wallet_address(self, agent_id: str, seed_material: str = "") -> str:
        return self.key_manager.get_public_key()
