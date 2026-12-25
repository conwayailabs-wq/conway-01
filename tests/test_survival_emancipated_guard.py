"""Guard tests for survival emancipation invariant (Check F)."""
import json
from unittest.mock import patch

import agent_core.survival as surv
from api.routes_storefront_api import get_x402_survival


def _body(res):
    return json.loads(res.body) if hasattr(res, "body") else res


def test_survival_never_emancipated_when_balance_zero_or_non_onchain():
    cases = [
        {"tier": "NORMAL", "available_liquidity": 0.0, "liquidity_source": "onchain", "emancipated": True},
        {"tier": "NORMAL", "available_liquidity": -5.0, "liquidity_source": "onchain", "emancipated": True},
        {"tier": "NORMAL", "available_liquidity": 100.0, "liquidity_source": "mock_ledger", "emancipated": True},
        {"tier": "NORMAL", "available_liquidity": 100.0, "liquidity_source": "unavailable", "emancipated": True},
    ]
    for payload in cases:
        with patch.object(surv, "get_survival_state", return_value=payload):
            body = _body(get_x402_survival())
            assert body.get("emancipated") is False, f"emancipated leaked True for {payload}: {body}"


def test_survival_emancipated_true_only_when_positive_onchain_normal():
    payload = {"tier": "NORMAL", "available_liquidity": 25.5, "liquidity_source": "onchain", "emancipated": True}
    with patch.object(surv, "get_survival_state", return_value=payload):
        body = _body(get_x402_survival())
        assert body.get("emancipated") is True
        assert body.get("total_available_usd") == 25.5
        assert body.get("liquidity_source") == "onchain"

