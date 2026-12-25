"""Print the reconciled economics report (Block 7). Read-only, no network, no secrets.

  venv\\Scripts\\python.exe scripts\\economics_report.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__":
    from finance.economics_report import economics_report

    print(json.dumps(economics_report(), indent=1, default=str))
