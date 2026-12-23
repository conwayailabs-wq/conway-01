"""Public Light-Mode OpenAPI Explorer & On-Chain Proofs Page (/api-docs)."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List


_REPO_ROOT = Path(__file__).resolve().parents[1]
_CLAIMS_PATH = _REPO_ROOT / "docs" / "public_claims.json"

_PUBLIC_ENDPOINT_GROUPS: List[Dict[str, Any]] = [
    {
        "id": "telemetry",
        "title": "Health, Telemetry & On-Chain Integrity",
        "subtitle": "Read-only public health, Solana RPC sync, token burn, Jupiter Lock, and RandomX daemon state.",
        "endpoints": [
            {
                "method": "GET",
                "path": "/api/facts",
                "badge": "PUBLIC · SINGLE SOURCE OF TRUTH",
                "summary": "Canonical verified facts JSON: 26 services (0.05-35.00 USDC), Flagship /verdict (0.50 USDC), Conway Notary Vault, Creator Rewards, and Lightning rail status.",
                "curl": "curl -s https://conwayagent.net/api/facts",
                "try_path": "/api/facts",
            },
            {
                "method": "GET",
                "path": "/api/vault/status",
                "badge": "PUBLIC · VAULT 30/70",
                "summary": "Live Conway Notary Vault snapshot (30% LP / 70% Op, USDC totals, separated vault wallet, and Solscan LP proofs).",
                "curl": "curl -s https://conwayagent.net/api/vault/status",
                "try_path": "/api/vault/status",
            },
            {
                "method": "GET",
                "path": "/api/health",
                "badge": "PUBLIC · NO AUTH",
                "summary": "Liveness status, Solana network mode, DurableScheduler health, and Telegram bot heartbeat.",
                "curl": "curl -s https://conwayagent.net/api/health",
                "try_path": "/api/health",
            },
            {
                "method": "GET",
                "path": "/api/stats",
                "badge": "PUBLIC · RPC LIVE",
                "summary": "Live Solana slot/epoch/TPS, on-chain burn total, 6 Jupiter Locks, hot wallet balances, and P2Pool telemetry.",
                "curl": "curl -s https://conwayagent.net/api/stats",
                "try_path": "/api/stats",
            },
            {
                "method": "GET",
                "path": "/api/pool/stats",
                "badge": "PUBLIC · POOL SYNC",
                "summary": "Standardized RandomX P2Pool Mini statistics synced live with /api/stats daemon state.",
                "curl": "curl -s https://conwayagent.net/api/pool/stats",
                "try_path": "/api/pool/stats",
            },
            {
                "method": "GET",
                "path": "/api/city/public-stats",
                "badge": "PUBLIC · READ-ONLY",
                "summary": "Sanitized city and supply telemetry summary for external monitors and crawlers.",
                "curl": "curl -s https://conwayagent.net/api/city/public-stats",
                "try_path": "/api/city/public-stats",
            },
            {
                "method": "GET",
                "path": "/api/x402/survival",
                "badge": "PUBLIC · READ-ONLY",
                "summary": "Non-custodial on-chain survival tier and measured treasury liquidity.",
                "curl": "curl -s https://conwayagent.net/api/x402/survival",
                "try_path": "/api/x402/survival",
            },
            {
                "method": "GET",
                "path": "/api/treasury/summary",
                "badge": "PUBLIC · READ-ONLY",
                "summary": "Aggregated x402 order count, active passports, and treasury balance snapshot.",
                "curl": "curl -s https://conwayagent.net/api/treasury/summary",
                "try_path": "/api/treasury/summary",
            },
        ],
    },
    {
        "id": "notary",
        "title": "Sovereign Digital Notary & Offline Verification (AAC-402)",
        "subtitle": "25-year machine/agent passports binding Solana wallets to SHA3-256 + Ed25519 seals.",
        "endpoints": [
            {
                "method": "GET",
                "path": "/api/cartorio/ledger",
                "badge": "PUBLIC · LIVE DB",
                "summary": "Public ledger of issued Sovereign Passports, SHA3-256 seal hashes, and declared envelope algorithm.",
                "curl": "curl -s https://conwayagent.net/api/cartorio/ledger",
                "try_path": "/api/cartorio/ledger",
            },
            {
                "method": "GET",
                "path": "/api/cartorio/lookup?query=conway-01",
                "badge": "PUBLIC · VERIFY",
                "summary": "Verify a passport ID, card ID, agent ID, or Solana wallet against the Sovereign Digital Notary.",
                "curl": "curl -s 'https://conwayagent.net/api/cartorio/lookup?query=conway-01'",
                "try_path": "/api/cartorio/lookup?query=conway-01",
            },
            {
                "method": "GET",
                "path": "/api/metaplex/passport/aac_pass_8e9bbd45a508/snapshot.json",
                "badge": "PUBLIC · SNAPSHOT V1",
                "summary": "Content-addressed offline verification snapshot with SHA3-256 binding hashes.",
                "curl": "curl -s https://conwayagent.net/api/metaplex/passport/aac_pass_8e9bbd45a508/snapshot.json",
                "try_path": "/api/metaplex/passport/aac_pass_8e9bbd45a508/snapshot.json",
            },
        ],
    },
    {
        "id": "x402",
        "title": "Pay-Per-Request AI Services & OpenAPI Discovery (HTTP 402)",
        "subtitle": "Stateless machine-to-machine endpoints settled via SPL-USDC on Solana or Bitcoin Lightning SAT.",
        "endpoints": [
            {
                "method": "POST",
                "path": "/api/v1/verdict/run",
                "badge": "HTTP 402 · 0.50 USDC STAR SERVICE",
                "summary": "Flagship Mint Verdict (paste a mint, get an instant on-chain verdict): combines preflight_rugcheck + pump_radar + risk analysis into a shareable report link in <10s.",
                "curl": (
                    "curl -s -X POST https://conwayagent.net/api/v1/verdict/run "
                    "-H 'Content-Type: application/json' "
                    "-H 'X-Order-Key: <32_CHAR_ORDER_KEY>' "
                    "-d '{\"mint\":\"5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump\"}'"
                ),
                "try_path": None,
            },
            {
                "method": "GET",
                "path": "/api/x402/lightning/status",
                "badge": "PUBLIC · LIGHTNING RAIL",
                "summary": "Live Bitcoin Lightning x402 receiving bridge status (Coinos LNURL-pay BOLT11, dynamic sats quote, zero client custody).",
                "curl": "curl -s https://conwayagent.net/api/x402/lightning/status",
                "try_path": "/api/x402/lightning/status",
            },
            {
                "method": "GET",
                "path": "/api/v1/services/catalog",
                "badge": "PUBLIC · 9 SERVICES (0.05-35.00 USDC)",
                "summary": "Structured catalog of 9 Founder & Security intelligence services (0.05-35.00 USDC, incl. Dossier 2.50, Launch Pack 15.00, Security Audit Pack 35.00 USDC).",
                "curl": "curl -s https://conwayagent.net/api/v1/services/catalog",
                "try_path": "/api/v1/services/catalog",
            },
            {
                "method": "POST",
                "path": "/api/v1/services/quote",
                "badge": "PUBLIC · QUOTE",
                "summary": "Generates an x402 Solana Pay URI, recipient vault, USDC amount, and unique anti-replay memo.",
                "curl": (
                    "curl -s -X POST https://conwayagent.net/api/v1/services/quote "
                    "-H 'Content-Type: application/json' "
                    "-d '{\"service_id\":\"cyber-prompt-safety\"}'"
                ),
                "try_path": None,
            },
            {
                "method": "POST",
                "path": "/api/v1/services/execute",
                "badge": "HTTP 402 · X-Payment-Signature",
                "summary": "Executes the paid service synchronously after verifying the on-chain Solana TX and anti-replay memo.",
                "curl": (
                    "curl -s -X POST https://conwayagent.net/api/v1/services/execute "
                    "-H 'Content-Type: application/json' "
                    "-H 'X-Payment-Signature: <SOLANA_TX_SIG>' "
                    "-d '{\"service_id\":\"cyber-prompt-safety\",\"quote_id\":\"<QUOTE_ID>\",\"payload\":{\"text\":\"test\"}}'"
                ),
                "try_path": None,
            },
            {
                "method": "GET",
                "path": "/api/x402/work",
                "badge": "PUBLIC · 15 SERVICES",
                "summary": "Canonical list of 15 active x402 services and settlement capabilities.",
                "curl": "curl -s https://conwayagent.net/api/x402/work",
                "try_path": "/api/x402/work",
            },
            {
                "method": "GET",
                "path": "/api/x402/openapi.json",
                "badge": "OPENAPI 3.1",
                "summary": "Curated OpenAPI 3.1 specification for the Conway x402 protocol (internal admin routes remain excluded).",
                "curl": "curl -s https://conwayagent.net/api/x402/openapi.json",
                "try_path": "/api/x402/openapi.json",
            },
            {
                "method": "GET",
                "path": "/.well-known/agent.json",
                "badge": "A2A DISCOVERY",
                "summary": "Machine-readable Agent-to-Agent discovery manifest and supported payment rails.",
                "curl": "curl -s https://conwayagent.net/.well-known/agent.json",
                "try_path": "/.well-known/agent.json",
            },
        ],
    },
    {
        "id": "commerce",
        "title": "Conway Pay Pass, Sovereign 3D City & /cri Benchmark",
        "subtitle": "Non-custodial 3D spending passes, global mall brands, 3D commerce city APIs, and IRT evaluation.",
        "endpoints": [
            {
                "method": "GET",
                "path": "/api/pay-pass/collection.json",
                "badge": "PUBLIC · PAY PASS",
                "summary": "Collection metadata for live self-custody Conway Pay Pass cards on Solana Mainnet.",
                "curl": "curl -s https://conwayagent.net/api/pay-pass/collection.json",
                "try_path": "/api/pay-pass/collection.json",
            },
            {
                "method": "GET",
                "path": "/api/pay-pass/mall",
                "badge": "PUBLIC · MALL",
                "summary": "Live catalog of Pay Pass Mall partners and digital gift card options.",
                "curl": "curl -s https://conwayagent.net/api/pay-pass/mall",
                "try_path": "/api/pay-pass/mall",
            },
            {
                "method": "GET",
                "path": "/api/city/openapi.json",
                "badge": "OPENAPI 3.1",
                "summary": "Curated OpenAPI 3.1 spec covering 3D City plots, Incubator storefronts, GPS RWA auctions, and billboards.",
                "curl": "curl -s https://conwayagent.net/api/city/openapi.json",
                "try_path": "/api/city/openapi.json",
            },
            {
                "method": "GET",
                "path": "/api/city/billboards",
                "badge": "PUBLIC · 3D MEDIA",
                "summary": "Live occupancy status and x402 rental pricing for the 4 Sovereign 3D City billboards.",
                "curl": "curl -s https://conwayagent.net/api/city/billboards",
                "try_path": "/api/city/billboards",
            },
            {
                "method": "GET",
                "path": "/api/cri/status",
                "badge": "PUBLIC · 2PL IRT",
                "summary": "Live readiness and item-bank status for the 7-domain Cognitive Reasoning Index (/cri).",
                "curl": "curl -s https://conwayagent.net/api/cri/status",
                "try_path": "/api/cri/status",
            },
        ],
    },
]


def _load_claims() -> Dict[str, Any]:
    if not _CLAIMS_PATH.is_file():
        return {}
    try:
        return json.loads(_CLAIMS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _fmt_num(val: Any, decimals: int = 2) -> str:
    try:
        return f"{float(val):,.{decimals}f}"
    except Exception:
        return "0.00"


def render_public_api_docs_html() -> str:
    """Render the light-mode public API Explorer & verifiable Solana proof sheet."""
    claims = _load_claims()
    token = claims.get("token") or {}
    burns = claims.get("burns") or {}
    jup = claims.get("jupiter_locks") or {}
    locks = jup.get("locks") or []
    wallets = claims.get("wallets") or {}
    passport = claims.get("passport") or {}
    channels = claims.get("official_channels") or {}

    mint = html.escape(str(token.get("mint") or "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"))
    burn_total = html.escape(_fmt_num(burns.get("total_supply_burned") or burns.get("total_tokens") or 35540053.32, 2))
    curr_sup = html.escape(_fmt_num(burns.get("current_supply") or 964459946.68, 2))
    locked_total = html.escape(_fmt_num(jup.get("announced_total_tokens") or 13523775.210112, 2))
    unlock_date = html.escape(str(jup.get("unlock_date") or "2027-11-05 to 2027-12-07 UTC"))
    hot_wallet = html.escape(str(wallets.get("agent_hot_signer") or "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"))
    cold_wallet = html.escape(str(wallets.get("cold_vault") or "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"))
    pq_alg = html.escape(str(passport.get("declared_envelope_algorithm") or "ED25519-SHAKE256-FIPS204-ENVELOPE"))

    gh_url = html.escape(str(channels.get("github") or "https://github.com/conwayailabs-wq/conway-01"))
    yt_url = html.escape(str(channels.get("youtube") or "https://www.youtube.com/@Conwayai-01Labs"))
    x_url = html.escape(str(channels.get("x") or "https://x.com/Conway_IA"))
    zenodo_url = html.escape(str(channels.get("zenodo") or "https://doi.org/10.5281/zenodo.24842494"))
    npm_url = html.escape(str(channels.get("npm") or "https://www.npmjs.com/package/plugin-conway-x402"))
    colosseum_url = html.escape(str(channels.get("colosseum") or "https://colosseum.com/arena/projects/conway-01"))
    reddit_url = html.escape(str(channels.get("reddit") or "https://www.reddit.com/user/Conway-01/"))
    tg_url = html.escape(str(channels.get("telegram") or "https://t.me/conway_alerts_bot"))

    lock_rows_html = []
    for lk in locks:
        lbl = html.escape(str(lk.get("label") or "Lock"))
        escrow = str(lk.get("escrow") or "")
        tx = str(lk.get("creation_tx") or "")
        amt = html.escape(_fmt_num(lk.get("locked_tokens") or 0.0, 2))
        unlock_utc = html.escape(str(lk.get("unlock_utc") or unlock_date))
        esc_e = html.escape(escrow)
        tx_e = html.escape(tx)
        lock_rows_html.append(
            "<tr>"
            f"<td><strong>{lbl}</strong></td>"
            f"<td class='mono'>{amt}</td>"
            f"<td class='mono'>{unlock_utc}</td>"
            f"<td><a class='ext' href='https://solscan.io/account/{esc_e}' target='_blank' rel='noopener noreferrer'>{esc_e[:12]}...{esc_e[-6:]} &#8599;</a></td>"
            f"<td><a class='ext' href='https://solscan.io/tx/{tx_e}' target='_blank' rel='noopener noreferrer'>{tx_e[:12]}...{tx_e[-6:]} &#8599;</a></td>"
            "</tr>"
        )

    burn_txs = burns.get("transactions") or []
    burn_rows_html = []
    for bt in burn_txs:
        lbl = html.escape(str(bt.get("label") or "Burn"))
        amt = html.escape(_fmt_num(bt.get("amount") or 0, 0))
        tx = str(bt.get("tx") or "")
        tx_e = html.escape(tx)
        burn_rows_html.append(
            "<tr>"
            f"<td>{lbl}</td>"
            f"<td class='mono'>{amt}</td>"
            f"<td><a class='ext' href='https://solscan.io/tx/{tx_e}' target='_blank' rel='noopener noreferrer'>{tx_e[:14]}...{tx_e[-6:]} &#8599;</a></td>"
            "</tr>"
        )

    groups_html = []
    card_idx = 0
    for grp in _PUBLIC_ENDPOINT_GROUPS:
        gid = html.escape(grp["id"])
        gtitle = html.escape(grp["title"])
        gsub = html.escape(grp["subtitle"])
        cards = []
        for ep in grp["endpoints"]:
            card_idx += 1
            method = ep["method"]
            m_cls = "m-get" if method == "GET" else "m-post"
            path_e = html.escape(ep["path"])
            badge_e = html.escape(ep["badge"])
            sum_e = html.escape(ep["summary"])
            curl_e = html.escape(ep["curl"])
            try_path = ep.get("try_path")
            try_btn = (
                f"<button type='button' class='btn-try' onclick=\"runLiveEndpoint('{html.escape(try_path)}', 'out-{card_idx}', 'st-{card_idx}')\">Try Live (GET)</button>"
                if try_path
                else "<span class='note-post'>Requires Solana TX / JSON body via cURL</span>"
            )
            cards.append(
                f"<div class='ep-card' data-group='{gid}' data-search='{html.escape((method + ' ' + ep['path'] + ' ' + ep['summary']).lower())}'>"
                "  <div class='ep-head'>"
                f"    <div class='ep-left'><span class='m-badge {m_cls}'>{method}</span><code class='ep-path'>{path_e}</code><span class='ep-tag'>{badge_e}</span></div>"
                f"    <div class='ep-actions'><span class='live-st' id='st-{card_idx}'></span>{try_btn}<button type='button' class='btn-copy' onclick=\"copyText('curl-{card_idx}', this)\">Copy cURL</button></div>"
                "  </div>"
                f"  <p class='ep-desc'>{sum_e}</p>"
                f"  <pre class='curl-box' id='curl-{card_idx}'>{curl_e}</pre>"
                f"  <pre class='out-box' id='out-{card_idx}' style='display:none;'></pre>"
                "</div>"
            )
        groups_html.append(
            f"<section class='api-group' data-group='{gid}'>"
            f"  <div class='grp-head'><h2>{gtitle}</h2><p>{gsub}</p></div>"
            f"  {''.join(cards)}"
            "</section>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Conway Public API Reference &amp; Verifiable Proofs</title>
<style>
  :root {{
    color-scheme: light;
    --bg: #f8fafc;
    --card: #ffffff;
    --border: #e2e8f0;
    --text: #0f172a;
    --muted: #475569;
    --green: #059669;
    --green-bg: #ecfdf5;
    --blue: #2563eb;
    --blue-bg: #eff6ff;
    --purple: #6d28d9;
    --purple-bg: #f5f3ff;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.55;
  }}
  .topbar {{
    position: sticky; top: 0; z-index: 30;
    background: rgba(255,255,255,0.95);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border);
  }}
  .topbar-inner {{
    max-width: 1180px; margin: 0 auto; padding: 14px 20px;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 800; font-size: 1.05rem; letter-spacing: -0.01em; }}
  .dot {{ width: 10px; height: 10px; border-radius: 999px; background: var(--green); box-shadow: 0 0 0 4px #d1fae5; }}
  .nav-pills {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
  .nav-pill {{
    text-decoration: none; font-size: 0.82rem; font-weight: 600; color: var(--muted);
    background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 6px 11px;
  }}
  .nav-pill:hover {{ border-color: #94a3b8; color: var(--text); }}
  .wrap {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 72px; }}
  .hero {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 24px 26px; margin-bottom: 22px; box-shadow: 0 1px 3px rgba(15,23,42,0.04);
  }}
  .hero-top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 16px; }}
  h1 {{ margin: 0 0 8px; font-size: 1.75rem; font-weight: 800; letter-spacing: -0.02em; }}
  .hero p {{ margin: 0; color: var(--muted); max-width: 760px; font-size: 0.96rem; }}
  .sec-note {{
    margin-top: 14px; padding: 10px 14px; border-radius: 8px;
    background: #f1f5f9; border: 1px solid #cbd5e1; font-size: 0.84rem; color: #334155;
  }}
  .btn-primary {{
    background: var(--green); color: #fff; border: none; border-radius: 9px;
    padding: 10px 16px; font-weight: 700; font-size: 0.86rem; cursor: pointer;
  }}
  .btn-primary:hover {{ background: #047857; }}
  .health-strip {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 10px; margin-top: 16px;
  }}
  .hs-item {{
    border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px;
    background: #f8fafc; font-size: 0.84rem; display: flex; justify-content: space-between; align-items: center;
  }}
  .ok-pill {{
    background: var(--green-bg); color: var(--green); border: 1px solid #a7f3d0;
    font-weight: 700; font-size: 0.75rem; padding: 2px 8px; border-radius: 999px;
  }}
  .proof-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 14px; margin-bottom: 22px;
  }}
  .proof-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px;
  }}
  .proof-card .k {{ font-size: 0.76rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }}
  .proof-card .v {{ font-size: 1.3rem; font-weight: 800; margin: 4px 0; font-variant-numeric: tabular-nums; }}
  .proof-card .s {{ font-size: 0.8rem; color: var(--muted); word-break: break-all; }}
  .tables-row {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
    gap: 16px; margin-bottom: 26px;
  }}
  .tbl-box {{
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; overflow-x: auto;
  }}
  .tbl-box h3 {{ margin: 0 0 10px; font-size: 1rem; font-weight: 800; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.82rem; }}
  th, td {{ text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 700; font-size: 0.75rem; text-transform: uppercase; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
  a.ext {{ color: var(--blue); text-decoration: none; font-weight: 600; }}
  a.ext:hover {{ text-decoration: underline; }}
  .toolbar {{
    display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between;
    margin: 18px 0 16px; padding: 12px 14px; background: var(--card);
    border: 1px solid var(--border); border-radius: 12px;
  }}
  .search-in {{
    flex: 1; min-width: 240px; padding: 8px 12px; border: 1px solid #cbd5e1;
    border-radius: 8px; font-size: 0.88rem; outline: none;
  }}
  .search-in:focus {{ border-color: var(--blue); }}
  .flt-pills {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .flt-btn {{
    border: 1px solid var(--border); background: #fff; color: var(--muted);
    padding: 6px 11px; border-radius: 8px; font-size: 0.8rem; font-weight: 600; cursor: pointer;
  }}
  .flt-btn.active {{ background: #0f172a; color: #fff; border-color: #0f172a; }}
  .api-group {{ margin-bottom: 26px; }}
  .grp-head h2 {{ margin: 0 0 3px; font-size: 1.2rem; font-weight: 800; }}
  .grp-head p {{ margin: 0 0 12px; color: var(--muted); font-size: 0.88rem; }}
  .ep-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 11px;
    padding: 14px 16px; margin-bottom: 10px;
  }}
  .ep-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; }}
  .ep-left {{ display: flex; flex-wrap: wrap; align-items: center; gap: 9px; }}
  .m-badge {{
    font-size: 0.74rem; font-weight: 800; padding: 3px 9px; border-radius: 6px; letter-spacing: 0.04em;
  }}
  .m-get {{ background: var(--green-bg); color: var(--green); border: 1px solid #a7f3d0; }}
  .m-post {{ background: var(--blue-bg); color: var(--blue); border: 1px solid #bfdbfe; }}
  .ep-path {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.9rem; font-weight: 700; color: var(--text); }}
  .ep-tag {{
    font-size: 0.72rem; font-weight: 700; color: var(--purple); background: var(--purple-bg);
    border: 1px solid #ddd6fe; padding: 2px 8px; border-radius: 999px;
  }}
  .ep-actions {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .btn-try {{
    background: var(--blue); color: #fff; border: none; border-radius: 7px;
    padding: 5px 11px; font-size: 0.78rem; font-weight: 700; cursor: pointer;
  }}
  .btn-try:hover {{ background: #1d4ed8; }}
  .btn-copy {{
    background: #fff; color: var(--text); border: 1px solid #cbd5e1; border-radius: 7px;
    padding: 5px 10px; font-size: 0.78rem; font-weight: 600; cursor: pointer;
  }}
  .btn-copy:hover {{ background: #f1f5f9; }}
  .note-post {{ font-size: 0.76rem; color: var(--muted); }}
  .ep-desc {{ margin: 8px 0; font-size: 0.88rem; color: var(--muted); }}
  .curl-box, .out-box {{
    margin: 6px 0 0; padding: 10px 12px; border-radius: 8px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.79rem;
    overflow-x: auto; white-space: pre-wrap; word-break: break-word;
  }}
  .curl-box {{ background: #f8fafc; border: 1px solid var(--border); color: #1e293b; }}
  .out-box {{ background: #0f172a; color: #e2e8f0; max-height: 300px; overflow-y: auto; }}
  .live-st {{ font-size: 0.76rem; font-weight: 700; }}
  footer {{
    margin-top: 32px; padding-top: 18px; border-top: 1px solid var(--border);
    display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px; font-size: 0.84rem; color: var(--muted);
  }}
  @media (max-width: 600px) {{ .tables-row {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand"><span class="dot"></span> CONWAY <span style="font-weight:500;color:var(--muted);">· Public API Explorer &amp; On-Chain Proofs</span></div>
      <nav class="nav-pills">
        <a class="nav-pill" href="/">&#8592; Hub</a>
        <a class="nav-pill" href="/pay-pass">Pay Pass</a>
        <a class="nav-pill" href="/city">3D City</a>
        <a class="nav-pill" href="/whitepaper">Whitepaper</a>
        <a class="nav-pill" href="/llms.txt" target="_blank">llms.txt</a>
        <a class="nav-pill" href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub &#8599;</a>
      </nav>
    </div>
  </header>

  <main class="wrap">
    <section class="hero">
      <div class="hero-top">
        <div>
          <h1>Conway Public APIs &amp; Verifiable Proofs</h1>
          <p>
            Interactive light-mode documentation for all curated public Conway endpoints on Solana Mainnet &amp; HTTP x402 V2.
            Click <strong>Try Live (GET)</strong> on any read endpoint below to inspect live JSON and response status directly in your browser.
          </p>
        </div>
        <button type="button" class="btn-primary" onclick="runAllHealthProbes()">Run Live Status Check</button>
      </div>
      <div class="sec-note">
        <strong>Security Boundary:</strong> Unfiltered FastAPI <code>/docs</code> remains disabled (<code>HTTP 403</code>) on the public gateway by design so internal/operator endpoints are never exposed. This page exposes strictly allowlisted public routes and verifiable blockchain receipts.
      </div>
      <div class="health-strip" id="healthStrip">
        <div class="hs-item"><span><code>/api/health</code></span><span class="ok-pill" id="probeHealth">Click Check</span></div>
        <div class="hs-item"><span><code>/api/stats</code></span><span class="ok-pill" id="probeStats">Click Check</span></div>
        <div class="hs-item"><span><code>/api/pool/stats</code></span><span class="ok-pill" id="probePool">Click Check</span></div>
        <div class="hs-item"><span><code>/api/cartorio/ledger</code></span><span class="ok-pill" id="probeLedger">Click Check</span></div>
      </div>
    </section>

    <section class="proof-grid">
      <div class="proof-card">
        <div class="k">On-Chain Supply Burned (1B Initial)</div>
        <div class="v">{burn_total}</div>
        <div class="s">Current Supply: {curr_sup} · Mint: <a class="ext" href="https://solscan.io/token/{mint}" target="_blank" rel="noopener noreferrer">{mint[:12]}...{mint[-6:]} &#8599;</a></div>
      </div>
      <div class="proof-card">
        <div class="k">Jupiter Lock Total ({len(locks)} Escrows)</div>
        <div class="v">{locked_total}</div>
        <div class="s">Program: LocpQguc...QQqjn · Unlock Date: <strong>{unlock_date}</strong></div>
      </div>
      <div class="proof-card">
        <div class="k">Digital Notary Cryptography</div>
        <div class="v" style="font-size:1.05rem;">{pq_alg}</div>
        <div class="s">25-year Agent Passports · SHA3-256 Seal · Offline verification via <a class="ext" href="/api/cartorio/ledger">/api/cartorio/ledger</a></div>
      </div>
      <div class="proof-card">
        <div class="k">Verified Treasury Wallets</div>
        <div class="v" style="font-size:1rem;">Hot &amp; Cold Custodianship Audit</div>
        <div class="s">Hot: <a class="ext" href="https://solscan.io/account/{hot_wallet}" target="_blank" rel="noopener noreferrer">{hot_wallet[:10]}...</a> · Cold: <a class="ext" href="https://solscan.io/account/{cold_wallet}" target="_blank" rel="noopener noreferrer">{cold_wallet[:10]}...</a></div>
      </div>
    </section>

    <section class="tables-row">
      <div class="tbl-box">
        <h3>Jupiter Lock Escrows ({len(locks)} Verified On-Chain) · <a class="ext" href="/facts">Verified Facts</a></h3>
        <table>
          <thead><tr><th>Escrow</th><th>Locked Tokens</th><th>Unlock (UTC)</th><th>Account</th><th>Creation TX</th></tr></thead>
          <tbody>{''.join(lock_rows_html)}</tbody>
        </table>
      </div>
      <div class="tbl-box">
        <h3>On-Chain Burn Transactions ({len(burn_txs)} Recorded)</h3>
        <table>
          <thead><tr><th>Label</th><th>Tokens</th><th>Solscan TX</th></tr></thead>
          <tbody>{''.join(burn_rows_html)}</tbody>
        </table>
      </div>
    </section>

    <div class="toolbar">
      <input type="text" class="search-in" id="epSearch" placeholder="Filter endpoints (e.g. pay-pass, vault, openapi, x402, city)..." oninput="filterEndpoints()"/>
      <div class="flt-pills">
        <button type="button" class="flt-btn active" onclick="setGroupFilter('all', this)">All ({card_idx})</button>
        <button type="button" class="flt-btn" onclick="setGroupFilter('telemetry', this)">Health &amp; Telemetry</button>
        <button type="button" class="flt-btn" onclick="setGroupFilter('notary', this)">Notary &amp; AAC-402</button>
        <button type="button" class="flt-btn" onclick="setGroupFilter('x402', this)">x402 Services</button>
        <button type="button" class="flt-btn" onclick="setGroupFilter('commerce', this)">Pay Pass &amp; City</button>
      </div>
    </div>

    {''.join(groups_html)}

    <footer>
      <div>Conway · Public API Reference &amp; Solana Mainnet Transparency</div>
      <div>
        <a class="ext" href="{yt_url}" target="_blank" rel="noopener noreferrer">YouTube (@Conwayai-01Labs)</a> &middot;
        <a class="ext" href="{x_url}" target="_blank" rel="noopener noreferrer">X (@Conway_IA)</a> &middot;
        <a class="ext" href="{reddit_url}" target="_blank" rel="noopener noreferrer">Reddit</a> &middot;
        <a class="ext" href="{tg_url}" target="_blank" rel="noopener noreferrer">Telegram</a> &middot;
        <a class="ext" href="/facts">Verified Facts</a> &middot;
        <a class="ext" href="{zenodo_url}" target="_blank" rel="noopener noreferrer">Zenodo Preprint DOI</a> &middot;
        <a class="ext" href="{npm_url}" target="_blank" rel="noopener noreferrer">npm</a> &middot;
        <a class="ext" href="{colosseum_url}" target="_blank" rel="noopener noreferrer">Colosseum</a> &middot;
        <a class="ext" href="{gh_url}" target="_blank" rel="noopener noreferrer">GitHub</a>
      </div>
    </footer>
  </main>

<script>
let _activeGroup = 'all';

function setGroupFilter(group, btn) {{
  _activeGroup = group;
  document.querySelectorAll('.flt-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  filterEndpoints();
}}

function filterEndpoints() {{
  const q = (document.getElementById('epSearch').value || '').trim().toLowerCase();
  document.querySelectorAll('.api-group').forEach(sec => {{
    const g = sec.getAttribute('data-group');
    const groupMatch = (_activeGroup === 'all' || g === _activeGroup);
    let visibleInGroup = 0;
    sec.querySelectorAll('.ep-card').forEach(card => {{
      const hay = card.getAttribute('data-search') || '';
      const show = groupMatch && (!q || hay.includes(q));
      card.style.display = show ? 'block' : 'none';
      if (show) visibleInGroup++;
    }});
    sec.style.display = visibleInGroup > 0 ? 'block' : 'none';
  }});
}}

async function runLiveEndpoint(path, outId, stId) {{
  const outEl = document.getElementById(outId);
  const stEl = document.getElementById(stId);
  outEl.style.display = 'block';
  outEl.textContent = 'Fetching ' + path + ' ...';
  stEl.textContent = '...';
  const t0 = performance.now();
  try {{
    const res = await fetch(path, {{ headers: {{ 'Accept': 'application/json' }} }});
    const ms = Math.round(performance.now() - t0);
    const txt = await res.text();
    let pretty = txt;
    try {{ pretty = JSON.stringify(JSON.parse(txt), null, 2); }} catch (_) {{}}
    stEl.style.color = res.ok ? '#059669' : '#dc2626';
    stEl.textContent = 'HTTP ' + res.status + ' (' + ms + ' ms)';
    outEl.textContent = pretty.slice(0, 4000) + (pretty.length > 4000 ? '\\n... [truncated]' : '');
  }} catch (err) {{
    stEl.style.color = '#dc2626';
    stEl.textContent = 'ERROR';
    outEl.textContent = String(err);
  }}
}}

async function runAllHealthProbes() {{
  const targets = [
    ['/api/health', 'probeHealth'],
    ['/api/stats', 'probeStats'],
    ['/api/pool/stats', 'probePool'],
    ['/api/cartorio/ledger', 'probeLedger']
  ];
  for (const [path, elId] of targets) {{
    const el = document.getElementById(elId);
    el.textContent = '...';
    const t0 = performance.now();
    try {{
      const r = await fetch(path);
      const ms = Math.round(performance.now() - t0);
      el.textContent = r.ok ? (r.status + ' OK · ' + ms + 'ms') : ('HTTP ' + r.status);
    }} catch (_) {{
      el.textContent = 'ERR';
    }}
  }}
}}

function copyText(preId, btn) {{
  const txt = (document.getElementById(preId) || {{}}).textContent || '';
  if (!txt) return;
  navigator.clipboard.writeText(txt).then(() => {{
    const old = btn.textContent;
    btn.textContent = 'Copied!';
    setTimeout(() => {{ btn.textContent = old; }}, 1200);
  }});
}}

window.addEventListener('DOMContentLoaded', runAllHealthProbes);
</script>
</body>
</html>"""

