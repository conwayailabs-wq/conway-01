"""Operator script - poll the social relay ONCE and store messages for audit (row 22).

Refuses unless SOCIAL_ENABLED, SOCIAL_RELAY_INTEROP_CONFIRMED and an explicit
SOCIAL_RELAY_URL are set (plus SOCIAL_MAINNET_ACK on Mainnet). Stored messages
never wake the agent or reach the LLM. Prints counts only, never content.

    python scripts/social_poll_once.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_core.social.relay import poll_once  # noqa: E402


def main() -> int:
    result = poll_once()
    result.pop("stored_ids", None)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
