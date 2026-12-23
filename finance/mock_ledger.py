"""MockLedger — fictitious USD/USDC accounting. Never touches Solana."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any, Dict

from finance.base import FinanceAdapter, FinanceBackendKind


class MockLedger(FinanceAdapter):
    kind = FinanceBackendKind.MOCK_LEDGER
    is_real_money = False

    def describe(self) -> Dict[str, Any]:
        return {
            "backend": self.kind.value,
            "is_real_money": False,
            "currency": "USDC-MOCK",
            "network": "off-chain-simulation",
            "warning": "Balances and transfers are fictitious. Do not mix with SolanaAdapter.",
        }

    def confirm_transfer(self, amount: float, recipient: str, *, agent_id: str = "") -> str:
        # Explicit mock signature prefix — never looks like a real Solana sig alone.
        return f"mock_ledger_sig_{uuid.uuid4().hex[:28]}"

    def credit_client_payment(self, amount: float, *, agent_id: str, note: str = "") -> Dict[str, Any]:
        amt = round(max(0.0, float(amount)), 4)
        return {
            "backend": self.kind.value,
            "is_real_money": False,
            "agent_id": agent_id,
            "amount": amt,
            "note": note or "Mock client payment credit",
            "entry_id": f"mock_pay_{uuid.uuid4().hex[:10]}",
        }

    def get_signature_status(self, signature: str) -> str:
        """Mock signature status for reconciliation.

        In a mock backend every recorded signature is treated as final. Real
        SolanaAdapter.get_signature_status does an RPC lookup; here we return
        CONFIRMED so reconciliation can complete without network access.
        """
        if not signature:
            return "PENDING"
        return "CONFIRMED"

    def make_mock_wallet_address(self, agent_id: str, seed_material: str = "") -> str:
        material = f"MOCK_LEDGER|{agent_id}|{seed_material or 'default'}".encode()
        digest = hashlib.blake2b(material, digest_size=16).hexdigest()
        # Prefix makes mock identity obvious; keeps length similar to prior demo addresses.
        return f"MockLedger_{agent_id}_{digest[:24]}"
