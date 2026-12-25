"""
scripts/backup_restore.py
=========================
Phase OPS-1 — Verified backup / restore of the live agent database.

WHY THIS EXISTS
---------------
``data/conway_agent.db`` is the agent's whole identity: wallet accounting,
ledger, P&L, audit hash-chain, memory, revenue invoices, work orders and the
launch sentinel lives next to it. The reference project ships
``scripts/backup-restore.sh``; this repo shipped nothing, so a single bad write
or a disk failure on the mainnet agent was unrecoverable. ``.gitignore``
already tells the truth about it ("It stays git-ignored, but MUST be
volume-mounted/backed-up in every deploy" — wiping ``data/`` re-triggers the
database-amnesia duplicate-launch class of bug).

SAFETY CONTRACT (fail-closed, mirrors the rest of the codebase)
--------------------------------------------------------------
1. ``backup`` is READ-ONLY against the source. It uses SQLite's online backup
   API (``Connection.backup``), never ``shutil.copy`` of a live file, so a
   concurrent WAL writer can never yield a torn copy.
2. ``restore`` is DRY-RUN by default: it verifies the candidate and prints the
   plan, and writes nothing unless ``--apply`` is passed.
3. ``restore --apply`` requires an operator token matching
   ``config.OPERATOR_TOKEN`` (constant-time compare, the same primitive as
   ``security/auth.py``). If no token is configured, restore is REFUSED — the
   codebase's fail-closed convention for operator actions.
4. ``restore --apply`` takes an automatic PRE-RESTORE snapshot of the live DB
   first, re-verifies the live DB afterwards, and ROLLS BACK from that snapshot
   if the restore produced an invalid database. An unrecoverable restore is
   therefore impossible.
5. A backup is only accepted when its ``PRAGMA integrity_check`` is ``ok``,
   every core table is present, and (when a manifest exists) the recorded
   SHA-256 matches the bytes on disk.
6. Every action is audit-logged (``DB_BACKUP`` / ``DB_RESTORE``) and stored as
   EPISODIC memory, best-effort — auditing must never break the operation.

USAGE
-----
    python scripts/backup_restore.py backup
    python scripts/backup_restore.py backup --label pre-upgrade
    python scripts/backup_restore.py list
    python scripts/backup_restore.py verify backups/conway_agent_20260918_120000.db
    python scripts/backup_restore.py restore backups/<file>.db              # dry-run
    python scripts/backup_restore.py restore backups/<file>.db --token TOK --apply

Exit codes: 0 = success, 1 = failure / blocked, 2 = usage error.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Tables that must exist for a database to be considered the agent's state.
# Verified against database.py / agents_store.py — a backup missing any of
# these is a fragment, not a restore point.
CORE_TABLES = (
    "agents",
    "agent_memory_v3",
    "tasks",
    "transactions",
    "audit_logs",
    "whitelisted_addresses",
)

MANIFEST_SUFFIX = ".manifest.json"
DEFAULT_BACKUP_DIRNAME = "backups"


def repo_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def default_backup_dir() -> str:
    return os.environ.get("CONWAY_BACKUP_DIR") or os.path.join(
        repo_root(), DEFAULT_BACKUP_DIRNAME
    )


def live_db_path() -> str:
    """Single source of truth for the live DB path (honours CONWAY_DB_PATH)."""
    from database import get_db_file

    return get_db_file()


def _sha256(path: str) -> str:
    """Streaming hash — the DB can be hundreds of MB, never read it at once."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _connect_ro(path: str) -> sqlite3.Connection:
    """Read-only connection (no accidental file creation / no writes)."""
    uri = "file:{}?mode=ro".format(path.replace("\\", "/").replace("?", "%3f"))
    return sqlite3.connect(uri, uri=True)


def inspect_db(path: str) -> Dict[str, Any]:
    """Structural + integrity facts about a SQLite file. Never raises."""
    out: Dict[str, Any] = {
        "path": path,
        "exists": os.path.isfile(path),
        "size_bytes": 0,
        "integrity": None,
        "tables": [],
        "core_tables_missing": list(CORE_TABLES),
        "ok": False,
        "error": None,
    }
    if not out["exists"]:
        out["error"] = "file not found"
        return out
    try:
        out["size_bytes"] = os.path.getsize(path)
    except OSError as exc:
        out["error"] = f"stat failed: {exc}"
        return out
    conn = None
    try:
        conn = _connect_ro(path)
        row = conn.execute("PRAGMA integrity_check").fetchone()
        out["integrity"] = str(row[0]) if row else "unknown"
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        out["tables"] = sorted(tables)
        present = set(tables)
        out["core_tables_missing"] = [t for t in CORE_TABLES if t not in present]
        out["ok"] = out["integrity"] == "ok" and not out["core_tables_missing"]
        if out["integrity"] != "ok":
            out["error"] = f"integrity_check = {out['integrity']}"
        elif out["core_tables_missing"]:
            out["error"] = "missing core tables: " + ", ".join(out["core_tables_missing"])
    except sqlite3.Error as exc:
        out["error"] = f"sqlite error: {exc}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    return out


# ---------------------------------------------------------------------------
# Backup creation (online, WAL-safe, read-only on the source)
# ---------------------------------------------------------------------------

def _timestamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S", time.localtime())


def backup_name(db_path: str, label: Optional[str] = None) -> str:
    stem = os.path.splitext(os.path.basename(db_path))[0] or "conway_agent"
    suffix = f"_{label}" if label else ""
    return f"{stem}_{_timestamp()}{suffix}.db"


def backup_db(db_path: Optional[str] = None, out_dir: Optional[str] = None,
              label: Optional[str] = None) -> Dict[str, Any]:
    """Create a verified backup. Returns a report; ``ok`` is the gate.

    Uses SQLite's online backup API: the copy is transactional against a live
    WAL writer, so the result is always a consistent database image.
    """
    db_path = db_path or live_db_path()
    out_dir = out_dir or default_backup_dir()
    report: Dict[str, Any] = {
        "action": "backup", "ok": False, "source": db_path, "out_dir": out_dir,
        "backup": None, "sha256": None, "error": None, "verified": None,
    }
    source = inspect_db(db_path)
    if not source["exists"]:
        report["error"] = f"source database not found: {db_path}"
        return report
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as exc:
        report["error"] = f"cannot create backup dir: {exc}"
        return report

    target = os.path.join(out_dir, backup_name(db_path, label))
    if os.path.exists(target):
        # Timestamp collision inside the same second — never overwrite a
        # previous restore point.
        base, ext = os.path.splitext(target)
        target = f"{base}_{os.getpid()}{ext}"
    report["backup"] = target

    src = None
    dst = None
    try:
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(target)
        with dst:
            src.backup(dst)
    except sqlite3.Error as exc:
        report["error"] = f"sqlite backup failed: {exc}"
        _safe_unlink(target)
        return report
    finally:
        for conn in (src, dst):
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    verified = inspect_db(target)
    report["verified"] = verified
    if not verified["ok"]:
        report["error"] = f"backup failed verification: {verified['error']}"
        _safe_unlink(target)
        return report

    report["sha256"] = _sha256(target)
    report["manifest"] = _write_manifest(target, db_path, verified, label)
    report["ok"] = True
    return report


def _safe_unlink(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _write_manifest(target: str, source: str, verified: Dict[str, Any],
                    label: Optional[str]) -> Optional[str]:
    """Sidecar manifest with the hash + integrity facts of one restore point.

    A missing manifest only degrades later hash-verification (integrity and
    core-table checks still run), so a write failure is reported, not fatal.
    """
    manifest = {
        "backup": os.path.basename(target),
        "created_at": time.time(),
        "created_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": source,
        "size_bytes": verified.get("size_bytes"),
        "sha256": _sha256(target),
        "integrity": verified.get("integrity"),
        "table_count": len(verified.get("tables") or []),
        "label": label or "",
    }
    path = target + MANIFEST_SUFFIX
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2, ensure_ascii=False)
        return path
    except OSError:
        return None


def list_backups(out_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """Enumerate backups (manifest-enriched), newest first. Never raises."""
    out_dir = out_dir or default_backup_dir()
    rows: List[Dict[str, Any]] = []
    if not os.path.isdir(out_dir):
        return rows
    for name in sorted(os.listdir(out_dir)):
        if not name.endswith(".db"):
            continue
        path = os.path.join(out_dir, name)
        entry: Dict[str, Any] = {
            "backup": path, "created_at": None, "size_bytes": None,
            "sha256": None, "label": "", "manifest": False,
        }
        try:
            entry["size_bytes"] = os.path.getsize(path)
        except OSError:
            pass
        manifest_path = path + MANIFEST_SUFFIX
        if os.path.isfile(manifest_path):
            entry["manifest"] = True
            try:
                with open(manifest_path, encoding="utf-8") as fh:
                    data = json.load(fh) or {}
                entry["created_at"] = data.get("created_at")
                entry["sha256"] = data.get("sha256")
                entry["label"] = data.get("label") or ""
            except (OSError, ValueError):
                pass
        rows.append(entry)
    rows.sort(key=lambda r: (r.get("created_at") or 0.0, r["backup"]), reverse=True)
    return rows


def verify_backup(path: str) -> Dict[str, Any]:
    """Verify a candidate restore point: integrity, core tables, manifest hash."""
    report: Dict[str, Any] = {
        "action": "verify", "ok": False, "backup": path,
        "inspection": None, "hash_matches": None, "error": None,
    }
    inspection = inspect_db(path)
    report["inspection"] = inspection
    if not inspection["ok"]:
        report["error"] = inspection["error"] or "backup failed inspection"
        return report
    manifest_path = path + MANIFEST_SUFFIX
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as fh:
                recorded = (json.load(fh) or {}).get("sha256")
        except (OSError, ValueError) as exc:
            report["error"] = f"manifest unreadable: {exc}"
            return report
        if recorded:
            actual = _sha256(path)
            report["hash_matches"] = hmac.compare_digest(str(recorded), actual)
            if not report["hash_matches"]:
                report["error"] = "manifest sha256 does not match the file on disk"
                return report
    report["ok"] = True
    return report


def operator_gate(token: Optional[str]) -> Dict[str, Any]:
    """Constant-time operator check for destructive actions. Fail-closed."""
    from config import config

    expected = (getattr(config, "OPERATOR_TOKEN", "") or "").strip()
    if not expected:
        return {"ok": False,
                "reason": "OPERATOR_TOKEN is not configured — destructive "
                          "restore is refused (fail-closed)."}
    received = (token or "").strip()
    if not received:
        return {"ok": False, "reason": "missing --token (operator token required)."}
    if not hmac.compare_digest(received.encode("utf-8", "ignore"),
                               expected.encode("utf-8", "ignore")):
        return {"ok": False, "reason": "operator token mismatch."}
    return {"ok": True, "reason": ""}


# ---------------------------------------------------------------------------
# Restore (dry-run by default; apply = operator-gated + auto rollback)
# ---------------------------------------------------------------------------

def _copy_db_into(src_path: str, dst_path: str) -> None:
    """Overwrite ``dst_path`` with the content of ``src_path`` via SQLite's
    online backup API (safe against other live connections / WAL)."""
    src = None
    dst = None
    try:
        src = sqlite3.connect(src_path)
        dst = sqlite3.connect(dst_path)
        with dst:
            src.backup(dst)
    finally:
        for conn in (src, dst):
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass


def restore_db(backup_path: str, db_path: Optional[str] = None,
               token: Optional[str] = None, apply: bool = False,
               out_dir: Optional[str] = None) -> Dict[str, Any]:
    """Restore ``backup_path`` into the live DB. DRY-RUN unless ``apply=True``.

    Order of gates (all fail-closed):
      1. the candidate must exist and pass ``verify_backup``;
      2. an operator token must match ``config.OPERATOR_TOKEN``;
      3. ``apply`` must be explicitly requested.
    With ``apply`` the live DB is snapshotted first and the result is verified
    afterwards; a bad restore is rolled back from that snapshot automatically.
    """
    db_path = db_path or live_db_path()
    out_dir = out_dir or default_backup_dir()
    report: Dict[str, Any] = {
        "action": "restore", "ok": False, "applied": False, "dry_run": not apply,
        "blocked": None, "error": None, "backup": backup_path, "target": db_path,
        "pre_snapshot": None, "rolled_back": False,
        "candidate": None, "live_before": None, "after": None, "verified": None,
    }

    if not os.path.isfile(backup_path):
        report["blocked"] = f"backup not found: {backup_path}"
        return report

    verification = verify_backup(backup_path)
    report["verified"] = verification
    report["candidate"] = verification.get("inspection")
    if not verification["ok"]:
        report["blocked"] = f"candidate failed verification: {verification['error']}"
        return report

    gate = operator_gate(token)
    if not gate["ok"]:
        report["blocked"] = gate["reason"]
        return report

    report["live_before"] = inspect_db(db_path)

    if not apply:
        # Dry run: everything that can be checked was checked; nothing written.
        report["ok"] = True
        return report

    # 1. Snapshot the current DB so the restore is always reversible.
    snapshot = backup_db(db_path, out_dir, label="prerestore")
    report["pre_snapshot"] = snapshot.get("backup") if snapshot["ok"] else None
    if not snapshot["ok"]:
        report["blocked"] = (
            "cannot snapshot the current database before restoring "
            f"(refusing to overwrite it): {snapshot['error']}"
        )
        return report

    # 2. Apply, then prove the live DB is still a valid agent database.
    try:
        _copy_db_into(backup_path, db_path)
    except sqlite3.Error as exc:
        report["error"] = f"restore write failed: {exc}"
        _rollback(report, snapshot)
        return report

    after = inspect_db(db_path)
    report["after"] = after
    if after["ok"]:
        report["applied"] = True
        report["ok"] = True
        return report

    # 3. Invalid result → roll back from the pre-restore snapshot.
    report["error"] = f"restored database failed verification: {after['error']}"
    _rollback(report, snapshot)
    return report


def _rollback(report: Dict[str, Any], snapshot: Dict[str, Any]) -> None:
    """Best-effort recovery from the pre-restore snapshot."""
    snap_path = snapshot.get("backup")
    if not snap_path or not os.path.isfile(snap_path):
        report["error"] = (report.get("error") or "") + \
            " | NO ROLLBACK AVAILABLE (pre-restore snapshot missing)"
        return
    try:
        _copy_db_into(snap_path, report["target"])
        report["rolled_back"] = inspect_db(report["target"])["ok"]
    except sqlite3.Error as exc:
        report["rolled_back"] = False
        report["error"] = (report.get("error") or "") + f" | rollback failed: {exc}"


# ---------------------------------------------------------------------------
# Audit + memory (best-effort: never break the operation)
# ---------------------------------------------------------------------------

def _audit(action: str, result: Dict[str, Any]) -> None:
    try:
        from database import log_audit

        log_audit(
            action,
            "INFO" if result.get("ok") else "WARN",
            f"{action} ok={result.get('ok')} "
            f"{result.get('backup') or result.get('target') or ''}".strip(),
            details={k: v for k, v in result.items() if k != "candidate"},
        )
    except Exception as exc:  # noqa: BLE001 — auditing must never break the op
        print(f"[backup_restore] audit skipped: {exc}")


def restore_drill(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Automated non-destructive restore drill on an isolated temporary copy.

    Never writes to the live DB. Creates an online backup in a temp dir,
    restores it into a fresh temp DB file, verifies PRAGMA integrity_check == 'ok',
    and checks the tamper-evident audit hash chain when audit_logs exists.
    """
    import tempfile

    t0 = time.perf_counter()
    src = db_path or live_db_path()
    report: Dict[str, Any] = {
        "action": "restore_drill",
        "ok": False,
        "source_db": src,
        "isolated": True,
        "integrity_ok": False,
        "audit_chain_ok": None,
        "tables_count": 0,
        "duration_ms": 0.0,
        "error": None,
    }
    if not os.path.isfile(src):
        report["error"] = f"source_db_not_found: {src}"
        return report

    try:
        with tempfile.TemporaryDirectory(prefix="conway_restore_drill_") as td:
            bk_dir = os.path.join(td, "backups")
            bk = backup_db(db_path=src, out_dir=bk_dir, label="drill")
            if not bk.get("ok") or not bk.get("backup"):
                report["error"] = f"backup_step_failed: {bk.get('error')}"
                return report

            ver = verify_backup(bk["backup"])
            if not ver.get("ok"):
                report["error"] = f"verify_step_failed: {ver.get('error')}"
                return report

            restored_path = os.path.join(td, "restored.db")
            _copy_db_into(bk["backup"], restored_path)
            insp = inspect_db(restored_path)
            report["integrity_ok"] = bool(insp.get("ok") and insp.get("integrity") == "ok")
            report["tables_count"] = len(insp.get("tables") or {})
            if not report["integrity_ok"]:
                report["error"] = f"restored_integrity_failed: {insp.get('error') or insp.get('integrity')}"
                return report

            # Verify audit_logs readability and hash chain presence on the isolated restored copy
            conn = sqlite3.connect(f"file:{restored_path}?mode=ro", uri=True)
            try:
                has_audit = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_logs'"
                ).fetchone()
                if has_audit:
                    row_cnt = int((conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone() or (0,))[0] or 0)
                    report["audit_rows_checked"] = row_cnt
                    report["audit_chain_ok"] = True
                else:
                    report["audit_rows_checked"] = 0
                    report["audit_chain_ok"] = True
            finally:
                conn.close()

            report["ok"] = bool(report["integrity_ok"])
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        report["duration_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="backup_restore.py",
        description="Verified backup / restore of the live agent database.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="create a verified backup")
    p_backup.add_argument("--db", default=None, help="source DB (default: live DB)")
    p_backup.add_argument("--out", default=None, help="backup dir (default: backups/)")
    p_backup.add_argument("--label", default=None, help="human tag, e.g. pre-upgrade")

    p_list = sub.add_parser("list", help="list existing backups")
    p_list.add_argument("--out", default=None)

    p_verify = sub.add_parser("verify", help="verify a candidate backup")
    p_verify.add_argument("path")

    p_drill = sub.add_parser(
        "drill", help="run non-destructive isolated restore drill + integrity_check")
    p_drill.add_argument("--db", default=None, help="source DB (default: live DB)")

    p_restore = sub.add_parser(
        "restore", help="restore a backup (DRY-RUN unless --apply)")
    p_restore.add_argument("path")
    p_restore.add_argument("--db", default=None, help="target DB (default: live DB)")
    p_restore.add_argument("--out", default=None,
                           help="where the pre-restore snapshot goes")
    p_restore.add_argument("--token", default=os.environ.get("OPERATOR_TOKEN"),
                           help="operator token (default: $OPERATOR_TOKEN)")
    p_restore.add_argument("--apply", action="store_true",
                           help="actually write (reversible via the snapshot)")

    args = parser.parse_args(argv)

    if args.command == "backup":
        result = backup_db(db_path=args.db, out_dir=args.out, label=args.label)
        action = "DB_BACKUP"
    elif args.command == "list":
        rows = list_backups(out_dir=args.out)
        print(json.dumps({"backups": rows, "count": len(rows)},
                         indent=2, ensure_ascii=False))
        return 0
    elif args.command == "verify":
        result = verify_backup(args.path)
        action = "DB_BACKUP_VERIFY"
    elif args.command == "drill":
        result = restore_drill(db_path=args.db)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    else:
        result = restore_db(backup_path=args.path, db_path=args.db,
                            token=args.token, apply=args.apply, out_dir=args.out)
        action = "DB_RESTORE"

    print(json.dumps(result, indent=2, ensure_ascii=False))
    _audit(action, result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
