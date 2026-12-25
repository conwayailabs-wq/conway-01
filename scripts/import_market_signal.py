"""Operator script - import ONE advisory market signal into market_signals.

Reads the JSON written by scripts/tradingagents_signal_runner.py (or by hand):

    {"asset": "SOL-USD", "as_of": "2026-10-13", "rating": "Hold",
     "summary": "...", "model": "qwen3:8b", "duration_s": 1834.2}

Every field is validated by agent_core.skills.market_signal_skills.record_market_signal;
a summary with prompt-injection markers is refused and nothing is stored.
The agent only READS signals (read_market_signal); nothing maps one to a trade.

    python scripts/import_market_signal.py path/to/signal.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_core.skills.market_signal_skills import MarketSignalError, record_market_signal  # noqa: E402

_FIELDS = ("asset", "as_of", "rating", "summary", "source", "model", "duration_s")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python scripts/import_market_signal.py <signal.json>", file=sys.stderr)
        return 2
    try:
        with open(argv[0], "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        print(f"cannot read signal file: {exc}", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print("signal file must hold one JSON object", file=sys.stderr)
        return 2
    try:
        result = record_market_signal(**{k: data[k] for k in _FIELDS if k in data})
    except (MarketSignalError, TypeError, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
