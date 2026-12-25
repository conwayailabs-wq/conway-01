#!/usr/bin/env python3
"""
scripts/phase12c_load_harness.py

Phase 12C Synthetic Load Test Harness — Strategy D (HYBRID SAFE).
Hardened for Phase 12C.3.

PURPOSE:
  - Stress-test the isolated SQLite database (NOT production conway_agent.db)
  - Simulate heavy read/write workloads (tasks, logs, dashboard queries)
  - Profile RSS memory, WAL growth, DB size, and latency percentiles
  - Prove zero financial side-effects on production ledger

ABSOLUTE CONSTRAINTS:
  - NEVER imports from security.kms
  - NEVER accesses private keys
  - NEVER calls sendTransaction / sendRawTransaction
  - NEVER creates a Keypair
  - NEVER writes to conway_agent.db (production DB)
  - NEVER fabricates invoice_payments or reconciliation
  - NEVER sends blockchain transactions
  - NEVER touches Mainnet
  - NEVER alters REALIZED_REVENUE directly
"""

import os
import sys
import time
import uuid
import sqlite3
import signal
import argparse
import psutil
import tracemalloc
import statistics
import tempfile
import pathlib
from collections import deque
from typing import List, Dict

# ─── SECURITY GATE: banned module check ────────────────────────────────────
_BANNED_MODULES = ["security.kms", "solders.keypair", "solana.keypair"]
for _mod in _BANNED_MODULES:
    if _mod in sys.modules:
        raise ImportError(f"[SECURITY] Banned module loaded: {_mod}. Aborting.")

PRODUCTION_DB = "conway_agent.db"
DEFAULT_SOAK_DB = "conway_agent_soak.db"


class LoadHarness:
    def __init__(self, db_path: str, duration: int, batch_size: int):
        self.db_path = db_path
        self.duration = duration
        self.batch_size = batch_size
        self.running = True

        self._validate_db_path()

        # Metrics - BOUNDED to prevent memory leak (Gate D)
        # Using deque with maxlen ensures memory stays constant (~240KB total)
        self.MAX_SAMPLES = 10000
        self.read_latencies = deque(maxlen=self.MAX_SAMPLES)
        self.write_latencies = deque(maxlen=self.MAX_SAMPLES)
        self.cpu_samples = deque(maxlen=self.MAX_SAMPLES)
        
        self.db_errors = 0
        self.busy_errors = 0
        self.cycles = 0
        self.last_cpu_time = 0.0

        # System
        self.process = psutil.Process(os.getpid())
        self.rss_start = 0.0
        self.rss_peak = 0.0

        # DB size tracking
        self.db_size_start = 0.0
        self.db_size_peak = 0.0
        self.wal_size_start = 0.0
        self.wal_size_peak = 0.0

    def _validate_db_path(self):
        try:
            abs_soak = pathlib.Path(self.db_path).resolve(strict=False)
            abs_prod = pathlib.Path(PRODUCTION_DB).resolve(strict=False)
            prod_dir = abs_prod.parent
            temp_dir = pathlib.Path(tempfile.gettempdir()).resolve()
            
            # Gate A rules
            if abs_soak == abs_prod or abs_soak.name == abs_prod.name:
                raise RuntimeError("ABORT: DB path matches production DB.")
                
            if abs_soak.is_relative_to(prod_dir):
                raise RuntimeError("ABORT: DB path is descendant of production directory.")
                
            if not abs_soak.is_relative_to(temp_dir):
                raise RuntimeError("ABORT: DB path escapes allowed temporary directory.")
                
            self.db_path = str(abs_soak)
        except Exception as e:
            print(f"[SECURITY] DB Containment Failed: {e}")
            sys.exit(1)

    # ── DB Utilities ──────────────────────────────────────────────────────────
    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _file_kb(self, path: str) -> float:
        return os.path.getsize(path) / 1024.0 if os.path.exists(path) else 0.0

    def _db_sizes(self) -> Dict[str, float]:
        return {
            "db":  self._file_kb(self.db_path),
            "wal": self._file_kb(self.db_path + "-wal"),
        }

    def _update_size_peaks(self):
        s = self._db_sizes()
        if s["db"]  > self.db_size_peak:  self.db_size_peak  = s["db"]
        if s["wal"] > self.wal_size_peak: self.wal_size_peak = s["wal"]

    # ── Setup ─────────────────────────────────────────────────────────────────
    def setup_database(self):
        """Create isolated test DB. Never touches production DB."""
        # Clean up any prior soak run
        for path in [self.db_path, self.db_path + "-wal", self.db_path + "-shm"]:
            if os.path.exists(path):
                os.remove(path)

        # Gate B: Do NOT copy production DB. Create schema from scratch.
        print(f"[SETUP] Creating synthetic schema in {self.db_path}")
        conn = self._conn()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                title TEXT,
                status TEXT DEFAULT 'PENDING',
                created_at REAL,
                completed_at REAL,
                client_fee_usd REAL DEFAULT 0.0,
                settled INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                log_type TEXT,
                level TEXT,
                message TEXT,
                timestamp REAL,
                hash TEXT
            );
            CREATE TABLE IF NOT EXISTS task_steps (
                id TEXT PRIMARY KEY,
                task_id TEXT,
                step_order INTEGER,
                tool TEXT,
                status TEXT DEFAULT 'PENDING',
                cost_usd REAL DEFAULT 0.0,
                llm_cost_usd REAL DEFAULT 0.0
            );
            CREATE TABLE IF NOT EXISTS invoice_payments (
                id TEXT PRIMARY KEY,
                reconciliation_status TEXT,
                amount_base_units INTEGER
            );
        """)
        conn.commit()
        conn.close()

        # Enable WAL on the soak DB
        conn = self._conn()
        conn.close()

    def check_integrity(self) -> str:
        try:
            conn = self._conn()
            result = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            conn.close()
            return str(result)
        except Exception as e:
            return f"FAIL:{e}"

    # ── Workloads ─────────────────────────────────────────────────────────────
    def run_read(self):
        """Simulate dashboard UI queries."""
        t0 = time.perf_counter()
        try:
            conn = self._conn()
            conn.execute("SELECT * FROM tasks ORDER BY created_at DESC LIMIT 50").fetchall()
            conn.execute("SELECT * FROM audit_logs ORDER BY timestamp DESC LIMIT 100").fetchall()
            conn.execute("SELECT COUNT(*) FROM tasks WHERE status='COMPLETED'").fetchone()
            conn.close()
            self.read_latencies.append((time.perf_counter() - t0) * 1000.0)
        except sqlite3.OperationalError as e:
            err = str(e).lower()
            if "locked" in err or "busy" in err:
                self.busy_errors += 1
            self.db_errors += 1
        except Exception:
            self.db_errors += 1

    def run_write(self):
        """Simulate task execution generating logs."""
        t0 = time.perf_counter()
        now = time.time()
        task_id = f"soak_{uuid.uuid4().hex[:12]}"
        try:
            conn = self._conn()
            conn.execute(
                "INSERT INTO tasks (id, title, status, created_at) VALUES (?, ?, ?, ?)",
                (task_id, f"[SOAK] Synthetic task {task_id}", "IN_PROGRESS", now)
            )
            conn.executemany(
                "INSERT INTO audit_logs (log_type, level, message, timestamp) VALUES (?,?,?,?)",
                [("SOAK_EVENT", "INFO", f"[SOAK] Synthetic log #{i} task={task_id}", now + i * 0.001)
                 for i in range(self.batch_size)]
            )
            conn.execute(
                "UPDATE tasks SET status='COMPLETED', completed_at=? WHERE id=?",
                (now + 0.05, task_id)
            )
            conn.commit()
            conn.close()
            self.write_latencies.append((time.perf_counter() - t0) * 1000.0)
        except sqlite3.OperationalError as e:
            err = str(e).lower()
            if "locked" in err or "busy" in err:
                self.busy_errors += 1
            self.db_errors += 1
        except Exception:
            self.db_errors += 1

    # ── Signal handling ───────────────────────────────────────────────────────
    def _handle_signal(self, signum, frame):
        print("\n[INFO] Signal received. Stopping cleanly...")
        self.running = False

    # ── Main loop ─────────────────────────────────────────────────────────────
    def execute(self):
        signal.signal(signal.SIGINT,  self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)

        self.setup_database()
        tracemalloc.start()

        self.rss_start = self.process.memory_info().rss / 1024.0 / 1024.0
        self.rss_peak  = self.rss_start
        sizes = self._db_sizes()
        self.db_size_start  = sizes["db"]
        self.wal_size_start = sizes["wal"]

        print(f"\n{'='*52}")
        print(f"  PHASE 12C LOAD HARNESS — HARDENED (GATE 12C.3)")
        print(f"{'='*52}")
        print(f"  DB          : {self.db_path} (CONTAINED)")
        print(f"  Duration    : {self.duration}s")
        print(f"  Batch size  : {self.batch_size} logs/write")
        print(f"{'='*52}\n")

        start = time.time()
        report_interval = max(5, self.duration // 10)
        last_report = start
        reads_total = 0
        writes_total = 0

        while self.running and (time.time() - start) < self.duration:
            for _ in range(4):
                self.run_read()
                reads_total += 1
            self.run_write()
            writes_total += 1
            self.cycles += 1

            rss = self.process.memory_info().rss / 1024.0 / 1024.0
            if rss > self.rss_peak:
                self.rss_peak = rss

            # Gate E: Sample CPU at most once per second
            now = time.time()
            if now - self.last_cpu_time >= 1.0:
                self.cpu_samples.append(psutil.cpu_percent())
                self.last_cpu_time = now

            self._update_size_peaks()

            if (now - last_report) >= report_interval:
                elapsed = now - start
                print(f"  [{elapsed:5.1f}s] cycles={self.cycles} "
                      f"rss={rss:.1f}MB "
                      f"db={self._db_sizes()['db']:.1f}KB "
                      f"errors={self.db_errors}")
                last_report = now

            time.sleep(0.005)

        # ── Final report ────────────────────────────────────────────────────
        rss_end = self.process.memory_info().rss / 1024.0 / 1024.0
        sizes_end = self._db_sizes()
        _, peak_alloc = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        def pct(lst, p):
            if not lst: return 0.0
            sorted_lst = sorted(list(lst))
            idx = max(0, int(len(sorted_lst) * p / 100) - 1)
            return round(sorted_lst[idx], 4)

        integrity = self.check_integrity()
        overall = "PASS" if self.db_errors == 0 and integrity == "ok" else "FAIL"

        print(f"\n{'='*52}")
        print(f"  PHASE 12C.3 RESULTS")
        print(f"{'='*52}")
        print(f"DATABASE_CONTAINMENT=PASS ({self.db_path})")
        print(f"SQLITE_INTEGRITY={integrity}")
        print(f"RSS_PEAK={self.rss_peak:.4f} MB")
        print(f"DB_SIZE_PEAK={self.db_size_peak:.4f} KB")
        print(f"WAL_SIZE_PEAK={self.wal_size_peak:.4f} KB")
        print(f"READ_P50={pct(self.read_latencies, 50)} ms")
        print(f"READ_P95={pct(self.read_latencies, 95)} ms")
        print(f"WRITE_P50={pct(self.write_latencies, 50)} ms")
        print(f"WRITE_P95={pct(self.write_latencies, 95)} ms")
        
        cpu_avg = round(statistics.mean(self.cpu_samples), 2) if self.cpu_samples else 0.0
        print(f"CPU_AVERAGE={cpu_avg}%")
        
        elapsed = time.time() - start
        print(f"LOAD_PROFILE=BATCH_BURST")
        print(f"CYCLES_PER_SEC={self.cycles / elapsed:.2f}")
        print(f"READS_PER_SEC={reads_total / elapsed:.2f}")
        print(f"WRITES_PER_SEC={writes_total / elapsed:.2f}")
        print(f"RECORDS_PER_SEC={(writes_total * (self.batch_size + 1)) / elapsed:.2f}")
        print(f"OVERALL_STATUS={overall}")
        print(f"{'='*52}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 12C Synthetic Load Test Harness.")
    parser.add_argument("--db-name", default=DEFAULT_SOAK_DB, help=f"Isolated soak DB filename in temp dir (default: {DEFAULT_SOAK_DB})")
    parser.add_argument("--duration", type=int, default=60, help="Test duration in seconds (default: 60)")
    parser.add_argument("--batch-size", type=int, default=20, help="Log batch size per write cycle (default: 20)")
    args = parser.parse_args()

    # Always put the DB in the system temp directory
    temp_db_path = str(pathlib.Path(tempfile.gettempdir()) / args.db_name)

    LoadHarness(
        db_path=temp_db_path,
        duration=args.duration,
        batch_size=args.batch_size,
    ).execute()
