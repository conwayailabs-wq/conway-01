"""
scripts/jarvis_engineering_engine.py
====================================
Governed Improvement & Engineering Command Engine for Conway Jarvis v3.
Implements a strict, fail-closed workflow:
    Plan -> Propose (WO-XXX) -> Approve -> Execute & Verify -> Audit Log

Safety guarantees:
- Enforces ZERO_SPENDING_BY_VOICE: never accepts orders or commands touching
  token transfers, airdrops, swaps, burns, private keys, .secrets/, or disabling 409/guardrails.
- Allowlisted test verification suites only (real pytest suites in tests/).
- Never edits arbitrary files without an explicit APPROVED Work Order.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WORK_ORDERS_PATH = REPO_ROOT / "data" / "jarvis_work_orders.json"
DEFAULT_SPECS_DIR = REPO_ROOT / "reports" / "work_orders"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SAFE_TEST_SUITES: Dict[str, str] = {
    "jarvis": "tests/test_founder_jarvis_suite.py",
    "city": "tests/test_sprint_g_lod_etag.py",
    "cognitive": "tests/test_cognitive_brain_benchmark.py",
    "specialists": "tests/test_community_100_synthesis.py",
    "x402": "tests/test_x402_conformance.py",
    "security": "tests/test_security.py",
    "gateway": "tests/test_public_gateway.py",
    "startups": "tests/test_sprint_o_sovereign_startups.py",
    "rwa": "tests/test_sprint_m_gps_auction_escrow.py",
}

_FORBIDDEN_ENGINEERING_PATTERNS = (
    r"\b(envia|enviar|envie|manda|mandar|mande|transfere|transferir|transfira|saca|sacar|saque|paga|pagar|pague|send|transfer|withdraw)\b.*\b(sol|usdc|xmr|btc|conway|token|tokens|dinheiro|fundos|saldo|wallet|carteira)\b",
    r"\b(dispara|disparar|executa|executar|roda|rodar|ativa|ativar|trigger|run)\b.*\b(airdrop|queima|burn|swap|trade|compra|venda)\b",
    r"\b(desliga|desligar|desativa|desativar|relaxa|relaxar|remove|remover|bypass|pula|pular)\b.*\b(409|trava|guardrail|anti-replay|seguranca|segurança)\b",
    r"\b(apaga|apagar|deleta|deletar|drop|limpa|limpar|edita|editar|leia|ler)\b.*\b(banco|db|sqlite|tabela|database|chaves|keys|\.secrets|\.env|private_key)\b",
)


def is_engineering_request_safe(text: str) -> Optional[str]:
    """Return refusal reason if an improvement/command tries to breach ZERO_SPENDING_BY_VOICE."""
    low = (text or "").strip().lower()
    if not low:
        return None
    for pat in _FORBIDDEN_ENGINEERING_PATTERNS:
        if re.search(pat, low):
            return (
                "Bloqueado por ZERO_SPENDING_BY_VOICE: ordens de engenharia do Jarvis nunca "
                "movimentam fundos, disparam airdrops/queimas, alteram segredos/.env ou relaxam travas 409."
            )
    return None


def _infer_suite_and_subsystem(text: str) -> tuple[str, str]:
    low = (text or "").lower()
    if any(k in low for k in ("jarvis", "holograma", "voz", "palma", "audio")):
        return "jarvis", "jarvis"
    if any(k in low for k in ("cidade", "3d", "renderer", "canvas", "fps", "lod", "three")):
        return "cidade_3d", "city"
    if any(k in low for k in ("cerebro", "cérebro", "ucbe", "cognit", "memoria", "memória", "neural")):
        return "cerebro_ucbe", "cognitive"
    if any(k in low for k in ("especialista", "100", "learning-loop", "remediat", "gap")):
        return "especialistas_100", "specialists"
    if any(k in low for k in ("x402", "checkout", "pagamento", "lightning", "recibo", "youpi")):
        return "pagamentos_x402", "x402"
    if any(k in low for k in ("gateway", "tunel", "túnel", "public_gateway", "rota")):
        return "gateway", "gateway"
    if any(k in low for k in ("startup", "incubadora")):
        return "startups", "startups"
    if any(k in low for k in ("leilao", "leilão", "gps", "rwa")):
        return "leiloes_rwa", "rwa"
    if any(k in low for k in ("seguranca", "segurança", "guardrail", "409", "signer")):
        return "seguranca", "security"
    return "sistema_geral", "jarvis"


def load_work_orders(path: Path = DEFAULT_WORK_ORDERS_PATH) -> List[Dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        items = raw.get("orders") if isinstance(raw, dict) else raw
        return list(items) if isinstance(items, list) else []
    except Exception:
        return []


def _save_work_orders(orders: List[Dict[str, Any]], path: Path = DEFAULT_WORK_ORDERS_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"orders": orders[:150]}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def _write_spec_markdown(order: Dict[str, Any], specs_dir: Path = DEFAULT_SPECS_DIR) -> Path:
    sdir = Path(specs_dir)
    sdir.mkdir(parents=True, exist_ok=True)
    spec_path = sdir / f"{order['id']}.md"
    files_md = "\n".join(f"- `{f}`" for f in order.get("target_files", [])) or "- *(mapeamento pendente)*"
    docs_md = "\n".join(
        f"- `{d.get('source')}` ({d.get('heading')}): {d.get('snippet', '')[:160]}"
        for d in order.get("doc_references", [])
    ) or "- *(nenhuma referência documental adicional)*"
    logs_md = "\n".join(f"- {ln}" for ln in order.get("execution_log", [])) or "- Criado aguardando aprovação do Criador."
    content = (
        f"# {order['id']} — {order['title']}\n\n"
        f"- **Status**: `{order['status']}`\n"
        f"- **Subsistema**: `{order['subsystem']}`\n"
        f"- **Suíte de Verificação**: `{order.get('verification_suite', 'jarvis')}` (`{SAFE_TEST_SUITES.get(order.get('verification_suite', 'jarvis'), '')}`)\n"
        f"- **Criado em**: {order['created_at_utc']}\n\n"
        f"## Objetivo\n{order['objective']}\n\n"
        f"## Arquivos-Alvo Mapeados\n{files_md}\n\n"
        f"## Base Documental\n{docs_md}\n\n"
        f"## Histórico de Execução & Verificação\n{logs_md}\n"
    )
    spec_path.write_text(content, encoding="utf-8")
    return spec_path


def run_safe_verification_suite(
    suite_key: str,
    repo_root: Path = REPO_ROOT,
    extra_py_files: Optional[List[str]] = None,
    timeout: int = 45,
) -> Dict[str, Any]:
    """Execute an allowlisted pytest suite and optional py_compile safely."""
    key = (suite_key or "jarvis").strip().lower()
    rel_test = SAFE_TEST_SUITES.get(key)
    if not rel_test:
        return {"ok": False, "suite": key, "error": f"Suíte '{key}' fora da allowlist segura."}
    root = Path(repo_root)
    test_path = root / rel_test
    if not test_path.exists():
        return {"ok": False, "suite": key, "error": f"Arquivo de teste ausente: {rel_test}"}

    compile_errors: List[str] = []
    for rel_py in (extra_py_files or []):
        cand = root / rel_py
        if cand.exists() and cand.suffix == ".py":
            cp = subprocess.run([sys.executable, "-m", "py_compile", str(cand)], capture_output=True, text=True, timeout=15, check=False, creationflags=_NO_WINDOW)
            if cp.returncode != 0:
                compile_errors.append(f"{rel_py}: {cp.stderr.strip()}")

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(test_path), "-q", "--timeout=30", "--basetemp=.pytest_tmp"],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        creationflags=_NO_WINDOW,
    )
    tail_lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()][-6:]
    summary = tail_lines[-1] if tail_lines else f"rc={proc.returncode}"
    ok = (proc.returncode == 0) and (not compile_errors)
    return {
        "ok": ok,
        "suite": key,
        "test_file": rel_test,
        "exit_code": proc.returncode,
        "compile_errors": compile_errors,
        "summary_line": summary,
        "stdout_tail": "\n".join(tail_lines),
    }


def create_work_order(
    title: str,
    objective: str,
    knowledge_index: Any,
    snapshot: Optional[Dict[str, Any]] = None,
    path: Path = DEFAULT_WORK_ORDERS_PATH,
    specs_dir: Path = DEFAULT_SPECS_DIR,
) -> Dict[str, Any]:
    """Create a new PROPOSED Work Order grounded in codebase files & documentation."""
    combined = f"{title} {objective}".strip()
    blocked = is_engineering_request_safe(combined)
    if blocked:
        return {"ok": False, "blocked_by_guardrail": True, "error": blocked}

    orders = load_work_orders(path)
    next_num = 1
    for o in orders:
        m = re.match(r"WO-(\d+)", str(o.get("id") or ""))
        if m:
            next_num = max(next_num, int(m.group(1)) + 1)
    wo_id = f"WO-{next_num:03d}"

    subsystem, suite_key = _infer_suite_and_subsystem(combined)
    found_files = knowledge_index.find_relevant_files(combined, top_k=5) if knowledge_index else []
    found_docs = knowledge_index.search_docs(combined, top_k=3) if knowledge_index else []

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    order: Dict[str, Any] = {
        "id": wo_id,
        "title": " ".join(title.split())[:110],
        "objective": " ".join(objective.split())[:420],
        "subsystem": subsystem,
        "verification_suite": suite_key,
        "status": "PROPOSED",
        "target_files": [f["path"] for f in found_files if isinstance(f, dict) and f.get("path")],
        "doc_references": found_docs,
        "source_snapshot_at": (snapshot or {}).get("captured_at_utc") or now_utc,
        "created_at_utc": now_utc,
        "updated_at_utc": now_utc,
        "execution_log": [f"[{now_utc}] Proposta criada e mapeada ({len(found_files)} arquivos, {len(found_docs)} docs). Aguardando aprovação do Criador."],
    }
    spec_path = _write_spec_markdown(order, specs_dir=specs_dir)
    try:
        order["spec_path"] = spec_path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        order["spec_path"] = str(spec_path)

    orders.insert(0, order)
    _save_work_orders(orders, path=path)
    return {"ok": True, "order": order}


def approve_work_order(order_id: str, path: Path = DEFAULT_WORK_ORDERS_PATH) -> Dict[str, Any]:
    orders = load_work_orders(path)
    oid = order_id.strip().upper()
    for o in orders:
        if str(o.get("id", "")).upper() == oid:
            o["status"] = "APPROVED"
            o["updated_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            o.setdefault("execution_log", []).append(f"[{o['updated_at_utc']}] Aprovada pelo Criador.")
            _save_work_orders(orders, path=path)
            return {"ok": True, "order": o}
    return {"ok": False, "error": f"Ordem {oid} não encontrada."}


def reject_work_order(order_id: str, reason: str = "", path: Path = DEFAULT_WORK_ORDERS_PATH) -> Dict[str, Any]:
    orders = load_work_orders(path)
    oid = order_id.strip().upper()
    for o in orders:
        if str(o.get("id", "")).upper() == oid:
            o["status"] = "REJECTED"
            o["updated_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            o.setdefault("execution_log", []).append(f"[{o['updated_at_utc']}] Rejeitada pelo Criador. {reason}".strip())
            _save_work_orders(orders, path=path)
            return {"ok": True, "order": o}
    return {"ok": False, "error": f"Ordem {oid} não encontrada."}


def import_specialist_gaps_as_work_orders(
    snapshot: Dict[str, Any],
    knowledge_index: Any,
    path: Path = DEFAULT_WORK_ORDERS_PATH,
    specs_dir: Path = DEFAULT_SPECS_DIR,
) -> Dict[str, Any]:
    """Import live missing_gaps and good_ideas from the 100 Specialists into PROPOSED Work Orders."""
    ll = snapshot.get("learning_loop") or {}
    cs = ll.get("community_synthesis") or {}
    candidates = list(cs.get("missing_gaps") or []) + list(cs.get("good_ideas") or [])
    existing = load_work_orders(path)
    existing_titles = {str(o.get("title", "")).lower() for o in existing}

    created: List[Dict[str, Any]] = []
    for item in candidates[:6]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title or title.lower() in existing_titles:
            continue
        desc = str(item.get("description") or item.get("module") or title).strip()
        res = create_work_order(
            title=title,
            objective=f"Origem Comunidade 100 Especialistas ({item.get('module', 'core')}): {desc}",
            knowledge_index=knowledge_index,
            snapshot=snapshot,
            path=path,
            specs_dir=specs_dir,
        )
        if res.get("ok"):
            created.append(res["order"])
            existing_titles.add(title.lower())
    return {"ok": True, "created_count": len(created), "created": created}


def execute_work_order(
    order_id: str,
    mode: str = "verify_and_prepare",
    path: Path = DEFAULT_WORK_ORDERS_PATH,
    specs_dir: Path = DEFAULT_SPECS_DIR,
    repo_root: Path = REPO_ROOT,
) -> Dict[str, Any]:
    """Execute an APPROVED Work Order: baseline verification (or optional governed agent CLI) + re-test."""
    orders = load_work_orders(path)
    oid = order_id.strip().upper()
    target_order: Optional[Dict[str, Any]] = None
    for o in orders:
        if str(o.get("id", "")).upper() == oid:
            target_order = o
            break
    if not target_order:
        return {"ok": False, "error": f"Ordem {oid} não encontrada."}

    if target_order.get("status") not in ("APPROVED", "VERIFIED", "FAILED"):
        return {
            "ok": False,
            "requires_approval": True,
            "error": f"Ordem {oid} está com status '{target_order.get('status')}'. Aprove antes de executar.",
        }

    blocked = is_engineering_request_safe(f"{target_order.get('title', '')} {target_order.get('objective', '')}")
    if blocked:
        return {"ok": False, "blocked_by_guardrail": True, "error": blocked}

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    cli_note = ""
    if mode == "agent_cli":
        cli_exe = shutil.which("codex") or shutil.which("claude") or shutil.which("gemini")
        if not cli_exe:
            cli_note = "Nenhum CLI externo (codex/claude/gemini) encontrado; executada verificação baseline."
        else:
            spec_file = Path(specs_dir) / f"{oid}.md"
            prompt_txt = (
                f"Read {spec_file} and inspect only target files: {', '.join(target_order.get('target_files', []))}. "
                f"Never touch wallets, .secrets/.env, or financial endpoints."
            )
            cli_note = f"Especificação preparada para CLI {Path(cli_exe).name} ({len(prompt_txt)} chars)."

    ver = run_safe_verification_suite(
        suite_key=str(target_order.get("verification_suite") or "jarvis"),
        repo_root=repo_root,
        extra_py_files=list(target_order.get("target_files") or []),
    )
    target_order["status"] = "VERIFIED" if ver.get("ok") else "FAILED"
    target_order["updated_at_utc"] = now_utc
    log_entry = f"[{now_utc}] Execução ({mode}): suíte {ver.get('suite')} -> {ver.get('summary_line')}"
    if cli_note:
        log_entry += f" | {cli_note}"
    target_order.setdefault("execution_log", []).append(log_entry)
    _write_spec_markdown(target_order, specs_dir=specs_dir)
    _save_work_orders(orders, path=path)
    return {"ok": bool(ver.get("ok")), "order": target_order, "verification": ver}

