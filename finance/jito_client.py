import asyncio
import logging
import math
import random
import urllib.parse
import httpx
import json
import base58
from typing import List

from solana.rpc.async_api import AsyncClient
from solders.transaction import VersionedTransaction
from solders.system_program import TransferParams, transfer
from solders.pubkey import Pubkey
from solders.message import Message

logger = logging.getLogger(__name__)


class JitoError(RuntimeError):
    """Base class for Jito bundle failures."""


class JitoRejectedError(JitoError):
    """The block engine PROVABLY did not accept the bundle (RPC error / 4xx).

    Only for this case is a fallback to a normal RPC broadcast safe.
    """


class JitoUncertainError(JitoError):
    """The bundle may or may not have been accepted (timeout / 5xx / transport).

    CALLERS MUST NOT RE-BROADCAST: the very same transaction could then be
    submitted twice (duplicate swap, duplicate spend).
    """


#: Tip bounds in lamports. Below Jito's dynamic minimum the bundle is dropped
#: (it never lands, and the swap silently does nothing); an oversized tip just
#: burns SOL for nothing.
MIN_TIP_LAMPORTS = 1_000
MAX_TIP_LAMPORTS = 1_000_000  # 0.001 SOL


def _signer_pubkey(signer) -> Pubkey:
    """Resolve the signer's pubkey across the signer implementations.

    security/kms.py exposes ``pubkey()``; security/remote_signer.py exposes
    ``get_public_key()``. Relying on only one of them made EVERY production
    bundle die with AttributeError and silently fall back to an unprotected
    broadcast (forensic 2026-09-19).
    """
    for attr in ("get_public_key", "pubkey"):
        fn = getattr(signer, attr, None)
        if callable(fn):
            try:
                return Pubkey.from_string(str(fn()))
            except Exception:  # noqa: BLE001 - try the next accessor
                continue
    raise JitoError(
        "signer exposes no usable pubkey accessor (get_public_key/pubkey)"
    )


class JitoClient:
    """Client for Jito Block Engine (MEV protection and Bundles)."""
    
    # Official Jito Tip Accounts on Mainnet.
    #
    # VERIFIED against the block engine itself (authoritative, read-only) on
    # 2026-09-19 via `getTipAccounts`:
    #     httpx.post("https://mainnet.block-engine.jito.wtf/api/v1/bundles",
    #                json={"jsonrpc": "2.0", "id": 1,
    #                      "method": "getTipAccounts", "params": []})
    # -> exactly these 8 addresses.
    #
    # Forensic 2026-09-19 (CRITICAL, lost real SOL): this list used to hold 6
    # FABRICATED look-alike addresses (e.g. the old
    # "96gYZGLnJYVFmbjzopPSU6QiCRK2Uhdg5hZENaKucp9k" -> the real account is
    # "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5", one character run
    # different) plus a non-existent entry. Jito only accepts a bundle whose tip
    # is paid to one of ITS accounts, so with the live .env's
    # USE_JITO_BUNDLES=true and 8 entries to choose from, 75% of swaps paid a
    # real, irrecoverable tip to a wallet that is NOT Jito's, got the bundle
    # REJECTED, and then fell back to a plain RPC broadcast: the tip SOL was
    # BURNED for nothing on every affected swap. The old test only asserted
    # ">= 4 valid pubkeys", which these bogus-but-parseable addresses satisfied.
    TIP_ACCOUNTS = [
        "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5",
        "HFqU5x63VTqvQss8hp11i4wVV8bD44PvwucfZ2bU7gRe",
        "Cw8CFyM9FkoMi7K7Crf6HNQqf4uEMzpKw6QNghXLvLkY",
        "ADaUMid9yfUytqMBgopwjb2DTLSokTSzL1zt6iGPaS49",
        "DfXygSm4jCyNCybVYYK6DwvWqjKee8pbDmJGcLWNDXjh",
        "ADuUkR4vqLUMWXxW9gh6D6L8pMSawimctcNZ5pGwDcEt",
        "3AVi9Tg9Uo68tJfuvoKvqKNWKkC5wPdSSdeBnizKZ6jT",
        "DttWaMuVvTiduZRnguLF7jNxTgiMBZ1hyAumKUiL2KRL",
    ]
    
    def __init__(self, engine_url: str = "https://mainnet.block-engine.jito.wtf"):
        raw = str(engine_url or "").strip().rstrip("/")
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower()
        is_loopback = host in ("127.0.0.1", "localhost", "::1")
        if parsed.username or parsed.password:
            raise JitoError("Jito engine_url must not contain credentials")
        if parsed.scheme != "https" and not (parsed.scheme == "http" and is_loopback):
            raise JitoError(f"Unsafe Jito engine_url (https required): {raw!r}")
        if not host:
            raise JitoError("Jito engine_url must include a host")
        self.engine_url = raw
        
    def get_random_tip_account(self) -> Pubkey:
        """Returns a random Jito tip account."""
        return Pubkey.from_string(random.choice(self.TIP_ACCOUNTS))

    async def send_bundle(self, transactions: List[bytes]) -> str:
        """
        Sends a bundle of serialized transactions to the Jito Block Engine.
        `transactions` should be a list of bytes (wire format).
        Returns the bundle ID.

        Failure contract (the caller's fallback decision depends on it):
          - JitoRejectedError  -> provably NOT accepted; a plain RPC broadcast
                                  is safe.
          - JitoUncertainError -> acceptance unknown; the caller must NOT
                                  re-broadcast the same transaction.
        """
        endpoint = f"{self.engine_url}/api/v1/bundles"
        
        # Convert bytes to base58 strings for the JSON payload
        b58_txs = [base58.b58encode(tx_bytes).decode("ascii") for tx_bytes in transactions]
        
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "sendBundle",
            "params": [
                b58_txs
            ]
        }
        
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
                resp = await client.post(endpoint, json=payload)
                if resp.status_code >= 500:
                    raise JitoUncertainError(
                        f"block engine HTTP {resp.status_code} — submission state unknown"
                    )
                resp.raise_for_status()
                data = resp.json()
                
                if "error" in data:
                    raise JitoRejectedError(f"Jito API error: {data['error']}")
                    
                bundle_id = data.get("result")
                if not bundle_id:
                    raise JitoUncertainError(
                        "block engine returned no bundle id — submission state unknown"
                    )
                logger.info(f"Jito bundle sent successfully! Bundle ID: {bundle_id}")
                return str(bundle_id)

        except JitoError:
            raise
        except httpx.HTTPStatusError as exc:
            # 4xx: the engine refused the payload -> it was never included.
            raise JitoRejectedError(f"bundle refused: {exc}") from exc
        except Exception as exc:
            # Transport / timeout / parse failure after the request left this
            # machine: we cannot know whether it was accepted.
            raise JitoUncertainError(
                f"bundle submission state unknown: {exc}"
            ) from exc

    async def inject_tip_and_send(self, 
                                  rpc_client: AsyncClient, 
                                  signer, 
                                  tx: VersionedTransaction, 
                                  tip_lamports: int = 10000) -> str:
        """
        Helper method to take an existing transaction, build a separate TIP transaction,
        and send both as a bundle. (Bundle structure: [TargetTx, TipTx]).
        NOTE: Requires the caller to have signed the TargetTx.
        Raises JitoRejectedError / JitoUncertainError (see send_bundle).
        """
        try:
            # 0. Bound the tip: too small = bundle dropped, too large = SOL burned.
            if isinstance(tip_lamports, bool) or (
                isinstance(tip_lamports, float) and not math.isfinite(tip_lamports)
            ):
                raise JitoError("tip_lamports must be a finite integer")
            tip_lamports = int(tip_lamports)
            if tip_lamports < MIN_TIP_LAMPORTS:
                raise JitoError(
                    f"tip {tip_lamports} lamports is below the {MIN_TIP_LAMPORTS} "
                    "minimum the block engine will consider"
                )
            if tip_lamports > MAX_TIP_LAMPORTS:
                raise JitoError(
                    f"tip {tip_lamports} lamports exceeds the {MAX_TIP_LAMPORTS} "
                    "safety ceiling"
                )

            # 1. Prepare Tip Transaction
            tip_account = self.get_random_tip_account()
            payer = _signer_pubkey(signer)
            
            # Fetch latest blockhash for tip tx
            recent_blockhash_resp = await rpc_client.get_latest_blockhash()
            recent_blockhash = recent_blockhash_resp.value.blockhash
            
            # Create transfer instruction for tip
            ix = transfer(
                TransferParams(
                    from_pubkey=payer,
                    to_pubkey=tip_account,
                    lamports=tip_lamports
                )
            )
            
            msg = Message.new_with_blockhash(
                [ix],
                payer,
                recent_blockhash
            )
            
            from solders.signature import Signature
            dummy_sigs = [Signature.default()] * msg.header.num_required_signatures
            unsigned_tip_tx = VersionedTransaction.populate(msg, dummy_sigs)
            
            # Sign using the abstract signer
            # Block 2: the tip is a real SOL transfer -> same signing boundary.
            from finance.signing import sign_for_operation

            tip_tx_bytes = sign_for_operation(signer, bytes(unsigned_tip_tx), operation_type="jito_tip")
            
            # Serialize target tx
            target_tx_bytes = bytes(tx)
            
            # 3. Send Bundle
            bundle_id = await self.send_bundle([target_tx_bytes, tip_tx_bytes])
            return bundle_id
            
        except JitoError:
            raise
        except Exception as e:
            # Could not even assemble/sign the bundle: nothing was submitted, so
            # this is a REJECTED (safe to fall back), not an UNKNOWN state.
            logger.error(f"Failed to inject Jito tip and send bundle: {e}")
            raise JitoRejectedError(f"bundle could not be built: {e}") from e
