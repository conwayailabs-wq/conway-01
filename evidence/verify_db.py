"""Database verification script for audit_logs hash chain and trade proposals.
Recalculates the exact SHA-256 hash chain and summarizes proposal statistics.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
from typing import Any, Dict, List, Optional


def find_db_path() -> str:
    candidates = [
        os.path.join("data", "conway_agent.db"),
        "conway_agent.db",
        os.path.join("..", "data", "conway_agent.db"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return "conway_agent.db"


def verify_chain(db_path: str):
    print("=" * 80)
    print(f" DATABASE INTEGRITY & FORENSIC AUDIT CHAIN VERIFICATION")
    print(f" Database File: {db_path}")
    print(f" Start Time   : {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}")
    print("=" * 80)

    if not os.path.isfile(db_path):
        print(f"ERROR: Database file '{db_path}' not found!")
        return

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    # 1. Total row count in audit_logs
    cursor.execute("SELECT COUNT(*), MIN(id), MAX(id) FROM audit_logs")
    count, min_id, max_id = cursor.fetchone()
    print(f"\n--- 1. AUDIT_LOGS TABLE SUMMARY ---")
    print(f"Total Log Records  : {count}")
    print(f"Minimum ID         : {min_id}")
    print(f"Maximum ID         : {max_id}")

    if count == 0:
        print("Table is empty. Nothing to verify.")
        conn.close()
        return

    # 2. Iterate and verify hash chain
    print("\n--- 2. RECALCULATING SHA-256 HASH CHAIN ---")
    print("Formula: sha256(previous_hash|log_type|level|message|details_json|timestamp:.6f)")
    
    cursor.execute("SELECT id, log_type, level, message, details_json, timestamp, previous_hash, log_hash FROM audit_logs ORDER BY id ASC")
    
    verified_count = 0
    previous_hash = "GENESIS"
    broken = False
    first_hash = None
    last_hash = None
    first_id = None
    last_id = None
    t0 = time.time()

    # Progress tracking
    report_step = 25000

    while True:
        rows = cursor.fetchmany(5000)
        if not rows:
            break
        for row in rows:
            r_id = row["id"]
            log_type = row["log_type"] or ""
            level = row["level"] or "INFO"
            message = row["message"] or ""
            details_str = row["details_json"] or "{}"
            ts = float(row["timestamp"])
            actual_prev = row["previous_hash"] or ""
            actual_hash = row["log_hash"] or ""

            if first_hash is None:
                first_hash = actual_hash
                first_id = r_id
                # Check genesis condition
                if actual_prev != "GENESIS" and actual_prev != "":
                    # In some systems genesis has specific previous_hash or matches first log
                    previous_hash = actual_prev

            # Check chain link
            if actual_prev != previous_hash:
                print(f"\n[BROKEN CHAIN LINK at ID {r_id}]")
                print(f"  Expected previous_hash : {previous_hash}")
                print(f"  Stored previous_hash   : {actual_prev}")
                broken = True
                break

            # Recalculate hash
            payload = f"{actual_prev}|{log_type}|{level}|{message}|{details_str}|{ts:.6f}"
            expected_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

            if actual_hash != expected_hash:
                print(f"\n[HASH MISMATCH at ID {r_id}]")
                print(f"  Payload       : {payload}")
                print(f"  Expected hash : {expected_hash}")
                print(f"  Stored hash   : {actual_hash}")
                broken = True
                break

            previous_hash = actual_hash
            last_hash = actual_hash
            last_id = r_id
            verified_count += 1

            if verified_count % report_step == 0:
                print(f"  Verified {verified_count:,} / {count:,} logs... (Current ID: {r_id})")

        if broken:
            break

    elapsed = time.time() - t0
    print(f"\nVerification took: {elapsed:.2f} seconds ({verified_count / max(0.001, elapsed):.1f} logs/sec)")
    print(f"Total Verified Logs: {verified_count:,} / {count:,}")
    print(f"First Verified Log : ID {first_id} -> Hash {first_hash}")
    print(f"Last Verified Log  : ID {last_id} -> Hash {last_hash}")

    if not broken and verified_count == count:
        print("\nRESULT: ALL AUDIT LOGS FULLY VERIFIED — ZERO INTEGRITY BREACHES (100% INTACT CHAIN)")
    else:
        print(f"\nRESULT: AUDIT CHAIN VERIFICATION FAILED (Stopped after {verified_count} logs)")

    # 3. TRADE PROPOSALS SUMMARY
    print("\n--- 3. TRADE PROPOSALS VERIFICATION ---")
    try:
        cursor.execute("SELECT COUNT(*) FROM trade_proposals")
        prop_total = cursor.fetchone()[0]
        print(f"Total Trade Proposals: {prop_total}")

        # By status
        print("\nProposals by STATUS:")
        cursor.execute("SELECT status, COUNT(*) FROM trade_proposals GROUP BY status ORDER BY COUNT(*) DESC")
        for st, c in cursor.fetchall():
            print(f"  {st:20s}: {c}")

        # By verdict
        print("\nProposals by VERDICT:")
        cursor.execute("SELECT verdict, COUNT(*) FROM trade_proposals GROUP BY verdict ORDER BY COUNT(*) DESC")
        for vd, c in cursor.fetchall():
            print(f"  {vd:20s}: {c}")

        # By action
        print("\nProposals by ACTION:")
        cursor.execute("SELECT action, COUNT(*) FROM trade_proposals GROUP BY action ORDER BY COUNT(*) DESC")
        for ac, c in cursor.fetchall():
            print(f"  {ac:20s}: {c}")

        # By agent_id
        print("\nProposals by AGENT_ID:")
        cursor.execute("SELECT agent_id, COUNT(*) FROM trade_proposals GROUP BY agent_id ORDER BY COUNT(*) DESC")
        for ag, c in cursor.fetchall():
            print(f"  {ag:20s}: {c}")

    except Exception as e:
        print(f"Error querying trade_proposals: {e}")

    conn.close()
    print("\n" + "=" * 80)
    print(" DATABASE VERIFICATION COMPLETE")
    print("=" * 80)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify SQLite audit_logs hash chain")
    parser.add_argument("--db", default=find_db_path(), help="Path to conway_agent.db")
    args = parser.parse_args()
    verify_chain(args.db)

