"""
scripts/jarvis_mcp_bridge.py
============================
Zero-dependency stdio JSON-RPC 2.0 MCP server compatible with OpenJarvis
(`open-jarvis/OpenJarvis`) and any standard MCP client.
Exposes strictly READ-ONLY tools over Conway City telemetry — zero funds,
zero signing, zero autonomous actions.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, Callable, Dict, Optional

_SCRIPTS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPTS_DIR.parent
for _p in (str(_REPO_ROOT), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from scripts.jarvis_founder_server import (
        DEFAULT_TARGET_URL,
        _http_get_json,
        build_founder_reply,
        fetch_live_system_snapshot,
    )
except ImportError:  # pragma: no cover - direct invocation inside scripts/
    from jarvis_founder_server import (  # type: ignore[import-not-found]
        DEFAULT_TARGET_URL,
        _http_get_json,
        build_founder_reply,
        fetch_live_system_snapshot,
    )

MCP_TOOLS = [
    {
        "name": "conway_get_status",
        "description": "Resumo executivo somente-leitura do sistema Conway (x402, lotes, P2Pool, especialistas, backup).",
        "inputSchema": {
            "type": "object",
            "properties": {"target_url": {"type": "string"}},
        },
    },
    {
        "name": "conway_get_evolution",
        "description": "Evolução da comunidade de 100 especialistas, gaps resolvidos, ideias aprovadas e guardrails.",
        "inputSchema": {
            "type": "object",
            "properties": {"target_url": {"type": "string"}},
        },
    },
    {
        "name": "conway_get_specialists",
        "description": "Lista resumida das personas cognitivas e cobertura dos 100 especialistas do sistema.",
        "inputSchema": {
            "type": "object",
            "properties": {"target_url": {"type": "string"}},
        },
    },
    {
        "name": "conway_get_p2pool_health",
        "description": "Saúde dos workers DePIN P2Pool (hashrate, contagem online, impulso cinético 3D).",
        "inputSchema": {
            "type": "object",
            "properties": {"target_url": {"type": "string"}},
        },
    },
]


def handle_mcp_request(
    req: Dict[str, Any],
    fetcher: Callable[[str], Dict[str, Any]] = fetch_live_system_snapshot,
    get_json: Callable[[str], Optional[Dict[str, Any]]] = _http_get_json,
) -> Optional[Dict[str, Any]]:
    """Dispatch a single JSON-RPC 2.0 MCP request."""
    method = req.get("method")
    req_id = req.get("id")

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "conway-founder-jarvis-mcp", "version": "1.0.0"},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

    if method == "tools/call":
        params = req.get("params") or {}
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        target = str(args.get("target_url") or DEFAULT_TARGET_URL).rstrip("/")

        if name == "conway_get_status":
            snap = fetcher(target)
            reply = build_founder_reply("Resumo completo do sistema hoje", snap, use_ollama=False)
            payload = {"reply": reply["reply_text"], "snapshot": snap}
        elif name == "conway_get_evolution":
            snap = fetcher(target)
            reply = build_founder_reply("O que os 100 especialistas descobriram?", snap, use_ollama=False)
            payload = {"reply": reply["reply_text"], "learning_loop": snap.get("learning_loop", {})}
        elif name == "conway_get_specialists":
            data = get_json(f"{target}/api/city/specialists") or {}
            payload = {
                "total_specialists": data.get("total_specialists"),
                "personas": data.get("personas", []),
            }
        elif name == "conway_get_p2pool_health":
            snap = fetcher(target)
            payload = snap.get("p2pool_worker_health") or {}
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown read-only tool: {name}"},
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]},
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    """Run stdio JSON-RPC loop for MCP clients such as OpenJarvis."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(req, dict):
            continue
        resp = handle_mcp_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
