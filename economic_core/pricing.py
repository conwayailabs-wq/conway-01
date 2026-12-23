import math
from typing import Dict, Any, Optional
from config import config

class PricingEngine:
    """
    Isolado Pricing Engine. 
    Rule: price = cost * MARGIN_MULTIPLIER.
    """
    
    @classmethod
    def calculate_price(cls, task_id: str, estimated_cost: Optional[float], customer_plan: Optional[str] = None) -> Dict[str, Any]:
        multiplier = config.MARGIN_MULTIPLIER
        
        if multiplier is None or isinstance(multiplier, bool):
            return cls._invalid_result("Invalid MARGIN_MULTIPLIER configured")
        try:
            mult_val = float(multiplier)
        except (TypeError, ValueError):
            return cls._invalid_result("Invalid MARGIN_MULTIPLIER configured")
        if not math.isfinite(mult_val) or mult_val < 0:
            return cls._invalid_result("Invalid MARGIN_MULTIPLIER configured")

        if estimated_cost is None or isinstance(estimated_cost, bool):
            return cls._invalid_result("estimated_cost is invalid")
        try:
            cost_val = float(estimated_cost)
        except (TypeError, ValueError):
            return cls._invalid_result("estimated_cost is invalid")
        if not math.isfinite(cost_val) or cost_val < 0:
            return cls._invalid_result("estimated_cost must be finite and non-negative")

        if cost_val == 0:
            return {
                "price": 0.0,
                "estimated_cost": 0.0,
                "gross_margin": 0.0,
                "margin_percentage": 0.0,
                "pricing_reason": "Zero cost yields zero price"
            }

        price = cost_val * mult_val
        gross_margin = price - cost_val
        margin_percentage = (gross_margin / price) * 100 if price > 0 else 0.0

        return {
            "price": round(price, 6),
            "estimated_cost": round(cost_val, 6),
            "gross_margin": round(gross_margin, 6),
            "margin_percentage": round(margin_percentage, 2),
            "pricing_reason": f"Standard multiplier {mult_val}x applied"
        }

    @staticmethod
    def _invalid_result(reason: str) -> Dict[str, Any]:
        return {
            "price": None,
            "estimated_cost": None,
            "gross_margin": None,
            "margin_percentage": None,
            "pricing_reason": f"Invalid pricing: {reason}"
        }
