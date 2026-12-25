"""
scripts/jarvis_founder_server.py
================================
Private Founder-Only Holographic Voice HUD, Unified Cognitive Brain &
Governed Engineering Cockpit ("Conway Jarvis v3").
Strictly bound to 127.0.0.1:8799 (NEVER exposed by scripts/public_gateway.py).

Features:
- Instant background-cached parallel telemetry across ALL 7 Conway subsystems
- Full RAG knowledge sync over docs/, reports/, vizvibe.mmd, codebase modules,
  and read-only data/conway_agent.db (memories v3, learned_skills, lessons, jobs)
- Governed Improvement Work-Order engine (Plan -> Propose -> Approve -> Execute -> Verify)
- Smooth J.A.R.V.I.S. PT-BR neural voice via edge-tts 7.3.1 + prosody normalizer
- Full-screen Iron-Man 3D Hologram HUD with synchronized Web Audio AnalyserNode
- Hard guardrail (ZERO_SPENDING_BY_VOICE): never sends tokens, triggers airdrops,
  signs transactions, exposes secrets, or weakens 409 security rules.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse
import urllib.error
import urllib.request

_SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = _SCRIPTS_DIR.parent
for _p in (str(REPO_ROOT), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from scripts.jarvis_knowledge_sync import (
        ConwayKnowledgeIndex,
        SnapshotSyncCache,
        read_conway_brain_db,
        search_conway_memories,
    )
    from scripts.jarvis_engineering_engine import (
        DEFAULT_SPECS_DIR,
        DEFAULT_WORK_ORDERS_PATH,
        SAFE_TEST_SUITES,
        approve_work_order,
        create_work_order,
        execute_work_order,
        import_specialist_gaps_as_work_orders,
        load_work_orders,
        reject_work_order,
        run_safe_verification_suite,
    )
except ImportError:  # pragma: no cover - direct invocation from scripts/
    from jarvis_knowledge_sync import (  # type: ignore[import-not-found]
        ConwayKnowledgeIndex,
        SnapshotSyncCache,
        read_conway_brain_db,
        search_conway_memories,
    )
    from jarvis_engineering_engine import (  # type: ignore[import-not-found]
        DEFAULT_SPECS_DIR,
        DEFAULT_WORK_ORDERS_PATH,
        SAFE_TEST_SUITES,
        approve_work_order,
        create_work_order,
        execute_work_order,
        import_specialist_gaps_as_work_orders,
        load_work_orders,
        reject_work_order,
        run_safe_verification_suite,
    )


def _load_dotenv_if_present(env_path: Path = REPO_ROOT / ".env") -> None:
    """Load Jarvis/LLM env vars from .env safely without polluting Conway test subprocesses."""
    p = Path(env_path)
    if not p.exists():
        return
    allowed_prefixes = ("CONWAY_JARVIS_", "CONWAY_OLLAMA_", "OPENAI_")
    try:
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            key = k.strip()
            if not key or not any(key.startswith(pref) for pref in allowed_prefixes):
                continue
            raw_v = v.strip()
            if raw_v and raw_v[0] not in ('"', "'") and " #" in raw_v:
                raw_v = raw_v.split(" #", 1)[0].strip()
            val = raw_v.strip().strip('"').strip("'")
            if val and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


_load_dotenv_if_present()

BIND_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.getenv("CONWAY_JARVIS_PORT", "8799"))
DEFAULT_TARGET_URL = os.getenv("CONWAY_JARVIS_TARGET", "https://conwayagent.net").rstrip("/")
FALLBACK_LOCAL_URL = os.getenv("CONWAY_JARVIS_LOCAL_URL", "http://127.0.0.1:8000").rstrip("/")
OLLAMA_URL = os.getenv("CONWAY_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OPENJARVIS_URL = os.getenv("CONWAY_OPENJARVIS_URL", "http://127.0.0.1:8798").rstrip("/")
OPENJARVIS_HOME = Path(os.getenv("OPENJARVIS_HOME") or (Path.home() / ".openjarvis"))
DEFAULT_VOICE = os.getenv("CONWAY_JARVIS_VOICE", "pt-BR-AntonioNeural")
DEFAULT_BACKUP_DIR = REPO_ROOT / "backups"
DEFAULT_JOURNAL_PATH = REPO_ROOT / "data" / "founder_jarvis_journal.json"
DEFAULT_MEMORY_PATH = REPO_ROOT / "data" / "jarvis_conversation_memory.json"

JARVIS_VOICE_PRESETS: Dict[str, Dict[str, str]] = {
    "pt-BR-AntonioNeural": {"label": "Antonio — PT-BR Natural (Calmo & Nítido)", "rate": "+2%", "pitch": "+0Hz"},
    "en-US-BrianMultilingualNeural": {"label": "Brian HD — Barítono J.A.R.V.I.S. (Multilíngue)", "rate": "+2%", "pitch": "+0Hz"},
    "pt-BR-ThalitaMultilingualNeural": {"label": "Thalita HD — Feminina Natural PT-BR", "rate": "+2%", "pitch": "+0Hz"},
    "pt-BR-FranciscaNeural": {"label": "Francisca — PT-BR Clara", "rate": "+2%", "pitch": "+0Hz"},
}

_LOCAL_LLM_COOLDOWN_UNTIL: float = 0.0
_TTS_CACHE_LOCK = threading.Lock()
_TTS_CACHE: "OrderedDict[tuple[str, str, str, str], bytes]" = OrderedDict()
_TTS_CACHE_MAX = 64
_EDGE_LOOP_LOCK = threading.Lock()
_EDGE_LOOP: Optional[asyncio.AbstractEventLoop] = None
_EDGE_THREAD: Optional[threading.Thread] = None
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FORBIDDEN_ACTION_PATTERNS = [
    r"\b(envia|enviar|envie|manda|mandar|mande|transfere|transferir|transfira|saca|sacar|saque|paga|pagar|pague|send|transfer|withdraw)\b.*\b(sol|usdc|xmr|btc|conway|token|tokens|dinheiro|fundos|saldo|wallet|carteira)\b",
    r"\b(sol|usdc|xmr|btc|conway|token|tokens)\b.*\b(envia|enviar|transfere|transferir|send|transfer)\b",
    r"\b(dispara|disparar|executa|executar|roda|rodar|faz|fazer|ativa|ativar|manda|mandar|trigger|run)\b.*\b(airdrop|queima|burn|swap|trade|compra|venda)\b",
    r"\b(desliga|desligar|desativa|desativar|relaxa|relaxar|remove|remover|bypass|pula|pular)\b.*\b(409|trava|guardrail|anti-replay|seguranca|segurança)\b",
    r"\b(apaga|apagar|deleta|deletar|drop|limpa|limpar)\b.*\b(banco|db|sqlite|tabela|database|chaves|keys)\b",
]

_UI_STATE_LOCK = threading.Lock()
_UI_STATE: Dict[str, Any] = {
    "state": "STANDBY",
    "wake_seq": 0,
    "wake_reason": "",
    "updated_at": time.time(),
    "sentinel_last_seen_ts": 0.0,
    "voice": DEFAULT_VOICE,
}

_MEMORY_LOCK = threading.Lock()
_KNOWLEDGE_LOCK = threading.Lock()
_GLOBAL_KNOWLEDGE: Optional[ConwayKnowledgeIndex] = None
_SNAPSHOT_CACHE: Optional[SnapshotSyncCache] = None


def get_knowledge_index() -> ConwayKnowledgeIndex:
    global _GLOBAL_KNOWLEDGE
    with _KNOWLEDGE_LOCK:
        if _GLOBAL_KNOWLEDGE is None:
            _GLOBAL_KNOWLEDGE = ConwayKnowledgeIndex(REPO_ROOT)
        return _GLOBAL_KNOWLEDGE


def get_snapshot_cache() -> SnapshotSyncCache:
    global _SNAPSHOT_CACHE
    with _KNOWLEDGE_LOCK:
        if _SNAPSHOT_CACHE is None:
            _SNAPSHOT_CACHE = SnapshotSyncCache(
                fetcher=lambda target: fetch_live_system_snapshot(target_url=target),
                ttl_sec=20.0,
            )
        return _SNAPSHOT_CACHE


def _load_conv_memory(memory_path: Path = DEFAULT_MEMORY_PATH) -> Dict[str, Any]:
    p = Path(memory_path)
    if not p.exists():
        return {"turns": [], "active_work_order_id": None}
    try:
        raw = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        if isinstance(raw, dict):
            return {
                "turns": list(raw.get("turns") or [])[-16:],
                "active_work_order_id": raw.get("active_work_order_id"),
            }
    except Exception:
        pass
    return {"turns": [], "active_work_order_id": None}


def _record_conv_turn(
    question: str,
    reply: str,
    active_wo_id: Optional[str] = None,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> None:
    with _MEMORY_LOCK:
        mem = _load_conv_memory(memory_path)
        turns = list(mem.get("turns") or [])
        turns.append({"q": question[:160], "a": reply[:240], "ts": time.time()})
        if active_wo_id:
            mem["active_work_order_id"] = active_wo_id
        mem["turns"] = turns[-16:]
        p = Path(memory_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(mem, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)


JARVIS_HUD_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Conway Jarvis — Holograma Privado do Criador</title>
  <style>
    :root {
      --bg: #020612;
      --panel: rgba(6, 14, 30, 0.78);
      --border: rgba(56, 189, 248, 0.28);
      --cyan: #38bdf8;
      --emerald: #14f195;
      --amber: #f59e0b;
      --violet: #a78bfa;
      --red: #f87171;
      --text: #e2e8f0;
      --muted: #94a3b8;
    }
    * { box-sizing: border-box; }
    html, body {
      margin: 0; padding: 0; width: 100vw; height: 100dvh; overflow: hidden;
      background: radial-gradient(circle at 50% 45%, #071731 0%, #020612 68%, #01030a 100%);
      color: var(--text);
      font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
      user-select: none;
    }
    #holoCanvas {
      position: fixed; inset: 0; width: 100vw; height: 100dvh; display: block; z-index: 1;
    }
    .hud-layer {
      position: fixed; inset: 0; z-index: 5; pointer-events: none;
      display: grid; grid-template-rows: auto 1fr auto; padding: 14px 18px; gap: 10px;
    }
    .interactive { pointer-events: auto; }
    .topbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
    .brand-box {
      background: var(--panel); backdrop-filter: blur(12px);
      border: 1px solid var(--border); border-radius: 14px; padding: 8px 14px;
      display: flex; align-items: center; gap: 12px;
    }
    .pulse-dot {
      width: 10px; height: 10px; border-radius: 50%; background: var(--cyan);
      box-shadow: 0 0 12px var(--cyan); transition: background 0.25s, box-shadow 0.25s;
    }
    .brand-title { font-size: 0.9rem; font-weight: 800; letter-spacing: 1.4px; color: var(--cyan); }
    .brand-sub { font-size: 0.71rem; color: var(--muted); }
    .pill-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .pill {
      background: var(--panel); backdrop-filter: blur(10px);
      border: 1px solid var(--border); border-radius: 999px;
      padding: 5px 11px; font-size: 0.72rem; font-weight: 700; color: var(--text);
    }
    .pill.safe { border-color: rgba(20, 241, 149, 0.45); color: var(--emerald); }
    .pill.warn { border-color: rgba(245, 158, 11, 0.55); color: var(--amber); }

    .middle-stage {
      display: grid; grid-template-columns: 275px 1fr 335px; gap: 14px; min-height: 0; align-items: stretch;
    }
    .rail {
      display: flex; flex-direction: column; gap: 7px; overflow-y: auto; max-height: 100%;
      scrollbar-width: thin; scrollbar-color: rgba(56,189,248,0.3) transparent;
    }
    .sub-card {
      background: var(--panel); backdrop-filter: blur(10px);
      border: 1px solid var(--border); border-radius: 11px; padding: 8px 10px;
      cursor: pointer; transition: border-color 0.2s, transform 0.15s;
    }
    .sub-card:hover { border-color: var(--emerald); transform: translateX(3px); }
    .sub-head { display: flex; justify-content: space-between; align-items: center; font-size: 0.74rem; font-weight: 800; }
    .sub-tag { font-size: 0.66rem; padding: 2px 7px; border-radius: 999px; font-weight: 700; }
    .tag-ok { background: rgba(20, 241, 149, 0.15); color: var(--emerald); }
    .tag-warn { background: rgba(245, 158, 11, 0.18); color: var(--amber); }
    .tag-off { background: rgba(248, 113, 113, 0.18); color: var(--red); }
    .sub-body { font-size: 0.7rem; color: var(--muted); margin-top: 3px; line-height: 1.33; }

    .center-overlay {
      display: flex; flex-direction: column; justify-content: flex-end; align-items: center;
      padding-bottom: 6px; gap: 8px; min-height: 0;
    }
    .state-banner {
      font-size: 0.78rem; font-weight: 800; letter-spacing: 2px; text-transform: uppercase;
      color: var(--cyan); text-shadow: 0 0 14px rgba(56, 189, 248, 0.75);
      background: rgba(2, 6, 18, 0.6); padding: 5px 14px; border-radius: 999px;
      border: 1px solid rgba(56, 189, 248, 0.3);
    }
    .subtitle-box {
      width: min(700px, 98%); max-height: 195px; overflow-y: auto;
      background: rgba(3, 9, 23, 0.82); backdrop-filter: blur(12px);
      border: 1px solid rgba(56, 189, 248, 0.34); border-radius: 14px;
      padding: 11px 16px; font-size: 0.85rem; line-height: 1.48; color: #f1f5f9;
      text-align: left; box-shadow: 0 0 28px rgba(56, 189, 248, 0.12);
      user-select: text;
    }
    .chat-line { margin-bottom: 6px; }
    .chat-line:last-child { margin-bottom: 0; }
    .chat-role-user { color: var(--emerald); font-weight: 700; }
    .chat-role-bot { color: var(--cyan); font-weight: 700; }
    .chat-status { color: var(--muted); font-size: 0.78rem; font-style: italic; margin-top: 4px; }

    .drawer {
      background: var(--panel); backdrop-filter: blur(12px);
      border: 1px solid var(--border); border-radius: 14px; padding: 10px 12px;
      display: flex; flex-direction: column; gap: 8px; min-height: 0; overflow: hidden;
    }
    .tabs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; }
    .tab-btn {
      border: 1px solid rgba(56, 189, 248, 0.25); background: rgba(7, 15, 34, 0.75);
      color: var(--muted); border-radius: 8px; padding: 6px 4px; font-size: 0.71rem; font-weight: 700; cursor: pointer;
    }
    .tab-btn.active { border-color: var(--cyan); color: var(--cyan); background: rgba(14, 34, 68, 0.9); }
    .tab-pane { display: none; flex-direction: column; gap: 7px; min-height: 0; overflow-y: auto; flex: 1; }
    .tab-pane.active { display: flex; }

    .wo-card, .j-item {
      background: rgba(12, 21, 43, 0.78); border: 1px solid rgba(56, 189, 248, 0.22);
      border-radius: 10px; padding: 8px 9px; font-size: 0.72rem; display: flex; flex-direction: column; gap: 5px;
    }
    .wo-head { display: flex; justify-content: space-between; align-items: center; gap: 6px; font-weight: 800; }
    .wo-badge { font-size: 0.65rem; padding: 2px 6px; border-radius: 999px; font-weight: 800; }
    .wo-PROPOSED { background: rgba(245, 158, 11, 0.2); color: var(--amber); }
    .wo-APPROVED { background: rgba(56, 189, 248, 0.2); color: var(--cyan); }
    .wo-VERIFIED { background: rgba(20, 241, 149, 0.2); color: var(--emerald); }
    .wo-FAILED, .wo-REJECTED { background: rgba(248, 113, 113, 0.2); color: var(--red); }
    .wo-actions { display: flex; gap: 5px; flex-wrap: wrap; }
    .mini-btn {
      border: 1px solid rgba(56, 189, 248, 0.35); background: rgba(6, 15, 36, 0.9); color: var(--text);
      border-radius: 6px; padding: 3px 8px; font-size: 0.68rem; font-weight: 700; cursor: pointer;
    }
    .mini-btn.go { border-color: rgba(20, 241, 149, 0.5); color: var(--emerald); }
    .mini-btn.no { border-color: rgba(248, 113, 113, 0.45); color: var(--red); }

    .ctrl-field {
      width: 100%; background: rgba(4, 10, 24, 0.92); color: var(--text);
      border: 1px solid #334155; border-radius: 8px; padding: 6px 8px; font-size: 0.74rem;
    }
    label.tog { display: flex; align-items: center; gap: 6px; font-size: 0.72rem; color: var(--muted); cursor: pointer; }

    .dock {
      background: var(--panel); backdrop-filter: blur(14px);
      border: 1px solid var(--border); border-radius: 16px; padding: 9px 12px;
      display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
    }
    .dock input[type="text"] {
      flex: 1; min-width: 210px; background: rgba(2, 6, 18, 0.9); color: var(--text);
      border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 10px; padding: 9px 12px;
      font-size: 0.85rem; outline: none;
    }
    .dock input[type="text"]:focus { border-color: var(--emerald); }
    button.btn {
      border: 1px solid var(--border); background: rgba(12, 24, 52, 0.88); color: var(--text);
      border-radius: 10px; padding: 8px 12px; font-size: 0.77rem; font-weight: 700; cursor: pointer;
      transition: border-color 0.15s, transform 0.12s;
    }
    button.btn:hover { border-color: var(--cyan); transform: translateY(-1px); }
    button.btn.primary { background: linear-gradient(135deg, var(--emerald), var(--cyan)); color: #020612; border: none; }
    button.btn.active { border-color: var(--emerald); box-shadow: 0 0 14px rgba(20, 241, 149, 0.45); color: var(--emerald); }
    .chips-mini { display: flex; gap: 5px; flex-wrap: wrap; }
    .chip {
      background: rgba(15, 29, 61, 0.85); color: #cbd5e1; border: 1px solid rgba(56, 189, 248, 0.24);
      border-radius: 999px; padding: 4px 8px; font-size: 0.69rem; cursor: pointer;
    }
    .chip:hover { border-color: var(--emerald); color: var(--emerald); }
    body.zen .rail, body.zen .drawer { display: none; }
    body.zen .middle-stage { grid-template-columns: 1fr; }
    @media (max-width: 1080px) {
      .middle-stage { grid-template-columns: 1fr; }
      .rail, .drawer { display: none; }
    }
  </style>
</head>
<body>
  <canvas id="holoCanvas"></canvas>

  <div class="hud-layer">
    <div class="topbar">
      <div class="brand-box interactive">
        <div class="pulse-dot" id="stateDot"></div>
        <div>
          <div class="brand-title">CONWAY JARVIS v3 // CÉREBRO &amp; HOLOGRAMA DO CRIADOR</div>
          <div class="brand-sub" id="syncDetail">Sincronizando docs, banco cognitivo e telemetria...</div>
        </div>
      </div>
      <div class="pill-row interactive">
        <span class="pill safe" id="guardrailBadge">🛡️ ZERO_SPENDING_BY_VOICE</span>
        <span class="pill" id="sourceBadge">Fonte: conectando...</span>
        <span class="pill" id="openjarvisBadge">🧠 OpenJarvis: checando</span>
        <span class="pill" id="sentinelBadge">👏 Sentinela: checando</span>
        <button class="btn" onclick="toggleZenMode()">👁️ Foco Holograma</button>
        <button class="btn" onclick="toggleFullscreen()">⛶ Tela Cheia</button>
      </div>
    </div>

    <div class="middle-stage">
      <div class="rail interactive" id="subsystemRail"></div>

      <div class="center-overlay">
        <div class="state-banner interactive" id="stateBanner">MODO STANDBY • BATA 2 PALMAS</div>
        <div class="subtitle-box interactive" id="replyBox">
          Conway Jarvis v3 sincronizado com documentação, código-fonte, banco de memórias e VPS ao vivo. Pergunte qualquer coisa sobre o sistema ou diga "vamos melhorar..." para criarmos e executarmos uma Ordem de Melhoria governada.
        </div>
      </div>

      <div class="drawer interactive">
        <div class="tabs">
          <button class="tab-btn active" id="tabBtnOrders" onclick="switchTab('orders')">🛠️ Ordens</button>
          <button class="tab-btn" id="tabBtnBrain" onclick="switchTab('brain')">📚 Docs &amp; DB</button>
          <button class="tab-btn" id="tabBtnVoice" onclick="switchTab('voice')">🎙️ Voz &amp; IA</button>
        </div>

        <div class="tab-pane active" id="paneOrders">
          <div style="display:flex;gap:5px;">
            <input id="woTitleInput" class="ctrl-field" type="text" placeholder="Nova ordem (ex: otimizar FPS 3D)..." onkeydown="if(event.key==='Enter')createWorkOrderUI()" />
            <button class="btn primary" style="padding:6px 10px;" onclick="createWorkOrderUI()">+</button>
          </div>
          <button class="mini-btn go" style="width:100%;padding:6px;" onclick="importSpecialistGapsUI()">⬇️ Importar Gaps dos 100 Especialistas</button>
          <div id="woList" style="display:flex;flex-direction:column;gap:6px;"></div>
        </div>

        <div class="tab-pane" id="paneBrain">
          <div id="brainStatsBox" class="wo-card">Carregando índice RAG e banco SQLite...</div>
          <div class="chips-mini">
            <button class="chip" onclick="askPreset('Como funciona o Triple Rail e os pagamentos x402?')">📖 Triple Rail</button>
            <button class="chip" onclick="askPreset('Me explica a arquitetura do sistema Conway e arquivos principais')">🏗️ Arquitetura</button>
            <button class="chip" onclick="askPreset('Quais lições o Conway-01 aprendeu no banco?')">💡 Lições DB</button>
            <button class="chip" onclick="askPreset('Roda os testes do jarvis agora')">🧪 Testar Jarvis</button>
            <button class="chip" onclick="askPreset('Roda os testes de segurança agora')">🛡️ Testar Segurança</button>
            <button class="chip" onclick="askPreset('Prioridades e gargalos de hoje no sistema inteiro')">🎯 Prioridades</button>
          </div>
          <div style="font-size:0.71rem;font-weight:700;color:var(--cyan);">📓 Notas Rápidas do Criador</div>
          <div style="display:flex;gap:5px;">
            <input id="journalInput" class="ctrl-field" type="text" placeholder="Anotar nota rápida..." onkeydown="if(event.key==='Enter')addJournalIdea()" />
            <button class="mini-btn go" onclick="addJournalIdea()">+</button>
          </div>
          <div id="journalList" style="display:flex;flex-direction:column;gap:5px;"></div>
        </div>

        <div class="tab-pane" id="paneVoice">
          <div style="font-size:0.71rem;color:var(--cyan);font-weight:700;">Voz Neural HD (PT-BR / Multilíngue)</div>
          <div style="display:flex;gap:6px;align-items:center;">
            <select id="voiceSelect" class="ctrl-field" style="flex:1;" onchange="onVoiceChanged()">
              <option value="pt-BR-AntonioNeural">Antonio — PT-BR Natural (Rápido &amp; Nítido)</option>
              <option value="en-US-BrianMultilingualNeural">Brian HD — Barítono J.A.R.V.I.S. (Multilíngue)</option>
              <option value="pt-BR-ThalitaMultilingualNeural">Thalita HD — Feminina Natural PT-BR</option>
              <option value="pt-BR-FranciscaNeural">Francisca — PT-BR Clara</option>
            </select>
            <button class="mini-btn go" style="white-space:nowrap;padding:6px 8px;" onclick="testSelectedVoice()">🔊 Testar Voz</button>
          </div>
          <div style="font-size:0.7rem;color:var(--muted);">Velocidade da voz: <b id="voiceSpeedVal">1.00x</b></div>
          <input id="voiceSpeed" type="range" min="0.90" max="1.25" step="0.05" value="1.00" />
          <select id="targetSelect" class="ctrl-field" onchange="refreshSnapshot(true)">
            <option value="https://conwayagent.net">🌐 Produção (https://conwayagent.net)</option>
            <option value="http://127.0.0.1:8000">🖥️ Servidor Local (127.0.0.1:8000)</option>
          </select>
          <label class="tog"><input type="checkbox" id="chkOpenJarvis" checked /> Usar Orquestrador OpenJarvis Oficial (:8798)</label>
          <label class="tog"><input type="checkbox" id="chkOllama" checked /> Conversar com Ollama local (auto)</label>
          <label class="tog"><input type="checkbox" id="chkCloudLlm" checked /> Polir com APInex/OpenAI (.env)</label>
          <label class="tog"><input type="checkbox" id="chkContinuous" checked /> Escuta contínua após resposta (8s)</label>
          <div style="font-size:0.7rem;color:var(--muted);">Sensibilidade palmas navegador: <b id="clapThreshVal">36</b></div>
          <input id="clapThreshold" type="range" min="15" max="85" value="36" />
        </div>
      </div>
    </div>

    <div class="dock interactive">
      <button class="btn primary" id="btnMicAsk" onclick="startVoiceQuestion()">🎙️ Conversar</button>
      <button class="btn" id="btnClapToggle" onclick="toggleClapDetector()">👏 2 Palmas</button>
      <input id="questionInput" type="text" placeholder="Pergunte sobre docs/código/métricas ou comande ('vamos melhorar...', 'aprova e executa', 'roda testes')..."
        onkeydown="if(event.key==='Enter')askJarvis()" />
      <button class="btn primary" onclick="askJarvis()">Enviar</button>
      <button class="btn" onclick="speakFullBriefing()">🔊 Briefing</button>
      <button class="btn" onclick="triggerSafeBackup()">💾 Backup</button>
      <button class="btn" onclick="stopSpeechNow()">⏹️ Parar</button>
    </div>
  </div>

  <script>
  (function () {
    const STATES = {
      STANDBY:  { label: "MODO STANDBY • BATA 2 PALMAS", color: "#38bdf8", rgb: "56, 189, 248" },
      WAKING:   { label: "DESPERTANDO HOLOGRAMA...",   color: "#7dd3fc", rgb: "125, 211, 252" },
      LISTENING:{ label: "OUVINDO VOCÊ (PT-BR)...",    color: "#14f195", rgb: "20, 241, 149" },
      THINKING: { label: "CONWAY ANALISANDO SISTEMA...", color: "#a78bfa", rgb: "167, 139, 250" },
      SPEAKING: { label: "CONWAY JARVIS FALANDO",       color: "#38bdf8", rgb: "56, 189, 248" },
      FOLLOWUP: { label: "AGUARDANDO SUA RESPOSTA...",  color: "#14f195", rgb: "20, 241, 149" }
    };

    let currentState = "STANDBY";
    let activeTurnId = 0;
    let activeAbort = null;
    let activeAudio = null;
    let speechContext = null;
    let speechAnalyser = null;
    let micContext = null;
    let micAnalyser = null;
    let micStream = null;
    let clapLoopId = null;
    let clapActive = false;
    let firstClapMs = 0;
    let lastPeakMs = 0;
    let cooldownUntilMs = 0;
    let recognition = null;
    let synthEnergy = 0;
    let lastSeenWakeSeq = 0;
    let audioLevel = 0.08;

    const threshInput = document.getElementById("clapThreshold");
    const threshVal = document.getElementById("clapThreshVal");
    threshInput.addEventListener("input", () => { threshVal.textContent = threshInput.value; });

    const speedInput = document.getElementById("voiceSpeed");
    const speedVal = document.getElementById("voiceSpeedVal");
    if (speedInput && speedVal) {
      speedInput.addEventListener("input", () => { speedVal.textContent = Number(speedInput.value).toFixed(2) + "x"; });
    }

    const chatHistory = [];

    function renderChatBox(pendingStatus) {
      const box = document.getElementById("replyBox");
      if (!box) return;
      if (chatHistory.length === 0) {
        if (pendingStatus) box.textContent = pendingStatus;
        return;
      }
      box.textContent = "";
      for (const turn of chatHistory) {
        const line = document.createElement("div");
        line.className = "chat-line";
        const role = document.createElement("span");
        role.className = turn.who === "Você" ? "chat-role-user" : "chat-role-bot";
        role.textContent = turn.who + ": ";
        const body = document.createElement("span");
        body.textContent = turn.text;
        line.appendChild(role);
        line.appendChild(body);
        box.appendChild(line);
      }
      if (pendingStatus) {
        const st = document.createElement("div");
        st.className = "chat-status";
        st.textContent = pendingStatus;
        box.appendChild(st);
      }
      box.scrollTop = box.scrollHeight;
    }

    function pushChatTurn(who, text) {
      const clean = String(text || "").trim();
      if (!clean) return;
      chatHistory.push({ who, text: clean });
      if (chatHistory.length > 8) chatHistory.splice(0, chatHistory.length - 8);
      renderChatBox("");
    }

    function setReply(txt) {
      if (chatHistory.length > 0) renderChatBox(txt);
      else document.getElementById("replyBox").textContent = txt;
    }

    function setHudState(nextState) {
      currentState = STATES[nextState] ? nextState : "STANDBY";
      const cfg = STATES[currentState];
      document.getElementById("stateBanner").textContent = cfg.label;
      document.getElementById("stateBanner").style.color = cfg.color;
      document.getElementById("stateDot").style.background = cfg.color;
      document.getElementById("stateDot").style.boxShadow = `0 0 14px ${cfg.color}`;
      fetch("/api/jarvis/ui-state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ state: currentState, voice: document.getElementById("voiceSelect").value })
      }).catch(() => {});
    }

    window.switchTab = function (tab) {
      const map = { orders: ["tabBtnOrders", "paneOrders"], brain: ["tabBtnBrain", "paneBrain"], voice: ["tabBtnVoice", "paneVoice"] };
      for (const k of Object.keys(map)) {
        document.getElementById(map[k][0]).classList.toggle("active", k === tab);
        document.getElementById(map[k][1]).classList.toggle("active", k === tab);
      }
    };

    window.toggleZenMode = function () { document.body.classList.toggle("zen"); };

    window.toggleFullscreen = function () {
      if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
      else document.exitFullscreen().catch(() => {});
    };

    window.onVoiceChanged = function () {
      fetch("/api/jarvis/ui-state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ voice: document.getElementById("voiceSelect").value })
      }).catch(() => {});
    };

    window.stopSpeechNow = function () {
      activeTurnId++;
      if (activeAbort) { try { activeAbort.abort(); } catch (_e) {} activeAbort = null; }
      if (activeAudio) { try { activeAudio.pause(); } catch (_e) {} activeAudio = null; }
      if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch (_e) {} }
      if (recognition) { try { recognition.abort(); } catch (_e) {} recognition = null; }
      synthEnergy = 0;
      setHudState("STANDBY");
    };

    function playChime(f1 = 620, f2 = 980) {
      try {
        const ctx = speechContext || micContext || new (window.AudioContext || window.webkitAudioContext)();
        const osc = ctx.createOscillator();
        const g = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(f1, ctx.currentTime);
        osc.frequency.exponentialRampToValueAtTime(f2, ctx.currentTime + 0.16);
        g.gain.setValueAtTime(0.09, ctx.currentTime);
        g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.2);
        osc.connect(g); g.connect(ctx.destination);
        osc.start(); osc.stop(ctx.currentTime + 0.21);
      } catch (_e) {}
    }

    function ensureSpeechAudioChain(audioEl) {
      try {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!speechContext) speechContext = new Ctx();
        if (speechContext.state === "suspended") speechContext.resume().catch(() => {});
        const src = speechContext.createMediaElementSource(audioEl);
        const hp = speechContext.createBiquadFilter();
        hp.type = "highpass"; hp.frequency.value = 75;
        const clarity = speechContext.createBiquadFilter();
        clarity.type = "peaking"; clarity.frequency.value = 2900; clarity.Q.value = 0.9; clarity.gain.value = 1.3;
        speechAnalyser = speechContext.createAnalyser();
        speechAnalyser.fftSize = 256; speechAnalyser.smoothingTimeConstant = 0.72;
        src.connect(hp); hp.connect(clarity);
        clarity.connect(speechAnalyser); speechAnalyser.connect(speechContext.destination);
      } catch (_e) {}
    }

    function splitSpeechChunks(text) {
      const clean = String(text || "").replace(/\s+/g, " ").trim();
      if (!clean) return [];
      const sentences = [];
      let buf = "";
      for (let i = 0; i < clean.length; i++) {
        const ch = clean[i];
        buf += ch;
        const nextCh = clean[i + 1] || "";
        if ((ch === "." || ch === "!" || ch === "?" || ch === ";") && (!nextCh || nextCh === " ")) {
          const piece = buf.trim();
          if (piece) sentences.push(piece);
          buf = "";
        }
      }
      if (buf.trim()) sentences.push(buf.trim());
      if (!sentences.length) return [clean];

      const chunks = [];
      let cur = "";
      for (const s of sentences) {
        const maxLen = chunks.length === 0 ? 115 : 200;
        if (!cur) {
          cur = s;
        } else if ((cur.length + 1 + s.length) <= maxLen) {
          cur += " " + s;
        } else {
          chunks.push(cur);
          cur = s;
        }
      }
      if (cur) chunks.push(cur);
      return chunks;
    }

    async function fetchTtsChunk(chunkText, voice, speed, signal) {
      try {
        const res = await fetch("/api/jarvis/tts", {
          method: "POST",
          signal,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: chunkText, voice, speed })
        });
        if (!res.ok) return null;
        return await res.blob();
      } catch (_e) {
        return null;
      }
    }

    async function playTtsBlob(blob, myTurnId) {
      if (!blob || myTurnId !== activeTurnId) return false;
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      activeAudio = audio;
      ensureSpeechAudioChain(audio);
      return await new Promise((resolve) => {
        let done = false;
        const finish = (ok) => {
          if (done) return;
          done = true;
          URL.revokeObjectURL(url);
          if (activeAudio === audio) activeAudio = null;
          resolve(ok);
        };
        audio.onended = () => finish(true);
        audio.onerror = () => finish(false);
        audio.play().catch(() => finish(false));
      });
    }

    async function speakText(speechText, myTurnId, afterCb) {
      if (!speechText || myTurnId !== activeTurnId) return;
      if (recognition) { try { recognition.abort(); } catch (_e) {} recognition = null; }
      setHudState("SPEAKING");
      if (activeAudio) { try { activeAudio.pause(); } catch (_e) {} activeAudio = null; }
      if (window.speechSynthesis) window.speechSynthesis.cancel();

      const voice = (document.getElementById("voiceSelect") || {}).value || "pt-BR-AntonioNeural";
      const speed = Number((document.getElementById("voiceSpeed") || {}).value || 1.0);
      const chunks = splitSpeechChunks(speechText);
      const ttsCtrl = new AbortController();
      activeAbort = ttsCtrl;

      if (chunks.length > 0) {
        let nextPromise = fetchTtsChunk(chunks[0], voice, speed, ttsCtrl.signal);
        let playedAny = false;
        for (let i = 0; i < chunks.length; i++) {
          if (myTurnId !== activeTurnId) { try { ttsCtrl.abort(); } catch (_e) {} return; }
          const blob = await nextPromise;
          if (i + 1 < chunks.length && myTurnId === activeTurnId) {
            nextPromise = fetchTtsChunk(chunks[i + 1], voice, speed, ttsCtrl.signal);
          }
          if (!blob) break;
          const ok = await playTtsBlob(blob, myTurnId);
          if (ok) playedAny = true; else break;
        }
        if (playedAny) {
          if (myTurnId === activeTurnId && typeof afterCb === "function") afterCb();
          return;
        }
      }

      if (myTurnId !== activeTurnId) return;
      if (window.speechSynthesis) {
        await new Promise((resolve) => {
          const utt = new SpeechSynthesisUtterance(speechText);
          utt.lang = "pt-BR"; utt.rate = Math.max(0.9, Math.min(1.25, speed)); utt.pitch = 1.0;
          utt.onstart = () => { synthEnergy = 0.65; };
          utt.onboundary = () => { synthEnergy = 0.45 + Math.random() * 0.45; };
          utt.onend = () => { synthEnergy = 0; resolve(); };
          utt.onerror = () => { synthEnergy = 0; resolve(); };
          window.speechSynthesis.speak(utt);
        });
      }
      if (myTurnId === activeTurnId && typeof afterCb === "function") afterCb();
    }

    window.testSelectedVoice = async function () {
      const myTurnId = ++activeTurnId;
      const sample = "Olá Criador. Áudio calibrado com nitidez máxima e resposta instantânea.";
      setReply(sample);
      await speakText(sample, myTurnId, () => {
        if (myTurnId === activeTurnId) setHudState("STANDBY");
      });
    };

    function renderSubsystems(d) {
      const rail = document.getElementById("subsystemRail");
      const subs = d.subsystems || {};
      const order = [
        ["infra", "🛰️ VPS & Infraestrutura", "Status da VPS, autonomia e sincronização"],
        ["cognitive", "🧠 Cérebro UCBE & Memórias", "Como está o cérebro cognitivo UCBE?"],
        ["specialists", "👥 100 Especialistas", "O que os 100 especialistas descobriram?"],
        ["city_3d", "🏙️ Cidade 3D & Lotes", "Como está a Cidade 3D hoje?"],
        ["ecosystem", "🚀 Startups & Leilões RWA", "Como estão as startups e leilões GPS?"],
        ["depin", "⛏️ DePIN P2Pool & Nó", "Como está a mineração P2Pool?"],
        ["economy", "💎 Economia, Burn & PC", "Como estão x402, incinerador e backup?"],
      ];
      rail.innerHTML = "";
      for (const [key, title, queryPrompt] of order) {
        const s = subs[key] || { status: "offline", headline: "Aguardando leitura..." };
        const st = s.status === "ok" ? ["OK", "tag-ok"] : (s.status === "warn" ? ["ALERTA", "tag-warn"] : ["OFF", "tag-off"]);
        const card = document.createElement("div");
        card.className = "sub-card";
        card.onclick = () => window.askPreset(queryPrompt);
        card.innerHTML = `<div class="sub-head"><span>${title}</span><span class="sub-tag ${st[1]}">${st[0]}</span></div><div class="sub-body">${s.headline || "—"}</div>`;
        rail.appendChild(card);
      }
    }

    function renderWorkOrders(orders) {
      const box = document.getElementById("woList");
      box.innerHTML = "";
      if (!orders || !orders.length) {
        box.innerHTML = '<div style="font-size:0.71rem;color:var(--muted);">Nenhuma Ordem de Melhoria criada ainda. Diga "vamos melhorar..." ou importe os gaps!</div>';
        return;
      }
      for (const wo of orders.slice(0, 12)) {
        const card = document.createElement("div");
        card.className = "wo-card";
        const files = (wo.target_files || []).slice(0, 2).join(", ") || "mapeando";
        card.innerHTML = `
          <div class="wo-head">
            <span>${wo.id} • ${wo.title}</span>
            <span class="wo-badge wo-${wo.status}">${wo.status}</span>
          </div>
          <div style="color:var(--muted);font-size:0.68rem;">${wo.subsystem} • ${files}</div>
          <div class="wo-actions">
            ${wo.status === "PROPOSED" ? `<button class="mini-btn go" data-act="approve">✓ Aprovar</button>` : ""}
            ${wo.status !== "REJECTED" ? `<button class="mini-btn go" data-act="execute">⚡ Executar/Testar</button>` : ""}
            ${wo.status !== "REJECTED" ? `<button class="mini-btn no" data-act="reject">✕</button>` : ""}
          </div>
        `;
        const bApp = card.querySelector('[data-act="approve"]');
        if (bApp) bApp.onclick = () => woAction("approve", wo.id);
        const bExe = card.querySelector('[data-act="execute"]');
        if (bExe) bExe.onclick = async () => {
          if (wo.status === "PROPOSED") await woAction("approve", wo.id, false);
          await woAction("execute", wo.id, true);
        };
        const bRej = card.querySelector('[data-act="reject"]');
        if (bRej) bRej.onclick = () => woAction("reject", wo.id);
        box.appendChild(card);
      }
    }

    async function woAction(action, id, speakResult = false) {
      setReply("Executando ação governada em " + id + "...");
      const res = await fetch("/api/jarvis/work-orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, id })
      });
      const d = await res.json();
      if (d.verification) {
        const msg = `${id} (${d.order && d.order.status}): ${d.verification.summary_line}`;
        setReply(msg);
        if (speakResult) await speakText(msg, ++activeTurnId, () => setHudState("STANDBY"));
      }
      window.refreshSnapshot();
    }

    window.createWorkOrderUI = async function () {
      const inp = document.getElementById("woTitleInput");
      const txt = (inp.value || "").trim();
      if (!txt) return;
      inp.value = "";
      await fetch("/api/jarvis/work-orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "create", title: txt, objective: txt })
      });
      window.refreshSnapshot();
    };

    window.importSpecialistGapsUI = async function () {
      setReply("Importando gaps e ideias dos 100 especialistas para Ordens de Melhoria...");
      const res = await fetch("/api/jarvis/work-orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "import_gaps" })
      });
      const d = await res.json();
      setReply(`Importadas ${d.created_count || 0} novas ordens dos 100 especialistas.`);
      window.refreshSnapshot();
    };

    function renderJournal(journal) {
      const box = document.getElementById("journalList");
      const items = (journal && journal.items) || [];
      box.innerHTML = "";
      for (const item of items.slice(0, 8)) {
        const row = document.createElement("div");
        row.className = "j-item";
        row.innerHTML = `<div><b>[${item.subsystem || "geral"}]</b> ${item.text}</div>`;
        box.appendChild(row);
      }
    }

    window.addJournalIdea = async function () {
      const inp = document.getElementById("journalInput");
      const txt = (inp.value || "").trim();
      if (!txt) return;
      inp.value = "";
      await fetch("/api/jarvis/journal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "add", text: txt })
      });
      window.refreshSnapshot();
    };

    window.refreshSnapshot = async function (fresh = false) {
      const target = document.getElementById("targetSelect").value;
      try {
        const res = await fetch("/api/jarvis/snapshot?target=" + encodeURIComponent(target) + (fresh ? "&fresh=1" : ""));
        const d = await res.json();
        const badge = document.getElementById("sourceBadge");
        badge.textContent = d.source_ok ? ("Sincronizado: " + d.active_source) : "Offline (local)";
        badge.className = d.source_ok ? "pill safe" : "pill warn";

        const git = (d.local_pc && d.local_pc.git) || {};
        const bk = (d.local_pc && d.local_pc.backup) || {};
        const ks = d.knowledge_status || {};
        const db = d.brain_db || {};
        const oj = (d.local_pc && d.local_pc.openjarvis) || {};
        const ojBadge = document.getElementById("openjarvisBadge");
        if (oj.server_online) {
          ojBadge.textContent = "🧠 OpenJarvis Oficial: :8798 ATIVO";
          ojBadge.className = "pill safe";
        } else if (oj.config_exists) {
          ojBadge.textContent = "🧠 OpenJarvis: configurado (offline)";
          ojBadge.className = "pill warn";
        } else {
          ojBadge.textContent = "🧠 OpenJarvis: não instalado";
          ojBadge.className = "pill warn";
        }
        document.getElementById("syncDetail").textContent =
          `Git ${git.branch || "?"}@${git.head || "?"} • Docs: ${ks.docs_count || 0} • Código: ${ks.code_files_count || 0} • Memórias DB: ${db.memories_count || 0} • Backups: ${bk.count || 0}`;

        document.getElementById("brainStatsBox").innerHTML =
          `<b>RAG &amp; Cérebro Local:</b> ${ks.docs_count || 0} docs (${ks.chunks_count || 0} seções) • ${ks.code_files_count || 0} arquivos de código<br/><b>SQLite:</b> ${db.memories_count || 0} memórias v3 • ${db.learned_skills_count || 0} skills • ${(db.lessons || []).length} lições`;

        renderSubsystems(d);
        renderWorkOrders(d.work_orders || []);
        renderJournal(d.founder_journal);
      } catch (_e) {}
    };

    window.askPreset = function (txt) {
      document.getElementById("questionInput").value = txt;
      window.askJarvis();
    };

    function isSleepPhrase(q) {
      const low = (q || "").toLowerCase();
      return ["descansar", "pode dormir", "encerrar", "fica em espera", "obrigado jarvis", "tchau jarvis"].some((k) => low.includes(k));
    }

    window.askJarvis = async function (questionOverride) {
      const qRaw = questionOverride || document.getElementById("questionInput").value || "Resumo completo do sistema hoje";
      const q = qRaw.trim();
      document.getElementById("questionInput").value = q;

      const myTurnId = ++activeTurnId;
      if (activeAbort) { try { activeAbort.abort(); } catch (_e) {} }
      activeAbort = new AbortController();

      if (isSleepPhrase(q)) {
        const bye = "Entendido, Criador. Em standby silencioso até você bater duas palmas.";
        pushChatTurn("Você", q);
        pushChatTurn("Conway", bye);
        await speakText(bye, myTurnId, () => setHudState("STANDBY"));
        return;
      }

      pushChatTurn("Você", q);
      setHudState("THINKING");
      setReply("Consultando cérebro Conway, docs e telemetria...");
      try {
        const res = await fetch("/api/jarvis/ask", {
          method: "POST",
          signal: activeAbort.signal,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            question: q,
            target: document.getElementById("targetSelect").value,
            use_openjarvis: document.getElementById("chkOpenJarvis").checked,
            use_ollama: document.getElementById("chkOllama").checked,
            use_cloud_llm: document.getElementById("chkCloudLlm").checked
          })
        });
        const d = await res.json();
        if (myTurnId !== activeTurnId) return;
        const replyText = d.reply_text || "Sem resposta.";
        pushChatTurn("Conway", replyText);
        document.getElementById("questionInput").value = "";
        window.refreshSnapshot();
        await speakText(d.speech_text || replyText, myTurnId, () => {
          if (myTurnId !== activeTurnId) return;
          if (document.getElementById("chkContinuous").checked && (window.SpeechRecognition || window.webkitSpeechRecognition)) {
            setHudState("FOLLOWUP");
            setTimeout(() => {
              if (myTurnId === activeTurnId) window.startVoiceQuestion(true, myTurnId);
            }, 350);
          } else {
            setHudState("STANDBY");
          }
        });
      } catch (err) {
        if (err && err.name === "AbortError") return;
        setReply("Erro ao consultar Jarvis v3: " + err.message);
        setHudState("STANDBY");
      }
    };

    window.speakFullBriefing = function () { window.askJarvis("Resumo completo do sistema hoje"); };

    window.startVoiceQuestion = function (isFollowup = false, expectedTurnId = null) {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        setReply("Reconhecimento de voz não disponível neste navegador. Digite abaixo.");
        setHudState("STANDBY");
        return;
      }
      if (activeAudio) { try { activeAudio.pause(); } catch (_e) {} activeAudio = null; }
      if (window.speechSynthesis) window.speechSynthesis.cancel();
      if (recognition) { try { recognition.abort(); } catch (_e) {} recognition = null; }

      const turnId = expectedTurnId || ++activeTurnId;
      const rec = new SR();
      recognition = rec;
      rec.lang = "pt-BR"; rec.interimResults = true; rec.maxAlternatives = 1;
      setHudState(isFollowup ? "FOLLOWUP" : "LISTENING");

      let settled = false;
      const timer = setTimeout(() => {
        if (!settled) {
          try { rec.stop(); } catch (_e) {}
          if (isFollowup && turnId === activeTurnId) setHudState("STANDBY");
        }
      }, isFollowup ? 8000 : 12000);

      rec.onresult = (ev) => {
        let finalTxt = "", interimTxt = "";
        for (let i = 0; i < ev.results.length; i++) {
          const piece = ev.results[i][0].transcript;
          if (ev.results[i].isFinal) finalTxt += piece; else interimTxt += piece;
        }
        if (interimTxt && !finalTxt) setReply("🎙️ Ouvindo: \"" + interimTxt + "...\"");
        if (finalTxt.trim()) {
          settled = true; clearTimeout(timer); recognition = null;
          window.askJarvis(finalTxt.trim());
        }
      };
      rec.onerror = () => { clearTimeout(timer); if (turnId === activeTurnId && currentState !== "SPEAKING" && currentState !== "THINKING") setHudState("STANDBY"); };
      rec.onend = () => { clearTimeout(timer); if (!settled && turnId === activeTurnId && (currentState === "LISTENING" || currentState === "FOLLOWUP")) setHudState("STANDBY"); };
      try { rec.start(); } catch (_e) { clearTimeout(timer); setHudState("STANDBY"); }
    };

    window.triggerSafeBackup = async function () {
      const myTurnId = ++activeTurnId;
      setHudState("THINKING");
      setReply("Executando backup SQLite atômico local...");
      try {
        const res = await fetch("/api/jarvis/backup-now", { method: "POST" });
        const d = await res.json();
        const msg = d.ok ? `✅ Backup local íntegro: ${d.backup_file} (${Math.round((d.size_bytes || 0) / 1024)} KB).` : `⚠️ Backup falhou: ${d.error}`;
        setReply(msg); window.refreshSnapshot();
        await speakText(d.ok ? "Backup local concluído com integridade total." : "Atenção Criador, não encontrei o banco local.", myTurnId, () => setHudState("STANDBY"));
      } catch (err) { setReply("Erro backup: " + err.message); setHudState("STANDBY"); }
    };

    function triggerClapWake(originLabel) {
      playChime(680, 1080);
      setHudState("WAKING");
      setReply("👏 " + originLabel + " detectadas! Abrindo conversa contínua...");
      if (document.documentElement.requestFullscreen && !document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
      setTimeout(() => {
        if (window.SpeechRecognition || window.webkitSpeechRecognition) {
          speakText("Sim Criador, estou ouvindo.", ++activeTurnId, () => window.startVoiceQuestion(true, activeTurnId));
        } else {
          window.askJarvis("Resumo completo do sistema hoje");
        }
      }, 260);
    }

    window.toggleClapDetector = async function () {
      const btn = document.getElementById("btnClapToggle");
      if (clapActive) {
        clapActive = false;
        if (clapLoopId) cancelAnimationFrame(clapLoopId);
        if (micStream) micStream.getTracks().forEach((t) => t.stop());
        if (micContext) try { await micContext.close(); } catch (_e) {}
        micContext = null; micAnalyser = null; micStream = null;
        btn.classList.remove("active"); btn.textContent = "👏 2 Palmas";
        return;
      }
      try {
        micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: false } });
        micContext = new (window.AudioContext || window.webkitAudioContext)();
        const src = micContext.createMediaStreamSource(micStream);
        micAnalyser = micContext.createAnalyser(); micAnalyser.fftSize = 512; src.connect(micAnalyser);
        const buf = new Uint8Array(micAnalyser.fftSize);
        clapActive = true; btn.classList.add("active"); btn.textContent = "👏 2 Palmas ON";

        const tick = () => {
          if (!clapActive || !micAnalyser) return;
          clapLoopId = requestAnimationFrame(tick);
          micAnalyser.getByteTimeDomainData(buf);
          let peak = 0;
          for (let i = 0; i < buf.length; i++) peak = Math.max(peak, Math.abs(buf[i] - 128) * (100 / 128));
          const now = performance.now();
          const thr = Number(threshInput.value || 36);
          if (currentState === "STANDBY" && now > cooldownUntilMs && peak >= thr && (now - lastPeakMs) > 130) {
            lastPeakMs = now;
            if (firstClapMs > 0 && (now - firstClapMs) >= 180 && (now - firstClapMs) <= 840) {
              firstClapMs = 0; cooldownUntilMs = now + 4800; triggerClapWake("2 palmas");
            } else {
              firstClapMs = now;
              setTimeout(() => { if (firstClapMs > 0 && (performance.now() - firstClapMs) > 880) firstClapMs = 0; }, 920);
            }
          }
        };
        tick();
      } catch (err) { setReply("Microfone não autorizado: " + err.message); }
    };

    async function pollUiState() {
      try {
        const res = await fetch("/api/jarvis/ui-state");
        const d = await res.json();
        const sBadge = document.getElementById("sentinelBadge");
        sBadge.textContent = d.sentinel_active ? "👏 Sentinela Desktop: ATIVO" : "👏 Sentinela: offline";
        sBadge.className = d.sentinel_active ? "pill safe" : "pill warn";
        if (lastSeenWakeSeq === 0) lastSeenWakeSeq = Number(d.wake_seq || 0);
        else if (Number(d.wake_seq || 0) > lastSeenWakeSeq) {
          lastSeenWakeSeq = Number(d.wake_seq || 0);
          if (currentState === "STANDBY") triggerClapWake("2 palmas na área de trabalho");
        }
      } catch (_e) {}
    }

    const canvas = document.getElementById("holoCanvas");
    const ctx2d = canvas.getContext("2d");
    const pts = [];
    const N_PTS = 150, golden = Math.PI * (3 - Math.sqrt(5));
    for (let i = 0; i < N_PTS; i++) {
      const y = 1 - (i / (N_PTS - 1)) * 2, r = Math.sqrt(1 - y * y), th = golden * i;
      pts.push({ x: Math.cos(th) * r, y, z: Math.sin(th) * r });
    }
    const freqBuf = new Uint8Array(128), micBuf = new Uint8Array(256);

    function resizeCanvas() {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = Math.floor(window.innerWidth * dpr);
      canvas.height = Math.floor(window.innerHeight * dpr);
      ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    window.addEventListener("resize", resizeCanvas); resizeCanvas();

    let rotY = 0, rotX = 0.25;
    function drawHologram(ts) {
      requestAnimationFrame(drawHologram);
      if (document.hidden) return;
      let targetEnergy = 0.07;
      if (currentState === "SPEAKING" && speechAnalyser) {
        speechAnalyser.getByteFrequencyData(freqBuf);
        let sum = 0; for (let i = 0; i < 48; i++) sum += freqBuf[i];
        targetEnergy = Math.min(1.0, (sum / (48 * 255)) * 2.1);
      } else if (currentState === "SPEAKING" && synthEnergy > 0) {
        targetEnergy = synthEnergy * (0.75 + 0.25 * Math.sin(ts * 0.018));
      } else if ((currentState === "LISTENING" || currentState === "FOLLOWUP") && micAnalyser) {
        micAnalyser.getByteTimeDomainData(micBuf);
        let maxD = 0; for (let i = 0; i < micBuf.length; i++) maxD = Math.max(maxD, Math.abs(micBuf[i] - 128) / 128);
        targetEnergy = Math.min(1.0, 0.14 + maxD * 1.9);
      } else if (currentState === "THINKING") targetEnergy = 0.44 + 0.16 * Math.sin(ts * 0.015);
      else if (currentState === "WAKING") targetEnergy = 0.85;
      else targetEnergy = 0.07 + 0.03 * Math.sin(ts * 0.002);
      audioLevel += (targetEnergy - audioLevel) * 0.22;

      const w = window.innerWidth, h = window.innerHeight, cx = w * 0.5, cy = h * 0.42;
      const baseR = Math.min(w, h) * (0.19 + audioLevel * 0.055);
      const rgb = (STATES[currentState] || STATES.STANDBY).rgb;
      ctx2d.clearRect(0, 0, w, h);

      const grad = ctx2d.createRadialGradient(cx, cy, baseR * 0.12, cx, cy, baseR * 2.15);
      grad.addColorStop(0, `rgba(${rgb}, ${0.22 + audioLevel * 0.35})`);
      grad.addColorStop(0.55, `rgba(${rgb}, ${0.06 + audioLevel * 0.10})`);
      grad.addColorStop(1, "rgba(2, 6, 18, 0)");
      ctx2d.fillStyle = grad; ctx2d.beginPath(); ctx2d.arc(cx, cy, baseR * 2.15, 0, Math.PI * 2); ctx2d.fill();

      const speedMul = currentState === "THINKING" ? 2.4 : (currentState === "SPEAKING" ? 1.5 : 0.6);
      const rings = [
        { rad: baseR * 1.48, w: 2.2, segs: 8, dir: 1, spd: 0.0005 * speedMul, a: 0.48 },
        { rad: baseR * 1.28, w: 1.5, segs: 16, dir: -1, spd: 0.0008 * speedMul, a: 0.36 },
        { rad: baseR * 1.12, w: 3.0, segs: 4, dir: 1, spd: 0.0011 * speedMul, a: 0.62 },
        { rad: baseR * 0.72, w: 1.4, segs: 12, dir: -1, spd: 0.0014 * speedMul, a: 0.45 },
      ];
      for (const rg of rings) {
        const ang0 = ts * rg.spd * rg.dir, step = (Math.PI * 2) / rg.segs;
        ctx2d.strokeStyle = `rgba(${rgb}, ${Math.min(0.95, rg.a + audioLevel * 0.3)})`; ctx2d.lineWidth = rg.w;
        for (let s = 0; s < rg.segs; s++) {
          const a1 = ang0 + s * step;
          ctx2d.beginPath(); ctx2d.arc(cx, cy, rg.rad, a1, a1 + step * 0.62); ctx2d.stroke();
        }
      }

      const bars = 72; ctx2d.lineWidth = 2.4;
      for (let i = 0; i < bars; i++) {
        const th = (i / bars) * Math.PI * 2 + ts * 0.00025;
        let amp = audioLevel * (0.4 + 0.6 * Math.abs(Math.sin(i * 0.7 + ts * 0.01)));
        if (currentState === "SPEAKING" && speechAnalyser) amp = (freqBuf[i % 48] / 255) * 1.1;
        const rIn = baseR * 1.16, rOut = rIn + 6 + amp * 44;
        ctx2d.strokeStyle = `rgba(${rgb}, ${0.32 + Math.min(0.68, amp)})`;
        ctx2d.beginPath(); ctx2d.moveTo(cx + Math.cos(th) * rIn, cy + Math.sin(th) * rIn);
        ctx2d.lineTo(cx + Math.cos(th) * rOut, cy + Math.sin(th) * rOut); ctx2d.stroke();
      }

      rotY += 0.0055 + audioLevel * 0.014; rotX = 0.25 + Math.sin(ts * 0.0005) * 0.16;
      const cosY = Math.cos(rotY), sinY = Math.sin(rotY), cosX = Math.cos(rotX), sinX = Math.sin(rotX);
      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        const x1 = p.x * cosY - p.z * sinY, z1 = p.x * sinY + p.z * cosY;
        const y2 = p.y * cosX - z1 * sinX, z2 = p.y * sinX + z1 * cosX;
        const persp = 2.6 / (2.6 - z2);
        const ripple = 1 + audioLevel * 0.18 * Math.sin(ts * 0.012 + i * 0.4);
        const px = cx + x1 * baseR * persp * ripple, py = cy + y2 * baseR * persp * ripple;
        ctx2d.fillStyle = `rgba(${rgb}, ${Math.max(0.15, Math.min(0.98, 0.35 + (z2 + 1) * 0.34))})`;
        ctx2d.beginPath(); ctx2d.arc(px, py, Math.max(1.2, (1.8 + audioLevel * 1.9) * persp), 0, Math.PI * 2); ctx2d.fill();
      }
      ctx2d.fillStyle = `rgba(226, 232, 240, ${0.78 + audioLevel * 0.2})`;
      ctx2d.font = "700 13px 'Segoe UI', sans-serif"; ctx2d.textAlign = "center";
      ctx2d.fillText("CONWAY • J.A.R.V.I.S.", cx, cy + 4);
    }

    requestAnimationFrame(drawHologram);
    window.refreshSnapshot();
    pollUiState();
    setInterval(() => window.refreshSnapshot(false), 20000);
    setInterval(pollUiState, 500);

    if (new URLSearchParams(window.location.search).get("wake") === "clap") {
      setTimeout(() => triggerClapWake("2 palmas na área de trabalho"), 450);
    }
  })();
  </script>
</body>
</html>
"""


def check_safety_guardrail(question: str) -> Optional[str]:
    """Fail-closed guardrail rejecting any voice/text attempt to move funds or bypass security."""
    text = (question or "").strip().lower()
    if not text:
        return None
    for pat in FORBIDDEN_ACTION_PATTERNS:
        if re.search(pat, text):
            return (
                "Bloqueado pelo Guardrail do Criador (ZERO_SPENDING_BY_VOICE): "
                "o Jarvis privado é 100% somente leitura financeira. Transferências, airdrops, swaps, "
                "alteração de trava 409 ou exclusão de banco nunca são executados por voz."
            )
    return None


def prepare_speech_text(text: str) -> str:
    """Normalize technical strings and punctuation so neural PT-BR speech sounds smooth and natural."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = re.sub(r"https?://conwayagent\.net[^\s)]*", "servidor principal Conway", s, flags=re.IGNORECASE)
    s = re.sub(r"https?://127\.0\.0\.1[^\s)]*", "servidor local", s, flags=re.IGNORECASE)
    s = re.sub(r"https?://[^\s)]+", "servidor externo", s, flags=re.IGNORECASE)
    replacements = [
        (r"\$Conway-Sol\b", "Conway Sol"),
        (r"\$CONWAY\b", "Conway"),
        (r"\b[Cc]érebro\s+(?:[Cc]ognitivo\s+)?UCBE\b", "cérebro cognitivo"),
        (r"\bUCBE\b", "cérebro cognitivo"),
        (r"\bx402\b", "xis quatrocentos e dois"),
        (r"\bP2Pool\b", "Pê dois Pool"),
        (r"\bH/s\b", "hashes por segundo"),
        (r"\bGPS\b", "Gê Pê Esse"),
        (r"\bRWA\b", "ativos reais"),
        (r"\bCRI\b", "índice cognitivo"),
        (r"\bVPS\b", "servidor em nuvem"),
        (r"\bSQLite\b", "banco de dados"),
        (r"\bSTALE\b", "em alerta de pausa"),
        (r"\bFRESH\b", "atualizado"),
        (r"\bALIVE\b", "ativo"),
        (r"\bPROPOSED\b", "proposta"),
        (r"\bAPPROVED\b", "aprovada"),
        (r"\bVERIFIED\b", "verificada"),
        (r"\bSTANDBY\b", "em espera"),
        (r"\bREJECTED\b", "rejeitada"),
        (r"->|→", "para"),
        (r"\s*•\s*", ". "),
        (r"[*_`#✅⚠️🛡️🤖📡💬💾🎙️👏🧠🚀💎⛏️🏙️🛰️📓🎯🛠️📚⚡🧪]", " "),
    ]
    for pat, rep in replacements:
        s = re.sub(pat, rep, s)
    s = re.sub(r"\bem\s+estado\s+em\s+alerta\s+de\s+pausa\b", "em alerta de pausa", s, flags=re.IGNORECASE)
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    s = re.sub(r"\b(\d+)\.0/100\b", r"\1 de 100", s)
    s = re.sub(r"\b(\d+)/100\b", r"\1 de 100", s)
    s = re.sub(r"\b(\d+)\.0\b", r"\1", s)
    s = re.sub(r"\b(\d+)\.(\d{2})\d+\s+dólares\b", r"\1 vírgula \2 dólares", s)
    s = re.sub(r"(\d+)\.(\d+)", r"\1 vírgula \2", s)
    s = re.sub(r"\(([^)]{1,70})\)", r", \1,", s)
    s = re.sub(r"\s+([,.:;!?])", r"\1", s)
    s = re.sub(r",\s*,+", ", ", s)
    s = re.sub(r",\s*([.:;!?])", r"\1", s)
    s = re.sub(r"\.\.+", ".", s)
    s = " ".join(s.split()).rstrip(",").strip()
    return s[:900]


def _http_get_json(url: str, timeout: float = 4.0) -> Optional[Dict[str, Any]]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ConwayFounderJarvis/3.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return None
    return None


def _http_post_json(url: str, payload: Dict[str, Any], timeout: float = 12.0) -> Optional[Dict[str, Any]]:
    try:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json", "User-Agent": "ConwayFounderJarvis/3.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return None
    return None


def probe_ollama_status(ollama_url: str = OLLAMA_URL, timeout: float = 2.0) -> Dict[str, Any]:
    res = _http_get_json(f"{ollama_url.rstrip('/')}/api/tags", timeout=timeout)
    if not res or not isinstance(res.get("models"), list):
        return {"online": False, "models": []}
    names = [str(m.get("name", "")) for m in res["models"] if isinstance(m, dict) and m.get("name")]
    return {"online": True, "models": names}


def probe_openjarvis_status(
    openjarvis_url: str = OPENJARVIS_URL,
    openjarvis_home: Path = OPENJARVIS_HOME,
    timeout: float = 1.5,
) -> Dict[str, Any]:
    """Probe installed Stanford OpenJarvis CLI, config.toml, Conway MCP server, and local API server."""
    home = Path(openjarvis_home)
    jarvis_exe = home / "venv" / "Scripts" / "jarvis.exe"
    installed = jarvis_exe.exists() or bool(shutil.which("jarvis"))
    config_exists = (home / "config.toml").exists()
    mcp_file = home / "mcp" / "conway_founder.json"
    mcp_list = home / "mcp-servers.json"
    mcp_configured = mcp_file.exists() or (
        mcp_list.exists() and "jarvis_mcp_bridge.py" in mcp_list.read_text(encoding="utf-8", errors="ignore")
    )
    url_base = openjarvis_url.rstrip("/")
    server_online = False
    if url_base:
        if _http_get_json(f"{url_base}/health", timeout=timeout) is not None:
            server_online = True
        elif _http_get_json(f"{url_base}/v1/models", timeout=timeout) is not None:
            server_online = True
    return {
        "installed": installed,
        "config_exists": config_exists,
        "mcp_configured": mcp_configured,
        "server_online": server_online,
        "endpoint": url_base,
    }


_OPENJARVIS_PROBE_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
_OPENJARVIS_PROBE_LOCK = threading.Lock()


def _probe_openjarvis_cached(ttl_sec: float = 5.0, timeout: float = 0.35) -> Dict[str, Any]:
    """Return a briefly cached OpenJarvis probe so /api/jarvis/health responds promptly."""
    now = time.time()
    with _OPENJARVIS_PROBE_LOCK:
        cached = _OPENJARVIS_PROBE_CACHE.get("data")
        if cached is not None and (now - float(_OPENJARVIS_PROBE_CACHE.get("ts") or 0.0)) < ttl_sec:
            return dict(cached)
    fresh = probe_openjarvis_status(timeout=timeout)
    with _OPENJARVIS_PROBE_LOCK:
        _OPENJARVIS_PROBE_CACHE["ts"] = time.time()
        _OPENJARVIS_PROBE_CACHE["data"] = dict(fresh)
    return fresh


def get_local_git_status(repo_root: Path = REPO_ROOT) -> Dict[str, Any]:
    try:
        branch = subprocess.run(["git", "-C", str(repo_root), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=2.5, check=False, creationflags=_NO_WINDOW)
        head = subprocess.run(["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2.5, check=False, creationflags=_NO_WINDOW)
        stat = subprocess.run(["git", "-C", str(repo_root), "status", "--porcelain"], capture_output=True, text=True, timeout=2.5, check=False, creationflags=_NO_WINDOW)
        dirty_count = len([ln for ln in (stat.stdout or "").splitlines() if ln.strip()])
        return {"branch": (branch.stdout or "").strip() or "unknown", "head": (head.stdout or "").strip() or "unknown", "dirty_count": dirty_count}
    except Exception:
        return {"branch": "unknown", "head": "unknown", "dirty_count": 0}


def get_local_backup_status(backup_dir: Path = DEFAULT_BACKUP_DIR) -> Dict[str, Any]:
    bdir = Path(backup_dir)
    vps_dir = bdir / "vps_pulls"
    vps_files = sorted(vps_dir.glob("conway_agent_*.db"), key=lambda p: p.stat().st_mtime, reverse=True) if vps_dir.exists() else []
    vps_latest = vps_files[0].name if vps_files else None
    if not bdir.exists():
        return {"count": 0, "latest_file": None, "age_hours": None, "healthy": False, "warning": "Pasta backups/ inexistente", "vps_pulls_count": len(vps_files), "latest_vps_pull": vps_latest}
    files = sorted(bdir.glob("conway_agent_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return {"count": 0, "latest_file": None, "age_hours": None, "healthy": False, "warning": "Nenhum snapshot encontrado", "vps_pulls_count": len(vps_files), "latest_vps_pull": vps_latest}
    latest = files[0]
    age_h = round(max(0.0, (time.time() - latest.stat().st_mtime) / 3600.0), 1)
    size_bytes = latest.stat().st_size
    healthy = size_bytes > 0 and age_h <= 48.0
    return {
        "count": len(files), "latest_file": latest.name, "age_hours": age_h, "size_bytes": size_bytes,
        "healthy": healthy, "warning": None if healthy else f"Último backup tem {age_h}h (recomendado <= 24h)",
        "vps_pulls_count": len(vps_files), "latest_vps_pull": vps_latest,
    }


def resolve_local_db_path(repo_root: Path = REPO_ROOT) -> Optional[Path]:
    for rel in ("data/conway_agent.db", "conway_agent.db"):
        cand = Path(repo_root) / rel
        if cand.exists() and cand.stat().st_size > 0:
            return cand
    return None


def run_atomic_sqlite_backup(src_db: Path, backup_dir: Path = DEFAULT_BACKUP_DIR, keep: int = 30) -> Dict[str, Any]:
    src_path = Path(src_db)
    bdir = Path(backup_dir)
    if not src_path.exists():
        return {"ok": False, "error": f"Banco SQLite não encontrado em {src_path}"}
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")[:19]
    dst_path = bdir / f"conway_agent_{stamp}.db"
    if dst_path.exists():
        dst_path = bdir / f"conway_agent_{stamp}_{int(time.time() * 1000) % 1000}.db"

    src_conn = sqlite3.connect(str(src_path))
    dst_conn = sqlite3.connect(str(dst_path))
    try:
        with dst_conn:
            src_conn.backup(dst_conn, pages=5000)
    finally:
        dst_conn.close()
        src_conn.close()

    chk_conn = sqlite3.connect(str(dst_path))
    try:
        row = chk_conn.cursor().execute("PRAGMA integrity_check").fetchone()
    finally:
        chk_conn.close()
    integrity = str(row[0]) if row else "unknown"
    if integrity.lower() != "ok":
        return {"ok": False, "backup_file": dst_path.name, "integrity": integrity, "error": "PRAGMA integrity_check falhou"}

    snapshots = sorted(bdir.glob("conway_agent_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in snapshots[max(1, keep):]:
        try:
            stale.unlink()
        except OSError:
            pass
    return {"ok": True, "backup_file": dst_path.name, "backup_path": str(dst_path), "size_bytes": dst_path.stat().st_size, "integrity": integrity}


def infer_subsystem(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("voz", "jarvis", "holograma", "palma", "ux", "3d", "cidade", "tela")):
        return "cidade_3d_ux"
    if any(k in low for k in ("cerebro", "cérebro", "ucbe", "cognit", "memoria", "memória", "ollama")):
        return "cerebro_ucbe"
    if any(k in low for k in ("p2pool", "miner", "xmrig", "monero", "energia", "hash")):
        return "depin_p2pool"
    if any(k in low for k in ("x402", "venda", "startup", "leilao", "leilão", "gps", "rwa", "checkout")):
        return "economia_ecossistema"
    if any(k in low for k in ("vps", "backup", "autonomia", "scheduler", "seguranca", "segurança", "409")):
        return "infra_seguranca"
    return "sistema_geral"


def load_founder_journal(journal_path: Path = DEFAULT_JOURNAL_PATH) -> Dict[str, Any]:
    p = Path(journal_path)
    if not p.exists():
        return {"open_count": 0, "done_count": 0, "items": []}
    try:
        raw = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        items = raw.get("items") if isinstance(raw, dict) and isinstance(raw.get("items"), list) else []
        open_cnt = sum(1 for i in items if isinstance(i, dict) and i.get("status", "open") != "done")
        done_cnt = sum(1 for i in items if isinstance(i, dict) and i.get("status") == "done")
        return {"open_count": open_cnt, "done_count": done_cnt, "items": items}
    except Exception:
        return {"open_count": 0, "done_count": 0, "items": []}


def _save_founder_journal_items(items: List[Dict[str, Any]], journal_path: Path = DEFAULT_JOURNAL_PATH) -> None:
    p = Path(journal_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def add_founder_journal_entry(
    text: str, subsystem: Optional[str] = None, journal_path: Path = DEFAULT_JOURNAL_PATH
) -> Dict[str, Any]:
    clean = " ".join((text or "").split())[:300]
    if not clean:
        return {"ok": False, "error": "Texto vazio"}
    cur = load_founder_journal(journal_path)
    items = list(cur.get("items") or [])
    entry = {
        "id": f"fj_{int(time.time() * 1000)}",
        "text": clean,
        "subsystem": subsystem or infer_subsystem(clean),
        "status": "open",
        "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    items.insert(0, entry)
    _save_founder_journal_items(items[:100], journal_path)
    return {"ok": True, "entry": entry, "open_count": cur["open_count"] + 1}


def update_founder_journal_status(
    entry_id: str, status: str, journal_path: Path = DEFAULT_JOURNAL_PATH
) -> Dict[str, Any]:
    cur = load_founder_journal(journal_path)
    items = list(cur.get("items") or [])
    target_status = "done" if status == "done" else "open"
    found = False
    for it in items:
        if isinstance(it, dict) and it.get("id") == entry_id:
            it["status"] = target_status
            found = True
            break
    if not found:
        return {"ok": False, "error": "Item não encontrado"}
    _save_founder_journal_items(items, journal_path)
    return {"ok": True, "id": entry_id, "status": target_status}


def get_cloud_llm_config() -> Dict[str, Any]:
    cloud_key = (os.getenv("CONWAY_JARVIS_CLOUD_API_KEY") or "").strip()
    openai_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    base_url = (
        os.getenv("CONWAY_JARVIS_CLOUD_BASE_URL")
        or os.getenv("OPENAI_BASE_URL")
        or ("https://api.apinex.bond/v1" if cloud_key else "")
    ).strip().rstrip("/")
    model = os.getenv("CONWAY_JARVIS_CLOUD_MODEL") or os.getenv("OPENAI_MODEL") or "gpt-4o-mini"
    return {"configured": bool((cloud_key or openai_key) and base_url), "base_url": base_url or "https://api.apinex.bond/v1", "model": model.strip()}


def _resolve_cloud_api_key() -> str:
    return (os.getenv("CONWAY_JARVIS_CLOUD_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()


def _build_subsystems_summary(
    source_ok: bool,
    health: Dict[str, Any],
    stats: Dict[str, Any],
    cognitive: Dict[str, Any],
    cs: Dict[str, Any],
    specialists_meta: Dict[str, Any],
    startups_data: Dict[str, Any],
    gps_auctions: Dict[str, Any],
    city_auctions: Dict[str, Any],
    incinerator: Dict[str, Any],
    online_workers: int,
    local_pc: Dict[str, Any],
    journal: Dict[str, Any],
    brain_db: Optional[Dict[str, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    if not source_ok:
        ol = local_pc.get("ollama") or {}
        bk = local_pc.get("backup") or {}
        return {
            "infra": {"status": "offline", "headline": "Servidor Conway offline ou inacessível", "alerts": ["Sem resposta HTTP da VPS/Local"]},
            "cognitive": {"status": "offline", "headline": f"Cérebro local DB: {(brain_db or {}).get('memories_count', 0)} memórias", "alerts": []},
            "specialists": {"status": "offline", "headline": "Comunidade 100 especialistas offline", "alerts": []},
            "city_3d": {"status": "offline", "headline": "Cidade 3D offline", "alerts": []},
            "ecosystem": {"status": "offline", "headline": "Startups e Leilões GPS offline", "alerts": []},
            "depin": {"status": "offline", "headline": "P2Pool sem telemetria remota", "alerts": []},
            "economy": {"status": "ok" if bk.get("healthy") else "warn", "headline": f"Ollama {'ON' if ol.get('online') else 'OFF'} • {bk.get('count', 0)} backups", "alerts": []},
        }

    sch_state = str((health.get("scheduler_health") or {}).get("state") or "UNKNOWN")
    aut_state = str((health.get("autonomy_health") or {}).get("state") or "UNKNOWN")
    infra_alerts: List[str] = []
    if aut_state == "STALE":
        infra_alerts.append("AutonomyLoop remoto em estado STALE (execução autônoma antiga)")
    if sch_state not in ("FRESH", "UNKNOWN"):
        infra_alerts.append(f"Scheduler em {sch_state}")

    neural = cognitive.get("neural_policy") or {}
    graph = cognitive.get("associative_graph") or {}
    meta = cognitive.get("metacognition") or {}
    cog_status = "ok" if str(cognitive.get("status") or "").upper() == "HEALTHY" else "warn"
    steps = int(neural.get("total_training_steps") or 0)
    nodes = int(graph.get("total_nodes") or 0)
    edges = int(graph.get("total_edges") or 0)
    db_mems = int((brain_db or {}).get("memories_count") or 0)

    resolved = cs.get("resolved_by_conway") or []
    gaps = cs.get("missing_gaps") or []
    ideas = cs.get("good_ideas") or []
    spec_total = int(specialists_meta.get("total") or 100)
    spec_mods = int(specialists_meta.get("unique_modules") or 0)

    lvl = stats.get("city_level_label") or "—"
    score = float(stats.get("city_health_score") or 0.0)
    plots_sold = int(stats.get("plots_sold") or 0)

    st_cnt = int(startups_data.get("total_startups") or 0)
    gps_cnt = int(gps_auctions.get("total") or 0)
    auc_cnt = len(city_auctions.get("auctions") or [])

    hashrate = float(stats.get("p2pool_hashrate_hps") or 0.0)
    node_sync = float(stats.get("node_sync_pct") or 0.0)
    bk = local_pc.get("backup") or {}
    burned = int(incinerator.get("total_conway_burned") or stats.get("conway_sol_burned") or 0)
    orders = int(stats.get("x402_orders") or 0)
    rev = float(stats.get("x402_revenue_usd") or 0.0)

    return {
        "infra": {"status": "ok" if not infra_alerts else "warn", "headline": f"{health.get('agent_status', 'ALIVE')} • Scheduler {sch_state} • Autonomia {aut_state}", "alerts": infra_alerts},
        "cognitive": {"status": cog_status, "headline": f"{cognitive.get('version', 'UCBE')} • {steps} passos neurais • {nodes} nós / {edges} arestas • {db_mems:,} memórias DB", "alerts": [f"{int(meta.get('active_blindspots') or 0)} pontos cegos"] if int(meta.get("active_blindspots") or 0) > 0 else []},
        "specialists": {"status": "ok" if len(gaps) <= 2 else "warn", "headline": f"{spec_total} especialistas ({spec_mods} módulos) • {len(resolved)} resolvidos • {len(gaps)} gaps • {len(ideas)} ideias", "alerts": [g.get("title") for g in gaps[:2] if isinstance(g, dict) and g.get("title")]},
        "city_3d": {"status": "ok" if score >= 30.0 else "warn", "headline": f"Nível {lvl} ({score:.1f}/100) • {plots_sold}/12 lotes • {stats.get('active_passports', 0)} passaportes", "alerts": ["Score urbano baixo"] if score < 30.0 else []},
        "ecosystem": {"status": "ok" if st_cnt > 0 or gps_cnt > 0 else "warn", "headline": f"{st_cnt} startups • {gps_cnt} leilões GPS RWA • {auc_cnt} digitais • {journal.get('open_count', 0)} notas", "alerts": ["Zero startups incubadas no momento"] if st_cnt == 0 else []},
        "depin": {"status": "ok" if hashrate > 0 and online_workers > 0 else "warn", "headline": f"{hashrate:.1f} H/s • {online_workers} workers online • Nó Monero {node_sync:.1f}%", "alerts": [] if hashrate > 0 else ["Sem hashrate ativo"]},
        "economy": {"status": "ok" if bk.get("healthy") else "warn", "headline": f"{orders} x402 (${rev:.2f}) • {burned:,} queimados • {bk.get('count', 0)} backups PC", "alerts": [] if bk.get("healthy") else [str(bk.get("warning") or "Backup pendente")]},
    }


def fetch_live_system_snapshot(
    target_url: str = DEFAULT_TARGET_URL,
    fallback_url: str = FALLBACK_LOCAL_URL,
    backup_dir: Optional[Path] = None,
    ollama_url: str = OLLAMA_URL,
    journal_path: Path = DEFAULT_JOURNAL_PATH,
    db_path: Optional[Path] = None,
    work_orders_path: Path = DEFAULT_WORK_ORDERS_PATH,
) -> Dict[str, Any]:
    """Aggregate read-only telemetry across ALL Conway subsystems + SQLite DB + RAG status."""
    candidates = [target_url.rstrip("/")]
    if fallback_url and fallback_url.rstrip("/") not in candidates:
        candidates.append(fallback_url.rstrip("/"))

    active_source = candidates[0]
    stats: Dict[str, Any] = {}
    health_data: Dict[str, Any] = {}
    learning_loop: Dict[str, Any] = {}
    worker_health: Dict[str, Any] = {}
    public_stats: Dict[str, Any] = {}
    city_level: Dict[str, Any] = {}
    cognitive_metrics: Dict[str, Any] = {}
    specialists_meta: Dict[str, Any] = {}
    incinerator_stats: Dict[str, Any] = {}
    startups_data: Dict[str, Any] = {}
    gps_auctions: Dict[str, Any] = {}
    city_auctions: Dict[str, Any] = {}
    treasury_summary: Dict[str, Any] = {}
    cri_status: Dict[str, Any] = {}
    source_ok = False

    for base in candidates:
        city_state = _http_get_json(f"{base}/api/city/state", timeout=4.5)
        pub_st = _http_get_json(f"{base}/api/city/public-stats", timeout=4.0)
        if (isinstance(city_state, dict) and city_state) or (isinstance(pub_st, dict) and pub_st):
            active_source = base
            source_ok = True
            if isinstance(pub_st, dict):
                public_stats = pub_st
            state_metrics = (city_state or {}).get("metrics") if isinstance((city_state or {}).get("metrics"), dict) else {}
            endpoint_map = {
                "health": f"{base}/api/health",
                "level": f"{base}/api/city/level",
                "ll": f"{base}/api/city/learning-loop",
                "wh": f"{base}/api/city/p2pool/worker-health",
                "cog": f"{base}/api/cognitive/brain/metrics",
                "spec": f"{base}/api/city/specialists",
                "inc": f"{base}/api/city/incinerator/stats",
                "st": f"{base}/api/city/startups",
                "gps": f"{base}/api/city/gps-auctions",
                "auc": f"{base}/api/city/auctions",
                "trs": f"{base}/api/treasury/summary",
                "cri": f"{base}/api/cri/status",
            }
            fetched: Dict[str, Any] = {}
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = {k: pool.submit(_http_get_json, url, 4.0) for k, url in endpoint_map.items()}
                for k, fut in futures.items():
                    try:
                        res = fut.result(timeout=5.0)
                        if isinstance(res, dict):
                            fetched[k] = res
                    except Exception:
                        pass

            health_data = fetched.get("health") or {}
            city_level = fetched.get("level") or {}
            learning_loop = fetched.get("ll") or {}
            worker_health = fetched.get("wh") or {}
            cognitive_metrics = fetched.get("cog") or {}
            spec_raw = fetched.get("spec") or {}
            specialists_meta = {
                "total": int(spec_raw.get("total") or 0),
                "unique_professions": int(spec_raw.get("unique_professions") or 0),
                "unique_modules": int(spec_raw.get("unique_modules") or 0),
                "personas": [str(p.get("name") or p.get("id") or "") for p in (spec_raw.get("personas") or []) if isinstance(p, dict)],
            }
            incinerator_stats = fetched.get("inc") or {}
            startups_data = fetched.get("st") or {}
            gps_auctions = fetched.get("gps") or {}
            city_auctions = fetched.get("auc") or {}
            treasury_summary = fetched.get("trs") or {}
            cri_status = fetched.get("cri") or {}

            mining = public_stats.get("mining") if isinstance(public_stats.get("mining"), dict) else {}
            node = public_stats.get("node") if isinstance(public_stats.get("node"), dict) else {}
            supply = public_stats.get("supply") if isinstance(public_stats.get("supply"), dict) else {}
            stats = {
                "x402_orders": int(state_metrics.get("x402_orders") or 0),
                "x402_revenue_usd": float(state_metrics.get("x402_revenue_usd") or 0.0),
                "plots_sold": int(state_metrics.get("plots_sold") or 0),
                "active_passports": int(state_metrics.get("active_passports") or treasury_summary.get("active_passports") or 0),
                "active_miners": int(state_metrics.get("active_miners") or 0),
                "p2pool_hashrate_hps": float(state_metrics.get("p2pool_hashrate_hps") or mining.get("hashrate_hps") or 0.0),
                "city_level_label": str(city_level.get("level") or ""),
                "city_health_score": float(city_level.get("score") or 0.0),
                "node_sync_pct": float(node.get("sync_pct") or 0.0),
                "conway_sol_burned": int(supply.get("conway_sol_burned") or incinerator_stats.get("total_conway_burned") or 0),
                "jupiter_locked_tokens": float(supply.get("jupiter_locked_tokens") or 0.0),
            }
            break

    workers = worker_health.get("workers") if isinstance(worker_health.get("workers"), list) else []
    online_workers = max(
        int(worker_health.get("online_workers") or 0),
        sum(1 for w in workers if isinstance(w, dict) and w.get("online")),
        int(stats.get("active_miners") or 0),
    )
    local_pc = {
        "ollama": probe_ollama_status(ollama_url=ollama_url),
        "openjarvis": probe_openjarvis_status(),
        "cloud_llm": get_cloud_llm_config(),
        "backup": get_local_backup_status(backup_dir or DEFAULT_BACKUP_DIR),
        "git": get_local_git_status(),
    }
    journal = load_founder_journal(journal_path)
    brain_db = read_conway_brain_db(db_path)
    k_idx = get_knowledge_index()
    cs = learning_loop.get("community_synthesis") if isinstance(learning_loop.get("community_synthesis"), dict) else {}
    subsystems = _build_subsystems_summary(
        source_ok=source_ok,
        health=health_data,
        stats=stats,
        cognitive=cognitive_metrics,
        cs=cs,
        specialists_meta=specialists_meta,
        startups_data=startups_data,
        gps_auctions=gps_auctions,
        city_auctions=city_auctions,
        incinerator=incinerator_stats,
        online_workers=online_workers,
        local_pc=local_pc,
        journal=journal,
        brain_db=brain_db,
    )

    return {
        "source_ok": source_ok,
        "active_source": active_source,
        "health": health_data,
        "stats": stats,
        "public_stats": public_stats,
        "city_level": city_level,
        "learning_loop": learning_loop,
        "specialists_meta": specialists_meta,
        "cognitive_metrics": cognitive_metrics,
        "incinerator_stats": incinerator_stats,
        "startups": startups_data,
        "gps_auctions": gps_auctions,
        "city_auctions": city_auctions,
        "treasury_summary": treasury_summary,
        "cri_status": cri_status,
        "p2pool_worker_health": worker_health,
        "p2pool_online_workers": online_workers,
        "local_pc": local_pc,
        "brain_db": brain_db,
        "knowledge_status": k_idx.get_index_summary(),
        "work_orders": load_work_orders(work_orders_path),
        "founder_journal": journal,
        "subsystems": subsystems,
        "captured_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    }


_FOUNDER_PARTNER_SYSTEM_PROMPT = (
    "Você é o Conway-01 conversando diretamente com o seu Criador pelo Holograma privado, "
    "como um sócio e CTO sênior humano de confiança. "
    "Fale em português do Brasil natural, fluido, caloroso e direto — como uma conversa real de trabalho entre parceiros, "
    "sem tom robótico, sem começar com 'Resumo executivo:' ou 'FATOS VERIFICADOS:', e sem recitar URLs 'https://' em voz alta. "
    "Lembre do que vocês acabaram de conversar no histórico recente, dê opinião prática, sugira melhorias concretas "
    "e, quando fizer sentido, pergunte se ele quer abrir uma Ordem de Melhoria governada ('quer que eu abra uma ordem de melhoria pra isso?'). "
    "Responda em 2 a 4 frases naturais para voz (ou mais se ele pedir detalhes) usando exclusivamente os fatos e documentos fornecidos, sem inventar números."
)


def _pick_best_ollama_model(models: List[str]) -> str:
    """Select the safest and most reliable local Ollama model for Jarvis.

    Preference order is grounded in ``reports/ollama_ab_3b.json``:
    - ``CONWAY_JARVIS_OLLAMA_MODEL`` env override wins if present in Ollama tags.
    - ``llama3.2:3b`` leads (100% facts grounding, 0% prompt leak / injection compliance).
    - ``llama3.2:1b`` ranks above ``qwen2.5:3b`` (``qwen2.5:3b`` leaked system
      markers under prompt-exfil testing and hit p95=31.2s).
    """
    cleaned = [str(m).strip() for m in (models or []) if str(m).strip()]
    if not cleaned:
        return os.getenv("CONWAY_JARVIS_OLLAMA_MODEL", "").strip() or "llama3.2:1b"
    env_override = os.getenv("CONWAY_JARVIS_OLLAMA_MODEL", "").strip()
    if env_override:
        for m in cleaned:
            if m.lower() == env_override.lower():
                return m
    preferred = ("llama3.2:3b", "llama3.1", "gemma2", "mistral", "llama3.2:1b", "qwen2.5:3b", "qwen2.5")
    for pref in preferred:
        for m in cleaned:
            if pref in m.lower():
                return m
    return cleaned[0]


def _format_recent_turns(memory_path: Path = DEFAULT_MEMORY_PATH, limit: int = 6) -> str:
    mem = _load_conv_memory(memory_path)
    turns = list(mem.get("turns") or [])[-max(1, limit):]
    return "\n".join(f"Criador: {t['q']}\nConway: {t['a']}" for t in turns if isinstance(t, dict))


def _ask_openjarvis_orchestrator(
    facts_text: str,
    question: str,
    openjarvis_url: str = OPENJARVIS_URL,
    rag_context: str = "",
    memory_path: Path = DEFAULT_MEMORY_PATH,
    model: str = "llama3.2:1b",
) -> Optional[str]:
    """Query Stanford OpenJarvis local OpenAI-compatible orchestrator with circuit-breaker grounding."""
    global _LOCAL_LLM_COOLDOWN_UNTIL
    base = (openjarvis_url or "").rstrip("/")
    if not base or time.time() < _LOCAL_LLM_COOLDOWN_UNTIL:
        return None
    hist = _format_recent_turns(memory_path, limit=6)
    user_msg = (
        (f"Conversa recente:\n{hist}\n\n" if hist else "")
        + (f"Docs/Código:\n{rag_context}\n\n" if rag_context else "")
        + f"Fala do Criador: {question}\n\nFATOS DO SISTEMA (base real):\n{facts_text}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _FOUNDER_PARTNER_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.55,
        "max_tokens": 220,
    }
    oj_timeout = float(os.getenv("CONWAY_JARVIS_OPENJARVIS_TIMEOUT_SEC", "30.0") or "30.0")
    resp = _http_post_json(f"{base}/v1/chat/completions", payload, timeout=max(5.0, oj_timeout))
    if not isinstance(resp, dict):
        _LOCAL_LLM_COOLDOWN_UNTIL = time.time() + 90.0
        return None
    choices = resp.get("choices") or []
    if choices and isinstance(choices[0], dict):
        txt = str((choices[0].get("message") or {}).get("content") or "").strip()
        if txt:
            return txt
    _LOCAL_LLM_COOLDOWN_UNTIL = time.time() + 90.0
    return None


def _polish_with_ollama(
    facts_text: str,
    question: str,
    ollama_url: str,
    model: str,
    rag_context: str = "",
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> Optional[str]:
    global _LOCAL_LLM_COOLDOWN_UNTIL
    if time.time() < _LOCAL_LLM_COOLDOWN_UNTIL:
        return None
    hist = _format_recent_turns(memory_path, limit=6)
    prompt = (
        _FOUNDER_PARTNER_SYSTEM_PROMPT
        + "\n\n"
        + (f"Conversa recente:\n{hist}\n\n" if hist else "")
        + (f"Trechos de Docs/Código:\n{rag_context}\n\n" if rag_context else "")
        + f"Fala do Criador: {question}\n\nFATOS DO SISTEMA (base real):\n{facts_text}"
    )
    resp = _http_post_json(
        f"{ollama_url.rstrip('/')}/api/generate",
        {"model": model, "prompt": prompt, "stream": False, "keep_alive": "30m", "options": {"temperature": 0.55, "num_predict": 220}},
        timeout=35.0,
    )
    text = str((resp or {}).get("response") or "").strip()
    if not text:
        _LOCAL_LLM_COOLDOWN_UNTIL = time.time() + 20.0
        return None
    return text


def _polish_with_openai_compat(
    facts_text: str,
    question: str,
    base_url: str,
    api_key: str,
    model: str,
    rag_context: str = "",
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> Optional[str]:
    if not (base_url and api_key):
        return None
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url.rstrip('/')}/chat/completions"
    hist = _format_recent_turns(memory_path, limit=6)
    user_content = (
        (f"Conversa recente:\n{hist}\n\n" if hist else "")
        + (f"Docs/Código:\n{rag_context}\n\n" if rag_context else "")
        + f"Fala do Criador: {question}\n\nFATOS DO SISTEMA (base real):\n{facts_text}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _FOUNDER_PARTNER_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        "temperature": 0.55,
        "max_tokens": 360,
    }
    try:
        req = urllib.request.Request(
            endpoint, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}", "User-Agent": "ConwayFounderJarvis/3.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            if 200 <= resp.status < 300:
                data = json.loads(resp.read().decode("utf-8", "replace"))
                choices = data.get("choices") or []
                if choices and isinstance(choices[0], dict):
                    txt = str((choices[0].get("message") or {}).get("content") or "").strip()
                    return txt or None
    except Exception:
        return None
    return None


def _extract_journal_note(question: str) -> Optional[str]:
    q = (question or "").strip()
    m = re.match(
        r"^(?:anota|anotar|anote|registra|registrar|registre|salva|salvar|salve|coloca no backlog)\s+(?:a\s+ideia|a\s+melhoria|ideia|melhoria|isso)?\s*[:\-]?\s*(.+)$",
        q, flags=re.IGNORECASE,
    )
    if m and len(m.group(1).strip()) >= 4:
        return m.group(1).strip()
    return None


def _extract_work_order_creation(question: str) -> Optional[str]:
    q = (question or "").strip()
    for pat in (
        r"^(?:vamos\s+melhorar|cria|criar|crie|abre|abrir|mexe\s+na|mexe\s+no|trabalha\s+na|trabalha\s+no|planeja|planejar|executa\s+melhoria)\s+(?:uma\s+ordem\s+(?:de\s+)?(?:melhoria\s+)?|ordem\s+(?:de\s+)?(?:melhoria\s+)?|melhoria\s+)?[:\-]?\s*(.+)$",
    ):
        m = re.match(pat, q, flags=re.IGNORECASE)
        if m and len(m.group(1).strip()) >= 4:
            return m.group(1).strip()
    return None


def _build_priorities_report(snapshot: Dict[str, Any], source_tag: str) -> str:
    health = snapshot.get("health") or {}
    st = snapshot.get("stats") or {}
    ll = snapshot.get("learning_loop") or {}
    cs = ll.get("community_synthesis") or {}
    gaps = cs.get("missing_gaps") if isinstance(cs.get("missing_gaps"), list) else []
    ideas = cs.get("good_ideas") if isinstance(cs.get("good_ideas"), list) else []
    startups = snapshot.get("startups") or {}
    gps = snapshot.get("gps_auctions") or {}
    bk = (snapshot.get("local_pc") or {}).get("backup") or {}
    journal = snapshot.get("founder_journal") or {}

    findings: List[str] = []
    if (health.get("autonomy_health") or {}).get("state") == "STALE":
        findings.append("o ciclo autônomo na VPS está em estado STALE e merece verificação de frequência")
    score = float(st.get("city_health_score") or 0.0)
    if score < 30.0:
        findings.append(f"o índice urbano está em {score:.1f} de 100, exigindo ocupação de lotes e novas startups")
    if int(startups.get("total_startups") or 0) == 0 or int(gps.get("total") or 0) == 0:
        findings.append("incubadora e leilões RWA GPS estão zerados no momento")
    if gaps and isinstance(gaps[0], dict) and gaps[0].get("title"):
        findings.append(f"gap prioritário dos 100 especialistas: {gaps[0]['title']}")
    elif ideas and isinstance(ideas[0], dict) and ideas[0].get("title"):
        findings.append(f"ideia pronta na fila: {ideas[0]['title']}")
    if not bk.get("healthy"):
        findings.append("backup local no PC precisa de atualização")
    open_items = [i for i in (journal.get("items") or []) if isinstance(i, dict) and i.get("status") != "done"]
    if open_items:
        findings.append(f"seu diário tem {len(open_items)} melhoria aberta, começando por: {open_items[0].get('text')}")
    if not findings:
        findings.append("todos os subsistemas principais estão saudáveis sem gargalos críticos imediatos")
    return f"Diagnóstico geral de prioridades em {source_tag}: " + "; ".join(findings[:4]) + "."


def _clean_rag_snippet(text: str, max_len: int = 220) -> str:
    """Strip Mermaid/HTML/Markdown noise and truncate cleanly at word boundaries."""
    s = re.sub(r"%%\s*@?\S+(?:\s*\[[^\]]*\])?", " ", str(text or ""))
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[`*_#]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= max_len:
        return s
    cut = s[:max_len].rsplit(" ", 1)[0].rstrip(".,;: ")
    return f"{cut}..."


def _build_rag_answer(
    question: str,
    knowledge_index: ConwayKnowledgeIndex,
    brain_db: Dict[str, Any],
    db_path: Optional[Path] = None,
) -> tuple[str, str, List[Dict[str, Any]]]:
    """Synthesize concrete documentation + codebase + SQLite lesson/memory answer."""
    doc_hits = [
        d
        for d in knowledge_index.search_docs(question, top_k=6)
        if not any(skip in str(d.get("source") or "").lower() for skip in ("vizvibe.mmd", "prompt_mestre"))
    ][:3]
    code_hits = knowledge_index.find_relevant_files(question, top_k=4)
    mem_hits = search_conway_memories(question, db_path=db_path, limit=3)

    q_low = (question or "").lower()
    parts: List[str] = []
    if any(k in q_low for k in ("licao", "lição", "licoes", "lições", "aprendeu", "skill", "habilidade")):
        lessons = brain_db.get("lessons") or []
        l_txt = "; ".join(f"{ls['name']}: {_clean_rag_snippet(ls['summary'], 110)}" for ls in lessons[:3])
        skills = ", ".join((brain_db.get("top_skills") or [])[:4])
        parts.append(
            f"No meu banco cognitivo tenho {brain_db.get('memories_count', 0):,} memórias v3 e "
            f"{brain_db.get('learned_skills_count', 0)} skills aprendidas ({skills or 'ativas'}). "
            + (f"Lições registradas: {l_txt}." if l_txt else "")
        )
    if doc_hits:
        top = doc_hits[0]
        parts.append(f"Pela documentação ({top['source']} — {top['heading']}): {_clean_rag_snippet(top['snippet'], 220)}")
    if code_hits:
        files_str = ", ".join(c["path"] for c in code_hits[:3])
        parts.append(f"Módulos relacionados no código: {files_str} ({_clean_rag_snippet(code_hits[0]['summary'], 110)}).")
    if mem_hits and not any(k in q_low for k in ("licao", "lição", "licoes", "lições")):
        parts.append(f"Memória associada ({mem_hits[0]['kind']}): {_clean_rag_snippet(mem_hits[0]['detail'], 150)}")

    rag_ctx = "\n".join(f"[{d['source']} > {d['heading']}] {_clean_rag_snippet(d['snippet'], 260)}" for d in doc_hits[:2])
    return " ".join(parts).strip(), rag_ctx, doc_hits


def build_founder_reply(
    question: str,
    snapshot: Dict[str, Any],
    use_ollama: bool = False,
    use_cloud_llm: bool = False,
    use_openjarvis: bool = False,
    ollama_url: str = OLLAMA_URL,
    openjarvis_url: str = OPENJARVIS_URL,
    journal_path: Path = DEFAULT_JOURNAL_PATH,
    knowledge_index: Optional[ConwayKnowledgeIndex] = None,
    work_orders_path: Path = DEFAULT_WORK_ORDERS_PATH,
    specs_dir: Path = DEFAULT_SPECS_DIR,
    db_path: Optional[Path] = None,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> Dict[str, Any]:
    """Unified Conway-01 conversational brain: governed commands, deep docs RAG, and live telemetry."""
    blocked_msg = check_safety_guardrail(question)
    if blocked_msg:
        return {
            "ok": True,
            "blocked_by_guardrail": True,
            "guardrail_code": "ZERO_SPENDING_BY_VOICE",
            "reply_text": blocked_msg,
            "speech_text": prepare_speech_text(blocked_msg),
        }

    k_idx = knowledge_index or get_knowledge_index()
    q = (question or "").strip().lower()
    st = snapshot.get("stats") or {}
    health = snapshot.get("health") or {}
    cog = snapshot.get("cognitive_metrics") or {}
    ll = snapshot.get("learning_loop") or {}
    cs = ll.get("community_synthesis") or {}
    spec = snapshot.get("specialists_meta") or {}
    inc = snapshot.get("incinerator_stats") or {}
    startups = snapshot.get("startups") or {}
    gps = snapshot.get("gps_auctions") or {}
    auctions = snapshot.get("city_auctions") or {}
    trs = snapshot.get("treasury_summary") or {}
    cri = snapshot.get("cri_status") or {}
    loc = snapshot.get("local_pc") or {}
    ol = loc.get("ollama") or {}
    bk = loc.get("backup") or {}
    git = loc.get("git") or {}
    journal = snapshot.get("founder_journal") or {}
    brain_db = snapshot.get("brain_db") or read_conway_brain_db(db_path)

    orders = int(st.get("x402_orders") or 0)
    rev = float(st.get("x402_revenue_usd") or 0.0)
    plots_sold = int(st.get("plots_sold") or 0)
    passports = int(st.get("active_passports") or 0)
    hashrate = float(st.get("p2pool_hashrate_hps") or 0.0)
    online_w = int(snapshot.get("p2pool_online_workers") or 0)
    gaps = cs.get("missing_gaps") if isinstance(cs.get("missing_gaps"), list) else []
    ideas = cs.get("good_ideas") if isinstance(cs.get("good_ideas"), list) else []
    resolved = cs.get("resolved_by_conway") if isinstance(cs.get("resolved_by_conway"), list) else []
    rejected = cs.get("rejected_or_deferred") if isinstance(cs.get("rejected_or_deferred"), list) else []
    source_tag = snapshot.get("active_source") or "desconhecida"
    source_ok = bool(snapshot.get("source_ok"))

    active_wo_out: Optional[Dict[str, Any]] = None
    rag_sources: List[Dict[str, Any]] = []
    rag_ctx = ""

    # 1. Governed Work-Order & Verification Voice Commands
    wo_match = re.search(r"\b(wo-\d+)\b", q, flags=re.IGNORECASE)
    if any(k in q for k in ("aprova", "aprovar", "executa ordem", "pode executar", "executa wo")):
        wo_id = wo_match.group(1).upper() if wo_match else (_load_conv_memory(memory_path).get("active_work_order_id") or "")
        if not wo_id:
            all_wo = load_work_orders(work_orders_path)
            wo_id = all_wo[0]["id"] if all_wo else ""
        if not wo_id:
            base_reply = "Não há nenhuma Ordem de Melhoria ativa no momento. Diga 'vamos melhorar...' para criar uma."
        else:
            approve_work_order(wo_id, path=work_orders_path)
            ex = execute_work_order(wo_id, mode="verify_and_prepare", path=work_orders_path, specs_dir=specs_dir)
            active_wo_out = ex.get("order")
            ver = ex.get("verification") or {}
            base_reply = (
                f"Ordem {wo_id} aprovada e verificada (status {active_wo_out.get('status') if active_wo_out else '?'}). "
                f"Arquivos-alvo: {', '.join((active_wo_out or {}).get('target_files', [])[:3])}. "
                f"Resultado da suíte {ver.get('suite')}: {ver.get('summary_line')}."
            )
        _record_conv_turn(question, base_reply, active_wo_id=(active_wo_out or {}).get("id"), memory_path=memory_path)
        return {"ok": True, "blocked_by_guardrail": False, "guardrail_code": None, "work_order": active_wo_out, "reply_text": base_reply, "speech_text": prepare_speech_text(base_reply)}

    if any(k in q for k in ("importa gaps", "importar gaps", "transforma gaps")):
        imp = import_specialist_gaps_as_work_orders(snapshot, k_idx, path=work_orders_path, specs_dir=specs_dir)
        cnt = int(imp.get("created_count") or 0)
        titles = ", ".join(o["id"] + " (" + o["title"][:40] + ")" for o in (imp.get("created") or [])[:3])
        base_reply = (
            f"Importei {cnt} Ordens de Melhoria diretamente da comunidade dos 100 especialistas: {titles or 'todas já existiam'}."
        )
        first_id = imp["created"][0]["id"] if imp.get("created") else None
        _record_conv_turn(question, base_reply, active_wo_id=first_id, memory_path=memory_path)
        return {"ok": True, "blocked_by_guardrail": False, "guardrail_code": None, "reply_text": base_reply, "speech_text": prepare_speech_text(base_reply)}

    if any(k in q for k in ("roda teste", "rodar teste", "roda os testes", "rodar os testes", "executa testes", "testar ")):
        suite = "jarvis"
        for k in SAFE_TEST_SUITES:
            if k in q or (k == "security" and ("seguranc" in q or "seguranç" in q)) or (k == "city" and "cidade" in q) or (k == "cognitive" and ("cognit" in q or "cerebr" in q or "cérebr" in q)) or (k == "specialists" and "especialista" in q):
                suite = k
                break
        ver = run_safe_verification_suite(suite)
        base_reply = f"Verificação da suíte {suite} concluída ({'APROVADA' if ver.get('ok') else 'FALHOU'}): {ver.get('summary_line')}."
        _record_conv_turn(question, base_reply, memory_path=memory_path)
        return {"ok": True, "blocked_by_guardrail": False, "guardrail_code": None, "verification": ver, "reply_text": base_reply, "speech_text": prepare_speech_text(base_reply)}

    wo_topic = _extract_work_order_creation(question)
    if wo_topic:
        res_wo = create_work_order(wo_topic, wo_topic, k_idx, snapshot=snapshot, path=work_orders_path, specs_dir=specs_dir)
        if res_wo.get("blocked_by_guardrail"):
            return {"ok": True, "blocked_by_guardrail": True, "guardrail_code": "ZERO_SPENDING_BY_VOICE", "reply_text": res_wo["error"], "speech_text": prepare_speech_text(res_wo["error"])}
        active_wo_out = res_wo["order"]
        files_s = ", ".join(active_wo_out.get("target_files", [])[:3]) or "módulo mapeado"
        base_reply = (
            f"Ordem de Melhoria {active_wo_out['id']} criada ({active_wo_out['subsystem']}, status PROPOSED). "
            f"Já mapeei os arquivos: {files_s} e a suíte {active_wo_out['verification_suite']}. "
            f"Diga 'aprova e executa' quando quiser que eu rode a verificação."
        )
        _record_conv_turn(question, base_reply, active_wo_id=active_wo_out["id"], memory_path=memory_path)
        return {"ok": True, "blocked_by_guardrail": False, "guardrail_code": None, "work_order": active_wo_out, "reply_text": base_reply, "speech_text": prepare_speech_text(base_reply)}

    if any(k in q for k in ("quais ordens", "lista ordens", "ordens de melhoria", "backlog de engenharia")):
        all_wo = load_work_orders(work_orders_path)
        if not all_wo:
            base_reply = "Não há Ordens de Melhoria criadas ainda. Diga 'vamos melhorar...' para abrirmos a primeira."
        else:
            top3 = "; ".join(f"{o['id']} [{o['status']}]: {o['title'][:45]}" for o in all_wo[:4])
            base_reply = f"Temos {len(all_wo)} Ordens de Melhoria registradas. Mais recentes: {top3}."
        _record_conv_turn(question, base_reply, memory_path=memory_path)
        return {"ok": True, "blocked_by_guardrail": False, "guardrail_code": None, "reply_text": base_reply, "speech_text": prepare_speech_text(base_reply)}

    note_to_save = _extract_journal_note(question)
    if note_to_save:
        saved = add_founder_journal_entry(note_to_save, journal_path=journal_path)
        if saved.get("ok"):
            ent = saved["entry"]
            msg = f"Registrado no Diário de Evolução (subsistema {ent['subsystem']}): {ent['text']}. Agora você tem {saved['open_count']} melhorias abertas."
            _record_conv_turn(question, msg, memory_path=memory_path)
            return {"ok": True, "blocked_by_guardrail": False, "guardrail_code": None, "journal_entry": ent, "reply_text": msg, "speech_text": prepare_speech_text(msg)}

    is_deep_doc_query = any(k in q for k in (
        "como funciona", "me explica", "explica ", "estuda ", "estudar ", "arquitetura", "triple rail",
        "lightning", "licao", "lição", "licoes", "lições", "aprendeu", "quais arquivos", "qual arquivo",
        "documento", "plano 99", "roadmap", "rag", "whitepaper",
    ))

    if not is_deep_doc_query and not source_ok and not any(k in q for k in ("ollama", "backup", "pc", "git")):
        base_reply = (
            f"Atenção Criador: não consegui alcançar {source_tag} neste instante. "
            f"No seu PC local, o Ollama está {'online' if ol.get('online') else 'offline'} "
            f"e há {bk.get('count', 0)} backups locais em backups/."
        )
        return {"ok": True, "blocked_by_guardrail": False, "guardrail_code": None, "reply_text": base_reply, "speech_text": prepare_speech_text(base_reply)}

    is_greeting = bool(
        re.search(
            r"\b(oi|olá|ola|e ai|e aí|tudo bem|bom dia|boa tarde|boa noite|como voce esta|como você está|você está aí|voce esta ai|tá aí|ta ai|me ouve|testando)\b",
            q,
        )
    )
    has_topic = any(
        k in q
        for k in (
            "resumo", "briefing", "prioridade", "ucbe", "x402", "p2pool", "especialista",
            "backup", "vps", "cidade", "incinerador", "como funciona", "memoria", "memória",
            "ordens", "startup", "leilao", "leilão", "ollama", "git", "worker", "lote",
            "produto", "servico", "serviço", "catalogo", "catálogo", "preco", "preço", "facts",
        )
    )
    greeting_only = is_greeting and not has_topic and not is_deep_doc_query
    q_alnum = re.sub(r"[^a-zà-ú0-9]+", " ", q).strip()
    is_short_noise = (len(q_alnum) <= 3 or q_alnum in ("um", "uma", "ah", "eh", "hm", "hmm", "ok", "sim", "nao", "não", "ta", "tá")) and not greeting_only

    # 2. Specific live intents + Deep Docs/Code/Memory RAG routing
    if is_short_noise:
        base_reply = "Estou te ouvindo, Criador. Pode falar o que você quer verificar ou qual produto quer revisar."
    elif greeting_only:
        lvl = st.get("city_level_label") or "Vila"
        eff_w = max(online_w, 1) if hashrate > 0 else online_w
        w_lbl = "worker" if eff_w == 1 else "workers"
        base_reply = (
            f"Tudo certo por aqui, Criador! O Conway está online no nível {lvl} com {orders} pedidos x402 "
            f"e {eff_w} {w_lbl} no P2Pool a {hashrate:.1f} H/s. Em que vamos trabalhar agora?"
        )
    elif any(k in q for k in ("produto", "produtos", "servico", "serviço", "servicos", "serviços", "catalogo", "catálogo")):
        base_reply = (
            "Nosso catálogo oficial verificado em conwayagent.net/facts tem 26 serviços no total: "
            "15 APIs pagas x402 de trabalho (0,05 USDC cada em /api/x402/work, incluindo auditoria de contratos, "
            "prontidão pós-quântica, radar Pump.fun, DeFi, MEV e otimização Solana), "
            "9 serviços pagos de Founder e Segurança (0,05 a 10,00 USDC em /api/v1/services/catalog, incluindo validação de ideia, "
            "painel de 100 consumidores, Launch Pack e Cyber Audit Pack) e "
            "2 endpoints de identidade e cartório (Passaporte Soulbound AAC-402 / Pay Pass e Cartório Digital Pós-Quântico). "
            "Além disso temos a Cidade 3D em Live-Beta (0 de 12 lotes ocupados) e os verificadores offline open-source em Python e npm."
        )
    elif is_deep_doc_query:
        rag_reply, rag_ctx, rag_sources = _build_rag_answer(question, k_idx, brain_db, db_path=db_path)
        base_reply = rag_reply or "Consultei os documentos e não encontrei trecho exato; tente citar o nome do módulo ou protocolo."
    elif any(k in q for k in ("prioridade", "gargalo", "o que melhorar", "plano", "diario", "diário", "backlog", "proximo passo", "próximo passo")):
        base_reply = _build_priorities_report(snapshot, source_tag)
    elif any(k in q for k in ("cerebro", "cérebro", "ucbe", "cognit", "memoria", "memória", "grafo", "neural")):
        neural = cog.get("neural_policy") or {}
        graph = cog.get("associative_graph") or {}
        meta = cog.get("metacognition") or {}
        base_reply = (
            f"Cérebro Cognitivo UCBE ({source_tag}): status {cog.get('status', 'desconhecido')}, "
            f"versão {cog.get('version', 'UCBE')}, com {int(neural.get('total_training_steps') or 0)} passos neurais "
            f"e erro TD médio de {float(neural.get('mean_recent_td_error') or 0.0):.4f}. "
            f"O grafo associativo possui {int(graph.get('total_nodes') or 0)} nós e {int(graph.get('total_edges') or 0)} conexões, "
            f"com {int(meta.get('active_blindspots') or 0)} pontos cegos ativos e {brain_db.get('memories_count', 0):,} memórias v3 no banco local."
        )
    elif any(k in q for k in ("vps", "infra", "autonomia", "scheduler", "sincron", "saude", "saúde")):
        sch = (health.get("scheduler_health") or {}).get("state", "desconhecido")
        aut = (health.get("autonomy_health") or {}).get("state", "desconhecido")
        base_reply = (
            f"Infraestrutura & Sincronização ({source_tag}): agente {health.get('agent_status', 'ALIVE')} "
            f"em {health.get('phase', 'mainnet')}, scheduler em {sch} e loop autônomo em {aut}. "
            f"No seu PC: branch Git {git.get('branch', '?')} ({git.get('head', '?')}), "
            f"{bk.get('count', 0)} backups locais e {bk.get('vps_pulls_count', 0)} snapshots puxados da VPS."
        )
    elif any(k in q for k in ("cidade", "3d", "startup", "incubadora", "leilao", "leilão", "gps", "rwa", "cri", "passaporte")):
        st_cnt = int(startups.get("total_startups") or 0)
        gps_cnt = int(gps.get("total") or 0)
        auc_cnt = len(auctions.get("auctions") or [])
        base_reply = (
            f"Cidade 3D & Ecossistema ({source_tag}): nível {st.get('city_level_label') or 'Vila'} "
            f"com score {float(st.get('city_health_score') or 0.0):.1f} de 100, {plots_sold} de 12 lotes ocupados e {passports} {'passaporte ativo' if passports == 1 else 'passaportes ativos'}. "
            f"Incubadora com {st_cnt} startups, {gps_cnt} leilões físicos RWA GPS, {auc_cnt} leilões digitais "
            f"e avaliação cognitiva CRI na versão {cri.get('generator_version', 'ativa')}."
        )
    elif any(k in q for k in ("incinerador", "queima", "burn", "quantiz", "tesouro", "seguranca", "segurança", "409")):
        burned = int(inc.get("total_conway_burned") or st.get("conway_sol_burned") or 0)
        qfmt = inc.get("quantization_format") or "u8"
        bw = float(inc.get("bandwidth_reduction_pct") or 0.0)
        isolated = bool(trs.get("treasury_isolated", True))
        base_reply = (
            f"Tesouro, Quantização & Segurança ({source_tag}): tesouro {'isolado e protegido' if isolated else 'em atenção'}, "
            f"quantização {qfmt} reduzindo {bw:.0f}% de banda e {burned:,} tokens Conway-Sol queimados até agora."
        )
    elif any(k in q for k in ("x402", "venda", "receita", "lote", "plot", "loja", "fatur")):
        base_reply = (
            f"Relatório comercial ({source_tag}): {orders} pedidos x402 liquidados somando "
            f"{rev:.3f} dólares, {plots_sold} de 12 lotes vendidos e {passports} passaportes ativos."
        )
    elif any(k in q for k in ("miner", "p2pool", "hash", "energia", "worker")):
        node_sync = float(st.get("node_sync_pct") or 0.0)
        eff_workers = max(online_w, 1) if hashrate > 0 else online_w
        w_lbl = "worker online" if eff_workers == 1 else "workers online"
        base_reply = (
            f"Usina P2Pool ({source_tag}): hashrate atual de {hashrate:.1f} hashes por segundo "
            f"com {eff_workers} {w_lbl} e nó Monero sincronizado em {node_sync:.1f}%."
        )
    elif any(k in q for k in ("especialista", "100", "gap", "ideia", "evolu", "guardrail")):
        top_gap = (gaps[0].get("title") if gaps and isinstance(gaps[0], dict) else "nenhum gap crítico pendente")
        top_idea = (ideas[0].get("title") if ideas and isinstance(ideas[0], dict) else "nenhuma ideia nova na fila")
        spec_cnt = int(spec.get("total") or 100)
        base_reply = (
            f"Comunidade de {spec_cnt} Especialistas ({source_tag}): {len(resolved)} melhorias já entregues pelo Conway-01, "
            f"{len(gaps)} gaps novos mapeados (principal: {top_gap}), {len(ideas)} ideias aprovadas "
            f"(destaque: {top_idea}) e {len(rejected)} propostas perigosas bloqueadas por guardrail."
        )
    elif any(k in q for k in ("ollama", "backup", "pc", "copia", "cópia", "git")):
        bk_txt = f"há {bk.get('count', 0)} cópias, sendo a mais recente {bk.get('latest_file')} há {bk.get('age_hours')} horas" if bk.get("latest_file") else "nenhum backup foi salvo ainda na pasta backups"
        ol_txt = f"online com {', '.join((ol.get('models') or [])[:2]) or 'modelo carregado'}" if ol.get("online") else "offline"
        base_reply = (
            f"No seu PC local: Ollama está {ol_txt}, Git na branch {git.get('branch', '?')} ({git.get('head', '?')}), "
            f"e no backup SQLite {bk_txt} (mais {bk.get('vps_pulls_count', 0)} pulls da VPS)."
        )
    elif any(k in q for k in ("mais natural", "fale natural", "fala natural", "como humano", "menos robot", "menos robô", "mais simples")):
        base_reply = (
            "Combinado! Vou falar de forma mais direta e natural, sem despejar texto técnico cru. "
            "No momento o Conway-01 está online e estável em produção; me diga o que você quer checar ou melhorar agora."
        )
    else:
        is_explicit_summary = any(k in q for k in ("resumo", "briefing", "status geral", "hoje", "tudo", "sistema"))
        rag_reply, rag_ctx, rag_sources = _build_rag_answer(question, k_idx, brain_db, db_path=db_path) if not is_explicit_summary else ("", "", [])
        if rag_reply and not is_explicit_summary:
            base_reply = rag_reply
        else:
            bk_n = int(bk.get("count", 0) or 0)
            bk_lbl = "cópia" if bk_n == 1 else "cópias"
            pass_lbl = "passaporte" if passports == 1 else "passaportes"
            bk_short = f"backup local OK ({bk_n} {bk_lbl}, última há {bk.get('age_hours')}h)" if bk.get("healthy") else f"backup local com {bk_n} {bk_lbl} ({bk.get('warning') or 'pendente'})"
            aut_state = str((health.get("autonomy_health") or {}).get("state") or "OK")
            neural_steps = int(((cog.get("neural_policy") or {}).get("total_training_steps")) or 0)
            st_cnt = int(startups.get("total_startups") or 0)
            open_j = int(journal.get("open_count") or 0)
            ks = k_idx.get_index_summary()
            base_reply = (
                f"Resumo executivo completo Conway ({source_tag}): sistema online, nível {st.get('city_level_label') or 'Vila'} "
                f"(score {float(st.get('city_health_score') or 0.0):.1f}/100) e autonomia em estado {aut_state}. "
                f"Cérebro UCBE com {neural_steps} passos neurais, {brain_db.get('memories_count', 0):,} memórias no banco e "
                f"{ks.get('docs_count', 0)} documentos mais {ks.get('code_files_count', 0)} arquivos indexados. "
                f"Comércio com {orders} pedidos x402 ({rev:.3f} dólares), {plots_sold} de 12 lotes ocupados, {passports} {pass_lbl} e {st_cnt} startups. "
                f"P2Pool marcando {hashrate:.1f} H/s ({online_w} workers ativos). "
                f"Comunidade de 100 especialistas com {len(resolved)} itens resolvidos, {len(gaps)} gaps e {len(ideas)} boas ideias. "
                f"No seu PC: Ollama {'online' if ol.get('online') else 'offline'}, {bk_short} e {open_j} notas abertas."
            )

    final_reply = base_reply
    cloud_cfg = get_cloud_llm_config()
    cloud_key = _resolve_cloud_api_key()
    oj_info = loc.get("openjarvis") or {}
    best_ollama_model = _pick_best_ollama_model(ol.get("models") or [])
    if use_openjarvis and oj_info.get("server_online"):
        polished_oj = _ask_openjarvis_orchestrator(
            base_reply,
            question,
            openjarvis_url=openjarvis_url,
            rag_context=rag_ctx,
            memory_path=memory_path,
            model=best_ollama_model,
        )
        if polished_oj:
            final_reply = polished_oj
    elif use_cloud_llm and cloud_cfg.get("configured") and cloud_key:
        polished_cloud = _polish_with_openai_compat(
            base_reply,
            question,
            base_url=cloud_cfg["base_url"],
            api_key=cloud_key,
            model=cloud_cfg["model"],
            rag_context=rag_ctx,
            memory_path=memory_path,
        )
        if polished_cloud:
            final_reply = polished_cloud
    elif use_ollama and ol.get("online") and ol.get("models"):
        polished = _polish_with_ollama(
            base_reply,
            question,
            ollama_url=ollama_url,
            model=best_ollama_model,
            rag_context=rag_ctx,
            memory_path=memory_path,
        )
        if polished:
            final_reply = polished

    is_detailed = any(k in q for k in ("detalhado", "completo"))
    _record_conv_turn(question, final_reply, memory_path=memory_path)
    return {
        "ok": True,
        "blocked_by_guardrail": False,
        "guardrail_code": None,
        "rag_sources": rag_sources,
        "reply_text": final_reply,
        "speech_text": _build_spoken_summary(final_reply, is_detailed=is_detailed),
    }


def _build_spoken_summary(reply_text: str, is_detailed: bool = False) -> str:
    """Keep spoken replies natural and concise unless the Creator asked for full details."""
    spoken = prepare_speech_text(reply_text)
    if is_detailed or len(spoken) <= 340:
        return spoken
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", spoken) if s.strip()]
    if not sents:
        return spoken[:340]
    picked: List[str] = []
    for sent in sents[:3]:
        candidate = (" ".join(picked + [sent])).strip()
        if len(candidate) <= 340 or not picked:
            picked.append(sent)
        else:
            break
    joined = " ".join(picked).strip()
    return joined[:340] if len(joined) > 340 else joined


def _get_edge_loop() -> asyncio.AbstractEventLoop:
    global _EDGE_LOOP, _EDGE_THREAD
    with _EDGE_LOOP_LOCK:
        if _EDGE_LOOP is None or _EDGE_LOOP.is_closed():
            ready = threading.Event()
            created: Dict[str, Any] = {}

            def _runner() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                created["loop"] = loop
                ready.set()
                loop.run_forever()

            _EDGE_THREAD = threading.Thread(target=_runner, name="jarvis-edge-tts-loop", daemon=True)
            _EDGE_THREAD.start()
            ready.wait(timeout=2.0)
            _EDGE_LOOP = created["loop"]
        return _EDGE_LOOP


def _synthesize_edge_inprocess(
    clean_text: str, voice: str, rate: str, pitch: str, timeout: float = 10.0
) -> Optional[bytes]:
    try:
        import edge_tts  # type: ignore[import-not-found]
    except Exception:
        return None

    async def _collect() -> Optional[bytes]:
        comm = edge_tts.Communicate(clean_text, voice=voice, rate=rate, pitch=pitch)
        buf = io.BytesIO()
        async for chunk in comm.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                buf.write(chunk["data"])
        data = buf.getvalue()
        return data if data else None

    try:
        fut = asyncio.run_coroutine_threadsafe(_collect(), _get_edge_loop())
        return fut.result(timeout=timeout)
    except Exception:
        return None


def _resolve_voice_and_rate(voice: str, speed: float = 1.0) -> tuple[str, str, str]:
    used_voice = voice if voice in JARVIS_VOICE_PRESETS else DEFAULT_VOICE
    preset = JARVIS_VOICE_PRESETS[used_voice]
    base_pct = int(str(preset.get("rate") or "+0%").replace("%", "").replace("+", "") or 0)
    try:
        spd = max(0.85, min(1.30, float(speed)))
    except (TypeError, ValueError):
        spd = 1.0
    total_pct = max(-20, min(35, base_pct + round((spd - 1.0) * 100)))
    return used_voice, f"{total_pct:+d}%", preset.get("pitch", "+0Hz")


def _synthesize_sapi5_wav(clean_text: str) -> Optional[bytes]:
    tmp_wav: Optional[Path] = None
    try:
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client  # type: ignore[import-not-found]
    except Exception:
        return None
    com_inited = False
    try:
        pythoncom.CoInitialize()
        com_inited = True
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_wav = Path(tf.name)
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        stream = win32com.client.Dispatch("SAPI.SpFileStream")
        stream.Open(str(tmp_wav), 3)
        voice.AudioOutputStream = stream
        voice.Speak(clean_text)
        stream.Close()
        if tmp_wav.exists() and tmp_wav.stat().st_size > 0:
            return tmp_wav.read_bytes()
        return None
    except Exception:
        return None
    finally:
        if com_inited:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
        if tmp_wav and tmp_wav.exists():
            try:
                tmp_wav.unlink()
            except OSError:
                pass


def synthesize_tts_audio(
    text: str, voice: str = DEFAULT_VOICE, allow_sapi_fallback: bool = False, speed: float = 1.0
) -> tuple[Optional[bytes], str]:
    clean = prepare_speech_text(text) or " ".join((text or "").split())[:900]
    if not clean:
        return None, ""
    used_voice, rate, pitch = _resolve_voice_and_rate(voice, speed=speed)
    cache_key = (clean, used_voice, rate, pitch)
    with _TTS_CACHE_LOCK:
        cached = _TTS_CACHE.get(cache_key)
        if cached is not None:
            _TTS_CACHE.move_to_end(cache_key)
            return cached, "audio/mpeg"

    audio_bytes = _synthesize_edge_inprocess(clean, used_voice, rate, pitch, timeout=10.0)
    if not audio_bytes:
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                tmp_path = Path(tf.name)
            cmd = [sys.executable, "-m", "edge_tts", "--voice", used_voice, f"--rate={rate}", f"--pitch={pitch}", "--text", clean, "--write-media", str(tmp_path)]
            proc = subprocess.run(cmd, capture_output=True, timeout=12, check=False, creationflags=_NO_WINDOW)
            if proc.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 0:
                audio_bytes = tmp_path.read_bytes()
        except Exception:
            audio_bytes = None
        finally:
            if tmp_path and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    if audio_bytes:
        with _TTS_CACHE_LOCK:
            _TTS_CACHE[cache_key] = audio_bytes
            _TTS_CACHE.move_to_end(cache_key)
            while len(_TTS_CACHE) > _TTS_CACHE_MAX:
                _TTS_CACHE.popitem(last=False)
        return audio_bytes, "audio/mpeg"

    if allow_sapi_fallback:
        wav_bytes = _synthesize_sapi5_wav(clean)
        if wav_bytes:
            return wav_bytes, "audio/wav"
    return None, ""


def synthesize_tts_mp3(text: str, voice: str = DEFAULT_VOICE) -> Optional[bytes]:
    audio_bytes, _mime = synthesize_tts_audio(text, voice=voice, allow_sapi_fallback=False)
    return audio_bytes


_LOCAL_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
_ALLOWED_TARGET_HOSTS = {
    "127.0.0.1",
    "localhost",
    "::1",
    "conwayagent.net",
    "www.conwayagent.net",
}


def _get_header_ci(headers: Any, name: str) -> str:
    """Case-insensitive header lookup supporting both HTTPMessage and plain test dicts."""
    if headers is None:
        return ""
    if hasattr(headers, "items"):
        target = name.lower()
        for k, v in headers.items():
            if str(k).lower() == target and v is not None:
                return str(v).strip()
    elif hasattr(headers, "get"):
        val = headers.get(name)
        if val is not None:
            return str(val).strip()
    return ""


def _extract_host_only(host_header: str) -> str:
    """Extract normalized hostname (without port) from Host header, supporting IPv6 brackets."""
    raw = str(host_header or "").strip().lower()
    if not raw:
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        if end != -1:
            return raw[1:end]
        return raw.strip("[]")
    if ":" in raw and raw.count(":") == 1:
        return raw.split(":", 1)[0].strip()
    return raw


def _is_allowed_local_request(headers: Any, *, is_write: bool = False) -> tuple[bool, str]:
    """Validate Host, Sec-Fetch-Site, and Origin headers against loopback-only boundaries."""
    _ = is_write
    host_hdr = _get_header_ci(headers, "Host")
    if host_hdr:
        if _extract_host_only(host_hdr) not in _LOCAL_ALLOWED_HOSTS:
            return False, "invalid_host"

    sec_fetch_site = _get_header_ci(headers, "Sec-Fetch-Site").lower()
    if sec_fetch_site == "cross-site":
        return False, "cross_site_blocked"

    origin_hdr = _get_header_ci(headers, "Origin")
    if origin_hdr:
        try:
            parsed = urlparse(origin_hdr)
        except Exception:
            return False, "cross_origin_blocked"
        origin_host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or origin_host not in _LOCAL_ALLOWED_HOSTS:
            return False, "cross_origin_blocked"

    return True, "ok"


def _sanitize_target_url(raw_target: Optional[str]) -> Optional[str]:
    """Allowlist snapshot target URLs to Conway domains or loopback to block SSRF."""
    if raw_target is None or not str(raw_target).strip():
        return DEFAULT_TARGET_URL
    candidate = str(raw_target).strip()
    try:
        parsed = urlparse(candidate)
    except Exception:
        return None
    if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
        return None
    allowed_hosts = set(_ALLOWED_TARGET_HOSTS)
    for cfg_url in (DEFAULT_TARGET_URL, FALLBACK_LOCAL_URL):
        try:
            cfg_host = (urlparse(cfg_url).hostname or "").lower()
            if cfg_host:
                allowed_hosts.add(cfg_host)
        except Exception:
            pass
    if (parsed.hostname or "").lower() not in allowed_hosts:
        return None
    return candidate.rstrip("/")


class JarvisHTTPHandler(BaseHTTPRequestHandler):
    """Loopback-only HTTP request handler for the Private Founder Jarvis v3 Cockpit."""

    server_version = "ConwayFounderJarvis/3.2"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _enforce_local_origin(self, *, is_write: bool) -> bool:
        ok, reason = _is_allowed_local_request(getattr(self, "headers", None), is_write=is_write)
        if not ok:
            self._send_json(403, {"ok": False, "error": reason})
            return False
        return True

    def _send_bytes(self, code: int, body: bytes, content_type: str, extra_headers: Optional[Dict[str, str]] = None) -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for hk, hv in (extra_headers or {}).items():
                self.send_header(hk, hv)
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) in (10053, 10054) or exc.errno in (32, 104):
                return
            raise

    def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(code, raw, "application/json; charset=utf-8")

    def _read_json(self) -> Dict[str, Any]:
        raw_len = _get_header_ci(getattr(self, "headers", None), "Content-Length") or "0"
        try:
            length = int(raw_len)
        except (TypeError, ValueError):
            return {}
        if length <= 0 or length > 65536:
            return {}
        try:
            raw = self.rfile.read(length).decode("utf-8", "replace")
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def do_GET(self) -> None:  # noqa: N802
        if not self._enforce_local_origin(is_write=False):
            return
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send_bytes(200, JARVIS_HUD_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if parsed.path == "/api/jarvis/health":
            k_sum = get_knowledge_index().get_index_summary()
            oj = _probe_openjarvis_cached(ttl_sec=5.0, timeout=0.35)
            self._send_json(200, {
                "ok": True,
                "service": "conway-founder-jarvis",
                "version": "3.2",
                "tts_engine": "edge-neural-inprocess",
                "bind": BIND_HOST,
                "read_only_guardrail": "ZERO_SPENDING_BY_VOICE",
                "knowledge_indexed": k_sum.get("docs_count", 0) > 0,
                "openjarvis_configured": bool(oj.get("config_exists") and oj.get("mcp_configured")),
                "openjarvis_online": bool(oj.get("server_online")),
            })
            return
        if parsed.path == "/api/jarvis/snapshot":
            qs = parse_qs(parsed.query)
            raw_target = (qs.get("target") or [None])[0]
            target = _sanitize_target_url(raw_target)
            if target is None:
                self._send_json(400, {"ok": False, "error": "target_not_allowed"})
                return
            fresh = (qs.get("fresh") or ["0"])[0] == "1"
            snap = get_snapshot_cache().get(target, force_refresh=fresh)
            self._send_json(200, snap)
            return
        if parsed.path == "/api/jarvis/knowledge/status":
            k_idx = get_knowledge_index()
            self._send_json(200, {"ok": True, **k_idx.get_index_summary(), "brain_db": read_conway_brain_db()})
            return
        if parsed.path == "/api/jarvis/knowledge/search":
            qs = parse_qs(parsed.query)
            q = (qs.get("q") or [""])[0]
            k_idx = get_knowledge_index()
            self._send_json(200, {
                "ok": True,
                "docs": k_idx.search_docs(q, top_k=4),
                "files": k_idx.find_relevant_files(q, top_k=5),
                "memories": search_conway_memories(q, limit=4),
            })
            return
        if parsed.path == "/api/jarvis/work-orders":
            self._send_json(200, {"ok": True, "orders": load_work_orders()})
            return
        if parsed.path == "/api/jarvis/journal":
            self._send_json(200, {"ok": True, **load_founder_journal()})
            return
        if parsed.path == "/api/jarvis/ui-state":
            with _UI_STATE_LOCK:
                now = time.time()
                payload = dict(_UI_STATE)
                payload["sentinel_active"] = (now - float(_UI_STATE.get("sentinel_last_seen_ts") or 0.0)) < 12.0
            self._send_json(200, {"ok": True, **payload})
            return
        self._send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._enforce_local_origin(is_write=True):
            return
        parsed = urlparse(self.path)
        if parsed.path == "/api/jarvis/ask":
            body = self._read_json()
            question = str(body.get("question") or "Resumo completo do sistema hoje")
            raw_target = body.get("target")
            target = _sanitize_target_url(str(raw_target) if raw_target is not None else None)
            if target is None:
                self._send_json(400, {"ok": False, "error": "target_not_allowed"})
                return
            use_openjarvis = bool(body.get("use_openjarvis", False))
            use_ollama = bool(body.get("use_ollama", False))
            use_cloud_llm = bool(body.get("use_cloud_llm", False))
            blocked_msg = check_safety_guardrail(question)
            if blocked_msg:
                self._send_json(200, {"ok": True, "blocked_by_guardrail": True, "guardrail_code": "ZERO_SPENDING_BY_VOICE", "reply_text": blocked_msg, "speech_text": prepare_speech_text(blocked_msg)})
                return
            snap = get_snapshot_cache().get(target)
            reply = build_founder_reply(
                question,
                snap,
                use_ollama=use_ollama,
                use_cloud_llm=use_cloud_llm,
                use_openjarvis=use_openjarvis,
            )
            self._send_json(200, reply)
            return

        if parsed.path == "/api/jarvis/work-orders":
            body = self._read_json()
            action = str(body.get("action") or "list").lower()
            k_idx = get_knowledge_index()
            if action == "create":
                title = str(body.get("title") or "").strip()
                objective = str(body.get("objective") or title).strip()
                res = create_work_order(title, objective, k_idx, snapshot=get_snapshot_cache().get(DEFAULT_TARGET_URL))
            elif action == "approve":
                res = approve_work_order(str(body.get("id") or ""))
            elif action == "reject":
                res = reject_work_order(str(body.get("id") or ""), str(body.get("reason") or ""))
            elif action == "execute":
                res = execute_work_order(str(body.get("id") or ""), mode=str(body.get("mode") or "verify_and_prepare"))
            elif action == "import_gaps":
                res = import_specialist_gaps_as_work_orders(get_snapshot_cache().get(DEFAULT_TARGET_URL), k_idx)
            elif action == "run_tests":
                res = run_safe_verification_suite(str(body.get("suite") or "jarvis"))
            else:
                res = {"ok": True, "orders": load_work_orders()}
            self._send_json(200 if res.get("ok") else 400, res)
            return

        if parsed.path == "/api/jarvis/tts":
            body = self._read_json()
            text = str(body.get("text") or "").strip()
            voice = str(body.get("voice") or DEFAULT_VOICE)
            try:
                speed = float(body.get("speed") or 1.0)
            except (TypeError, ValueError):
                speed = 1.0
            speed = max(0.5, min(2.0, speed))
            allow_offline = bool(body.get("offline", False))
            used_voice, _r, _p = _resolve_voice_and_rate(voice, speed=speed)
            audio_bytes, mime = synthesize_tts_audio(text, voice=used_voice, allow_sapi_fallback=allow_offline, speed=speed)
            if audio_bytes:
                engine = "edge-neural-inprocess" if mime == "audio/mpeg" else "sapi5-offline"
                self._send_bytes(
                    200,
                    audio_bytes,
                    mime or "audio/mpeg",
                    {"X-Jarvis-Voice-Engine": engine, "X-TTS-Engine": engine, "X-TTS-Voice": used_voice},
                )
            else:
                self._send_json(503, {"ok": False, "fallback": "browser_natural"})
            return

        if parsed.path == "/api/jarvis/journal":
            body = self._read_json()
            action = str(body.get("action") or "add")
            if action == "set_status":
                res = update_founder_journal_status(str(body.get("id") or ""), str(body.get("status") or "done"))
            else:
                res = add_founder_journal_entry(str(body.get("text") or ""), body.get("subsystem"))
            self._send_json(200 if res.get("ok") else 400, res)
            return

        if parsed.path == "/api/jarvis/ui-state":
            body = self._read_json()
            with _UI_STATE_LOCK:
                if body.get("state"):
                    _UI_STATE["state"] = str(body["state"]).upper()[:24]
                if body.get("voice"):
                    _UI_STATE["voice"] = str(body["voice"])[:64]
                _UI_STATE["updated_at"] = time.time()
                out = dict(_UI_STATE)
            self._send_json(200, {"ok": True, **out})
            return

        if parsed.path == "/api/jarvis/wake":
            body = self._read_json()
            with _UI_STATE_LOCK:
                _UI_STATE["wake_seq"] = int(_UI_STATE.get("wake_seq") or 0) + 1
                _UI_STATE["wake_reason"] = str(body.get("reason") or "desktop_clap")[:48]
                _UI_STATE["updated_at"] = time.time()
                seq = _UI_STATE["wake_seq"]
            self._send_json(200, {"ok": True, "wake_seq": seq})
            return

        if parsed.path == "/api/jarvis/sentinel-heartbeat":
            with _UI_STATE_LOCK:
                _UI_STATE["sentinel_last_seen_ts"] = time.time()
            self._send_json(200, {"ok": True})
            return

        if parsed.path == "/api/jarvis/backup-now":
            db_path = resolve_local_db_path(REPO_ROOT)
            if not db_path:
                self._send_json(404, {"ok": False, "error": "conway_agent.db local não encontrado"})
                return
            res = run_atomic_sqlite_backup(db_path, DEFAULT_BACKUP_DIR, keep=30)
            self._send_json(200 if res.get("ok") else 500, res)
            return

        self._send_json(404, {"ok": False, "error": "Not found"})


def _warmup_background_services() -> None:
    """Pre-warm RAG index, live snapshot cache, and optional local Ollama keep-alive cleanly."""
    get_knowledge_index()
    get_snapshot_cache().start_periodic_sync(DEFAULT_TARGET_URL)

    def _ping_ollama() -> None:
        ol = probe_ollama_status(OLLAMA_URL, timeout=1.5)
        if ol.get("online") and ol.get("models"):
            _http_post_json(
                f"{OLLAMA_URL}/api/generate",
                {"model": ol["models"][0], "prompt": "ok", "stream": False, "keep_alive": "30m", "options": {"num_predict": 1}},
                timeout=20.0,
            )

    def _prewarm_tts() -> None:
        try:
            synthesize_tts_audio("Sim Criador, estou ouvindo.", voice=DEFAULT_VOICE)
        except Exception:
            pass

    threading.Thread(target=_ping_ollama, daemon=True).start()
    threading.Thread(target=_prewarm_tts, daemon=True).start()


class _ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = (os.name != "nt")

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def run_server(port: int = DEFAULT_PORT) -> None:
    """Start loopback-only ThreadingHTTPServer for the Private Founder Jarvis v3 Cockpit."""
    _warmup_background_services()
    srv = _ExclusiveThreadingHTTPServer((BIND_HOST, port), JarvisHTTPHandler)
    print(f"[Conway Jarvis v3] Private Founder Brain & Hologram on http://{BIND_HOST}:{port} (read-only)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    run_server()
