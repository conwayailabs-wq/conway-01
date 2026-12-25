"""scripts/sync_knowledge.py — CLI fino sobre a FONTE ÚNICA de conhecimento.

Forensic 2026-09-17: este arquivo era uma SEGUNDA implementação do mesmo
trabalho, e divergia da que o agente realmente usa:

  | | agent_core/learner.py | scripts/sync_knowledge.py (antes) |
  |---|---|---|
  | fonte  | memory/learned_lessons.json | memory/learned_lessons.json |
  | soul   | ROOT/SOUL.md (correto) | memory/soul.md (path MORTO) |
  | cache  | .quantusafe/local_ck.txt | .quantusafe/last_ck.txt |

Nenhuma das duas lia o conhecimento REAL (tabelas `lessons` / `agent_memory_v3`,
38k+ linhas). Duas implementações = duas verdades = drift garantido. Agora existe
UMA implementação (agent_core.learner) e este script só a invoca, de modo que a
CLI e o loop autônomo exportam exatamente o mesmo payload.

Uso:
    python scripts/sync_knowledge.py            # exporta + sincroniza
    python scripts/sync_knowledge.py --dry-run  # mostra o digest, não escreve
    python scripts/sync_knowledge.py --show     # imprime o payload (sem soul)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_core.learner import (  # noqa: E402
    _build_export_payload,
    sync_knowledge,
)


def _digest(payload: dict) -> str:
    mem = payload.get("memories", {}) or {}
    return (
        f"soul            : {len(payload.get('soul') or '')} chars\n"
        f"lessons         : {len(payload.get('lessons') or [])}\n"
        f"skills          : {len(payload.get('skills') or [])}\n"
        f"memorias (total): {mem.get('total', 0)}\n"
        f"memorias (envio): {mem.get('exported', 0)}\n"
        f"db              : {payload.get('sources', {}).get('db', '?')}"
    )


def main(argv: list[str]) -> int:
    payload = _build_export_payload()

    if "--show" in argv:
        redacted = dict(payload)
        redacted["soul"] = f"<{len(payload.get('soul') or '')} chars>"
        print(json.dumps(redacted, ensure_ascii=False, indent=2)[:4000])
        return 0

    print("=" * 62)
    print("KNOWLEDGE EXPORT — fonte canonica (SQLite + SOUL.md raiz)")
    print("=" * 62)
    print(_digest(payload))
    print("=" * 62)

    if "--dry-run" in argv:
        print("dry-run: nada foi escrito nem enviado.")
        return 0

    ok = sync_knowledge()
    print("SYNC OK" if ok else "SYNC FALHOU (ver logs/sync.log)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

