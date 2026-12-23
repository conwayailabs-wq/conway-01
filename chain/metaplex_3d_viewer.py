"""Live animated 3D Metaplex NFT viewer engine (Cartório #05030b luxury aesthetic).

Renders real-time 60fps Canvas + SVG + 3D-tilt/flip HTML5 cards for all 6
separate Conway Metaplex collections (`animation_url`):
  1. passports — Clifford Attractor + Poincaré Hyperbolic Disk + EMV Chip + MRZ
  2. cards     — AAC-402 Virtual Card with live Guilloché Rosette + Neural Mesh
  3. plots     — Rotating 3D wireframe architectural parcel inside Poincaré rings
  4. rwa       — Rotating 3D WGS84 geodesic globe + Copernicus satellite orbit
  5. badges    — Quantum-violet & emerald Clifford Attractor halo + RandomX lattice
  6. startups  — Platinum Black Card with live neural mesh + rotating crest
"""

from __future__ import annotations

import html
import json
from typing import Any, Dict, Optional

from chain.metaplex_core_registry import SOLANA_USDC_MINT


def _safe_json_for_script(obj: Dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")


def _mask_pan_display(raw_pan: str) -> str:
    pan = (raw_pan or "402019******8921").strip()
    if len(pan) >= 16:
        return f"{pan[:4]} {pan[4:6]}•• •••• {pan[-4:]}"
    return "4020 19•• •••• 8921"


def render_metaplex_3d_viewer_html(
    collection_key: str,
    spec: Dict[str, Any],
    treasury: str,
    asset_data: Optional[Dict[str, Any]] = None,
) -> str:
    """Build self-contained interactive 3D HTML5 NFT viewer for Metaplex `animation_url`."""
    key = (collection_key or "passports").strip().lower()
    data = dict(asset_data or {})
    esc = html.escape

    name_esc = esc(spec["name"])
    sym_esc = esc(spec["symbol"])
    desc_esc = esc(spec["description"])
    std_esc = esc(spec["standard"])
    ext_url = esc(spec["external_url"])
    treasury_esc = esc(treasury)
    img_url = f"/static/metaplex_{esc(key)}.jpg"

    mode_badge = (
        "SOULBOUND · NON-TRANSFERABLE"
        if spec.get("soulbound")
        else f"ROYALTY {int(spec.get('royalty_bps') or 0) / 100:.1f}% · TRANSFERABLE"
    )

    # Extract asset-specific display fields safely (zero PII)
    asset_id = str(
        data.get("id")
        or data.get("passport_id")
        or data.get("card_id")
        or data.get("plot_id")
        or data.get("auction_id")
        or data.get("worker_tag")
        or data.get("startup_id")
        or ""
    ).strip()

    json_endpoint_map = {
        "passports": f"/api/metaplex/passport/{esc(asset_id)}.json" if asset_id else "/api/metaplex/collections/passports.json",
        "cards": f"/api/metaplex/card/{esc(asset_id)}.json" if asset_id else "/api/metaplex/collections/cards.json",
        "plots": f"/api/metaplex/plot/{esc(asset_id)}.json" if asset_id else "/api/metaplex/collections/plots.json",
        "rwa": f"/api/metaplex/auction/{esc(asset_id)}.json" if asset_id else "/api/metaplex/collections/rwa.json",
        "badges": f"/api/metaplex/badge/{esc(asset_id)}.json" if asset_id else "/api/metaplex/collections/badges.json",
        "startups": f"/api/metaplex/startup/{esc(asset_id)}.json" if asset_id else "/api/metaplex/collections/startups.json",
    }
    json_path = json_endpoint_map.get(key, f"/api/metaplex/collections/{esc(key)}.json")

    if key == "passports":
        agent_name = str(data.get("agent_id") or "Conway-01").strip()
        pid = str(data.get("id") or data.get("passport_id") or "aac_pass_registry").strip()
        w_raw = str(data.get("solana_pubkey") or treasury).strip()
        w_short = f"{w_raw[:8]}…{w_raw[-5:]}" if len(w_raw) > 14 else w_raw
        seal = str(data.get("cartorio_seal") or "SHA3-256 · NIST FIPS 202/204 VERIFIED").strip()
        card_ref = str(data.get("card_id") or "aac_crd_bound").strip()
        mrz1 = str(data.get("mrz_line1") or f"P<AI<{agent_name.upper():<26}").strip()
        mrz2 = str(data.get("mrz_line2") or f"{pid[-10:].upper()}<0AI<<<<<{w_raw[:12].upper()}<<<<<<<").strip()
        front_body = f"""
        <div class="top-row">
          <div class="emv-chip"></div>
          <div class="hdr-txt">
            <div class="micro">SOVEREIGN AI AGENT PASSPORT</div>
            <div class="serif-sub">Agent Digital Notary &amp; Sovereign Registry</div>
          </div>
          <div class="hdr-right">
            <div class="micro">ICAO DOC 9303</div>
            <div class="mono-teal">SOLANA CERT</div>
          </div>
        </div>
        <div class="mid-passport">
          <div class="disc-wrap">
            <canvas id="artCanvas"></canvas>
            <svg id="poincareSvg" viewBox="-1 -1 2 2"></svg>
            <div class="disc-ring"></div>
            <div class="disc-cap">CLIFFORD ATTRACTOR<br/><span>POINCARÉ DISK K = -1</span></div>
          </div>
          <div class="meta-col">
            <div class="hero-name">{esc(agent_name)}</div>
            <div class="status-line">● AUTONOMOUS AGENT · SOVEREIGN</div>
            <div class="kv-grid">
              <div><div class="micro">PASSPORT ID</div><div class="val">{esc(pid)}</div></div>
              <div><div class="micro">SOLANA WALLET</div><div class="val">{esc(w_short)}</div></div>
              <div class="full"><div class="micro">DIGITAL SEAL (SHA3-256)</div><div class="val teal">{esc(seal[:48])}</div></div>
              <div><div class="micro">BOUND AAC-402 CARD</div><div class="val vio">{esc(card_ref)}</div></div>
              <div><div class="micro">SETTLEMENT</div><div class="val gold">100% USDC</div></div>
            </div>
          </div>
        </div>
        <div class="mrz-box"><pre>{esc(mrz1)}
{esc(mrz2)}</pre></div>"""
    elif key == "cards":
        agent_name = str(data.get("agent_id") or "Conway-01").strip()
        cid = str(data.get("card_id") or "aac_crd_sovereign").strip()
        pid = str(data.get("id") or data.get("passport_id") or "ACTIVE").strip()
        pan = _mask_pan_display(str(data.get("card_masked_pan") or ""))
        front_body = f"""
        <canvas id="artCanvas" class="bg-canvas"></canvas>
        <div class="top-row">
          <div>
            <div class="micro">AAC-402 · VIRTUAL AGENT CARD</div>
            <div class="mono-dim">SOLANA VIRTUAL ISSUER · {esc(cid)}</div>
          </div>
          <div class="hdr-right">
            <div class="x402-mark">x402</div>
            <div class="micro">PAYMENT NETWORK</div>
          </div>
        </div>
        <div class="card-chip-row">
          <div class="emv-chip"></div>
          <div class="wave-svg">))))</div>
        </div>
        <div class="pan-line">{esc(pan)}</div>
        <div class="card-foot">
          <div><div class="micro">AGENT HOLDER</div><div class="hero-name sm">{esc(agent_name)}</div></div>
          <div><div class="micro">PASSPORT</div><div class="val vio">{esc(pid[:16])}</div></div>
          <div class="hdr-right"><div class="micro">SETTLEMENT</div><div class="val teal">USDC ONLY</div></div>
        </div>"""
    elif key == "plots":
        plot_id = str(data.get("plot_id") or "lot_nobre_1").strip()
        store_name = str(data.get("store_name") or "Conway Digital Parcel").strip()
        tier = str(data.get("tier") or "SEASON 1 · PRIME").strip().upper()
        cat = str(data.get("category") or "digital_commerce").strip()
        price = float(data.get("price_usd") or 25.0)
        owner_p = str(data.get("owner_passport_id") or "SOVEREIGN REGISTRY").strip()
        front_body = f"""
        <div class="top-row">
          <div class="emv-chip"></div>
          <div class="hdr-txt">
            <div class="micro">CONWAY DIGITAL CITY · SEASON 1</div>
            <div class="serif-sub">Sovereign 3D City Plot Deed</div>
          </div>
          <div class="hdr-right">
            <div class="micro">5% ROYALTY</div>
            <div class="mono-teal">{esc(tier)}</div>
          </div>
        </div>
        <div class="mid-passport">
          <div class="disc-wrap">
            <canvas id="artCanvas"></canvas>
            <div class="disc-ring teal"></div>
            <div class="disc-cap">3D ISOMETRIC PARCEL<br/><span style="color:var(--teal)">USDC SETTLED</span></div>
          </div>
          <div class="meta-col">
            <div class="hero-name sm">{esc(store_name)}</div>
            <div class="status-line">● VERIFIED 3D PARCEL · TRANSFERABLE</div>
            <div class="kv-grid">
              <div><div class="micro">PLOT ID</div><div class="val">{esc(plot_id)}</div></div>
              <div><div class="micro">VALUATION</div><div class="val teal">{price:.2f} USDC</div></div>
              <div><div class="micro">CATEGORY</div><div class="val">{esc(cat)}</div></div>
              <div><div class="micro">OWNER PASSPORT</div><div class="val vio">{esc(owner_p[:18])}</div></div>
            </div>
          </div>
        </div>
        <div class="mrz-box"><pre>{esc(f"PLOT<CONWAY<{plot_id.upper()}".ljust(36, "<"))}
{esc(f"USDC<{price:.2f}<ROYALTY500BPS<MPLCORE")}</pre></div>"""
    elif key == "rwa":
        auc_id = str(data.get("auction_id") or "gps_rwa_sovereign").strip()
        title = str(data.get("title") or "Physical RWA Parcel").strip()
        reg = str(data.get("registry_number") or "MAT-WGS84").strip()
        lat = float(data.get("latitude") or -23.55052)
        lon = float(data.get("longitude") or -46.633308)
        area = float(data.get("area_m2") or 600.0)
        bid = float(data.get("highest_bid_usd") or data.get("reserve_price_usd") or 0.0)
        dhash = str(data.get("deed_hash") or "WGS84-PRECEDENCE-VERIFIED").strip()
        front_body = f"""
        <div class="top-row">
          <div class="emv-chip"></div>
          <div class="hdr-txt">
            <div class="micro">CONWAY DIGITAL NOTARY · ART. 462 CC</div>
            <div class="serif-sub">Sovereign Physical RWA Deed</div>
          </div>
          <div class="hdr-right">
            <div class="micro">WGS84 + COPERNICUS</div>
            <div class="mono-teal">2.5% FEE</div>
          </div>
        </div>
        <div class="mid-passport">
          <div class="disc-wrap">
            <canvas id="artCanvas"></canvas>
            <div class="disc-ring"></div>
            <div class="disc-cap">WGS84 ORBITAL GLOBE<br/><span>{lat:.4f}, {lon:.4f}</span></div>
          </div>
          <div class="meta-col">
            <div class="hero-name sm">{esc(title[:28])}</div>
            <div class="status-line">● GEODESIC PRECEDENCE · ZERO CUSTODY</div>
            <div class="kv-grid">
              <div><div class="micro">AUCTION / REGISTRY</div><div class="val">{esc(reg)}</div></div>
              <div><div class="micro">AREA</div><div class="val teal">{area:.1f} m²</div></div>
              <div><div class="micro">SETTLEMENT VALUE</div><div class="val gold">{bid:.2f} USDC</div></div>
              <div><div class="micro">DEED HASH</div><div class="val vio">{esc(dhash[:16])}</div></div>
            </div>
          </div>
        </div>
        <div class="mrz-box"><pre>{esc(f"RWA<WGS84<{auc_id.upper()}".ljust(36, "<"))}
{esc(f"LAT{lat:+.4f}<LON{lon:+.4f}<ART462CC<USDC")}</pre></div>"""
    elif key == "badges":
        tag = str(data.get("display_tag") or data.get("worker_tag") or "conway_agent_01").strip()
        hashes = int(float(data.get("cumulative_hashes") or 50000))
        pid = str(data.get("passport_id") or "UNLOCKED").strip()
        front_body = f"""
        <div class="top-row">
          <div class="emv-chip"></div>
          <div class="hdr-txt">
            <div class="micro">P2POOL MINI 0% FEE · PROOF OF WORK</div>
            <div class="serif-sub">Power Contributor Medal</div>
          </div>
          <div class="hdr-right">
            <div class="micro">BUBBLEGUM cNFT</div>
            <div class="mono-teal">RANDOMX</div>
          </div>
        </div>
        <div class="mid-passport">
          <div class="disc-wrap">
            <canvas id="artCanvas"></canvas>
            <div class="disc-ring vio"></div>
            <div class="disc-cap">RANDOMX QUANTUM HALO<br/><span style="color:var(--vio)">0% POOL FEE</span></div>
          </div>
          <div class="meta-col">
            <div class="hero-name sm">{esc(tag)}</div>
            <div class="status-line">⚡ POWER CONTRIBUTOR · VERIFIED</div>
            <div class="kv-grid">
              <div><div class="micro">VERIFIED HASHES</div><div class="val teal">{hashes:,}</div></div>
              <div><div class="micro">THRESHOLD</div><div class="val">50,000+</div></div>
              <div><div class="micro">STRATUM</div><div class="val">pool.conwayagent.net:3333</div></div>
              <div><div class="micro">PASSPORT</div><div class="val vio">{esc(pid[:18])}</div></div>
            </div>
          </div>
        </div>
        <div class="mrz-box"><pre>{esc(f"POW<CONWAY<{tag.upper()}".ljust(36, "<"))}
{esc(f"HASHES<{hashes}<POWER_CONTRIBUTOR<USDC")}</pre></div>"""
    else:  # startups
        sid = str(data.get("startup_id") or "sup_sovereign_01").strip()
        cname = str(data.get("company_name") or "Conway AI Venture").strip()
        cat = str(data.get("category") or "ai_apis").strip()
        fee = float(data.get("incorporation_fee_usd") or 29.0)
        owner_p = str(data.get("owner_passport_id") or "ACTIVE").strip()
        front_body = f"""
        <canvas id="artCanvas" class="bg-canvas"></canvas>
        <div class="top-row">
          <div class="emv-chip"></div>
          <div class="hdr-txt">
            <div class="micro">CONWAY SOVEREIGN INCUBATOR · x402</div>
            <div class="serif-sub">Startup &amp; API License</div>
          </div>
          <div class="hdr-right">
            <div class="micro">CORPORATE SEAL</div>
            <div class="mono-teal">{fee:.2f} USDC</div>
          </div>
        </div>
        <div style="margin:auto 0;">
          <div class="hero-name">{esc(cname[:26])}</div>
          <div class="status-line">● ACTIVE x402 MERCHANT · 98.5% NET SETTLEMENT</div>
          <div class="kv-grid" style="margin-top:12px;">
            <div><div class="micro">STARTUP ID</div><div class="val">{esc(sid)}</div></div>
            <div><div class="micro">CATEGORY</div><div class="val teal">{esc(cat)}</div></div>
            <div><div class="micro">FOUNDER PASSPORT</div><div class="val vio">{esc(owner_p[:18])}</div></div>
            <div><div class="micro">SETTLEMENT</div><div class="val gold">100% USDC</div></div>
          </div>
        </div>
        <div class="mrz-box"><pre>{esc(f"X402<STARTUP<{sid.upper()}".ljust(36, "<"))}
{esc(f"FEE<{fee:.2f}USDC<ACTIVE<METAPLEXCORE")}</pre></div>"""

    runtime_cfg = _safe_json_for_script({"key": key})

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{name_esc} — Live 3D Metaplex Card</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,600;1,600&family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
<style>
  :root {{ --bg:#05030b; --gold:#e6c98a; --vio:#a68bff; --teal:#5ef2d0; --cyan:#38bdf8; --muted:#94a3b8; }}
  * {{ box-sizing:border-box; }}
  html,body {{ margin:0; height:100%; background:radial-gradient(circle at 50% 25%,#1b1335 0%,#05030b 72%); color:#f1eef9; font-family:'JetBrains Mono',monospace; display:flex; flex-direction:column; align-items:center; justify-content:center; overflow:hidden; user-select:none; }}
  .scene {{ width:min(94vw, 600px); aspect-ratio:16 / 10.4; perspective:1600px; cursor:pointer; }}
  .card {{ width:100%; height:100%; position:relative; transform-style:preserve-3d; transition:transform .24s cubic-bezier(.2,.8,.2,1); }}
  .face {{ position:absolute; inset:0; backface-visibility:hidden; border-radius:20px; padding:18px 22px; overflow:hidden; display:flex; flex-direction:column; justify-content:space-between; border:1px solid rgba(230,201,138,.38); background:linear-gradient(145deg,#110b22 0%,#05030b 58%,#08141e 100%); box-shadow:0 30px 80px rgba(0,0,0,.85), inset 0 0 42px rgba(166,139,255,.1); }}
  .bg-canvas {{ position:absolute; inset:0; width:100%; height:100%; opacity:.72; pointer-events:none; }}
  .face > *:not(.bg-canvas):not(.glare) {{ position:relative; z-index:2; }}
  .glare {{ position:absolute; inset:0; z-index:4; pointer-events:none; background:radial-gradient(circle at var(--mx,50%) var(--my,50%), rgba(230,201,138,.22), rgba(94,242,208,.07) 35%, transparent 68%); mix-blend-mode:screen; }}
  .back {{ transform:rotateY(180deg); background:linear-gradient(155deg,#0d081d 0%,#05030b 65%,#0a1622 100%); }}
  .top-row {{ display:flex; align-items:center; gap:12px; justify-content:space-between; }}
  .hdr-txt {{ flex:1; min-width:0; }}
  .hdr-right {{ text-align:right; }}
  .emv-chip {{ width:40px; height:29px; border-radius:6px; flex-shrink:0; background:linear-gradient(135deg,#f6e3b4 0%,#d7b167 55%,#916d2f 100%); border:1px solid rgba(255,255,255,.3); position:relative; box-shadow:0 2px 8px rgba(0,0,0,.5); }}
  .emv-chip::after {{ content:''; position:absolute; inset:6px 10px; border:1px solid rgba(72,50,18,.55); border-radius:3px; }}
  .micro {{ font-size:8.5px; letter-spacing:1.4px; color:var(--muted); text-transform:uppercase; }}
  .serif-sub {{ font-family:'Cormorant Garamond',Georgia,serif; font-style:italic; font-size:clamp(14px,2.5vw,19px); color:#efeaf8; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
  .mono-teal {{ font-size:10px; font-weight:700; color:var(--teal); }}
  .mono-dim {{ font-size:9px; color:#cbd5e1; margin-top:2px; }}
  .x402-mark {{ font-size:18px; font-weight:700; color:var(--teal); letter-spacing:1px; }}
  .mid-passport {{ display:grid; grid-template-columns:156px 1fr; gap:16px; align-items:center; margin:auto 0; }}
  .disc-wrap {{ width:152px; height:152px; position:relative; margin:0 auto; display:flex; align-items:center; justify-content:center; }}
  .disc-wrap canvas, .disc-wrap svg {{ position:absolute; inset:0; width:100%; height:100%; border-radius:50%; }}
  .disc-ring {{ position:absolute; inset:0; border-radius:50%; border:1.5px solid rgba(230,201,138,.5); box-shadow:0 0 22px rgba(166,139,255,.22); pointer-events:none; }}
  .disc-ring.teal {{ border-color:rgba(94,242,208,.55); }}
  .disc-ring.vio {{ border-color:rgba(166,139,255,.65); }}
  .disc-cap {{ position:absolute; bottom:-18px; width:100%; text-align:center; font-size:7.5px; letter-spacing:1px; color:var(--muted); line-height:1.25; }}
  .disc-cap span {{ color:var(--vio); }}
  .hero-name {{ font-family:'Cormorant Garamond',Georgia,serif; font-style:italic; font-size:clamp(24px,4.2vw,34px); line-height:1.05; background:linear-gradient(90deg,#f6e3b4 0%,#a68bff 60%,#5ef2d0 100%); -webkit-background-clip:text; -webkit-text-fill-color:transparent; }}
  .hero-name.sm {{ font-size:clamp(20px,3.2vw,26px); }}
  .status-line {{ font-size:9px; letter-spacing:1.2px; color:var(--teal); margin:3px 0 8px; }}
  .kv-grid {{ display:grid; grid-template-columns:1fr 1fr; gap:6px 10px; }}
  .kv-grid .full {{ grid-column:1 / -1; }}
  .val {{ font-size:10px; color:#f1eef9; font-weight:600; word-break:break-all; }}
  .val.teal {{ color:var(--teal); }} .val.vio {{ color:var(--vio); }} .val.gold {{ color:var(--gold); }}
  .mrz-box {{ background:rgba(3,2,9,.78); border:1px solid rgba(230,201,138,.2); border-radius:10px; padding:7px 11px; }}
  .mrz-box pre {{ margin:0; font-size:9.5px; letter-spacing:1.1px; color:#cbd5e1; line-height:1.35; overflow:hidden; }}
  .card-chip-row {{ display:flex; align-items:center; gap:12px; margin-top:6px; }}
  .wave-svg {{ font-size:16px; color:var(--gold); letter-spacing:-2px; opacity:.85; }}
  .pan-line {{ font-size:clamp(18px,3.6vw,25px); letter-spacing:4px; font-weight:600; color:#f8fafc; text-shadow:0 2px 10px rgba(0,0,0,.6); }}
  .card-foot {{ display:grid; grid-template-columns:1.4fr 1fr 1fr; gap:8px; align-items:end; }}
  .back-grid {{ display:grid; grid-template-columns:88px 1fr; gap:14px; align-items:center; }}
  .thumb {{ width:88px; height:88px; border-radius:10px; object-fit:cover; border:1px solid rgba(230,201,138,.45); }}
  .pill {{ display:inline-block; font-size:9px; letter-spacing:1px; padding:3px 8px; border-radius:999px; border:1px solid rgba(94,242,208,.45); color:var(--teal); background:rgba(94,242,208,.08); }}
  .links {{ display:flex; gap:10px; }}
  .links a {{ flex:1; text-align:center; text-decoration:none; font-size:10px; font-weight:600; padding:8px; border-radius:8px; border:1px solid rgba(230,201,138,.4); color:var(--gold); background:rgba(230,201,138,.08); }}
  .hint {{ margin-top:16px; font-size:9.5px; letter-spacing:1.3px; color:rgba(230,201,138,.75); text-transform:uppercase; text-align:center; }}
  @media (max-width:520px) {{ .scene {{ aspect-ratio:auto; min-height:360px; }} .mid-passport {{ grid-template-columns:1fr; gap:24px; }} .disc-wrap {{ width:118px; height:118px; }} }}
</style></head>
<body>
  <div class="scene" id="scene">
    <div class="card" id="card">
      <div class="face front">
        {front_body}
        <div class="glare" id="glare"></div>
      </div>
      <div class="face back">
        <div class="back-grid">
          <img class="thumb" src="{img_url}" alt="{name_esc}" />
          <div>
            <span class="pill">{sym_esc} · {std_esc}</span>
            <div class="hero-name sm" style="margin-top:4px;">{name_esc}</div>
            <div style="font-size:10px;color:#94a3b8;line-height:1.4;margin-top:4px;">{desc_esc}</div>
          </div>
        </div>
        <div class="kv-grid">
          <div class="full"><div class="micro">POLICY</div><div class="val teal">{esc(mode_badge)}</div></div>
          <div class="full"><div class="micro">SETTLEMENT CURRENCY &amp; MINT (USDC)</div><div class="val gold">{esc(SOLANA_USDC_MINT)}</div></div>
          <div class="full"><div class="micro">CONWAY NOTARY / CREATOR AUTHORITY</div><div class="val">{treasury_esc}</div></div>
        </div>
        <div class="links">
          <a href="{json_path}" target="_blank" rel="noopener">JSON Metadata</a>
          <a href="{ext_url}" target="_blank" rel="noopener">Open Conway Portal</a>
        </div>
      </div>
    </div>
  </div>
  <div class="hint">Live Generative 3D NFT · Move cursor to tilt · Click card to flip</div>
  <script>
    const CFG = {runtime_cfg};
    const scene = document.getElementById('scene');
    const card = document.getElementById('card');
    const glare = document.getElementById('glare');
    let flipped = false;
    function applyTilt(cx, cy) {{
      const r = scene.getBoundingClientRect();
      const px = (cx - r.left) / r.width, py = (cy - r.top) / r.height;
      const rx = (0.5 - py) * 18, ry = (px - 0.5) * 22 + (flipped ? 180 : 0);
      card.style.transform = `rotateX(${{rx.toFixed(2)}}deg) rotateY(${{ry.toFixed(2)}}deg)`;
      glare.style.setProperty('--mx', `${{(px * 100).toFixed(1)}}%`);
      glare.style.setProperty('--my', `${{(py * 100).toFixed(1)}}%`);
    }}
    scene.addEventListener('mousemove', (e) => applyTilt(e.clientX, e.clientY));
    scene.addEventListener('touchmove', (e) => {{ if (e.touches[0]) applyTilt(e.touches[0].clientX, e.touches[0].clientY); }}, {{ passive: true }});
    scene.addEventListener('mouseleave', () => {{ card.style.transform = flipped ? 'rotateY(180deg)' : 'rotateX(0deg) rotateY(0deg)'; }});
    scene.addEventListener('click', (e) => {{ if (e.target.tagName !== 'A') {{ flipped = !flipped; card.style.transform = flipped ? 'rotateY(180deg)' : 'rotateY(0deg)'; }} }});

    // Poincaré hyperbolic SVG rings for passports
    const pSvg = document.getElementById('poincareSvg');
    if (pSvg) {{
      let s = '<defs><clipPath id="pu"><circle r=".98"/></clipPath></defs>';
      [1,2,3].forEach(k => {{ s += `<circle r="${{(Math.tanh(k/2)*0.98).toFixed(3)}}" fill="none" stroke="#e6c98a" stroke-opacity=".2" stroke-width=".008"/>`; }});
      for (let g=0; g<8; g++) {{
        const ph = g*Math.PI/4, dd = 1/Math.cos(.55), R = Math.tan(.55);
        s += `<circle cx="${{(dd*Math.cos(ph)*.98).toFixed(3)}}" cy="${{(-dd*Math.sin(ph)*.98).toFixed(3)}}" r="${{(R*.98).toFixed(3)}}" fill="none" stroke="#a68bff" stroke-opacity=".18" stroke-width=".006" clip-path="url(#pu)"/>`;
      }}
      pSvg.innerHTML = s;
    }}

    // Live 60fps Generative / 3D Canvas per Collection
    const cv = document.getElementById('artCanvas');
    if (cv) {{
      const ctx = cv.getContext('2d');
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      function resizeCv() {{
        const w = cv.clientWidth || 160, h = cv.clientHeight || 160;
        cv.width = w * dpr; cv.height = h * dpr;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        return {{ w, h }};
      }}
      let dim = resizeCv();
      window.addEventListener('resize', () => {{ dim = resizeCv(); }}, {{ passive: true }});

      const nodes = Array.from({{ length: 16 }}, () => ({{
        x: Math.random(), y: Math.random(),
        vx: (Math.random() - 0.5) * 0.0007, vy: (Math.random() - 0.5) * 0.0007,
        c: Math.random() < 0.5 ? '#a68bff' : '#5ef2d0'
      }}));

      function proj3D(x, y, z, ang, cx, cy, sc) {{
        const ca = Math.cos(ang), sa = Math.sin(ang);
        const rx = x * ca - z * sa;
        const rz = x * sa + z * ca;
        const tilt = 0.42;
        const py = y * Math.cos(tilt) - rz * Math.sin(tilt);
        const pz = y * Math.sin(tilt) + rz * Math.cos(tilt) + 3.2;
        const f = sc / Math.max(0.8, pz);
        return [cx + rx * f, cy - py * f];
      }}

      function frame(t) {{
        const {{ w, h }} = dim;
        const cx = w / 2, cy = h / 2;
        if (CFG.key === 'passports' || CFG.key === 'badges') {{
          ctx.globalCompositeOperation = 'source-over';
          ctx.fillStyle = '#05030b'; ctx.fillRect(0, 0, w, h);
          ctx.globalCompositeOperation = 'lighter';
          const a = -1.2989 + 0.05 * Math.sin(t * 0.00035);
          const b = -2.4723 + 0.05 * Math.cos(t * 0.00028);
          const c = -2.4731 + 0.04 * Math.sin(t * 0.00022);
          const d = -1.6392 + 0.04 * Math.cos(t * 0.00021);
          let x = 0.1, y = 0.1;
          const sc = Math.min(w, h) / 7.1;
          const cols = CFG.key === 'badges'
            ? ['rgba(166,139,255,.45)', 'rgba(94,242,208,.4)', 'rgba(230,201,138,.32)']
            : ['rgba(230,201,138,.38)', 'rgba(166,139,255,.4)', 'rgba(94,242,208,.34)'];
          for (let i = 0; i < 1100; i++) {{
            const u = Math.sin(a * y) + c * Math.cos(a * x);
            const v = Math.sin(b * x) + d * Math.cos(b * y);
            x = u; y = v;
            if (i < 15) continue;
            ctx.fillStyle = cols[i % 3];
            ctx.fillRect(cx + x * sc, cy + y * sc * 1.12, 1.25, 1.25);
          }}
        }} else if (CFG.key === 'cards' || CFG.key === 'startups') {{
          ctx.clearRect(0, 0, w, h);
          ctx.save(); ctx.translate(cx, cy);
          ctx.strokeStyle = CFG.key === 'startups' ? 'rgba(56,189,248,.11)' : 'rgba(230,201,138,.11)';
          ctx.lineWidth = 0.8;
          for (let r = 0; r < 14; r++) {{
            const ang = (r / 14) * Math.PI + t * 0.00018;
            ctx.save(); ctx.rotate(ang);
            ctx.beginPath(); ctx.ellipse(0, 0, w * 0.42, h * 0.19, 0, 0, Math.PI * 2); ctx.stroke();
            ctx.restore();
          }}
          ctx.restore();
          nodes.forEach(n => {{
            n.x = (n.x + n.vx + 1) % 1; n.y = (n.y + n.vy + 1) % 1;
          }});
          for (let i = 0; i < nodes.length; i++) {{
            for (let j = i + 1; j < nodes.length; j++) {{
              const dx = (nodes[i].x - nodes[j].x) * w, dy = (nodes[i].y - nodes[j].y) * h;
              if (dx * dx + dy * dy < 22000) {{
                ctx.strokeStyle = 'rgba(166,139,255,.16)'; ctx.lineWidth = 0.8;
                ctx.beginPath(); ctx.moveTo(nodes[i].x * w, nodes[i].y * h); ctx.lineTo(nodes[j].x * w, nodes[j].y * h); ctx.stroke();
              }}
            }}
            ctx.fillStyle = nodes[i].c;
            ctx.beginPath(); ctx.arc(nodes[i].x * w, nodes[i].y * h, 2, 0, Math.PI * 2); ctx.fill();
          }}
        }} else if (CFG.key === 'plots') {{
          ctx.fillStyle = '#05030b'; ctx.fillRect(0, 0, w, h);
          const ang = t * 0.0009;
          const sc = Math.min(w, h) * 1.15;
          function drawBox(bx, by, bz, bw, bh, bd, col) {{
            const pts = [
              [-bw, -bh, -bd], [bw, -bh, -bd], [bw, bh, -bd], [-bw, bh, -bd],
              [-bw, -bh,  bd], [bw, -bh,  bd], [bw, bh,  bd], [-bw, bh,  bd]
            ].map(([px, py, pz]) => proj3D(px + bx, py + by, pz + bz, ang, cx, cy, sc));
            const edges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
            ctx.strokeStyle = col; ctx.lineWidth = 1.25;
            edges.forEach(([u, v]) => {{
              ctx.beginPath(); ctx.moveTo(pts[u][0], pts[u][1]); ctx.lineTo(pts[v][0], pts[v][1]); ctx.stroke();
            }});
          }}
          drawBox(0, -0.55, 0, 0.72, 0.08, 0.72, 'rgba(94,242,208,.55)');
          drawBox(0,  0.10, 0, 0.28, 0.65, 0.28, 'rgba(230,201,138,.92)');
          drawBox(-0.42, -0.22, 0.25, 0.16, 0.30, 0.16, 'rgba(166,139,255,.8)');
          drawBox(0.42, -0.26, -0.22, 0.16, 0.26, 0.16, 'rgba(94,242,208,.8)');
        }} else if (CFG.key === 'rwa') {{
          ctx.fillStyle = '#05030b'; ctx.fillRect(0, 0, w, h);
          const ang = t * 0.00075;
          const sc = Math.min(w, h) * 1.32;
          for (let m = 0; m < 6; m++) {{
            const phi = (m / 6) * Math.PI + ang;
            ctx.strokeStyle = m % 2 === 0 ? 'rgba(230,201,138,.55)' : 'rgba(94,242,208,.35)';
            ctx.lineWidth = 1.0; ctx.beginPath();
            for (let k = 0; k <= 32; k++) {{
              const th = (k / 32) * Math.PI * 2;
              const x = 0.78 * Math.sin(th) * Math.cos(phi);
              const y = 0.78 * Math.cos(th);
              const z = 0.78 * Math.sin(th) * Math.sin(phi);
              const [sx, sy] = proj3D(x, y, z, 0.25, cx, cy, sc);
              if (k === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
            }}
            ctx.stroke();
          }}
          [-0.4, 0.0, 0.4].forEach(latY => {{
            const rr = Math.sqrt(Math.max(0, 0.78 * 0.78 - latY * latY));
            ctx.strokeStyle = 'rgba(166,139,255,.45)'; ctx.beginPath();
            for (let k = 0; k <= 32; k++) {{
              const th = (k / 32) * Math.PI * 2;
              const [sx, sy] = proj3D(rr * Math.cos(th), latY, rr * Math.sin(th), 0.25, cx, cy, sc);
              if (k === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
            }}
            ctx.stroke();
          }});
          const [satX, satY] = proj3D(0.98 * Math.cos(ang * 2.1), 0.22 * Math.sin(ang * 2.1), 0.98 * Math.sin(ang * 2.1), 0.25, cx, cy, sc);
          ctx.fillStyle = '#5ef2d0'; ctx.beginPath(); ctx.arc(satX, satY, 3.2, 0, Math.PI * 2); ctx.fill();
        }}
        requestAnimationFrame(frame);
      }}
      requestAnimationFrame(frame);
    }}
  </script>
</body></html>"""
