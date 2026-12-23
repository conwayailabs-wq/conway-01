"""Contracts that keep mock money and real Solana money from mixing."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, Dict


class FinanceBackendKind(str, Enum):
    MOCK_LEDGER = "mock_ledger"
    SOLANA_ADAPTER = "solana_adapter"


class FinanceAdapter(ABC):
    """All value movement goes through an adapter. Never mix mock credits with on-chain USDC."""

    kind: FinanceBackendKind
    is_real_money: bool

    @abstractmethod
    def describe(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def confirm_transfer(self, amount: float, recipient: str, *, agent_id: str = "") -> str:
        """Return a confirmation / signature id. Must never send Mainnet funds."""
        ...

    @abstractmethod
    def credit_client_payment(self, amount: float, *, agent_id: str, note: str = "") -> Dict[str, Any]:
        """Credit inbound client payment into the ledger for this backend."""
        ...

    @abstractmethod
    def make_mock_wallet_address(self, agent_id: str, seed_material: str = "") -> str:
        """Public address for an agent wallet on this backend."""
        ...
