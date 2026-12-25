from typing import List, Optional
from pydantic import BaseModel, Field

class TaskStepPlan(BaseModel):
    description: str = Field(..., description="A detailed description of what this step accomplishes.")
    tool_name: str = Field(..., description="The exact name of the tool to use (e.g. WebScraperTool, DataAnalysisTool, CodeExecutorTool, SolanaUSDCTransferTool).")
    estimated_cost: float = Field(..., description="Estimated cost for this tool in USD. e.g. 0.01")

class TaskPlan(BaseModel):
    steps: List[TaskStepPlan] = Field(..., description="The sequence of steps to accomplish the goal.")
    client_fee_usd: float = Field(0.0, description="The revenue or fee the client pays for this task, extracted from prompt (default 0.0).")
    transfer_amount_usd: float = Field(0.0, description="If this task involves sending USDC, the exact amount to transfer (default 0.0).")

class LLMResponse(BaseModel):
    content: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    latency: float
    calculated_cost_usd: float
