"""
Prometheus metrics registry and utilities.
"""
try:
    from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, REGISTRY, generate_latest  # pylint: disable=import-error
except ImportError:
    class _DummyMetric:
        def __init__(self, *args, **kwargs):
            pass
        def labels(self, *args, **kwargs):
            return self
        def inc(self, *args, **kwargs):
            pass
        def set(self, *args, **kwargs):
            pass
        def observe(self, *args, **kwargs):
            pass

    Counter = Gauge = Histogram = _DummyMetric
    REGISTRY = None
    CONTENT_TYPE_LATEST = "text/plain; version=0.0.4; charset=utf-8"

    def generate_latest(_registry=None):  # type: ignore[misc]
        return b""


# Metrics
TX_COUNT = Counter('conway_tx_total', 'Total transactions executed', ['status', 'type', 'network'])
SPEND_CAP_REJECTIONS = Counter('conway_spend_cap_rejections_total', 'Total transactions rejected by spend caps')
LLM_LATENCY = Histogram('conway_llm_latency_seconds', 'Latency of LLM inference calls')
WALLET_BALANCE = Gauge('conway_wallet_balance', 'Current wallet balance', ['asset'])
DB_LOCK_ERRORS = Counter('conway_db_lock_errors_total', 'Total database lock errors encountered')
X402_QUOTES_ISSUED = Counter('conway_x402_quotes_402_total', 'Total x402 402 payment challenges issued', ['kind'])
X402_ORDERS_PAID = Counter('conway_x402_orders_paid_total', 'Total x402 paid orders created', ['rail'])

_X402_FUNNEL = {
    "quotes_402_issued": 0,
    "orders_paid": 0,
    "by_kind": {},
    "by_rail": {},
}

def record_tx(status: str, tx_type: str, network: str):
    TX_COUNT.labels(status=status, type=tx_type, network=network).inc()

def record_spend_cap_rejection():
    SPEND_CAP_REJECTIONS.inc()
    
def record_llm_latency(duration_seconds: float):
    LLM_LATENCY.observe(duration_seconds)
    
def update_wallet_balance(asset: str, balance: float):
    WALLET_BALANCE.labels(asset=asset).set(balance)


def record_db_lock_error():
    DB_LOCK_ERRORS.inc()


def record_x402_quote(kind: str = "analysis") -> None:
    norm = str(kind or "analysis").strip() or "analysis"
    X402_QUOTES_ISSUED.labels(kind=norm).inc()
    _X402_FUNNEL["quotes_402_issued"] += 1
    _X402_FUNNEL["by_kind"][norm] = _X402_FUNNEL["by_kind"].get(norm, 0) + 1


def record_x402_order_paid(rail: str = "solana") -> None:
    norm = str(rail or "solana").strip() or "solana"
    X402_ORDERS_PAID.labels(rail=norm).inc()
    _X402_FUNNEL["orders_paid"] += 1
    _X402_FUNNEL["by_rail"][norm] = _X402_FUNNEL["by_rail"].get(norm, 0) + 1


def get_x402_funnel_metrics() -> dict:
    return {
        "quotes_402_issued": _X402_FUNNEL["quotes_402_issued"],
        "orders_paid": _X402_FUNNEL["orders_paid"],
        "by_kind": dict(_X402_FUNNEL["by_kind"]),
        "by_rail": dict(_X402_FUNNEL["by_rail"]),
    }


def export_prometheus_metrics() -> tuple[bytes, str]:
    """Refresh live wallet balance gauges (fail-open) and render Prometheus exposition bytes."""
    try:
        from database import get_agent_state

        state = get_agent_state() or {}
        if "sol_balance" in state and state["sol_balance"] is not None:
            update_wallet_balance("SOL", float(state["sol_balance"]))
        if "usdc_balance" in state and state["usdc_balance"] is not None:
            update_wallet_balance("USDC", float(state["usdc_balance"]))
    except Exception:
        pass

    if REGISTRY is not None:
        return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
    return b"# HELP conway_metrics_fallback Prometheus client unavailable\n", CONTENT_TYPE_LATEST
