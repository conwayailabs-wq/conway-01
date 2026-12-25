"""Server-side session state, token auth, rate limiting, and anti-fraud enforcement."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Optional

from cognitive_index.calibration import DEFAULT_CALIBRATION_DB, record_anonymous_response
from cognitive_index.generators import GeneratedItem, generate_item
from cognitive_index.irt_cat import (
    INITIAL_THETA,
    AnsweredObservation,
    estimate_theta_map,
    irt_2pl_info,
    select_next_domain,
    should_stop,
    summarize_session,
)

DEFAULT_SESSIONS_DB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "cri_sessions.db",
)

# Rate limit defaults: 30 session starts/requests per 60s window per client key
RATE_LIMIT_MAX_REQUESTS = 30
RATE_LIMIT_WINDOW_SEC = 60.0
# Extra grace latency (seconds) for network transit beyond item target_time_sec
SERVER_TIME_GRACE_SEC = 5.0
# Retention & concurrency limits
SESSION_RETENTION_DAYS = 30
MAX_CONCURRENT_ACTIVE_SESSIONS = 200
ACTIVE_SESSION_STALE_SEC = 2 * 3600


class SessionError(Exception):
    """Domain error mapped cleanly to HTTP status codes in routes."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


class PersistentRateLimiter:
    """SQLite-persisted sliding-window per-client rate limiter."""

    def __init__(
        self,
        db_path: str = DEFAULT_SESSIONS_DB,
        max_requests: int = RATE_LIMIT_MAX_REQUESTS,
        window_sec: float = RATE_LIMIT_WINDOW_SEC,
    ):
        self.db_path = db_path
        self.max_requests = max_requests
        self.window_sec = window_sec
        self._lock = threading.Lock()
        self._init_table()

    def _connect(self) -> sqlite3.Connection:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    def _init_table(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cri_rate_limits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_key TEXT NOT NULL,
                    hit_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cri_rl_key_time ON cri_rate_limits (client_key, hit_at)"
            )
            conn.commit()
        finally:
            conn.close()
        self.purge_old_hits()

    def purge_old_hits(self) -> int:
        """Delete expired rate-limit hit rows older than window_sec."""
        cutoff = time.time() - self.window_sec
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM cri_rate_limits WHERE hit_at < ?", (cutoff,))
                conn.commit()
                return int(cur.rowcount or 0)
            finally:
                conn.close()

    def check_and_record(self, client_key: str) -> None:
        now = time.time()
        cutoff = now - self.window_sec
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM cri_rate_limits WHERE hit_at < ?", (cutoff,))
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM cri_rate_limits WHERE client_key = ? AND hit_at >= ?",
                    (client_key, cutoff),
                ).fetchone()[0]
                if int(cnt) >= self.max_requests:
                    conn.commit()
                    raise SessionError("Rate limit exceeded. Try again shortly.", status_code=429)
                conn.execute(
                    "INSERT INTO cri_rate_limits (client_key, hit_at) VALUES (?, ?)",
                    (client_key, now),
                )
                conn.commit()
            finally:
                conn.close()

    def reset(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM cri_rate_limits")
                conn.commit()
            finally:
                conn.close()


InMemoryRateLimiter = PersistentRateLimiter


class SessionStore:
    """SQLite-backed CAT session manager.

    Anti-fraud guarantees:
    - correct_index is stored strictly server-side and never serialized to client responses.
    - Each session is bound to a high-entropy bearer session_token verified via hmac.compare_digest.
    - Each delivered item records issued_at and deadline_at on the server.
    - Option order is deterministically shuffled per item seed.
    - Duplicate item_ids within the same session are prevented.
    """

    def __init__(
        self,
        db_path: str = DEFAULT_SESSIONS_DB,
        calibration_db_path: str = DEFAULT_CALIBRATION_DB,
        max_active_sessions: int = MAX_CONCURRENT_ACTIVE_SESSIONS,
        retention_days: int = SESSION_RETENTION_DAYS,
    ):
        self.db_path = db_path
        self.calibration_db_path = calibration_db_path
        self.max_active_sessions = max_active_sessions
        self.retention_days = retention_days
        self._lock = threading.Lock()
        self._init_db()
        self.purge_expired_sessions(retention_days)

    def _connect(self) -> sqlite3.Connection:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.execute("PRAGMA busy_timeout=10000")
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cri_sessions (
                    session_id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL,
                    lang TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    current_theta REAL NOT NULL,
                    current_se REAL NOT NULL,
                    created_at REAL NOT NULL,
                    completed_at REAL,
                    stop_reason TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cri_session_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    seq_no INTEGER NOT NULL,
                    item_id TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    seed INTEGER NOT NULL,
                    generator_version TEXT NOT NULL,
                    target_b REAL NOT NULL DEFAULT 0.0,
                    difficulty_b REAL NOT NULL,
                    discrimination_a REAL NOT NULL,
                    target_time_sec INTEGER NOT NULL,
                    correct_index INTEGER NOT NULL,
                    issued_at REAL NOT NULL,
                    deadline_at REAL NOT NULL,
                    answered_at REAL,
                    selected_index INTEGER,
                    is_correct INTEGER,
                    timed_out INTEGER,
                    elapsed_sec REAL,
                    UNIQUE(session_id, item_id),
                    FOREIGN KEY(session_id) REFERENCES cri_sessions(session_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cri_rate_limits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_key TEXT NOT NULL,
                    hit_at REAL NOT NULL
                )
                """
            )
            cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(cri_session_items)").fetchall()
            }
            if "target_b" not in cols:
                conn.execute(
                    "ALTER TABLE cri_session_items ADD COLUMN target_b REAL NOT NULL DEFAULT 0.0"
                )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _hash_token(token: str) -> str:
        import hashlib

        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _verify_session(self, conn: sqlite3.Connection, session_id: str, token: str) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM cri_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if row is None:
            raise SessionError("Session not found", status_code=404)
        expected_hash = row["token_hash"]
        actual_hash = self._hash_token(token or "")
        if not hmac.compare_digest(expected_hash, actual_hash):
            raise SessionError("Invalid session token", status_code=401)
        return row

    def purge_expired_sessions(self, max_age_days: Optional[int] = None) -> int:
        """Delete sessions (and their item rows) older than retention_days. Anonymous calibration is preserved."""
        days = self.retention_days if max_age_days is None else max_age_days
        cutoff = time.time() - (days * 86400.0)
        with self._lock:
            conn = self._connect()
            try:
                expired_ids = [
                    r["session_id"]
                    for r in conn.execute(
                        "SELECT session_id FROM cri_sessions WHERE created_at < ?",
                        (cutoff,),
                    ).fetchall()
                ]
                if expired_ids:
                    for i in range(0, len(expired_ids), 500):
                        chunk = expired_ids[i : i + 500]
                        placeholders = ",".join("?" for _ in chunk)
                        conn.execute(
                            f"DELETE FROM cri_session_items WHERE session_id IN ({placeholders})",
                            chunk,
                        )
                        conn.execute(
                            f"DELETE FROM cri_sessions WHERE session_id IN ({placeholders})",
                            chunk,
                        )
                # Also purge stale cri_rate_limits rows if table exists
                rl_cutoff = time.time() - RATE_LIMIT_WINDOW_SEC
                conn.execute(
                    "DELETE FROM cri_rate_limits WHERE hit_at < ?",
                    (rl_cutoff,),
                )
                conn.commit()
                return len(expired_ids)
            finally:
                conn.close()

    def create_session(self, lang: str = "pt", mode: str = "human") -> dict:
        self.purge_expired_sessions()
        lang_norm = "en" if str(lang).lower().startswith("en") else "pt"
        mode_norm = "agent" if str(mode).lower() == "agent" else "human"
        session_id = f"cri_{secrets.token_hex(12)}"
        session_token = secrets.token_urlsafe(32)
        now = time.time()
        stale_cutoff = now - ACTIVE_SESSION_STALE_SEC

        with self._lock:
            conn = self._connect()
            try:
                # Expire abandoned active sessions older than ACTIVE_SESSION_STALE_SEC
                conn.execute(
                    "UPDATE cri_sessions SET status = 'expired', stop_reason = 'stale_timeout' "
                    "WHERE status = 'active' AND created_at < ?",
                    (stale_cutoff,),
                )
                active_count = conn.execute(
                    "SELECT COUNT(*) FROM cri_sessions WHERE status = 'active'"
                ).fetchone()[0]
                if int(active_count) >= self.max_active_sessions:
                    conn.commit()
                    raise SessionError(
                        "Too many concurrent active sessions. Try again shortly.",
                        status_code=429,
                    )

                conn.execute(
                    """
                    INSERT INTO cri_sessions (
                        session_id, token_hash, lang, mode, status,
                        current_theta, current_se, created_at
                    ) VALUES (?, ?, ?, ?, 'active', ?, 1.0, ?)
                    """,
                    (
                        session_id,
                        self._hash_token(session_token),
                        lang_norm,
                        mode_norm,
                        INITIAL_THETA,
                        now,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

        return {
            "session_id": session_id,
            "session_token": session_token,
            "lang": lang_norm,
            "mode": mode_norm,
            "status": "active",
            "created_at": now,
        }

    def _load_observations(self, conn: sqlite3.Connection, session_id: str) -> list[AnsweredObservation]:
        rows = conn.execute(
            """
            SELECT domain, difficulty_b, discrimination_a, is_correct, elapsed_sec, timed_out
            FROM cri_session_items
            WHERE session_id = ? AND answered_at IS NOT NULL
            ORDER BY seq_no ASC
            """,
            (session_id,),
        ).fetchall()
        return [
            AnsweredObservation(
                domain=r["domain"],
                difficulty_b=float(r["difficulty_b"]),
                discrimination_a=float(r["discrimination_a"]),
                correct=bool(r["is_correct"]),
                elapsed_sec=float(r["elapsed_sec"] or 0.0),
                timed_out=bool(r["timed_out"]),
            )
            for r in rows
        ]

    def get_next_item(self, session_id: str, token: str, lang: Optional[str] = None) -> dict:
        with self._lock:
            conn = self._connect()
            try:
                sess = self._verify_session(conn, session_id, token)
                eff_lang = (
                    "en"
                    if str(lang or sess["lang"]).lower().startswith("en")
                    else "pt"
                )

                if sess["status"] == "completed":
                    return {"status": "completed", "item": None, "session_id": session_id}

                # Return already-issued unanswered item if user reloads
                pending = conn.execute(
                    """
                    SELECT * FROM cri_session_items
                    WHERE session_id = ? AND answered_at IS NULL
                    ORDER BY seq_no DESC LIMIT 1
                    """,
                    (session_id,),
                ).fetchone()

                if pending is not None:
                    item = generate_item(
                        pending["domain"],
                        int(pending["seed"]),
                        float(pending["target_b"]),
                    )
                    payload = item.to_client_dict(eff_lang)
                    payload["seq_no"] = int(pending["seq_no"])
                    payload["deadline_at"] = float(pending["deadline_at"])
                    payload["remaining_sec"] = max(0, int(pending["deadline_at"] - time.time()))
                    return {
                        "status": "active",
                        "session_id": session_id,
                        "progress": self._progress_dict(conn, session_id, sess),
                        "item": payload,
                    }

                obs = self._load_observations(conn, session_id)
                theta, se = estimate_theta_map(obs)
                stop, reason = should_stop(obs, se)
                if stop:
                    conn.execute(
                        """
                        UPDATE cri_sessions
                        SET status = 'completed', current_theta = ?, current_se = ?,
                            completed_at = ?, stop_reason = ?
                        WHERE session_id = ?
                        """,
                        (theta, se, time.time(), reason, session_id),
                    )
                    conn.commit()
                    return {
                        "status": "completed",
                        "session_id": session_id,
                        "stop_reason": reason,
                        "item": None,
                    }

                domain = select_next_domain(obs)
                existing_ids = {
                    r["item_id"]
                    for r in conn.execute(
                        "SELECT item_id FROM cri_session_items WHERE session_id = ?",
                        (session_id,),
                    ).fetchall()
                }

                # Exposure-controlled item selection: generate up to 8 unique candidates,
                # rank by Fisher information I(theta), and sample uniformly from Top-N (N=3).
                candidates: list[GeneratedItem] = []
                seen_batch: set[str] = set()
                for _attempt in range(24):
                    seed = secrets.randbits(31)
                    candidate = generate_item(domain, seed, target_difficulty=theta)
                    if candidate.item_id not in existing_ids and candidate.item_id not in seen_batch:
                        candidates.append(candidate)
                        seen_batch.add(candidate.item_id)
                        if len(candidates) >= 8:
                            break
                if not candidates:
                    raise SessionError("Unable to sample unique item", status_code=500)
                candidates.sort(
                    key=lambda it: irt_2pl_info(theta, it.discrimination_a, it.difficulty_b),
                    reverse=True,
                )
                top_n = candidates[: min(3, len(candidates))]
                chosen = top_n[secrets.randbelow(len(top_n))]

                seq_no = len(obs) + 1
                now = time.time()
                deadline_at = now + float(chosen.target_time_sec) + SERVER_TIME_GRACE_SEC

                conn.execute(
                    """
                    INSERT INTO cri_session_items (
                        session_id, seq_no, item_id, domain, seed, generator_version,
                        target_b, difficulty_b, discrimination_a, target_time_sec, correct_index,
                        issued_at, deadline_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        seq_no,
                        chosen.item_id,
                        chosen.domain,
                        chosen.seed,
                        chosen.generator_version,
                        float(theta),
                        chosen.difficulty_b,
                        chosen.discrimination_a,
                        chosen.target_time_sec,
                        chosen.correct_index,
                        now,
                        deadline_at,
                    ),
                )
                conn.commit()

                payload = chosen.to_client_dict(eff_lang)
                payload["seq_no"] = seq_no
                payload["deadline_at"] = deadline_at
                payload["remaining_sec"] = max(0, int(deadline_at - now))

                return {
                    "status": "active",
                    "session_id": session_id,
                    "progress": self._progress_dict(conn, session_id, sess),
                    "item": payload,
                }
            finally:
                conn.close()

    def _progress_dict(self, conn: sqlite3.Connection, session_id: str, sess: sqlite3.Row) -> dict:
        answered = conn.execute(
            "SELECT COUNT(*) AS c FROM cri_session_items WHERE session_id = ? AND answered_at IS NOT NULL",
            (session_id,),
        ).fetchone()["c"]
        from cognitive_index.irt_cat import MAX_ITEMS, MIN_ITEMS

        return {
            "answered": int(answered),
            "min_items": MIN_ITEMS,
            "max_items": MAX_ITEMS,
            "current_se": float(sess["current_se"]),
        }

    def submit_answer(
        self,
        session_id: str,
        token: str,
        item_id: str,
        selected_index: int,
    ) -> dict:
        if not isinstance(selected_index, int) or selected_index < 0 or selected_index > 3:
            raise SessionError("selected_index must be an integer between 0 and 3", status_code=400)

        with self._lock:
            conn = self._connect()
            try:
                sess = self._verify_session(conn, session_id, token)
                if sess["status"] == "completed":
                    raise SessionError("Session already completed", status_code=409)

                row = conn.execute(
                    """
                    SELECT * FROM cri_session_items
                    WHERE session_id = ? AND item_id = ?
                    """,
                    (session_id, item_id),
                ).fetchone()
                if row is None:
                    raise SessionError("Item not found in this session", status_code=404)
                if row["answered_at"] is not None:
                    raise SessionError("Item already answered", status_code=409)

                now = time.time()
                elapsed = max(0.0, now - float(row["issued_at"]))
                timed_out = now > float(row["deadline_at"])
                is_correct = (not timed_out) and (int(selected_index) == int(row["correct_index"]))

                conn.execute(
                    """
                    UPDATE cri_session_items
                    SET answered_at = ?, selected_index = ?, is_correct = ?,
                        timed_out = ?, elapsed_sec = ?
                    WHERE id = ?
                    """,
                    (
                        now,
                        int(selected_index),
                        1 if is_correct else 0,
                        1 if timed_out else 0,
                        round(elapsed, 3),
                        int(row["id"]),
                    ),
                )

                obs = self._load_observations(conn, session_id)
                theta, se = estimate_theta_map(obs)
                stop, stop_reason = should_stop(obs, se)
                new_status = "completed" if stop else "active"

                conn.execute(
                    """
                    UPDATE cri_sessions
                    SET current_theta = ?, current_se = ?, status = ?,
                        completed_at = CASE WHEN ? = 'completed' THEN ? ELSE completed_at END,
                        stop_reason = CASE WHEN ? = 'completed' THEN ? ELSE stop_reason END
                    WHERE session_id = ?
                    """,
                    (theta, se, new_status, new_status, now, new_status, stop_reason, session_id),
                )
                conn.commit()
            finally:
                conn.close()

        # Record anonymized calibration sample outside main lock
        item_key = f"{row['domain']}:b{round(float(row['difficulty_b']), 1)}:{row['generator_version']}"
        record_anonymous_response(
            item_key=item_key,
            domain=row["domain"],
            seed=int(row["seed"]),
            generator_version=row["generator_version"],
            estimated_b=float(row["difficulty_b"]),
            estimated_a=float(row["discrimination_a"]),
            correct=is_correct,
            elapsed_sec=round(elapsed, 3),
            timed_out=timed_out,
            session_theta_est=theta,
            respondent_type=sess["mode"],
            db_path=self.calibration_db_path,
        )

        # Do not leak correct_index; return acceptance & status only
        return {
            "session_id": session_id,
            "item_id": item_id,
            "accepted": True,
            "timed_out": timed_out,
            "elapsed_sec": round(elapsed, 2),
            "session_status": new_status,
            "items_answered": len(obs),
            "current_se": se,
            "stop_reason": stop_reason if stop else None,
        }

    def get_result(self, session_id: str, token: str, lang: Optional[str] = None) -> dict:
        with self._lock:
            conn = self._connect()
            try:
                sess = self._verify_session(conn, session_id, token)
                eff_lang = (
                    "en"
                    if str(lang or sess["lang"]).lower().startswith("en")
                    else "pt"
                )
                obs = self._load_observations(conn, session_id)
                summary = summarize_session(obs, lang=eff_lang)
                summary["session_id"] = session_id
                summary["status"] = sess["status"]
                summary["mode"] = sess["mode"]
                summary["feature_status"] = "LIVE"
                return summary
            finally:
                conn.close()

