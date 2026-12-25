"""Contract tests for scripts/backup_restore.py.

Every assertion here is a SAFETY property of a live-money agent's last line of
defence, not a formatting check:

  * a backup is only accepted when it is a *complete* agent database
    (``integrity_check`` ok + all core tables present) — a fragment must never
    be presented as a restore point;
  * a tampered restore point is refused (manifest SHA-256 mismatch);
  * restore is DRY-RUN by default and writes nothing;
  * ``--apply`` is refused without a matching operator token, and refused
    outright when no token is configured (fail-closed, like security/auth.py);
  * an applied restore always leaves a pre-restore snapshot behind, so the
    operation is reversible.

No network, no live DB: every database lives in ``tmp_path``.
"""
from __future__ import annotations

import json
import os
import sqlite3

import scripts.backup_restore as br


def _make_agent_db(path: str, audit_rows: int = 1) -> str:
    """A minimal but COMPLETE agent database (all core tables present)."""
    conn = sqlite3.connect(path)
    try:
        for table in br.CORE_TABLES:
            conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY)")
        for i in range(audit_rows):
            conn.execute("INSERT INTO audit_logs (id) VALUES (?)", (f"a{i}",))
        conn.commit()
    finally:
        conn.close()
    return path


def _row_count(path: str, table: str = "audit_logs") -> int:
    conn = sqlite3.connect(path)
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Backup: only complete databases become restore points
# ---------------------------------------------------------------------------

def test_backup_creates_a_verified_copy_with_a_hash_manifest(tmp_path):
    src = _make_agent_db(str(tmp_path / "live.db"))
    out = str(tmp_path / "backups")

    report = br.backup_db(src, out)

    assert report["ok"] is True, report
    assert os.path.isfile(report["backup"])
    assert br.inspect_db(report["backup"])["ok"] is True
    assert _row_count(report["backup"]) == 1

    manifest_path = report["backup"] + br.MANIFEST_SUFFIX
    assert manifest_path == report["manifest"] and os.path.isfile(manifest_path)
    manifest = json.loads(open(manifest_path, encoding="utf-8").read())
    assert manifest["sha256"] == report["sha256"] == br._sha256(report["backup"])
    assert manifest["integrity"] == "ok"
    assert manifest["source"] == src


def test_backup_refuses_a_database_missing_core_tables(tmp_path):
    """A fragment (e.g. a stray sqlite file) must never be advertised as a
    restore point — the operator would only discover the loss after a restore."""
    broken = str(tmp_path / "broken.db")
    conn = sqlite3.connect(broken)
    conn.execute("CREATE TABLE unrelated (id TEXT)")
    conn.commit()
    conn.close()

    report = br.backup_db(broken, str(tmp_path / "backups"))

    assert report["ok"] is False
    assert "failed verification" in report["error"]
    assert not os.path.exists(report["backup"]), "no unusable file may be left behind"


def test_backup_refuses_a_missing_source(tmp_path):
    report = br.backup_db(str(tmp_path / "nope.db"), str(tmp_path / "backups"))
    assert report["ok"] is False
    assert "not found" in report["error"]


def test_backup_name_carries_a_label(tmp_path):
    src = _make_agent_db(str(tmp_path / "live.db"))
    report = br.backup_db(src, str(tmp_path / "backups"), label="pre-upgrade")
    assert report["ok"] is True
    assert "pre-upgrade" in os.path.basename(report["backup"])


def test_list_backups_reports_newest_first_with_manifest_facts(tmp_path):
    src = _make_agent_db(str(tmp_path / "live.db"))
    out = str(tmp_path / "backups")
    first = br.backup_db(src, out, label="one")
    second = br.backup_db(src, out, label="two")
    assert first["ok"] and second["ok"]

    rows = br.list_backups(out)

    assert len(rows) == 2
    assert {r["label"] for r in rows} == {"one", "two"}
    assert all(r["manifest"] and r["sha256"] for r in rows)
    assert br.list_backups(str(tmp_path / "absent")) == []


# ---------------------------------------------------------------------------
# Verify: a tampered restore point is refused
# ---------------------------------------------------------------------------

def test_verify_accepts_a_fresh_backup(tmp_path):
    src = _make_agent_db(str(tmp_path / "live.db"))
    report = br.backup_db(src, str(tmp_path / "backups"))

    assert br.verify_backup(report["backup"])["ok"] is True


def test_verify_refuses_a_tampered_backup(tmp_path):
    """Nothing may be restored from a file whose bytes changed after the
    manifest was written (corruption, partial copy, or tampering)."""
    src = _make_agent_db(str(tmp_path / "live.db"))
    report = br.backup_db(src, str(tmp_path / "backups"))
    manifest_path = report["backup"] + br.MANIFEST_SUFFIX

    # Rewrite the recorded hash: the file on disk no longer matches.
    manifest = json.loads(open(manifest_path, encoding="utf-8").read())
    manifest["sha256"] = "0" * 64
    open(manifest_path, "w", encoding="utf-8").write(json.dumps(manifest))

    verification = br.verify_backup(report["backup"])

    assert verification["ok"] is False
    assert verification["hash_matches"] is False
    assert "does not match" in verification["error"]


def test_verify_refuses_a_backup_with_a_missing_core_table(tmp_path):
    path = _make_agent_db(str(tmp_path / "backup.db"))
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE audit_logs")
    conn.commit()
    conn.close()

    verification = br.verify_backup(path)

    assert verification["ok"] is False
    assert "audit_logs" in verification["inspection"]["core_tables_missing"]


# ---------------------------------------------------------------------------
# Operator gate: fail-closed
# ---------------------------------------------------------------------------

def test_operator_gate_is_fail_closed_when_no_token_is_configured(monkeypatch):
    """A deployment without OPERATOR_TOKEN must NOT be restorable by anyone
    who can run the script (same rule as security/auth.py)."""
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "")

    gate = br.operator_gate("anything")

    assert gate["ok"] is False
    assert "not configured" in gate["reason"]


def test_operator_gate_requires_and_compares_the_token(monkeypatch):
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "s3cret-token")

    assert br.operator_gate(None)["ok"] is False
    assert br.operator_gate("")["ok"] is False
    assert br.operator_gate("wrong")["ok"] is False
    assert "mismatch" in br.operator_gate("wrong")["reason"]
    assert br.operator_gate("s3cret-token")["ok"] is True


# ---------------------------------------------------------------------------
# Restore: dry-run by default, gated apply, always reversible
# ---------------------------------------------------------------------------

def test_restore_is_a_dry_run_by_default_and_writes_nothing(tmp_path, monkeypatch):
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "tok")
    target = _make_agent_db(str(tmp_path / "live.db"), audit_rows=5)
    candidate = str(tmp_path / "backup.db")
    _make_agent_db(candidate, audit_rows=1)
    before = br._sha256(target)

    report = br.restore_db(candidate, target, token="tok", apply=False,
                           out_dir=str(tmp_path / "backups"))

    assert report["ok"] is True
    assert report["dry_run"] is True
    assert report["applied"] is False
    assert report["pre_snapshot"] is None
    assert br._sha256(target) == before, "a dry run must not touch the live DB"
    assert not os.path.isdir(str(tmp_path / "backups"))


def test_restore_blocks_apply_without_a_token(tmp_path, monkeypatch):
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "tok")
    target = _make_agent_db(str(tmp_path / "live.db"), audit_rows=5)
    candidate = str(tmp_path / "backup.db")
    _make_agent_db(candidate, audit_rows=1)
    before = br._sha256(target)

    report = br.restore_db(candidate, target, token=None, apply=True,
                           out_dir=str(tmp_path / "backups"))

    assert report["ok"] is False
    assert report["applied"] is False
    assert report["blocked"]
    assert br._sha256(target) == before


def test_restore_blocks_apply_with_a_wrong_token(tmp_path, monkeypatch):
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "tok")
    target = _make_agent_db(str(tmp_path / "live.db"), audit_rows=5)
    candidate = str(tmp_path / "backup.db")
    _make_agent_db(candidate, audit_rows=1)
    before = br._sha256(target)

    report = br.restore_db(candidate, target, token="nope", apply=True,
                           out_dir=str(tmp_path / "backups"))

    assert report["ok"] is False
    assert "mismatch" in report["blocked"]
    assert br._sha256(target) == before


def test_restore_blocks_a_missing_or_invalid_candidate(tmp_path, monkeypatch):
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "tok")
    target = _make_agent_db(str(tmp_path / "live.db"))
    before = br._sha256(target)

    missing = br.restore_db(str(tmp_path / "ghost.db"), target, token="tok",
                            apply=True, out_dir=str(tmp_path / "backups"))
    assert missing["ok"] is False and "not found" in missing["blocked"]

    fragment = str(tmp_path / "fragment.db")
    conn = sqlite3.connect(fragment)
    conn.execute("CREATE TABLE unrelated (id TEXT)")
    conn.commit()
    conn.close()
    invalid = br.restore_db(fragment, target, token="tok", apply=True,
                            out_dir=str(tmp_path / "backups"))
    assert invalid["ok"] is False
    assert "failed verification" in invalid["blocked"]
    assert br._sha256(target) == before, "a refused restore must not write"

def test_restore_apply_replaces_the_state_and_always_leaves_a_snapshot(tmp_path, monkeypatch):
    """The applied path: content really changes AND the previous state is
    recoverable from the automatic pre-restore snapshot."""
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "tok")
    out = str(tmp_path / "backups")
    target = _make_agent_db(str(tmp_path / "live.db"), audit_rows=5)
    candidate = str(tmp_path / "backup.db")
    _make_agent_db(candidate, audit_rows=1)

    report = br.restore_db(candidate, target, token="tok", apply=True, out_dir=out)

    assert report["ok"] is True, report
    assert report["applied"] is True
    assert report["dry_run"] is False
    assert _row_count(target) == 1, "the candidate's state must be in place"
    assert report["after"]["ok"] is True

    # Reversibility: the snapshot holds the pre-restore state.
    assert report["pre_snapshot"] and os.path.isfile(report["pre_snapshot"])
    assert _row_count(report["pre_snapshot"]) == 5
    assert br.inspect_db(report["pre_snapshot"])["ok"] is True


def test_restore_targets_the_live_db_by_default(tmp_path, monkeypatch):
    """With no --db the restore must target the configured live database
    (CONWAY_DB_PATH in tests, data/conway_agent.db in production)."""
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "tok")
    live = _make_agent_db(str(tmp_path / "live.db"), audit_rows=3)
    monkeypatch.setattr(br, "live_db_path", lambda: live)
    candidate = str(tmp_path / "backup.db")
    _make_agent_db(candidate, audit_rows=2)

    report = br.restore_db(candidate, token="tok", apply=True,
                           out_dir=str(tmp_path / "backups"))

    assert report["ok"] is True
    assert report["target"] == live
    assert _row_count(live) == 2


# ---------------------------------------------------------------------------
# CLI surface
# ---------------------------------------------------------------------------

def test_cli_exit_codes_so_a_scheduler_notices_failures(tmp_path, monkeypatch, capsys):
    """0 = success, 1 = failure. A backup that silently exits 0 while failing
    is worse than no backup at all."""
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "tok")
    src = _make_agent_db(str(tmp_path / "live.db"))
    out = str(tmp_path / "backups")

    assert br.main(["backup", "--db", src, "--out", out]) == 0
    capsys.readouterr()  # discard the backup report before reading the listing
    assert br.main(["list", "--out", out]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 1

    # A missing source must fail loudly (exit 1), never pretend success.
    assert br.main(["backup", "--db", str(tmp_path / "ghost.db"),
                    "--out", out]) == 1

    failed_restore = br.main(["restore", str(tmp_path / "ghost.db"), "--db", src,
                              "--out", out, "--apply", "--token", "tok"])
    assert failed_restore == 1


def test_cli_restore_apply_without_apply_flag_is_still_a_dry_run(tmp_path,
                                                                monkeypatch):
    from config import config

    monkeypatch.setattr(config, "OPERATOR_TOKEN", "tok")
    target = _make_agent_db(str(tmp_path / "live.db"), audit_rows=4)
    candidate = str(tmp_path / "backup.db")
    _make_agent_db(candidate, audit_rows=1)

    assert br.main(["restore", candidate, "--db", target,
                    "--out", str(tmp_path / "backups"), "--token", "tok"]) == 0
    assert _row_count(target) == 4, "no --apply means no write"

    assert br.main(["restore", candidate, "--db", target,
                    "--out", str(tmp_path / "backups"), "--token", "tok",
                    "--apply"]) == 0
    assert _row_count(target) == 1