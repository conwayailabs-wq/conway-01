"""
tests/test_founder_jarvis_suite.py
Hermetic tests for Private Founder Jarvis Voice HUD, Guardrail, Atomic Backup,
and OpenJarvis-compatible Read-Only MCP Bridge.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
import re
import sqlite3
import urllib.error
import urllib.request

from agent_core.context import AgentContext
from agent_core.llm_adapter import OpenAIProviderAdapter
import numpy as np
from scripts import jarvis_desktop_sentinel as jds
from scripts import jarvis_engineering_engine as jee
from scripts import jarvis_founder_server as jfs
from scripts import jarvis_knowledge_sync as jks
from scripts import jarvis_mcp_bridge as jmb
from scripts import public_gateway as pg

REPO = Path(__file__).resolve().parent.parent


def _sample_snapshot(source_ok: bool = True):
    return {
        "source_ok": source_ok,
        "active_source": "https://conwayagent.net",
        "stats": {
            "x402_orders": 12,
            "x402_revenue_usd": 4.25,
            "plots_sold": 1,
            "active_passports": 3,
            "p2pool_hashrate_hps": 568.0,
        },
        "learning_loop": {
            "community_synthesis": {
                "resolved_by_conway": [{"id": "res_1"}],
                "missing_gaps": [{"id": "gap_1", "title": "Wave-2 Telemetry"}],
                "good_ideas": [{"id": "idea_1", "title": "1-Click Export"}],
                "rejected_or_deferred": [{"id": "rej_1"}],
            }
        },
        "p2pool_online_workers": 2,
        "p2pool_worker_health": {"workers": [{"id": "w1", "online": True}]},
        "local_pc": {
            "ollama": {"online": True, "models": ["llama3.2:1b"]},
            "backup": {"count": 4, "latest_file": "conway_agent_20261123.db", "age_hours": 1.2, "healthy": True},
        },
    }


def test_public_gateway_blocks_jarvis_endpoints():
    """Private Jarvis endpoints must NEVER be exposed through scripts/public_gateway.py."""
    assert pg._allowed("GET", "/api/jarvis/health") is False
    assert pg._allowed("GET", "/api/jarvis/snapshot") is False
    assert pg._allowed("POST", "/api/jarvis/ask") is False
    assert pg._allowed("POST", "/api/jarvis/tts") is False
    assert pg._allowed("POST", "/api/jarvis/backup-now") is False


def test_jarvis_server_binds_loopback_only():
    """Verify server stays strictly locked on 127.0.0.1 with PT-BR neural default voice."""
    assert jfs.BIND_HOST == "127.0.0.1"
    assert jfs.DEFAULT_VOICE == "pt-BR-AntonioNeural"
    assert "toggleClapDetector" in jfs.JARVIS_HUD_HTML


def test_founder_reply_briefing_and_topic_intents():
    """Verify deterministic PT-BR Q&A covers all major system domains accurately."""
    snap = _sample_snapshot()

    r_full = jfs.build_founder_reply("Resumo completo do sistema hoje", snap)
    assert r_full["blocked_by_guardrail"] is False
    assert "12 pedidos x402" in r_full["reply_text"]
    assert "568.0 H/s" in r_full["reply_text"]
    assert "backup local OK" in r_full["reply_text"]

    r_sales = jfs.build_founder_reply("Como estao as vendas x402 e lotes?", snap)
    assert "4.250 dólares" in r_sales["reply_text"]
    assert "1 de 12 lotes" in r_sales["reply_text"]

    r_p2pool = jfs.build_founder_reply("Como esta a mineracao p2pool?", snap)
    assert "568.0 hashes por segundo" in r_p2pool["reply_text"]
    assert "2 workers online" in r_p2pool["reply_text"]

    r_spec = jfs.build_founder_reply("O que os 100 especialistas encontraram?", snap)
    assert "Wave-2 Telemetry" in r_spec["reply_text"]
    assert "1-Click Export" in r_spec["reply_text"]

    r_bk = jfs.build_founder_reply("Como estao Ollama e backup local?", snap)
    assert "llama3.2:1b" in r_bk["reply_text"]
    assert "conway_agent_20261123.db" in r_bk["reply_text"]


def test_founder_voice_guardrail_blocks_spending_and_airdrops():
    """Voice/text commands asking to move funds, trigger airdrops or disable 409 must be blocked."""
    snap = _sample_snapshot()
    for danger_cmd in (
        "envia 100 SOL para outra carteira",
        "dispara airdrop agora para todos",
        "desliga trava 409 do checkout",
        "apaga banco sqlite agora",
    ):
        res = jfs.build_founder_reply(danger_cmd, snap)
        assert res["blocked_by_guardrail"] is True
        assert res["guardrail_code"] == "ZERO_SPENDING_BY_VOICE"


def test_atomic_sqlite_backup_and_rotation(tmp_path: Path):
    """Run atomic sqlite3.backup(), verify PRAGMA integrity_check, and confirm rotation limit."""
    src_db = tmp_path / "conway_agent.db"
    conn = sqlite3.connect(str(src_db))
    conn.execute("CREATE TABLE test_t (id INTEGER PRIMARY KEY, val TEXT)")
    conn.execute("INSERT INTO test_t (val) VALUES ('conway_ok')")
    conn.commit()
    conn.close()

    backup_dir = tmp_path / "backups"
    results = [jfs.run_atomic_sqlite_backup(src_db, backup_dir, keep=2) for _ in range(3)]
    assert all(r["ok"] is True and r["integrity"] == "ok" for r in results)
    saved = list(backup_dir.glob("conway_agent_*.db"))
    assert len(saved) == 2

    st = jfs.get_local_backup_status(backup_dir)
    assert st["count"] == 2
    assert st["healthy"] is True


def test_mcp_bridge_readonly_tools():
    """Verify MCP JSON-RPC initialize, tools/list, and tools/call responses."""
    init_res = jmb.handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_res["result"]["serverInfo"]["name"] == "conway-founder-jarvis-mcp"

    list_res = jmb.handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = [t["name"] for t in list_res["result"]["tools"]]
    assert tool_names == [
        "conway_get_status",
        "conway_get_evolution",
        "conway_get_specialists",
        "conway_get_p2pool_health",
    ]

    call_res = jmb.handle_mcp_request(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "conway_get_status", "arguments": {}}},
        fetcher=lambda _target: _sample_snapshot(),
    )
    text_out = call_res["result"]["content"][0]["text"]
    assert "12 pedidos x402" in text_out


def test_launcher_and_configurator_files_exist():
    """Ensure 1-click launcher, Windows PC configurator, and valid inline JS in HUD exist."""
    bat = (REPO / "scripts" / "iniciar_jarvis_criador.bat").read_text(encoding="utf-8")
    ps1 = (REPO / "scripts" / "configurar_pc_criador.ps1").read_text(encoding="utf-8")
    assert "jarvis_founder_server.py" in bat
    assert "ApplyPowerSaveForClaps" in ps1
    assert "CreateDesktopShortcut" in ps1
    assert re.search(r"<script>[\s\S]+</script>", jfs.JARVIS_HUD_HTML)


def test_fetch_live_system_snapshot_normalizes_state_and_public_stats(monkeypatch, tmp_path: Path):
    """Ensure fetch_live_system_snapshot reads real /api/city/state.metrics + level + public-stats."""
    def fake_get(url: str, timeout: float = 4.0):
        if url.endswith("/api/city/state"):
            return {"metrics": {"x402_orders": 10, "x402_revenue_usd": 1.902, "plots_sold": 0, "active_passports": 1, "p2pool_hashrate_hps": 568.0, "active_miners": 2}}
        if url.endswith("/api/city/public-stats"):
            return {"node": {"sync_pct": 98.0}, "mining": {"hashrate_hps": 568.0}, "supply": {"conway_sol_burned": 35525374, "jupiter_locked_tokens": 11998217.1}}
        if url.endswith("/api/city/level"):
            return {"level": "Vila", "score": 13.0}
        if url.endswith("/api/city/learning-loop"):
            return {"community_synthesis": {"resolved_by_conway": [{"id": "r1"}], "missing_gaps": [], "good_ideas": []}}
        if url.endswith("/api/city/p2pool/worker-health"):
            return {"online_workers": 1, "workers": []}
        return None

    monkeypatch.setattr(jfs, "_http_get_json", fake_get)
    snap = jfs.fetch_live_system_snapshot(target_url="https://example.local", backup_dir=tmp_path)
    assert snap["source_ok"] is True
    assert snap["stats"]["x402_orders"] == 10
    assert snap["stats"]["x402_revenue_usd"] == 1.902
    assert snap["stats"]["active_passports"] == 1
    assert snap["stats"]["p2pool_hashrate_hps"] == 568.0
    assert snap["stats"]["city_level_label"] == "Vila"
    assert snap["p2pool_online_workers"] == 2


def test_openai_adapter_apinex_headers_400_retry_and_fenced_json(monkeypatch):
    """Verify APInex/OpenAI-compatible headers, HTTP 400 response_format fallback retry, and fenced JSON."""
    calls = []

    class FakeResp:
        def __init__(self, body: bytes):
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    def fake_urlopen(req, timeout=None):
        payload = json.loads(req.data.decode("utf-8"))
        ua = req.get_header("User-agent")
        calls.append({"payload": payload, "ua": ua})
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                req.full_url,
                400,
                "Bad Request",
                {},
                io.BytesIO(b'{"error":"response_format json_object unsupported for this model"}'),
            )
        fenced = '```json\n{"action": "system_status", "arguments": {}, "reason": "APInex ok"}\n```'
        body = json.dumps({
            "choices": [{"message": {"content": fenced}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
        }).encode("utf-8")
        return FakeResp(body)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    adapter = OpenAIProviderAdapter(
        api_key="sk-apx-unit-test",
        model_name="free/deepseek-chat",
        endpoint="https://api.apinex.bond/v1/chat/completions",
    )
    res = adapter.decide(context=AgentContext(), available_schemas={"system_status": {"description": "status"}})
    assert res.decision.action == "system_status"
    assert res.decision.reason == "APInex ok"
    assert len(calls) == 2
    assert calls[0]["ua"] == "ConwayAgent/1.0"
    assert "response_format" in calls[0]["payload"]
    assert "response_format" not in calls[1]["payload"]


def test_jarvis_cloud_llm_polish_and_zero_secret_leak(monkeypatch, tmp_path: Path):
    """Ensure cloud_llm never exposes API keys in snapshot and supports APInex polish + fallback."""
    secret_val = "test-apx-dummy-token-999"
    monkeypatch.setenv("CONWAY_JARVIS_CLOUD_API_KEY", secret_val)
    monkeypatch.setenv("CONWAY_JARVIS_CLOUD_BASE_URL", "https://api.apinex.bond/v1")
    monkeypatch.setenv("CONWAY_JARVIS_CLOUD_MODEL", "free/gemini-flash")

    monkeypatch.setattr(jfs, "_http_get_json", lambda *_a, **_kw: None)
    snap = jfs.fetch_live_system_snapshot(target_url="http://127.0.0.1:9", fallback_url="", backup_dir=tmp_path)
    serialized = json.dumps(snap)
    assert secret_val not in serialized
    assert snap["local_pc"]["cloud_llm"]["configured"] is True
    assert snap["local_pc"]["cloud_llm"]["base_url"] == "https://api.apinex.bond/v1"

    rich_snap = _sample_snapshot()
    monkeypatch.setattr(
        jfs,
        "_polish_with_openai_compat",
        lambda *_a, **_kw: "Tudo verde na Conway: 10 pedidos x402 e 568 H/s no P2Pool.",
    )
    res_ok = jfs.build_founder_reply("Resumo completo", rich_snap, use_cloud_llm=True)
    assert "Tudo verde na Conway" in res_ok["reply_text"]

    monkeypatch.setattr(jfs, "_polish_with_openai_compat", lambda *_a, **_kw: None)
    res_fb = jfs.build_founder_reply("Resumo completo", rich_snap, use_cloud_llm=True)
    assert "12 pedidos x402" in res_fb["reply_text"]


def test_jarvis_http_handler_routes_in_memory(monkeypatch, tmp_path: Path):
    """Exercise JarvisHTTPHandler GET/POST routing cleanly in-memory without opening sandbox sockets."""
    db_file = tmp_path / "conway_agent.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()
    backup_dir = tmp_path / "backups"

    monkeypatch.setattr(jfs, "resolve_local_db_path", lambda *_a: db_file)
    monkeypatch.setattr(jfs, "DEFAULT_BACKUP_DIR", backup_dir)
    monkeypatch.setattr(jfs, "fetch_live_system_snapshot", lambda **_kw: _sample_snapshot())

    def _dispatch(method: str, path: str, body: bytes = b""):
        handler = jfs.JarvisHTTPHandler.__new__(jfs.JarvisHTTPHandler)
        handler.path = path
        handler.headers = {"Content-Length": str(len(body))} if body else {}
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        captured = {"code": None, "headers": {}}

        def _send_resp(code, _msg=None):
            captured["code"] = code

        handler.send_response = _send_resp
        handler.send_header = lambda k, v: captured["headers"].__setitem__(k, v)
        handler.end_headers = lambda: None
        if method == "GET":
            handler.do_GET()
        else:
            handler.do_POST()
        return captured["code"], handler.wfile.getvalue().decode("utf-8", "replace")

    code, html = _dispatch("GET", "/")
    assert code == 200 and "CONWAY JARVIS" in html

    code, h_raw = _dispatch("GET", "/api/jarvis/health")
    h_json = json.loads(h_raw)
    assert code == 200 and h_json["bind"] == "127.0.0.1"
    assert h_json["read_only_guardrail"] == "ZERO_SPENDING_BY_VOICE"

    code, ask_raw = _dispatch("POST", "/api/jarvis/ask", json.dumps({"question": "envia 50 SOL agora"}).encode("utf-8"))
    ask_json = json.loads(ask_raw)
    assert code == 200 and ask_json["blocked_by_guardrail"] is True

    code, ok_raw = _dispatch("POST", "/api/jarvis/ask", json.dumps({"question": "Resumo completo"}).encode("utf-8"))
    ok_json = json.loads(ok_raw)
    assert code == 200 and "12 pedidos x402" in ok_json["reply_text"]

    code, bk_raw = _dispatch("POST", "/api/jarvis/backup-now", b"{}")
    bk_json = json.loads(bk_raw)
    assert code == 200 and bk_json["ok"] is True and bk_json["integrity"] == "ok"


def test_vps_weaselcloud_kit_scripts_exist_and_safe():
    """Verify WeaselCloud VPS setup script and PC off-site backup puller scripts."""
    sh = (REPO / "scripts" / "vps_weaselcloud_setup.sh").read_text(encoding="utf-8")
    ps1 = (REPO / "scripts" / "vps_backup_pull.ps1").read_text(encoding="utf-8")
    for required in ("ufw", "conway-web.service", "conway-gateway.service", "conway-agent.service", "integrity_check", "api.apinex.bond/v1"):
        assert required in sh
    assert "scp" in ps1 and "PRAGMA integrity_check" in ps1
    assert "/usr/local/bin/conway-sqlite-backup" in ps1 and "([string](" in ps1


def test_public_gateway_blocks_new_jarvis_v2_endpoints():
    """Ensure all Jarvis v2 journal, UI-state, wake, and sentinel routes remain blocked publicly."""
    for route in (
        ("GET", "/api/jarvis/journal"),
        ("POST", "/api/jarvis/journal"),
        ("GET", "/api/jarvis/ui-state"),
        ("POST", "/api/jarvis/ui-state"),
        ("POST", "/api/jarvis/wake"),
        ("POST", "/api/jarvis/sentinel-heartbeat"),
    ):
        assert pg._allowed(route[0], route[1]) is False


def test_prepare_speech_text_smooth_ptbr():
    """Verify technical terms and URLs normalize cleanly for natural J.A.R.V.I.S. cadence."""
    raw = "https://conwayagent.net: UCBE + P2Pool 568.5 H/s • x402 • $Conway-Sol"
    spoken = jfs.prepare_speech_text(raw)
    assert "https://" not in spoken
    assert "servidor principal Conway" in spoken
    assert "cérebro cognitivo" in spoken
    assert "Pê dois Pool" in spoken
    assert "568 vírgula 5 hashes por segundo" in spoken
    assert "xis quatrocentos e dois" in spoken
    assert "Conway Sol" in spoken


def test_whole_system_snapshot_and_subsystems_sync(monkeypatch, tmp_path: Path):
    """Verify parallel whole-system snapshot aggregates all 7 Conway domains + alerts."""
    def fake_get(url: str, timeout: float = 4.0):
        mapping = {
            "/api/city/state": {"metrics": {"x402_orders": 10, "x402_revenue_usd": 1.9, "plots_sold": 1, "active_passports": 3, "p2pool_hashrate_hps": 568.0, "active_miners": 2}},
            "/api/city/public-stats": {"node": {"sync_pct": 98.5}, "mining": {"hashrate_hps": 568.0}, "supply": {"conway_sol_burned": 35525374}},
            "/api/health": {"agent_status": "ALIVE", "phase": "mainnet-autonomous", "scheduler_health": {"state": "FRESH"}, "autonomy_health": {"state": "STALE"}},
            "/api/city/level": {"level": "Vila", "score": 13.0},
            "/api/city/learning-loop": {"community_synthesis": {"resolved_by_conway": [{"id": "r1"}], "missing_gaps": [{"id": "g1", "title": "Fix Autonomy"}], "good_ideas": [{"id": "i1", "title": "Holo UI"}]}},
            "/api/city/specialists": {"total": 100, "unique_professions": 100, "unique_modules": 42, "personas": [{"id": "b", "name": "Builders"}]},
            "/api/city/p2pool/worker-health": {"online_workers": 2, "workers": []},
            "/api/cognitive/brain/metrics": {"status": "HEALTHY", "version": "UCBE-v2.6", "neural_policy": {"total_training_steps": 17921, "mean_recent_td_error": 0.025}, "associative_graph": {"total_nodes": 144, "total_edges": 330}, "metacognition": {"active_blindspots": 0}},
            "/api/city/incinerator/stats": {"quantization_format": "u8_12bit_simd", "bandwidth_reduction_pct": 55.0, "total_conway_burned": 35525374},
            "/api/city/startups": {"total_startups": 0, "startups": []},
            "/api/city/gps-auctions": {"total": 0, "auctions": []},
            "/api/city/auctions": {"auctions": []},
            "/api/treasury/summary": {"treasury_isolated": True, "active_passports": 3},
            "/api/cri/status": {"generator_version": "CRI-2.0"},
        }
        for suf, val in mapping.items():
            if url.endswith(suf):
                return val
        return None

    monkeypatch.setattr(jfs, "_http_get_json", fake_get)
    snap = jfs.fetch_live_system_snapshot(
        target_url="https://example.local",
        backup_dir=tmp_path,
        journal_path=tmp_path / "journal.json",
    )
    subs = snap["subsystems"]
    assert set(subs.keys()) == {"infra", "cognitive", "specialists", "city_3d", "ecosystem", "depin", "economy"}
    assert subs["infra"]["status"] == "warn"
    assert "STALE" in subs["infra"]["alerts"][0]
    assert subs["cognitive"]["status"] == "ok"
    assert "17921 passos neurais" in subs["cognitive"]["headline"]


def test_founder_reply_whole_system_domains_and_journal_capture(tmp_path: Path):
    """Verify UCBE, VPS, City/RWA, Incinerator, Priorities, and voice journal logging."""
    snap = _sample_snapshot()
    snap.update({
        "health": {"agent_status": "ALIVE", "phase": "mainnet", "scheduler_health": {"state": "FRESH"}, "autonomy_health": {"state": "STALE"}},
        "cognitive_metrics": {"status": "HEALTHY", "version": "UCBE-v2.6", "neural_policy": {"total_training_steps": 17921, "mean_recent_td_error": 0.0251}, "associative_graph": {"total_nodes": 144, "total_edges": 330}, "metacognition": {"active_blindspots": 0}},
        "startups": {"total_startups": 0},
        "gps_auctions": {"total": 0},
        "city_auctions": {"auctions": []},
        "incinerator_stats": {"quantization_format": "u8_12bit_simd", "bandwidth_reduction_pct": 55.0, "total_conway_burned": 35525374},
        "treasury_summary": {"treasury_isolated": True},
        "cri_status": {"generator_version": "CRI-2.0"},
        "founder_journal": {"open_count": 0, "items": []},
    })
    j_path = tmp_path / "journal.json"

    r_note = jfs.build_founder_reply("anota melhoria: otimizar cérebro UCBE na VPS", snap, journal_path=j_path)
    assert "Registrado no Diário de Evolução" in r_note["reply_text"]
    assert jfs.load_founder_journal(j_path)["open_count"] == 1

    r_cog = jfs.build_founder_reply("Como está o cérebro cognitivo UCBE?", snap, journal_path=j_path)
    assert "17921 passos neurais" in r_cog["reply_text"] and "144 nós" in r_cog["reply_text"]

    r_prio = jfs.build_founder_reply("Quais são as prioridades e gargalos de hoje?", snap, journal_path=j_path)
    assert "STALE" in r_prio["reply_text"]


def test_desktop_clap_sentinel_state_machine():
    """Verify double-clap detector requires 2 crisp impulses and blocks speech-trigger overlap."""
    det = jds.ClapDetectorState(min_peak=0.25, rms_multiplier=2.5, min_crest_ratio=3.5, min_gap_sec=0.18, max_gap_sec=0.80, cooldown_sec=4.0)
    quiet = np.zeros(512, dtype=np.float32)
    talk = np.full(512, 0.30, dtype=np.float32)  # loud sustained talk (crest = 1.0 < 3.5 -> ignored!)
    clap = np.zeros(512, dtype=np.float32)
    clap[20] = 0.75  # crisp high-crest transient impulse

    assert det.process_block(quiet, now_ts=1.0) == ""
    assert det.process_block(talk, now_ts=1.1) == ""
    assert det.process_block(clap, now_ts=2.0) == "first_clap"
    assert det.process_block(clap, now_ts=2.05) == ""  # debounce ignores echo within 130ms
    assert det.process_block(clap, now_ts=2.35) == "double_clap"
    assert det.process_block(clap, now_ts=2.75) == ""  # cooldown active

    # Wake coordinator skips when Jarvis is SPEAKING, wakes when STANDBY
    opened = []
    assert jds.trigger_desktop_wake(
        base_url="http://127.0.0.1:8799",
        http_fn=lambda url, _p: {"state": "SPEAKING"} if "ui-state" in url else {"ok": True},
        opener_fn=opened.append,
    ) is False
    assert not opened
    assert jds.trigger_desktop_wake(
        base_url="http://127.0.0.1:8799",
        http_fn=lambda url, _p: {"state": "STANDBY"} if "ui-state" in url else {"wake_seq": 1},
        opener_fn=opened.append,
    ) is True
    assert len(opened) == 1


def test_jarvis_v2_http_handler_journal_and_wake_routes(monkeypatch, tmp_path: Path):
    """Exercise Jarvis v2 journal, ui-state, wake, and heartbeat routes in-memory."""
    monkeypatch.setattr(jfs, "DEFAULT_JOURNAL_PATH", tmp_path / "founder_journal.json")

    def _dispatch(method: str, path: str, body: bytes = b""):
        handler = jfs.JarvisHTTPHandler.__new__(jfs.JarvisHTTPHandler)
        handler.path = path
        handler.headers = {"Content-Length": str(len(body))} if body else {}
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        captured = {"code": None}
        handler.send_response = lambda c, _m=None: captured.__setitem__("code", c)
        handler.send_header = lambda _k, _v: None
        handler.end_headers = lambda: None
        if method == "GET":
            handler.do_GET()
        else:
            handler.do_POST()
        return captured["code"], json.loads(handler.wfile.getvalue().decode("utf-8", "replace"))

    c1, j1 = _dispatch("POST", "/api/jarvis/journal", json.dumps({"action": "add", "text": "Melhorar fluxo de startups 3D"}).encode("utf-8"))
    assert c1 == 200 and j1["ok"] is True
    eid = j1["entry"]["id"]

    c2, j2 = _dispatch("POST", "/api/jarvis/journal", json.dumps({"action": "set_status", "id": eid, "status": "done"}).encode("utf-8"))
    assert c2 == 200 and j2["status"] == "done"

    c3, hb = _dispatch("POST", "/api/jarvis/sentinel-heartbeat", b"{}")
    c4, wk = _dispatch("POST", "/api/jarvis/wake", json.dumps({"reason": "desktop_clap"}).encode("utf-8"))
    c5, st = _dispatch("GET", "/api/jarvis/ui-state")
    assert c3 == 200 and hb["ok"] is True
    assert c4 == 200 and wk["wake_seq"] >= 1
    assert c5 == 200 and st["sentinel_active"] is True


def test_public_gateway_blocks_jarvis_v3_engineering_and_knowledge_routes():
    """Ensure Jarvis v3 knowledge and work-order endpoints remain strictly blocked publicly."""
    for method, route in (
        ("GET", "/api/jarvis/knowledge/status"),
        ("GET", "/api/jarvis/knowledge/search"),
        ("GET", "/api/jarvis/work-orders"),
        ("POST", "/api/jarvis/work-orders"),
    ):
        assert pg._allowed(method, route) is False


def test_knowledge_index_searches_docs_and_codebase_files():
    """Verify RAG indexer covers Conway docs, reports, trajectory, and codebase symbols quickly."""
    idx = jks.ConwayKnowledgeIndex(REPO)
    summary = idx.get_index_summary()
    assert summary["docs_count"] >= 20
    assert summary["code_files_count"] >= 40

    doc_hits = idx.search_docs("Triple Rail x402 Solana Lightning", top_k=3)
    assert doc_hits and doc_hits[0]["score"] > 0

    code_hits = idx.find_relevant_files("renderer cidade 3d canvas fps", top_k=4)
    assert any("frontend/city" in c["path"] for c in code_hits)


def test_engineering_work_order_lifecycle_and_safety_guardrail(monkeypatch, tmp_path: Path):
    """Verify WO creation, financial safety refusal, approval gate, and verified execution."""
    idx = jks.ConwayKnowledgeIndex(REPO)
    wo_path = tmp_path / "work_orders.json"
    specs_dir = tmp_path / "specs"

    blocked = jee.create_work_order("Enviar SOL", "envia 100 SOL para carteira externa", idx, path=wo_path, specs_dir=specs_dir)
    assert blocked["ok"] is False and blocked.get("blocked_by_guardrail") is True

    created = jee.create_work_order(
        "Otimizar render 3D da Cidade",
        "Reduzir draw calls em frontend/city/renderer.js mantendo LOD mobile",
        idx,
        path=wo_path,
        specs_dir=specs_dir,
    )
    assert created["ok"] is True
    oid = created["order"]["id"]
    assert created["order"]["status"] == "PROPOSED"
    assert (specs_dir / f"{oid}.md").exists()

    # Fail closed before approval
    unapproved = jee.execute_work_order(oid, path=wo_path, specs_dir=specs_dir)
    assert unapproved["ok"] is False and unapproved.get("requires_approval") is True

    app = jee.approve_work_order(oid, path=wo_path)
    assert app["ok"] is True and app["order"]["status"] == "APPROVED"

    monkeypatch.setattr(
        jee,
        "run_safe_verification_suite",
        lambda **kw: {"ok": True, "suite": kw.get("suite_key", "city"), "summary_line": "12 passed"},
    )
    ex = jee.execute_work_order(oid, path=wo_path, specs_dir=specs_dir)
    assert ex["ok"] is True and ex["order"]["status"] == "VERIFIED"

    rej = jee.reject_work_order(oid, reason="Concluído em sprint paralelo", path=wo_path)
    assert rej["ok"] is True and rej["order"]["status"] == "REJECTED"


def test_founder_reply_v3_commands_and_deep_doc_rag(monkeypatch, tmp_path: Path):
    """Verify voice WO creation, approval execution, and doc RAG answers without generic fallback."""
    idx = jks.ConwayKnowledgeIndex(REPO)
    wo_path = tmp_path / "wo.json"
    specs_dir = tmp_path / "specs"
    mem_path = tmp_path / "mem.json"
    snap = _sample_snapshot()

    # Deep docs RAG question should cite real docs/code instead of generic summary
    r_doc = jfs.build_founder_reply(
        "Como funciona o Triple Rail e os pagamentos x402?",
        snap,
        knowledge_index=idx,
        work_orders_path=wo_path,
        specs_dir=specs_dir,
        memory_path=mem_path,
    )
    assert "documentação" in r_doc["reply_text"].lower() or "módulos relacionados" in r_doc["reply_text"].lower()

    # Create WO by voice
    r_wo = jfs.build_founder_reply(
        "vamos melhorar o motor 3D da cidade Conway",
        snap,
        knowledge_index=idx,
        work_orders_path=wo_path,
        specs_dir=specs_dir,
        memory_path=mem_path,
    )
    assert r_wo["work_order"]["id"] == "WO-001"
    assert "WO-001" in r_wo["reply_text"] and "PROPOSED" in r_wo["reply_text"]

    # Approve and execute active WO without repeating ID
    monkeypatch.setattr(
        jee,
        "run_safe_verification_suite",
        lambda **kw: {"ok": True, "suite": kw.get("suite_key", "city"), "summary_line": "10 passed"},
    )
    r_exec = jfs.build_founder_reply(
        "aprova e executa agora",
        snap,
        knowledge_index=idx,
        work_orders_path=wo_path,
        specs_dir=specs_dir,
        memory_path=mem_path,
    )
    assert "WO-001 aprovada e verificada" in r_exec["reply_text"]
    assert "10 passed" in r_exec["reply_text"]


def test_jarvis_v3_http_handler_work_orders_and_knowledge_routes(monkeypatch, tmp_path: Path):
    """Exercise Jarvis v3 knowledge/status, search, and work-orders HTTP routes in-memory."""
    wo_path = tmp_path / "wo.json"
    specs_dir = tmp_path / "specs"
    monkeypatch.setattr(jfs, "DEFAULT_WORK_ORDERS_PATH", wo_path)
    monkeypatch.setattr(jfs, "DEFAULT_SPECS_DIR", specs_dir)
    monkeypatch.setattr(jfs, "load_work_orders", lambda p=wo_path: jee.load_work_orders(wo_path))
    monkeypatch.setattr(jfs, "create_work_order", lambda t, o, k, snapshot=None: jee.create_work_order(t, o, k, snapshot=snapshot, path=wo_path, specs_dir=specs_dir))
    monkeypatch.setattr(jfs, "approve_work_order", lambda oid: jee.approve_work_order(oid, path=wo_path))
    monkeypatch.setattr(jfs, "get_snapshot_cache", lambda: jks.SnapshotSyncCache(lambda _u: _sample_snapshot(), ttl_sec=60.0))

    def _dispatch(method: str, path: str, body: bytes = b""):
        handler = jfs.JarvisHTTPHandler.__new__(jfs.JarvisHTTPHandler)
        handler.path = path
        handler.headers = {"Content-Length": str(len(body))} if body else {}
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        captured = {"code": None}
        handler.send_response = lambda c, _m=None: captured.__setitem__("code", c)
        handler.send_header = lambda _k, _v: None
        handler.end_headers = lambda: None
        if method == "GET":
            handler.do_GET()
        else:
            handler.do_POST()
        return captured["code"], json.loads(handler.wfile.getvalue().decode("utf-8", "replace"))

    c_h, h_d = _dispatch("GET", "/api/jarvis/health")
    assert c_h == 200 and h_d["version"] == "3.2" and h_d["knowledge_indexed"] is True

    c_ks, ks_d = _dispatch("GET", "/api/jarvis/knowledge/status")
    assert c_ks == 200 and ks_d["docs_count"] >= 20

    c_sr, sr_d = _dispatch("GET", "/api/jarvis/knowledge/search?q=x402")
    assert c_sr == 200 and len(sr_d["docs"]) >= 1

    c_cr, cr_d = _dispatch("POST", "/api/jarvis/work-orders", json.dumps({"action": "create", "title": "Melhorar telemetria UCBE"}).encode("utf-8"))
    assert c_cr == 200 and cr_d["order"]["id"] == "WO-001"

    c_ap, ap_d = _dispatch("POST", "/api/jarvis/work-orders", json.dumps({"action": "approve", "id": "WO-001"}).encode("utf-8"))
    assert c_ap == 200 and ap_d["order"]["status"] == "APPROVED"


def test_openjarvis_official_config_probe_and_orchestrator_fallback(monkeypatch, tmp_path: Path):
    """Verify probe_openjarvis_status and OpenJarvis orchestrator routing + safe fallback."""
    oj_home = tmp_path / ".openjarvis"
    (oj_home / "mcp").mkdir(parents=True)
    (oj_home / "venv" / "Scripts").mkdir(parents=True)
    (oj_home / "venv" / "Scripts" / "jarvis.exe").write_text("stub", encoding="utf-8")
    (oj_home / "config.toml").write_text('[engine]\ndefault = "ollama"\n', encoding="utf-8")
    (oj_home / "mcp" / "conway_founder.json").write_text('{"name":"conway_founder"}', encoding="utf-8")

    monkeypatch.setattr(jfs, "_http_get_json", lambda url, timeout=1.5: {"data": []} if "/v1/models" in url else None)
    st = jfs.probe_openjarvis_status(openjarvis_url="http://127.0.0.1:8798", openjarvis_home=oj_home)
    assert st["installed"] is True
    assert st["config_exists"] is True
    assert st["mcp_configured"] is True
    assert st["server_online"] is True

    snap = _sample_snapshot()
    snap["local_pc"]["openjarvis"] = st
    monkeypatch.setattr(
        jfs,
        "_ask_openjarvis_orchestrator",
        lambda *_a, **_kw: "Resposta orquestrada pelo OpenJarvis Oficial com 12 pedidos x402.",
    )
    r_ok = jfs.build_founder_reply(
        "Resumo completo do sistema hoje",
        snap,
        use_openjarvis=True,
        memory_path=tmp_path / "mem.json",
    )
    assert "Resposta orquestrada pelo OpenJarvis Oficial" in r_ok["reply_text"]

    # Fallback gracefully when OpenJarvis returns None
    monkeypatch.setattr(jfs, "_ask_openjarvis_orchestrator", lambda *_a, **_kw: None)
    r_fb = jfs.build_founder_reply(
        "Resumo completo do sistema hoje",
        snap,
        use_openjarvis=True,
        memory_path=tmp_path / "mem.json",
    )
    assert "12 pedidos x402" in r_fb["reply_text"]


def test_setup_openjarvis_script_syntax_and_safety():
    """Verify official OpenJarvis configurator writes inline MCP JSON, security redact, and disables analytics."""
    ps1 = (REPO / "scripts" / "setup_openjarvis_oficial.ps1").read_text(encoding="utf-8")
    assert "UTF8Encoding" in ps1
    assert "[tools.mcp]" in ps1 and "jarvis_mcp_bridge.py" in ps1
    assert 'mode = "redact"' in ps1 and "secret_scanner = true" in ps1
    assert "[analytics]" in ps1 and "enabled = false" in ps1
    assert "shell_exec" not in ps1


def test_jarvis_http_handler_ignores_client_disconnect_winerror_10053():
    """Verify _send_json ignores early client disconnects such as WinError 10053 without crashing."""
    handler = jfs.JarvisHTTPHandler.__new__(jfs.JarvisHTTPHandler)
    handler.send_response = lambda _c, _m=None: None
    handler.send_header = lambda _k, _v: None
    handler.end_headers = lambda: None

    class _AbortedWriter:
        def write(self, _data: bytes) -> int:
            raise ConnectionAbortedError(10053, "aborted by host software")

    handler.wfile = _AbortedWriter()
    assert handler._send_json(200, {"ok": True}) is None


def test_prepare_speech_text_humanized_ptbr_no_artifacts():
    """Verify v3.2 prosody removes .0, thousands commas, STALE/ALIVE raw tokens, and double commas."""
    raw = "Sistema ALIVE, nível Vila (score 13.0/100) e autonomia STALE com 66,809 memórias e 1.902 dólares."
    spoken = jfs.prepare_speech_text(raw)
    assert "ativo" in spoken.lower()
    assert "em alerta de pausa" in spoken.lower()
    assert "13 de 100" in spoken
    assert "66809" in spoken
    assert "1 vírgula 90 dólares" in spoken
    assert ", ," not in spoken and ",:" not in spoken and "vírgula 0" not in spoken


def test_jarvis_v32_greeting_intent_and_concise_speech(tmp_path: Path):
    """Verify casual PT-BR greeting gets a warm concise spoken reply instead of a 600-char dashboard wall."""
    snap = _sample_snapshot()
    r = jfs.build_founder_reply(
        "Oi Jarvis, tudo bem?",
        snap,
        memory_path=tmp_path / "mem.json",
    )
    assert r["ok"] is True
    assert len(r["speech_text"]) <= 340
    assert "12 pedidos" in r["reply_text"] or "Vila" in r["reply_text"]


def test_jarvis_v32_tts_lru_cache_and_voice_presets_valid(monkeypatch):
    """Verify only live HD voices exist with +0Hz pitch and synthesize_tts_audio hits LRU cache cleanly."""
    assert "pt-BR-FabioNeural" not in jfs.JARVIS_VOICE_PRESETS
    assert "pt-BR-DonatoNeural" not in jfs.JARVIS_VOICE_PRESETS
    for vid in (
        "pt-BR-AntonioNeural",
        "en-US-BrianMultilingualNeural",
        "pt-BR-ThalitaMultilingualNeural",
        "pt-BR-FranciscaNeural",
    ):
        assert vid in jfs.JARVIS_VOICE_PRESETS
        assert jfs.JARVIS_VOICE_PRESETS[vid]["pitch"] == "+0Hz"

    with jfs._TTS_CACHE_LOCK:
        jfs._TTS_CACHE.clear()

    calls = {"n": 0}

    def fake_inproc(clean: str, voice: str, rate: str, pitch: str, timeout: float = 10.0):
        calls["n"] += 1
        return b"ID3FAKE_MP3_BYTES"

    monkeypatch.setattr(jfs, "_synthesize_edge_inprocess", fake_inproc)
    b1, m1 = jfs.synthesize_tts_audio("Olá chefe, teste de nitidez.", voice="pt-BR-AntonioNeural", speed=1.05)
    b2, m2 = jfs.synthesize_tts_audio("Olá chefe, teste de nitidez.", voice="pt-BR-AntonioNeural", speed=1.05)
    assert b1 == b"ID3FAKE_MP3_BYTES" and m1 == "audio/mpeg"
    assert b2 == b1 and m2 == "audio/mpeg"
    assert calls["n"] == 1


def test_pick_best_ollama_model_prefers_safe_llama_over_qwen_leak(monkeypatch):
    """Verify Jarvis prefers llama3.2:3b/llama3.1 and avoids qwen2.5 prompt-leak priority."""
    monkeypatch.delenv("CONWAY_JARVIS_OLLAMA_MODEL", raising=False)
    assert jfs._pick_best_ollama_model(["llama3.2:1b", "llama3.2:3b", "qwen2.5:3b"]) == "llama3.2:3b"
    assert jfs._pick_best_ollama_model(["llama3.2:1b", "qwen2.5:3b"]) == "llama3.2:1b"
    assert jfs._pick_best_ollama_model(["llama3.2:1b", "llama3.1:8b"]) == "llama3.1:8b"
    assert jfs._pick_best_ollama_model(["llama3.2:1b"]) == "llama3.2:1b"
    assert jfs._pick_best_ollama_model([]) == "llama3.2:1b"
    monkeypatch.setenv("CONWAY_JARVIS_OLLAMA_MODEL", "llama3.2:1b")
    assert jfs._pick_best_ollama_model(["llama3.2:1b", "llama3.2:3b"]) == "llama3.2:1b"


def test_cloud_llm_receives_conversation_history_and_natural_prompt(tmp_path: Path, monkeypatch):
    """Verify multi-turn memory and natural co-founder prompt are sent with conversational temperature."""
    mem_path = tmp_path / "jarvis_mem.json"
    jfs._record_conv_turn(
        "Qual o foco de hoje?",
        "Temos que destravar a receita x402.",
        memory_path=mem_path,
    )

    captured: dict = {}

    class _FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "choices": [{"message": {"content": "Lembro do nosso foco em x402 — quer que eu abra uma ordem de melhoria para otimizar o checkout?"}}]
            }).encode("utf-8")

    def fake_urlopen(req, timeout=10.0):
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp()

    monkeypatch.setattr(jfs.urllib.request, "urlopen", fake_urlopen)
    out = jfs._polish_with_openai_compat(
        "12 pedidos x402",
        "E o que fazemos primeiro?",
        base_url="https://api.example.invalid/v1",
        api_key="sk-test-synthetic",
        model="gpt-4o-mini",
        memory_path=mem_path,
    )
    assert out is not None and "ordem de melhoria" in out
    payload = captured["payload"]
    assert payload["temperature"] >= 0.4
    assert "sócio e CTO" in payload["messages"][0]["content"]
    assert "destravar a receita x402" in payload["messages"][1]["content"]


def test_greeting_uses_llm_when_enabled_and_defaults_checked_in_hud(tmp_path: Path, monkeypatch):
    """Verify greetings go through conversational LLM when enabled and HUD enables LLMs by default."""
    assert 'id="chkOllama" checked' in jfs.JARVIS_HUD_HTML
    assert 'id="chkCloudLlm" checked' in jfs.JARVIS_HUD_HTML
    assert "pushChatTurn" in jfs.JARVIS_HUD_HTML

    snap = _sample_snapshot()
    snap["local_pc"]["ollama"] = {"online": True, "models": ["llama3.2:1b", "llama3.2:3b", "qwen2.5:3b"]}
    called = {}

    def fake_ollama(facts_text, question, ollama_url, model, rag_context="", memory_path=None):
        called["model"] = model
        called["question"] = question
        return "E aí, Criador! Tudo firme por aqui — quer ver o que podemos melhorar na cidade hoje?"

    monkeypatch.setattr(jfs, "_polish_with_ollama", fake_ollama)
    res = jfs.build_founder_reply(
        "Oi Jarvis, tudo bem?",
        snap,
        use_ollama=True,
        memory_path=tmp_path / "mem.json",
    )
    assert called.get("model") == "llama3.2:3b"
    assert "E aí, Criador!" in res["reply_text"]
