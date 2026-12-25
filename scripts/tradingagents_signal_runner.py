"""Operator script - run TauricResearch/TradingAgents ONCE and write a signal JSON.

Runs in TradingAgents' OWN virtualenv, never in the agent's environment: it
imports neither this repo nor its DB, wallet or secrets, and its output is only
a JSON file for scripts/import_market_signal.py (which validates it).

NOT executed by Claude: written against TradingAgents v0.6.0 (commit 1394a3f)
from reading its source. Review the package and its dependencies before
installing it. Use a local Ollama model with tool calling (>= 8B, e.g.
qwen3:8b); llama3.2:3b is too small.

    # inside the TradingAgents venv
    TRADINGAGENTS_LLM_PROVIDER=ollama TRADINGAGENTS_QUICK_THINK_LLM=qwen3:8b \
    TRADINGAGENTS_DEEP_THINK_LLM=qwen3:8b \
        python scripts/tradingagents_signal_runner.py SOL-USD 2026-10-13 signal.json
    # then, in the agent's environment
    python scripts/import_market_signal.py signal.json
"""
import json
import sys
import time

SUMMARY_MAX_CHARS = 500


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3:
        print("usage: tradingagents_signal_runner.py <ASSET e.g. SOL-USD> <YYYY-MM-DD> <out.json>",
              file=sys.stderr)
        return 2
    asset, as_of, out_path = argv

    from tradingagents.default_config import DEFAULT_CONFIG  # pylint: disable=import-error
    from tradingagents.graph.trading_graph import TradingAgentsGraph  # pylint: disable=import-error

    started = time.monotonic()
    graph = TradingAgentsGraph(debug=False, config=DEFAULT_CONFIG.copy())
    final_state, rating = graph.propagate(asset, as_of, asset_type="crypto")
    decision = str((final_state or {}).get("final_trade_decision") or "")

    signal = {
        "asset": asset,
        "as_of": as_of,
        "rating": str(rating),  # Buy/Overweight/Hold/Underweight/Sell or REVIEW
        "summary": " ".join(decision.split())[:SUMMARY_MAX_CHARS],
        "source": "tradingagents",
        "model": str(DEFAULT_CONFIG.get("deep_think_llm") or "")[:80],
        "duration_s": round(time.monotonic() - started, 1),
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(signal, fh, indent=2)
    print(json.dumps({k: signal[k] for k in ("asset", "as_of", "rating", "duration_s")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
