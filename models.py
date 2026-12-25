from pydantic import BaseModel, Field
from typing import Optional


class TaskCreateRequest(BaseModel):
    title: str = Field(
        ...,
        json_schema_extra={
            "example": "Generate a market report for the client (service $100)"
        },
    )
    client_fee_usd: Optional[float] = Field(
        default=None,
        description="Mock revenue charged to the client. If omitted, a heuristic is used (service/revenue/$).",
    )
    is_simulated: Optional[bool] = Field(
        default=False,
        description="Flag for demo/simulated missions so they do not pollute on-chain accounting.",
    )


class AgentStatusResponse(BaseModel):
    agent_name: str
    status: str
    energy: float
    sol_balance: float
    usdc_balance: float
    total_spent: float
    compute_spent: float = 0.0
    transfer_spent: float = 0.0
    gas_spent: float = 0.0
    total_revenue: float
    total_margin: float = 0.0
    bucket_operational: float = 0.0
    bucket_reserve: float = 0.0
    bucket_owner_profit: float = 0.0
    total_owner_withdrawn: float = 0.0
    public_key: str
    is_paused: bool
    is_killed: bool
    simulation_mode: bool
    daily_limit_usd: float
    hourly_limit_usd: float
    per_tx_limit_usd: float


class TransactionApprovalRequest(BaseModel):
    transaction_id: str


class WhitelistAddressRequest(BaseModel):
    address: str
    label: str


class OwnerWithdrawRequest(BaseModel):
    amount: float = Field(..., gt=0, json_schema_extra={"example": 50.0})


class SpawnChildRequest(BaseModel):
    parent_id: str = Field(..., min_length=1, description="Parent agent (e.g., conway-01).")
    name: str = Field(..., min_length=1, max_length=60)
    genesis_prompt: str = Field(..., min_length=1, max_length=4000)
    budget_multiplier: float = Field(1.0, gt=0.0, le=10.0)
    initial_usd: Optional[float] = Field(None, gt=0.0)
    enforce_business_gate: bool = Field(True, description="Requires the business gate (R2B): spawn only when the parent can afford the child.")


class FundChildRequest(BaseModel):
    amount: float = Field(..., gt=0.0)


class PruneChildRequest(BaseModel):
    reason: str = Field("", max_length=300)

class RemitChildRequest(BaseModel):
    amount: float = Field(..., gt=0.0, le=1000000.0)
    note: str = Field("", max_length=300)

class TopupCreditsRequest(BaseModel):
    amount_usd: float = Field(..., gt=0.0, le=1000000.0)
    agent_id: Optional[str] = Field(None, min_length=1)

class SpendCreditsRequest(BaseModel):
    amount_cents: float = Field(..., gt=0.0, le=1000000000.0)
    category: str = Field("inference", max_length=32)
    note: str = Field("", max_length=300)
    agent_id: Optional[str] = Field(None, min_length=1)


class MemecoinTrendingRequest(BaseModel):
    chain: str = Field("solana", max_length=20)
    limit: int = Field(20, ge=1, le=100)


class MemecoinAnalyzeRequest(BaseModel):
    mint: str = Field(..., min_length=32, max_length=44)


class MemecoinReportRequest(BaseModel):
    mint: str = Field(..., min_length=32, max_length=44)
    include_llm: bool = Field(True)


class TrendingRequest(BaseModel):
    chain: str = Field("solana", max_length=20)
    limit: int = Field(20, ge=1, le=100)


class PriceRequest(BaseModel):
    mint: str = Field(..., min_length=32, max_length=44)


class AnalyzeRequest(BaseModel):
    mint: str = Field(..., min_length=32, max_length=44)


class DetectRequest(BaseModel):
    minutes_old: int = Field(30, ge=1, le=1440)


class ReportRequest(BaseModel):
    mint: str = Field(..., min_length=32, max_length=44)

