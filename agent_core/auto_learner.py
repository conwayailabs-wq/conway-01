"""
agent_core/auto_learner.py
==========================
Extrator autônomo de lições cognitivas a partir de eventos reais do sistema.

Fontes de aprendizado:
  1. audit_logs (level=ERROR ou WARNING não-trivial) → lição de falha
  2. lessons table (banco) → sincroniza com learned_lessons.json local
  3. self_improve_state → lições de evolução autônoma

Fluxo:
  - extract_lessons_from_audit_logs(limit) → lista de candidatas
  - commit_lesson_candidates(candidates) → grava no learned_lessons.json
  - run_auto_learn_cycle() → ponto de entrada completo (chamado pelo scheduler)

Nunca faz rede. Nunca assina. 100% read-only do banco.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

logger = logging.getLogger(__name__)

# Número máximo de lições candidatas por ciclo (evita spam)
MAX_CANDIDATES_PER_CYCLE = 5

# Erros conhecidos que não merecem lição (ruído operacional)
_SKIP_PATTERNS = [
    "rate_limit",
    "RATE_LIMIT",
    "idempotency",
    "UNIQUE constraint",
    "sandbox",
    "test_",
    "pytest",
]

def _load_local_lessons() -> list[dict]:
    path = ROOT / "memory" / "learned_lessons.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def _situation_already_known(situation_prefix: str, lessons: list[dict]) -> bool:
    """Verifica se já temos uma lição parecida (evita duplicatas)."""
    for l in lessons:
        if situation_prefix[:60].lower() in str(l.get("situation", "")).lower():
            return True
    return False


def extract_lessons_from_audit_logs(limit: int = 50) -> list[dict]:
    """
    Lê audit_logs do banco de produção e extrai candidatas a lição.
    Foca em erros e warnings relevantes não-triviais.
    Retorna lista de dicts com situation, decision, outcome.
    """
    candidates: list[dict] = []
    try:
        from database import get_db
        with get_db() as conn:
            rows = conn.execute(
                """
                SELECT log_type, level, message, details_json, timestamp
                FROM audit_logs
                WHERE level IN ('ERROR', 'WARN', 'WARNING', 'CRITICAL')
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    except Exception as exc:
        logger.warning("auto_learner: could not read audit_logs: %s", exc)
        return []

    existing = _load_local_lessons()
    seen_messages: set[str] = set()

    for row in rows:
        log_type, level, message, details_raw, ts = row
        message = message or ""
        details_raw = details_raw or "{}"

        # Pular ruído operacional
        skip = any(p in message for p in _SKIP_PATTERNS)
        if skip:
            continue

        # Pular duplicatas na mesma extração
        key = message[:80]
        if key in seen_messages:
            continue
        seen_messages.add(key)

        # Pular se já temos lição similar
        if _situation_already_known(message[:60], existing):
            continue

        # Parsear detalhes
        try:
            details = json.loads(details_raw) if details_raw.strip() else {}
        except Exception:
            details = {}

        # Formatar lição candidata
        situation = f"[AUTO-EXTRAÍDO de audit_logs | {level} | {log_type}] {message[:200]}"
        decision = (
            "Incidente detectado automaticamente pelo auto_learner. "
            "Requer revisão humana para confirmar causa-raiz e ação corretiva."
        )
        outcome = (
            f"Registrado para análise. Detalhes: {json.dumps(details, ensure_ascii=False)[:300]}"
            if details else "Registrado para análise. Sem detalhes adicionais."
        )

        candidates.append({
            "situation": situation,
            "decision": decision,
            "outcome": outcome,
            "source": "auto_learner",
            "audit_level": level,
            "audit_type": log_type,
            "extracted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })

        if len(candidates) >= MAX_CANDIDATES_PER_CYCLE:
            break

    return candidates


def extract_lessons_from_db_lessons_table() -> list[dict]:
    """
    Sincroniza a tabela `lessons` do banco (escrita pelo agente cognitivo)
    com o arquivo learned_lessons.json local.
    """
    candidates: list[dict] = []
    try:
        from database import get_db
        with get_db() as conn:
            # Verificar se a tabela tem as colunas esperadas
            cols = [r[1] for r in conn.execute("PRAGMA table_info(lessons)").fetchall()]
            if not cols:
                return []

            # Mapear colunas disponíveis (incluindo schema real: name, summary, provenance)
            has_situation = "situation" in cols
            has_decision = "decision" in cols
            has_outcome = "outcome" in cols
            has_content = "content" in cols  # schema alternativo
            has_summary = "summary" in cols and "name" in cols

            if has_summary:
                rows = conn.execute(
                    "SELECT name, summary, provenance FROM lessons ORDER BY created_at DESC LIMIT 25"
                ).fetchall()
                existing = _load_local_lessons()
                for name, summary, prov in rows:
                    sit = f"[DB lesson: {name}] {str(summary or '')[:180]}"
                    if summary and not _situation_already_known(sit[:60], existing):
                        candidates.append({
                            "situation": sit,
                            "decision": str(summary or ""),
                            "outcome": f"Provenance: {str(prov or 'verified')[:200]}",
                            "source": "db_lessons_table",
                            "extracted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        })
            elif has_situation and has_decision:
                rows = conn.execute(
                    "SELECT situation, decision, outcome FROM lessons ORDER BY rowid DESC LIMIT 20"
                ).fetchall()
                existing = _load_local_lessons()
                for sit, dec, out in rows:
                    if sit and not _situation_already_known(str(sit)[:60], existing):
                        candidates.append({
                            "situation": str(sit),
                            "decision": str(dec or ""),
                            "outcome": str(out or ""),
                            "source": "db_lessons_table",
                            "extracted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        })
            elif has_content:
                rows = conn.execute(
                    "SELECT content FROM lessons ORDER BY rowid DESC LIMIT 20"
                ).fetchall()
                existing = _load_local_lessons()
                for (content,) in rows:
                    content = str(content or "")
                    if content and not _situation_already_known(content[:60], existing):
                        candidates.append({
                            "situation": f"[DB lessons] {content[:200]}",
                            "decision": "Lição registrada pelo agente cognitivo.",
                            "outcome": "Integrada ao learned_lessons.json.",
                            "source": "db_lessons_table",
                            "extracted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        })
    except Exception as exc:
        logger.warning("auto_learner: could not read lessons table: %s", exc)

    return candidates


def commit_lesson_candidates(candidates: list[dict]) -> int:
    """
    Grava lições candidatas no learned_lessons.json.
    Retorna o número de lições novas gravadas.
    """
    if not candidates:
        return 0

    from agent_core.injection_defense import contains_override_markers
    from agent_core.learner import add_lesson

    committed = 0
    for c in candidates:
        sit = str(c.get("situation", "") or "")
        dec = str(c.get("decision", "") or "")
        out = str(c.get("outcome", "") or "")
        if any(contains_override_markers(field) for field in (sit, dec, out) if field):
            logger.warning("auto_learner: rejected candidate containing override/injection markers")
            continue
        try:
            add_lesson(
                situation=sit,
                decision=dec,
                outcome=out,
                source=c.get("source", "auto_learner"),
                metadata={"extracted_at": c.get("extracted_at")},
            )
            committed += 1
        except Exception as exc:
            logger.warning("auto_learner: failed to commit lesson: %s", exc)

    return committed


def run_auto_learn_cycle(notify: bool = True) -> dict[str, Any]:
    """
    Ponto de entrada completo do ciclo de auto-aprendizado.
    Chamado pelo DAILY_SYSTEM_REPORT handler ou manualmente.

    Retorna resumo do ciclo.
    """
    start = time.time()
    report: dict[str, Any] = {
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "audit_candidates": 0,
        "db_candidates": 0,
        "committed": 0,
        "total_lessons_after": 0,
        "errors": [],
    }

    # 1. Extrair de audit_logs
    try:
        audit_candidates = extract_lessons_from_audit_logs(limit=100)
        report["audit_candidates"] = len(audit_candidates)
    except Exception as exc:
        report["errors"].append(f"audit_logs: {exc}")
        audit_candidates = []

    # 2. Extrair de tabela lessons
    try:
        db_candidates = extract_lessons_from_db_lessons_table()
        report["db_candidates"] = len(db_candidates)
    except Exception as exc:
        report["errors"].append(f"db_lessons: {exc}")
        db_candidates = []

    # 3. Combinar e limitar
    all_candidates = (audit_candidates + db_candidates)[:MAX_CANDIDATES_PER_CYCLE]

    # 4. Gravar
    committed = 0
    try:
        committed = commit_lesson_candidates(all_candidates)
        report["committed"] = committed
    except Exception as exc:
        report["errors"].append(f"commit: {exc}")

    # 5. Contar total
    try:
        lessons = json.loads((ROOT / "memory" / "learned_lessons.json").read_text(encoding="utf-8"))
        report["total_lessons_after"] = len(lessons)
    except Exception:
        pass

    report["elapsed_s"] = round(time.time() - start, 2)
    report["ok"] = len(report["errors"]) == 0

    # 6. Notificar operador se houver novas lições
    if notify and committed > 0:
        try:
            from agent_core.notifier import send_telegram_alert
            msg = (
                f"🧠 *AUTO-LEARNER* — {committed} nova(s) lição(ões) extraída(s)\n"
                f"📚 Total acumulado: {report['total_lessons_after']} lições\n"
                f"🔍 Fontes: audit_logs ({report['audit_candidates']}) | "
                f"db_lessons ({report['db_candidates']})"
            )
            send_telegram_alert(msg, category="auto_learner")
        except Exception as notify_exc:
            logger.warning("auto_learner: Telegram notify failed: %s", notify_exc)

    logger.info(
        "auto_learn_cycle done: committed=%d total=%d elapsed=%.2fs errors=%s",
        committed, report["total_lessons_after"], report["elapsed_s"], report["errors"]
    )
    return report


if __name__ == "__main__":
    import logging as _logging
    _logging.basicConfig(level=_logging.INFO)
    result = run_auto_learn_cycle(notify=False)
    print(json.dumps(result, indent=2, ensure_ascii=False))

