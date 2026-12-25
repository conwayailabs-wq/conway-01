#!/usr/bin/env python3
"""Compare current gitleaks findings vs baseline to identify new leaks."""
import json
import pathlib

REPO = pathlib.Path(__file__).parent.parent
BASELINE = REPO / "reports" / "gitleaks-baseline.json"
CURRENT = REPO / "reports" / "gitleaks-current.json"

if not CURRENT.exists():
    print("ERROR: gitleaks-current.json not found — run gitleaks first")
    raise SystemExit(1)

old_entries = json.loads(BASELINE.read_text(encoding="utf-8"))
cur_entries = json.loads(CURRENT.read_text(encoding="utf-8"))

def _key(e):
    return (e.get("RuleID", ""), e.get("File", ""), e.get("StartLine", 0), e.get("Secret", "")[:40])

old_keys = {_key(e) for e in old_entries}
new_findings = [e for e in cur_entries if _key(e) not in old_keys]

print(f"Baseline: {len(old_entries)} | Current: {len(cur_entries)} | NEW (not in baseline): {len(new_findings)}")
for e in new_findings[:20]:
    match = (e.get("Match") or "")[:100]
    print(f"  {e.get('File')}:{e.get('StartLine')} [{e.get('RuleID')}]")
    print(f"    match: {match}")

