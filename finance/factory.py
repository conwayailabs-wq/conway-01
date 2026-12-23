"""Select finance backend. Default is always MockLedger — never auto-enable Solana money."""

from __future__ import annotations

import os
from typing import Optional

from finance.base import FinanceAdapter, FinanceBackendKind
from finance.mock_ledger import MockLedger
from finance.solana_adapter import SolanaAdapter

_adapter: Optional[FinanceAdapter] = None


def get_finance_adapter(force_reload: bool = False) -> FinanceAdapter:
    """
    FINANCE_BACKEND=mock_ledger (default) → MockLedger
    FINANCE_BACKEND=solana_adapter → SolanaAdapter (disabled ops; safe refusal)
    """
    global _adapter
    if _adapter is not None and not force_reload:
        return _adapter

    raw = (os.getenv("FINANCE_BACKEND") or "mock_ledger").strip().lower()
    if raw in {"solana", "solana_adapter", "solana-adapter"}:
        _adapter = SolanaAdapter()
    else:
        _adapter = MockLedger()
    return _adapter


def reset_finance_adapter_for_tests() -> None:
    global _adapter
    _adapter = None
