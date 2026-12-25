"""Detect Python underscore numeric literals (e.g. 500_000_000) embedded inside
SQL string literals passed to .execute()/executemany(). These are valid Python
but INVALID SQL tokens, and break on CI sqlite3 with
"sqlite3.OperationalError: unrecognized token".
"""
import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKIP_DIRS = {
    "venv", "node_modules", "temp_automaton", "backup_12b5", "backup",
    "scratch", "output_files", "docs", "__pycache__", ".hypothesis",
    ".pytest_cache", ".secrets", "solana-release", "static", "skills",
    "scripts", "chain", "llm", "security",
}
UNDERSCORE_NUM = re.compile(r"\d+_\d{3}")

# .execute(...) / .executemany(...) / execute(sql, ...)
SQL_ATTR = {"execute", "executemany", "executescript"}


def is_sql_usage(node, parent_map):
    """Best-effort: is this string arg likely a SQL statement? We flag if it is
    a plain string containing SQL keywords AND an underscore numeric literal,
    regardless of the call, to avoid false negatives. False positives (Python
    ints in non-SQL args) are filtered by requiring SQL keywords."""
    return True


def parse_file(path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    hits = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        text = node.value
        if not UNDERSCORE_NUM.search(text):
            continue
        # Heuristic: SQL statements contain keywords like UPDATE/INSERT/SELECT/
        # SET/WHERE/INTO/DELETE/CREATE.
        sqlish = re.search(
            r"\b(UPDATE|INSERT|SELECT|DELETE|CREATE|ALTER|DROP|SET|VALUES|WHERE)\b",
            text,
            re.IGNORECASE,
        )
        if not sqlish:
            continue
        line = node.lineno
        hits.append((str(path.relative_to(ROOT)), line, UNDERSCORE_NUM.findall(text)))

    return hits


def main():
    all_hits = []
    for path in sorted(ROOT.rglob("*.py")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            all_hits.extend(parse_file(path))
        except Exception as exc:  # pragma: no cover
            print(f"!! {path}: {exc!r}", file=sys.stderr)

    if not all_hits:
        print("OK: no underscore numeric literals detected inside SQL strings.")
        return 0

    print(f"{len(all_hits)} suspicious SQL strings with underscore literals:\n")
    for f, line, tokens in all_hits:
        print(f"  {f}:{line}  tokens={tokens}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())