import math
from typing import Optional


def _is_valid_number(value: Optional[float]) -> bool:
    return (
        value is not None
        and not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def determine_economic_status(cost: Optional[float], revenue: Optional[float], is_cost_measured: bool = False) -> str:
    if cost is None and revenue is None:
        return "INSUFFICIENT_DATA"

    if revenue is None:
        if not _is_valid_number(cost) or cost < 0:
            return "UNKNOWN"
        return "ESTIMATED"

    if cost is None:
        # We have revenue but no cost, can't determine profitability
        if not _is_valid_number(revenue) or revenue < 0:
            return "UNKNOWN"
        return "INSUFFICIENT_DATA"

    if not _is_valid_number(cost) or not _is_valid_number(revenue):
        return "UNKNOWN"

    if cost < 0 or revenue < 0:
        return "UNKNOWN"

    if revenue > cost:
        return "PROFITABLE"
    elif revenue < cost:
        return "LOSS"
    else:
        return "BREAK_EVEN"
