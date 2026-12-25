"""
scripts/jarvis_knowledge_sync.py
================================
Read-only Total Knowledge, Docs, Codebase & SQLite Brain Sync for Conway Jarvis v3.
Stdlib + sqlite3 only — fast startup indexing (<300ms) and instant background snapshot cache.
"""
from __future__ import annotations

import ast
from collections import Counter
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent

_CODE_DIRS = (
    "agent_core",
    "api",
    "frontend/city",
    "scripts",
    "security",
    "payment_service",
    "miner_onboarding",
)

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "not",
    "para", "com", "que", "uma", "por", "dos", "das", "nos", "nas", "como",
    "sobre", "esta", "este", "isso", "tudo", "mais", "tem", "sao", "seu", "sua",
    "onde", "qual", "quais", "quando", "como", "funciona", "explica", "estuda",
})


def _tokenize(text: str) -> List[str]:
    raw = re.findall(r"[a-z0-9_àáâãéêíóôõúç]+", (text or "").lower())
    return [t for t in raw if len(t) >= 2 and t not in _STOPWORDS]


class ConwayKnowledgeIndex:
    """In-memory BM25-inspired RAG index over Conway docs, reports, trajectory, and code map."""

    def __init__(self, repo_root: Path = REPO_ROOT) -> None:
        self.repo_root = Path(repo_root)
        self.doc_chunks: List[Dict[str, Any]] = []
        self.code_files: List[Dict[str, Any]] = []
        self.doc_idf: Dict[str, float] = {}
        self.code_idf: Dict[str, float] = {}
        self.docs_count: int = 0
        self.indexed_at_utc: str = ""
        self._lock = threading.Lock()
        self.refresh()

    def refresh(self) -> None:
        """Scan documentation and source modules across the repository cleanly."""
        doc_files: List[Path] = []
        for single in ("README.md", "vizvibe.mmd"):
            p = self.repo_root / single
            if p.exists() and p.is_file():
                doc_files.append(p)
        for folder in ("docs", "reports"):
            dpath = self.repo_root / folder
            if dpath.exists() and dpath.is_dir():
                for p in sorted(dpath.glob("*.md")):
                    if p.is_file():
                        doc_files.append(p)

        chunks: List[Dict[str, Any]] = []
        for p in doc_files:
            rel = p.relative_to(self.repo_root).as_posix()
            try:
                content = p.read_text(encoding="utf-8", errors="ignore")[:220_000]
            except OSError:
                continue
            chunks.extend(self._chunk_markdown(rel, content))

        code_entries: List[Dict[str, Any]] = []
        for sub in _CODE_DIRS:
            root_sub = self.repo_root / sub
            if not root_sub.exists():
                continue
            for p in sorted(root_sub.rglob("*")):
                if not p.is_file() or p.suffix not in (".py", ".js", ".html", ".sh", ".ps1"):
                    continue
                if "__pycache__" in p.parts:
                    continue
                rel = p.relative_to(self.repo_root).as_posix()
                entry = self._summarize_code_file(rel, p)
                if entry:
                    code_entries.append(entry)

        doc_idf = self._compute_idf([c["tf"] for c in chunks])
        code_idf = self._compute_idf([c["tf"] for c in code_entries])

        with self._lock:
            self.docs_count = len(doc_files)
            self.doc_chunks = chunks
            self.code_files = code_entries
            self.doc_idf = doc_idf
            self.code_idf = code_idf
            self.indexed_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    @staticmethod
    def _compute_idf(tf_list: List[Counter]) -> Dict[str, float]:
        n_docs = max(1, len(tf_list))
        df: Counter = Counter()
        for tf in tf_list:
            for term in tf.keys():
                df[term] += 1
        return {term: math.log((n_docs + 1.0) / (freq + 0.5)) + 0.5 for term, freq in df.items()}

    @staticmethod
    def _chunk_markdown(source: str, content: str) -> List[Dict[str, Any]]:
        sections: List[Dict[str, Any]] = []
        heading = source
        buf: List[str] = []

        def _flush() -> None:
            txt = "\n".join(buf).strip()
            if not txt:
                return
            snippet = txt[:900]
            tf = Counter(_tokenize(f"{source} {heading} {snippet}"))
            if tf:
                sections.append({
                    "source": source,
                    "heading": heading,
                    "text": snippet,
                    "tf": tf,
                })

        for line in content.splitlines():
            if re.match(r"^#{1,3}\s+", line):
                _flush()
                heading = line.lstrip("#").strip()[:90] or source
                buf = []
            else:
                buf.append(line)
                if sum(len(x) for x in buf) >= 1000:
                    _flush()
                    buf = []
        _flush()
        return sections

    @staticmethod
    def _summarize_code_file(rel: str, path: Path) -> Optional[Dict[str, Any]]:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")[:32_000]
        except OSError:
            return None
        summary = ""
        symbols: List[str] = []
        if path.suffix == ".py":
            try:
                tree = ast.parse(text)
                doc = ast.get_docstring(tree) or ""
                summary = " ".join(doc.split())[:220]
                for node in tree.body:
                    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        symbols.append(node.name)
                        if len(symbols) >= 12:
                            break
            except SyntaxError:
                pass
        if not summary:
            comments = [ln.lstrip("#/ ").strip() for ln in text.splitlines()[:12] if ln.strip().startswith(("#", "//", "*"))]
            summary = " ".join(comments)[:200] or f"Módulo {rel}"
        if not symbols:
            symbols = re.findall(r"(?:function|class|def)\s+([A-Za-z_][A-Za-z0-9_]*)", text)[:10]

        tf = Counter(_tokenize(f"{rel} {summary} {' '.join(symbols)}"))
        return {
            "path": rel,
            "summary": summary,
            "symbols": symbols,
            "tf": tf,
        }

    def search_docs(self, query: str, top_k: int = 4) -> List[Dict[str, Any]]:
        """Rank document chunks by BM25-like overlap against the Founder query."""
        q_terms = _tokenize(query)
        if not q_terms:
            return []
        with self._lock:
            chunks = self.doc_chunks
            idf = self.doc_idf
        scored: List[tuple[float, Dict[str, Any]]] = []
        for ch in chunks:
            tf = ch["tf"]
            score = 0.0
            for t in q_terms:
                freq = tf.get(t, 0)
                if freq > 0:
                    score += idf.get(t, 1.0) * (1.0 + math.log(freq))
            if score > 0.0:
                scored.append((score, ch))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        out: List[Dict[str, Any]] = []
        for sc, ch in scored[:max(1, top_k)]:
            clean_snip = " ".join(ch["text"].split())[:320]
            out.append({
                "source": ch["source"],
                "heading": ch["heading"],
                "snippet": clean_snip,
                "score": round(sc, 2),
            })
        return out

    def find_relevant_files(self, query: str, top_k: int = 6) -> List[Dict[str, Any]]:
        """Rank source modules by path/docstring/symbol relevance to a topic or work order."""
        q_terms = _tokenize(query)
        if not q_terms:
            return []
        with self._lock:
            files = self.code_files
            idf = self.code_idf
        scored: List[tuple[float, Dict[str, Any]]] = []
        for cf in files:
            tf = cf["tf"]
            score = 0.0
            path_low = cf["path"].lower()
            for t in q_terms:
                freq = tf.get(t, 0)
                if freq > 0:
                    score += idf.get(t, 1.0) * (1.0 + math.log(freq))
                if t in path_low:
                    score += 1.5
            if score > 0.0:
                scored.append((score, cf))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {
                "path": cf["path"],
                "summary": cf["summary"],
                "symbols": cf["symbols"],
                "score": round(sc, 2),
            }
            for sc, cf in scored[:max(1, top_k)]
        ]

    def get_index_summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "docs_count": self.docs_count,
                "chunks_count": len(self.doc_chunks),
                "code_files_count": len(self.code_files),
                "indexed_at_utc": self.indexed_at_utc,
            }


def _resolve_active_brain_db(db_path: Optional[Path] = None) -> Path:
    """Resolve the active Conway brain SQLite file, honoring CONWAY_DB_PATH/.secrets/.env."""
    if db_path is not None:
        return Path(db_path)
    raw_env = (os.getenv("CONWAY_DB_PATH") or "").strip()
    if not raw_env:
        try:
            import config  # noqa: F401 - populates os.environ from .secrets/.env best-effort
            raw_env = (os.getenv("CONWAY_DB_PATH") or "").strip()
        except Exception:
            raw_env = ""
    if not raw_env:
        try:
            from database import get_db_file
            raw_env = (get_db_file() or "").strip()
        except Exception:
            raw_env = ""
    if raw_env:
        cand = Path(raw_env)
        return cand if cand.is_absolute() else (REPO_ROOT / cand)
    return REPO_ROOT / "data" / "conway_agent.db"


def read_conway_brain_db(db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Read real Conway-01 memories, learned skills, lessons, and scheduled jobs (strictly read-only)."""
    target = _resolve_active_brain_db(db_path)
    if not target.exists() or target.stat().st_size == 0:
        return {
            "available": False,
            "memories_count": 0,
            "learned_skills_count": 0,
            "top_skills": [],
            "lessons": [],
            "scheduled_jobs": [],
        }
    try:
        conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True, timeout=2.0)
    except Exception:
        return {
            "available": False,
            "memories_count": 0,
            "learned_skills_count": 0,
            "top_skills": [],
            "lessons": [],
            "scheduled_jobs": [],
        }

    try:
        cur = conn.cursor()
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        memories_count = int(cur.execute("SELECT COUNT(*) FROM agent_memory_v3").fetchone()[0]) if "agent_memory_v3" in tables else 0
        skills_count = int(cur.execute("SELECT COUNT(*) FROM learned_skills").fetchone()[0]) if "learned_skills" in tables else 0
        top_skills = (
            [str(r[0]) for r in cur.execute("SELECT name FROM learned_skills ORDER BY times_used DESC, learned_at DESC LIMIT 8").fetchall()]
            if "learned_skills" in tables
            else []
        )
        lessons = (
            [
                {"name": str(r[0]), "summary": str(r[1])[:220]}
                for r in cur.execute("SELECT name, summary FROM lessons ORDER BY created_at DESC LIMIT 6").fetchall()
            ]
            if "lessons" in tables
            else []
        )
        jobs = (
            [
                {"job_type": str(r[0]), "status": str(r[1])}
                for r in cur.execute("SELECT job_type, status FROM scheduled_jobs ORDER BY updated_at DESC LIMIT 8").fetchall()
            ]
            if "scheduled_jobs" in tables
            else []
        )
        return {
            "available": True,
            "memories_count": memories_count,
            "learned_skills_count": skills_count,
            "top_skills": top_skills,
            "lessons": lessons,
            "scheduled_jobs": jobs,
        }
    except Exception:
        return {
            "available": False,
            "memories_count": 0,
            "learned_skills_count": 0,
            "top_skills": [],
            "lessons": [],
            "scheduled_jobs": [],
        }
    finally:
        conn.close()


def search_conway_memories(query: str, db_path: Optional[Path] = None, limit: int = 4) -> List[Dict[str, Any]]:
    """Query lessons, learned skills, and recent memory rows safely with parameterized LIKE."""
    target = _resolve_active_brain_db(db_path)
    if not target.exists():
        return []
    terms = _tokenize(query)[:3]
    if not terms:
        return []
    try:
        conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True, timeout=2.0)
    except Exception:
        return []

    hits: List[Dict[str, Any]] = []
    try:
        cur = conn.cursor()
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        pattern = f"%{terms[0]}%"
        if "lessons" in tables:
            for r in cur.execute(
                "SELECT name, summary FROM lessons WHERE lower(name) LIKE ? OR lower(summary) LIKE ? LIMIT ?",
                (pattern, pattern, limit),
            ).fetchall():
                hits.append({"kind": "lesson", "title": str(r[0]), "detail": str(r[1])[:220]})
        if "agent_memory_v3" in tables and len(hits) < limit:
            rem = limit - len(hits)
            for r in cur.execute(
                "SELECT tier, content FROM agent_memory_v3 WHERE lower(content) LIKE ? ORDER BY created_at DESC LIMIT ?",
                (pattern, rem),
            ).fetchall():
                hits.append({"kind": f"memory:{r[0]}", "title": "Memória v3", "detail": str(r[1])[:220]})
        return hits[:limit]
    except Exception:
        return []
    finally:
        conn.close()


class SnapshotSyncCache:
    """Thread-safe async cache keeping Conway live telemetry fresh in background every ~20s."""

    def __init__(self, fetcher: Callable[[str], Dict[str, Any]], ttl_sec: float = 20.0) -> None:
        self._fetcher = fetcher
        self._ttl_sec = float(ttl_sec)
        self._lock = threading.Lock()
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._refreshing: set[str] = set()
        self._bg_started = False

    def get(self, target_url: str, force_refresh: bool = False) -> Dict[str, Any]:
        key = (target_url or "").rstrip("/")
        now = time.time()
        with self._lock:
            entry = self._cache.get(key)
            if entry and not force_refresh:
                age = now - float(entry.get("ts", 0.0))
                if age > self._ttl_sec and key not in self._refreshing:
                    self._trigger_bg_refresh(key)
                return entry["data"]

        data = self._fetcher(key)
        with self._lock:
            self._cache[key] = {"ts": time.time(), "data": data}
        return data

    def _trigger_bg_refresh(self, key: str) -> None:
        self._refreshing.add(key)

        def _worker() -> None:
            try:
                data = self._fetcher(key)
                with self._lock:
                    self._cache[key] = {"ts": time.time(), "data": data}
            except Exception:
                pass
            finally:
                with self._lock:
                    self._refreshing.discard(key)

        threading.Thread(target=_worker, daemon=True).start()

    def start_periodic_sync(self, default_target: str) -> None:
        """Start daemon loop pre-warming snapshot every ttl_sec."""
        with self._lock:
            if self._bg_started:
                return
            self._bg_started = True

        def _loop() -> None:
            while True:
                try:
                    data = self._fetcher(default_target.rstrip("/"))
                    with self._lock:
                        self._cache[default_target.rstrip("/")] = {"ts": time.time(), "data": data}
                except Exception:
                    pass
                time.sleep(max(5.0, self._ttl_sec))

        threading.Thread(target=_loop, daemon=True).start()

