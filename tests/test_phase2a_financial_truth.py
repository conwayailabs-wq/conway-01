"""
tests/test_phase2a_financial_truth.py
=====================================
Phase 2A — auditoria de fronteiras de dinheiro (itens C-01..C-05, B, D-1).

Cobertura exigida:
  1. C-03: economist_pnl / economist_day_close contam a receita UMA vez só
     (invoice_payments RECONCILED é a única fonte; realized_revenues é
     espelho de auditoria e NÃO é somado ao PnL).
  2. B/C-04: realized_at canônico ISO-8601 UTC — migração idempotente cobre
     formato legado (unix epoch) e variantes ISO (T/Z/fração); sem perda de
     registros; janela temporal de 7d compara corretamente após a migração.
  3. C-02c: release_task_budget só contabiliza lucro sobre receita
     LIQUIDADA (realized_revenues vinculado à tarefa); receita esperada /
     fatura paga mas não liquidada NÃO vira lucro.
  4. C-02a: get_treasury_status()["network"] reflete config.NETWORK.
  5. C-01/D-1: equação do orçamento disponível exclui profit_retained;
     engine (fail-closed) x dashboard (info + flag de staleness) batem no
     cenário fresh e divergem documentadamente no stale.
  6. C-05: TUNABLE_BOUNDS é a fonte da verdade do comentário do self_improve.

Hermetic: temp DB (tests/conftest.py), sem rede, sem dinheiro real.
"""
from __future__ import annotations

import inspect
import re
import time
import uuid

import pytest

from config import config
from database import get_db, init_db
from agents_store import DEFAULT_AGENT_ID
from agent_core.income_learner import collect_revenue_attribution
from economic_core.economist import (
    _realized_revenues_usdc,
    economist_day_close,
    economist_pnl,
)
from economic_core.spend import ensure_spend_schema
from policy.engine import (
    authorize_and_lock_task,
    get_available_operating_budget,
    get_treasury_status,
    release_task_budget,
)
from policy.models import AuthorizationStatus

_CANONICAL_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def _reset_policy_treasury():
    """Mirror of tests/test_policy_engine._reset_policy_and_treasury with an
    explicit virtual_seed so the derived available budget is non-trivial."""
    init_db()
    with get_db() as conn:
        conn.execute("DELETE FROM economic_policies")
        conn.execute("DELETE FROM treasury_allocations")
        conn.execute("DELETE FROM task_authorizations")
        conn.execute(
            """
            INSERT INTO economic_policies (
                policy_id, autonomy_level, min_margin_percent,
                max_task_budget_base_units, daily_spending_limit_base_units,
                min_operating_reserve_base_units, updated_at
            ) VALUES ('default_policy', 2, 0.10, 50000000, 100000000, 100000000, ?)
            """,
            (time.time(),),
        )
        conn.execute(
            """
            INSERT INTO treasury_allocations (
                id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
                unallocated_onchain_funds_bu, operating_reserve_bu,
                profit_retained_bu, operating_budget_bu, committed_funds_bu,
                updated_at
            ) VALUES ('default_treasury', 500000000, 500000000, 0, 0,
                      100000000, 0, 400000000, 0, ?)
            """,
            (time.time(),),
        )
        conn.execute("UPDATE agent_state SET status = 'ALIVE', is_paused = 0")
        conn.commit()


def _fresh_money_tables():
    """Init schemas and clear the money tables this file seeds."""
    init_db()
    with get_db() as conn:
        ensure_spend_schema(conn.cursor())
        for table in ("unified_spend_ledger", "autonomy_kv",
                      "invoice_payments", "realized_revenues",
                      "invoices", "tasks"):
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()


@pytest.fixture(autouse=True)
def _setup():
    _reset_policy_treasury()
    _fresh_money_tables()
    yield


def _seed_reconciled_payment(usdc: float, sig: str) -> None:
    """One RECONCILED USDC invoice payment (amount in base units)."""
    now = time.time()
    amount_base_units = int(round(usdc * 1_000_000))
    with get_db() as conn:
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   payment_asset, expected_amount_base_units
               ) VALUES ('inv_e2', ?, 'USDC', 'PAID', ?, 'USDC', ?)
               ON CONFLICT(invoice_id) DO NOTHING""",
            (usdc, now, amount_base_units),
        )
        conn.execute(
            "INSERT INTO invoice_payments (payment_id, invoice_id, signature,"
            " amount_base_units, mint, sender, recipient, slot, status,"
            " detected_at, finalized_at, reconciliation_status, error_code,"
            " error_message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"pay_{sig}", "inv_e2", sig,
                amount_base_units, "USDC",
                "senderX", "recipientY", 1, "CONFIRMED",
                now, now, "RECONCILED", None, None,
            ),
        )
        conn.commit()


def _seed_realized_row(usdc: float, sig: str, invoice_id: str = "inv_e2",
                       realized_at: str | None = None) -> None:
    """One realized_revenues mirror row (optional explicit realized_at)."""
    cols = "id, invoice_id, signature, amount_base_units, amount_usdc"
    vals = "?, ?, ?, ?, ?"
    params: list = [f"rr_{sig}", invoice_id, sig,
                    int(round(usdc * 1_000_000)), usdc]
    if realized_at is not None:
        cols += ", realized_at"
        vals += ", ?"
        params.append(realized_at)
    with get_db() as conn:
        # These audit fixtures are USDC rows. Link each row to explicit
        # invoice-asset evidence because accounting now rejects orphan/mixed-asset
        # revenue records from USD totals.
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   payment_asset, expected_amount_base_units
               ) VALUES (?, ?, 'USDC', 'PAID', ?, 'USDC', ?)
               ON CONFLICT(invoice_id) DO NOTHING""",
            (invoice_id, usdc, time.time(), int(round(usdc * 1_000_000))),
        )
        conn.execute(
            f"INSERT INTO realized_revenues ({cols}) VALUES ({vals})", params
        )
        conn.commit()


def _seed_paid_invoice_only(task_id: str, usdc: float) -> str:
    """PAID invoice linked to the task, WITHOUT any realized_revenues row —
    i.e. payment exists but is not liquidated yet (C-02c negative case)."""
    invoice_id = f"invunpaid_{task_id}"
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO invoices (invoice_id, task_id, amount, status,"
            " created_at, paid_at) VALUES (?, ?, ?, 'PAID', ?, ?)",
            (invoice_id, task_id, usdc, now, now),
        )
        conn.commit()
    return invoice_id


def _seed_liquidated_revenue(task_id: str, usdc: float) -> None:
    """C-02c chain: PAID invoice linked to the task + realized_revenues row."""
    invoice_id = f"inv_{task_id}"
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO invoices (invoice_id, task_id, amount, status,"
            " created_at, paid_at) VALUES (?, ?, ?, 'PAID', ?, ?)",
            (invoice_id, task_id, usdc, now, now),
        )
        conn.execute(
            "INSERT INTO realized_revenues (id, invoice_id, signature,"
            " amount_base_units, amount_usdc) VALUES (?, ?, ?, ?, ?)",
            (f"rr_{task_id}", invoice_id, f"sig_{task_id}",
             int(round(usdc * 1_000_000)), usdc),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# 1. C-03 — single truth: PnL never double-counts a settled payment
# ---------------------------------------------------------------------------

def test_economist_revenue_counted_once_when_both_tables_hold_same_payment():
    """Same payment present in invoice_payments (RECONCILED) AND mirrored in
    realized_revenues must appear ONCE in the PnL, not twice (C-03)."""
    _seed_reconciled_payment(0.10, "sig_c3")
    _seed_realized_row(0.10, "sig_c3")  # audit mirror of the SAME payment

    pnl = economist_pnl(days=7)
    assert pnl["revenue_usdc"] == pytest.approx(0.10)  # not 0.20

    close = economist_day_close()
    assert close["revenue_usdc"] == pytest.approx(0.10)  # not 0.20

    # Audit mirror stays readable and intact (C-03: table kept, never summed).
    assert _realized_revenues_usdc(time.time() - 7 * 86400) == pytest.approx(0.10)
    with get_db() as conn:
        n = conn.execute("SELECT COUNT(*) AS n FROM realized_revenues").fetchone()["n"]
    assert n == 1


def test_non_usdc_realized_row_cannot_inflate_treasury_profit():
    """A legacy SOL row in realized_revenues must not be read as USDC profit."""
    task_id = f"t_sol_{uuid.uuid4().hex}"
    auth = authorize_and_lock_task(task_id, None, 10.0, 20.0)
    assert auth.status == AuthorizationStatus.AUTHORIZED

    now = time.time()
    with get_db() as conn:
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, task_id, amount, currency, status, created_at,
                   payment_asset, expected_amount_base_units
               ) VALUES (?, ?, 2.0, 'SOL', 'PAID', ?, 'SOL', 2000000000)""",
            (f"inv_sol_{task_id}", task_id, now),
        )
        # Simulate a legacy misclassification: 2 SOL was converted to 2,000
        # "USDC" by dividing lamports by 1e6. The release path must ignore it.
        conn.execute(
            """INSERT INTO realized_revenues (
                   id, invoice_id, signature, amount_base_units, amount_usdc, is_simulated
               ) VALUES (?, ?, ?, ?, ?, 0)""",
            (f"rr_sol_{task_id}", f"inv_sol_{task_id}", f"sig_sol_{task_id}", 2000000000, 2000.0),
        )
        conn.commit()

    release_task_budget(task_id, 8.0, 20.0)
    with get_db() as conn:
        treasury = conn.execute("SELECT profit_retained_bu FROM treasury_allocations").fetchone()
    assert treasury["profit_retained_bu"] == -8_000_000


def test_economy_revenue_writer_rejects_sol_lamports_for_usdc_buckets():
    """A reconciled SOL row cannot be booked into USDC balances or revenues."""
    from economy import record_realized_revenue_from_reconciled_payment

    now = time.time()
    with get_db() as conn:
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   payment_asset, expected_amount_base_units
               ) VALUES ('inv_writer_sol', 2.0, 'SOL', 'PAID', ?, 'SOL', 2000000000)""",
            (now,),
        )
        conn.execute(
            """INSERT INTO invoice_payments (
                   payment_id, invoice_id, signature, amount_base_units, mint,
                   status, detected_at, finalized_at, reconciliation_status
               ) VALUES ('pay_writer_sol', 'inv_writer_sol', 'sig_writer_sol',
                         2000000000, 'SOL', 'EXACT', ?, ?, 'RECONCILED')""",
            (now, now),
        )
        conn.commit()

    assert record_realized_revenue_from_reconciled_payment(
        "inv_writer_sol", "sig_writer_sol"
    ) is False
    with get_db() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM realized_revenues WHERE invoice_id = 'inv_writer_sol'"
        ).fetchone()[0]
    assert count == 0


# ---------------------------------------------------------------------------
# 2. B/C-04 — realized_at canonical format: migration + window correctness
# ---------------------------------------------------------------------------

def test_realized_at_mixed_formats_normalized_idempotently():
    """Legacy unix epoch + ISO 'T'/'Z'/fraction variants are normalized to
    canonical ISO-8601 UTC on init_db; row count preserved; rerun is a no-op;
    the 7d window then only includes recent rows."""
    legacy_unix = str(time.time() - 10 * 86400)          # legacy writer
    now_iso = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    iso_tz_frac = now_iso.replace(" ", "T") + ".123Z"    # ISO variant

    _seed_realized_row(5.0, "sig_old", invoice_id="inv_old",
                       realized_at=legacy_unix)
    _seed_realized_row(0.01, "sig_new", invoice_id="inv_new",
                       realized_at=now_iso)
    _seed_realized_row(0.02, "sig_tz", invoice_id="inv_tz",
                       realized_at=iso_tz_frac)

    init_db()  # runs the C-04 normalization migration

    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, realized_at FROM realized_revenues ORDER BY id"
        ).fetchall()
    got = {row["id"]: row["realized_at"] for row in rows}

    # Non-destructive: every record survives.
    assert len(got) == 3
    # Canonical format on every row (deterministic fixed-width comparison).
    for value in got.values():
        assert _CANONICAL_RE.match(value), f"non-canonical realized_at: {value!r}"
    # Chronological ordering is lexicographic after normalization.
    assert got["rr_sig_old"] < got["rr_sig_new"]
    assert got["rr_sig_new"] == got["rr_sig_tz"]  # same second, truncated

    # Idempotent: a second run changes nothing.
    snapshot = dict(got)
    init_db()
    with get_db() as conn:
        again = {row["id"]: row["realized_at"] for row in conn.execute(
            "SELECT id, realized_at FROM realized_revenues"
        ).fetchall()}
    assert again == snapshot

    # Window correctness: the 10-day-old legacy row is excluded from the 7d
    # window by BOTH readers (income_learner attribution + audit helper).
    attrib = collect_revenue_attribution(DEFAULT_AGENT_ID,
                                         window_seconds=7 * 86400.0)
    assert attrib["realized"]["total_usdc"] == pytest.approx(0.03)  # 0.01+0.02
    assert attrib["realized"]["count"] == 2
    assert _realized_revenues_usdc(time.time() - 7 * 86400) == pytest.approx(0.03)
    # Full history (audit) still sees all rows — nothing was lost.
    assert _realized_revenues_usdc(0.0) == pytest.approx(5.03)


# ---------------------------------------------------------------------------
# 3. C-02c — release_task_budget: profit only from LIQUIDATED revenue
# ---------------------------------------------------------------------------

def test_release_counts_liquidated_revenue_only():
    """Settled chain (invoice PAID + realized_revenues) => profit counted once."""
    task_id = f"t_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, None, 10.0, 20.0)
    assert res.status == AuthorizationStatus.AUTHORIZED
    _seed_liquidated_revenue(task_id, 20.0)

    release_task_budget(task_id, 8.0, 20.0)

    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
    # Profit = liquidated $20 - actual cost $8 = $12 (in base units).
    assert t["profit_retained_bu"] == 12_000_000
    assert t["committed_funds_bu"] == 0
    assert t["operating_budget_bu"] == 392_000_000  # 400 - 10 locked + 2 unused


def test_release_ignores_paid_but_unliquidated_invoice():
    """Invoice PAID but NO realized_revenues row (settlement not liquidated):
    the expected $20 must NOT become profit — only the realized cost shows."""
    task_id = f"t_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, None, 10.0, 20.0)
    assert res.status == AuthorizationStatus.AUTHORIZED
    _seed_paid_invoice_only(task_id, 20.0)

    release_task_budget(task_id, 8.0, 20.0)  # 20 = expected, informational

    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
    # Revenue side = 0 (unliquidated) => profit = -cost (honest loss).
    assert t["profit_retained_bu"] == -8_000_000
    assert t["committed_funds_bu"] == 0
    assert t["operating_budget_bu"] == 392_000_000


def test_release_without_any_invoice_is_a_pure_cost():
    """No invoice at all (internal task): expected revenue argument is never
    trusted — profit = -actual cost regardless of what the caller passes."""
    task_id = f"t_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, None, 10.0, 0.0)
    assert res.status == AuthorizationStatus.AUTHORIZED

    release_task_budget(task_id, 4.0, 0.0)

    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
    assert t["profit_retained_bu"] == -4_000_000


# ---------------------------------------------------------------------------
# 4. C-02a — dashboard network follows configuration
# ---------------------------------------------------------------------------

def test_treasury_status_network_follows_config(monkeypatch):
    status = get_treasury_status()
    assert status["network"] == "solana-devnet"  # hermetic baseline (conftest)

    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    status2 = get_treasury_status()
    assert status2["network"] == "solana-mainnet"  # no hardcoded devnet (C-02a)


# ---------------------------------------------------------------------------
# 5. C-01 / D-1 — available budget: equation truth vs dashboard display
# ---------------------------------------------------------------------------

def test_available_budget_excludes_retained_profit_and_matches_status():
    """Fresh scenario: engine equation == dashboard-derived value, and a jump
    in profit_retained (or total_balance) never changes the available budget
    (C-01: profit/total are informational, not equation inputs)."""
    avail_before = get_available_operating_budget()
    # (on_chain 0 + seed 500) - reserve 100 - committed 0 = 400 USDC.
    assert avail_before == 400_000_000

    with get_db() as conn:
        conn.execute(
            "UPDATE treasury_allocations SET profit_retained_bu = 50000000, "
            "total_balance_bu = 999000000, updated_at = ?", (time.time(),)
        )
        conn.commit()

    avail_after = get_available_operating_budget()
    assert avail_after == avail_before  # neither profit nor total_balance counts

    status = get_treasury_status()
    assert status["is_stale"] is False
    # D-1 fresh: engine (BU) == dashboard (USDC) exactly.
    assert round(status["available_operating_budget_usdc"] * 1_000_000) == avail_after
    # C-02b informational labels visible without changing values:
    assert status["profit_retained_usdc"] == pytest.approx(50.0)
    assert status["total_balance_usdc"] == pytest.approx(999.0)


def test_stale_treasury_engine_fail_closed_vs_dashboard_flag():
    """Stale scenario (D-1): engine gates to 0 (fail-closed); dashboard keeps
    exposing the raw derived value but flags it STALE — the documented
    contract, pinned here so neither side drifts silently."""
    with get_db() as conn:
        conn.execute(
            "UPDATE treasury_allocations SET updated_at = ?", (time.time() - 600,)
        )
        conn.commit()

    assert get_available_operating_budget() == 0  # fail-closed (TTL breach)

    status = get_treasury_status()
    assert status["is_stale"] is True
    assert status["treasury_freshness"] == "STALE"
    assert status["staleness_seconds"] > 300
    # Raw derived value remains visible for observability (flagged, not zeroed).
    assert status["available_operating_budget_usdc"] == pytest.approx(400.0)


# ---------------------------------------------------------------------------
# 6. C-05 — self_improve comment must track TUNABLE_BOUNDS (source of truth)
# ---------------------------------------------------------------------------

def test_self_improve_hard_bound_comment_matches_bounds():
    from economic_core import self_improve

    assert self_improve.TUNABLE_BOUNDS["TRADING_MAX_PROPOSE_USDC"] == (0.05, 2.00)
    src = inspect.getsource(self_improve)
    # The stale "above 0.25" claim must stay gone (aligned to the real bound).
    assert "above 0.25" not in src
