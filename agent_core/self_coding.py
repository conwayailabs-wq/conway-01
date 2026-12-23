"""
agent_core/self_coding.py — Phase DEV-1: Autonomous Code Improvement

Allows the agent to act as a "Senior Dev", proposing and applying bug fixes or
minor improvements to its own codebase. The LLM is strictly instructed NOT to
rewrite files from scratch, but only to improve logic or fix bugs.

Safety Guarantees:
1. Sandboxed compilation: any LLM output is written to a .tmp file and checked
   with `python -m py_compile` before touching the real file.
2. Syntax errors are rejected immediately.
3. Operates through the local Ollama loopback (zero cost, zero external deps).
"""
import difflib
import json
import logging
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

from config import config
from database import log_audit

logger = logging.getLogger("agent_core.self_coding")

ROOT = Path(__file__).resolve().parents[1]

def _compile_check(file_path: Path) -> bool:
    """Run `python -m py_compile` on the file to catch syntax errors.

    MOCK gate: if SELF_CODING_ENABLED were ever true in MOCK mode, this
    call would spawn an external Python process. The gate blocks it and the
    check FAILS (B3, 2026-10-13: it used to return True, so unverified LLM
    code was written to disk).
    """
    from agent_core.process_gate import assert_process_allowed
    blocked = assert_process_allowed(
        tool_name="py_compile",
        caller="agent_core.self_coding._compile_check",
        command_class="subprocess",
    )
    if blocked is not None:
        # MOCK_BLOCKED — unverified code must never be applied.
        logger.warning("_compile_check: MOCK_BLOCKED, syntax not verified; rejecting patch")
        return False

    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            ["python", "-m", "py_compile", str(file_path)],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=flags
        )
        if result.returncode != 0:
            logger.error(f"Syntax error in {file_path.name}:\n{result.stderr}")
            return False
        return True
    except Exception as e:
        logger.error(f"Compile check failed to run: {e}")
        return False


# Hard block (2026-09-29): code with financial, signing, secret or security
# authority can NEVER be rewritten by the LLM, whatever the flags say.
FINANCIAL_PATH_DENYLIST = (
    "economic_core/", "finance/", "security/", "chain/", "payment_service/",
    "skills/memecoins/", "scripts/", ".secrets", "agent_core/self_coding.py",
    "agent_core/auto_executor.py", "agent_core/own_token.py", "agent_core/auto_buyback.py",
    "agent_core/debt_service_converter.py", "agent_core/profit_remit.py",
    "wallet.py", "agents_store.py", "guardrails.py", "config.py", "economy.py", "main.py",
    # Block 8: authorization (API approve/reject/withdraw routes), the loop that
    # triggers financial blocks, and the single-execution authority.
    "api/", "agent_core/autonomy_loop.py", "agent_core/scheduling_authority.py",
    "agent_core/durable_scheduler.py", "sandbox.env", "llm.env",
    # Parity with the upstream Automaton path-protection rule (constitution,
    # wallet, DB, config, policy): the code that DECIDES whether a tool or a
    # job may run, the persistence/audit layer, and the tests/CI that verify
    # all of the above can never be rewritten by the LLM either.
    "agent_core/core.py", "agent_core/policy_engine.py", "agent_core/tools.py",
    "agent_core/injection_defense.py", "agent_core/scheduler_handlers.py",
    "agent_core/scheduler_repo.py", "agent_core/soul.py", "policy/",
    "database.py", "audit/", "replication.py", "llm/", "tests/", ".github/",
    ".claude/", "requirements.txt", "pytest.ini", ".gitignore", ".gitattributes",
    # B2 (2026-10-13): constitution, env/secrets, DB, learned state, the
    # process gate and the code that routes/filters what the LLM sees or does.
    "soul.md", ".env", "data/", "memory/", "agent_core/process_gate.py",
    "agent_core/inference_router.py", "agent_core/skills/registry.py",
    "agent_core/memory.py", "agent_core/learner.py",
)


def is_financially_protected(target_file: str) -> bool:
    import posixpath

    rel = str(target_file).replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    # B1 (2026-10-13): a rooted ("/Windows/x.py", "\\Windows\\...") or UNC path
    # makes `ROOT / target` resolve OUTSIDE the repository on Windows.
    if rel.startswith("/"):
        return True
    # Block 8: normalize "a/../finance/x.py" BEFORE matching (path traversal),
    # and treat anything escaping the repository as protected.
    rel = posixpath.normpath(rel) if rel else rel
    if rel.startswith("..") or ":" in rel:
        return True
    # Case-insensitive: on Windows "Finance/x.py" IS finance/x.py.
    rel = rel.lower()
    return any(rel == p.rstrip("/").lower() or rel.startswith(p.lower()) for p in FINANCIAL_PATH_DENYLIST)


MAX_AUDIT_DIFF_CHARS = 10_000
MAX_PATCHED_FILE_BYTES = 100_000


def _snapshot(file_path: Path, content: str) -> Path:
    """Write the pre-patch content to data/self_coding_backups/ (restore by copying back)."""
    root = Path(ROOT).resolve()
    flat = file_path.relative_to(root).as_posix().replace("/", "__")
    backup = root / "data" / "self_coding_backups" / f"{flat}.{time.time_ns()}.bak"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text(content, encoding="utf-8")
    return backup


def propose_and_apply_fix(target_file: str, context: str = "") -> bool:
    """
    Read the target file, ask the LLM for improvements/bugfixes,
    verify syntax, and apply the patch.
    """
    if is_financially_protected(target_file):
        logger.warning("Self-coding refused: %s is financially protected.", target_file)
        return False
    if not getattr(config, "SELF_CODING_ENABLED", False):
        return False

    from llm.local_llm_gate import local_llm_endpoint, local_llm_model

    # Project LLM policy: explicit Ollama only (gate); no hardcoded model/URL.
    chat_url = local_llm_endpoint()
    if not chat_url:
        return False

    # B1: check the RESOLVED path (symlinks followed) — it must stay inside ROOT
    # and must not be protected under its real name either.
    root = Path(ROOT).resolve()
    file_path = (root / target_file).resolve()
    if root not in file_path.parents or is_financially_protected(file_path.relative_to(root).as_posix()):
        logger.warning("Self-coding refused: %s resolves outside ROOT or to a protected file.", target_file)
        return False
    if not file_path.exists() or not file_path.is_file():
        logger.warning(f"Self-coding: target {target_file} not found.")
        return False

    try:
        content = file_path.read_text(encoding="utf-8")
    except Exception as e:
        logger.warning(f"Self-coding: failed to read {target_file}: {e}")
        return False

    model = local_llm_model()

    system = (
        "You are a Senior Python Developer maintaining an autonomous trading agent.\n"
        "Your task is to review the provided Python code and apply minor improvements, "
        "optimizations, or bug fixes.\n"
        "CRITICAL RULES:\n"
        "1. DO NOT rewrite the file from scratch.\n"
        "2. DO NOT change the architecture, imports, or external interfaces.\n"
        "3. ONLY fix obvious bugs, improve error handling, or optimize existing logic.\n"
        "4. Return the COMPLETE, ready-to-run Python code containing your fixes.\n"
        "5. Do not include markdown formatting like ```python, just the raw code."
    )
    
    if context:
        system += f"\nSpecific context/issue reported:\n{context}"

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ],
        "temperature": 0.1,
        "stream": False,
    }

    logger.info(f"Self-coding: asking LLM to review {target_file}...")
    try:
        req = urllib.request.Request(
            chat_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer ollama"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            
        new_code = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        new_code = new_code.strip()
        
        # Remove markdown fences if the LLM hallucinated them despite instructions
        if new_code.startswith("```python"):
            new_code = new_code[9:]
        if new_code.startswith("```"):
            new_code = new_code[3:]
        if new_code.endswith("```"):
            new_code = new_code[:-3]
        new_code = new_code.strip() + "\n"
        
        if not new_code or len(new_code) < len(content) * 0.5:
            logger.warning(f"Self-coding: LLM returned suspiciously short code for {target_file}.")
            return False
            
        # B5: bound growth too (upstream MAX_MODIFICATION_SIZE is 100 KB).
        if len(new_code.encode("utf-8")) > MAX_PATCHED_FILE_BYTES or len(new_code) > len(content) * 2:
            logger.warning(f"Self-coding: LLM returned oversized code for {target_file}.")
            return False

        if new_code == content:
            logger.info(f"Self-coding: LLM found no improvements for {target_file}.")
            return False

        # Sandboxed compilation
        tmp_path = file_path.with_suffix(".tmp.py")
        tmp_path.write_text(new_code, encoding="utf-8")
        
        if not _compile_check(tmp_path):
            logger.error(f"Self-coding: LLM proposed invalid syntax for {target_file}. Rejecting.")
            tmp_path.unlink(missing_ok=True)
            return False
            
        # B4 (2026-10-13): backup + diff audited BEFORE the write; if either
        # fails the patch is not applied (it used to be logged afterwards,
        # with log_audit's arguments in the wrong order).
        try:
            backup = _snapshot(file_path, content)
            diff = "".join(difflib.unified_diff(
                content.splitlines(keepends=True), new_code.splitlines(keepends=True),
                fromfile=f"a/{target_file}", tofile=f"b/{target_file}"))
            log_audit("SELF_CODING", "INFO", f"Self-coding patch applied to {target_file}",
                      {"target": str(target_file), "backup": str(backup),
                       "diff": diff[:MAX_AUDIT_DIFF_CHARS], "diff_truncated": len(diff) > MAX_AUDIT_DIFF_CHARS})
        except Exception as exc:
            logger.error("Self-coding: snapshot/audit failed for %s, patch NOT applied: %s", target_file, exc)
            tmp_path.unlink(missing_ok=True)
            return False

        # Apply patch
        shutil.copy2(tmp_path, file_path)
        tmp_path.unlink(missing_ok=True)

        logger.info(f"Self-coding: Successfully patched {target_file}.")
        return True

    except Exception as exc:
        logger.warning(f"Self-coding failed: {exc}")
        return False

def run_self_coding_safe() -> bool:
    """
    Entry point for the autonomy loop.
    Picks a random critical file and attempts to improve it.
    Returns True if a file was modified (requiring a restart).
    """
    if not getattr(config, "SELF_CODING_ENABLED", False):
        return False
        
    # Rate limit: only try once per interval
    interval = float(getattr(config, "SELF_CODING_INTERVAL_SECONDS", 86400))
    state_file = ROOT / ".secrets" / ".last_self_code"
    
    now = time.time()
    if state_file.exists():
        try:
            last_run = float(state_file.read_text(encoding="utf-8").strip())
            if now - last_run < interval:
                return False
        except Exception as exc:
            # B5 (2026-10-13): unreadable state used to be ignored (= no limit).
            logger.warning("Self-coding: rate-limit state unreadable (%s); skipping run.", exc)
            return False

    # Pre-emptively write timestamp to prevent loop thrashing if it crashes
    state_file.parent.mkdir(exist_ok=True)
    state_file.write_text(str(now), encoding="utf-8")
    
    # Files eligible for self-improvement (sandboxed to economics/finance)
    targets = [
        "economic_core/trading_engine.py",
        "economic_core/position_monitor.py",
        "economic_core/trade_execution.py",
        "finance/jupiter_swap.py"
    ]
    
    import random
    target = random.choice(targets)
    
    return propose_and_apply_fix(target)
