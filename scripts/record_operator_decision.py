"""Operator decisions for the reconciliation (Block 4) — run by the OPERATOR.

  # attribute one UNKNOWN_ORIGIN on-chain operation
  python scripts/record_operator_decision.py --signature SIG --decision AGENT|EXTERNAL|UNKNOWN --note "why"

  # accept an accounting BASELINE (opening balance) at the latest reconciliation
  python scripts/record_operator_decision.py --baseline --note "why"

  python scripts/record_operator_decision.py --show

Append-only: decisions are rows in accounting_corrections (record_table
'operator_decision' / 'reconciliation_baseline'); nothing historical is edited.

BASELINE semantics: everything BEFORE the baseline stays recorded exactly as
reconciled (UNKNOWN P&L remains UNKNOWN — never zero, never profit) but stops
blocking new operations. AFTER the baseline, profit must be proven from zero:
only post-baseline confirmed revenue and proven realized P&L, net of
post-baseline fees, can ever become distributable. A baseline is refused unless
the latest reconciliation explains the on-chain balance exactly.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "conway_agent.db"
_SCHEMA = ("CREATE TABLE IF NOT EXISTS accounting_corrections (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,"
           " record_table TEXT NOT NULL, record_id TEXT NOT NULL, original_classification TEXT NOT NULL,"
           " corrected_classification TEXT NOT NULL, reason TEXT NOT NULL, evidence TEXT NOT NULL, created_at REAL NOT NULL,"
           " UNIQUE(record_table, record_id, corrected_classification))")
DECISIONS = {"AGENT": "OPERATOR_AGENT", "EXTERNAL": "OPERATOR_EXTERNAL", "UNKNOWN": "OPERATOR_UNKNOWN"}


def record_decision(db: Path, signature: str, decision: str, note: str) -> None:
    if decision not in DECISIONS:
        raise SystemExit(f"decision must be one of {sorted(DECISIONS)}")
    if not note.strip():
        raise SystemExit("--note is required (who decided and why)")
    c = sqlite3.connect(db)
    try:
        c.execute(_SCHEMA)
        known = c.execute("SELECT 1 FROM accounting_corrections WHERE record_id = ? AND corrected_classification = 'UNKNOWN_ORIGIN'",
                          (signature,)).fetchone()
        if not known:
            raise SystemExit("signature is not an UNKNOWN_ORIGIN operation of the reconciliation")
        c.execute("INSERT INTO accounting_corrections (run_id, record_table, record_id, original_classification,"
                  " corrected_classification, reason, evidence, created_at) VALUES ('operator', 'operator_decision', ?,"
                  " 'UNKNOWN_ORIGIN', ?, ?, 'operator decision', ?)", (signature, DECISIONS[decision], note, time.time()))
        c.commit()
    finally:
        c.close()


def record_baseline(db: Path, note: str) -> float:
    if not note.strip():
        raise SystemExit("--note is required")
    c = sqlite3.connect(db)
    try:
        c.execute(_SCHEMA)
        row = c.execute("SELECT summary_json FROM onchain_reconciliation_runs ORDER BY created_at DESC LIMIT 1").fetchone()
        if not row:
            raise SystemExit("no reconciliation run: run scripts/reconcile_onchain.py --apply first")
        bal = json.loads(row[0]).get("balance") or {}
        if bal.get("history_vs_now_sol") != "BALANCE_MATCH" or bal.get("history_vs_now_usdc") != "BALANCE_MATCH":
            raise SystemExit("refused: the latest reconciliation does not explain the on-chain balance")
        ts = time.time()
        c.execute("INSERT INTO accounting_corrections (run_id, record_table, record_id, original_classification,"
                  " corrected_classification, reason, evidence, created_at) VALUES ('operator', 'reconciliation_baseline', ?,"
                  " 'PRE_BASELINE_HISTORY', 'BASELINE_ACCEPTED', ?, ?, ?)",
                  (f"baseline_{int(ts)}", note, json.dumps({"baseline_ts": ts, "sol_raw": bal.get("onchain_now_lamports"),
                                                            "usdc_raw": bal.get("onchain_now_usdc_raw")}), ts))
        c.commit()
        return ts
    finally:
        c.close()


def load_decisions(conn) -> dict:
    """{signature: 'OPERATOR_AGENT'|'OPERATOR_EXTERNAL'|'OPERATOR_UNKNOWN'} (latest wins) + baseline_ts."""
    out, baseline = {}, None
    try:
        for rid, cls, tbl, ev in conn.execute("SELECT record_id, corrected_classification, record_table, evidence "
                                              "FROM accounting_corrections WHERE record_table IN ('operator_decision',"
                                              " 'reconciliation_baseline') ORDER BY created_at"):
            if tbl == "operator_decision":
                out[rid] = cls
            else:
                baseline = float(json.loads(ev).get("baseline_ts"))
    except sqlite3.Error:
        pass
    return {"decisions": out, "baseline_ts": baseline}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--signature")
    ap.add_argument("--decision", choices=sorted(DECISIONS))
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--note", default="")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args(argv)
    db = Path(a.db)
    if a.show:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        print(json.dumps(load_decisions(c), indent=1))
        return 0
    if a.baseline:
        print("baseline accepted at", record_baseline(db, a.note))
        return 0
    if not (a.signature and a.decision):
        ap.error("--signature and --decision are required (or --baseline / --show)")
    record_decision(db, a.signature, a.decision, a.note)
    print(f"recorded {a.decision} for {a.signature[:16]}… — re-run scripts/reconcile_onchain.py --apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
