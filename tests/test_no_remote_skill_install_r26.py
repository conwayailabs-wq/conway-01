"""Matrix row 26 (2026-10): prove there is no remote / dynamic skill install.
Every registered skill handler is code shipped in this repo (agent_core.* or
skills.*); learned skills are declarative recipes whose handler is the in-repo
recipe runner. The skill packages contain no dynamic import, exec/eval, package
install or download primitive."""
import pathlib
import re

from agent_core.tools import _ensure_registry

_ROOT = pathlib.Path(__file__).resolve().parent.parent
_FORBIDDEN = re.compile(
    r"\bimportlib\b|__import__\s*\(|\bexec\s*\(|\beval\s*\(|pip3?\s+install|"
    r"npm\s+(i|install)\b|urlretrieve|\bsubprocess\b|os\.system|git\s+clone"
)


def test_skill_packages_have_no_dynamic_install_primitives():
    hits = []
    for pkg in ("agent_core/skills", "skills"):
        for f in sorted((_ROOT / pkg).rglob("*.py")):
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#", 1)[0]
                if _FORBIDDEN.search(code):
                    hits.append(f"{f.relative_to(_ROOT)}:{n}: {line.strip()}")
    assert not hits, "dynamic install/exec primitive in skill code:\n" + "\n".join(hits)


def test_every_registered_handler_is_in_repo_code():
    registry = _ensure_registry()
    bad = []
    for name in registry.get_all_schemas():
        handler = registry.get_skill(name).handler
        mod = getattr(handler, "__module__", "") or ""
        if not (mod.startswith("agent_core.") or mod.startswith("skills.")):
            bad.append(f"{name}: {mod!r}")
    assert not bad, bad
