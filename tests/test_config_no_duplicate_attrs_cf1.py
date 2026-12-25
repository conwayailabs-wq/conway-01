"""CF-1 (audit 2026-10-13): config.Config declared several TRADING_* flags
twice. Python keeps the LAST assignment, so the first block (stricter values:
TRADING_ALLOWED_VERDICTS="SAFE", 86400s mint cooldown, ...) was dead code that
read as if it were in force. Each setting must be declared exactly once."""
import ast
import collections
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_config_class_declares_each_setting_once():
    tree = ast.parse((ROOT / "config.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Config":
            names = []
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                    names.append(stmt.target.id)
                elif isinstance(stmt, ast.Assign):
                    names += [t.id for t in stmt.targets if isinstance(t, ast.Name)]
            dupes = sorted(n for n, c in collections.Counter(names).items() if c > 1)
            assert dupes == []
            return
    raise AssertionError("class Config not found in config.py")
