"""
policy/models.py — Data structures and enums for Phase 4 Policy Engine.
"""
from enum import Enum
from typing import Optional
from pydantic import BaseModel

class AuthorizationStatus(str, Enum):
    AUTHORIZED = "AUTHORIZED"
    DENIED = "DENIED"
    HUMAN_APPROVAL_REQUIRED = "HUMAN_APPROVAL_REQUIRED"

class AuthErrorCode(str, Enum):
    NONE = "NONE"
    AGENT_DISABLED = "AGENT_DISABLED"
    PAYMENT_REQUIRED = "PAYMENT_REQUIRED"
    STALE_TREASURY_DATA = "STALE_TREASURY_DATA"
    LOW_MARGIN = "LOW_MARGIN"
    EXCEEDS_TASK_LIMIT = "EXCEEDS_TASK_LIMIT"
    EXCEEDS_DAILY_LIMIT = "EXCEEDS_DAILY_LIMIT"
    INSUFFICIENT_BUDGET = "INSUFFICIENT_BUDGET"
    DATABASE_ERROR = "DATABASE_ERROR"

class EconomicPolicy(BaseModel):
    policy_id: str
    autonomy_level: int
    min_margin_percent: float
    max_task_budget_base_units: int
    daily_spending_limit_base_units: int
    min_operating_reserve_base_units: int

class TreasuryAllocation(BaseModel):
    id: str
    total_balance_bu: int
    virtual_seed_bu: int = 0
    on_chain_reconciled_bu: int = 0
    unallocated_onchain_funds_bu: int = 0
    operating_reserve_bu: int
    profit_retained_bu: int
    operating_budget_bu: int
    committed_funds_bu: int
    updated_at: float

class AuthorizationResult(BaseModel):
    task_id: str
    status: AuthorizationStatus
    error_code: AuthErrorCode
    budget_locked_bu: int
    reason: Optional[str] = None
    auth_id: Optional[str] = None
