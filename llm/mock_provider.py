import json
import time
from typing import Optional, Type
from .provider import BaseLLMProvider
from .models import LLMResponse
from .pricing import calculate_cost

class MockProvider(BaseLLMProvider):
    """Deterministic offline provider for tests and local development."""
    
    def __init__(self, model_name: str = "mock-model-1"):
        self.model_name = model_name

    def generate_completion(
        self, 
        system_prompt: str, 
        user_prompt: str, 
        response_format: Optional[Type] = None
    ) -> LLMResponse:
        
        # Check for Research task
        if "ReadonlyResearchTool" in system_prompt:
            plan = {
                "steps": [
                    {
                        "description": "Research data from https://jsonplaceholder.typicode.com/posts/1",
                        "tool_name": "ReadonlyResearchTool",
                        "estimated_cost": 0.05
                    }
                ]
            }
        else:
            # Hardcode a deterministic response plan
            plan = {
                "steps": [
                    {
                        "description": f"Collect context data for: '{user_prompt}'",
                        "tool_name": "WebScraperTool",
                        "estimated_cost": 0.01
                    },
                    {
                        "description": "Analyze computational viability and efficiency on Solana Devnet",
                        "tool_name": "DataAnalysisTool",
                        "estimated_cost": 0.02
                    }
                ]
            }
        
        
        # Optionally add transfer tool if requested (mimicking old logic)
        import re
        transfer_amount_usd = 0.0
        client_fee_usd = 0.0
        m_amount = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:USDC|USD)\b", user_prompt, flags=re.IGNORECASE)
        if m_amount:
            try:
                transfer_amount_usd = float(m_amount.group(1).replace(",", "."))
            except ValueError:
                pass

        lower_prompt = user_prompt.lower()
        if "ReadonlyResearchTool" not in system_prompt:
            if "transf" in lower_prompt or "paga" in lower_prompt or "envia" in lower_prompt or "send" in lower_prompt or "transfer" in lower_prompt or "pay" in lower_prompt:
                amt = transfer_amount_usd if transfer_amount_usd > 0 else 1.0
                plan["steps"].append({
                    "description": f"Generate a {amt} USDC transfer order via Solana Devnet (Awaiting Human Approval)",
                    "tool_name": "SolanaUSDCTransferTool",
                    "estimated_cost": amt + 0.005
                })

            plan["steps"].append({
                "description": "Validate security and audit execution traces",
                "tool_name": "CodeExecutorTool",
                "estimated_cost": 0.03
            })
            
        plan["client_fee_usd"] = client_fee_usd
        plan["transfer_amount_usd"] = transfer_amount_usd

        content_str = json.dumps(plan)
        
        input_tokens = 150
        output_tokens = 250
        
        cost = calculate_cost(self.model_name, input_tokens, output_tokens)
        
        return LLMResponse(
            content=content_str,
            provider="mock",
            model=self.model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
            latency=0.01,
            calculated_cost_usd=cost
        )
