"""
payment_service/models.py — Pydantic models and state enumerations for
Solana-native USDC payment & reconciliation.

Security:
  - No signing, no broadcast, no private key access.
  - READ-ONLY blockchain observation model only.
"""

from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# State enumerations (canonical states as per spec)
# ---------------------------------------------------------------------------

class InvoiceStatus(str, Enum):
    """Canonical lifecycle states of an invoice."""
    DRAFT = "DRAFT"
    OPEN = "OPEN"
    PAID = "PAID"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class PaymentStatus(str, Enum):
    """Status of an individual payment attempt observed on-chain."""
    DETECTED = "DETECTED"       # Seen on-chain, not yet fully validated
    UNDERPAID = "UNDERPAID"     # Amount < expected_amount
    EXACT = "EXACT"             # Amount == expected_amount (within tolerance)
    OVERPAID = "OVERPAID"       # Amount > expected_amount (manual review)
    INVALID = "INVALID"         # Wrong mint, wrong recipient, failed tx, etc.
    LATE = "LATE"               # Arrived after invoice expiry


class ReconciliationStatus(str, Enum):
    """Result of the reconciliation process for an invoice."""
    PENDING = "PENDING"         # Not yet reconciled
    RECONCILED = "RECONCILED"   # Successfully matched — EXACT + finalized
    ERROR = "ERROR"             # Mismatch, underpaid, overpaid, late, etc.
    UNALLOCATED = "UNALLOCATED" # Valid on-chain transfer, no deterministic invoice match


class NetworkValidation(str, Enum):
    """Network-level validation result."""
    DEVNET = "solana-devnet"
    MAINNET_REJECTED = "mainnet-rejected"


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class CreateInvoiceRequest(BaseModel):
    """Body for POST /api/economy/invoice"""
    task_id: str = Field(..., description="Task this invoice relates to")
    customer_id: str = Field(..., description="Customer identifier")
    amount_usdc: float = Field(..., gt=0, description="Amount in USDC (human-readable, e.g. 10.5)")
    currency: str = Field(default="USDC", description="Currency (must be USDC)")
    description: Optional[str] = Field(default=None, description="Human-readable description")
    expires_in_seconds: Optional[int] = Field(
        default=3600,
        ge=60,
        le=86400 * 30,
        description="Seconds until invoice expires (60s–30d). Default 1h.",
    )
    idempotency_key: Optional[str] = Field(
        default=None, description="Client-supplied idempotency key"
    )


class PaymentInstructions(BaseModel):
    """Payment instructions returned with a new invoice."""
    payment_network: str = "solana-devnet"
    payment_asset: str = "USDC"
    payment_address: str = Field(..., description="Treasury USDC account to send payment to")
    expected_amount_usdc: float = Field(..., description="Amount due in USDC")
    expected_amount_base_units: int = Field(..., description="Amount due in USDC base units (6 decimals)")
    expected_mint: str = Field(..., description="USDC mint address on Devnet")
    expires_at: Optional[float] = Field(default=None, description="Unix timestamp when invoice expires")
    memo_hint: str = Field(..., description="Include this in memo for reconciliation hint")


class InvoiceResponse(BaseModel):
    """Full invoice record returned by GET /api/economy/invoice/{invoice_id}"""
    invoice_id: str
    task_id: Optional[str]
    customer_id: Optional[str]
    amount: Optional[float]
    currency: str
    status: str
    created_at: Optional[float]
    paid_at: Optional[float]
    idempotency_key: Optional[str]
    # Phase 3 Solana payment fields
    payment_network: Optional[str]
    payment_asset: Optional[str]
    payment_address: Optional[str]
    expected_amount_base_units: Optional[int]
    expected_mint: Optional[str]
    payment_status: Optional[str]
    payment_signature: Optional[str]
    confirmed_at: Optional[float]
    expires_at: Optional[float]
    reconciliation_status: Optional[str]
    payment_instructions: Optional[PaymentInstructions] = None


class CreateInvoiceResponse(BaseModel):
    """Response for POST /api/economy/invoice"""
    invoice_id: str
    status: str
    payment_instructions: PaymentInstructions
    already_existed: bool = False


class InvoicePaymentRecord(BaseModel):
    """One payment record from invoice_payments table."""
    payment_id: str
    invoice_id: str
    signature: str
    amount_base_units: int
    mint: str
    sender: Optional[str]
    recipient: Optional[str]
    slot: Optional[int]
    status: str
    detected_at: Optional[float]
    finalized_at: Optional[float]
    reconciliation_status: str
    error_code: Optional[str]
    error_message: Optional[str]


class InvoicePaymentsResponse(BaseModel):
    """Response for GET /api/economy/invoice/{invoice_id}/payments"""
    invoice_id: str
    payments: List[InvoicePaymentRecord]
    count: int


class ReconciliationResult(BaseModel):
    """Result of a reconciliation check."""
    invoice_id: str
    invoice_status: str
    reconciliation_status: str
    payment_status: Optional[str]
    payment_signature: Optional[str]
    amount_expected_base_units: Optional[int]
    amount_received_base_units: Optional[int]
    shortfall_base_units: Optional[int]
    excess_base_units: Optional[int]
    error_code: Optional[str]
    error_message: Optional[str]
    checked_at: float = Field(default_factory=time.time)
    network_validated: bool = False
    recipient_validated: bool = False
    mint_validated: bool = False
    amount_validated: bool = False
    finalized: bool = False


class ReconcileRequest(BaseModel):
    """Body for POST reconciliation (on-demand)."""
    signature: str = Field(..., description="Solana transaction signature to reconcile")


# ---------------------------------------------------------------------------
# Error codes (used in invoice_payments.error_code)
# ---------------------------------------------------------------------------

class PaymentErrorCode(str, Enum):
    WRONG_RECIPIENT = "WRONG_RECIPIENT"
    WRONG_ASSET = "WRONG_ASSET"
    WRONG_MINT = "WRONG_MINT"
    UNDERPAID = "UNDERPAID"
    UNDERPAYMENT = "UNDERPAYMENT"
    OVERPAID = "OVERPAID"
    NOT_FINALIZED = "NOT_FINALIZED"
    TX_NOT_FINALIZED = "TX_NOT_FINALIZED"
    NO_INVOICE_MEMO = "NO_INVOICE_MEMO"
    MEMO_MISMATCH = "MEMO_MISMATCH"
    TX_FAILED = "TX_FAILED"
    DUPLICATE_SIGNATURE = "DUPLICATE_SIGNATURE"
    INVOICE_ALREADY_PAID = "INVOICE_ALREADY_PAID"
    INVOICE_CANCELLED = "INVOICE_CANCELLED"
    INVOICE_EXPIRED = "INVOICE_EXPIRED"
    LATE_PAYMENT = "LATE_PAYMENT"
    RPC_FAILURE = "RPC_FAILURE"
    MAINNET_REJECTED = "MAINNET_REJECTED"
    MALFORMED_TX = "MALFORMED_TX"
    INVOICE_NOT_FOUND = "INVOICE_NOT_FOUND"
    INVALID_SIGNATURE_FORMAT = "INVALID_SIGNATURE_FORMAT"
    ACCOUNTING_LEDGER_UNAVAILABLE = "ACCOUNTING_LEDGER_UNAVAILABLE"
    INVOICE_AMOUNT_NOT_CONFIGURED = "INVOICE_AMOUNT_NOT_CONFIGURED"
