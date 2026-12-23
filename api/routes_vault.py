"""Public Cofre do Cartório (/vault) transparency page and /api/vault/status API."""
from __future__ import annotations

import html
from typing import Any, Dict

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from economic_core.institutional_liquidity_sync import get_cartorio_vault_snapshot

router = APIRouter(tags=["vault"])


def _e(val: Any) -> str:
    return html.escape(str(val if val is not None else "n/a"))


def _fmt_bal(val: Any, suffix: str = "") -> str:
    if val is None:
        return "RPC unavailable"
    try:
        return f"{float(val):,.6f}{suffix}"
    except Exception:
        return _e(val)


@router.get("/api/vault/status")
def api_vault_status() -> Dict[str, Any]:
    """Machine-readable transparency snapshot for the Cartório Vault."""
    return get_cartorio_vault_snapshot(include_onchain_balances=True, limit=50)


@router.get("/vault", response_class=HTMLResponse)
def vault_public_page() -> HTMLResponse:
    """Mobile-first public proof page for Cofre do Cartório (rule, balances, Metaplex assets, Solscan ledger)."""
    v = get_cartorio_vault_snapshot(include_onchain_balances=True, limit=30)
    rule = v["rule"]
    wallets = v["wallets"]
    bal = v["balances"]
    tot = v["totals"]
    sec = v["security_controls"]
    assets = v["metaplex_assets"]
    moves = v["movements"]

    asset_rows = ""
    for a in assets:
        transfer_label = "Transferable" if a.get("transferable") else "Soulbound (non-transferable)"
        roy = f"{int(a.get('royalty_bps', 0)) / 100:.1f}%"
        asset_rows += (
            "<tr>"
            f"<td><strong>{_e(a['title'])}</strong><br/><span class='muted'>{_e(a['standard'])}</span></td>"
            f"<td>{_e(transfer_label)} · Royalty {_e(roy)}</td>"
            f"<td><code>~{_e(a['mint_rent_sol_estimate'])} SOL</code><br/><span class='muted'>{_e(a['mint_rent_disclosure'])}</span></td>"
            f"<td><a href='{_e(a['solscan_collection_url'])}' target='_blank' rel='noopener'>Solscan &#8599;</a></td>"
            "</tr>"
        )

    if moves:
        move_rows = ""
        for m in moves:
            tx_cell = (
                f"<a href='{_e(m['solscan_url'])}' target='_blank' rel='noopener'>{_e(m['tx_signature'][:10])}… &#8599;</a>"
                if m.get("solscan_url")
                else "<span class='muted'>Local ledger</span>"
            )
            move_rows += (
                "<tr>"
                f"<td>{_e(m['timestamp_utc'])}</td>"
                f"<td><code>{_e(m['movement_type'])}</code><br/><span class='muted'>{_e(m['asset_class'])}</span></td>"
                f"<td>{float(m['gross_usdc']):.4f} USDC</td>"
                f"<td><strong>{float(m['liquidity_share_usdc']):.4f} USDC</strong></td>"
                f"<td>{float(m['operational_share_usdc']):.4f} USDC</td>"
                f"<td>{tx_cell}</td>"
                "</tr>"
            )
    else:
        move_rows = (
            "<tr><td colspan='6' class='muted' style='text-align:center;padding:18px;'>"
            "No movements recorded yet — ready for the first verified external transaction."
            "</td></tr>"
        )

    sep_badge = "SEPARATED WALLET VERIFIED" if wallets["separation_verified"] else "WARNING: NOT SEPARATED"
    sep_color = "#22c55e" if wallets["separation_verified"] else "#ef4444"

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Conway Notary Vault — Public Liquidity &amp; Ledger Proofs</title>
<style>
  :root {{ --bg:#070b14; --card:#0f172a; --line:#1e293b; --txt:#e2e8f0; --muted:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--txt); line-height:1.5; }}
  .wrap {{ max-width:980px; margin:0 auto; padding:20px 16px 48px; }}
  header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; border-bottom:1px solid var(--line); padding-bottom:16px; margin-bottom:20px; }}
  h1 {{ margin:0; font-size:1.5rem; }}
  .badge {{ display:inline-block; padding:4px 10px; border-radius:999px; font-size:0.78rem; font-weight:700; background:rgba(56,189,248,0.14); color:var(--accent); border:1px solid rgba(56,189,248,0.35); }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:12px; margin-bottom:20px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px 16px; margin-bottom:16px; }}
  .k {{ font-size:0.75rem; text-transform:uppercase; letter-spacing:0.06em; color:var(--muted); }}
  .v {{ font-size:1.25rem; font-weight:700; margin-top:4px; word-break:break-word; overflow-wrap:anywhere; }}
  .muted {{ color:var(--muted); font-size:0.86rem; word-break:break-word; overflow-wrap:anywhere; line-height:1.45; }}
  a {{ color:var(--accent); text-decoration:none; }}
  a:hover {{ text-decoration:underline; }}
  table {{ width:100%; border-collapse:collapse; font-size:0.88rem; }}
  th, td {{ text-align:left; padding:10px 8px; border-bottom:1px solid var(--line); vertical-align:top; }}
  th {{ color:var(--muted); font-weight:600; font-size:0.78rem; text-transform:uppercase; }}
  .table-wrap {{ overflow-x:auto; }}
  code {{ background:#1e293b; padding:2px 6px; border-radius:6px; font-size:0.82rem; }}
  .disclaimer {{ border-left:3px solid var(--warn); background:rgba(245,158,11,0.08); padding:10px 14px; border-radius:8px; font-size:0.85rem; margin-top:10px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>🏛️ Conway Notary Vault</h1>
      <div class="muted">Public liquidity allocation rule, Metaplex assets, and verifiable on-chain ledger.</div>
    </div>
    <div>
      <span class="badge">{_e(v['status'])}</span>
      <span class="badge" style="color:{sep_color};border-color:{sep_color};">{sep_badge}</span>
    </div>
  </header>

  <section class="grid">
    <div class="card">
      <div class="k">Fixed Public Split Rule</div>
      <div class="v">{_e(rule['liquidity_pct'])}% Liquidity / {_e(rule['operational_pct'])}% Operations</div>
      <div class="muted">Official pair: {_e(rule['official_dex'])} · <a href="{_e(rule['dexscreener_url'])}" target="_blank" rel="noopener">DexScreener &#8599;</a></div>
    </div>
    <div class="card">
      <div class="k">Vault On-Chain Balances</div>
      <div class="v">{_fmt_bal(bal['usdc_balance'], ' USDC')}</div>
      <div class="muted">{_fmt_bal(bal['sol_balance'], ' SOL')} · {_fmt_bal(bal['conway_sol_balance'], ' $Conway-Sol')}</div>
    </div>
    <div class="card">
      <div class="k">Inflows &amp; LP Allocation (USDC)</div>
      <div class="v">{float(tot['liquidity_allocated_usdc']):.4f} USDC LP</div>
      <div class="muted">{_e(tot['sales_recorded'])} sales · {_e(tot.get('creator_rewards_recorded', 0))} creator rewards · {float(tot['gross_usdc_recorded']):.4f} USDC gross · Pending LP: {float(tot['pending_lp_allocation_usdc']):.4f} USDC ({_e(tot.get('lp_execution_status', 'PENDING'))})</div>
    </div>
    <div class="card">
      <div class="k">Security &amp; Custody</div>
      <div class="v">Non-Custodial</div>
      <div class="muted">Internal caps: {_e(sec['max_autonomous_tx_usdc'])} USDC/tx · {_e(sec['max_hourly_usdc'])} USDC/hr · {_e(sec['max_daily_usdc'])} USDC/day · Movement alerts enabled</div>
    </div>
  </section>

  <section class="card">
    <div class="k">Separated Wallets (Verifiable on Solscan)</div>
    <p style="margin:8px 0 4px;">
      <strong>Notary Vault Wallet:</strong>
      <code>{_e(wallets['vault_wallet'])}</code> ·
      <a href="{_e(wallets['vault_solscan_url'])}" target="_blank" rel="noopener">View on Solscan &#8599;</a>
    </p>
    <p style="margin:4px 0 0;" class="muted">
      <strong>Operational Wallet (x402):</strong>
      <code>{_e(wallets['operational_wallet'])}</code> ·
      <a href="{_e(wallets['operational_solscan_url'])}" target="_blank" rel="noopener">View on Solscan &#8599;</a>
    </p>
    <div class="disclaimer">
      <strong>Mandatory Disclosure:</strong> {_e(rule['disclaimer'])}
      Conway never stores client private keys (<code>client_key_custody: false</code>).
    </div>
  </section>

  <section class="card">
    <div class="k" style="margin-bottom:8px;">Metaplex Assets on Solana — Mint Rent Disclosed Before Purchase</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Asset</th><th>Rule</th><th>Mint Rent &amp; Payer</th><th>Collection</th></tr></thead>
        <tbody>{asset_rows}</tbody>
      </table>
    </div>
  </section>

  <section class="card">
    <div class="k" style="margin-bottom:8px;">Notary Vault Movements (Public Ledger)</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>UTC</th><th>Type / Asset</th><th>Gross</th><th>30% LP</th><th>70% Op</th><th>Proof</th></tr></thead>
        <tbody>{move_rows}</tbody>
      </table>
    </div>
  </section>

  <footer class="muted" style="text-align:center;margin-top:24px;">
    <a href="/">Home</a> · <a href="/verdict">/verdict</a> · <a href="/city">/city</a> ·
    <a href="/api/facts">/api/facts</a> · <a href="/api/vault/status">/api/vault/status</a> ·
    <a href="/api/cartorio/ledger">/api/cartorio/ledger</a>
  </footer>
</div>
</body>
</html>"""
    return HTMLResponse(content=page, status_code=200)

