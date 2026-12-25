"""Item 6 verification: enforce secret hygiene in git tracking and .gitignore."""
from __future__ import annotations

from pathlib import Path
import subprocess


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_no_secret_env_keys_or_removed_backup_tracked_in_git():
    tracked = subprocess.check_output(
        ["git", "ls-files"], cwd=REPO_ROOT, text=True, encoding="utf-8"
    ).splitlines()
    forbidden_tracked = [
        path
        for path in tracked
        if (
            Path(path).name == "llm.env"
            or Path(path).name == ".env"
            or (Path(path).name.startswith(".env.") and Path(path).name != ".env.example")
            or path.endswith((".pem", ".key"))
        )
    ]
    assert forbidden_tracked == [], f"Secret files tracked in git: {forbidden_tracked}"
    assert "frontend/conway_city.backup.phase0.html" not in tracked


def test_gitignore_ignores_local_secrets_but_preserves_examples():
    ignored_proc = subprocess.run(
        ["git", "check-ignore", "llm.env", ".env"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert ignored_proc.returncode == 0

    for example_file in (".env.example", "docs/MAINNET_LIVE.env.example"):
        ex_proc = subprocess.run(
            ["git", "check-ignore", example_file],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        assert ex_proc.returncode == 1, f"{example_file} should not be ignored"

