"""Temporary debug: run auto-executor against 3 staged txs and print reasons."""
import sys
sys.path.insert(0, ".")

import os
os.environ.setdefault("LLM_PROVIDER", "mock")

from agent_core.auto_executor import run_autonomous_execution
from config import config

# Reuse the test helpers
sys.path.insert(0, "tests")
import importlib
mod = importlib.import_module("test_auto_executor")

mod._stage_usdc(0.10)
mod._stage_usdc(0.10)
mod._stage_usdc(0.10)

from unittest.mock import patch
with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", True), \
     patch.object(config, "AUTONOMOUS_QUARANTINE_USDC", 1.0):
    summary = run_autonomous_execution(mod.DEFAULT_AGENT_ID)

print("SUMMARY:", summary)
