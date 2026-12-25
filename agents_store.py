"""Multi-agent registry: each agent has id, budget, permissions, mock wallet."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional

from config import config
from database import assert_sql_identifier, get_db, log_audit
from finance import get_finance_adapter

DEFAULT_AGENT_ID = "conway-01"
DEFAULT_PERMISSIONS = {
    "can_transfer": True,
    "can_create_tasks": True,
    "can_withdraw_profit": True,
}


def ensure_agents_schema(cursor) -> None:
    try:
        has_pt = cursor.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='platform_treasury'"
        ).fetchone()
        if has_pt:
            agent_cols = {r[1] for r in cursor.execute("PRAGMA table_info(agents)").fetchall()}
            task_cols = {r[1] for r in cursor.execute("PRAGMA table_info(tasks)").fetchall()}
            tx_cols = {r[1] for r in cursor.execute("PRAGMA table_info(transactions)").fetchall()}
            pt_cnt = cursor.execute("SELECT COUNT(*) FROM platform_treasury WHERE id = 1").fetchone()[0]
            if (
                "bucket_operational" in agent_cols
                and "agent_gross_usd" in task_cols
                and "agent_id" in tx_cols
                and pt_cnt >= 1
            ):
                return
    except Exception as exc:
        import logging
        logging.getLogger("agents_store").debug("ensure_agents_schema fast-path skipped: %s", exc)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS agents (
            agent_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            status TEXT DEFAULT 'ALIVE',
            energy REAL DEFAULT 100.0,
            sol_balance REAL DEFAULT 2.50,
            usdc_balance REAL DEFAULT 50.00,
            total_spent REAL DEFAULT 0.0,
            compute_spent REAL DEFAULT 0.0,
            transfer_spent REAL DEFAULT 0.0,
            gas_spent REAL DEFAULT 0.0,
            total_revenue REAL DEFAULT 0.0,
            total_margin REAL DEFAULT 0.0,
            bucket_operational REAL DEFAULT 0.0,
            bucket_reserve REAL DEFAULT 0.0,
            bucket_agent_profit REAL DEFAULT 0.0,
            total_agent_withdrawn REAL DEFAULT 0.0,
            public_key TEXT DEFAULT '',
            permissions_json TEXT DEFAULT '{}',
            budget_daily_usd REAL DEFAULT 10.0,
            budget_hourly_usd REAL DEFAULT 3.0,
            budget_per_tx_usd REAL DEFAULT 5.0,
            is_paused INTEGER DEFAULT 0,
            is_killed INTEGER DEFAULT 0,
            is_default INTEGER DEFAULT 0,
            created_at REAL,
            updated_at REAL
        );
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_treasury (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            usdc_balance REAL DEFAULT 0.0,
            total_earned REAL DEFAULT 0.0,
            total_withdrawn REAL DEFAULT 0.0,
            updated_at REAL
        );
        """
    )
    cursor.execute("SELECT COUNT(*) FROM platform_treasury WHERE id = 1")
    if cursor.fetchone()[0] == 0:
        cursor.execute(
            "INSERT INTO platform_treasury (id, usdc_balance, total_earned, total_withdrawn, updated_at) VALUES (1, 0, 0, 0, ?)",
            (time.time(),),
        )

        # Legacy tables must exist before we ALTER them. Historically these were
    # created by database.init_db() (which may never run if the app is imported
    # without boot), so we create them here as IF NOT EXISTS for self-containment.
    # This prevents `no such table: tasks` when agents_store is loaded in isolation.
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS tasks ("
        "id TEXT PRIMARY KEY, title TEXT, status TEXT DEFAULT 'PENDING', "
        "total_estimated_cost REAL DEFAULT 0.0, total_actual_cost REAL DEFAULT 0.0, "
        "created_at REAL, completed_at REAL)"
    )
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS transactions ("
        "id TEXT PRIMARY KEY, tx_hash TEXT, tx_type TEXT, amount REAL, recipient TEXT, "
        "token TEXT DEFAULT 'USDC', status TEXT DEFAULT 'PENDING_APPROVAL', timestamp REAL, "
        "approved_by_human INTEGER DEFAULT 0, task_step_id TEXT, locked_amount REAL)"
    )
    # task / tx agent_id columns
    cursor.execute("PRAGMA table_info(tasks)")
    task_cols = [r[1] for r in cursor.fetchall()]
    if "agent_id" not in task_cols:
        cursor.execute(f"ALTER TABLE tasks ADD COLUMN agent_id TEXT DEFAULT '{DEFAULT_AGENT_ID}'")
    if "platform_fee_usd" not in task_cols:
        cursor.execute("ALTER TABLE tasks ADD COLUMN platform_fee_usd REAL DEFAULT 0.0")
    if "agent_gross_usd" not in task_cols:
        cursor.execute("ALTER TABLE tasks ADD COLUMN agent_gross_usd REAL DEFAULT 0.0")

    cursor.execute("PRAGMA table_info(transactions)")
    tx_cols = [r[1] for r in cursor.fetchall()]
    if "agent_id" not in tx_cols:
        cursor.execute(f"ALTER TABLE transactions ADD COLUMN agent_id TEXT DEFAULT '{DEFAULT_AGENT_ID}'")

    cursor.execute("PRAGMA table_info(economy_ledger)")
    # economy_ledger may not exist yet
    try:
        ledger_cols = [r[1] for r in cursor.fetchall()]
    except Exception:
        ledger_cols = []
    if ledger_cols and "agent_id" not in ledger_cols:
        cursor.execute(f"ALTER TABLE economy_ledger ADD COLUMN agent_id TEXT DEFAULT '{DEFAULT_AGENT_ID}'")


def _row_to_agent(row) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["permissions"] = json.loads(d.get("permissions_json") or "{}")
    except json.JSONDecodeError:
        d["permissions"] = dict(DEFAULT_PERMISSIONS)
    # Back-compat aliases used by status / economy UI
    d["bucket_owner_profit"] = float(d.get("bucket_agent_profit") or 0.0)
    d["total_owner_withdrawn"] = float(d.get("total_agent_withdrawn") or 0.0)
    d["agent_name"] = d.get("name")
    return d


def _current_wallet_pubkey() -> str:
    """Resolve the agent's REAL wallet address for the active network.

    On mainnet this is the remote signer's public key (the only wallet that can
    actually spend), NOT the mock/devnet default. Seeding or reconciling with
    the devnet address while the finance backend points at mainnet makes the
    dashboard/payments advertise a wallet that holds no funds — a real money
    risk (e.g. a client paying the advertised address sends funds to a
    keypair the agent cannot sign for).
    """
    network = (config.NETWORK or "").strip().lower()
    if "mainnet" in network:
        try:
            from config import config as _cfg
            from security.wallet_registry import _valid_pubkey
            pk = (_cfg.MAINNET_SIGNER_PUBKEY or "").strip()
            if pk:
                if _valid_pubkey(pk):
                    return pk
                return ""
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        # Fail-safe: ask the finance adapter (RemoteSignerClient) — never the
        # devnet constant — when on mainnet.
        try:
            adapter = get_finance_adapter()
            w = adapter.make_mock_wallet_address(DEFAULT_AGENT_ID, config.AGENT_NAME)
            return w
        except Exception:
            # Absolute last resort: still derive the mainnet signer address
            # statically (from config) instead of hardcoding a devnet key.
            from security.remote_signer import RemoteSignerClient
            return RemoteSignerClient().get_public_key()
    # Devnet / mock: the well-known devnet identity remains the seed default.
    return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"


def seed_default_agent_if_needed(cursor) -> None:
    from security.wallet_registry import _valid_pubkey, ensure_wallets_schema
    ensure_wallets_schema(cursor)

    cursor.execute("SELECT COUNT(*) FROM agents")
    if cursor.fetchone()[0] > 0:
        try:
            wanted = _current_wallet_pubkey()
            if wanted and _valid_pubkey(wanted) and "mainnet" in (config.NETWORK or "").lower():
                cur_agent_pk = cursor.execute("SELECT public_key FROM agents WHERE is_default = 1").fetchone()
                cur_state_pk = cursor.execute("SELECT public_key FROM agent_state WHERE id = 1").fetchone()
                cur_wallet_pk = cursor.execute(
                    "SELECT public_key FROM agent_wallets WHERE agent_id = ? AND is_primary = 1",
                    (DEFAULT_AGENT_ID,),
                ).fetchone()
                if (
                    cur_agent_pk and cur_agent_pk[0] == wanted
                    and (not cur_state_pk or cur_state_pk[0] == wanted)
                    and cur_wallet_pk and cur_wallet_pk[0] == wanted
                ):
                    return
                now = time.time()
                cursor.execute(
                    "UPDATE agents SET public_key = ?, updated_at = ? WHERE is_default = 1",
                    (wanted, now),
                )
                cursor.execute(
                    "UPDATE agent_state SET public_key = ?, updated_at = ? WHERE id = 1",
                    (wanted, now),
                )
                cursor.execute("UPDATE agent_wallets SET is_primary = 0 WHERE agent_id = ?", (DEFAULT_AGENT_ID,))
                row = cursor.execute(
                    "SELECT id FROM agent_wallets WHERE agent_id = ? AND public_key = ?",
                    (DEFAULT_AGENT_ID, wanted),
                ).fetchone()
                if row:
                    cursor.execute(
                        "UPDATE agent_wallets SET is_primary = 1 WHERE id = ?",
                        (row[0],),
                    )
                else:
                    row_self = cursor.execute(
                        "SELECT id FROM agent_wallets WHERE agent_id = ? AND label = 'self-owned'",
                        (DEFAULT_AGENT_ID,),
                    ).fetchone()
                    if row_self:
                        cursor.execute(
                            "UPDATE agent_wallets SET public_key = ?, is_primary = 1 WHERE id = ?",
                            (wanted, row_self[0]),
                        )
                    else:
                        cursor.execute(
                            "INSERT INTO agent_wallets (agent_id, label, public_key, is_primary, created_at) "
                            "VALUES (?, 'self-owned', ?, 1, ?)",
                            (DEFAULT_AGENT_ID, wanted, now),
                        )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        return

    # Use the network-correct public key for seeding.
    # We must NOT call get_finance_adapter() here because SolanaAdapter requires
    # SECURITY_KEYPAIR_PATH to be set (fail-closed security contract), which is
    # not available at DB initialization time. _current_wallet_pubkey() handles
    # both paths (config-first on mainnet, well-known devnet key otherwise).
    public_key = _current_wallet_pubkey()

    # Prefer balances from legacy agent_state if present
    cursor.execute("SELECT * FROM agent_state ORDER BY id DESC LIMIT 1")
    legacy = cursor.fetchone()
    legacy_d = dict(legacy) if legacy else {}
    now = time.time()
    cursor.execute(
        """
        INSERT INTO agents (
            agent_id, name, status, energy, sol_balance, usdc_balance,
            total_spent, compute_spent, transfer_spent, gas_spent, total_revenue,
            total_margin, bucket_operational, bucket_reserve, bucket_agent_profit,
            total_agent_withdrawn, public_key, permissions_json,
            budget_daily_usd, budget_hourly_usd, budget_per_tx_usd,
            is_paused, is_killed, is_default, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (
            DEFAULT_AGENT_ID,
            legacy_d.get("agent_name") or config.AGENT_NAME,
            legacy_d.get("status") or "ALIVE",
            float(legacy_d.get("energy") or config.INITIAL_ENERGY),
            float(legacy_d.get("sol_balance") or config.INITIAL_SOL_BALANCE),
            float(legacy_d.get("usdc_balance") or config.INITIAL_USDC_BALANCE),
            float(legacy_d.get("total_spent") or 0.0),
            float(legacy_d.get("compute_spent") or 0.0),
            float(legacy_d.get("transfer_spent") or 0.0),
            float(legacy_d.get("gas_spent") or 0.0),
            float(legacy_d.get("total_revenue") or 0.0),
            float(legacy_d.get("total_margin") or 0.0),
            float(legacy_d.get("bucket_operational") or 0.0),
            float(legacy_d.get("bucket_reserve") or 0.0),
            float(legacy_d.get("bucket_owner_profit") or 0.0),
            float(legacy_d.get("total_owner_withdrawn") or 0.0),
            legacy_d.get("public_key") or public_key,
            json.dumps(DEFAULT_PERMISSIONS),
            float(config.DAILY_LIMIT_USD),
            float(config.HOURLY_LIMIT_USD),
            float(config.PER_TX_LIMIT_USD),
            int(legacy_d.get("is_paused") or 0),
            int(legacy_d.get("is_killed") or 0),
            now,
            now,
        ),
    )


def sync_agent_to_legacy_state(agent: Dict[str, Any]) -> None:
    """Keep agent_state id=1 mirrored for default agent (legacy wallet SQL paths)."""
    if not agent.get("is_default") and agent.get("agent_id") != DEFAULT_AGENT_ID:
        return
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM agent_state")
        if cursor.fetchone()[0] == 0:
            return
        cursor.execute(
            """
            UPDATE agent_state SET
                agent_name = ?, status = ?, energy = ?, sol_balance = ?, usdc_balance = ?,
                total_spent = ?, compute_spent = ?, transfer_spent = ?, gas_spent = ?,
                total_revenue = ?, public_key = ?, is_paused = ?, is_killed = ?,
                bucket_operational = ?, bucket_reserve = ?, bucket_owner_profit = ?,
                total_margin = ?, total_owner_withdrawn = ?, updated_at = ?
            WHERE id = 1
            """,
            (
                agent.get("name"),
                agent.get("status"),
                agent.get("energy"),
                agent.get("sol_balance"),
                agent.get("usdc_balance"),
                agent.get("total_spent"),
                agent.get("compute_spent"),
                agent.get("transfer_spent"),
                agent.get("gas_spent"),
                agent.get("total_revenue"),
                agent.get("public_key"),
                agent.get("is_paused"),
                agent.get("is_killed"),
                agent.get("bucket_operational"),
                agent.get("bucket_reserve"),
                agent.get("bucket_agent_profit"),
                agent.get("total_margin"),
                agent.get("total_agent_withdrawn"),
                time.time(),
            ),
        )
        conn.commit()


def list_agents() -> List[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        seed_default_agent_if_needed(cursor)
        if getattr(conn, "in_transaction", False):
            conn.commit()
        cursor.execute("SELECT * FROM agents ORDER BY is_default DESC, created_at ASC")
        return [_row_to_agent(r) for r in cursor.fetchall()]


def get_agent(agent_id: Optional[str] = None) -> Dict[str, Any]:
    aid = agent_id or DEFAULT_AGENT_ID
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        seed_default_agent_if_needed(cursor)
        if getattr(conn, "in_transaction", False):
            conn.commit()
        cursor.execute("SELECT * FROM agents WHERE agent_id = ?", (aid,))
        row = cursor.fetchone()
        if not row and aid == DEFAULT_AGENT_ID:
            cursor.execute("SELECT * FROM agents WHERE is_default = 1 LIMIT 1")
            row = cursor.fetchone()
        if not row:
            raise KeyError(f"Agent {aid} not found.")
        return _row_to_agent(row)


def update_agent(agent_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    if not updates:
        return get_agent(agent_id)
    # Map legacy aliases
    mapped = dict(updates)
    if "bucket_owner_profit" in mapped and "bucket_agent_profit" not in mapped:
        mapped["bucket_agent_profit"] = mapped.pop("bucket_owner_profit")
    if "total_owner_withdrawn" in mapped and "total_agent_withdrawn" not in mapped:
        mapped["total_agent_withdrawn"] = mapped.pop("total_owner_withdrawn")
    if "agent_name" in mapped and "name" not in mapped:
        mapped["name"] = mapped.pop("agent_name")
    if "permissions" in mapped:
        mapped["permissions_json"] = json.dumps(mapped.pop("permissions"))

    allowed = {
        "name", "status", "energy", "sol_balance", "usdc_balance", "total_spent",
        "compute_spent", "transfer_spent", "gas_spent", "total_revenue", "total_margin",
        "bucket_operational", "bucket_reserve", "bucket_agent_profit", "total_agent_withdrawn",
        "public_key", "permissions_json", "budget_daily_usd", "budget_hourly_usd",
        "budget_per_tx_usd", "is_paused", "is_killed",
    }
    fields = {k: v for k, v in mapped.items() if k in allowed}
    if not fields:
        return get_agent(agent_id)

    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        sets = ", ".join(f"{assert_sql_identifier(k, allowed)} = ?" for k in fields.keys())
        values = list(fields.values()) + [time.time(), agent_id]
        cursor.execute(f"UPDATE agents SET {sets}, updated_at = ? WHERE agent_id = ?", values)
        if cursor.rowcount == 0:
            raise KeyError(f"Agent {agent_id} not found.")
        conn.commit()

    agent = get_agent(agent_id)
    sync_agent_to_legacy_state(agent)
    return agent


def create_agent(
    name: str,
    *,
    budget_daily_usd: Optional[float] = None,
    budget_hourly_usd: Optional[float] = None,
    budget_per_tx_usd: Optional[float] = None,
    permissions: Optional[Dict[str, Any]] = None,
    initial_usdc: Optional[float] = None,
) -> Dict[str, Any]:
    agent_id = f"agent_{uuid.uuid4().hex[:8]}"
    adapter = get_finance_adapter()
    if adapter.is_real_money:
        raise RuntimeError("Real agent wallet creation refused at this phase. Use MockLedger.")
    public_key = adapter.make_mock_wallet_address(agent_id, name)
    now = time.time()
    perms = permissions or dict(DEFAULT_PERMISSIONS)
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        seed_default_agent_if_needed(cursor)
        cursor.execute(
            """
            INSERT INTO agents (
                agent_id, name, status, energy, sol_balance, usdc_balance,
                total_spent, compute_spent, transfer_spent, gas_spent, total_revenue,
                total_margin, bucket_operational, bucket_reserve, bucket_agent_profit,
                total_agent_withdrawn, public_key, permissions_json,
                budget_daily_usd, budget_hourly_usd, budget_per_tx_usd,
                is_paused, is_killed, is_default, created_at, updated_at
            ) VALUES (?, ?, 'ALIVE', ?, ?, ?, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?)
            """,
            (
                agent_id,
                name,
                config.INITIAL_ENERGY,
                config.INITIAL_SOL_BALANCE,
                float(initial_usdc if initial_usdc is not None else config.INITIAL_USDC_BALANCE),
                public_key,
                json.dumps(perms),
                float(budget_daily_usd if budget_daily_usd is not None else config.DAILY_LIMIT_USD),
                float(budget_hourly_usd if budget_hourly_usd is not None else config.HOURLY_LIMIT_USD),
                float(budget_per_tx_usd if budget_per_tx_usd is not None else config.PER_TX_LIMIT_USD),
                now,
                now,
            ),
        )
        conn.commit()
    log_audit(
        "AGENT_CREATED",
        "INFO",
        f"Agent {agent_id} ({name}) created with mock wallet.",
        details={"agent_id": agent_id, "public_key": public_key, "backend": adapter.kind.value},
    )
    return get_agent(agent_id)


def get_platform_treasury() -> Dict[str, Any]:
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        conn.commit()
        cursor.execute("SELECT * FROM platform_treasury WHERE id = 1")
        row = cursor.fetchone()
        return dict(row) if row else {"usdc_balance": 0.0, "total_earned": 0.0, "total_withdrawn": 0.0}


def credit_platform_fee(amount: float) -> None:
    amt = round(max(0.0, float(amount)), 4)
    if amt <= 0:
        return
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        # Atomic increment — no read-modify-write race (A3 fix)
        cursor.execute(
            """
            UPDATE platform_treasury
            SET usdc_balance = usdc_balance + ?,
                total_earned = total_earned + ?,
                updated_at = ?
            WHERE id = 1
            """,
            (amt, amt, time.time()),
        )
        conn.commit()
