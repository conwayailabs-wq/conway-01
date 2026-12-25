import os
import sys
import logging
from pathlib import Path
import time
import asyncio

_log = logging.getLogger("conway.main")
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Depends, Header, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from typing import Any, Dict, List, Optional

from config import config, assert_sandbox_db_isolation

# Fail closed BEFORE any module opens the DB: a sandbox runtime may never run
# on the production database (it would rewrite live state such as the wallet).
assert_sandbox_db_isolation()

from database import (
    init_db, get_agent_state, update_agent_state,
    log_audit, get_recent_logs, get_transactions,
    get_db, get_whitelisted_addresses
)
from models import (
    TaskCreateRequest, AgentStatusResponse,
    TransactionApprovalRequest, WhitelistAddressRequest
)
from pydantic import BaseModel
from wallet import agent_wallet
from guardrails import guardrails
from agent import conway_agent
from audit import verify_audit_chain
from audit.hash_chain import export_audit_bundle
from api.routes_status import router as status_router
from api.routes_dashboard import router as dashboard_router
from api.routes_control import router as control_router
from api.routes_control import reset_agent
from api.routes_product import router as product_router
from api.routes_catalog import router as catalog_router
from api.routes_economy import router as economy_router
from api.routes_memecoins import router as memecoins_router
from api.routes_trading import router as trading_router
from api.routes_replication import router as replication_router
from api.routes_business import router as business_router
from api.routes_credits import router as credits_router
from api.routes_x402 import router as x402_router
from api.routes_wallets import router as wallets_router
from api.routes_livestream import router as livestream_router
from api.routes_ecosystem import router as ecosystem_router
from api.routes_community import router as community_router
from api.routes_tasks import router as tasks_router
from api.routes_transactions import router as transactions_router
from api.routes_audit_logs import router as audit_logs_router
from api.routes_admin_demo import router as admin_demo_router
from api.routes_storefront_api import router as storefront_api_router
from api.routes_cognitive import router as cognitive_router

from payment_service.api import router as payment_router
from payment_service.listener import listener_loop
from security.auth import require_operator
from security.rate_limit import RateLimitMiddleware, SecurityHeadersMiddleware
from agent_core.autonomy_loop import AutonomyLoop

# Initialize database tables
init_db()

# P1 fix 2026-09-21: Validate configuration before starting server
# Fail-fast on critical configuration errors (blockers prevent boot)
try:
    from config_validator import validate_config_or_exit
    validate_config_or_exit(config)
except SystemExit as e:
    import sys
    print(f"\n❌ CONFIGURATION VALIDATION FAILED\n{e}\n", file=sys.stderr)
    sys.exit(1)
except ImportError:
    # config_validator not available (old deployment) - skip validation
    pass

# Community tables (community_kv) — idempotent, fail-closed. Without this the
# community stats endpoint throws "no such table" on a fresh data/ volume.
try:
    from skills.community.manager import ensure_tables as _ensure_community_tables

    _ensure_community_tables()
except Exception as _e:
    import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

# Phase 35
# The loop only starts when AUTONOMY_ENABLED=true is explicitly set.
autonomy_loop = AutonomyLoop()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    listener_task = None
    if config.TREASURY_LISTENER_ENABLED:
        listener_task = asyncio.create_task(listener_loop())

    # Phase 35 - continuous autonomy loop: start only when explicitly enabled.
    if config.AUTONOMY_ENABLED:
        autonomy_loop.start()

    # Phase MEMORY: load persisted lessons + soul state for continuity across
    # restarts. This makes the agent's knowledge survive process death.
    # Fail-open: a learner boot failure must never prevent the API from rising.
    try:
        from agent_core.learner import init_learner
        init_learner()
    except Exception as _lc_exc:
        import logging
        logging.getLogger("conway_debt").warning(
            "init_learner failed at startup: %s — agent will boot with empty memory",
            _lc_exc,
        )

    # Phase SELF-WALLET / AUTONOMOUS-TOKEN — the agent provisions its OWN
    # wallet (idempotent; never overwrites an existing key) and, when
    # OWN_TOKEN_ENABLED, creates its own SPL mint (also idempotent, real-money
    # gated by the fail-closed gates inside each module). Both are fail-open
    # AT BOOT: a provisioning failure must never prevent the API from rising —
    # the operator sees the audit log and the next boot retries.
    try:
        from agent_core.self_wallet import ensure_self_wallet

        _self = ensure_self_wallet()
        log_audit(
            "SELF_WALLET_BOOT_OK",
            "INFO",
            f"Self wallet ensured: {_self['pubkey'][:12]}... "
            f"(created_now={_self['created']}, network={_self['is_mainnet']}).",
        )
    except Exception as exc:  # noqa: BLE001 - boot must survive
        log_audit(
            "SELF_WALLET_BOOT_FAIL",
            "ERROR",
            f"Self wallet provisioning failed at boot: {exc}",
        )

    if bool(getattr(config, "OWN_TOKEN_ENABLED", False)):
        try:
            from agent_core.own_token import create_own_token

            _tok = create_own_token()
            log_audit(
                "OWN_TOKEN_BOOT_OK",
                "INFO",
                f"Own token ensured: {_tok['mint'][:12]}... "
                f"(already_existed={_tok.get('already_existed')}).",
            )
        except Exception as exc:  # noqa: BLE001 - boot must survive
            log_audit(
                "OWN_TOKEN_BOOT_FAIL",
                "ERROR",
                f"Own token creation failed at boot (will retry next boot): {exc}",
            )

    # Phase 2G: DurableScheduler integration & recurring jobs seed
    try:
        from scripts.seed_scheduler_jobs import seed_jobs
        seed_jobs()
    except Exception as exc:
        log_audit("SCHEDULER_SEED_FAIL", "WARNING", f"Failed to seed scheduled jobs: {exc}")

    try:
        from agent_core.durable_scheduler import start_scheduler, stop_scheduler
        start_scheduler()
    except Exception as exc:
        log_audit("SCHEDULER_BOOT_FAIL", "ERROR", f"Failed to start DurableScheduler: {exc}")

    # Phase RELIABILITY: Run SQLite WAL passive checkpoint & structural optimization in background
    # after startup so large DBs never delay Uvicorn's /health readiness past watchdog startup window.
    _checkpoint_task = None
    try:
        from agent_core.db_maintenance import run_passive_checkpoint
        _checkpoint_task = asyncio.create_task(asyncio.to_thread(run_passive_checkpoint))
    except Exception as exc:
        _log.debug("startup passive checkpoint skipped: %s", exc)

    wf_task = None
    wf_stop = asyncio.Event()
    if bool(getattr(config, 'WORK_FULFILLMENT_ENABLED', False)):
        from agent_core.work_fulfillment import fulfillment_worker
        from payment_service.work_orders import requeue_interrupted_orders
        try:
            print('[x402] pedidos devolvidos a fila:', requeue_interrupted_orders(), flush=True)
        except Exception as exc:
            print('[x402] falha ao recuperar pedidos:', exc, flush=True)
        every = float(getattr(config, 'WORK_FULFILLMENT_INTERVAL_SECONDS', 60.0))
        wf_task = asyncio.create_task(fulfillment_worker(wf_stop, every))
        print('[x402] worker de entrega iniciado', flush=True)

    yield

    # Shutdown
    if wf_task:
        wf_stop.set()
        try:
            await asyncio.wait_for(wf_task, timeout=10)
        except Exception:
            pass
    try:
        stop_scheduler(timeout_s=5.0)
    except Exception as exc:
        log_audit("SCHEDULER_SHUTDOWN_FAIL", "ERROR", f"Failed to stop DurableScheduler: {exc}")

    # Shutdown (cirurgia 2026-09-17): espera o ciclo em curso terminar
    # (budget 30s) antes de soltar o processo — evita interromper escrita
    # no meio de um commit SQLite. Estouro é auditado, não silenciado.
    if config.AUTONOMY_ENABLED:
        autonomy_loop.stop(timeout_s=30.0)
    try:
        from agent_core.scheduling_authority import end_productive_cycle, get_authority_state
        _st = get_authority_state()
        if (
            _st.get("active_cycle_status") == "ACTIVE_CYCLE"
            and _st.get("cycle_id")
            and _st.get("cycle_owner") == _st.get("owner_id")
        ):
            end_productive_cycle(_st["cycle_id"], _st["cycle_owner"], int(_st.get("cycle_generation") or 0))
    except Exception as exc:
        log_audit("SCHEDULER_CYCLE_CLOSE_FAIL", "WARNING", f"Graceful cycle close skipped: {exc}")
    if _checkpoint_task and not _checkpoint_task.done():
        _checkpoint_task.cancel()
        try:
            await asyncio.wait_for(_checkpoint_task, timeout=0.5)
        except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
            pass
    if listener_task:
        listener_task.cancel()
        try:
            await listener_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Conway Autonomous Sovereign Agent API",
    description="Solana-native Sovereign Autonomous Agent API powered by x402 payment standard and on-chain cognitive architecture.",
    version=config.APP_VERSION,
    lifespan=lifespan,
    openapi_url=None
)

# 0. GZip compression — compresses large HTML/JSON payloads (e.g. 393KB storefront -> 76KB)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# 1. Rate-limit — in-memory sliding window per client+path.
# No external dep; prunes to stay bounded; configurable via config.py.
app.add_middleware(RateLimitMiddleware)

# 2. Security headers — CSP keeps the vanilla-JS dashboard executable while
# neutralizing the injection class that script-src 'self' blocks.
app.add_middleware(SecurityHeadersMiddleware)

# Host allowlist (audit M1): blocks DNS rebinding against the 127.0.0.1 bind.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.API_ALLOWED_HOSTS)

# Same-origin dashboard does not need credentials; never pair wildcard origins with credentials.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "https://conwayagent.net",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 3. No-cache for dashboard HTML + JS: the dashboard is served from disk and
#    changes on every deploy. A stale browser cache made the livestream chat
#    "feel frozen" (old JS with no timeout / no pending placeholder while the
#    local LLM cold-starts ~15s). Force revalidation always.
@app.middleware("http")
async def no_cache_dashboard(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response

# Serve static dashboard assets
import mimetypes
mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("video/mp4", ".mp4")
static_dir = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.api_route("/health", methods=["GET", "HEAD"])
def health_check():
    """Lightweight liveness probe for local supervisor / port-8000 checks.
    Note: /api/health is served by api/routes_status.py with full runtime status.
    """
    return JSONResponse(content={
        "ok": True,
        "status": "ok",
        "healthy": True,
        "service": "conway-sovereign-agent",
        "token": "$Conway-Sol",
        "token_ca": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
        "network": config.NETWORK,
    })

_ROOT_SURVIVAL_CACHE = {"ts": 0.0, "data": None}


_ROOT_HTML_CACHE: Dict[str, Any] = {"ts": 0.0, "html": ""}
_ROOT_HTML_CACHE_TTL_SEC = 30.0


@app.api_route("/", methods=["GET", "HEAD"])
def read_root():
    """Public-facing storefront (Cartório Digital / x402 Sovereign Registry)."""
    now = time.time()
    cached_html = _ROOT_HTML_CACHE.get("html") or ""
    if cached_html and (now - float(_ROOT_HTML_CACHE.get("ts") or 0.0)) < _ROOT_HTML_CACHE_TTL_SEC:
        return HTMLResponse(content=cached_html, headers={"Cache-Control": "public, max-age=30"})

    from api.storefront_page import render_storefront_html
    from agents_store import DEFAULT_AGENT_ID, get_agent
    from database import get_db

    agent = get_agent(DEFAULT_AGENT_ID)
    pay_to = str(agent.get("public_key") or "")

    peer_count = 0
    kb_count = 0
    try:
        with get_db() as conn:
            row_peers = conn.execute(
                "SELECT COUNT(*) FROM peer_agents WHERE COALESCE(status, 'ACTIVE') != 'BLOCKED'"
            ).fetchone()
            if row_peers:
                peer_count = int(row_peers[0] or 0)
            row_kb = conn.execute("SELECT COUNT(*) FROM learned_skills").fetchone()
            row_mem = conn.execute("SELECT COUNT(*) FROM agent_memory_v3").fetchone()
            kb_count = int((row_kb[0] if row_kb else 0) or 0) + int((row_mem[0] if row_mem else 0) or 0)
    except Exception as exc:
        _log.debug("read_root DB count probe skipped: %s", exc)

    stats: Dict[str, Any] = {}
    try:
        stats = _collect_p2pool_live_stats_sync(True) or {}
    except Exception as exc:
        _log.debug("read_root stats probe skipped: %s", exc)

    surv_block = stats.get("survival") if isinstance(stats.get("survival"), dict) else {}
    if surv_block:
        avail = float(surv_block.get("total_available_usd") or 0.0)
        tier = str(surv_block.get("tier") or "UNKNOWN").upper()
        emancipation = {
            "emancipated": bool(surv_block.get("emancipated")),
            "tier": tier,
            "current_usdc": round(avail, 2),
            "target_usdc": float(surv_block.get("target_usdc") or 10.0),
            "pct_complete": float(surv_block.get("pct_complete") or 0.0),
        }
    else:
        emancipation = {"emancipated": False, "pct_complete": 0.0, "current_usdc": 0.0, "target_usdc": 10.0}

    info = {"kb_count": kb_count, "peer_count": peer_count, "emancipation": emancipation, "stats": stats}
    html = render_storefront_html(info=info, default_price=1.0, pay_to=pay_to)
    _ROOT_HTML_CACHE["html"] = html
    _ROOT_HTML_CACHE["ts"] = time.time()
    return HTMLResponse(content=html, headers={"Cache-Control": "public, max-age=30"})

@app.api_route("/terminal", methods=["GET", "HEAD"])
def operator_terminal():
    """Private operator management panel — not linked from the public site."""
    return FileResponse(os.path.join(static_dir, "index.html"))

@app.api_route("/robots.txt", methods=["GET", "HEAD"], response_class=PlainTextResponse)
def robots_txt():
    """Search engine and social preview crawler directives."""
    return (
        "User-agent: Googlebot\nAllow: /\n\n"
        "User-agent: Bingbot\nAllow: /\n\n"
        "User-agent: Twitterbot\nAllow: /\n\n"
        "User-agent: facebookexternalhit\nAllow: /\n\n"
        "User-agent: *\nAllow: /\n\n"
        "Sitemap: https://conwayagent.net/sitemap.xml\n"
    )


@app.api_route("/sitemap.xml", methods=["GET", "HEAD"])
def sitemap_xml():
    """XML sitemap covering verified public documentation and service routes."""
    urls = [
        "https://conwayagent.net/",
        "https://conwayagent.net/facts",
        "https://conwayagent.net/verified",
        "https://conwayagent.net/try",
        "https://conwayagent.net/mining",
        "https://conwayagent.net/api-docs",
        "https://conwayagent.net/whitepaper",
        "https://conwayagent.net/pay-pass",
        "https://conwayagent.net/city",
        "https://conwayagent.net/cri",
        "https://conwayagent.net/founder",
        "https://conwayagent.net/llms.txt",
    ]
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{u}</loc></url>\n" for u in urls)
        + "</urlset>\n"
    )
    return Response(content=body, media_type="application/xml; charset=utf-8")


@app.api_route("/llms.txt", methods=["GET", "HEAD"], response_class=PlainTextResponse)
def llms_txt():
    """Machine-readable manifest for LLMs, agent discovery, and web crawlers (Meta Astryx / llms.txt standard)."""
    manifest_path = Path(__file__).parent / "frontend" / "llms.txt"
    base_text = (
        manifest_path.read_text(encoding="utf-8")
        if manifest_path.is_file()
        else "# Conway-01 Autonomous Agent API\n"
    )
    try:
        from api.routes_facts import build_verified_facts

        facts = build_verified_facts()
        star = facts.get("star_service") or {}
        ln = (facts.get("payment_rails") or {}).get("bitcoin_lightning") or {}
        svc_items = (facts.get("services") or {}).get("items") or []
        price_map = {str(it.get("id") or ""): str(it.get("price") or "") for it in svc_items if isinstance(it, dict)}
        star_price = float(star.get("active_price_usdc") or star.get("price_usdc") or 0.50)
        dossier_p = price_map.get("founder-venture-dossier", "2.50 USDC")
        launch_p = price_map.get("founder-launch-pack", "15.00 USDC")
        audit_p = price_map.get("cyber-security-audit-pack", "35.00 USDC")
        ln_block = (
            "\n## Flagship Service & Approved Pricing (Synced from /api/facts)\n"
            f"- Mint Verdict (paste a mint, get an instant on-chain verdict): {star_price:.2f} USDC | GET /verdict | POST /api/v1/verdict/run | Shareable link: GET /verdict/r/{{report_id}}\n"
            f"- Founder & Security Packs (/api/v1/services/catalog & /api/v1/services/execute): founder-venture-dossier={dossier_p}, founder-launch-pack={launch_p}, cyber-security-audit-pack={audit_p}\n"
            "- M2M Agent x402 APIs (15 endpoints on POST /api/x402/work): 0.05 USDC fixed\n"
            "- Conway Notary Vault (30% liquidity / 70% operation public vault & Metaplex mint rent disclosures): GET /vault | GET /api/vault/status\n"
            "\n## Live Payment Rails Status (Synced from /api/facts)\n"
            f"- Bitcoin Lightning x402: status={ln.get('status')} | provider={ln.get('provider') or 'none'} "
            f"| min_sats={ln.get('min_sats')} | max_sats={ln.get('max_sats')} | fee_pct={ln.get('fee_pct')}% "
            f"| fixed_rate=false | status_endpoint=/api/x402/lightning/status | proof_endpoint=/api/x402/lightning/ledger\n"
        )
        base_text = base_text.rstrip() + "\n" + ln_block
    except Exception as exc:
        logger.debug("llms.txt facts sync block skipped: %s", exc)
    return Response(
        content=base_text,
        media_type="text/plain; charset=utf-8",
    )


@app.api_route("/astryx/tokens.css", methods=["GET", "HEAD"])
@app.api_route("/frontend/astryx_tokens.css", methods=["GET", "HEAD"])
def astryx_tokens_css():
    """Meta Astryx-compliant CSS design tokens and component primitives."""
    css_path = Path(__file__).parent / "frontend" / "astryx_tokens.css"
    if not css_path.is_file():
        return Response(":root {}", media_type="text/css", status_code=404)
    return Response(
        content=css_path.read_text(encoding="utf-8"),
        media_type="text/css; charset=utf-8",
    )


@app.api_route("/founder", methods=["GET", "HEAD"])
@app.api_route("/founder-intelligence", methods=["GET", "HEAD"])
def founder_intelligence_terminal_view():
    """Interactive Founder Intelligence Terminal & Startup Accelerator."""
    html_path = Path(__file__).parent / "frontend" / "founder_intelligence.html"
    if not html_path.is_file():
        return HTMLResponse("<h2>Founder Intelligence Terminal Initializing...</h2>", status_code=404)
    return HTMLResponse(
        content=html_path.read_text(encoding="utf-8"),
        status_code=200,
        headers={"Cache-Control": "no-store"},
    )


@app.api_route("/.well-known/security.txt", methods=["GET", "HEAD"], response_class=PlainTextResponse)
def security_txt():
    """RFC 9116 Responsible Disclosure metadata."""
    return (
        "Contact: https://github.com/conwayailabs-wq/conway-01/security/advisories/new\n"
        "Canonical: https://conwayagent.net/.well-known/security.txt\n"
        "Policy: https://github.com/conwayailabs-wq/conway-01/blob/main/SECURITY.md\n"
        "Preferred-Languages: en, pt-BR\n"
        "Expires: 2027-12-07T00:00:00Z\n"
    )

@app.api_route("/favicon.ico", methods=["GET", "HEAD"])
def favicon_ico():
    """Cryptographic Solana SVG favicon to resolve browser 404s."""
    svg_favicon = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="48" fill="#0b0e14" stroke="#14f195" stroke-width="4"/><polygon points="30,70 50,25 70,70" fill="none" stroke="#9945ff" stroke-width="6"/><circle cx="50" cy="55" r="8" fill="#14f195"/></svg>"""
    return Response(content=svg_favicon, media_type="image/svg+xml")

@app.api_route("/storefront", methods=["GET", "HEAD"])
def storefront_redirect():
    """Redirect vanity /storefront URL to root."""
    return RedirectResponse(url="/", status_code=301)

@app.api_route("/p2pool", methods=["GET", "HEAD"])
@app.api_route("/pool", methods=["GET", "HEAD"])
@app.api_route("/usina", methods=["GET", "HEAD"])
def p2pool_portal_view():
    """Redirect legacy /p2pool, /pool, and /usina pages into the unified Conway Sovereign City (/city)."""
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/city", status_code=302)


@app.api_route("/api-docs", methods=["GET", "HEAD"])
def public_api_docs_view():
    """Render curated light-mode Public API Explorer & On-Chain Proofs (never exposes internal routes)."""
    from api.public_docs_page import render_public_api_docs_html

    return HTMLResponse(content=render_public_api_docs_html())


@app.api_route("/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md", methods=["GET", "HEAD"])
def technical_paper_raw():
    """Serve the canonical Conway-01 Triple-Rail Technical Paper Markdown."""
    paper_path = Path(__file__).parent / "docs" / "CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md"
    if not paper_path.is_file():
        return PlainTextResponse("Technical Paper not found.", status_code=404)
    return Response(
        content=paper_path.read_text(encoding="utf-8"),
        media_type="text/markdown; charset=utf-8",
    )


@app.api_route("/whitepaper", methods=["GET", "HEAD"])
@app.api_route("/paper", methods=["GET", "HEAD"])
def technical_paper_view():
    """Render the Conway-01 Triple-Rail Technical Paper as a public dark-mode HTML document."""
    import html as _html

    paper_path = Path(__file__).parent / "docs" / "CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md"
    if not paper_path.is_file():
        return HTMLResponse("<h2>Technical Paper Initializing...</h2>", status_code=404)
    escaped_md = _html.escape(paper_path.read_text(encoding="utf-8"))
    tr_live = (_collect_p2pool_live_stats_sync(True) or {}).get("treasury") or {}
    jup_live = tr_live.get("jupiter_lock") or {}
    locked_live = float(jup_live.get("total_locked_tokens") or jup_live.get("locked_tokens") or 0.0)
    locks_cnt_live = int(jup_live.get("locks_count") or len(jup_live.get("locks") or []) or 0)
    burned_live = float(tr_live.get("total_supply_burned") or tr_live.get("conway_sol_burned") or 0.0)
    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Conway Triple-Rail Technical Paper &amp; Economic Architecture</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{
    margin: 0;
    font-family: Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: radial-gradient(circle at top right, #1e1b4b 0%, #030712 52%, #020617 100%);
    color: #e2e8f0;
    line-height: 1.65;
  }}
  .wrap {{ max-width: 1120px; margin: 0 auto; padding: 28px 20px 72px; }}
  .topbar {{
    display: flex; justify-content: space-between; align-items: center;
    flex-wrap: wrap; gap: 12px; padding-bottom: 18px;
    border-bottom: 1px solid rgba(148,163,184,0.18); margin-bottom: 24px;
  }}
  .brand {{ font-weight: 900; font-size: 1.08rem; letter-spacing: 0.03em; color: #fff; }}
  .pill {{
    display: inline-flex; align-items: center; gap: 6px; padding: 4px 11px;
    border-radius: 999px; font-size: 0.72rem; font-weight: 800;
    background: rgba(20,241,149,0.14); border: 1px solid rgba(20,241,149,0.4); color: #14f195;
  }}
  .navlinks {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .btn {{
    display: inline-flex; align-items: center; gap: 6px; padding: 8px 14px;
    border-radius: 10px; font-size: 0.82rem; font-weight: 700; text-decoration: none;
    border: 1px solid rgba(148,163,184,0.28); color: #e2e8f0; background: rgba(15,23,42,0.85);
    cursor: pointer; transition: border-color .18s ease, transform .15s ease;
  }}
  .btn:hover {{ border-color: #38bdf8; transform: translateY(-1px); }}
  .btn-primary {{
    background: linear-gradient(135deg, #14f195, #00d9f5); color: #030712; border-color: transparent;
  }}
  .summary-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
    gap: 12px; margin-bottom: 24px;
  }}
  .card {{
    background: rgba(15,23,42,0.86); border: 1px solid rgba(148,163,184,0.2);
    border-radius: 14px; padding: 14px 16px;
  }}
  .card h4 {{ margin: 0 0 6px; font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.06em; color: #93c5fd; }}
  .card p {{ margin: 0; font-size: 0.84rem; color: #cbd5e1; }}
  .mindmap-panel {{
    background: linear-gradient(160deg, rgba(15,23,42,0.96) 0%, rgba(2,6,23,0.98) 100%);
    border: 1px solid rgba(56,189,248,0.38);
    border-radius: 18px; padding: 20px 22px 18px; margin-bottom: 24px;
    box-shadow: 0 18px 48px rgba(2,6,23,0.65), inset 0 1px 0 rgba(255,255,255,0.05);
  }}
  .mindmap-head {{
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap;
    gap: 10px; margin-bottom: 14px;
  }}
  .mindmap-title {{
    font-size: 0.82rem; font-weight: 800; letter-spacing: 0.09em; text-transform: uppercase;
    color: #38bdf8; display: flex; align-items: center; gap: 8px;
  }}
  .mindmap-legend {{ display: flex; flex-wrap: wrap; gap: 10px; font-size: 0.74rem; color: #94a3b8; }}
  .dot {{ display: inline-block; width: 8px; height: 8px; border-radius: 999px; margin-right: 5px; vertical-align: middle; }}
  .mindmap-svg-wrap {{ width: 100%; overflow-x: auto; }}
  .mindmap-svg {{ width: 100%; min-width: 760px; height: auto; display: block; }}
  .mm-node {{ cursor: pointer; transition: filter .18s ease, opacity .18s ease; }}
  .mm-node:hover {{ filter: brightness(1.16) drop-shadow(0 0 12px rgba(56,189,248,0.35)); }}
  .mindmap-detail {{
    margin-top: 14px; padding: 12px 14px; border-radius: 12px;
    background: rgba(15,23,42,0.78); border: 1px solid rgba(148,163,184,0.22);
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;
    font-size: 0.82rem; color: #cbd5e1;
  }}
  .paper-box {{
    background: rgba(2,6,23,0.92); border: 1px solid rgba(192,132,252,0.35);
    border-radius: 16px; padding: 26px 28px; overflow-x: auto;
  }}
  .paper-toolbar {{
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap;
    gap: 10px; padding-bottom: 14px; margin-bottom: 18px;
    border-bottom: 1px solid rgba(148,163,184,0.16);
  }}
  .md-rendered h1 {{ font-size: 1.55rem; color: #f8fafc; margin: 0 0 12px; line-height: 1.3; }}
  .md-rendered h2 {{
    font-size: 1.18rem; color: #38bdf8; margin: 28px 0 10px; padding-bottom: 6px;
    border-bottom: 1px solid rgba(56,189,248,0.22);
  }}
  .md-rendered h3 {{ font-size: 0.98rem; color: #c084fc; margin: 18px 0 8px; }}
  .md-rendered p {{ margin: 0 0 10px; font-size: 0.92rem; color: #cbd5e1; }}
  .md-rendered ul, .md-rendered ol {{ margin: 0 0 12px; padding-left: 22px; color: #cbd5e1; font-size: 0.9rem; }}
  .md-rendered li {{ margin-bottom: 5px; }}
  .md-rendered hr {{ border: 0; border-top: 1px solid rgba(148,163,184,0.18); margin: 22px 0; }}
  .md-rendered table {{ width: 100%; border-collapse: collapse; margin: 14px 0; font-size: 0.83rem; }}
  .md-rendered th, .md-rendered td {{
    border: 1px solid rgba(148,163,184,0.22); padding: 8px 10px; text-align: left;
  }}
  .md-rendered th {{ background: rgba(30,41,59,0.9); color: #93c5fd; font-weight: 700; }}
  .md-rendered pre.code-block {{
    background: rgba(15,23,42,0.95); border: 1px solid rgba(56,189,248,0.28);
    border-radius: 10px; padding: 14px 16px; overflow-x: auto; margin: 12px 0;
  }}
  pre {{
    margin: 0; white-space: pre-wrap; word-break: break-word;
    font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.84rem; line-height: 1.65; color: #e2e8f0;
  }}
  code {{ color: #38bdf8; font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 0.84em; }}
</style>
</head>
<body>
  <div class="wrap">
    <div class="topbar">
      <div>
        <div class="brand">CONWAY SOVEREIGN PROTOCOL &middot; INSTITUTIONAL TECHNICAL PAPER</div>
        <div style="margin-top:6px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <span class="pill">TRIPLE-RAIL x402 V2 ARCHITECTURE</span>
          <span style="font-size:0.78rem;color:#94a3b8;">Canonical Spec: <code>docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md</code></span>
        </div>
      </div>
      <div class="navlinks">
        <a class="btn btn-primary" href="/api/security/verifier.py" target="_blank">Offline Verifier (.py)</a>
        <a class="btn" href="/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md" target="_blank">Raw Markdown (.md)</a>
        <a class="btn" href="/api/security/policy-spec" target="_blank">Policy Spec</a>
        <a class="btn" href="/p2pool">Live P2Pool Plant</a>
        <a class="btn" href="/">Storefront Home</a>
      </div>
    </div>
    <div class="summary-grid">
      <div class="card">
        <h4>Triple-Rail x402 Settlement</h4>
        <p>Solana USDC (<code>ExactSvmScheme</code>), Bitcoin Lightning (<code>conwayailabs@coinos.io</code>), and Monero RandomX P2Pool Mini (Stratum onboarding proxy paused pending native P2Pool PoW verification).</p>
      </div>
      <div class="card">
        <h4>50-PC Sovereign Fleet Yield</h4>
        <p>Difficulty-calibrated XMR &amp; Work-Credit routing with deterministic miner onboarding (<code>/api/miner/*</code>).</p>
      </div>
      <div class="card">
        <h4>$Conway-Sol Token-2022</h4>
        <p><strong>{locked_live:,.2f} $Conway-Sol</strong> Jupiter-locked across {locks_cnt_live} escrows &middot; <strong>{burned_live:,.2f} $Conway-Sol</strong> verified on-chain burns (live via <code>/api/stats</code>).</p>
      </div>
      <div class="card">
        <h4>Sovereign Guardrails</h4>
        <p>Enforced spend caps (<strong>5 USDC/tx · 50 USDC/hr · 200 USDC/day (internal policy caps)</strong>) decoupled cleanly from treasury reserve locks.</p>
      </div>
    </div>

    <section class="mindmap-panel" aria-label="Conway Architecture Mind Map">
      <div class="mindmap-head">
        <div class="mindmap-title">
          <span>&#9672;</span> ARCHITECTURE MIND MAP &middot; VERIFIABLE AUTONOMOUS MACHINE STACK
        </div>
        <div class="mindmap-legend">
          <span><i class="dot" style="background:#14f195;"></i>Payments &amp; Discovery</span>
          <span><i class="dot" style="background:#38bdf8;"></i>Identity &amp; Offline Proof</span>
          <span><i class="dot" style="background:#c084fc;"></i>Policy &amp; Key Isolation</span>
          <span><i class="dot" style="background:#f59e0b;"></i>DePIN &amp; Tokenomics</span>
        </div>
      </div>
      <div class="mindmap-svg-wrap">
        <svg class="mindmap-svg" viewBox="0 0 1060 440" xmlns="http://www.w3.org/2000/svg" role="img">
          <defs>
            <linearGradient id="coreGrad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stop-color="#0f172a"/>
              <stop offset="55%" stop-color="#1e1b4b"/>
              <stop offset="100%" stop-color="#0c4a6e"/>
            </linearGradient>
            <filter id="glowCore" x="-20%" y="-20%" width="140%" height="140%">
              <feGaussianBlur stdDeviation="5" result="blur"/>
              <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
            </filter>
          </defs>

          <!-- Connector curves from Core (530, 220) to 4 Pillars -->
          <path d="M 420 195 C 350 165, 320 105, 255 95" fill="none" stroke="#14f195" stroke-width="2.2" stroke-opacity="0.78"/>
          <path d="M 640 195 C 710 165, 740 105, 805 95" fill="none" stroke="#38bdf8" stroke-width="2.2" stroke-opacity="0.78"/>
          <path d="M 420 245 C 350 275, 320 335, 255 345" fill="none" stroke="#c084fc" stroke-width="2.2" stroke-opacity="0.78"/>
          <path d="M 640 245 C 710 275, 740 335, 805 345" fill="none" stroke="#f59e0b" stroke-width="2.2" stroke-opacity="0.78"/>

          <!-- Sub-branch connectors -->
          <path d="M 145 140 L 145 175" fill="none" stroke="#14f195" stroke-width="1.4" stroke-dasharray="4 4" stroke-opacity="0.6"/>
          <path d="M 915 140 L 915 175" fill="none" stroke="#38bdf8" stroke-width="1.4" stroke-dasharray="4 4" stroke-opacity="0.6"/>
          <path d="M 145 298 L 145 262" fill="none" stroke="#c084fc" stroke-width="1.4" stroke-dasharray="4 4" stroke-opacity="0.6"/>
          <path d="M 915 298 L 915 262" fill="none" stroke="#f59e0b" stroke-width="1.4" stroke-dasharray="4 4" stroke-opacity="0.6"/>

          <!-- PILLAR 1: Top-Left (Payments & Discovery) -->
          <g class="mm-node" data-topic="payments">
            <rect x="20" y="32" width="245" height="108" rx="14" fill="#0b1726" stroke="#14f195" stroke-width="1.8"/>
            <text x="36" y="56" fill="#14f195" font-size="11" font-weight="800" letter-spacing="1.1">01 &middot; NON-CUSTODIAL PAYMENTS</text>
            <text x="36" y="79" fill="#f8fafc" font-size="14" font-weight="800">HTTP x402 V2 &amp; ExactSvm</text>
            <text x="36" y="100" fill="#cbd5e1" font-size="11.5">Solana USDC &middot; Lightning SAT &middot; Bazaar</text>
            <text x="36" y="120" fill="#94a3b8" font-size="10.5">/.well-known/agent.json &middot; OpenAPI 3.1</text>
          </g>
          <g class="mm-node" data-topic="payments">
            <rect x="20" y="175" width="245" height="54" rx="10" fill="#07131f" stroke="rgba(20,241,149,0.45)" stroke-width="1.2"/>
            <text x="34" y="198" fill="#86efac" font-size="11" font-weight="700">Fail-Closed RPC Receipt Finality</text>
            <text x="34" y="216" fill="#94a3b8" font-size="10.2">X-Order-Key SHA-256 Memo &middot; Zero Replay</text>
          </g>

          <!-- PILLAR 2: Top-Right (Identity & Offline Verification) -->
          <g class="mm-node" data-topic="identity">
            <rect x="795" y="32" width="245" height="108" rx="14" fill="#0b1726" stroke="#38bdf8" stroke-width="1.8"/>
            <text x="811" y="56" fill="#38bdf8" font-size="11" font-weight="800" letter-spacing="1.1">02 &middot; SOULBOUND IDENTITY</text>
            <text x="811" y="79" fill="#f8fafc" font-size="14" font-weight="800">Metaplex Core &amp; Notary</text>
            <text x="811" y="100" fill="#cbd5e1" font-size="11.5">Ed25519 + FIPS-204 Envelope &middot; SHA3-256</text>
            <text x="811" y="120" fill="#94a3b8" font-size="10.5">CONWAY-ID &middot; Genesis ErBFmd...4JK</text>
          </g>
          <g class="mm-node" data-topic="identity">
            <rect x="795" y="175" width="245" height="54" rx="10" fill="#07131f" stroke="rgba(56,189,248,0.45)" stroke-width="1.2"/>
            <text x="809" y="198" fill="#7dd3fc" font-size="11" font-weight="700">Zero-API Offline Verifier CLI</text>
            <text x="809" y="216" fill="#94a3b8" font-size="10.2">/api/security/verifier.py &middot; snapshot.json</text>
          </g>

          <!-- PILLAR 3: Bottom-Left (Policy & Key Isolation) -->
          <g class="mm-node" data-topic="security">
            <rect x="20" y="298" width="245" height="108" rx="14" fill="#0f1326" stroke="#c084fc" stroke-width="1.8"/>
            <text x="36" y="322" fill="#c084fc" font-size="11" font-weight="800" letter-spacing="1.1">03 &middot; KEY &amp; POLICY BOUNDARY</text>
            <text x="36" y="345" fill="#f8fafc" font-size="14" font-weight="800">Fail-Closed Policy Engine</text>
            <text x="36" y="366" fill="#cbd5e1" font-size="11.5">LLM Intent &rarr; Deterministic Policy &rarr; Signer</text>
            <text x="36" y="386" fill="#94a3b8" font-size="10.5">Caps: 5 USDC/tx · 50 USDC/hr · 200 USDC/day (internal policy caps)</text>
          </g>
          <g class="mm-node" data-topic="security">
            <rect x="20" y="246" width="245" height="40" rx="10" fill="#0a0e1d" stroke="rgba(192,132,252,0.45)" stroke-width="1.2"/>
            <text x="34" y="270" fill="#d8b4fe" font-size="10.8" font-weight="700">Hot Engine (6x..Pt) &#8800; Cold Vault (7h..UE)</text>
          </g>

          <!-- PILLAR 4: Bottom-Right (DePIN & Tokenomics) -->
          <g class="mm-node" data-topic="depin">
            <rect x="795" y="298" width="245" height="108" rx="14" fill="#171316" stroke="#f59e0b" stroke-width="1.8"/>
            <text x="811" y="322" fill="#fbbf24" font-size="11" font-weight="800" letter-spacing="1.1">04 &middot; DEPIN &amp; EDGE SILICON</text>
            <text x="811" y="345" fill="#f8fafc" font-size="14" font-weight="800">RandomX P2Pool &amp; SIMD</text>
            <text x="811" y="366" fill="#cbd5e1" font-size="11.5">Monero P2Pool (:3333) &middot; ~21W (Est.) Edge Node</text>
            <text x="811" y="386" fill="#94a3b8" font-size="10.5">Jupiter Locks &middot; Token-2022 BurnChecked</text>
          </g>
          <g class="mm-node" data-topic="depin">
            <rect x="795" y="246" width="245" height="40" rx="10" fill="#141013" stroke="rgba(245,158,11,0.45)" stroke-width="1.2"/>
            <text x="809" y="270" fill="#fcd34d" font-size="10.8" font-weight="700">INT8 Rust AVX2/VNNI &middot; 1-Bit 32x Vectors</text>
          </g>

          <!-- CENTRAL CORE HUB -->
          <g class="mm-node" data-topic="core" filter="url(#glowCore)">
            <rect x="405" y="152" width="250" height="136" rx="22" fill="url(#coreGrad)" stroke="#38bdf8" stroke-width="2.4"/>
            <text x="530" y="182" text-anchor="middle" fill="#14f195" font-size="11" font-weight="800" letter-spacing="1.8">SOVEREIGN AI AGENT</text>
            <text x="530" y="213" text-anchor="middle" fill="#ffffff" font-size="24" font-weight="900">CONWAY</text>
            <text x="530" y="236" text-anchor="middle" fill="#bae6fd" font-size="11.5" font-weight="600">Identity + Payment + Offline Proof</text>
            <text x="530" y="260" text-anchor="middle" fill="#94a3b8" font-size="10.5">conwayagent.net &middot; Solana Mainnet</text>
          </g>
        </svg>
      </div>
      <div class="mindmap-detail" id="mindmapDetail">
        <span><strong style="color:#38bdf8;">Interactive Map:</strong> Click any pillar above to inspect live verification endpoints &amp; invariants.</span>
        <span style="display:flex;gap:8px;flex-wrap:wrap;">
          <a class="btn" style="padding:5px 10px;font-size:0.76rem;" href="/.well-known/agent.json" target="_blank">agent.json</a>
          <a class="btn" style="padding:5px 10px;font-size:0.76rem;" href="/api/x402/openapi.json" target="_blank">x402 OpenAPI</a>
          <a class="btn" style="padding:5px 10px;font-size:0.76rem;" href="/api/metaplex/passport/aac_pass_8e9bbd45a508/snapshot.json" target="_blank">Genesis Snapshot</a>
        </span>
      </div>
    </section>

    <div class="paper-box">
      <div class="paper-toolbar">
        <span style="font-size:0.8rem;font-weight:800;letter-spacing:0.06em;text-transform:uppercase;color:#c084fc;">Full Technical Specification (Sections 1&ndash;9)</span>
        <button type="button" class="btn" id="toggleMdBtn" onclick="togglePaperView()">Switch to Raw Markdown</button>
      </div>
      <div id="paperRendered" class="md-rendered"></div>
      <pre id="paperRaw" style="display:none;">{escaped_md}</pre>
    </div>
  </div>
<script>
(function() {{
  const details = {{
    core: '<strong style="color:#14f195;">Conway Core:</strong> Non-custodial autonomous AI agent uniting Metaplex Core Soulbound identity, HTTP x402 V2 USDC settlement, and zero-API offline verification.',
    payments: '<strong style="color:#14f195;">01 &middot; Payments &amp; Discovery:</strong> Live HTTP 402 negotiation via <code>/api/x402/work</code>, <code>ExactSvmScheme</code> (Solana USDC), Lightning SAT, and Bazaar discovery metadata.',
    identity: '<strong style="color:#38bdf8;">02 &middot; Soulbound Identity:</strong> Genesis Metaplex Core asset <code>ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK</code> verified offline via <code>/api/security/verifier.py</code> + <code>snapshot.json</code>.',
    security: '<strong style="color:#c084fc;">03 &middot; Policy &amp; Key Isolation:</strong> Private keys never enter LLM context. Versioned <code>CONWAY-SIGNER-POLICY-V1</code> spec self-hashed at <code>/api/security/policy-spec</code>.',
    depin: '<strong style="color:#fbbf24;">04 &middot; DePIN &amp; Edge Silicon:</strong> Monero RandomX P2Pool Mini (<code>pool.conwayagent.net:3333</code>), Rust AVX2/VNNI INT8 compression, and verifiable Token-2022 burns.'
  }};
  document.querySelectorAll('.mm-node').forEach(function(el) {{
    el.addEventListener('click', function() {{
      const k = el.getAttribute('data-topic') || 'core';
      const box = document.getElementById('mindmapDetail');
      if (box && details[k]) box.firstElementChild.innerHTML = details[k];
    }});
  }});

  function esc(s) {{
    return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }}
  function inlineFmt(s) {{
    return esc(s)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\\*\\*([^*]+)\\*\\*/g, '<strong>$1</strong>');
  }}
  function renderMd(raw) {{
    const lines = raw.split(/\\r?\\n/);
    let out = [], inCode = false, codeBuf = [], inUl = false, inOl = false, inTable = false;
    function closeLists() {{
      if (inUl) {{ out.push('</ul>'); inUl = false; }}
      if (inOl) {{ out.push('</ol>'); inOl = false; }}
      if (inTable) {{ out.push('</tbody></table>'); inTable = false; }}
    }}
    for (let i = 0; i < lines.length; i++) {{
      const line = lines[i];
      if (line.trim().startsWith('```')) {{
        closeLists();
        if (!inCode) {{ inCode = true; codeBuf = []; }}
        else {{ out.push('<pre class="code-block"><code>' + esc(codeBuf.join('\\n')) + '</code></pre>'); inCode = false; }}
        continue;
      }}
      if (inCode) {{ codeBuf.push(line); continue; }}
      if (line.trim() === '---') {{ closeLists(); out.push('<hr/>'); continue; }}
      if (/^\\|.+\\|$/.test(line.trim())) {{
        const cells = line.trim().slice(1, -1).split('|').map(c => c.trim());
        if (cells.every(c => /^:?-+:?$/.test(c))) continue;
        if (!inTable) {{
          closeLists();
          inTable = true;
          out.push('<table><thead><tr>' + cells.map(c => '<th>' + inlineFmt(c) + '</th>').join('') + '</tr></thead><tbody>');
        }} else {{
          out.push('<tr>' + cells.map(c => '<td>' + inlineFmt(c) + '</td>').join('') + '</tr>');
        }}
        continue;
      }} else if (inTable) {{
        out.push('</tbody></table>'); inTable = false;
      }}
      const h3 = line.match(/^###\\s+(.*)$/);
      if (h3) {{ closeLists(); out.push('<h3>' + inlineFmt(h3[1]) + '</h3>'); continue; }}
      const h2 = line.match(/^##\\s+(.*)$/);
      if (h2) {{ closeLists(); out.push('<h2>' + inlineFmt(h2[1]) + '</h2>'); continue; }}
      const h1 = line.match(/^#\\s+(.*)$/);
      if (h1) {{ closeLists(); out.push('<h1>' + inlineFmt(h1[1]) + '</h1>'); continue; }}
      const ul = line.match(/^\\s*-\\s+(.*)$/);
      if (ul) {{
        if (inOl) {{ out.push('</ol>'); inOl = false; }}
        if (!inUl) {{ out.push('<ul>'); inUl = true; }}
        out.push('<li>' + inlineFmt(ul[1]) + '</li>');
        continue;
      }}
      const ol = line.match(/^\\s*\\d+\\.\\s+(.*)$/);
      if (ol) {{
        if (inUl) {{ out.push('</ul>'); inUl = false; }}
        if (!inOl) {{ out.push('<ol>'); inOl = true; }}
        out.push('<li>' + inlineFmt(ol[1]) + '</li>');
        continue;
      }}
      if (!line.trim()) {{ closeLists(); continue; }}
      closeLists();
      out.push('<p>' + inlineFmt(line) + '</p>');
    }}
    closeLists();
    return out.join('\\n');
  }}

  const rawEl = document.getElementById('paperRaw');
  const renEl = document.getElementById('paperRendered');
  if (rawEl && renEl) {{
    renEl.innerHTML = renderMd(rawEl.textContent || '');
  }}
  window.togglePaperView = function() {{
    const btn = document.getElementById('toggleMdBtn');
    const isRaw = rawEl.style.display !== 'none';
    rawEl.style.display = isRaw ? 'none' : 'block';
    renEl.style.display = isRaw ? 'block' : 'none';
    if (btn) btn.textContent = isRaw ? 'Switch to Raw Markdown' : 'Switch to Formatted View';
  }};
}})();
</script>
</body>
</html>"""
    return HTMLResponse(content=page_html)

_STATS_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}


def _collect_solana_telemetry_for_stats() -> Dict[str, Any]:
    """Read Solana slot, TPS, epoch and median priority fee via cached RPC."""
    try:
        from api.routes_storefront_api import (
            _TELEMETRY_CACHE,
            _fetch_network_metrics_sync,
            _fetch_slot_sync,
        )
        now = time.time()
        cached = _TELEMETRY_CACHE.get("data")
        if isinstance(cached, dict) and (now - float(_TELEMETRY_CACHE.get("ts") or 0.0)) < 15.0:
            return dict(cached)
        if os.getenv("TEST_ENV", "").strip().lower() == "true":
            return {
                "status": "degraded",
                "network": config.CAIP2_NETWORK,
                "cluster": "MAINNET-BETA" if config.IS_MAINNET else "DEVNET",
                "slot": None,
                "tps": None,
                "priority_fee_micro_lamports": None,
                "epoch": None,
                "timestamp": now,
                "synced": False,
                "stale": True,
                "source": "rpc_unavailable",
            }
        rpc_url = config.SOLANA_RPC_URL or "https://api.devnet.solana.com"
        slot = None
        tps = None
        priority_fee = None
        epoch = None
        live_ok = False
        try:
            fetched = _fetch_slot_sync(rpc_url)
            if fetched:
                slot = int(fetched)
                live_ok = True
        except Exception:
            pass
        if live_ok:
            try:
                m = _fetch_network_metrics_sync(rpc_url)
                epoch = m.get("epoch")
                tps = m.get("tps")
                priority_fee = m.get("priority_fee")
            except Exception:
                pass
        res = {
            "status": "ok" if live_ok else "degraded",
            "network": config.CAIP2_NETWORK,
            "cluster": "MAINNET-BETA" if config.IS_MAINNET else "DEVNET",
            "slot": slot,
            "tps": tps,
            "priority_fee_micro_lamports": priority_fee,
            "epoch": epoch,
            "timestamp": now,
            "synced": live_ok,
            "stale": not live_ok,
            "source": "rpc_live" if live_ok else "rpc_unavailable",
        }
        _TELEMETRY_CACHE["data"] = res
        _TELEMETRY_CACHE["ts"] = now
        return dict(res)
    except Exception:
        return {"slot": None, "tps": None, "priority_fee_micro_lamports": None, "epoch": None, "source": "rpc_unavailable"}


def _collect_survival_for_stats() -> Dict[str, Any]:
    """Collect survival runway & balance snapshot cleanly (cached 30s)."""
    now = time.time()
    cached = _ROOT_SURVIVAL_CACHE.get("data")
    if isinstance(cached, dict) and (now - float(_ROOT_SURVIVAL_CACHE.get("ts") or 0.0)) < 30.0:
        return dict(cached)
    out: Dict[str, Any] = {
        "tier": "UNKNOWN",
        "total_available_usd": None,
        "runway_days": 0.0,
        "liquidity_source": "unavailable",
        "emancipated": False,
        "target_usdc": 10.0,
        "pct_complete": 0.0,
        "onchain_sol": None,
        "onchain_usdc": None,
    }
    try:
        from agent_core.survival import get_survival_state
        surv = get_survival_state()
        avail = round(float(surv.get("available_liquidity") or 0.0), 2)
        tier = str(getattr(surv.get("tier"), "value", surv.get("tier") or "UNKNOWN")).upper()
        real = surv.get("real_liquidity") if isinstance(surv.get("real_liquidity"), dict) else {}
        liq_src = str(surv.get("liquidity_source") or "unavailable")
        emancipated = bool(surv.get("emancipated", False)) and tier == "NORMAL" and liq_src == "onchain" and avail > 0
        out.update({
            "tier": tier,
            "total_available_usd": avail,
            "runway_days": float(surv.get("runway") or 0.0),
            "liquidity_source": liq_src,
            "emancipated": emancipated,
            "pct_complete": round(min(100.0, max(0.0, (avail / 10.0) * 100.0)), 1) if emancipated else 0.0,
            "onchain_sol": round(float(real["sol"]), 6) if real.get("sol") is not None else None,
            "onchain_usdc": round(float(real["usdc"]), 6) if real.get("usdc") is not None else None,
        })
        _ROOT_SURVIVAL_CACHE["data"] = dict(out)
        _ROOT_SURVIVAL_CACHE["ts"] = now
    except Exception as exc:
        _log.debug("stats survival probe skipped: %s", exc)
    return out


def _collect_leaderboard_for_stats() -> List[Dict[str, Any]]:
    try:
        from miner_onboarding.leaderboard_service import LeaderboardRewardEngine
        lb = LeaderboardRewardEngine().get_live_leaderboard() or {}
        rows = lb.get("leaderboard") or []
        return list(rows[:5]) if isinstance(rows, list) else []
    except Exception:
        return []


def _collect_p2pool_live_stats_sync(use_cache: bool = True) -> Dict[str, Any]:
    """Collect live Monero Daemon (monerod) and P2Pool portal telemetry synchronously."""
    import urllib.request
    import json
    import os
    import re

    now = time.time()
    cached = _STATS_CACHE.get("data")
    if use_cache and cached is not None and (now - _STATS_CACHE["ts"]) < 30.0:
        return cached

    # INTEGRITY (2026-11-26): no hardcoded "checkpoint". Unknown until monerod RPC or log answers.
    height = None
    target_height = None
    sync_pct = None
    synced = False
    node_status = "UNKNOWN"

    # 2. Query monerod live RPC on port 18081 if running
    try:
        rpc_payload = json.dumps({"jsonrpc": "2.0", "id": "0", "method": "get_info"}).encode("utf-8")
        req = urllib.request.Request("http://127.0.0.1:18081/json_rpc", data=rpc_payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=0.35) as resp:
            r_data = json.loads(resp.read().decode("utf-8")).get("result", {})
            h = r_data.get("height")
            th = r_data.get("target_height") or h
            if h:
                height = h
                target_height = th
                sync_pct = round((height / target_height) * 100, 1)
                synced = bool(r_data.get("synchronized", False)) or (sync_pct >= 99.9)
                node_status = "ONLINE" if synced else "SYNCHRONIZING"
    except Exception:
        # Fallback to scanning bitmonero.log tail for real-time progress
        try:
            log_path = r"C:\Users\jefra\.gemini\antigravity\scratch\monero-node\data\bitmonero.log"
            if os.path.exists(log_path):
                with open(log_path, "rb") as lf:
                    lf.seek(max(0, os.path.getsize(log_path) - 8000))
                    tail = lf.read().decode("utf-8", errors="ignore")
                    m = re.findall(r"Synced (\d+)/(\d+)", tail)
                    if m:
                        last_h, last_th = int(m[-1][0]), int(m[-1][1])
                        height = last_h
                        target_height = last_th
                        sync_pct = round((height / target_height) * 100, 1)
                        synced = (last_th > 0 and last_h >= last_th) or (sync_pct >= 99.9)
                        node_status = "ONLINE" if synced else "SYNCHRONIZING"
        except Exception as exc:
            _log.debug("monero log sync parse skipped: %s", exc)

    # 3. Check P2Pool proxy / stats if available on port 8080
    p2pool_data = None
    try:
        req_p2 = urllib.request.Request("http://127.0.0.1:8080/api/stats")
        with urllib.request.urlopen(req_p2, timeout=0.35) as resp_p2:
            p2pool_data = json.loads(resp_p2.read().decode("utf-8"))
    except Exception as exc:
        _log.debug("p2pool local stats probe skipped: %s", exc)

    if p2pool_data and isinstance(p2pool_data, dict):
        p2pool_data.setdefault("node", {})
        p2pool_data["node"]["height"] = height
        p2pool_data["node"]["target"] = target_height
        p2pool_data["node"]["sync_pct"] = sync_pct
        p2pool_data["node"]["synced"] = synced
        p2pool_data.setdefault("solana", _collect_solana_telemetry_for_stats())
        p2pool_data.setdefault("survival", _collect_survival_for_stats())
        p2pool_data.setdefault("mining", {})
        p2pool_data["mining"].setdefault("leaderboard", _collect_leaderboard_for_stats())
        if use_cache:
            _STATS_CACHE["data"] = p2pool_data
            _STATS_CACHE["ts"] = time.time()
        return p2pool_data

    hot_signer_addr = (getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "").strip()
    cold_vault_addr = (getattr(config, "CREATOR_PAYOUT_WALLET", "") or "").strip()
    harvester_addr = (os.getenv("PUMP_CREATOR_HARVESTER_PUBKEY") or hot_signer_addr).strip()

    live_treasury = {}
    try:
        from agent_core.onchain_telemetry import (
            VERIFIED_BASELINE_BURN,
            VERIFIED_BASELINE_LOCKED_TOTAL,
            VERIFIED_BASELINE_LOCKS,
            get_live_treasury_metrics,
        )
        live_treasury = get_live_treasury_metrics(fallback_burn=VERIFIED_BASELINE_BURN, fallback_buyback=513827)
    except Exception:
        live_treasury = {
            "conway_sol_burned": None,
            "total_supply_burned": None,
            "burned_pct": None,
            "burn_source": "unavailable",
            "itemized_burned": 513827,
            "initial_supply": 1000000000,
            "current_supply": None,
            "jupiter_locked_tokens": None,
            "jupiter_locks_count": None,
            "jupiter_lock": {
                "program": "LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn",
                "status": "UNAVAILABLE",
                "auto_synced_onchain": False,
                "lock_source": "unavailable",
                "locked_tokens": None,
                "total_locked_tokens": None,
                "locks_count": None,
                "locks": [],
            },
            "token_ca": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
            "self_updating": True,
        }

    # INTEGRITY (2026-11-26): unknown balances are reported as None, never as invented numbers.
    stored_wallet_conway = None
    stored_wallet_sol = None
    stored_wallet_usdc = None
    try:
        from database import autonomy_kv_get
        _c = autonomy_kv_get("agent_wallet_conway")
        if _c:
            stored_wallet_conway = round(float(_c), 2)
        _s = autonomy_kv_get("agent_wallet_sol")
        if _s:
            stored_wallet_sol = round(float(_s), 6)
        _u = autonomy_kv_get("agent_wallet_usdc")
        if _u:
            stored_wallet_usdc = round(float(_u), 6)
    except Exception as exc:
        _log.debug("autonomy_kv stored wallet read skipped: %s", exc)

    survival_info = _collect_survival_for_stats()
    solana_info = _collect_solana_telemetry_for_stats()
    leaderboard_rows = _collect_leaderboard_for_stats()
    if stored_wallet_sol is None and survival_info.get("onchain_sol") is not None:
        stored_wallet_sol = survival_info["onchain_sol"]
    if stored_wallet_usdc is None and survival_info.get("onchain_usdc") is not None:
        stored_wallet_usdc = survival_info["onchain_usdc"]
    try:
        from agents_store import DEFAULT_AGENT_ID as _AID, get_agent as _get_agent
        _addr = str((_get_agent(_AID) or {}).get("public_key") or "")
        if _addr:
            from api.routes_facts import _live_treasury_balances
            _lt = _live_treasury_balances(_addr)
            if _lt.get("sol_balance") is not None and _lt.get("usdc_balance") is not None:
                stored_wallet_sol = _lt["sol_balance"]
                stored_wallet_usdc = _lt["usdc_balance"]
                if _lt.get("conway_sol_balance") is not None:
                    stored_wallet_conway = _lt["conway_sol_balance"]
    except Exception as exc:
        _log.debug("stats on-chain wallet read skipped: %s", exc)

    stratum_live: Dict[str, Any] = {"measured": False}
    try:
        from miner_onboarding.p2pool_telemetry import read_combined_p2pool_stratum_stats

        stratum_live = read_combined_p2pool_stratum_stats(use_cache=use_cache)
    except Exception as exc:
        _log.debug("p2pool stratum telemetry read skipped: %s", exc)

    measured_stratum = bool(stratum_live.get("measured"))
    stratum_hps = float(stratum_live.get("hashrate_hps") or 0.0) if measured_stratum else 0.0
    stratum_workers = int(stratum_live.get("workers_connected") or 0) if measured_stratum else 0
    stratum_accepted = int(stratum_live.get("shares_accepted") or 0) if measured_stratum else 0
    stratum_rejected = int(stratum_live.get("shares_rejected") or 0) if measured_stratum else 0
    stratum_sources = stratum_live.get("sources") or []
    stratum_display = f"{stratum_hps:.1f} H/s" if measured_stratum else "not measured"
    stratum_daemon_status = "ONLINE" if (synced or "vps" in stratum_sources) else "OFFLINE"
    stratum_mode = (
        "p2pool_mini_community_vps"
        if "vps" in stratum_sources
        else ("p2pool_mini_local" if (synced or "local" in stratum_sources) else "none")
    )

    payload = {
        "status": node_status,
        "node": {
            "synced": synced,
            "height": height,
            "target": target_height,
            "sync_pct": sync_pct,
            "rpc_endpoint": "127.0.0.1:18081",
            "zmq_endpoint": "127.0.0.1:18083",
        },
        "solana": solana_info,
        "survival": survival_info,
        "mining": {
            # INTEGRITY (2026-11-26): the stratum proxy is disabled and no PoW is verified locally
            # when offline; measured values come strictly from real P2Pool local/stratum telemetry.
            "pool": "Monero P2Pool Mini (rx/0)",
            "fee": "0.00%",
            "hashrate_hps": stratum_hps,
            "cluster_capacity_hps": stratum_hps,
            "hashrate_display": stratum_display,
            "shares_accepted": stratum_accepted,
            "shares_rejected": stratum_rejected,
            "workers_connected": stratum_workers,
            "measured": measured_stratum,
            "leaderboard": leaderboard_rows,
            "stratum_endpoint": "pool.conwayagent.net:3333",
            "onboarding_proxy_port": 3334,
            "onboarding_proxy_status": "DISABLED_PENDING_P2POOL_POW",
            "p2pool_daemon_status": stratum_daemon_status,
            "active_stratum_mode": stratum_mode,
            "power_watts_tdp_estimate": 21,
        },
        "treasury": {
            "mined_xmr": 0.0,
            "conway_sol_burned": live_treasury.get("conway_sol_burned"),
            "total_supply_burned": live_treasury.get("total_supply_burned"),
            "burned_pct": live_treasury.get("burned_pct"),
            "burn_source": live_treasury.get("burn_source", "unavailable"),
            "itemized_burned": live_treasury.get("itemized_burned", 513827),
            "initial_supply": live_treasury.get("initial_supply", 1000000000),
            "current_supply": live_treasury.get("current_supply"),
            "total_removed_from_circulation": live_treasury.get("total_removed_from_circulation"),
            "removed_pct": live_treasury.get("removed_pct"),
            "token_ca": live_treasury.get("token_ca", "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"),
            "self_updating": live_treasury.get("self_updating", True),
            # --- Wallet system (all chains) ---
            "pump_creator_harvester": {
                "address": harvester_addr,
                "role": "PUMP_CREATOR_FEE_COLLECTOR",
                "reacquired_conway_sol": None,  # was a hardcoded 958074.32; not measured
                "ata": "66wik6FUCJRiRBtNB2d22o6Kth6jf4EDBC1SEWKAEbdk",
            },
            "hot_signer": {
                "address": hot_signer_addr,
                "conway_sol_balance": stored_wallet_conway,
                "sol_balance": stored_wallet_sol,
                "usdc_balance": stored_wallet_usdc,
                "ata": "GSBL3Ro1FFdqDjvBjNsLuDNDZBggGZBwdKwY9kxLMB6K",
            },
            "cold_vault": {
                "address": cold_vault_addr,
            },
            # --- Jupiter Lock (vesting/escrow auto-synced on-chain) ---
            "jupiter_lock": live_treasury.get("jupiter_lock") or {
                "program": "LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn",
                "status": "UNAVAILABLE",
                "auto_synced_onchain": False,
                "lock_source": "unavailable",
                "locked_tokens": None,
                "total_locked_tokens": None,
                "locks_count": None,
                "locks": [],
            },
            # --- x402 Multi-Rail ---
            "x402_rails": ["solana-usdc", "bitcoin-lightning"],
        }
    }
    if use_cache:
        _STATS_CACHE["data"] = payload
        _STATS_CACHE["ts"] = time.time()
    return payload


_STATS_CACHE_TTL = 60.0        # cache válido por 60s
_STATS_STALE_MAX = 300.0       # retorna stale até 5min enquanto revalida em background
_STATS_COLLECT_TIMEOUT = 7.0   # máx 7s para coletar; acima disso retorna stale


@app.api_route("/api/stats", methods=["GET", "HEAD"])
async def p2pool_live_stats():
    """Dynamic live stats para Monero/P2Pool — cache 60s, stale-while-revalidate 5min.

    Nunca bloqueia o event-loop por mais de _STATS_COLLECT_TIMEOUT segundos:
    se a coleta demorar demais, retorna o dado stale imediatamente e agenda
    refresh em background para não travar a próxima requisição também.
    """
    now = time.time()
    cached = _STATS_CACHE.get("data")
    cache_age = now - _STATS_CACHE.get("ts", 0.0)

    # Cache fresco — responde imediatamente, sem nenhum I/O
    if cached is not None and cache_age < _STATS_CACHE_TTL:
        return JSONResponse(content=cached)

    # Cache stale mas ainda útil — dispara refresh em background e retorna stale
    if cached is not None and cache_age < _STATS_STALE_MAX:
        async def _refresh_background():
            try:
                await asyncio.wait_for(
                    asyncio.to_thread(_collect_p2pool_live_stats_sync, True),
                    timeout=_STATS_COLLECT_TIMEOUT,
                )
            except Exception:
                pass  # mantém cache anterior se falhar

        asyncio.ensure_future(_refresh_background())
        stale_payload = dict(cached)
        stale_payload["_stale"] = True
        stale_payload["_cache_age_s"] = round(cache_age, 1)
        return JSONResponse(content=stale_payload)

    # Sem cache — coleta com timeout de 7s; se exceder, retorna payload mínimo
    try:
        try:
            asyncio.get_running_loop()
            has_loop = True
        except RuntimeError:
            has_loop = False
        if has_loop:
            payload = await asyncio.wait_for(
                asyncio.to_thread(_collect_p2pool_live_stats_sync, True),
                timeout=_STATS_COLLECT_TIMEOUT,
            )
        else:
            payload = _collect_p2pool_live_stats_sync(True)
    except (asyncio.TimeoutError, Exception) as exc:
        _log.warning("stats collect timeout/error (%s) — returning degraded stub", type(exc).__name__)
        payload = {
            "status": "DEGRADED",
            "_error": "collect_timeout",
            "_cache_age_s": round(cache_age, 1),
            "node": {"synced": False, "height": None, "target": None, "sync_pct": None},
            "mining": {
                "hashrate_hps": 0.0,
                "cluster_capacity_hps": 0.0,
                "shares_accepted": 0,
                "stratum_endpoint": "pool.conwayagent.net:3333",
            },
            "treasury": {},
            "survival": {},
            "solana": {},
        }
    return JSONResponse(content=payload)


from api.info_pages import router as info_router
app.include_router(info_router)


@app.api_route("/api/pool/stats", methods=["GET", "HEAD"])
def pool_directory_stats():
    """Standardized pool statistics endpoint for MiningPoolStats, P2Pool.observer, and DePIN aggregators."""
    from miner_onboarding.leaderboard_service import LeaderboardRewardEngine
    from miner_onboarding.p2pool_telemetry import get_mining_state_snapshot

    engine = LeaderboardRewardEngine()
    data = engine.get_pool_directory_stats()
    try:
        snap = get_mining_state_snapshot(use_cache=True)
        live = _collect_p2pool_live_stats_sync()
        mining = live.get("mining") or {}
        if isinstance(data.get("pool"), dict):
            live_lb = mining.get("leaderboard")
            data["pool"]["status"] = snap["overall_status"]
            data["pool"]["hashrate"] = float(snap["hashrate_hps"])
            data["pool"]["hashrate_verified"] = bool(snap["hashrate_verified"])
            data["pool"]["cluster_capacity_hashrate"] = float(mining.get("cluster_capacity_hps") or snap["hashrate_hps"])
            data["pool"]["workers_connected"] = int(snap["live_workers"]["connected_count"])
            if isinstance(live_lb, list):
                data["pool"]["miners_count"] = len(live_lb)
            data["mining_snapshot"] = snap
    except Exception as exc:
        logger.debug("llms.txt lightning block skipped: %s", exc)
    return JSONResponse(content=data)



app.include_router(status_router)
app.include_router(control_router)
app.include_router(product_router)
app.include_router(catalog_router)
app.include_router(economy_router)
# Phase 3 — Solana-native payment & reconciliation (read-only blockchain observation)
app.include_router(payment_router)
# Phase R1 — logical replication (operator-gated)
app.include_router(replication_router)
# Phase R2B — company governance (health, decisions, remittance)
app.include_router(business_router)
# Phase R2C — Conway Compute Credits (devnet-sim fuel)
app.include_router(credits_router)
app.include_router(x402_router)
app.include_router(storefront_api_router)
# Phase M1 — memecoin intelligence (read-only analysis)
app.include_router(memecoins_router)
# Phase M2.5-B — trading proposal human-approval queue (STAGE-ONLY)
app.include_router(trading_router)
# Phase 5 — multi-wallet registry (public keys only) + role-aware access
app.include_router(wallets_router)
# Phase M3 — Pump.fun autonomous livestream engine
app.include_router(livestream_router)
# Phase COMMUNITY — agent builds its own community (social posts, digest, bots)
app.include_router(community_router)

# Phase SIGHT — Solana Ecosystem Sight: agent sees the WHOLE on-chain Solana world
app.include_router(ecosystem_router)
# Dashboard helpers — balance history chart + radar summary (read-only)
app.include_router(dashboard_router)

# 2. Control routes
# Registered through api.routes_control

# 3. Tasks API
app.include_router(tasks_router)

# 4. Financial & Approval Queue API
app.include_router(transactions_router)

# 5. Audit Decision Logs API
app.include_router(audit_logs_router)

# 6. Admin & Demo API
app.include_router(admin_demo_router)

# 7. Cognitive IQ & Memory Metrics API (Phase COGN-01)
app.include_router(cognitive_router)

# 8. Machine Onboarding & P2Pool Quittance API
from miner_onboarding import miner_router
app.include_router(miner_router)

# 9. Cognitive Reasoning Index (Adaptive CAT + OpenAPI + Calibration)
from api.routes_cognitive_index import router as cognitive_index_router
app.include_router(cognitive_index_router)

# 10. Conway Sovereign City (Telegram Mini App + Live City State)
from api.routes_city import router as city_router
app.include_router(city_router)

# 11. Autonomous x402 Intelligence Services API (Cyber Defense + Founder Intelligence)
from api.routes_agent_services import router as agent_services_router
app.include_router(agent_services_router)

# 12. Solana Top-1000 Memecoin & Pump.fun Trader Intelligence + SPL Airdrop Engine
from api.routes_airdrop import router as airdrop_router
app.include_router(airdrop_router)

# 13. Non-custodial Solana Actions / Blinks manifest & transaction builder
from api.routes_actions import router as actions_router
app.include_router(actions_router)

# 14. Canonical Single Source of Truth (/facts, /verified, /api/facts)
from api.routes_facts import router as facts_router
app.include_router(facts_router)

from api.routes_mining_proof import router as mining_proof_router
app.include_router(mining_proof_router)

from api.routes_flagship_try import router as flagship_try_router
from api.routes_mint_verdict import router as mint_verdict_router
from api.routes_vault import router as vault_router
app.include_router(flagship_try_router)
app.include_router(mint_verdict_router)
app.include_router(vault_router)
try:
    from payment_service.lightning_receipts import trigger_prewarm_refill as _prewarm_ln
    _prewarm_ln(0.05)
except Exception as _ln_exc:
    logger.debug("Startup Lightning BOLT11 prewarm skipped: %s", _ln_exc)
try:
    from economic_core.pump_creator_rewards import start_creator_rewards_watcher_daemon as _start_crw
    _start_crw(1800.0)
except Exception as _crw_exc:
    logger.debug("Startup Creator Rewards watcher skipped: %s", _crw_exc)

if os.getenv("TEST_ENV", "").strip().lower() != "true":
    import threading as _warm_threading

    def _warm_quote_and_facts_caches() -> None:
        try:
            import payment_service.x402_exact as _xe_warm
            if _xe_warm.facilitator_url():
                _xe_warm.fee_payer()
        except Exception as _we1:
            logger.debug("Startup fee_payer warm skipped: %s", _we1)
        try:
            from api.routes_facts import _get_cached_facts_bundle as _warm_facts
            _warm_facts()
        except Exception as _we2:
            logger.debug("Startup facts SWR warm skipped: %s", _we2)

    _warm_threading.Thread(target=_warm_quote_and_facts_caches, daemon=True, name="startup-cache-warm").start()

from api.routes_passport_v2 import router as passport_v2_router
app.include_router(passport_v2_router)

from api.routes_marketplace import router as marketplace_router
app.include_router(marketplace_router)

# All inline routes have been modularized and extracted to their respective api/routes_*.py files.

# Backward-compat re-export: some tests import this from main.
from api.routes_tasks import resume_task_after_approval_impl as _resume_task_after_approval_impl  # noqa: F401

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
