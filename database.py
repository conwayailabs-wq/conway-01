import sqlite3
import json
import re
import time
import os
import uuid
import hashlib
from typing import Dict, Any, Iterable, List, Optional
from config import config

_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def assert_sql_identifier(name: str, allowed: Iterable[str]) -> str:
    """Validate that a dynamic SQL table/column name matches strict syntax and an explicit allowlist."""
    if not isinstance(name, str) or not _SQL_IDENT_RE.match(name) or name not in allowed:
        raise ValueError(f"Disallowed SQL identifier: {name!r}")
    return name

def _is_operational_db_path(path: str) -> bool:
    """Returns True when path resolves to the live operational database."""
    return "conway_agent.db" in path and "data" in path


def _is_test_env() -> bool:
    import sys
    return (
        "pytest" in sys.modules
        or os.getenv("PYTEST_CURRENT_TEST") is not None
        or os.getenv("TEST_ENV") == "true"
    )


def get_db_file() -> str:
    """Return the DB file path.

    Tests override via CONWAY_DB_PATH so pytest never wipes production data.
    NOTE: This function intentionally does NOT raise in test mode — tests may
    inspect the fallback path string without opening a connection (e.g.,
    test_config_db_path_honors_env). The connection-time guardrail lives in
    get_db().
    """
    path = os.getenv("CONWAY_DB_PATH")
    if not path:
        path = os.path.join(os.path.dirname(__file__), "data", "conway_agent.db")

    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return path


def get_sentinel_path() -> str:
    """Canonical on-chain launch sentinel — lives next to the DB so it survives with persisted state.

    Legacy root `.memecoin_launched_onchain` is still honoured for backward-compat
    (existing mainnet deployments already wrote it there).
    """
    try:
        db_dir = os.path.dirname(os.path.abspath(get_db_file()))
    except Exception:
        db_dir = os.path.join(os.path.dirname(__file__), "data")
    try:
        os.makedirs(db_dir, exist_ok=True)
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return os.path.join(db_dir, ".memecoin_launched_onchain")


def _legacy_sentinel_path() -> str:
    return os.path.join(os.path.dirname(__file__), ".memecoin_launched_onchain")


def is_launch_sentinel_present() -> bool:
    import os as _os

    try:
        if _os.path.exists(get_sentinel_path()):
            return True
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    try:
        return bool(_os.path.exists(_legacy_sentinel_path()))
    except Exception:
        return False


def write_launch_sentinel(mint: str) -> None:
    try:
        with open(get_sentinel_path(), "w", encoding="utf-8") as f:
            f.write(str(mint or ""))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


class _SelfClosingConnection(sqlite3.Connection):
    """sqlite3.Connection whose context manager ALSO closes the handle.

    The stock ``sqlite3.Connection.__exit__`` only commits/rolls back and
    leaks the file descriptor on every exit. With WAL and the web dashboard +
    autonomy loop + listener threads sharing the DB, those leaked handles
    accumulated until SQLite could not grab a write lock ("database is
    locked", hundreds of hits in server_err.log). Closing on exit fixes the
    classic leak without touching the ~570 ``with get_db() as conn:`` call
    sites.
    """

    def __exit__(self, exc_type, exc, tb):
        try:
            super().__exit__(exc_type, exc, tb)  # commit or rollback
        finally:
            try:
                self.close()
            except sqlite3.ProgrammingError:
                pass  # already closed by an explicit conn.close()


# Number of attempts to get the WAL mode swap in under contention.
_SQLITE_BUSY_RETRIES = 5



try:
    import psycopg2
    import psycopg2.extras
except ImportError:
    psycopg2 = None

class PostgresCursorWrapper:
    def __init__(self, pg_cursor):
        self._pg_cursor = pg_cursor
        
    def _convert_sql(self, sql):
        # Extremely basic convert for SQLite ? to Postgres %s
        return sql.replace('?', '%s')
        
    def execute(self, sql, parameters=None):
        sql = self._convert_sql(sql)
        if parameters:
            self._pg_cursor.execute(sql, parameters)
        else:
            self._pg_cursor.execute(sql)
        return self
        
    def fetchone(self):
        return self._pg_cursor.fetchone()
        
    def fetchall(self):
        return self._pg_cursor.fetchall()

    @property
    def rowcount(self):
        """Expose affected-row count so guarded state transitions work on PostgreSQL."""
        return self._pg_cursor.rowcount
        
    @property
    def lastrowid(self):
        # Best effort for lastrowid since psycopg2 does not have it natively the same way
        try:
            # If the insert had RETURNING id
            return self._pg_cursor.fetchone()[0]
        except:
            return 0

class PostgresConnectionWrapper:
    def __init__(self, conn):
        self._conn = conn
        
    def cursor(self):
        # Use DictCursor to emulate sqlite3.Row
        cur = self._conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        return PostgresCursorWrapper(cur)
        
    def execute(self, sql, parameters=None):
        cur = self.cursor()
        cur.execute(sql, parameters)
        return cur
        
    def commit(self):
        self._conn.commit()
        
    def rollback(self):
        self._conn.rollback()
        
    def close(self):
        self._conn.close()
        
    def __enter__(self):
        return self
        
    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        self.close()

def get_db():
    db_url = os.getenv('DATABASE_URL')
    if db_url and psycopg2:
        try:
            conn = psycopg2.connect(db_url)
            return PostgresConnectionWrapper(conn)
        except Exception as e:
            import logging; logging.getLogger('conway_db').error(f'Postgres connect failed, falling back to SQLite: {e}')

    path = get_db_file()

    # GUARDRAIL: connection-time check. Tests must set CONWAY_DB_PATH to a
    # temp DB; if they fall through to the operational DB path we abort hard.
    if _is_test_env() and _is_operational_db_path(path):
        raise RuntimeError(
            "SECURITY INCIDENT PREVENTED: Tests attempted to OPEN the "
            "operational database! Set CONWAY_DB_PATH to a temp file."
        )

    conn = sqlite3.connect(
        path,
        check_same_thread=False,
        timeout=30,
        factory=_SelfClosingConnection,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=-32000")
    # Switching a database into WAL mode needs a short exclusive write lock;
    # only attempt it when the DB is not already in WAL mode so concurrent
    # readers never contend on repeated PRAGMA journal_mode=WAL calls.
    try:
        cur_mode = (conn.execute("PRAGMA journal_mode").fetchone() or ("",))[0]
    except sqlite3.OperationalError:
        cur_mode = ""
    if str(cur_mode).lower() != "wal":
        for _attempt in range(_SQLITE_BUSY_RETRIES):
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                break
            except sqlite3.OperationalError:
                if _attempt == _SQLITE_BUSY_RETRIES - 1:
                    raise
                time.sleep(0.2)
    # Row 28: refuse a DB written by newer code on EVERY connection, not only
    # in init_db — API workers / autonomous_runner never call init_db but
    # still run ensure_*_schema migrations through get_db().
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
    ).fetchone():
        db_version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        if db_version is not None and int(db_version) > SCHEMA_VERSION:
            conn.close()
            raise RuntimeError(
                f"Database schema version {db_version} is newer than this code "
                f"({SCHEMA_VERSION}); refusing to start. Run the current checkout."
            )
    return conn

# Row 28 (2026-10): schema version of THIS code. Bump it (and add the new
# additive migration to init_db) whenever the schema changes. init_db refuses a
# DB recorded at a higher version: a stale checkout must never run against, or
# "migrate", a database written by newer code.
SCHEMA_VERSION = 2

# W-3 (2026-10): recipients init_db seeds into DEVNET whitelists. Older code
# seeded them into every DB, so guardrails refuses them on Mainnet regardless
# of what an existing whitelist table still contains.
DEVNET_SEED_RECIPIENTS = frozenset({
    "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
    "DemoRecipientSolanaWalletAddress22222222222222",
    "OwnerTreasuryWithdrawalAddress99999999999999",
    "ConwayDevnetTreasuryAddress11111111111111111",
})


def _check_and_open_schema_version(cursor) -> None:
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, applied_at REAL NOT NULL, note TEXT)"
    )
    cursor.execute("SELECT MAX(version) FROM schema_migrations")
    row = cursor.fetchone()
    db_version = row[0] if row and row[0] is not None else 0
    if int(db_version) > SCHEMA_VERSION:
        raise RuntimeError(
            f"Database schema version {db_version} is newer than this code "
            f"({SCHEMA_VERSION}); refusing to start. Run the current checkout."
        )


def _record_schema_version(cursor) -> None:
    cursor.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (SCHEMA_VERSION,))
    if cursor.fetchone() is None:
        cursor.execute(
            "INSERT INTO schema_migrations (version, applied_at, note) VALUES (?, ?, ?)",
            (SCHEMA_VERSION, time.time(), "additive init_db migrations"),
        )


def init_db():
    with get_db() as conn:
        cursor = conn.cursor()
        _check_and_open_schema_version(cursor)  # row 28: before ANY schema change

        # 1. Agent State
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_state (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_name TEXT,
            status TEXT DEFAULT 'ALIVE',
            energy REAL DEFAULT 100.0,
            sol_balance REAL DEFAULT 2.50,
            usdc_balance REAL DEFAULT 50.00,
            total_spent REAL DEFAULT 0.0,
            compute_spent REAL DEFAULT 0.0,
            transfer_spent REAL DEFAULT 0.0,
            gas_spent REAL DEFAULT 0.0,
            total_revenue REAL DEFAULT 0.0,
            public_key TEXT,
            is_paused INTEGER DEFAULT 0,
            is_killed INTEGER DEFAULT 0,
            updated_at REAL
        );
        """)
        
        # 1.5. Scheduled Jobs (Phase 2G)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS scheduled_jobs (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL DEFAULT 'conway-01',
            job_type TEXT NOT NULL,
            payload TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'SCHEDULED', 
            next_run_at REAL NOT NULL,
            locked_until REAL,
            locked_by TEXT,
            attempt_count INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            last_error TEXT,
            idempotency_key TEXT UNIQUE,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            CHECK (status IN ('SCHEDULED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'DEAD', 'UNKNOWN_RECOVERY'))
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_scheduled_jobs_poll ON scheduled_jobs(status, next_run_at);")
        
        
        # 2. Memory V3 (Phase 25)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_memory_v3 (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            tier TEXT NOT NULL,
            task_id TEXT,
            content TEXT,
            metadata_json TEXT,
            confidence REAL DEFAULT 1.0,
            created_at REAL NOT NULL,
            last_used_at REAL,
            expires_at REAL
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_search ON agent_memory_v3(agent_id, tier, confidence, created_at DESC);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_expiry ON agent_memory_v3(agent_id, expires_at);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_expires_only ON agent_memory_v3(expires_at);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_lookup ON agent_memory_v3(agent_id, tier, content);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_cap ON agent_memory_v3(tier, agent_id, created_at DESC);")

        # 2.9. Catalog client credentials (tokens are never stored in raw form).
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS catalog_client_credentials (
            client_id TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL,
            created_at REAL NOT NULL,
            last_used_at REAL,
            revoked_at REAL
        );
        """)

        # 3. Tasks
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            title TEXT,
            status TEXT DEFAULT 'PENDING',
            total_estimated_cost REAL DEFAULT 0.0,
            total_actual_cost REAL DEFAULT 0.0,
            created_at REAL,
            completed_at REAL
        );
        """)
        
        # 3. Task Steps
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS task_steps (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            step_order INTEGER,
            description TEXT,
            status TEXT DEFAULT 'PENDING',
            tool_name TEXT,
            estimated_cost REAL DEFAULT 0.0,
            actual_cost REAL DEFAULT 0.0,
            output TEXT,
            created_at REAL,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)
        
        # 4. Transactions
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id TEXT PRIMARY KEY,
            tx_hash TEXT,
            tx_type TEXT,
            amount REAL,
            recipient TEXT,
            token TEXT DEFAULT 'USDC',
            status TEXT DEFAULT 'PENDING_APPROVAL',
            timestamp REAL,
            approved_by_human INTEGER DEFAULT 0,
            task_step_id TEXT,
            locked_amount REAL
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_transactions_status_ts ON transactions(status, timestamp DESC);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_transactions_hash ON transactions(tx_hash);")
        
        # 5. Audit Decision Logs
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            log_type TEXT,
            level TEXT DEFAULT 'INFO',
            message TEXT,
            details_json TEXT,
            timestamp REAL,
            previous_hash TEXT DEFAULT '',
            log_hash TEXT DEFAULT ''
        );
        """)

        # Indexes for the audit trail. /api/logs and the dashboard's Audit
        # Terminal read this table ORDER BY timestamp DESC, and it grows without
        # bound (96k rows / ~14 MB of details_json in production). With no index
        # SQLite did `SCAN audit_logs` + `USE TEMP B-TREE FOR ORDER BY`: measured
        # 498 ms median and 10-33 s spikes while a writer was active — long enough
        # for the browser to abort the fetch, after which the UI reports the
        # backend as DEGRADED/DISCONNECTED and the Audit Terminal stays on
        # "Waiting for logs...". With the index the same query is 0.3-0.5 ms
        # (measured 1683x faster). IF NOT EXISTS keeps this idempotent on every
        # start and safe to run against an already-populated database.
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp "
            "ON audit_logs(timestamp DESC)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_level_ts "
            "ON audit_logs(level, timestamp DESC)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_type_ts "
            "ON audit_logs(log_type, timestamp DESC)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_ts_id "
            "ON audit_logs(timestamp DESC, id DESC)"
        )

        # Phase 35 — Autonomy KV + wake events (Solana-devnet-only runtime state).
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS autonomy_kv (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at REAL NOT NULL
        );
        """)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS autonomy_wake_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at REAL NOT NULL,
            consumed_at REAL
        );
        """)
        
        # 5b. Balance History — per-cycle SOL/USDC snapshots for the dashboard chart.
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS balance_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            sol_balance REAL NOT NULL,
            usdc_balance REAL NOT NULL,
            snapshot_at REAL NOT NULL,
            source TEXT DEFAULT 'autonomy_loop',
            note TEXT DEFAULT ''
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_balance_history_agent_time ON balance_history(agent_id, snapshot_at);")
        
        
        # 6. Whitelisted Addresses
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS whitelisted_addresses (
            address TEXT PRIMARY KEY,
            label TEXT,
            added_at REAL
        );
        """)
        
        # 7. Economy: Customers
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id TEXT PRIMARY KEY,
            name TEXT,
            plan TEXT,
            status TEXT DEFAULT 'ACTIVE',
            created_at REAL
        );
        """)

        # 8. Economy: Task Costs
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS task_costs (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            customer_id TEXT,
            started_at REAL,
            completed_at REAL,
            execution_time_ms REAL,
            tool_calls INTEGER DEFAULT 0,
            rpc_calls INTEGER DEFAULT 0,
            tokens_usage INTEGER DEFAULT 0,
            compute_cost_estimate REAL,
            rpc_cost_estimate REAL,
            infrastructure_cost_estimate REAL,
            total_cost_estimate REAL,
            measurement_status TEXT,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)

        # 9. Economy: Revenues
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS revenues (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            amount REAL,
            currency TEXT DEFAULT 'USD',
            status TEXT,
            created_at REAL,
            metadata TEXT,
            idempotency_key TEXT,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)

        # 10. Economy: Expenses
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS expenses (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            amount REAL,
            currency TEXT DEFAULT 'USD',
            status TEXT,
            created_at REAL,
            metadata TEXT,
            idempotency_key TEXT,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)

        # 11. Economy: Invoices
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS invoices (
            invoice_id TEXT PRIMARY KEY,
            task_id TEXT,
            customer_id TEXT,
            amount REAL,
            currency TEXT DEFAULT 'USD',
            status TEXT DEFAULT 'DRAFT',
            created_at REAL,
            paid_at REAL,
            idempotency_key TEXT,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)

        # Lightweight migrations for existing SQLite databases.
        for column, ddl in {
            "compute_spent": "ALTER TABLE agent_state ADD COLUMN compute_spent REAL DEFAULT 0.0",
            "transfer_spent": "ALTER TABLE agent_state ADD COLUMN transfer_spent REAL DEFAULT 0.0",
            "gas_spent": "ALTER TABLE agent_state ADD COLUMN gas_spent REAL DEFAULT 0.0",
        }.items():
            cursor.execute("PRAGMA table_info(agent_state)")
            existing = [row[1] for row in cursor.fetchall()]
            if column not in existing:
                cursor.execute(ddl)

        for column, ddl in {
            "previous_hash": "ALTER TABLE audit_logs ADD COLUMN previous_hash TEXT DEFAULT ''",
            "log_hash": "ALTER TABLE audit_logs ADD COLUMN log_hash TEXT DEFAULT ''",
        }.items():
            cursor.execute("PRAGMA table_info(audit_logs)")
            existing = [row[1] for row in cursor.fetchall()]
            if column not in existing:
                cursor.execute(ddl)

        cursor.execute("PRAGMA table_info(tasks)")
        task_cols = [row[1] for row in cursor.fetchall()]
        for column, ddl in {
            "client_fee_usd": "ALTER TABLE tasks ADD COLUMN client_fee_usd REAL DEFAULT 0.0",
            "settled": "ALTER TABLE tasks ADD COLUMN settled INTEGER DEFAULT 0",
            "accounting_cost": "ALTER TABLE tasks ADD COLUMN accounting_cost REAL DEFAULT 0.0",
            "accounting_margin": "ALTER TABLE tasks ADD COLUMN accounting_margin REAL DEFAULT 0.0",
            "platform_fee_usd": "ALTER TABLE tasks ADD COLUMN platform_fee_usd REAL DEFAULT 0.0",
            "agent_gross_usd": "ALTER TABLE tasks ADD COLUMN agent_gross_usd REAL DEFAULT 0.0",
            "agent_id": "ALTER TABLE tasks ADD COLUMN agent_id TEXT DEFAULT 'conway-01'",
            "planning_prompt_tokens": "ALTER TABLE tasks ADD COLUMN planning_prompt_tokens INTEGER DEFAULT 0",
            "planning_completion_tokens": "ALTER TABLE tasks ADD COLUMN planning_completion_tokens INTEGER DEFAULT 0",
            "planning_cost_usd": "ALTER TABLE tasks ADD COLUMN planning_cost_usd REAL DEFAULT 0.0",
            # Phase 6B: verified cost accounting
            "measured_llm_cost_usd": "ALTER TABLE tasks ADD COLUMN measured_llm_cost_usd REAL DEFAULT 0.0",
            "cost_status": "ALTER TABLE tasks ADD COLUMN cost_status TEXT DEFAULT 'UNMEASURED'",
            "unmeasured_costs": "ALTER TABLE tasks ADD COLUMN unmeasured_costs TEXT DEFAULT '[]'",
            "agreed_asset": "ALTER TABLE tasks ADD COLUMN agreed_asset TEXT DEFAULT 'USDC'",
            "agreed_amount_base_units": "ALTER TABLE tasks ADD COLUMN agreed_amount_base_units INTEGER",
            "client_id": "ALTER TABLE tasks ADD COLUMN client_id TEXT",
            "is_simulated": "ALTER TABLE tasks ADD COLUMN is_simulated INTEGER DEFAULT 0",
        }.items():
            if column not in task_cols:
                cursor.execute(ddl)

        cursor.execute("PRAGMA table_info(task_steps)")
        step_cols = [row[1] for row in cursor.fetchall()]
        for column, ddl in {
            "prompt_tokens": "ALTER TABLE task_steps ADD COLUMN prompt_tokens INTEGER DEFAULT 0",
            "completion_tokens": "ALTER TABLE task_steps ADD COLUMN completion_tokens INTEGER DEFAULT 0",
            "model_name": "ALTER TABLE task_steps ADD COLUMN model_name TEXT",
            "llm_cost_usd": "ALTER TABLE task_steps ADD COLUMN llm_cost_usd REAL DEFAULT 0.0",
        }.items():
            if column not in step_cols:
                cursor.execute(ddl)

        cursor.execute("PRAGMA table_info(transactions)")
        tx_cols = [row[1] for row in cursor.fetchall()]
        for column, ddl in {
            "locked_amount": "ALTER TABLE transactions ADD COLUMN locked_amount REAL",
            "agent_id": "ALTER TABLE transactions ADD COLUMN agent_id TEXT DEFAULT 'conway-01'",
            "idempotency_key": "ALTER TABLE transactions ADD COLUMN idempotency_key TEXT",
            "status_onchain": "ALTER TABLE transactions ADD COLUMN status_onchain TEXT",
            "solana_signature": "ALTER TABLE transactions ADD COLUMN solana_signature TEXT",
            "slot": "ALTER TABLE transactions ADD COLUMN slot INTEGER",
            "mint": "ALTER TABLE transactions ADD COLUMN mint TEXT",
            "source_account": "ALTER TABLE transactions ADD COLUMN source_account TEXT",
            "destination_account": "ALTER TABLE transactions ADD COLUMN destination_account TEXT",
            # Phase MAINNET-HONEST 2026-09-15: distinguish demo/simulated entries from
            # real on-chain entries. All reads that affect survival/runway/remittance
            # must filter WHERE is_simulated=0.
            "is_simulated": "ALTER TABLE transactions ADD COLUMN is_simulated INTEGER DEFAULT 0",
            # H-1 2026-10: the USD value a spend was reserved at (integer
            # micro-dollars) and how it was valued; spend windows sum these.
            "spend_asset": "ALTER TABLE transactions ADD COLUMN spend_asset TEXT",
            "spend_base_units": "ALTER TABLE transactions ADD COLUMN spend_base_units INTEGER",
            "spend_usd_micros": "ALTER TABLE transactions ADD COLUMN spend_usd_micros INTEGER",
            "spend_price_source": "ALTER TABLE transactions ADD COLUMN spend_price_source TEXT",
            "spend_priced_at": "ALTER TABLE transactions ADD COLUMN spend_priced_at REAL",
            # L-5 2026-10: exact signed bytes + blockhash expiry of a devnet send,
            # persisted BEFORE broadcasting (reconciliation evidence).
            "signed_tx_b64": "ALTER TABLE transactions ADD COLUMN signed_tx_b64 TEXT",
            "last_valid_block_height": "ALTER TABLE transactions ADD COLUMN last_valid_block_height INTEGER",
            # H-3 2026-10: when the spend was reserved (-> SUBMITTED / SENDING);
            # spend windows use it instead of the staging `timestamp`.
            "spend_reserved_at": "ALTER TABLE transactions ADD COLUMN spend_reserved_at REAL",
        }.items():
            if column not in tx_cols:
                cursor.execute(ddl)
                if column == "idempotency_key":
                    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tx_idempotency ON transactions(idempotency_key) WHERE idempotency_key IS NOT NULL")

        # -----------------------------------------------------------------------
        # Phase 3 migrations — Solana-native payment & reconciliation
        # All migrations are idempotent (column-existence checked before ALTER).
        # Uses INTEGER base units for monetary values (no REAL for money).
        # -----------------------------------------------------------------------

        # 3a. invoice_payments — separate table for received payments.
        #     Represents money RECEIVED by the agent; never mixed with `transactions`
        #     (which represents operations EXECUTED by the agent).
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS realized_revenues (
            id TEXT PRIMARY KEY,
            invoice_id TEXT NOT NULL,
            signature TEXT NOT NULL UNIQUE,
            amount_base_units INTEGER NOT NULL,
            amount_usdc REAL NOT NULL,
            -- Phase 2A-C04: canonical timestamp format = ISO-8601 UTC TEXT
            -- 'YYYY-MM-DD HH:MM:SS' (exactly what CURRENT_TIMESTAMP writes):
            -- fixed width => lexicographic comparison == chronological.
            realized_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(invoice_id) REFERENCES invoices(invoice_id)
        )
        """)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS invoice_payments (
            payment_id          TEXT PRIMARY KEY,
            invoice_id          TEXT NOT NULL,
            signature           TEXT NOT NULL UNIQUE,
            amount_base_units   INTEGER,
            mint                TEXT,
            sender              TEXT,
            recipient           TEXT,
            slot                INTEGER,
            status              TEXT NOT NULL,
            detected_at         REAL,
            finalized_at        REAL,
            reconciliation_status TEXT NOT NULL DEFAULT 'PENDING',
            error_code          TEXT,
            error_message       TEXT,
            FOREIGN KEY (invoice_id) REFERENCES invoices(invoice_id)
        );
        """)
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_invpay_invoice ON invoice_payments(invoice_id)"
        )
        cursor.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_invpay_signature ON invoice_payments(signature)"
        )
        # Persist the transaction's memo as reconciliation evidence. A payment
        # may be remapped from UNALLOCATED only to the invoice proven by its
        # on-chain memo; amount equality by itself is never sufficient.
        cursor.execute("PRAGMA table_info(invoice_payments)")
        _ip_cols = {row[1] for row in cursor.fetchall()}
        if "observed_memo" not in _ip_cols:
            cursor.execute("ALTER TABLE invoice_payments ADD COLUMN observed_memo TEXT")

        # 3c. Listener Checkpoints (Phase 5B)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS listener_checkpoints (
            id TEXT PRIMARY KEY,
            last_signature TEXT,
            updated_at REAL
        );
        """)

        # 3d. RPC Verification Cache (Phase 2 Validation)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS rpc_verification_cache (
            signature TEXT PRIMARY KEY,
            verification_status TEXT NOT NULL,
            verified_at REAL NOT NULL,
            confirmation_status TEXT,
            asset TEXT,
            amount_base_units INTEGER,
            source TEXT,
            destination TEXT
        );
        """)

        # 3b. Extend invoices with Solana payment fields (idempotent).
        cursor.execute("PRAGMA table_info(invoices)")
        inv_cols = [row[1] for row in cursor.fetchall()]
        for col, ddl in {
            "payment_network":           "ALTER TABLE invoices ADD COLUMN payment_network TEXT DEFAULT 'solana-devnet'",
            "payment_asset":             "ALTER TABLE invoices ADD COLUMN payment_asset TEXT DEFAULT 'USDC'",
            "payment_address":           "ALTER TABLE invoices ADD COLUMN payment_address TEXT",
            "expected_amount_base_units":"ALTER TABLE invoices ADD COLUMN expected_amount_base_units INTEGER",
            "expected_mint":             "ALTER TABLE invoices ADD COLUMN expected_mint TEXT",
            "payment_status":            "ALTER TABLE invoices ADD COLUMN payment_status TEXT DEFAULT 'PENDING'",
            "payment_signature":         "ALTER TABLE invoices ADD COLUMN payment_signature TEXT",
            "confirmed_at":              "ALTER TABLE invoices ADD COLUMN confirmed_at REAL",
            "expires_at":                "ALTER TABLE invoices ADD COLUMN expires_at REAL",
            "reconciliation_status":     "ALTER TABLE invoices ADD COLUMN reconciliation_status TEXT DEFAULT 'PENDING'",
        }.items():
            if col not in inv_cols:
                cursor.execute(ddl)
                cursor.execute("PRAGMA table_info(invoices)")
                inv_cols = [row[1] for row in cursor.fetchall()]

        # Phase MAINNET-HONEST 2026-09-15: is_simulated on realized_revenues
        # so demo-triggered entries never pollute the on-chain revenue count.
        cursor.execute("PRAGMA table_info(realized_revenues)")
        rr_cols = [row[1] for row in cursor.fetchall()]
        if "is_simulated" not in rr_cols:
            cursor.execute(
                "ALTER TABLE realized_revenues ADD COLUMN is_simulated INTEGER DEFAULT 0"
            )
        if "verification_status" not in rr_cols:
            cursor.execute(
                "ALTER TABLE realized_revenues ADD COLUMN verification_status TEXT DEFAULT 'PENDING_VERIFICATION'"
            )

        # Phase 2A-C04 — normalize realized_at to the canonical format
        # ISO-8601 UTC 'YYYY-MM-DD HH:MM:SS' (the CURRENT_TIMESTAMP default).
        # Fixed width keeps lexicographic comparison/ordering chronological.
        # Idempotent and non-destructive: canonical rows are skipped by both
        # statements; unparseable values are left untouched (never NULLed,
        # never deleted).
        #   1) legacy unix-epoch numerics stored as TEXT (old/test writers);
        #   2) ISO variants carrying a 'T' separator, trailing 'Z' or a
        #      fractional-seconds suffix.
        cursor.execute(
            """
            UPDATE realized_revenues
            SET realized_at = strftime('%Y-%m-%d %H:%M:%S',
                                       CAST(realized_at AS REAL), 'unixepoch')
            WHERE realized_at NOT LIKE '____-__-__%'
              AND CAST(realized_at AS REAL) <> 0
              AND strftime('%Y-%m-%d %H:%M:%S',
                           CAST(realized_at AS REAL), 'unixepoch') IS NOT NULL
            """
        )
        cursor.execute(
            """
            UPDATE realized_revenues
            SET realized_at = strftime('%Y-%m-%d %H:%M:%S',
                                       rtrim(replace(realized_at, 'T', ' '), 'Z'))
            WHERE realized_at LIKE '____-__-__%'
              AND realized_at NOT GLOB '????-??-?? ??:??:??'
              AND strftime('%Y-%m-%d %H:%M:%S',
                           rtrim(replace(realized_at, 'T', ' '), 'Z')) IS NOT NULL
            """
        )

        cursor.execute("PRAGMA table_info(economy_ledger)")
        el_cols = [row[1] for row in cursor.fetchall()]
        if el_cols and "is_simulated" not in el_cols:
            cursor.execute(
                "ALTER TABLE economy_ledger ADD COLUMN is_simulated INTEGER DEFAULT 0"
            )

        # -----------------------------------------------------------------------
        # Phase 4 migrations — Policy Engine & Economic Decision Loop
        # -----------------------------------------------------------------------
        
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS economic_policies (
            policy_id TEXT PRIMARY KEY,
            autonomy_level INTEGER NOT NULL,
            min_margin_percent REAL NOT NULL,
            max_task_budget_base_units INTEGER NOT NULL,
            daily_spending_limit_base_units INTEGER NOT NULL,
            min_operating_reserve_base_units INTEGER NOT NULL,
            updated_at REAL NOT NULL
        );
        """)

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS treasury_allocations (
            id TEXT PRIMARY KEY,
            total_balance_bu INTEGER NOT NULL,
            virtual_seed_bu INTEGER DEFAULT 0,
            on_chain_reconciled_bu INTEGER DEFAULT 0,
            unallocated_onchain_funds_bu INTEGER DEFAULT 0,
            operating_reserve_bu INTEGER NOT NULL,
            profit_retained_bu INTEGER NOT NULL,
            operating_budget_bu INTEGER NOT NULL,
            committed_funds_bu INTEGER NOT NULL,
            updated_at REAL NOT NULL
        );
        """)

        # Idempotent schema migrations
        try:
            cursor.execute("ALTER TABLE treasury_allocations ADD COLUMN virtual_seed_bu INTEGER DEFAULT 0;")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        try:
            cursor.execute("ALTER TABLE treasury_allocations ADD COLUMN on_chain_reconciled_bu INTEGER DEFAULT 0;")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        try:
            cursor.execute("ALTER TABLE treasury_allocations ADD COLUMN unallocated_onchain_funds_bu INTEGER DEFAULT 0;")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

        # Perform one-time migration for legacy 500 USDC seed
        cursor.execute("UPDATE treasury_allocations SET virtual_seed_bu = 500000000 WHERE total_balance_bu = 500000000 AND virtual_seed_bu = 0 AND on_chain_reconciled_bu = 0;")

        # 12. Work Products (Phase 7A & 7B)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS work_products (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            status TEXT NOT NULL,
            objective TEXT,
            work_steps TEXT,
            sources TEXT,
            output_json TEXT,
            model_name TEXT,
            input_tokens INTEGER DEFAULT 0,
            output_tokens INTEGER DEFAULT 0,
            llm_cost_usd REAL DEFAULT 0.0,
            resource_usage TEXT,
            created_at REAL NOT NULL,
            completed_at REAL,
            client_id TEXT,
            agreed_price_usd REAL DEFAULT 0.0,
            agreed_asset TEXT DEFAULT 'USDC',
            agreed_amount_base_units INTEGER,
            acceptance_status TEXT DEFAULT 'PENDING',
            delivery_status TEXT DEFAULT 'PENDING',
            delivery_timestamp REAL,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)
        cursor.execute("PRAGMA table_info(work_products)")
        wp_cols = [row[1] for row in cursor.fetchall()]
        for col, ddl in {
            "client_id": "ALTER TABLE work_products ADD COLUMN client_id TEXT",
            "agreed_price_usd": "ALTER TABLE work_products ADD COLUMN agreed_price_usd REAL DEFAULT 0.0",
            "agreed_asset": "ALTER TABLE work_products ADD COLUMN agreed_asset TEXT DEFAULT 'USDC'",
            "agreed_amount_base_units": "ALTER TABLE work_products ADD COLUMN agreed_amount_base_units INTEGER",
            "acceptance_status": "ALTER TABLE work_products ADD COLUMN acceptance_status TEXT DEFAULT 'PENDING'",
            "acceptance_expires_at": "ALTER TABLE work_products ADD COLUMN acceptance_expires_at REAL",
            "delivery_status": "ALTER TABLE work_products ADD COLUMN delivery_status TEXT DEFAULT 'PENDING'",
            "delivery_timestamp": "ALTER TABLE work_products ADD COLUMN delivery_timestamp REAL",
        }.items():
            if col not in wp_cols:
                cursor.execute(ddl)

        # 14b. Workflow Audit Log (Phase 8E)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS workflow_audit_log (
            id TEXT PRIMARY KEY,
            task_id TEXT,
            client_id TEXT,
            event_type TEXT NOT NULL,
            previous_state TEXT,
            new_state TEXT,
            actor TEXT DEFAULT 'system',
            policy_version TEXT,
            details_json TEXT,
            created_at REAL NOT NULL,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflowlog_task ON workflow_audit_log(task_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflowlog_type ON workflow_audit_log(event_type)")


        # 13. Resource Usage (Phase 6C / 7B) — full schema matching metering/persistence.py
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS task_resource_usage (
            id                TEXT PRIMARY KEY,
            task_id           TEXT,
            step_id           TEXT,
            label             TEXT,
            category          TEXT NOT NULL,
            wall_time_ms      REAL,
            cpu_time_ms       REAL,
            mem_start_mb      REAL,
            mem_end_mb        REAL,
            mem_delta_mb      REAL,
            platform          TEXT,
            psutil_available  INTEGER DEFAULT 0,
            monetary_cost_usd REAL,
            monetary_status   TEXT DEFAULT 'UNMEASURED',
            extra_json        TEXT,
            recorded_at       REAL NOT NULL,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_resusage_task ON task_resource_usage(task_id)"
        )

        # 13B. Scheduling Authority & Active Cycle (Phase 2G Step 6)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS scheduling_authority (
            id INTEGER PRIMARY KEY,
            mode TEXT NOT NULL DEFAULT 'LEGACY',
            owner_id TEXT,
            generation INTEGER NOT NULL DEFAULT 0,
            lease_until REAL,
            active_cycle_status TEXT NOT NULL DEFAULT 'NO_ACTIVE_CYCLE',
            cycle_owner TEXT,
            cycle_generation INTEGER,
            cycle_id TEXT,
            cycle_started_at REAL,
            cycle_heartbeat_at REAL,
            cycle_lease_until REAL,
            recovery_detected_at REAL,
            recovery_reason TEXT,
            updated_at REAL NOT NULL
        );
        """)
        # Initialize singleton row if empty
        cursor.execute("SELECT COUNT(*) FROM scheduling_authority")
        if cursor.fetchone()[0] == 0:
            cursor.execute("""
                INSERT INTO scheduling_authority (
                    id, mode, generation, active_cycle_status, updated_at
                ) VALUES (1, 'LEGACY', 0, 'NO_ACTIVE_CYCLE', ?)
            """, (time.time(),))

        # 14. Task Authorizations (Phase 8B) — unified schema.
        # Never DROP: rows back treasury_allocations.committed_funds_bu and
        # release_task_budget reads them (audit DB-1). A legacy-shaped table
        # (auth_id PK, NOT NULL legacy columns) is renamed and copied below.
        cursor.execute("PRAGMA table_info(task_authorizations)")
        _ta_info = {row["name"]: row for row in cursor.fetchall()}
        _ta_legacy = bool(_ta_info) and (
            "authorization_id" not in _ta_info or not _ta_info["authorization_id"]["pk"]
        )
        if _ta_legacy:
            cursor.execute("DROP TABLE IF EXISTS task_authorizations_legacy")
            cursor.execute("ALTER TABLE task_authorizations RENAME TO task_authorizations_legacy")
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS task_authorizations (
            -- Phase 8B columns (new API)
            authorization_id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL UNIQUE,
            client_id TEXT,
            authorized_at REAL NOT NULL DEFAULT 0,
            authorization_status TEXT NOT NULL DEFAULT 'AUTHORIZED',
            authorization_reason TEXT,
            policy_version TEXT,
            execution_budget_usd REAL,
            execution_budget_asset TEXT DEFAULT 'USDC',
            execution_budget_base_units INTEGER DEFAULT 0,
            -- Legacy policy engine columns (aliases)
            auth_id TEXT,
            policy_id_used TEXT,
            status TEXT,
            budget_locked_bu INTEGER DEFAULT 0,
            reason TEXT,
            created_at REAL,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)
        if _ta_legacy:
            cursor.execute("PRAGMA table_info(task_authorizations_legacy)")
            _old_cols = [row["name"] for row in cursor.fetchall()]
            cursor.execute("PRAGMA table_info(task_authorizations)")
            _new_cols = {row["name"] for row in cursor.fetchall()}
            _shared = [c for c in _old_cols if c in _new_cols and c != "authorization_id"]
            _id_expr = "COALESCE(authorization_id, auth_id)" if "authorization_id" in _old_cols else "auth_id"
            _cols_sql = ", ".join(_shared)
            cursor.execute(
                f"INSERT INTO task_authorizations (authorization_id, {_cols_sql}) "
                f"SELECT {_id_expr}, {_cols_sql} FROM task_authorizations_legacy"
            )
            cursor.execute("DROP TABLE task_authorizations_legacy")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_taskauth_task ON task_authorizations(task_id)")

        # Migration: add missing columns if table was created with old 5-column schema
        cursor.execute("PRAGMA table_info(task_resource_usage)")
        ru_cols = {row["name"] for row in cursor.fetchall()}
        ru_migrations = {
            "step_id":           "ALTER TABLE task_resource_usage ADD COLUMN step_id TEXT",
            "label":             "ALTER TABLE task_resource_usage ADD COLUMN label TEXT",
            "wall_time_ms":      "ALTER TABLE task_resource_usage ADD COLUMN wall_time_ms REAL",
            "cpu_time_ms":       "ALTER TABLE task_resource_usage ADD COLUMN cpu_time_ms REAL",
            "mem_start_mb":      "ALTER TABLE task_resource_usage ADD COLUMN mem_start_mb REAL",
            "mem_end_mb":        "ALTER TABLE task_resource_usage ADD COLUMN mem_end_mb REAL",
            "mem_delta_mb":      "ALTER TABLE task_resource_usage ADD COLUMN mem_delta_mb REAL",
            "platform":          "ALTER TABLE task_resource_usage ADD COLUMN platform TEXT",
            "psutil_available":  "ALTER TABLE task_resource_usage ADD COLUMN psutil_available INTEGER DEFAULT 0",
            "monetary_cost_usd": "ALTER TABLE task_resource_usage ADD COLUMN monetary_cost_usd REAL",
            "monetary_status":   "ALTER TABLE task_resource_usage ADD COLUMN monetary_status TEXT DEFAULT 'UNMEASURED'",
            "extra_json":        "ALTER TABLE task_resource_usage ADD COLUMN extra_json TEXT",
        }
        for col, ddl in ru_migrations.items():
            if col not in ru_cols:
                cursor.execute(ddl)

        # Migration for task_authorizations
        cursor.execute("PRAGMA table_info(task_authorizations)")
        ta_cols = {row["name"] for row in cursor.fetchall()}
        ta_migrations = {
            "authorization_id": "ALTER TABLE task_authorizations ADD COLUMN authorization_id TEXT",
            "task_id": "ALTER TABLE task_authorizations ADD COLUMN task_id TEXT",
            "client_id": "ALTER TABLE task_authorizations ADD COLUMN client_id TEXT",
            "authorized_at": "ALTER TABLE task_authorizations ADD COLUMN authorized_at REAL",
            "authorization_status": "ALTER TABLE task_authorizations ADD COLUMN authorization_status TEXT",
            "authorization_reason": "ALTER TABLE task_authorizations ADD COLUMN authorization_reason TEXT",
            "policy_version": "ALTER TABLE task_authorizations ADD COLUMN policy_version TEXT",
            "execution_budget_usd": "ALTER TABLE task_authorizations ADD COLUMN execution_budget_usd REAL",
            "execution_budget_asset": "ALTER TABLE task_authorizations ADD COLUMN execution_budget_asset TEXT DEFAULT 'USDC'",
            "execution_budget_base_units": "ALTER TABLE task_authorizations ADD COLUMN execution_budget_base_units INTEGER"
        }
        for col, query in ta_migrations.items():
            if col not in ta_cols:
                cursor.execute(query)

        # Seed default Phase 4 rules if not exist
        cursor.execute("SELECT COUNT(*) FROM economic_policies")
        if cursor.fetchone()[0] == 0:
            cursor.execute("""
            INSERT INTO economic_policies (
                policy_id, autonomy_level, min_margin_percent, 
                max_task_budget_base_units, daily_spending_limit_base_units, 
                min_operating_reserve_base_units, updated_at
            ) VALUES ('default_policy', 2, 0.10, 50000000, 100000000, 100000000, ?)
            """, (time.time(),))

        cursor.execute("SELECT COUNT(*) FROM treasury_allocations")
        if cursor.fetchone()[0] == 0:
            # IMPORTANT: This seeds a VIRTUAL OPERATING LEDGER for the Conway agent.
            # total_balance_bu = 500 USDC is the operator-approved operating budget.
            # This is NOT representing observed on-chain USDC holdings.
            # Actual on-chain USDC is observed separately via Solana RPC (read-only).
            # To convert from virtual to on-chain-backed mode, update total_balance_bu
            # to match observed treasury USDC after invoice reconciliation.
            cursor.execute("""
            INSERT INTO treasury_allocations (
                id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu, unallocated_onchain_funds_bu, operating_reserve_bu, 
                profit_retained_bu, operating_budget_bu, committed_funds_bu, updated_at
            ) VALUES ('default_treasury', 500000000, 500000000, 0, 0, 100000000, 0, 400000000, 0, ?)
            """, (time.time(),))

        # Check if agent_state initialized
        cursor.execute("SELECT COUNT(*) FROM agent_state")
        if cursor.fetchone()[0] == 0:
            cursor.execute("""
            INSERT INTO agent_state (agent_name, status, energy, sol_balance, usdc_balance, total_spent, compute_spent, transfer_spent, gas_spent, total_revenue, public_key, is_paused, is_killed, updated_at)
            VALUES (?, 'ALIVE', ?, ?, ?, 0.0, 0.0, 0.0, 0.0, 0.0, '', 0, 0, ?)
            """, (config.AGENT_NAME, config.INITIAL_ENERGY, config.INITIAL_SOL_BALANCE, config.INITIAL_USDC_BALANCE, time.time()))
            
        # W-3 (2026-10): devnet/demo recipients are seeded ONLY when this
        # deployment is not Mainnet (same rule as every network gate). They used
        # to land in every DB, so guardrails accepted a devnet address as a
        # Mainnet spend destination. A Mainnet whitelist is operator-curated.
        from security.network import is_mainnet as _is_mainnet_deployment
        _seed_devnet = not _is_mainnet_deployment(config.NETWORK, config.SOLANA_RPC_URL)

        # Seed default whitelisted address (Valid Devnet Base58 Public Keys)
        cursor.execute("SELECT COUNT(*) FROM whitelisted_addresses")
        if _seed_devnet and cursor.fetchone()[0] == 0:
            cursor.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
                           ("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg", "Conway Devnet Treasury (Valid Base58)", time.time()))
            cursor.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
                           ("DemoRecipientSolanaWalletAddress22222222222222", "Verified Partner Wallet", time.time()))
            cursor.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
                           ("OwnerTreasuryWithdrawalAddress99999999999999", "Owner Profit Withdrawal (Mock)", time.time()))

        # Always ensure valid devnet treasury withdrawal address exists (devnet only, W-3)
        if _seed_devnet:
            cursor.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
                           ("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg", "Conway Devnet Treasury (Valid Base58)", time.time()))

        from economy import _ensure_economy_schema
        _ensure_economy_schema(cursor)

        from agents_store import ensure_agents_schema, seed_default_agent_if_needed
        ensure_agents_schema(cursor)
        seed_default_agent_if_needed(cursor)

        # Phase 13C — Cognitive Cost Ledger (idempotent migration)
        from economic_core.cognitive_cost import ensure_cognitive_cost_schema
        ensure_cognitive_cost_schema(cursor)

        _record_schema_version(cursor)
        conn.commit()

# DB Helper functions
def get_agent_state(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Return agent state. Defaults to primary multi-agent record (conway-01)."""
    try:
        from agents_store import DEFAULT_AGENT_ID, get_agent
        return get_agent(agent_id or DEFAULT_AGENT_ID)
    except Exception:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM agent_state ORDER BY id DESC LIMIT 1")
            row = cursor.fetchone()
            return dict(row) if row else {}

def update_agent_state(updates: Dict[str, Any], agent_id: Optional[str] = None):
    """Update agent fields. Prefer multi-agent table; mirror default to legacy agent_state."""
    from agents_store import DEFAULT_AGENT_ID, update_agent
    try:
        update_agent(agent_id or DEFAULT_AGENT_ID, updates)
        return
    except KeyError:
        pass
    # Whitelist of allowed columns to prevent SQL injection via key names.
    # NOTE: this is the LEGACY fallback path (agent_state table). The primary
    # path is update_agent() -> agents table (own whitelist + alias mapping).
    # Only include columns that physically exist in agent_state (base schema
    # database.py + ALTER TABLE migrations in economy._ensure_economy_schema).
    _ALLOWED_COLUMNS = {
        "agent_name", "status", "energy", "sol_balance", "usdc_balance",
        "total_spent", "compute_spent", "transfer_spent", "gas_spent",
        "total_revenue", "public_key", "is_paused", "is_killed",
        "bucket_operational", "bucket_reserve", "bucket_owner_profit",
        "total_margin", "total_owner_withdrawn",
    }
    safe_updates = {k: v for k, v in updates.items() if k in _ALLOWED_COLUMNS}
    if not safe_updates:
        return
    with get_db() as conn:
        cursor = conn.cursor()
        fields = ", ".join([f"{assert_sql_identifier(k, _ALLOWED_COLUMNS)} = ?" for k in safe_updates.keys()])
        values = list(safe_updates.values())
        values.append(time.time())
        cursor.execute(f"UPDATE agent_state SET {fields}, updated_at = ? WHERE id = 1", values)
        conn.commit()

def log_audit(log_type: str, level: str, message: str, details: Optional[Dict[str, Any]] = None):
    with get_db() as conn:
        cursor = conn.cursor()
        details_str = json.dumps(details, sort_keys=True, default=str) if details else "{}"
        ts = time.time()
        # Serialize writers: read-last-hash + insert must be atomic, otherwise
        # two concurrent processes can chain onto the same previous_hash and
        # fork the audit chain (observed 2026-09-20 at ids 16752/16753).
        # BEGIN IMMEDIATE takes the write lock up front; WAL + busy_timeout
        # makes competing writers wait instead of interleaving.
        for _attempt in range(_SQLITE_BUSY_RETRIES):
            try:
                cursor.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError:
                if _attempt == _SQLITE_BUSY_RETRIES - 1:
                    raise
        cursor.execute("SELECT log_hash FROM audit_logs ORDER BY id DESC LIMIT 1")
        row = cursor.fetchone()
        previous_hash = row["log_hash"] if row and row["log_hash"] else "GENESIS"
        payload = f"{previous_hash}|{log_type}|{level}|{message}|{details_str}|{ts:.6f}"
        log_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        cursor.execute("""
        INSERT INTO audit_logs (log_type, level, message, details_json, timestamp, previous_hash, log_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (log_type, level, message, details_str, ts, previous_hash, log_hash))
        conn.commit()

def get_recent_logs(limit: int = 50) -> List[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM audit_logs ORDER BY timestamp DESC LIMIT ?", (limit,))
        return [dict(r) for r in cursor.fetchall()]

def save_transaction(tx_dict: Dict[str, Any]):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(transactions)")
        cols = [r[1] for r in cursor.fetchall()]
        if "agent_id" not in cols:
            cursor.execute("ALTER TABLE transactions ADD COLUMN agent_id TEXT DEFAULT 'conway-01'")
            
        cursor.execute("""
        INSERT INTO transactions (id, tx_hash, tx_type, amount, recipient, token, status, timestamp, approved_by_human, task_step_id, locked_amount, agent_id, idempotency_key, status_onchain, solana_signature, slot, mint, source_account, destination_account, is_simulated)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            tx_hash=excluded.tx_hash,
            status=excluded.status,
            approved_by_human=excluded.approved_by_human,
            status_onchain=excluded.status_onchain,
            solana_signature=excluded.solana_signature,
            slot=excluded.slot,
            is_simulated=excluded.is_simulated
        """, (
            tx_dict["id"],
            tx_dict.get("tx_hash", "0x_pending"),
            tx_dict["tx_type"],
            tx_dict["amount"],
            tx_dict["recipient"],
            tx_dict.get("token", "USDC"),
            tx_dict["status"],
            tx_dict.get("timestamp", time.time()),
            1 if tx_dict.get("approved_by_human") else 0,
            tx_dict.get("task_step_id", ""),
            tx_dict.get("locked_amount", tx_dict["amount"]),
            tx_dict.get("agent_id", "conway-01"),
            tx_dict.get("idempotency_key"),
            tx_dict.get("status_onchain"),
            tx_dict.get("solana_signature"),
            tx_dict.get("slot"),
            tx_dict.get("mint"),
            tx_dict.get("source_account"),
            tx_dict.get("destination_account"),
            1 if tx_dict.get("is_simulated") else 0,
        ))
        conn.commit()

def get_transactions(limit: int = 50) -> List[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM transactions ORDER BY timestamp DESC LIMIT ?", (limit,))
        return [dict(r) for r in cursor.fetchall()]

def get_last_wake_event() -> Optional[Dict[str, Any]]:
    """Most recent wake event (consumed or not) for observability dashboards."""
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT id, source, reason, created_at, consumed_at "
                "FROM autonomy_wake_events ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None
    except Exception:
        return None


def get_whitelisted_addresses() -> List[str]:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT address FROM whitelisted_addresses")
        return [row["address"] for row in cursor.fetchall()]

# ─── Phase 35 — Continuous Autonomy state helpers (Solana-devnet-only) ───

def autonomy_kv_get(key: str, default: Optional[str] = None) -> Optional[str]:
    """Read a value from the autonomy KV store."""
    try:
        with get_db() as conn:
            row = conn.execute("SELECT value FROM autonomy_kv WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default
    except Exception:
        return default


def autonomy_kv_set(key: str, value: str) -> None:
    """Write a value into the autonomy KV store (UPSERT)."""
    with get_db() as conn:
        conn.execute(
            "INSERT INTO autonomy_kv (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, value, time.time()),
        )
        conn.commit()


def autonomy_kv_delete(key: str) -> None:
    """Delete a value from the autonomy KV store."""
    with get_db() as conn:
        conn.execute("DELETE FROM autonomy_kv WHERE key = ?", (key,))
        conn.commit()


def autonomy_live_balances() -> Dict[str, float]:
    """Live USDC/SOL balances published by the autonomy loop's balance snapshot.

    TWO representations of the same fact live in the KV store, and both are
    honoured here (forensic 2026-09-19):

      * ``live_usdc_balance`` / ``live_sol_balance`` — scalars written by
        ``AutonomyLoop._after_cycle``; the canonical keys consumers read (the LP
        scanner and skills/community/token_herald.py);
      * ``live_balance`` — the JSON snapshot (``usdc_balance`` / ``sol_balance``
        / ``onchain_read`` / ``updated_at``) the dashboard API serves.

    Nothing used to write the scalar keys while two consumers read them, so
    both always resolved 0.0: LP farming was permanently gated behind
    "Insufficient USDC" and the herald announced a $0 balance it did not have.
    The JSON blob stays as a fallback so a reader works against a DB written by
    an older process, and a single missing key can never masquerade as "$0".

    Never raises; unknown values come back as 0.0, which callers must read as
    "no capital" (the fail-closed interpretation).
    """
    def _f(value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    raw_usdc = autonomy_kv_get("live_usdc_balance")
    raw_sol = autonomy_kv_get("live_sol_balance")
    if raw_usdc is None or raw_sol is None:
        try:
            snapshot = json.loads(autonomy_kv_get("live_balance") or "{}") or {}
        except Exception:
            snapshot = {}
        if not isinstance(snapshot, dict):
            snapshot = {}
        if raw_usdc is None:
            raw_usdc = snapshot.get("usdc_balance")
        if raw_sol is None:
            raw_sol = snapshot.get("sol_balance")
    return {"usdc": _f(raw_usdc), "sol": _f(raw_sol)}


def insert_wake_event(source: str, reason: str) -> int:
    """Insert a wake event that the autonomy loop will consume to run a cycle."""
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO autonomy_wake_events (source, reason, created_at, consumed_at) VALUES (?, ?, ?, ?)",
            (source, reason, time.time(), None),
        )
        conn.commit()
        return cur.lastrowid or 0


def consume_next_wake_event() -> Optional[Dict[str, Any]]:
    """Atomically consume the next unconsumed wake event (oldest first)."""
    with get_db() as conn:
        cursor = conn.cursor()
        for _ in range(4):
            try:
                conn.execute("BEGIN IMMEDIATE")
            except Exception:
                pass
            cursor.execute(
                "SELECT id, source, reason, created_at FROM autonomy_wake_events "
                "WHERE consumed_at IS NULL ORDER BY created_at ASC, id ASC LIMIT 1"
            )
            row = cursor.fetchone()
            if not row:
                conn.commit()
                return None
            cursor.execute(
                "UPDATE autonomy_wake_events SET consumed_at = ? WHERE id = ? AND consumed_at IS NULL",
                (time.time(), row["id"]),
            )
            if cursor.rowcount == 1:
                conn.commit()
                return {"id": row["id"], "source": row["source"], "reason": row["reason"], "created_at": row["created_at"]}
            conn.rollback()
        return None


def count_unconsumed_wake_events() -> int:
    """Count wake events still pending consumption."""
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM autonomy_wake_events WHERE consumed_at IS NULL"
            ).fetchone()
            return int(row["c"] if row else 0)
    except Exception:
        return 0

def save_work_product(wp_data: dict) -> None:
    wp = dict(wp_data)
    wp.setdefault("client_id", None)
    wp.setdefault("agreed_price_usd", 0.0)
    wp.setdefault("delivery_status", "PENDING")
    wp.setdefault("delivery_timestamp", None)
    wp.setdefault("agreed_asset", "USDC")
    wp.setdefault("agreed_amount_base_units", 0)
    wp.setdefault("acceptance_status", "PENDING")
    wp.setdefault("acceptance_expires_at", None)
    with get_db() as conn:
        conn.execute("""
            INSERT INTO work_products (
                id, task_id, status, objective, work_steps, sources, 
                output_json, model_name, input_tokens, output_tokens, 
                llm_cost_usd, resource_usage, created_at, completed_at,
                client_id, agreed_price_usd, agreed_asset, agreed_amount_base_units,
                acceptance_status, delivery_status, delivery_timestamp, acceptance_expires_at
            ) VALUES (
                :id, :task_id, :status, :objective, :work_steps, :sources,
                :output_json, :model_name, :input_tokens, :output_tokens,
                :llm_cost_usd, :resource_usage, :created_at, :completed_at,
                :client_id, :agreed_price_usd, :agreed_asset, :agreed_amount_base_units,
                :acceptance_status, :delivery_status, :delivery_timestamp, :acceptance_expires_at
            )
        """, wp)
        conn.commit()

def log_workflow_event(
    event_type: str,
    task_id: str,
    client_id: Optional[str] = None,
    previous_state: Optional[str] = None,
    new_state: Optional[str] = None,
    actor: str = "system",
    policy_version: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    conn = None
) -> str:
    event_id = f"wfe_{uuid.uuid4().hex[:12]}"
    details_str = json.dumps(details, sort_keys=True) if details else "{}"
    ts = time.time()
    
    if conn is not None:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO workflow_audit_log (
                id, task_id, client_id, event_type, previous_state, new_state, actor, policy_version, details_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (event_id, task_id, client_id, event_type, previous_state, new_state, actor, policy_version, details_str, ts)
        )
    else:
        with get_db() as c:
            cursor = c.cursor()
            cursor.execute(
                """
                INSERT INTO workflow_audit_log (
                    id, task_id, client_id, event_type, previous_state, new_state, actor, policy_version, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, task_id, client_id, event_type, previous_state, new_state, actor, policy_version, details_str, ts)
            )
            c.commit()
    return event_id

def get_workflow_audit_logs(task_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.cursor()
        if task_id:
            cursor.execute("SELECT * FROM workflow_audit_log WHERE task_id = ? ORDER BY created_at ASC LIMIT ?", (task_id, limit))
        else:
            cursor.execute("SELECT * FROM workflow_audit_log ORDER BY created_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in cursor.fetchall()]


# ===== Balance History (per-cycle snapshots for the dashboard chart) =====

def save_balance_snapshot(
    agent_id: str,
    sol_balance: float,
    usdc_balance: float,
    snapshot_at: Optional[float] = None,
    source: str = "autonomy_loop",
    note: str = "",
    max_rows: int = 500,
) -> None:
    """Persist a single SOL/USDC snapshot and prune oldest rows beyond ``max_rows``."""
    ts = snapshot_at if snapshot_at is not None else time.time()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO balance_history (agent_id, sol_balance, usdc_balance, snapshot_at, source, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (agent_id, float(sol_balance), float(usdc_balance), ts, source, note),
        )
        # Prune to the most recent ``max_rows`` per agent to keep the table bounded.
        cursor.execute(
            """
            DELETE FROM balance_history
            WHERE id NOT IN (
                SELECT id FROM balance_history
                WHERE agent_id = ?
                ORDER BY snapshot_at DESC, id DESC
                LIMIT ?
            ) AND agent_id = ?
            """,
            (agent_id, max_rows, agent_id),
        )
        conn.commit()


def get_balance_history(agent_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """Return the most recent ``limit`` snapshots for ``agent_id``, oldest-first."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, agent_id, sol_balance, usdc_balance, snapshot_at, source, note
            FROM balance_history
            WHERE agent_id = ?
            ORDER BY snapshot_at DESC, id DESC
            LIMIT ?
            """,
            (agent_id, limit),
        )
        rows = [dict(r) for r in cursor.fetchall()]
        rows.reverse()  # oldest-first is easier to chart left-to-right
        return rows


def get_real_revenue_summary() -> Dict[str, Any]:
    """Return ONLY on-chain reconciled revenue — never demo/simulated entries.

    Phase MAINNET-HONEST 2026-09-15: This is the SINGLE source of truth that
    the survival engine, runway calculation, and creator-goal progress must
    read from. The broader ``agent_state.total_revenue`` may include simulated
    demo entries and must NOT be used for decision-making.

    Returns:
        {
          "realized_usdc": float,       # sum of is_simulated=0 realized_revenues
          "realized_tx_count": int,     # how many real payments received
          "last_realized_at": str|None, # ISO timestamp of last real payment
        }
    """
    with get_db() as conn:
        cursor = conn.cursor()
        # realized_revenues: on-chain USDC payments received and reconciled
        cursor.execute(
            """
            SELECT COALESCE(SUM(amount_usdc), 0.0), COUNT(*), MAX(realized_at)
            FROM realized_revenues
            WHERE is_simulated = 0
            """
        )
        row = cursor.fetchone()
        return {
            "realized_usdc": float(row[0] or 0.0),
            "realized_tx_count": int(row[1] or 0),
            "last_realized_at": row[2],
        }




