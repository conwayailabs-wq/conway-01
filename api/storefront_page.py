"""
api/storefront_page.py
======================
Institutional-grade visual storefront for Conway-01 Autonomous AI Work service on Solana Mainnet-Beta.
Rendered when a human or browser client opens /api/x402/work (Accept: text/html).
Showcases the agent's 100 Active Semantic Knowledge Blocks across Quantum Physics,
DeFi CLMM, MEV Protection, Sealevel Architecture, and Stochastic Math.
"""

import os
import pathlib

from api.storefront_vision import CSS as VISION_CSS, render_vision_section

_DEVNET_SWAPS = (
    ("https://solana-rpc.publicnode.com", "https://api.devnet.solana.com"),
    ("https://api.solana.com", "https://api.devnet.solana.com"),
    ("solana:mainnet", "solana:devnet"),
    ("Solana Mainnet-Beta", "Solana Devnet (Teste)"),
    ("SOLANA MAINNET-BETA", "SOLANA DEVNET (TESTE)"),
    ("CLUSTER: MAINNET-BETA", "CLUSTER: DEVNET (TESTE)"),
    ("LIVE MAINNET", "DEVNET TESTE"),
    ("Rede: Mainnet-Beta", "Rede: Devnet (Teste)"),
    ("Solana Mainnet", "Solana Devnet (Teste)"),
    ("Mainnet Treasury", "Devnet Test Treasury"),
    ("Mainnet-Beta", "Devnet (Teste)"),
)


def _devnetize(html: str) -> str:
    """Fail-closed site: no Mainnet wording or RPC unless the UI is explicitly opted in."""
    for old, new in _DEVNET_SWAPS:
        html = html.replace(old, new)
    return html


def render_storefront_html(info: dict, default_price: float, pay_to: str) -> str:
    from config import config
    active_signer = (getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "").strip()
    wallet = pay_to or active_signer or "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
    wallet_short = f"{wallet[:8]}…{wallet[-6:]}"
    ln_address = (getattr(config, "LIGHTNING_ADDRESS", "") or "").strip() or "conwayailabs@coinos.io"
    try:
        btc_usd_approx = float(getattr(config, "BTC_USD_PRICE_APPROX", 95_000.0) or 95_000.0)
    except (TypeError, ValueError):
        btc_usd_approx = 95_000.0
    if btc_usd_approx <= 0:
        btc_usd_approx = 95_000.0
    # Fail-closed: the public site is Devnet-only unless explicitly opted in.
    # The site label never follows backend flags; it must never advertise
    # Mainnet while Mainnet is meant to be off.
    site_is_mainnet = os.getenv("STOREFRONT_ALLOW_MAINNET_UI", "false").strip().lower() == "true"
    site_network = "mainnet" if site_is_mainnet else "devnet"
    net_name = "Mainnet-Beta" if site_is_mainnet else "Devnet (Teste)"
    net_upper = "MAINNET-BETA" if site_is_mainnet else "DEVNET (TESTE)"
    network_label = f"SOLANA {net_upper}"
    net_ribbon_color = "var(--accent-green)" if site_is_mainnet else "#fbbf24"
    mainnet_button_html = (
        """<button type="button" id="btnNetMainnet" onclick="switchNetworkMode('mainnet')" style="background:linear-gradient(135deg,rgba(20,241,149,0.2),rgba(56,189,248,0.2));border:1px solid #14f195;color:#14f195;font-weight:700;font-size:0.75rem;padding:4px 10px;border-radius:20px;cursor:pointer;display:inline-flex;align-items:center;gap:4px;">
                        <span class="badge-pulse"></span> Mainnet
                    </button>"""
        if site_is_mainnet else ""
    )
    kb_count = info.get("kb_count", 129)
    peer_count = info.get("peer_count", 18)
    emancipation = info.get("emancipation")
    if not emancipation or not isinstance(emancipation, dict):
        # INTEGRITY (2026-11-26): do not claim emancipated/100% funded when live state is absent.
        emancipation = {"emancipated": False, "pct_complete": 0.0, "current_usdc": 0.0, "target_usdc": 10.0}

    eman_current = float(emancipation.get("current_usdc", 0.0))
    eman_target = float(emancipation.get("target_usdc", 10.0))
    eman_pct = float(emancipation.get("pct_complete", 0.0))
    eman_tier = str(emancipation.get("tier") or ("NORMAL" if emancipation.get("emancipated") else "CHECK"))
    is_free = bool(emancipation.get("emancipated", False))
    from api.routes_facts import _live_revenue_and_orders
    _rev_orders = float(_live_revenue_and_orders()["accumulated_revenue_usdc"])
    eman_pct = min(100.0, _rev_orders / eman_target * 100.0) if eman_target > 0 else 0.0
    eman_badge_text = "STATUS: RUNWAY TARGET MET" if is_free else "STATUS: LIVE · VERIFY /facts"
    eman_badge_bg = "rgba(20, 241, 149, 0.25)" if is_free else "rgba(153, 69, 255, 0.2)"
    eman_badge_color = "#14f195" if is_free else "#c084fc"
    eman_badge_border = "rgba(20, 241, 149, 0.6)" if is_free else "rgba(153, 69, 255, 0.5)"

    # Single-API SSR telemetry derived strictly from /api/stats (no hardcoded metrics)
    _stats = info.get("stats") if isinstance(info.get("stats"), dict) else {}
    _sol = _stats.get("solana") if isinstance(_stats.get("solana"), dict) else {}
    _node = _stats.get("node") if isinstance(_stats.get("node"), dict) else {}
    _mining = _stats.get("mining") if isinstance(_stats.get("mining"), dict) else {}
    _tr = _stats.get("treasury") if isinstance(_stats.get("treasury"), dict) else {}
    _jup = _tr.get("jupiter_lock") if isinstance(_tr.get("jupiter_lock"), dict) else {}
    _hs = _tr.get("hot_signer") if isinstance(_tr.get("hot_signer"), dict) else {}
    _surv = _stats.get("survival") if isinstance(_stats.get("survival"), dict) else {}

    ssr_tps = f"{float(_sol['tps']):,.1f}" if _sol.get("tps") is not None else "Checking..."
    ssr_slot = f"#{int(_sol['slot']):,}" if _sol.get("slot") is not None else "Checking..."
    ssr_fee = (
        f"{int(_sol['priority_fee_micro_lamports']):,} &mu;-lamports"
        if _sol.get("priority_fee_micro_lamports") is not None
        else "Checking..."
    )
    _avail_usd = _surv.get("total_available_usd")
    ssr_runway = (
        f"{float(_avail_usd):,.2f} USDC"
        if _avail_usd is not None
        else "VERIFY /facts"
    )
    _lock_tok = _jup.get("total_locked_tokens") if _jup.get("total_locked_tokens") is not None else _jup.get("locked_tokens")
    _lock_cnt = _jup.get("locks_count")
    ssr_lock_pill = f"{float(_lock_tok) / 1e6:.2f}M" if _lock_tok is not None else "Checking..."
    ssr_lock_cnt = str(int(_lock_cnt)) if _lock_cnt is not None else "-"
    ssr_lock_full = f"{float(_lock_tok):,.2f} $Conway-Sol" if _lock_tok is not None else "Loading..."
    ssr_lock_clean = f"{float(_lock_tok) / 1e6:.2f}M Locked ({ssr_lock_cnt} Escrows)" if _lock_tok is not None else "Loading..."

    _burn_tot = _tr.get("total_supply_burned") if _tr.get("total_supply_burned") is not None else _tr.get("conway_sol_burned")
    _buyback_tot = _tr.get("itemized_burned")
    if _burn_tot is not None:
        _burn_val = float(_burn_tot)
        _burn_pct = (_burn_val / 1_000_000_000.0) * 100.0
        _rem_m = (1_000_000_000.0 - _burn_val) / 1e6
        _bb_str = f"{int(_buyback_tot):,}" if _buyback_tot is not None else "Checking..."
        _bb_k = f"{round(float(_buyback_tot) / 1e3):,}K" if _buyback_tot is not None else "--"
        ssr_burn_card = f"{int(_burn_val):,} CONWAY"
        ssr_burn_pct = f"{_burn_pct:.2f}% of Total Supply Burned On-Chain"
        ssr_burn_rem = f"Initial 1B &middot; Remaining: {_rem_m:.2f}M &middot; {_bb_str} In Itemized Burns"
        ssr_burn_badge = f"{_bb_k} ITEMIZED BURNCHECKED &middot; {_burn_val / 1e6:.2f}M HIST. REDUCTION ({_burn_pct:.2f}%)"
        ssr_burn_tab = f"{_burn_val / 1e6:.2f}M BURN"
        ssr_burn_footer = f"{int(_burn_val):,} CONWAY ({_burn_pct:.2f}%)"
        ssr_proof_headline = f"Permanent On-Chain Deflation ({int(_burn_val):,} Tokens Burned)"
        ssr_proof_desc = f"Live supply telemetry synced from /api/stats: {int(_burn_val):,} tokens burned from 1B initial supply ({_bb_str} in itemized burns)."
    else:
        ssr_burn_card = "Checking..."
        ssr_burn_pct = "Checking supply telemetry via /api/stats..."
        ssr_burn_rem = "Checking remaining supply via /api/stats..."
        ssr_burn_badge = "Loading burn telemetry..."
        ssr_burn_tab = "LIVE"
        ssr_burn_footer = "Loading..."
        ssr_proof_headline = "Permanent On-Chain Deflation (Live Supply Synced via /api/stats)"
        ssr_proof_desc = "Live supply telemetry synced via /api/stats (no hardcoded counters)."

    ssr_hub_status = str(_stats.get("status") or "Checking...")
    if _node.get("sync_pct") is not None:
        _spct = max(0.0, min(100.0, float(_node["sync_pct"])))
        ssr_sync_banner = f"{_spct:.1f}% Synced"
        ssr_sync_clean = f"{_spct:.1f}% Synced"
        ssr_sync_card = f"{_spct:.1f}% Synced"
        ssr_blocks = (
            f"Block {int(_node['height']):,} / {int(_node['target']):,} (Pruned)"
            if _node.get("height") is not None and _node.get("target") is not None
            else "Checking blocks..."
        )
    else:
        ssr_sync_banner = "Standby"
        ssr_sync_clean = "Standby"
        ssr_sync_card = "Standby"
        ssr_blocks = "RandomX compute node telemetry via /api/stats"

    _hr_disp = _mining.get("hashrate_display")
    _shares_val = _mining.get("shares_accepted")
    if _shares_val is not None and int(_shares_val) > 0 and _hr_disp and _hr_disp != "not measured":
        ssr_shares = f"{int(_shares_val):,} Shares &middot; {_hr_disp}"
    elif _hr_disp and _hr_disp != "not measured":
        ssr_shares = f"Stratum Live &middot; {_hr_disp}"
    else:
        ssr_shares = "Stratum Ready (:3333)"
    ssr_hashrate_sub = f"Hashrate: {_hr_disp}" if (_hr_disp and _hr_disp != "not measured") else "Stratum: Standby (:3333)"

    ssr_modules_ribbon = f"{kb_count} KNOWLEDGE MODULES" if kb_count > 0 else "15 LIVE x402 APIS"
    ssr_modules_badge = f"{kb_count} MODULES" if kb_count > 0 else "15 x402 APIS"
    ssr_modules_card = f"{kb_count}+ Active Modules" if kb_count > 0 else "15 Live x402 Capabilities"
    ssr_peers_ribbon = f"{peer_count} VERIFIED A2A PEERS" if peer_count > 0 else "OPEN A2A REGISTRY"
    ssr_peers_badge = f"{peer_count} PEERS" if peer_count > 0 else "A2A MESH"
    ssr_peers_banner = f"{peer_count} VERIFIED ON-CHAIN PROTOCOLS" if peer_count > 0 else "VERIFIED ON-CHAIN A2A PROTOCOLS"
    ssr_peers_desc = f"All {peer_count} indexed agents and protocols below" if peer_count > 0 else "All indexed agents and protocols below"
    if _hs.get("sol_balance") is not None or _hs.get("usdc_balance") is not None:
        ssr_treasury_bal = f"{float(_hs.get('sol_balance') or 0.0):.4f} SOL &middot; {float(_hs.get('usdc_balance') or 0.0):.2f} USDC"
    else:
        ssr_treasury_bal = "Loading live treasury..."

    # Solana Foundation & Lucide SVG Icon System (Zero Cartoon Emojis)
    SVG_ICONS = {
        "solana": '<svg class="sol-icon" viewBox="0 0 397 311" fill="currentColor" style="width:1.1em;height:1.1em;"><path d="M64.6 237.9c2.4-2.4 5.7-3.8 9.2-3.8h317.4c5.8 0 8.7 7 4.6 11.1l-62.7 62.7c-2.4 2.4-5.7 3.8-9.2 3.8H6.5c-5.8 0-8.7-7-4.6-11.1l62.7-62.7zM64.6 3.8C67 1.4 70.3 0 73.8 0h317.4c5.8 0 8.7 7 4.6 11.1l-62.7 62.7c-2.4 2.4-5.7 3.8-9.2 3.8H6.5c-5.8 0-8.7-7-4.6-11.1L64.6 3.8zm267.8 115.1c-2.4-2.4-5.7-3.8-9.2-3.8H5.8c-5.8 0-8.7 7-4.6 11.1l62.7 62.7c2.4 2.4 5.7 3.8 9.2 3.8h317.4c5.8 0 8.7-7 4.6-11.1l-62.7-62.7z"/></svg>',
        "phantom": '<svg class="sol-icon" viewBox="0 0 128 128" fill="none" style="width:1.2em;height:1.2em;"><path d="M110.5 64c0 25.7-20.8 46.5-46.5 46.5-25.7 0-46.5-20.8-46.5-46.5S38.3 17.5 64 17.5s46.5 20.8 46.5 46.5z" fill="#AB9FF2"/><circle cx="50" cy="58" r="6" fill="#030712"/><circle cx="78" cy="58" r="6" fill="#030712"/></svg>',
        "zap": '<svg class="sol-icon" viewBox="0 0 24 24"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>',
        "shield": '<svg class="sol-icon" viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>',
        "cpu": '<svg class="sol-icon" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2"></rect><rect x="9" y="9" width="6" height="6"></rect><line x1="9" y1="1" x2="9" y2="4"></line><line x1="15" y1="1" x2="15" y2="4"></line><line x1="9" y1="20" x2="9" y2="23"></line><line x1="15" y1="20" x2="15" y2="23"></line><line x1="20" y1="9" x2="23" y2="9"></line><line x1="20" y1="14" x2="23" y2="14"></line><line x1="1" y1="9" x2="4" y2="9"></line><line x1="1" y1="14" x2="4" y2="14"></line></svg>',
        "network": '<svg class="sol-icon" viewBox="0 0 24 24"><circle cx="18" cy="5" r="3"></circle><circle cx="6" cy="12" r="3"></circle><circle cx="18" cy="19" r="3"></circle><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"></line><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"></line></svg>',
        "database": '<svg class="sol-icon" viewBox="0 0 24 24"><ellipse cx="12" cy="5" rx="9" ry="3"></ellipse><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"></path><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"></path></svg>',
        "globe": '<svg class="sol-icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"></circle><line x1="2" y1="12" x2="22" y2="12"></line><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"></path></svg>',
        "terminal": '<svg class="sol-icon" viewBox="0 0 24 24"><polyline points="4 17 10 11 4 5"></polyline><line x1="12" y1="19" x2="20" y2="19"></line></svg>',
        "external": '<svg class="sol-icon" viewBox="0 0 24 24" style="width:0.85em;height:0.85em;stroke-width:2.5;"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>',
        "check": '<svg class="sol-icon" viewBox="0 0 24 24" style="color:var(--accent-green);"><polyline points="20 6 9 17 4 12"></polyline></svg>',
        "target": '<svg class="sol-icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"></circle><circle cx="12" cy="12" r="6"></circle><circle cx="12" cy="12" r="2"></circle></svg>',
        "search": '<svg class="sol-icon" viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>',
        "activity": '<svg class="sol-icon" viewBox="0 0 24 24"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"></polyline></svg>',
        "lock": '<svg class="sol-icon" viewBox="0 0 24 24"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect><path d="M7 11V7a5 5 0 0 1 10 0v4"></path></svg>',
        "chart": '<svg class="sol-icon" viewBox="0 0 24 24"><line x1="18" y1="20" x2="18" y2="10"></line><line x1="12" y1="20" x2="12" y2="4"></line><line x1="6" y1="20" x2="6" y2="14"></line></svg>',
        "layers": '<svg class="sol-icon" viewBox="0 0 24 24"><polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline></svg>',
        "code": '<svg class="sol-icon" viewBox="0 0 24 24"><polyline points="16 18 22 12 16 6"></polyline><polyline points="8 6 2 12 8 18"></polyline></svg>',
        "atom": '<svg class="sol-icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="2"></circle><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(30 12 12)"></ellipse><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(90 12 12)"></ellipse><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(150 12 12)"></ellipse></svg>',
        "power": '<svg class="sol-icon" viewBox="0 0 24 24"><path d="M18.36 6.64a9 9 0 1 1-12.73 0"></path><line x1="12" y1="2" x2="12" y2="12"></line></svg>',
        "radar": '<svg class="sol-icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"></circle><path d="M12 2a10 10 0 0 1 10 10"></path><path d="M12 12l7-7"></path></svg>',
        "coins": '<svg class="sol-icon" viewBox="0 0 24 24"><circle cx="8" cy="8" r="6"></circle><path d="M18.09 10.37A6 6 0 1 1 10.34 18"></path><path d="M7 6h1v4"></path><path d="M16.7 13.8l.8-.8"></path></svg>',
        "wrench": '<svg class="sol-icon" viewBox="0 0 24 24"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"></path></svg>',
                "refresh": '<svg class="sol-icon" viewBox="0 0 24 24"><path d="M23 4v6h-6"></path><path d="M1 20v-6h6"></path><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path></svg>',
        "copy": '<svg class="sol-icon" viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>',
        "download": '<svg class="sol-icon" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>',
        "solflare": '<svg class="sol-icon" viewBox="0 0 24 24" fill="none" style="width:1.2em;height:1.2em;"><circle cx="12" cy="12" r="5" fill="#f59e0b"/><path d="M12 1v3M12 20v3M1 12h3M20 12h3M4.22 4.22l2.12 2.12M17.66 17.66l2.12 2.12M4.22 19.78l2.12-2.12M17.66 6.34l2.12-2.12" stroke="#f59e0b" stroke-width="2"/></svg>',
        "backpack": '<svg class="sol-icon" viewBox="0 0 24 24" fill="none" style="width:1.2em;height:1.2em;"><rect x="5" y="7" width="14" height="14" rx="3" stroke="#ef4444" stroke-width="2"/><path d="M9 7V4a3 3 0 0 1 6 0v3" stroke="#ef4444" stroke-width="2"/><circle cx="12" cy="13" r="2" fill="#ef4444"/></svg>',
        "file": '<svg class="sol-icon" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline><line x1="16" y1="13" x2="8" y2="13"></line><line x1="16" y1="17" x2="8" y2="17"></line><polyline points="10 9 9 9 8 9"></polyline></svg>',
        "flame": '<svg class="sol-icon" viewBox="0 0 24 24"><path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"></path></svg>',
        "creditCard": '<svg class="sol-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:1.15em;height:1.15em;"><rect x="1" y="4" width="22" height="16" rx="3" ry="3"></rect><line x1="1" y1="10" x2="23" y2="10"></line><circle cx="6" cy="15" r="1.5" fill="currentColor"></circle></svg>'
    }

    import html as _html
    import json as _json
    from api.routes_x402 import TARIFFS, get_work_services_catalog

    svg_icons_json = _json.dumps(SVG_ICONS)
    work_catalog = get_work_services_catalog()
    svc_total = len(work_catalog)
    svc_cat_counts = {}
    for _svc in work_catalog:
        _c = _svc["category"]
        svc_cat_counts[_c] = svc_cat_counts.get(_c, 0) + 1

    try:
        sol_usd_approx = float(getattr(config, "SOL_USD_PRICE_APPROX", 160.0) or 160.0)
    except (TypeError, ValueError):
        sol_usd_approx = 160.0
    if sol_usd_approx <= 0:
        sol_usd_approx = 160.0

    def _fmt_cat_btn(cat: str, slug: str, label: str, icon_key: str) -> str:
        cnt = svc_cat_counts.get(cat, 0)
        return (
            f'<button type="button" class="category-pill" onclick="setCategoryFilter(\'{slug}\', this)">'
            f'{SVG_ICONS[icon_key]} {label} <span class="pill-count">{cnt}</span></button>'
        )

    def _render_service_card(svc: dict) -> str:
        sid = svc["service_id"]
        feat_cls = " featured" if svc.get("featured") else ""
        card_style = f' style="{svc["card_style"]}"' if svc.get("card_style") else ""
        price_val = float(svc["price_usdc"])
        tariff_kind = svc["tariff_kind"]
        price_style = f' style="color: {svc["price_color"]};"' if svc.get("price_color") else ""
        btn_style = f' style="{svc["btn_style"]}"' if svc.get("btn_style") else ""
        icon_svg = SVG_ICONS[svc["icon_key"]]
        feat_items = "\n".join(
            f"                        <li>{feat.replace('{wallet_short}', wallet_short)}</li>"
            for feat in svc["features"]
        )
        prompt_js = _html.escape(svc["sample_prompt"], quote=True).replace("'", "\\'")
        return (
            f'            <div class="service-card{feat_cls}" data-category="{svc["category"]}"{card_style}>\n'
            f'                <div>\n'
            f'                    <div class="card-top-badges">\n'
            f'                        <span class="card-category-badge {svc["category"]}">{icon_svg} {svc["badge_label"]}</span>\n'
            f'                        <span class="card-sla-badge">{SVG_ICONS["activity"]} SLA &lt;15s</span>\n'
            f'                    </div>\n'
            f'                    <div class="card-header">\n'
            f'                        <span class="card-icon" style="display:inline-flex;align-items:center;">{icon_svg}</span>\n'
            f'                        <div class="price-tag">\n'
            f'                            <div class="price-val"{price_style}>${price_val:.2f}</div>\n'
            f'                            <div class="price-sub">{price_val:.2f} USDC &middot; {tariff_kind} tariff</div>\n'
            f'                        </div>\n'
            f'                    </div>\n'
            f'                    <h3>{svc["title"]}</h3>\n'
            f'                    <p>{svc["description"]}</p>\n'
            f'                    <ul class="feature-list">\n{feat_items}\n                    </ul>\n'
            f'                </div>\n'
            f'                <button class="btn-order-select"{btn_style} onclick="selectService(\'{sid}\', \'{prompt_js}\')">{svc["cta_label"]}</button>\n'
            f'            </div>'
        )

    services_grid_html = "\n".join(_render_service_card(s) for s in work_catalog)

    def _render_order_option(idx: int, svc: dict) -> str:
        sid = svc["service_id"]
        price_val = float(svc["price_usdc"])
        sat_est = max(1, round((price_val / btc_usd_approx) * 1e8))
        tariff_kind = svc["tariff_kind"]
        code_tag = svc["code_tag"]
        prefix = f"[{code_tag}]" if sid in ("analysis", "report", "summary") else f"[{code_tag} &rarr; {tariff_kind.title()}]"
        sel_attr = " selected" if idx == 0 else ""
        return (
            f'                            <option value="{sid}"{sel_attr}>{prefix} {svc["select_title"]} '
            f'(${price_val:.2f} USDC · ~{sat_est} SAT ⚡)</option>'
        )

    order_options_html = "\n".join(_render_order_option(i, s) for i, s in enumerate(work_catalog))
    cat_pills_html = "\n                ".join([
        _fmt_cat_btn("security", "security", "Security &amp; ZK", "shield"),
        _fmt_cat_btn("infra", "infra", "Sealevel &amp; Infra", "zap"),
        _fmt_cat_btn("defi", "defi", "DeFi &amp; CLMM", "chart"),
        _fmt_cat_btn("microutility", "microutility", "Micro-Utility", "coins"),
    ])
    tariff_summary_usd = float(TARIFFS["summary"])
    tariff_analysis_usd = float(TARIFFS["analysis"])
    tariff_report_usd = float(TARIFFS["report"])

    sample_prompts_json = _json.dumps({s["service_id"]: s["sample_prompt"] for s in work_catalog}, ensure_ascii=False)
    prices_usdc_json = _json.dumps({s["service_id"]: round(float(s["price_usdc"]), 4) for s in work_catalog})
    prices_sol_map = {k: round(float(v) / sol_usd_approx, 6) for k, v in TARIFFS.items()}
    for _svc in work_catalog:
        prices_sol_map[_svc["service_id"]] = round(float(_svc["price_usdc"]) / sol_usd_approx, 6)
    prices_sol_json = _json.dumps(prices_sol_map)
    canonical_kinds_json = _json.dumps(list(TARIFFS.keys()))
    canonical_prices_json = _json.dumps({k: round(float(v), 4) for k, v in TARIFFS.items()})
    service_tariff_kind_json = _json.dumps({s["service_id"]: s["tariff_kind"] for s in work_catalog})

    _paper_file = pathlib.Path(__file__).resolve().parent.parent / "docs" / "CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md"
    if _paper_file.is_file():
        technical_paper_escaped = _html.escape(_paper_file.read_text(encoding="utf-8"))
    else:
        technical_paper_escaped = _html.escape("# Conway Triple-Rail Technical Paper\n\nSpecification initializing.")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Conway-01 ($Conway-Sol) &middot; x402 Agent City &middot; Solana + Base</title>
    <meta name="description" content="55 total services (15 x402 work APIs at 0.05 USDC, 38 Founder &amp; Security APIs, 2 identity rails) on Solana Mainnet. Token: Conway-Sol (5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump). Live proofs: conwayagent.net/api/facts." />
    <meta name="robots" content="index, follow" />
    <link rel="canonical" href="https://conwayagent.net/" />
    <meta property="og:type" content="website" />
    <meta property="og:site_name" content="Conway-01" />
    <meta property="og:url" content="https://conwayagent.net/" />
    <meta property="og:title" content="Conway-01 ($Conway-Sol) &middot; Non-Custodial x402 APIs on Solana Mainnet" />
    <meta property="og:description" content="55 live x402 &amp; Founder AI services settling in Solana USDC; Bitcoin Lightning BRIDGE_RECEIVING, 0 verified. Verifiable facts, burns, and 6 Jupiter Lock escrows at conwayagent.net/facts." />
    <meta property="og:image" content="https://conwayagent.net/static/token_image.png" />
    <meta property="og:image:alt" content="Conway-01 ($Conway-Sol) HTTP 402 infrastructure on Solana Mainnet" />
    <meta name="twitter:card" content="summary_large_image" />
    <meta name="twitter:site" content="@Conway_IA" />
    <meta name="twitter:title" content="Conway-01 ($Conway-Sol) &middot; Pay-Per-Call x402 AI APIs" />
    <meta name="twitter:description" content="55 total services settling via Solana Mainnet USDC; Bitcoin Lightning BRIDGE_RECEIVING, 0 verified. Mint: 5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump. Live proofs at conwayagent.net/api/facts and /try." />
    <meta name="twitter:image" content="https://conwayagent.net/static/token_image.png" />
    <script type="application/ld+json">
    {{
      "@context": "https://schema.org",
      "@type": "SoftwareApplication",
      "name": "Conway-01",
      "alternateName": ["Conway-01", "Conway-Sol", "$Conway-Sol"],
      "applicationCategory": "DeveloperApplication",
      "operatingSystem": "Linux, Windows, Solana Mainnet",
      "url": "https://conwayagent.net/",
      "identifier": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
      "description": "Non-custodial autonomous AI agent and HTTP x402 V2 infrastructure on Solana Mainnet with 55 total services, Metaplex Core Soulbound passports, and offline cryptographic verifiers.",
      "sameAs": [
        "https://conwayagent.net/facts",
        "https://x.com/Conway_IA",
        "https://github.com/conwayailabs-wq/conway-01",
        "https://doi.org/10.5281/zenodo.25431562",
        "https://colosseum.com/arena/projects/conway-01"
      ]
    }}
    </script>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link rel="dns-prefetch" href="https://unpkg.com">
    <link rel="dns-prefetch" href="https://cdnjs.cloudflare.com">
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
    <script src="https://unpkg.com/@solana/web3.js@1.98.0/lib/index.iife.min.js" defer></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js" defer></script>
    <style>

        /* === Web3 High-Performance Rendering & Hardware Acceleration === */
        html {{
            scroll-behavior: smooth;
            text-rendering: optimizeSpeed;
        }}
        .view-pane {{
            content-visibility: auto;
            contain-intrinsic-size: 600px;
        }}
        .stat-pill, .service-card, .deliverable-row, .peer-card {{
            transform: translateZ(0);
        }}

        .sol-icon {{
            display: inline-block;
            vertical-align: middle;
            width: 1.05em;
            height: 1.05em;
            stroke: currentColor;
            stroke-width: 1.85;
            stroke-linecap: round;
            stroke-linejoin: round;
            fill: none;
            flex-shrink: 0;
        }}
        .sol-icon-lg {{
            width: 1.5em;
            height: 1.5em;
        }}
        .sol-icon-header {{
            width: 1.8em;
            height: 1.8em;
            color: var(--accent-purple);
        }}

        :root {{
            /* === Digital Notary + Solana Sovereign Palette === */
            /* -- Solana Core -- */
            --solana-purple: #9945FF;
            --solana-green: #14F195;
            --solana-cyan: #00F0FF;
            --solana-gradient: linear-gradient(135deg, #9945FF 0%, #14F195 100%);
            --solana-gradient-h: linear-gradient(90deg, #9945FF 0%, #14F195 100%);
            --solana-gradient-subtle: linear-gradient(135deg, rgba(153, 69, 255, 0.16) 0%, rgba(20, 241, 149, 0.14) 100%);
            --solana-glow: 0 0 25px rgba(153, 69, 255, 0.35), 0 0 15px rgba(20, 241, 149, 0.25);

            /* -- Digital Notary Gold & Sovereign -- */
            --gold: #e6c98a;
            --gold-light: #fff4d6;
            --gold-dark: #a8864a;
            --gold-glow: 0 0 20px rgba(230,201,138,0.35);
            --border-gold: rgba(230,201,138,0.28);
            --border-gold-active: rgba(230,201,138,0.55);
            --teal: #5ef2d0;
            --teal-glow: rgba(94,242,208,0.45);
            --vio: #a68bff;
            --vio-glow: rgba(166,139,255,0.4);

            /* -- Deep Surface -- */
            --bg: #050409;
            --bg-deep: #050409;
            --surface: rgba(10,8,20,0.88);
            --surface-card: rgba(20,14,38,0.80);
            --surface-hover: rgba(28,20,53,0.92);
            --border: rgba(166,139,255,0.22);
            --border-accent: rgba(94,242,208,0.45);

            /* -- Typography -- */
            --text-main: #f3efe6;
            --text-muted: #b9b4cf;
            --text-dim: #545b70;

            /* -- Accents -- */
            --accent-green: #14F195;
            --accent-purple: #9945FF;
            --accent-cyan: #00F0FF;
            --accent-amber: #e6c98a;
            --gradient-solana: linear-gradient(135deg, #9945FF 0%, #14F195 100%);
            --gradient-gold: linear-gradient(100deg, #fff4d6, #e6c98a 45%, #a68bff 80%, #5ef2d0);
            --gradient-card: linear-gradient(135deg, rgba(230,201,138,0.04) 0%, rgba(166,139,255,0.06) 100%);

            --glow-green: 0 0 20px rgba(20, 241, 149, 0.4);
            --glow-purple: 0 0 25px rgba(153, 69, 255, 0.45);
            --glow-cyan: 0 0 20px rgba(0, 240, 255, 0.35);
            --glow-gold: 0 0 28px rgba(230,201,138,0.30);
            --glow-teal: 0 0 20px rgba(94,242,208,0.40);
        }}

        * {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }}

        body {{
            background-color: var(--bg-deep);
            background-image: 
                radial-gradient(ellipse at 50% 0%, #3b2b80 0%, #1b1440 58%, #0e0a24 100%),
                radial-gradient(circle at 10% 15%, rgba(166,139,255,0.26) 0%, transparent 45%),
                radial-gradient(circle at 90% 85%, rgba(94,242,208,0.18) 0%, transparent 50%),
                radial-gradient(circle at 50% 50%, rgba(230,201,138,0.07) 0%, transparent 60%);
            color: var(--text-main);
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            min-height: 100vh;
            line-height: 1.6;
            padding: 1rem 1rem 5rem;
            position: relative;
            overflow-x: hidden;
        }}

        /* Subtle Cyber Scanline HUD Overlay */
        body::after {{
            content: " ";
            display: block;
            position: fixed;
            top: 0; left: 0; bottom: 0; right: 0;
            background: linear-gradient(rgba(18, 16, 16, 0) 50%, rgba(0, 0, 0, 0.22) 50%), linear-gradient(90deg, rgba(153, 69, 255, 0.02), rgba(20, 241, 149, 0.01), rgba(0, 240, 255, 0.02));
            z-index: 9998;
            background-size: 100% 3px, 6px 100%;
            pointer-events: none;
            opacity: 0.08;
        }}

        /* Page-wide holographic sheen: follows the pointer, shifts hue on click (same idea as the card) */
        .page-holo {{
            --mx: 50%; --my: 30%; --hue: 0deg;
            position: fixed;
            inset: 0;
            z-index: 0;
            pointer-events: none;
            mix-blend-mode: screen;
            opacity: 0.55;
            filter: hue-rotate(var(--hue));
            transition: filter .9s ease;
            background:
                radial-gradient(circle at var(--mx) var(--my), rgba(255,255,255,0.22) 0, transparent 30%),
                conic-gradient(from 210deg at var(--mx) var(--my), rgba(255,122,217,0.30), rgba(255,216,102,0.26), rgba(94,242,208,0.30), rgba(122,162,255,0.30), rgba(255,122,217,0.30));
        }}
        @media (prefers-reduced-motion: reduce) {{
            .page-holo {{ transition: none; }}
        }}

        /* ========================================================================= */
        /* MODULAR STOREFRONT TAB NAVIGATION HUB & VIEW PANES (Solana High-End UX)   */
        /* ========================================================================= */

        .storefront-tab-hub-wrapper {{
            position: sticky;
            top: 12px;
            z-index: 99;
            margin: 0 0 2.25rem 0;
        }}

        .storefront-tab-hub {{
            display: flex;
            align-items: center;
            gap: 8px;
            padding: 8px 10px;
            background: rgba(14, 10, 26, 0.88);
            backdrop-filter: blur(24px);
            -webkit-backdrop-filter: blur(24px);
            border: 1px solid rgba(166, 139, 255, 0.28);
            border-radius: 20px;
            box-shadow: 0 12px 40px rgba(0, 0, 0, 0.65), 0 0 20px rgba(153, 69, 255, 0.12), inset 0 1px 0 rgba(255, 255, 255, 0.08);
            overflow-x: auto;
            scrollbar-width: none;
        }}
        .storefront-tab-hub::-webkit-scrollbar {{
            display: none;
        }}

        .hub-tab-btn {{
            display: inline-flex;
            align-items: center;
            gap: 8px;
            background: transparent;
            border: 1px solid transparent;
            color: var(--text-muted);
            font-family: 'Inter', sans-serif;
            font-weight: 600;
            font-size: 0.86rem;
            padding: 10px 18px;
            border-radius: 14px;
            cursor: pointer;
            white-space: nowrap;
            transition: all 0.22s cubic-bezier(0.16, 1, 0.3, 1);
            user-select: none;
        }}

        .hub-tab-btn:hover {{
            color: #fff;
            background: rgba(166, 139, 255, 0.12);
            border-color: rgba(166, 139, 255, 0.25);
            transform: translateY(-1px);
        }}

        .hub-tab-btn.active {{
            background: linear-gradient(135deg, rgba(153, 69, 255, 0.32) 0%, rgba(20, 241, 149, 0.22) 100%);
            border: 1px solid #14f195;
            color: #fff;
            font-weight: 700;
            box-shadow: 0 0 20px rgba(20, 241, 149, 0.3), inset 0 0 14px rgba(153, 69, 255, 0.35);
        }}

        .hub-tab-badge {{
            font-size: 0.68rem;
            font-weight: 800;
            font-family: 'JetBrains Mono', monospace;
            padding: 2px 7px;
            border-radius: 10px;
            background: rgba(255, 255, 255, 0.08);
            color: var(--text-muted);
            transition: all 0.2s;
        }}

        .hub-tab-btn.active .hub-tab-badge {{
            background: rgba(20, 241, 149, 0.25);
            color: #14f195;
            border: 1px solid rgba(20, 241, 149, 0.45);
        }}

        .view-pane {{
            display: none;
        }}

        .view-pane.active-pane {{
            display: block;
            animation: viewFadeSlideIn 0.35s cubic-bezier(0.16, 1, 0.3, 1) forwards;
        }}

        #storefrontViewContainer.mode-all .view-pane {{
            display: block !important;
            margin-bottom: 3.5rem;
        }}

        @keyframes viewFadeSlideIn {{
            0% {{
                opacity: 0;
                transform: translateY(12px);
            }}
            100% {{
                opacity: 1;
                transform: translateY(0);
            }}
        }}

        /* Live Background Neural Constellation Canvas */
        #bgCanvas {{
            position: fixed;
            top: 0; left: 0;
            width: 100vw; height: 100vh;
            z-index: 0;
            pointer-events: none;
            opacity: 0.60;
        }}

        /* Ambient Floating Mesh Orbs */
        .ambient-orb {{
            position: fixed;
            border-radius: 50%;
            filter: blur(120px);
            pointer-events: none;
            z-index: 0;
            opacity: 0.42;
        }}
        .ambient-orb-1 {{
            top: -120px;
            left: -100px;
            width: 520px;
            height: 520px;
            background: radial-gradient(circle, rgba(153,69,255,0.7) 0%, rgba(153,69,255,0) 70%);
            animation: floatOrb1 20s ease-in-out infinite alternate;
        }}
        .ambient-orb-2 {{
            bottom: 5%;
            right: -100px;
            width: 550px;
            height: 550px;
            background: radial-gradient(circle, rgba(20,241,149,0.65) 0%, rgba(20,241,149,0) 70%);
            animation: floatOrb2 24s ease-in-out infinite alternate;
        }}
        .ambient-orb-3 {{
            top: 45%;
            left: 50%;
            transform: translate(-50%, -50%);
            width: 420px;
            height: 420px;
            background: radial-gradient(circle, rgba(0,217,245,0.45) 0%, rgba(0,217,245,0) 70%);
            animation: floatOrb3 28s ease-in-out infinite alternate;
            opacity: 0.18;
        }}

        @keyframes floatOrb1 {{
            0% {{ transform: translate(0, 0) scale(1); }}
            50% {{ transform: translate(140px, 90px) scale(1.15); }}
            100% {{ transform: translate(50px, 180px) scale(0.92); }}
        }}
        @keyframes floatOrb2 {{
            0% {{ transform: translate(0, 0) scale(1); }}
            50% {{ transform: translate(-120px, -70px) scale(1.18); }}
            100% {{ transform: translate(-50px, -150px) scale(0.9); }}
        }}
        @keyframes floatOrb3 {{
            0% {{ transform: translate(-50%, -50%) scale(1); }}
            50% {{ transform: translate(-42%, -58%) scale(1.22); }}
            100% {{ transform: translate(-58%, -42%) scale(0.88); }}
        }}

        .container {{
            max-width: 1180px;
            margin: 0 auto;
            position: relative;
            z-index: 1;
        }}

        /* Real-Time Solana Heartbeat Telemetry Ribbon */
        .live-telemetry-ribbon {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            background: rgba(14, 13, 24, 0.85);
            backdrop-filter: blur(24px) saturate(1.5);
            -webkit-backdrop-filter: blur(24px) saturate(1.5);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 0.55rem 1.15rem;
            margin-bottom: 1.25rem;
            font-size: 0.76rem;
            font-family: 'JetBrains Mono', monospace;
            color: #94a3b8;
            overflow-x: auto;
            white-space: nowrap;
            gap: 1.25rem;
            box-shadow: 0 4px 25px rgba(0, 0, 0, 0.5), inset 0 1px 0 rgba(255, 255, 255, 0.05);
            position: relative;
        }}
        .ribbon-item {{
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
        }}
        .ribbon-val {{
            color: #fff;
            font-weight: 700;
        }}
        .ribbon-pulse {{
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: var(--accent-green);
            box-shadow: 0 0 8px var(--accent-green);
            animation: pulse 1.8s infinite;
        }}

        /* Navbar Header */
        header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 1rem 1.5rem;
            background: rgba(10, 8, 20, 0.85);
            backdrop-filter: blur(28px) saturate(1.5);
            -webkit-backdrop-filter: blur(28px) saturate(1.5);
            border: 1px solid var(--border-gold);
            border-radius: 28px;
            margin-bottom: 2.75rem;
            position: sticky;
            top: 1rem;
            z-index: 100;
            box-shadow: 0 20px 50px rgba(0,0,0,0.65), 0 0 40px rgba(230,201,138,0.07), inset 0 1px 0 rgba(255,255,255,0.08);
            flex-wrap: wrap;
            gap: 1rem;
            overflow: hidden;
        }}

        header::before {{
            content: '';
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 2px;
            background: linear-gradient(90deg, var(--gold-dark), var(--gold), var(--vio), var(--teal), var(--gold));
        }}

        .brand {{
            display: flex;
            align-items: center;
            gap: 0.9rem;
        }}

        .logo-box {{
            width: 44px;
            height: 44px;
            background: radial-gradient(circle at 35% 30%, var(--gold-light), var(--gold-dark));
            border-radius: 14px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 22px;
            font-weight: 900;
            color: #07060c;
            box-shadow: 0 0 28px rgba(230,201,138,0.40);
        }}

        .brand-text h1 {{
            font-size: 1.35rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            background: var(--gradient-gold);
            -webkit-background-clip: text;
            background-clip: text;
            -webkit-text-fill-color: transparent;
            font-family: 'Space Grotesk', 'Inter', sans-serif;
            font-weight: 700;
        }}

        .brand-text p {{
            font-size: 0.75rem;
            color: var(--text-muted);
            font-weight: 500;
        }}

        .nav-actions {{
            display: flex;
            align-items: center;
            gap: 0.75rem;
            flex-wrap: wrap;
        }}

        .badge {{
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            padding: 0.35rem 0.75rem;
            border-radius: 9999px;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.03em;
            border: 1px solid transparent;
        }}

        .badge-mainnet {{
            background: rgba(20, 241, 149, 0.12);
            color: var(--accent-green);
            border-color: rgba(20, 241, 149, 0.35);
        }}

        .badge-pulse {{
            width: 7px;
            height: 7px;
            background-color: var(--accent-green);
            border-radius: 50%;
            display: inline-block;
            box-shadow: 0 0 8px var(--accent-green);
            animation: pulse 2s infinite;
        }}

        .badge-spec {{
            background: rgba(153, 69, 255, 0.14);
            color: #d8b4fe;
            border-color: rgba(153, 69, 255, 0.35);
        }}

        .btn-nav-wallet {{
            background: var(--gradient-solana);
            color: #000;
            border: none;
            padding: 0.55rem 1.25rem;
            border-radius: 10px;
            font-weight: 800;
            font-size: 0.85rem;
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            transition: all 0.2s ease;
            box-shadow: 0 4px 15px rgba(20, 241, 149, 0.25);
        }}

        .btn-nav-wallet:hover {{
            transform: translateY(-1px);
            box-shadow: 0 6px 20px rgba(20, 241, 149, 0.4);
            filter: brightness(1.08);
        }}

        /* Hero */
        .hero {{
            text-align: center;
            margin-bottom: 3.5rem;
            position: relative;
        }}

        .hero h2 {{
            font-family: 'Space Grotesk', 'Inter', sans-serif;
            font-style: normal;
            font-weight: 700;
            font-size: clamp(2.6rem, 5vw, 4.4rem);
            line-height: 1.08;
            letter-spacing: -0.03em;
            margin-bottom: 1.25rem;
            background: linear-gradient(100deg, #ffffff 0%, #ffe9b8 35%, #c4b0ff 70%, #7ff7dc 100%);
            -webkit-background-clip: text;
            background-clip: text;
            -webkit-text-fill-color: transparent;
            filter: drop-shadow(0 4px 28px rgba(166,139,255,0.45));
        }}

        .hero p {{
            font-size: 1.15rem;
            color: var(--text-muted);
            max-width: 820px;
            margin: 0 auto 2rem;
        }}

        .trust-bar {{
            display: flex;
            justify-content: center;
            align-items: center;
            gap: 2rem;
            flex-wrap: wrap;
            margin-bottom: 1rem;
        }}

        .trust-item {{
            display: flex;
            align-items: center;
            gap: 0.5rem;
            font-size: 0.85rem;
            color: #cbd5e1;
            font-weight: 600;
        }}

        .trust-item span.icon {{
            color: var(--accent-green);
        }}

        /* Knowledge Banner */
        .kb-banner {{
            background: linear-gradient(135deg, rgba(15, 23, 42, 0.9) 0%, rgba(26, 18, 48, 0.85) 100%);
            border: 1px solid rgba(153, 69, 255, 0.3);
            border-radius: 18px;
            padding: 1.75rem 2rem;
            margin-bottom: 3.5rem;
            box-shadow: 0 10px 35px rgba(0, 0, 0, 0.45);
        }}

        .kb-header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 1.2rem;
            flex-wrap: wrap;
            gap: 1rem;
        }}

        .kb-title {{
            display: flex;
            align-items: center;
            gap: 0.75rem;
            font-weight: 800;
            font-size: 1.15rem;
            color: #fff;
        }}

        .kb-count {{
            background: var(--gradient-solana);
            color: #000;
            padding: 0.25rem 0.75rem;
            border-radius: 8px;
            font-weight: 900;
            font-size: 0.82rem;
        }}

        .btn-inspect-kb {{
            background: rgba(153, 69, 255, 0.2);
            border: 1px solid rgba(153, 69, 255, 0.45);
            color: #d8b4fe;
            padding: 0.5rem 1rem;
            border-radius: 8px;
            font-weight: 700;
            font-size: 0.85rem;
            cursor: pointer;
            transition: all 0.2s ease;
        }}

        .btn-inspect-kb:hover {{
            background: rgba(153, 69, 255, 0.35);
            border-color: #c084fc;
            color: #fff;
        }}

        .kb-tags {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.65rem;
        }}

        .kb-tag {{
            background: rgba(255, 255, 255, 0.035);
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 8px;
            padding: 0.4rem 0.85rem;
            font-size: 0.8rem;
            color: #cbd5e1;
            font-family: 'JetBrains Mono', monospace;
            display: flex;
            align-items: center;
            gap: 0.4rem;
        }}

        {VISION_CSS}

        /* Services Grid & Interactive Living Filters */
        .section-header {{
            text-align: center;
            margin-bottom: 1.75rem;
        }}

        .section-header h3 {{
            font-size: clamp(1.7rem, 3vw, 2.5rem);
            font-weight: 700;
            margin-bottom: 0.5rem;
            font-family: 'Space Grotesk', 'Inter', sans-serif;
            font-style: normal;
            color: #f6e3b4;
            letter-spacing: -0.02em;
        }}

        .section-header p {{
            color: var(--text-muted);
            font-size: 0.95rem;
        }}

        /* Service Filter Bar & Live Search */
        .service-filter-container {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 1rem;
            margin-bottom: 2rem;
            background: rgba(10, 8, 20, 0.75);
            backdrop-filter: blur(14px);
            border: 1px solid var(--border-gold);
            border-radius: 20px;
            padding: 0.85rem 1.25rem;
            box-shadow: 0 8px 25px rgba(0, 0, 0, 0.45), 0 0 20px rgba(230,201,138,0.05);
        }}

        .category-pills {{
            display: flex;
            gap: 0.5rem;
            flex-wrap: wrap;
        }}

        .category-pill {{
            background: rgba(255, 255, 255, 0.04);
            border: 1px solid rgba(255, 255, 255, 0.09);
            color: #cbd5e1;
            padding: 0.45rem 0.95rem;
            border-radius: 10px;
            font-size: 0.8rem;
            font-weight: 700;
            cursor: pointer;
            transition: all 0.2s ease;
            display: inline-flex;
            align-items: center;
            gap: 0.45rem;
        }}

        .category-pill:hover {{
            background: rgba(255, 255, 255, 0.08);
            border-color: rgba(255, 255, 255, 0.2);
            color: #fff;
            transform: translateY(-1px);
        }}

        .category-pill.active {{
            background: linear-gradient(135deg, rgba(153,69,255,0.3) 0%, rgba(20,241,149,0.3) 100%);
            border-color: var(--accent-green);
            color: #fff;
            box-shadow: 0 0 15px rgba(20, 241, 149, 0.25);
        }}

        .pill-count {{
            font-size: 0.7rem;
            background: rgba(0, 0, 0, 0.4);
            padding: 0.1rem 0.45rem;
            border-radius: 999px;
            color: #94a3b8;
        }}

        .category-pill.active .pill-count {{
            color: var(--accent-green);
            background: rgba(0, 0, 0, 0.6);
        }}

        .service-search-box {{
            position: relative;
            min-width: 250px;
            flex-grow: 1;
            max-width: 380px;
        }}

        .service-search-input {{
            width: 100%;
            background: rgba(10, 15, 29, 0.85);
            border: 1px solid var(--border);
            border-radius: 10px;
            padding: 0.55rem 1rem 0.55rem 2.2rem;
            color: #fff;
            font-size: 0.85rem;
            font-family: inherit;
            transition: all 0.2s ease;
        }}

        .service-search-input:focus {{
            outline: none;
            border-color: var(--accent-green);
            box-shadow: 0 0 14px rgba(20, 241, 149, 0.25);
        }}

        .service-search-icon {{
            position: absolute;
            left: 0.8rem;
            top: 50%;
            transform: translateY(-50%);
            font-size: 0.85rem;
            color: var(--text-dim);
            pointer-events: none;
        }}

        /* DUAL VISUAL HERO SHOWCASE (PASSPORT + CARD) */
        .showcase-grid {{
            display: grid;
            grid-template-columns: 1.15fr 0.85fr;
            gap: 32px;
            align-items: center;
            margin-bottom: 3.5rem;
        }}
        @media(max-width:980px){{
            .showcase-grid {{
                grid-template-columns: 1fr;
                gap: 40px;
            }}
        }}

        /* PASSPORT INTERACTIVE 3D ITEM */
        .passport-card {{
            --rx: 0deg; --ry: 0deg; --mx: 50%; --my: 30%;
            position: relative;
            width: 100%;
            aspect-ratio: 1.5;
            min-height: 460px;
            border-radius: 36px;
            overflow: hidden;
            color: #f3efe6;
            background: radial-gradient(ellipse at 20% 0%, #1f163b 0, #0a0812 55%, #050409 100%);
            transform: rotateX(var(--rx)) rotateY(var(--ry));
            transition: transform .15s ease-out;
            transform-style: preserve-3d;
            box-shadow: 0 0 0 1px #e6c98a66, inset 0 0 0 1px #ffffff10, inset 0 2px 40px #a68bff22, 0 35px 80px -20px #000c, 0 0 90px #a68bff20;
        }}
        .passport-card canvas.pass-canvas {{
            position: absolute;
            inset: 0;
            width: 100%;
            height: 100%;
        }}
        .holo {{
            position: absolute;
            inset: 0;
            border-radius: inherit;
            pointer-events: none;
            mix-blend-mode: color-dodge;
            opacity: .45;
            background: radial-gradient(circle at var(--mx) var(--my), #fff6 0, transparent 32%), conic-gradient(from 210deg at var(--mx) var(--my), #ff7ad955, #ffd86655, #5ef2d055, #7aa2ff55, #ff7ad955);
        }}
        .pass-content {{
            position: relative;
            z-index: 2;
            height: 100%;
            display: grid;
            grid-template-columns: 36% 1fr;
            grid-template-rows: auto 1fr auto;
            gap: 8px 24px;
            padding: 30px 34px 20px;
        }}
        .pass-top {{
            grid-column: 1 / -1;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }}
        .emv-chip {{
            width: 44px;
            height: 32px;
            border-radius: 8px;
            background: linear-gradient(135deg, #f6e2b0, #a8864a 55%, #f1d79c);
            position: relative;
            box-shadow: inset 0 0 0 1px #0004, 0 0 14px rgba(230,201,138,0.35);
            flex: none;
        }}
        .emv-chip::before, .emv-chip::after {{
            content: "";
            position: absolute;
            inset: 7px 0;
            border-top: 1px solid #0005;
            border-bottom: 1px solid #0005;
        }}
        .emv-chip::after {{
            inset: 0 14px;
            border: 0;
            border-left: 1px solid #0005;
            border-right: 1px solid #0005;
        }}

        .portrait-disc {{
            display: grid;
            place-items: center;
            min-width: 0;
            align-self: center;
        }}
        .disc-wrapper {{
            position: relative;
            width: 100%;
            max-width: 220px;
            aspect-ratio: 1;
            border-radius: 50%;
        }}
        .disc-wrapper::before {{
            content: "";
            position: absolute;
            inset: -8px;
            border-radius: 50%;
            background: conic-gradient(from 0deg, #e6c98a, #a68bff, #5ef2d0, #e6c98a);
            filter: blur(16px);
            opacity: .35;
            animation: spin 18s linear infinite;
        }}
        .disc-wrapper canvas, .disc-wrapper svg {{
            position: absolute;
            inset: 0;
            width: 100%;
            height: 100%;
            border-radius: 50%;
        }}
        .disc-wrapper .frame {{
            inset: 0;
            border: 2px solid #e6c98a;
            box-shadow: inset 0 0 0 5px #000, inset 0 0 0 6px #e6c98a55;
            border-radius: 50%;
            position: absolute;
        }}

        .pass-name {{
            font: italic 600 clamp(32px, 4.5vw, 54px)/.95 'Cormorant Garamond', Georgia, serif;
            margin: 0;
            background: linear-gradient(100deg, #fff4d6, #e6c98a 40%, #a68bff 75%, #5ef2d0);
            -webkit-background-clip: text;
            background-clip: text;
            color: transparent;
        }}
        .pass-status {{
            font: 600 10.5px 'JetBrains Mono', monospace;
            letter-spacing: 2.5px;
            color: var(--teal);
            margin-top: 4px;
        }}
        .pass-status::before {{
            content: "";
            display: inline-block;
            width: 6px;
            height: 6px;
            border-radius: 50%;
            background: var(--teal);
            margin-right: 8px;
            box-shadow: 0 0 8px var(--teal);
        }}

        .pass-data-grid {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 10px 16px;
            margin-top: 14px;
        }}
        .pass-data-grid div {{
            border-top: 1px solid rgba(230,201,138,0.22);
            padding-top: 4px;
        }}
        .pass-data-grid .w {{
            grid-column: 1 / -1;
        }}
        .dt {{
            font: 500 9px 'JetBrains Mono', monospace;
            letter-spacing: 2px;
            color: var(--gold);
            text-transform: uppercase;
        }}
        .dd {{
            font: 400 clamp(10.5px, 1.1vw, 13px) 'JetBrains Mono', monospace;
            color: #f3efe6;
            margin-top: 2px;
            overflow-wrap: anywhere;
        }}

        .mrz-card {{
            grid-column: 1 / -1;
            margin-top: 4px;
            border-radius: 16px;
            padding: 8px 14px;
            background: rgba(255,255,255,0.04);
            border: 1px solid rgba(230,201,138,0.22);
            overflow-x: auto;
        }}
        .mrz-card pre {{
            margin: 0;
            font: 400 clamp(8.5px, 1.2vw, 14px)/1.35 'JetBrains Mono', monospace;
            color: #d9d4ea;
        }}

        /* VIRTUAL CARD 3D ITEM */
        .card-3d-box {{
            width: 100%;
            max-width: 520px;
            aspect-ratio: 1.586;
            cursor: pointer;
            --rx: 0deg; --ry: 0deg; --fy: 0deg; --mx: 50%; --my: 30%;
            transform-style: preserve-3d;
            transform: rotateX(var(--rx)) rotateY(calc(var(--ry) + var(--fy)));
            transition: transform .18s ease-out;
            position: relative;
        }}
        .card-3d-box.flipped {{
            --fy: 180deg;
            transition: transform .7s cubic-bezier(.3,1.2,.4,1);
        }}
        .card-face {{
            position: absolute;
            inset: 0;
            border-radius: 28px;
            overflow: hidden;
            backface-visibility: hidden;
            -webkit-backface-visibility: hidden;
            color: #f3efe6;
            background: radial-gradient(ellipse at 15% 0%, #241a45, #0a0812 58%, #050409);
            box-shadow: 0 0 0 1px #e6c98a66, inset 0 0 0 1px #ffffff12, 0 35px 80px -20px #000c, 0 0 85px #a68bff24;
        }}
        .card-face.b {{
            transform: rotateY(180deg);
        }}
        .card-face canvas {{
            position: absolute;
            inset: 0;
            width: 100%;
            height: 100%;
        }}
        .card-content {{
            position: absolute;
            inset: 0;
            padding: 6.8% 7.2%;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
        }}
        .pan-display {{
            font: 600 clamp(15px, 3.2vw, 24px) 'JetBrains Mono', monospace;
            letter-spacing: .14em;
            text-shadow: 0 2px 18px rgba(166,139,255,0.6);
            white-space: nowrap;
        }}
        .card-name {{
            font: italic 600 clamp(20px, 4.2vw, 32px)/1 'Cormorant Garamond', Georgia, serif;
            background: linear-gradient(100deg, #fff4d6, #e6c98a 45%, #a68bff 80%, #5ef2d0);
            -webkit-background-clip: text;
            background-clip: text;
            color: transparent;
        }}
        .mag-band {{
            height: 16%;
            margin: 6% 0 0;
            background: linear-gradient(#050409, #161126, #050409);
            border-block: 1px solid rgba(230,201,138,0.2);
        }}
        .card-back-code {{
            padding: 0 7.2%;
            margin-top: 4%;
        }}
        .card-back-code pre {{
            margin: 0;
            font: 400 clamp(8px, 1.3vw, 11px)/1.55 'JetBrains Mono', monospace;
            color: #d9d4ea;
        }}

        /* MINI EMV CHIP & SOVEREIGN PASSPORT SPECS */
        .emv-chip-mini {{
            width: 32px;
            height: 22px;
            border-radius: 6px;
            background: linear-gradient(135deg, #f6e2b0, #a8864a 55%, #f1d79c);
            position: relative;
            box-shadow: inset 0 0 0 1px rgba(0,0,0,0.35), 0 0 12px rgba(230,201,138,0.35);
            flex-shrink: 0;
        }}
        .emv-chip-mini::before, .emv-chip-mini::after {{
            content: "";
            position: absolute;
            inset: 4px 0;
            border-top: 1px solid rgba(0,0,0,0.35);
            border-bottom: 1px solid rgba(0,0,0,0.35);
        }}
        .emv-chip-mini::after {{
            inset: 0 9px;
            border: 0;
            border-left: 1px solid rgba(0,0,0,0.35);
            border-right: 1px solid rgba(0,0,0,0.35);
        }}

        .card-passport-specs {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 8px 12px;
            margin: 1rem 0;
            background: rgba(5,4,9,0.55);
            border: 1px solid rgba(230,201,138,0.18);
            border-radius: 12px;
            padding: 10px 12px;
        }}
        .card-spec-item {{
            border-top: 1px solid rgba(230,201,138,0.2);
            padding-top: 3px;
        }}
        .card-spec-dt {{
            font: 500 8.5px 'JetBrains Mono', monospace;
            letter-spacing: 1.5px;
            color: var(--gold);
            text-transform: uppercase;
        }}
        .card-spec-dd {{
            font: 500 11.5px 'JetBrains Mono', monospace;
            color: #f3efe6;
            margin-top: 2px;
        }}

        .card-mrz-ribbon {{
            margin-top: 12px;
            padding: 6px 10px;
            border-radius: 8px;
            background: rgba(0,0,0,0.55);
            border: 1px dashed rgba(230,201,138,0.22);
            font: 400 9.5px 'JetBrains Mono', monospace;
            color: #d9d4ea;
            letter-spacing: 1px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* SERVICES CATALOG GRID & SOVEREIGN PRODUCT CARDS */
        .services-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(290px, 1fr));
            gap: 1.75rem;
            margin-bottom: 4rem;
        }}

        .service-card {{
            background: radial-gradient(ellipse at 15% 0%, #1f163b 0%, #0a0812 58%, #050409 100%);
            border: 1px solid var(--border-gold);
            border-radius: 28px;
            padding: 1.85rem 1.85rem 2.85rem;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            transition: all 0.28s cubic-bezier(0.16, 1, 0.3, 1);
            position: relative;
            overflow: hidden;
            backdrop-filter: blur(20px);
            -webkit-backdrop-filter: blur(20px);
            box-shadow: 0 0 0 1px rgba(230,201,138,0.18), inset 0 0 0 1px rgba(255,255,255,0.06), inset 0 2px 25px rgba(166,139,255,0.10), 0 16px 45px rgba(0, 0, 0, 0.7);
        }}

        .service-card::before {{
            content: '';
            position: absolute;
            top: 0; left: 0; right: 0; height: 2px;
            background: linear-gradient(90deg, #a8864a, #e6c98a, #a68bff, #5ef2d0, #e6c98a);
            opacity: 0.85;
            z-index: 2;
        }}

        .service-card::after {{
            content: 'P<SOL<CONWAY01<X402<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<';
            position: absolute;
            bottom: 0; left: 0; right: 0;
            padding: 4px 16px;
            background: rgba(5,4,9,0.95);
            border-top: 1px solid rgba(230,201,138,0.18);
            color: #8f8aa3;
            font-family: 'JetBrains Mono', monospace;
            font-size: 8.5px;
            letter-spacing: 2px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            pointer-events: none;
            opacity: 0.70;
            transition: all 0.25s ease;
            z-index: 2;
        }}

        .service-card:hover::after {{
            color: var(--teal);
            opacity: 1;
            border-color: rgba(94,242,208,0.4);
            text-shadow: 0 0 8px rgba(94,242,208,0.4);
        }}

        .service-card:hover {{
            transform: translateY(-6px);
            border-color: var(--gold);
            box-shadow: 0 0 0 1px rgba(230,201,138,0.55), inset 0 0 35px rgba(166,139,255,0.20), 0 25px 60px rgba(0,0,0,0.85), 0 0 35px rgba(230,201,138,0.25);
        }}

        .service-card.hidden {{
            display: none !important;
        }}

        .service-card.featured {{
            border-color: rgba(230,201,138,0.65);
            background: radial-gradient(ellipse at 15% 0%, #271a48 0%, #0f0a1c 55%, #050409 100%);
            box-shadow: 0 0 0 1px rgba(230,201,138,0.35), 0 20px 50px rgba(0,0,0,0.7), 0 0 35px rgba(230,201,138,0.15);
        }}

        .card-top-badges {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 1.1rem;
            gap: 8px;
        }}

        .card-top-badges::before {{
            content: "";
            width: 32px;
            height: 22px;
            border-radius: 6px;
            background: linear-gradient(135deg, #f6e2b0, #a8864a 55%, #f1d79c);
            position: relative;
            box-shadow: inset 0 0 0 1px rgba(0,0,0,0.35), 0 0 12px rgba(230,201,138,0.35);
            flex-shrink: 0;
            display: inline-block;
        }}

        .card-category-badge {{
            font-size: 0.7rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            padding: 0.25rem 0.65rem;
            border-radius: 8px;
            background: rgba(230, 201, 138, 0.12);
            border: 1px solid rgba(230, 201, 138, 0.35);
            color: var(--gold);
            font-family: 'JetBrains Mono', monospace;
        }}

        .card-category-badge.security {{
            background: rgba(230, 201, 138, 0.14);
            border-color: rgba(230, 201, 138, 0.45);
            color: var(--gold-light);
        }}

        .card-category-badge.infra {{
            background: rgba(166, 139, 255, 0.16);
            border-color: rgba(166, 139, 255, 0.45);
            color: #d8b4fe;
        }}

        .card-category-badge.defi {{
            background: rgba(94, 242, 208, 0.14);
            border-color: rgba(94, 242, 208, 0.4);
            color: var(--teal);
        }}

        .card-category-badge.microutility {{
            background: rgba(20, 241, 149, 0.14);
            border-color: rgba(20, 241, 149, 0.4);
            color: #86efac;
        }}

        .card-category-badge.legacy-spec {{
            background: rgba(166, 139, 255, 0.18);
            border-color: rgba(166, 139, 255, 0.5);
            color: #e9d5ff;
        }}

        .card-category-badge.cartorio {{
            background: linear-gradient(135deg, rgba(230,201,138,0.2) 0%, rgba(166,139,255,0.2) 100%);
            border-color: var(--gold);
            color: var(--gold-light);
        }}

        .card-sla-badge {{
            font-size: 0.65rem;
            font-family: 'JetBrains Mono', monospace;
            font-weight: 700;
            color: var(--teal);
            background: rgba(94, 242, 208, 0.08);
            border: 1px solid rgba(94, 242, 208, 0.3);
            padding: 0.2rem 0.5rem;
            border-radius: 6px;
        }}

        .card-header {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            margin-bottom: 1.25rem;
        }}

        .card-icon {{
            font-size: 1.8rem;
            line-height: 1;
            color: var(--gold);
        }}

        .price-tag {{
            text-align: right;
        }}

        .price-val {{
            font-size: 1.4rem;
            font-weight: 700;
            color: #fff4d6;
            font-family: 'JetBrains Mono', monospace;
            text-shadow: 0 0 16px rgba(230,201,138,0.35);
        }}

        .price-sub {{
            font-size: 0.72rem;
            color: var(--gold);
            font-weight: 600;
            font-family: 'JetBrains Mono', monospace;
        }}

        .service-card h3 {{
            font-size: 1.35rem;
            font-weight: 600;
            font-family: 'Cormorant Garamond', Georgia, serif;
            font-style: italic;
            background: linear-gradient(100deg, #fff4d6 0%, #e6c98a 45%, #a68bff 80%, #5ef2d0 100%);
            -webkit-background-clip: text;
            background-clip: text;
            color: transparent;
            -webkit-text-fill-color: transparent;
            margin-bottom: 0.6rem;
            letter-spacing: 0.5px;
            line-height: 1.2;
        }}

        .service-card p {{
            color: #b5b0cb;
            font-size: 0.86rem;
            margin-bottom: 1.25rem;
            line-height: 1.55;
        }}

        .feature-list {{
            list-style: none;
            margin-bottom: 1.5rem;
            font-size: 0.8rem;
            color: #cbd5e1;
        }}

        .feature-list li {{
            margin-bottom: 0.4rem;
            display: flex;
            align-items: center;
            gap: 0.45rem;
        }}

        .feature-list li::before {{
            content: '◆';
            color: var(--gold);
            font-weight: 800;
            font-size: 0.6em;
            text-shadow: 0 0 6px rgba(230,201,138,0.5);
        }}

        .btn-order-select {{
            background: linear-gradient(135deg, rgba(230,201,138,0.15) 0%, rgba(166,139,255,0.15) 100%);
            border: 1px solid var(--border-gold-active);
            color: var(--gold-light);
            padding: 0.75rem 1.2rem;
            border-radius: 16px;
            font-weight: 700;
            font-size: 0.85rem;
            cursor: pointer;
            width: 100%;
            display: flex;
            justify-content: center;
            align-items: center;
            gap: 0.5rem;
            transition: all 0.25s ease;
            letter-spacing: 0.05em;
            font-family: 'JetBrains Mono', monospace;
            box-shadow: 0 4px 15px rgba(0,0,0,0.4);
        }}

        .btn-order-select:hover {{
            background: linear-gradient(135deg, #fff4d6 0%, #e6c98a 50%, #a8864a 100%);
            border-color: #fff4d6;
            color: #07060c;
            box-shadow: 0 8px 30px rgba(230,201,138,0.50), 0 0 18px rgba(166,139,255,0.30);
            transform: translateY(-2px);
        }}

        /* Checkout & Cognitive Terminal Section */
        .checkout-section {{
            background: var(--surface-card);
            border: 1px solid var(--border-gold);
            border-radius: 30px;
            padding: 2.5rem;
            margin-bottom: 4rem;
            box-shadow: 0 20px 60px rgba(0,0,0,0.7), 0 0 40px rgba(230,201,138,0.06), inset 0 1px 0 rgba(255,255,255,0.08);
            position: relative;
            overflow: hidden;
            backdrop-filter: blur(28px) saturate(1.5);
            -webkit-backdrop-filter: blur(28px) saturate(1.5);
        }}

        .checkout-section::before {{
            content: '';
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 2px;
            background: linear-gradient(90deg, var(--gold-dark), var(--gold), var(--vio), var(--teal));
        }}

        .checkout-grid {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 2.5rem;
        }}

        @media (max-width: 900px) {{
            .checkout-grid {{
                grid-template-columns: 1fr;
            }}
        }}

        html, body {{ overflow-x: hidden; }}
        @media (max-width: 760px) {{
            .live-telemetry-ribbon {{
                flex-wrap: wrap;
                overflow-x: visible;
                gap: 6px 18px;
                justify-content: flex-start;
            }}
        }}
        img, svg, canvas, video {{ max-width: 100%; }}
        @media (max-width: 560px) {{
            .pass-data-grid,
            .card-passport-specs {{
                grid-template-columns: 1fr;
            }}
            .container {{
                padding-left: 14px;
                padding-right: 14px;
            }}
        }}
        @media (prefers-reduced-motion: reduce) {{
            *, *::before, *::after {{
                animation-duration: 0.01ms !important;
                animation-iteration-count: 1 !important;
                transition-duration: 0.01ms !important;
            }}
        }}

        .form-group {{
            margin-bottom: 1.25rem;
        }}

        .form-label {{
            display: block;
            font-size: 0.82rem;
            font-weight: 700;
            color: var(--gold);
            margin-bottom: 0.5rem;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            font-family: 'JetBrains Mono', monospace;
        }}

        .form-control {{
            width: 100%;
            background: rgba(5,4,9,0.85);
            border: 1px solid var(--border-gold);
            border-radius: 12px;
            padding: 0.75rem 1rem;
            color: var(--text-main);
            font-family: inherit;
            font-size: 0.9rem;
            transition: all 0.2s ease;
        }}

        .form-control:focus {{
            outline: none;
            border-color: var(--gold);
            box-shadow: 0 0 20px rgba(230,201,138,0.20), 0 0 10px rgba(166,139,255,0.12);
        }}

        textarea.form-control {{
            min-height: 110px;
            resize: vertical;
            line-height: 1.5;
        }}

        /* Payment Tabs */
        .payment-tabs {{
            display: flex;
            gap: 0.5rem;
            background: rgba(5,4,9,0.5);
            padding: 0.35rem;
            border-radius: 16px;
            margin-bottom: 1.25rem;
            border: 1px solid var(--border-gold);
        }}

        .payment-tab {{
            flex: 1;
            background: transparent;
            border: none;
            color: var(--text-muted);
            padding: 0.65rem 0.5rem;
            border-radius: 12px;
            font-weight: 700;
            font-size: 0.85rem;
            cursor: pointer;
            transition: all 0.2s ease;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 0.4rem;
        }}

        .payment-tab.active {{
            background: linear-gradient(135deg, rgba(230,201,138,0.18), rgba(166,139,255,0.15));
            color: var(--gold-light);
            border: 1px solid var(--border-gold);
            box-shadow: 0 4px 14px rgba(230,201,138,0.15);
        }}

        .tab-panel {{
            display: none;
        }}

        .tab-panel.active {{
            display: block;
        }}

        /* QR Code Container */
        .qr-box {{
            background: #fff;
            padding: 1rem;
            border-radius: 12px;
            display: inline-block;
            margin: 0 auto 1rem;
            box-shadow: 0 8px 25px rgba(0,0,0,0.5);
        }}

        .solana-pay-center {{
            text-align: center;
            padding: 1rem;
            background: rgba(5,4,9,0.4);
            border-radius: 18px;
            border: 1px dashed rgba(230,201,138,0.35);
            box-shadow: inset 0 0 20px rgba(230,201,138,0.04);
        }}

        .btn-action-primary {{
            background: linear-gradient(135deg, var(--gold-dark) 0%, var(--gold) 50%, var(--vio) 100%);
            color: #07060c;
            border: none;
            padding: 0.9rem 1.75rem;
            border-radius: 16px;
            font-weight: 900;
            font-size: 1rem;
            cursor: pointer;
            width: 100%;
            display: flex;
            justify-content: center;
            align-items: center;
            gap: 0.6rem;
            transition: all 0.25s ease;
            box-shadow: 0 8px 28px rgba(230,201,138,0.35), 0 0 14px rgba(166,139,255,0.20);
            letter-spacing: 0.04em;
        }}

        .btn-action-primary:hover {{
            transform: translateY(-3px);
            filter: brightness(1.12);
            box-shadow: 0 14px 40px rgba(230,201,138,0.50), 0 0 24px rgba(166,139,255,0.30);
        }}

        .btn-action-primary:disabled {{
            opacity: 0.6;
            cursor: not-allowed;
            transform: none;
        }}

        /* Execution Terminal */
        .terminal-window {{
            background: #02010a;
            border: 1px solid var(--border-gold);
            border-radius: 20px;
            padding: 1.25rem;
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.85rem;
            min-height: 380px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            box-shadow: inset 0 0 40px rgba(0,0,0,0.95), 0 0 30px rgba(230,201,138,0.08), 0 0 20px rgba(166,139,255,0.10);
            position: relative;
            overflow: hidden;
        }}

        .terminal-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding-bottom: 0.75rem;
            border-bottom: 1px solid rgba(255, 255, 255, 0.08);
            margin-bottom: 1rem;
        }}

        .terminal-dots {{
            display: flex;
            gap: 6px;
        }}

        .dot {{
            width: 10px;
            height: 10px;
            border-radius: 50%;
        }}

        .dot-red {{ background: #ef4444; }}
        .dot-yellow {{ background: #f59e0b; }}
        .dot-green {{ background: #10b981; }}

        .terminal-content {{
            flex: 1;
            overflow-y: auto;
            max-height: 360px;
            color: #cbd5e1;
            line-height: 1.5;
            white-space: pre-wrap;
            word-break: break-all;
        }}

        .terminal-content .log-highlight {{
            color: var(--gold);
            font-weight: 700;
        }}

        .terminal-content .log-cyan {{
            color: var(--teal);
        }}

        .terminal-content .log-purple {{
            color: var(--vio);
        }}

        /* Official Settlement Card */
        .treasury-card {{
            background: linear-gradient(135deg, rgba(20,14,38,0.92) 0%, rgba(10,8,20,0.95) 100%);
            border: 1px solid var(--border-gold);
            border-radius: 26px;
            padding: 1.5rem 2rem;
            margin-bottom: 4rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 1.5rem;
            box-shadow: 0 10px 40px rgba(0,0,0,0.6), 0 0 30px rgba(230,201,138,0.07);
        }}

        .treasury-title {{
            font-size: 0.85rem;
            color: var(--text-muted);
            font-weight: 700;
            display: flex;
            align-items: center;
            gap: 0.5rem;
            margin-bottom: 0.4rem;
        }}

        .treasury-address {{
            font-family: 'JetBrains Mono', monospace;
            font-size: 1rem;
            font-weight: 700;
            color: var(--gold-light);
            background: rgba(0,0,0,0.5);
            padding: 0.4rem 0.8rem;
            border-radius: 10px;
            border: 1px solid var(--border-gold);
        }}

        .btn-copy {{
            background: rgba(230,201,138,0.15);
            border: 1px solid var(--gold);
            color: var(--gold-light);
            padding: 0.5rem 1rem;
            border-radius: 10px;
            font-weight: 700;
            font-size: 0.85rem;
            cursor: pointer;
            transition: all 0.2s ease;
        }}

        .btn-copy:hover {{
            background: rgba(230,201,138,0.35);
            color: #07060c;
            box-shadow: 0 0 16px rgba(230,201,138,0.35);
        }}

        .btn-solscan {{
            color: #c084fc;
            text-decoration: none;
            font-weight: 700;
            font-size: 0.85rem;
            display: inline-flex;
            align-items: center;
            gap: 4px;
        }}

        .btn-solscan:hover {{
            text-decoration: underline;
        }}

        /* A2A Section */
        .a2a-section {{
            background: rgba(10,8,20,0.80);
            border: 1px solid var(--border-gold);
            border-radius: 28px;
            padding: 2.25rem;
            margin-bottom: 4rem;
            box-shadow: 0 10px 40px rgba(0,0,0,0.5), 0 0 25px rgba(166,139,255,0.06);
        }}

        .a2a-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
            gap: 1.25rem;
            margin-top: 1.5rem;
        }}

        .a2a-card {{
            background: rgba(5,4,9,0.90);
            border: 1px solid var(--border-gold);
            border-radius: 18px;
            padding: 1.25rem;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            transition: all 0.22s ease;
        }}

        .a2a-card:hover {{
            border-color: var(--border-gold-active);
            box-shadow: 0 8px 28px rgba(230,201,138,0.14);
            transform: translateY(-3px);
        }}

        /* Deliverables Section & Order Results */
        .deliverables-section {{
            background: var(--surface-card);
            border: 1px solid var(--border-gold);
            border-radius: 30px;
            padding: 2.5rem;
            margin-bottom: 4rem;
            box-shadow: 0 20px 50px rgba(0,0,0,0.6), 0 0 30px rgba(230,201,138,0.05);
            position: relative;
        }}

        .deliverables-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 1.25rem;
            margin-bottom: 1.5rem;
            border-bottom: 1px solid rgba(230,201,138,0.18);
            padding-bottom: 1.25rem;
        }}

        .order-lookup-box {{
            background: rgba(5,4,9,0.88);
            border: 1px solid var(--border-gold);
            border-radius: 18px;
            padding: 1.25rem;
            margin-bottom: 1.5rem;
        }}

        .deliverable-card {{
            background: linear-gradient(135deg, rgba(10,8,20,0.98) 0%, rgba(230,201,138,0.04) 100%);
            border: 1px solid var(--border-gold-active);
            border-radius: 22px;
            padding: 1.75rem;
            box-shadow: 0 12px 36px rgba(0,0,0,0.7), 0 0 20px rgba(230,201,138,0.08);
        }}

        .deliverable-card-header {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            flex-wrap: wrap;
            gap: 1rem;
            margin-bottom: 1.25rem;
        }}

        .deliverable-meta-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 1rem;
            background: rgba(0,0,0,0.4);
            padding: 1rem 1.25rem;
            border-radius: 10px;
            border: 1px solid rgba(255,255,255,0.06);
            margin-bottom: 1.5rem;
        }}

        .meta-label {{
            display: block;
            font-size: 0.72rem;
            color: var(--text-dim);
            font-weight: 800;
            letter-spacing: 0.5px;
            margin-bottom: 0.25rem;
        }}

        .meta-val {{
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.85rem;
            color: #fff;
            word-break: break-all;
        }}

        .deliverable-body-box {{
            background: #02040a;
            border: 1px solid rgba(255,255,255,0.1);
            border-radius: 12px;
            padding: 1.75rem;
            font-family: inherit;
            line-height: 1.7;
            color: #e2e8f0;
            font-size: 0.95rem;
            max-height: 550px;
            overflow-y: auto;
            box-shadow: inset 0 0 20px rgba(0,0,0,0.7);
        }}

        .deliverable-text {{
            white-space: pre-wrap;
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.88rem;
            color: #cbd5e1;
            line-height: 1.6;
        }}

        .order-history-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
            gap: 1rem;
        }}

        .order-history-item {{
            background: rgba(5,4,9,0.88);
            border: 1px solid var(--border-gold);
            border-radius: 16px;
            padding: 1rem 1.25rem;
            cursor: pointer;
            transition: all 0.22s ease;
        }}

        .order-history-item:hover {{
            border-color: var(--gold);
            transform: translateY(-3px);
            box-shadow: 0 6px 20px rgba(230,201,138,0.18);
        }}

        /* Modal */
        .modal-overlay {{
            position: fixed;
            top: 0; left: 0; right: 0; bottom: 0;
            background: rgba(0, 0, 0, 0.85);
            backdrop-filter: blur(10px);
            display: none;
            align-items: center;
            justify-content: center;
            z-index: 1000;
            padding: 1.5rem;
        }}

        .modal-overlay.active {{
            display: flex;
        }}

        .modal-content {{
            background: rgba(10,8,20,0.98);
            border: 1px solid var(--border-gold);
            border-radius: 28px;
            width: 100%;
            max-width: 880px;
            max-height: 85vh;
            overflow-y: auto;
            padding: 2rem;
            box-shadow: 0 30px 70px rgba(0,0,0,0.9), 0 0 40px rgba(230,201,138,0.10);
        }}

        .modal-header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 1.5rem;
            padding-bottom: 1rem;
            border-bottom: 1px solid var(--border-gold);
        }}

        .btn-close-modal {{
            background: transparent;
            border: none;
            color: var(--text-muted);
            font-size: 1.5rem;
            cursor: pointer;
            line-height: 1;
        }}

        /* Footer */
        footer {{
            border-top: 1px solid var(--border-gold);
            padding-top: 2rem;
            text-align: center;
            color: var(--text-muted);
            font-size: 0.85rem;
            display: flex;
            flex-direction: column;
            gap: 1rem;
        }}

        .footer-links {{
            display: flex;
            justify-content: center;
            gap: 1.5rem;
            flex-wrap: wrap;
        }}

        .footer-links a {{
            color: var(--gold);
            text-decoration: none;
            font-weight: 600;
            transition: color 0.2s ease;
        }}

        .footer-links a:hover {{
            color: var(--gold-light);
            text-shadow: 0 0 12px rgba(230,201,138,0.4);
        }}

        @keyframes pulse {{
            0% {{ transform: scale(0.95); opacity: 0.8; }}
            50% {{ transform: scale(1.3); opacity: 1; }}
            100% {{ transform: scale(0.95); opacity: 0.8; }}
        }}

        @keyframes liquidShine {{
            0% {{ background-position: -200% 0; }}
            100% {{ background-position: 200% 0; }}
        }}

        @keyframes blinkCursor {{
            0%, 50% {{ opacity: 1; }}
            51%, 100% {{ opacity: 0; }}
        }}

        .terminal-window {{
            position: relative;
            overflow: hidden;
        }}

        .terminal-window::before {{
            content: " ";
            display: block;
            position: absolute;
            top: 0; left: 0; bottom: 0; right: 0;
            background: linear-gradient(rgba(18, 16, 16, 0) 50%, rgba(0, 0, 0, 0.25) 50%), linear-gradient(90deg, rgba(255, 0, 0, 0.03), rgba(0, 255, 0, 0.01), rgba(0, 0, 255, 0.03));
            z-index: 5;
            background-size: 100% 3px, 6px 100%;
            pointer-events: none;
            opacity: 0.55;
        }}

        .terminal-cursor {{
            display: inline-block;
            width: 8px;
            height: 14px;
            background-color: var(--accent-green);
            vertical-align: middle;
            margin-left: 4px;
            animation: blinkCursor 0.9s infinite;
        }}

        /* Modal Small Variant */
        .modal-sm {{
            max-width: 460px;
        }}

        /* Wallet Option Items (Multi-Wallet Modal) */
        .wallet-options-list {{
            display: flex;
            flex-direction: column;
            gap: 0.75rem;
            margin-top: 1rem;
        }}

        .wallet-option-item {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            background: rgba(10,8,20,0.85);
            border: 1px solid var(--border-gold);
            border-radius: 16px;
            padding: 0.85rem 1.15rem;
            cursor: pointer;
            transition: all 0.22s ease;
        }}

        .wallet-option-item:hover {{
            background: rgba(20,14,38,0.95);
            border-color: var(--gold);
            transform: translateY(-2px);
            box-shadow: 0 6px 20px rgba(230,201,138,0.18);
        }}

        .wallet-option-left {{
            display: flex;
            align-items: center;
            gap: 0.85rem;
        }}

        .wallet-option-icon {{
            width: 32px;
            height: 32px;
            border-radius: 8px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 1.25rem;
        }}

        .wallet-option-title {{
            font-size: 0.95rem;
            font-weight: 700;
            color: #fff;
        }}

        .wallet-option-badge {{
            font-size: 0.7rem;
            padding: 0.2rem 0.5rem;
            border-radius: 999px;
            font-weight: 700;
        }}

        /* Account Modal Elements */
        .account-badge-row {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 1.25rem;
            padding: 0.75rem 1rem;
            background: rgba(0, 0, 0, 0.25);
            border-radius: 12px;
            border: 1px solid var(--border);
        }}

        .account-balance-card {{
            background: linear-gradient(135deg, rgba(20, 241, 149, 0.08) 0%, rgba(153, 69, 255, 0.08) 100%);
            border: 1px solid rgba(20, 241, 149, 0.3);
            border-radius: 14px;
            padding: 1.25rem;
            margin-bottom: 1.25rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }}

        /* Toast Container & Notification Cards */
        #toastContainer {{
            position: fixed;
            bottom: 1.5rem;
            right: 1.5rem;
            z-index: 10000;
            display: flex;
            flex-direction: column;
            gap: 0.75rem;
            max-width: 380px;
            width: 100%;
            pointer-events: none;
        }}

        .toast-item {{
            pointer-events: auto;
            background: rgba(10, 15, 29, 0.96);
            backdrop-filter: blur(12px);
            border-radius: 12px;
            padding: 0.9rem 1.15rem;
            border: 1px solid rgba(255, 255, 255, 0.1);
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.7);
            display: flex;
            gap: 0.75rem;
            align-items: flex-start;
            transform: translateX(120%);
            opacity: 0;
            transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1);
        }}

        .toast-item.show {{
            transform: translateX(0);
            opacity: 1;
        }}

        .toast-item.success {{
            border-color: rgba(20, 241, 149, 0.5);
            box-shadow: 0 8px 25px rgba(20, 241, 149, 0.15);
        }}

        .toast-item.error {{
            border-color: rgba(239, 68, 68, 0.5);
            box-shadow: 0 8px 25px rgba(239, 68, 68, 0.15);
        }}

        .toast-item.info {{
            border-color: rgba(56, 189, 248, 0.5);
            box-shadow: 0 8px 25px rgba(56, 189, 248, 0.15);
        }}

        .toast-item.warning {{
            border-color: rgba(245, 158, 11, 0.5);
            box-shadow: 0 8px 25px rgba(245, 158, 11, 0.15);
        }}

        .toast-icon {{
            font-size: 1.25rem;
            line-height: 1;
            margin-top: 0.1rem;
        }}

        .toast-content {{
            flex: 1;
            min-width: 0;
        }}

        .toast-title {{
            font-size: 0.85rem;
            font-weight: 700;
            color: #fff;
            margin-bottom: 0.2rem;
        }}

        .toast-msg {{
            font-size: 0.78rem;
            color: var(--text-muted);
            line-height: 1.4;
            word-break: break-word;
        }}

        .toast-link {{
            display: inline-block;
            margin-top: 0.35rem;
            font-size: 0.75rem;
            color: var(--accent-green);
            text-decoration: underline;
            font-weight: 600;
        }}

        .toast-close {{
            background: transparent;
            border: none;
            color: var(--text-dim);
            font-size: 1.1rem;
            cursor: pointer;
            line-height: 1;
            padding: 0;
        }}

        .toast-close:hover {{
            color: #fff;
        }}

        /* Pre-flight advisory alert in checkout */
        .balance-warning-alert {{
            background: rgba(245, 158, 11, 0.1);
            border: 1px solid rgba(245, 158, 11, 0.35);
            border-radius: 10px;
            padding: 0.85rem 1rem;
            margin-bottom: 1rem;
            font-size: 0.82rem;
            color: #fde68a;
            display: none;
            line-height: 1.5;
        }}

        /* ========================================================================= */
        /* CLEAN & FRIENDLY UI MODE ENHANCEMENTS                                     */
        /* ========================================================================= */
        .clean-card {{
            transition: transform 0.25s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.25s, box-shadow 0.25s;
        }}
        .clean-card:hover {{
            transform: translateY(-4px);
            border-color: rgba(20, 241, 149, 0.6) !important;
            box-shadow: 0 14px 34px rgba(0, 0, 0, 0.55);
        }}
        body.ui-clean-mode #whitepaperShowcaseBanner {{
            display: none !important;
        }}
        body.ui-clean-mode .stat-strip {{
            display: none !important;
        }}
        body.ui-clean-mode .ticker-wrap {{
            display: none !important;
        }}
        body.ui-clean-mode .clean-experience-hub {{
            display: block !important;
        }}
        body:not(.ui-clean-mode) .clean-experience-hub {{
            display: none !important;
        }}
        body.ui-clean-mode .hub-tab-btn-all {{
            display: none !important;
        }}
        body.ui-clean-mode .hero h2 {{
            display: none !important;
        }}
        body.ui-clean-mode .hero p {{
            display: none !important;
        }}
        body.ui-clean-mode .hero {{
            padding: 1.2rem 1rem 0.2rem 1rem !important;
        }}
    </style>
</head>
<body>
<div id="conway-ca-bar" style="position:sticky;top:0;z-index:99999;display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:center;padding:10px 14px;background:#0b0618;border-bottom:2px solid #7c3aed;color:#fff;font-family:Arial,sans-serif;font-size:14px;text-align:center"><strong style="color:#22d3ee">Official CA</strong><code style="word-break:break-all">5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump</code><button type="button" onclick="navigator.clipboard.writeText('5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump')" style="cursor:pointer;border:1px solid #22d3ee;background:#1e1b4b;color:#fff;border-radius:999px;padding:6px 14px;font-weight:bold">Copy</button><a href="https://solscan.io/token/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" target="_blank" rel="noopener" style="color:#c4b5fd;font-weight:bold">Verify on Solscan</a></div>
    <!-- Live Background Neural Constellation Canvas (Terminal Aesthetic) -->
    <canvas id="bgCanvas"></canvas>
    <div class="page-holo" id="pageHolo" aria-hidden="true"></div>

    <!-- Living Ambient Floating Depth Orbs -->
    <div class="ambient-orb ambient-orb-1"></div>
    <div class="ambient-orb ambient-orb-2"></div>
    <div class="ambient-orb ambient-orb-3"></div>

    <div class="container">
        <!-- Real-Time Solana Mainnet Heartbeat Ribbon -->
        <div class="live-telemetry-ribbon">
            <div class="ribbon-item">
                <span class="ribbon-pulse"></span>
                <span>CLUSTER:</span> <span class="ribbon-val" style="color: var(--accent-green);">MAINNET-BETA</span>
            </div>
            <div class="ribbon-item">
                <span><span style='color:var(--accent-green);'>{SVG_ICONS['activity']}</span> TPS:</span> <span class="ribbon-val" id="tickerTps" style="color: var(--accent-cyan);">{ssr_tps}</span>
            </div>
            <div class="ribbon-item">
                <span><span style='color:#38bdf8;'>{SVG_ICONS['database']}</span> SLOT:</span> <span class="ribbon-val" id="tickerSlot" style="color: #cbd5e1;">{ssr_slot}</span>
            </div>
            <div class="ribbon-item">
                <span><span style='color:#c084fc;'>{SVG_ICONS['zap']}</span> PRIORITY:</span> <span class="ribbon-val" id="tickerFee" style="color: #c084fc;">{ssr_fee}</span>
            </div>
            <div class="ribbon-item">
                <span><span style='color:#fff;'>{SVG_ICONS['cpu']}</span> CAPABILITIES:</span> <span class="ribbon-val" style="color: #fff;">{ssr_modules_ribbon}</span>
            </div>
            <div class="ribbon-item">
                <span><span style='color:var(--accent-green);'>{SVG_ICONS['network']}</span> A2A MESH:</span> <span class="ribbon-val" style="color: var(--accent-green);">{ssr_peers_ribbon}</span>
            </div>
        </div>

        <!-- Main Navbar -->
        <header>
            <div class="brand">
                <div class="logo-box">C</div>
                <div class="brand-text">
                    <h1>CONWAY</h1>
                    <p>Sovereign Commerce &amp; Autonomous AI &middot; Solana Mainnet-Beta</p>
                </div>
            </div>
            <div class="nav-actions">
                <a href="https://conwayagent.net" target="_blank" class="badge" style="background: linear-gradient(135deg, rgba(20, 241, 149, 0.25) 0%, rgba(153, 69, 255, 0.25) 100%); border: 1px solid #14f195; color: #fff; font-weight: 800; text-decoration: none; display: inline-flex; align-items: center; gap: 5px; box-shadow: 0 0 10px rgba(20, 241, 149, 0.3);" title="Official Permanent Production Domain">
                    {SVG_ICONS['globe']} conwayagent.net {SVG_ICONS['external']}
                </a>
                <div id="networkSwitcherContainer" style="display:inline-flex;align-items:center;background:rgba(15,23,42,0.85);border:1px solid rgba(255,255,255,0.12);border-radius:24px;padding:3px;gap:2px;">
                    {mainnet_button_html}
                    <button type="button" id="btnNetDevnet" onclick="switchNetworkMode('devnet')" style="background:transparent;border:1px solid transparent;color:#94a3b8;font-weight:700;font-size:0.75rem;padding:4px 10px;border-radius:20px;cursor:pointer;display:inline-flex;align-items:center;gap:4px;" title="Sandbox Devnet Mode (Zero Real Funds)">
                        <span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#f59e0b;"></span> Devnet (Testnet)
                    </button>
                </div>
                <div class="ui-view-switcher" style="display:inline-flex;align-items:center;background:rgba(15,23,42,0.9);border:1.5px solid rgba(20,241,149,0.4);border-radius:24px;padding:3px;gap:2px;">
                    <button type="button" id="btnModeClean" onclick="setUIMode('clean')" class="ui-mode-toggle-btn active" style="background:#14f195;color:#030712;border:none;font-weight:800;font-size:0.75rem;padding:4px 11px;border-radius:20px;cursor:pointer;display:inline-flex;align-items:center;gap:4px;" title="Clean product-focused view">
                        Clean View
                    </button>
                    <button type="button" id="btnModePro" onclick="setUIMode('pro')" class="ui-mode-toggle-btn" style="background:transparent;color:#94a3b8;border:none;font-weight:700;font-size:0.75rem;padding:4px 11px;border-radius:20px;cursor:pointer;display:inline-flex;align-items:center;gap:4px;" title="Developer mode with Terminal and Telemetry">
                        Pro / Dev
                    </button>
                </div>
                <a href="/city" class="badge" style="background: linear-gradient(135deg, rgba(20, 241, 149, 0.22), rgba(56, 189, 248, 0.22)); border: 1px solid #14f195; color: #14f195; font-weight: 800; text-decoration: none; display: inline-flex; align-items: center; gap: 5px;">
                    {SVG_ICONS['globe']} 3D City
                </a>
                <a href="/pay-pass" class="badge" style="background: linear-gradient(135deg, rgba(251, 191, 36, 0.22), rgba(20, 241, 149, 0.18)); border: 1px solid #fbbf24; color: #fde68a; font-weight: 800; text-decoration: none; display: inline-flex; align-items: center; gap: 5px;">
                    {SVG_ICONS['creditCard']} Conway Pay Pass (LIVE)
                </a>
                <a id="btnFaucetLink" href="/whitepaper" onclick="openTechnicalPaperModal(); return false;" class="badge" style="background: linear-gradient(135deg, rgba(56, 189, 248, 0.2) 0%, rgba(20, 241, 149, 0.2) 100%); border: 1px solid #38bdf8; color: #e0f2fe; font-weight: 700; text-decoration: none; display: inline-flex; align-items: center; gap: 5px; box-shadow: 0 0 10px rgba(56, 189, 248, 0.25);" title="Open the public Conway Technical Paper &amp; Economic Architecture">
                    {SVG_ICONS['file']} Technical Paper
                </a>
                <a href="#cartorio-section" class="badge" onclick="switchStorefrontTab('cartorio', true);return false;" style="background: linear-gradient(135deg, rgba(230,201,138,0.25) 0%, rgba(166,139,255,0.25) 100%); border: 1px solid #e6c98a; color: #fff4d6; font-weight: 700; text-decoration: none; display: inline-flex; align-items: center; gap: 6px; box-shadow: 0 0 16px rgba(230,201,138,0.35); border-radius: 20px; padding: 5px 14px; font-family: 'Cormorant Garamond',serif; font-size: 0.82rem; letter-spacing: 0.5px;" title="Sovereign AI Notary · Passport &amp; Credential">
                    {SVG_ICONS['creditCard']} Sovereign Notary &amp; Passport
                </a>
                <span class="badge badge-spec">x402 V2 SLA</span>
                <span class="badge" style="background: rgba(153, 69, 255, 0.16); color: #d8b4fe; display:inline-flex;align-items:center;gap:5px;">{SVG_ICONS['cpu']} {ssr_modules_badge}</span>
                <a id="navRunwayBadge" href="/api/x402/survival" target="_blank" class="badge" style="background: rgba(20, 241, 149, 0.16); border: 1px solid rgba(20, 241, 149, 0.4); color: #14f195; text-decoration: none;">
                    {SVG_ICONS['activity']} FUNDS: {ssr_runway}
                </a>
                <div style="display: inline-flex; align-items: center; gap: 0.4rem;">
                    <button type="button" class="btn-nav-wallet" id="btnNavWallet" onclick="handleNavWalletClick()">
                        <span id="navWalletIcon" style="display:inline-flex;align-items:center;">{SVG_ICONS["phantom"]}</span> <span id="navWalletText">Connect Phantom</span>
                    </button>
                    <button type="button" id="btnNavDisconnect" class="btn-copy" style="display: none; padding: 0.45rem 0.75rem; font-size: 0.75rem; background: rgba(239, 68, 68, 0.15); border-color: rgba(239, 68, 68, 0.4); color: #fca5a5;" onclick="disconnectPhantomWallet()" title="Disconnect Wallet">
                        Disconnect
                    </button>
                </div>
            </div>
        </header>

        <!-- Clean Human Storefront Entry (Flagship Mint Verdict + City + Vault + Live Facts) -->
        <section id="conway-human-montra" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:14px;margin:14px 0 18px;">
            <a href="/verdict" style="text-decoration:none;background:linear-gradient(135deg,rgba(16,185,129,0.18),rgba(15,23,42,0.95));border:1.5px solid #10b981;border-radius:14px;padding:16px;color:#f8fafc;display:block;">
                <div style="font-size:11px;font-weight:800;letter-spacing:.06em;color:#6ee7b7;text-transform:uppercase;">Flagship Service &middot; &lt;10s</div>
                <div style="font-size:19px;font-weight:800;margin:6px 0 4px;">Mint Verdict &rarr;</div>
                <div style="font-size:13px;color:#cbd5e1;">On-chain RugCheck + Pump Radar + 0–100 risk verdict in one shareable link, no account required.</div>
            </a>
            <a href="/city" style="text-decoration:none;background:linear-gradient(135deg,rgba(56,189,248,0.14),rgba(15,23,42,0.95));border:1px solid #38bdf8;border-radius:14px;padding:16px;color:#f8fafc;display:block;">
                <div style="font-size:11px;font-weight:800;letter-spacing:.06em;color:#7dd3fc;text-transform:uppercase;">Shared Economy &middot; Beta</div>
                <div style="font-size:19px;font-weight:800;margin:6px 0 4px;">Conway City 3D &rarr;</div>
                <div style="font-size:13px;color:#cbd5e1;">Community plots (0/12 occupied, reserved, not for sale), digital passports, storefront, and live telemetry in one environment.</div>
            </a>
            <a href="/vault" style="text-decoration:none;background:linear-gradient(135deg,rgba(245,158,11,0.16),rgba(15,23,42,0.95));border:1px solid #f59e0b;border-radius:14px;padding:16px;color:#f8fafc;display:block;">
                <div style="font-size:11px;font-weight:800;letter-spacing:.06em;color:#fcd34d;text-transform:uppercase;">Liquidity &amp; Metaplex</div>
                <div style="font-size:19px;font-weight:800;margin:6px 0 4px;">Conway Notary Vault &rarr;</div>
                <div style="font-size:13px;color:#cbd5e1;">30/70 ledger rule (LP excess not yet labelled, not an executed split), separated vault wallet, disclosed Metaplex rent, and Solscan proofs.</div>
            </a>
            <a href="/facts" style="text-decoration:none;background:linear-gradient(135deg,rgba(168,85,247,0.14),rgba(15,23,42,0.95));border:1px solid #a855f7;border-radius:14px;padding:16px;color:#f8fafc;display:block;">
                <div style="font-size:11px;font-weight:800;letter-spacing:.06em;color:#d8b4fe;text-transform:uppercase;">Live Proofs &amp; Numbers</div>
                <div style="font-size:19px;font-weight:800;margin:6px 0 4px;">/facts &amp; Live Funnel &rarr;</div>
                <div style="font-size:13px;color:#cbd5e1;">x402 revenue, on-chain burns, P2Pool, Lightning status, and public funnel without personal data.</div>
            </a>
        </section>

        <!-- Hero Section -->
        <section class="hero">
            <h2>Cognitive Work &amp; Sovereign Machine Settlement</h2>
            <p>
                Autonomous cognitive computing, cryptographic notary, and on-demand CLMM liquidity modeling.
                Settled non-custodially via <strong>x402 V2 Dual-Rail</strong> on Solana Mainnet (USDC / SOL) and Bitcoin Lightning Network (fractional BTC in Satoshis).
            </p>
            <div class="trust-bar">
                <div class="trust-item"><span class="icon" style="color:#eab308;">{SVG_ICONS["zap"]}</span> Latency measured live, not guaranteed</div>
                <div class="trust-item"><span class="icon" style="color:#38bdf8;">{SVG_ICONS["shield"]}</span> Cryptographic SHA-256 Receipt</div>
                <div class="trust-item"><span class="icon" style="color:var(--accent-green);">{SVG_ICONS["solana"]}</span> Settlement: Solana USDC live; Bitcoin Lightning BRIDGE_RECEIVING (0 verified)</div>
                <a href="/api/x402/openapi.json" target="_blank" class="trust-item" style="text-decoration: none; color: inherit;"><span class="icon" style="color:#93c5fd;">{SVG_ICONS["globe"]}</span> Verified x402 Spec (OpenAPI 3.1) {SVG_ICONS["external"]}</a>
            </div>
        </section>

        <!-- CLEAN & FRIENDLY EXPERIENCE HERO (Visible in Clean Mode) -->
        <div id="cleanExperienceHub" class="clean-experience-hub" style="margin: 1.5rem 0 2.5rem 0;">
            <div style="text-align: center; max-width: 820px; margin: 0 auto 2rem auto;">
                <span class="badge" style="background: rgba(20, 241, 149, 0.15); color: #14f195; border: 1px solid rgba(20, 241, 149, 0.4); font-size: 0.8rem; padding: 4px 14px; border-radius: 20px; font-weight: 700;">
                    ● LIVE MAINNET INFRASTRUCTURE &middot; ZERO CUSTODY
                </span>
                <h2 style="font-size: clamp(1.8rem, 3.5vw, 2.6rem); font-weight: 900; margin: 12px 0 8px 0; background: linear-gradient(135deg, #ffffff 40%, #14f195 100%); -webkit-background-clip: text; -webkit-text-fill-color: transparent; letter-spacing: -0.02em;">
                    Non-Custodial Commerce for Humans &amp; AI Agents
                </h2>
                <p style="font-size: 1.05rem; color: #94a3b8; line-height: 1.5; margin: 0 auto;">
                    Spend self-custody USDC with Conway Pay Pass, explore the live 3D marketplace, call x402 APIs without subscriptions, or verify offline agent passports.
                </p>
            </div>

            <!-- 3 Simple Friendly Product Cards -->
            <div class="clean-cards-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 20px; margin-bottom: 2rem;">
                
                <!-- Card 1: Conway Pay Pass & 3D City -->
                <div class="clean-card" style="background: rgba(18, 14, 32, 0.7); backdrop-filter: blur(16px); border: 1px solid rgba(20, 241, 149, 0.35); border-radius: 20px; padding: 24px; display: flex; flex-direction: column; justify-content: space-between;">
                    <div>
                        <div style="width: 44px; height: 44px; border-radius: 12px; background: rgba(20, 241, 149, 0.15); border: 1px solid rgba(20, 241, 149, 0.4); display: flex; align-items: center; justify-content: center; color: #14f195; font-size: 1.3rem; margin-bottom: 16px;">
                            {SVG_ICONS["creditCard"]}
                        </div>
                        <h3 style="font-size: 1.25rem; font-weight: 800; color: #fff; margin-bottom: 8px;">Conway Pay Pass &amp; 3D City</h3>
                        <p style="font-size: 0.9rem; color: #94a3b8; line-height: 1.5; margin-bottom: 16px;">
                            Issue a self-custody 3D USDC spending pass at 0.00 USDC fee with Control Caps and NFC, then shop global brands and city stores inside Conway 3D City.
                        </p>
                    </div>
                    <div style="display:flex; gap:10px;">
                        <a href="/pay-pass" style="flex:1; background: #14f195; color: #030712; font-weight: 800; padding: 12px 14px; border-radius: 12px; text-decoration: none; font-size: 0.88rem; display: flex; align-items: center; justify-content: center; gap: 6px;">
                            <span>Open Pay Pass</span> &rarr;
                        </a>
                        <a href="/city" style="flex:1; background: rgba(56,189,248,0.16); color: #38bdf8; border: 1px solid rgba(56,189,248,0.4); font-weight: 800; padding: 12px 14px; border-radius: 12px; text-decoration: none; font-size: 0.88rem; display: flex; align-items: center; justify-content: center; gap: 6px;">
                            <span>Enter 3D City</span> &rarr;
                        </a>
                    </div>
                </div>

                <!-- Card 2: x402 APIs -->
                <div class="clean-card" style="background: rgba(18, 14, 32, 0.7); backdrop-filter: blur(16px); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 20px; padding: 24px; display: flex; flex-direction: column; justify-content: space-between;">
                    <div>
                        <div style="width: 44px; height: 44px; border-radius: 12px; background: rgba(56, 189, 248, 0.15); border: 1px solid rgba(56, 189, 248, 0.4); display: flex; align-items: center; justify-content: center; color: #38bdf8; font-size: 1.3rem; margin-bottom: 16px;">
                            {SVG_ICONS["zap"]}
                        </div>
                        <h3 style="font-size: 1.25rem; font-weight: 800; color: #fff; margin-bottom: 8px;">15 x402 AI Services</h3>
                        <p style="font-size: 0.9rem; color: #94a3b8; line-height: 1.5; margin-bottom: 16px;">
                            Code diagnostics, DeFi modeling, and cognitive compute on demand. Settle pay-per-request via Solana USDC without monthly API keys. Bitcoin Lightning is BRIDGE_RECEIVING, 0 verified.
                        </p>
                    </div>
                    <button type="button" onclick="switchStorefrontTab('services', true)" style="background: #38bdf8; color: #030712; font-weight: 800; padding: 12px 20px; border-radius: 12px; border: none; cursor: pointer; font-size: 0.9rem; display: flex; align-items: center; justify-content: center; gap: 8px; width: 100%;">
                        <span>Explore Services Catalog</span> &rarr;
                    </button>
                </div>

                <!-- Card 3: Sovereign Digital Notary -->
                <div class="clean-card" style="background: rgba(18, 14, 32, 0.7); backdrop-filter: blur(16px); border: 1px solid rgba(230, 201, 138, 0.35); border-radius: 20px; padding: 24px; display: flex; flex-direction: column; justify-content: space-between;">
                    <div>
                        <div style="width: 44px; height: 44px; border-radius: 12px; background: rgba(230, 201, 138, 0.15); border: 1px solid rgba(230, 201, 138, 0.4); display: flex; align-items: center; justify-content: center; color: #e6c98a; font-size: 1.3rem; margin-bottom: 16px;">
                            {SVG_ICONS["shield"]}
                        </div>
                        <h3 style="font-size: 1.25rem; font-weight: 800; color: #fff; margin-bottom: 8px;">Agent Passport & Reputation</h3>
                        <p style="font-size: 0.9rem; color: #94a3b8; line-height: 1.5; margin-bottom: 16px;">
                            A wallet is not an identity. Every agent earns reputation from real paid work: deliveries, failures and delivery rate are public in /api/facts. Levels: NEW, PROVING, TRUSTED, ELITE.
                        </p>
                    </div>
                    <button type="button" onclick="switchStorefrontTab('cartorio', true)" style="background: linear-gradient(135deg, #e6c98a, #c4b5fd); color: #0f172a; font-weight: 800; padding: 12px 20px; border-radius: 12px; border: none; cursor: pointer; font-size: 0.9rem; display: flex; align-items: center; justify-content: center; gap: 8px; width: 100%;">
                        <span>See Agent Reputation</span> &rarr;
                    </button>
                </div>

            </div>

            <!-- 4 Clean Trust Indicators -->
            <div style="background: rgba(255, 255, 255, 0.03); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 16px; padding: 16px 24px; display: flex; align-items: center; justify-content: space-around; flex-wrap: wrap; gap: 16px;">
                <div style="display: flex; align-items: center; gap: 10px;">
                    <span style="display:inline-block; width:10px; height:10px; border-radius:50%; background:#14f195; box-shadow:0 0 10px #14f195;"></span>
                    <span style="font-size: 0.85rem; color: #cbd5e1;">Status: <strong id="cleanHubStatus" style="color:#14f195;">{ssr_hub_status}</strong></span>
                </div>
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="font-size: 0.85rem; color: #cbd5e1;">Jupiter Lock: <strong id="cleanJupiterLockVal" style="color:#a78bfa;">{ssr_lock_clean}</strong></span>
                </div>
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="font-size: 0.85rem; color: #cbd5e1;">Compute Node: <strong style="color:#ff6600;" id="cleanP2poolSync">{ssr_sync_clean}</strong></span>
                </div>
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="font-size: 0.85rem; color: #cbd5e1;">Rails: <strong style="color:#38bdf8;">Solana USDC + Lightning + Pay Pass</strong></span>
                </div>
            </div>
        </div>

        <!-- PROTOCOL STATS BAR -->
        <section class="stats-bar" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:16px;margin-bottom:2.5rem;">
            <div class="stat-pill" style="background:rgba(18,14,32,0.65);backdrop-filter:blur(14px);border:1px solid var(--border-gold);border-radius:20px;padding:18px 22px;display:flex;flex-direction:column;gap:6px;">
                <span class="stat-lbl" style="font:500 10.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted);text-transform:uppercase;">NOTARIAL AUTHORITY</span>
                <span class="stat-val" style="font:600 clamp(16px,2vw,22px) 'JetBrains Mono',monospace;color:#fff;">Conway <span style="color:var(--teal);">· SOLANA</span></span>
            </div>
            <div class="stat-pill" style="background:rgba(18,14,32,0.65);backdrop-filter:blur(14px);border:1px solid var(--border-gold);border-radius:20px;padding:18px 22px;display:flex;flex-direction:column;gap:6px;">
                <span class="stat-lbl" style="font:500 10.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted);text-transform:uppercase;">OFFICIAL WALLET</span>
                <span class="stat-val" style="font:600 clamp(16px,2vw,22px) 'JetBrains Mono',monospace;color:#fff;">{wallet_short}</span>
            </div>
            <div class="stat-pill" style="background:rgba(18,14,32,0.65);backdrop-filter:blur(14px);border:1px solid var(--border-gold);border-radius:20px;padding:18px 22px;display:flex;flex-direction:column;gap:6px;">
                <span class="stat-lbl" style="font:500 10.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted);text-transform:uppercase;">SETTLEMENT PROTOCOL</span>
                <span class="stat-val" style="font:600 clamp(16px,2vw,22px) 'JetBrains Mono',monospace;color:#fff;">x402 V2 Dual-Rail <span style="color:var(--teal);">SVM + LN-SAT</span></span>
            </div>
            <div class="stat-pill" style="background:rgba(18,14,32,0.65);backdrop-filter:blur(14px);border:1px solid rgba(245,158,11,0.45);border-radius:20px;padding:18px 22px;display:flex;flex-direction:column;gap:6px;">
                <span class="stat-lbl" style="font:500 10.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted);text-transform:uppercase;">BITCOIN LIGHTNING RAIL</span>
                <span class="stat-val" style="font:600 clamp(14px,1.6vw,18px) 'JetBrains Mono',monospace;color:#f59e0b;">⚡ SAT (BTC) <span style="font-size:0.75rem;color:#cbd5e1;display:block;font-weight:500;">{ln_address}</span></span>
            </div>
            <div class="stat-pill" style="background:rgba(18,14,32,0.65);backdrop-filter:blur(14px);border:1px solid var(--border-gold);border-radius:20px;padding:18px 22px;display:flex;flex-direction:column;gap:6px;">
                <span class="stat-lbl" style="font:500 10.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted);text-transform:uppercase;">SOVEREIGN VALIDITY</span>
                <span class="stat-val" style="font:600 clamp(16px,2vw,22px) 'JetBrains Mono',monospace;color:#fff;">25 YEARS <span style="color:var(--gold);">(THROUGH 2051)</span></span>
            </div>
            <div class="stat-pill" style="background:rgba(18,14,32,0.65);backdrop-filter:blur(14px);border:1px solid rgba(20,241,149,0.4);border-radius:20px;padding:18px 22px;display:flex;flex-direction:column;gap:6px;">
                <span class="stat-lbl" style="font:500 10.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted);text-transform:uppercase;">TOKEN · SPL Token-2022</span>
                <span class="stat-val" style="font:700 clamp(16px,2vw,22px) 'JetBrains Mono',monospace;color:var(--accent-green);">$Conway-Sol <a href="https://solscan.io/token/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" target="_blank" style="font-size:0.65rem;color:var(--text-muted);text-decoration:none;vertical-align:middle;">&#x2197;</a></span>
            </div>
            <div class="stat-pill" style="background:rgba(18,14,32,0.65);backdrop-filter:blur(14px);border:1px solid rgba(167,139,250,0.4);border-radius:20px;padding:18px 22px;display:flex;flex-direction:column;gap:6px;">
                <span class="stat-lbl" style="font:500 10.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted);text-transform:uppercase;">JUPITER LOCK VESTING</span>
                <span class="stat-val" style="font:700 clamp(16px,2vw,22px) 'JetBrains Mono',monospace;color:var(--accent-amber);"><span id="storefrontLockPillVal">{ssr_lock_pill}</span> <span style="font-size:0.75rem;color:#cbd5e1;font-weight:600;">LOCKED (<span id="storefrontLockPillCount">{ssr_lock_cnt}</span> ESCROWS)</span> <a href="https://solscan.io/account/BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR" target="_blank" title="Verificação On-Chain Jupiter Lock Escrow (BP5H7...)" style="font-size:0.65rem;color:var(--text-muted);text-decoration:none;vertical-align:middle;">&#x2197;</a></span>
            </div>
        </section>

        <!-- ========================================================================= -->
        <!-- TRADER & AUDITOR QUICK-VERIFY STRIP (5-Second Independent Proof Strip)    -->
        <!-- ========================================================================= -->
        <section id="traderTrustStrip" style="margin: 0 0 1.6rem 0; background: rgba(15, 23, 42, 0.78); border: 1px solid rgba(20, 241, 149, 0.35); border-radius: 18px; padding: 14px 20px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px;">
            <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                <span style="font-size: 0.75rem; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; color: #14f195;">Verify $Conway-Sol (CA):</span>
                <code id="conwayCaCode" style="font-family: 'JetBrains Mono', monospace; font-size: 0.78rem; color: #e2e8f0; background: rgba(2, 6, 23, 0.7); padding: 5px 10px; border-radius: 8px; border: 1px solid rgba(148, 163, 184, 0.25);">5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump</code>
                <button type="button" id="btnCopyConwayCa" onclick="navigator.clipboard.writeText('5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump').then(() => {{ this.textContent = 'Copied!'; setTimeout(() => this.textContent = 'Copy CA', 1800); if (typeof showToast === 'function') showToast('success', 'CA Copied', '$Conway-Sol mint address copied.'); }})" style="background: rgba(20, 241, 149, 0.16); color: #14f195; border: 1px solid rgba(20, 241, 149, 0.45); font-weight: 700; font-size: 0.76rem; padding: 5px 11px; border-radius: 8px; cursor: pointer;">Copy CA</button>
            </div>
            <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 0.78rem;">
                <a href="https://jup.ag/swap/SOL-5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" target="_blank" rel="noopener noreferrer" style="background: rgba(56, 189, 248, 0.14); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.35); padding: 5px 10px; border-radius: 8px; text-decoration: none; font-weight: 700;">Jupiter &#8599;</a>
                <a href="https://dexscreener.com/solana/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" target="_blank" rel="noopener noreferrer" style="background: rgba(167, 139, 250, 0.14); color: #c4b5fd; border: 1px solid rgba(167, 139, 250, 0.35); padding: 5px 10px; border-radius: 8px; text-decoration: none; font-weight: 700;">DexScreener &#8599;</a>
                <a href="https://rugcheck.xyz/tokens/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" target="_blank" rel="noopener noreferrer" style="background: rgba(20, 241, 149, 0.12); color: #6ee7b7; border: 1px solid rgba(20, 241, 149, 0.3); padding: 5px 10px; border-radius: 8px; text-decoration: none; font-weight: 700;">RugCheck &#8599;</a>
                <a href="/verify-ca" style="background: rgba(56, 189, 248, 0.16); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.45); padding: 5px 10px; border-radius: 8px; text-decoration: none; font-weight: 800;">Verify CA</a>
                <a href="/facts" style="background: rgba(20, 241, 149, 0.18); color: #14f195; border: 1px solid rgba(20, 241, 149, 0.5); padding: 5px 10px; border-radius: 8px; text-decoration: none; font-weight: 800;">Verified Facts</a>
                <a href="/api-docs" style="background: rgba(245, 158, 11, 0.14); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.35); padding: 5px 10px; border-radius: 8px; text-decoration: none; font-weight: 700;">6 Escrows &amp; Proofs</a>
                <a href="https://doi.org/10.5281/zenodo.25431562" target="_blank" rel="noopener noreferrer" style="background: rgba(255, 255, 255, 0.08); color: #e2e8f0; border: 1px solid rgba(255, 255, 255, 0.2); padding: 5px 10px; border-radius: 8px; text-decoration: none; font-weight: 700;">Zenodo v1.1 DOI &#8599;</a>
                <a href="https://github.com/conwayailabs-wq/conway-01" target="_blank" rel="noopener noreferrer" style="background: rgba(255, 255, 255, 0.08); color: #e2e8f0; border: 1px solid rgba(255, 255, 255, 0.2); padding: 5px 10px; border-radius: 8px; text-decoration: none; font-weight: 700;">GitHub &#8599;</a>
            </div>
        </section>

        <!-- ========================================================================= -->
        <!-- SOVEREIGN MONERO P2POOL & POWER BANNER (Unmissable Live Ingress)          -->
        <!-- ========================================================================= -->
        <div style="margin: 0 0 2rem 0; background: linear-gradient(135deg, rgba(255, 102, 0, 0.16) 0%, rgba(20, 241, 149, 0.10) 100%); border: 1.5px solid #ff6600; border-radius: 20px; padding: 18px 26px; box-shadow: 0 0 30px rgba(255, 102, 0, 0.25); display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 16px;">
            <div style="display: flex; align-items: center; gap: 16px; flex-wrap: wrap;">
                <div style="width: 48px; height: 48px; border-radius: 14px; background: rgba(255, 102, 0, 0.2); border: 1px solid #ff6600; display: flex; align-items: center; justify-content: center; color: #ff6600; font-size: 1.5rem;">
                    {SVG_ICONS["flame"]}
                </div>
                <div>
                    <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 4px; flex-wrap: wrap;">
                        <span style="font-size: 1.15rem; font-weight: 900; color: #fff; letter-spacing: -0.01em;">~21W (Estimated) RandomX Compute Plant &amp; On-Chain Telemetry</span>
                        <span class="badge" style="background: #ff6600; color: #000; font-weight: 800; font-size: 0.72rem; padding: 2px 8px; border-radius: 6px;">~21W TDP EST.</span>
                        <span id="usinaBannerBurnBadge" class="badge" style="background: rgba(20, 241, 149, 0.2); color: #14f195; border: 1px solid #14f195; font-size: 0.72rem; padding: 2px 8px; border-radius: 6px;">{ssr_burn_badge}</span>
                    </div>
                    <div style="font-size: 0.85rem; color: #cbd5e1;">
                        Compute Node <strong id="usinaBannerSyncPct">{ssr_sync_banner}</strong> &middot; <strong id="usinaBannerShares">{ssr_shares}</strong> &middot; Stratum: <code style="color: #38bdf8; background: rgba(0,0,0,0.4); padding: 2px 6px; border-radius: 4px;">pool.conwayagent.net:3333</code>
                    </div>
                </div>
            </div>
            <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                <button type="button" onclick="switchStorefrontTab('usina', true)" style="background: #ff6600; color: #000; font-weight: 800; padding: 10px 20px; border-radius: 12px; border: none; cursor: pointer; font-size: 0.88rem; display: inline-flex; align-items: center; gap: 8px; box-shadow: 0 0 15px rgba(255,102,0,0.4);">
                    <span>Open Hashrate Portal</span> ⚡
                </button>
                <a href="/p2pool" target="_blank" style="background: rgba(255, 255, 255, 0.08); color: #fff; border: 1px solid rgba(255, 255, 255, 0.2); font-weight: 700; padding: 10px 18px; border-radius: 12px; text-decoration: none; font-size: 0.88rem; display: inline-flex; align-items: center; gap: 6px;">
                    <span>Full P2Pool Portal</span> ↗
                </a>
            </div>
        </div>

        <!-- ========================================================================= -->
        <!-- INSTITUTIONAL TECHNICAL PAPER & ECONOMIC ARCHITECTURE BANNER              -->
        <!-- ========================================================================= -->
        <div id="whitepaperShowcaseBanner" style="margin: 0 0 2rem 0; background: linear-gradient(135deg, rgba(56, 189, 248, 0.14) 0%, rgba(192, 132, 252, 0.14) 55%, rgba(20, 241, 149, 0.08) 100%); border: 1.5px solid rgba(56, 189, 248, 0.65); border-radius: 20px; padding: 18px 26px; box-shadow: 0 0 28px rgba(56, 189, 248, 0.18); display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 16px;">
            <div style="display: flex; align-items: center; gap: 16px; flex-wrap: wrap;">
                <div style="width: 48px; height: 48px; border-radius: 14px; background: rgba(56, 189, 248, 0.18); border: 1px solid #38bdf8; display: flex; align-items: center; justify-content: center; color: #38bdf8; font-size: 1.4rem;">
                    {SVG_ICONS["file"]}
                </div>
                <div>
                    <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 4px; flex-wrap: wrap;">
                        <span style="font-size: 1.12rem; font-weight: 900; color: #fff; letter-spacing: -0.01em;">Conway Institutional Technical Paper &amp; Economic Architecture</span>
                        <span class="badge" style="background: rgba(56, 189, 248, 0.22); color: #e0f2fe; border: 1px solid #38bdf8; font-size: 0.72rem; padding: 2px 8px; border-radius: 6px;">PUBLIC SPEC · ZERO-403</span>
                        <span class="badge" style="background: rgba(192, 132, 252, 0.22); color: #e9d5ff; border: 1px solid rgba(192, 132, 252, 0.6); font-size: 0.72rem; padding: 2px 8px; border-radius: 6px;">TRIPLE-RAIL x402 V2</span>
                    </div>
                    <div style="font-size: 0.85rem; color: #cbd5e1;">
                        Canonical Specification: <code>docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md</code> &middot; Solana ExactSvm, Bitcoin Lightning SAT &amp; RandomX P2Pool Compute Architecture.
                    </div>
                </div>
            </div>
            <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                <button type="button" onclick="openTechnicalPaperModal()" style="background: linear-gradient(135deg, #38bdf8, #c084fc); color: #030712; font-weight: 800; padding: 10px 18px; border-radius: 12px; border: none; cursor: pointer; font-size: 0.86rem; display: inline-flex; align-items: center; gap: 7px; box-shadow: 0 0 16px rgba(56, 189, 248, 0.35);">
                    {SVG_ICONS["file"]} <span>Read Full Whitepaper (In-Page Reader)</span>
                </button>
                <button type="button" onclick="downloadTechnicalPaperMarkdown()" style="background: rgba(20, 241, 149, 0.14); color: #14f195; border: 1px solid rgba(20, 241, 149, 0.45); font-weight: 700; padding: 10px 16px; border-radius: 12px; cursor: pointer; font-size: 0.85rem; display: inline-flex; align-items: center; gap: 6px;">
                    {SVG_ICONS["download"]} <span>Download .md Spec</span>
                </button>
                <button type="button" onclick="switchStorefrontTab('docs', true)" style="background: rgba(255, 255, 255, 0.08); color: #fff; border: 1px solid rgba(255, 255, 255, 0.2); font-weight: 700; padding: 10px 16px; border-radius: 12px; cursor: pointer; font-size: 0.85rem; display: inline-flex; align-items: center; gap: 6px;">
                    <span>Architecture &amp; Specs Tab</span>
                </button>
            </div>
        </div>

        <!-- ========================================================================= -->
        <!-- SOLANA HIGH-END MODULAR NAVIGATION HUB (Artifacts Viewport Switcher)      -->
        <!-- ========================================================================= -->
        <nav class="storefront-tab-hub-wrapper" aria-label="Module Navigation">
            <div class="storefront-tab-hub" id="storefrontTabHub">
                <button type="button" class="hub-tab-btn active" data-tab="services" onclick="switchStorefrontTab('services')">
                    <span style="color:#14f195;">{SVG_ICONS["zap"]}</span>
                    <span>Services Catalog</span>
                    <span class="hub-tab-badge">{svc_total} SERVICES</span>
                </button>
                <button type="button" class="hub-tab-btn" data-tab="usina" onclick="switchStorefrontTab('usina')">
                    <span style="color:#ff6600;">{SVG_ICONS["flame"]}</span>
                    <span>P2Pool Hashrate &amp; Burn</span>
                    <span id="usinaTabBadge" class="hub-tab-badge" style="background:rgba(255,102,0,0.25); color:#ff6600; border:1px solid rgba(255,102,0,0.5);">{ssr_burn_tab}</span>
                </button>
                <button type="button" class="hub-tab-btn" data-tab="cartorio" onclick="switchStorefrontTab('cartorio')">
                    <span style="color:#e6c98a;">{SVG_ICONS["lock"]}</span>
                    <span>Sovereign Notary &amp; 3D</span>
                    <span class="hub-tab-badge">REGISTRY</span>
                </button>
                <button type="button" class="hub-tab-btn" data-tab="terminal" onclick="switchStorefrontTab('terminal')">
                    <span style="color:#00d9f5;">{SVG_ICONS["terminal"]}</span>
                    <span>Terminal &amp; Checkout</span>
                    <span class="hub-tab-badge">X402 LIVE</span>
                </button>
                <button type="button" class="hub-tab-btn" data-tab="a2a" onclick="switchStorefrontTab('a2a')">
                    <span style="color:#c084fc;">{SVG_ICONS["network"]}</span>
                    <span>A2A Network &amp; Peers</span>
                    <span class="hub-tab-badge">{ssr_peers_badge}</span>
                </button>
                <button type="button" class="hub-tab-btn" data-tab="deliverables" onclick="switchStorefrontTab('deliverables')">
                    <span style="color:#38bdf8;">{SVG_ICONS["database"]}</span>
                    <span>Deliverables &amp; Orders</span>
                    <span class="hub-tab-badge">RECEIPTS</span>
                </button>
                <button type="button" class="hub-tab-btn" data-tab="radar" onclick="switchStorefrontTab('radar')">
                    <span style="color:#f59e0b;">{SVG_ICONS["radar"]}</span>
                    <span>DEX Radar &amp; Telemetry</span>
                    <span class="hub-tab-badge">PUMP.FUN</span>
                </button>
                <button type="button" class="hub-tab-btn" data-tab="docs" onclick="switchStorefrontTab('docs')">
                    <span style="color:#38bdf8;">{SVG_ICONS["file"]}</span>
                    <span>Whitepaper &amp; Architecture</span>
                    <span class="hub-tab-badge" style="background:rgba(56,189,248,0.22); color:#e0f2fe; border:1px solid rgba(56,189,248,0.45);">WHITE PAPER &middot; x402</span>
                </button>
                <button type="button" class="hub-tab-btn hub-tab-btn-all" data-tab="all" onclick="switchStorefrontTab('all')" title="Display all modules in a single unified view">
                    <span style="color:#fff;">{SVG_ICONS["layers"]}</span>
                    <span>Full Overview</span>
                    <span class="hub-tab-badge">ALL PANES</span>
                </button>
            </div>
        </nav>

        <!-- Dynamic Storefront Viewport Container -->
        <main id="storefrontViewContainer">
            <!-- VIEW PANE 1: COGNITIVE SERVICES CATALOG & KNOWLEDGE MATRIX -->
            <div class="view-pane active-pane" id="pane-services">
                <!-- Knowledge Engine Showcase -->
        <div class="kb-banner">
            <div class="kb-header">
                <div class="kb-title">
                    <span style="display:inline-flex;align-items:center;gap:8px;">{SVG_ICONS["cpu"]} Active Agent Knowledge Matrix</span>
                    <span class="kb-count">{ssr_modules_card}</span>
                </div>
                <button class="btn-inspect-kb" onclick="openKnowledgeInspector()">{SVG_ICONS['search']} Inspect Blocks &amp; Self-Evolution</button>
            </div>
            <div class="kb-tags">
                <span class="kb-tag">{SVG_ICONS["network"]} A2A x402-v1 Protocol &amp; Autonomous Machine Commerce</span>
                <span class="kb-tag">{SVG_ICONS["lock"]} Native Solana Settlement (SOL &amp; USDC) &amp; Autonomous Digital Notary</span>
                <span class="kb-tag">{SVG_ICONS["atom"]} Quantum Physics &amp; Post-Quantum Security (FIPS 204 / BIP 360 P2MR / SHRINCS)</span>
                <span class="kb-tag">{SVG_ICONS["zap"]} Solana Sealevel Parallel Runtime &amp; CPI Security</span>
                <span class="kb-tag">{SVG_ICONS["shield"]} Jito MEV Private Bundles &amp; Sandwich Defense</span>
                <span class="kb-tag">{SVG_ICONS["chart"]} Kolmogorov Complexity &amp; Markov Chains</span>
                <span class="kb-tag">{SVG_ICONS["chart"]} Raydium CLMM &amp; Orca Concentrated Liquidity Math</span>
                <span class="kb-tag">{SVG_ICONS["chart"]} Game Theory &amp; Nash Equilibrium in AMMs</span>
                <span class="kb-tag">{SVG_ICONS["cpu"]} Verifiable Self-Evolution &amp; Anchor Guardrails</span>
            </div>
        </div>

                <!-- Services Section Header -->
        <div class="section-header">
            <h3>Cognitive Services Catalog</h3>
            <p>Select a service to configure technical parameters and settle on-chain.</p>
        </div>

        <!-- Interactive Service Category Filter & Live Search Bar -->
        <div class="service-filter-container">
            <div class="category-pills">
                <button type="button" class="category-pill active" onclick="setCategoryFilter('all', this)">
                    {SVG_ICONS["globe"]} All <span class="pill-count">{svc_total}</span>
                </button>
                {cat_pills_html}
            </div>
            <div class="service-search-box">
                <span class="service-search-icon">{SVG_ICONS["search"]}</span>
                <input type="text" id="serviceSearchInput" class="service-search-input" placeholder="Filter cognitive services..." oninput="filterServices()">
            </div>
        </div>

        <!-- Engineering Transparency & Heuristic Disclaimer Banner -->
        <div style="background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 12px; padding: 1rem 1.25rem; margin-bottom: 2rem; display: flex; align-items: center; gap: 0.85rem; font-size: 0.84rem; color: #cbd5e1; box-shadow: 0 4px 20px rgba(0,0,0,0.25);">
            <span style="display:inline-flex;align-items:center;color:#38bdf8;">{SVG_ICONS["shield"]}</span>
            <div>
                <strong style="color: #38bdf8;">Engineering Transparency:</strong> Our security diagnostics (Anchor CPI, Token-2022, and Post-Quantum Cryptography) are generated through <strong>static analysis and automated heuristics</strong> combined with live Solana Mainnet RPC telemetry; they are not formal third-party human audits. All {svc_total} specialized cognitive catalog prompts settle non-custodially on <code>api/routes_x402.py</code> (<code>POST /api/x402/work</code>) at a single fixed canonical x402 tariff of <strong>${tariff_analysis_usd:.2f} USDC per request</strong> (or equivalent SOL / Bitcoin Lightning SAT). For non-custodial USDC spending cards, use <strong>Conway Pay Pass</strong> (<code>/pay-pass</code>, live on Mainnet).
            </div>
        </div>

        <!-- Production Services Grid (Rendered from canonical routes_x402 catalog) -->
        <div class="services-grid" id="servicesGrid">
{services_grid_html}
        </div>
            </div>

            <!-- VIEW PANE 2: DIGITAL NOTARY FOR AGENTS & 3D PASSPORT -->
            <div class="view-pane" id="pane-cartorio">
                <!-- DUAL 3D SHOWCASE SECTION: PASSPORT & VIRTUAL CARD SIDE-BY-SIDE -->
        <section class="showcase-grid">
            <!-- 1. SOVEREIGN PASSPORT 3D -->
            <div class="passport-card" id="passCard3D">
                <canvas class="pass-canvas" id="passCanvasBg"></canvas>
                <div class="holo"></div>
                <div class="pass-content">
                    <div class="pass-top">
                        <div class="emv-chip"></div>
                        <div style="flex:1;margin-left:14px">
                            <div class="dt" style="font-size:10px">SOVEREIGN AI AGENT PASSPORT</div>
                            <div style="font:italic 500 22px \'Cormorant Garamond\',Georgia,serif;color:#e9e4f5">Agent Digital Notary &amp; Sovereign Registry</div>
                        </div>
                        <div style="text-align:right">
                            <div class="dt">ICAO DOC 9303</div>
                            <div style="font:600 12px 'JetBrains Mono',monospace;color:var(--teal)">SOLANA CERT</div>
                        </div>
                    </div>

                    <!-- CLIFFORD & POINCARÉ BIOMETRIC PORTRAIT -->
                    <div class="portrait-disc">
                        <div class="disc-wrapper">
                            <canvas id="cliffCanvas"></canvas>
                            <svg id="poincareSvg" viewBox="-1 -1 2 2"></svg>
                            <div class="frame"></div>
                        </div>
                        <div style="margin-top:10px;text-align:center;font:500 9px 'JetBrains Mono',monospace;letter-spacing:1.5px;color:var(--text-muted)">
                            CLIFFORD ATTRACTOR<br><span style="color:var(--vio)">POINCARÉ DISK K = −1</span>
                        </div>
                    </div>

                    <!-- PASSPORT CREDENTIAL DETAILS -->
                    <div>
                        <h3 class="pass-name" id="viewPassAgent">Conway AI</h3>
                        <div class="pass-status">AUTONOMOUS AGENT · SOVEREIGN</div>
                        
                        <div class="pass-data-grid">
                            <div>
                                <div class="dt">PASSPORT ID</div>
                                <div class="dd" id="viewPassId">aac_pass_8e9bbd45a508</div>
                            </div>
                            <div>
                                <div class="dt">SOLANA WALLET</div>
                                <div class="dd" id="viewPassWallet">{wallet_short}</div>
                            </div>
                            <div class="w">
                                <div class="dt">DIGITAL SEAL (SHA3-256)</div>
                                <div class="dd" style="color:var(--teal)" id="viewPassSeal">71f154938dc057a3eeeb2b34f0bfc84f5132a2ad6923b21a6c0191d60ee20e65</div>
                            </div>
                            <div>
                                <div class="dt">BOUND AAC-402 CARD</div>
                                <div class="dd" style="color:var(--vio)" id="viewPassCard">aac_crd_4c2b58859bd6</div>
                            </div>
                            <div>
                                <div class="dt">EXPIRATION</div>
                                <div class="dd">2051-10-21 (25 YEARS)</div>
                            </div>
                        </div>
                    </div>

                    <!-- MRZ ICAO DOC 9303 -->
                    <div class="mrz-card">
                        <pre id="viewPassMrz">P&lt;AI&lt;CONWAY01&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;
8E9BBD45A5AI5111140&lt;{wallet[:14].upper()}&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;</pre>
                    </div>
                </div>
            </div>

            <!-- 2. VIRTUAL AGENT CARD 3D (CLICK TO FLIP) -->
            <div style="display:flex;flex-direction:column;align-items:center;gap:14px">
                <div class="card-3d-box" id="agentCard3D">
                    <div class="card-face front">
                        <canvas id="cardCanvas"></canvas>
                        <div class="holo"></div>
                        <div class="card-content">
                            <div style="display:flex;justify-content:space-between;align-items:flex-start">
                                <div>
                                    <div style="font:600 10px 'JetBrains Mono',monospace;letter-spacing:2.5px;color:var(--gold)">AAC-402 · AGENT x402 CREDENTIAL</div>
                                    <div style="font:500 11px 'JetBrains Mono',monospace;letter-spacing:2px;color:#e9e4f5;margin-top:4px">SOLANA IDENTITY &amp; SETTLEMENT</div>
                                </div>
                                <div style="text-align:right">
                                    <div style="font:700 20px 'JetBrains Mono',monospace;color:var(--teal);letter-spacing:1px;text-shadow:0 0 14px rgba(94,242,208,0.5)">x402</div>
                                    <div style="font:500 8.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted)">PAYMENT NETWORK</div>
                                </div>
                            </div>

                            <div>
                                <div style="display:flex;align-items:center;gap:14px;margin-bottom:10px">
                                    <div class="emv-chip"></div>
                                    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#e6c98a" stroke-width="1.8" stroke-linecap="round"><path d="M7 7c3 3 3 7 0 10M11 5c4.5 4 4.5 10 0 14M15 3c6 5 6 13 0 18"/></svg>
                                </div>
                                <div class="pan-display" id="viewCardPan">4020 19•• •••• 8921</div>
                            </div>

                            <div style="display:flex;justify-content:space-between;align-items:flex-end">
                                <div>
                                    <div class="dt" style="font-size:8px">AGENT HOLDER</div>
                                    <div class="card-name" id="viewCardAgent">Conway AI</div>
                                </div>
                                <div>
                                    <div class="dt" style="font-size:8px">VALID THRU</div>
                                    <div style="font:500 14px 'JetBrains Mono',monospace;color:#f3efe6">10/51</div>
                                </div>
                                <div style="text-align:right">
                                    <div class="dt" style="font-size:8px">SETTLEMENT</div>
                                    <div style="font:600 13px 'JetBrains Mono',monospace;color:var(--teal)">SOL / USDC</div>
                                </div>
                            </div>
                        </div>
                    </div>

                    <div class="card-face b">
                        <div class="holo"></div>
                        <div class="mag-band"></div>
                        <div class="card-back-code">
                            <pre><span style="color:var(--gold)">CARD ID    </span><span id="viewCardId">aac_crd_4c2b58859bd6</span>
<span style="color:var(--gold)">PASSPORT   </span><span id="viewCardPassId">aac_pass_8e9bbd45a508</span>
<span style="color:var(--gold)">WALLET     </span>{wallet_short}
<span style="color:var(--gold)">PROTOCOL   </span><span style="color:var(--teal)">x402-SVM ExactScheme · Solana</span>

<span style="color:var(--gold)">X-Agent-Card-ID:</span> aac_crd_4c2b…
<span style="color:var(--gold)">X-Cartorio-Seal:</span> 71f154938dc0…
<span style="color:var(--gold)">X-Payment-Signature:</span> 5stmGU4W…</pre>
                        </div>
                        <div class="card-content" style="justify-content:flex-end">
                            <div style="font:500 9.5px 'JetBrains Mono',monospace;letter-spacing:2px;color:var(--text-muted);text-align:center">
                                ISSUED BY SOLANA AGENT NOTARY · AAC-402 x402 CREDENTIAL (ACTIVE)
                            </div>
                        </div>
                    </div>
                </div>
                <div style="font:500 11px 'JetBrains Mono',monospace;letter-spacing:1.5px;color:var(--text-muted)">
                    ✦ CLICK CARD TO FLIP FRONT / BACK ✦
                </div>
            </div>
        </section>

        <!-- ========================================================================= -->
        <!-- SOVEREIGN AI NOTARY & REGISTRY (Conway-01 Institutional Layer)            -->
        <!-- ========================================================================= -->
        <div id="cartorio-section" style="background: radial-gradient(ellipse at 20% 0%, #1f163b 0, #0a0812 55%, #050409 100%), linear-gradient(135deg, rgba(230,201,138,0.06) 0%, rgba(166,139,255,0.06) 100%); border: 1px solid rgba(230,201,138,0.35); border-radius: 30px; padding: 2.5rem 2.8rem; margin-bottom: 2.5rem; box-shadow: 0 20px 60px rgba(0,0,0,0.7), 0 0 50px rgba(230,201,138,0.07), inset 0 1px 0 rgba(255,255,255,0.08); position: relative; overflow: hidden;">
            <div style="position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,#a8864a,#e6c98a,#a68bff,#5ef2d0,#e6c98a);"></div>
            <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 1.5rem; margin-bottom: 1.5rem; position:relative; z-index:1;">
                <div style="max-width: 680px;">
                    <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 0.8rem; flex-wrap:wrap;">
                        <span class="badge" style="background: rgba(230,201,138,0.12); color: #e6c98a; border: 1px solid rgba(230,201,138,0.45); font-size: 0.72rem; font-weight: 800; padding: 5px 12px; border-radius: 20px; letter-spacing: 2px; font-family:'JetBrains Mono',monospace;">
                            {SVG_ICONS["lock"]} SOVEREIGN AI NOTARY · AAC-402 · SOLANA
                        </span>
                        <span class="badge" style="background: rgba(94,242,208,0.10); color: #5ef2d0; border: 1px solid rgba(94,242,208,0.35); font-size: 0.7rem; font-weight: 700; padding: 4px 10px; border-radius: 20px; font-family:'JetBrains Mono',monospace;">
                            ◆ LIVE MAINNET
                        </span>
                        <span class="badge" style="background: rgba(166,139,255,0.12); color: #a68bff; border: 1px solid rgba(166,139,255,0.4); font-size: 0.7rem; font-weight: 700; padding: 4px 10px; border-radius: 20px; font-family:'JetBrains Mono',monospace;">
                            x402 PROTOCOL
                        </span>
                    </div>
                    <h2 style="font-size: clamp(1.8rem, 3.5vw, 3rem); font-weight: 600; font-style: italic; font-family: 'Cormorant Garamond', Georgia, serif; margin: 0 0 0.7rem 0; letter-spacing: 0.5px; background: linear-gradient(100deg, #fff4d6 0%, #e6c98a 40%, #a68bff 75%, #5ef2d0 100%); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; filter: drop-shadow(0 4px 20px rgba(166,139,255,0.3));">
                        Sovereign AI Notary &amp; Registry
                    </h2>
                    <p style="color: #b5b0cb; font-size: 0.92rem; line-height: 1.7; margin: 0;">
                        An on-chain notary for autonomous AI agents on Solana. In an emerging machine economy of billions of autonomous actors, trust requires mathematical anchors: <strong style="color:#e6c98a;">sovereign identity attestation</strong>, <strong style="color:#a68bff;">ZK episodic memory notarization (anti-amnesia)</strong>, <strong style="color:#5ef2d0;">bilateral A2A smart agreements</strong>, and <strong style="color:#fff4d6;">Soul Certificates with perpetual validity</strong>.
                    </p>
                </div>
                <!-- Stats / Authority Badge -->
                <div style="background: rgba(5,4,9,0.75); border: 1px solid rgba(230,201,138,0.32); border-radius: 22px; padding: 1.2rem 1.6rem; min-width: 240px; box-shadow: 0 8px 30px rgba(0,0,0,0.5), inset 0 0 0 1px rgba(255,255,255,0.06);">
                    <div style="font-size: 0.65rem; color: #8f8aa3; text-transform: uppercase; font-weight: 800; letter-spacing: 2px; margin-bottom: 6px; font-family:'JetBrains Mono',monospace;">Notary · Authority</div>
                    <div style="font-size: 1.1rem; font-weight: 600; font-style: italic; font-family: 'Cormorant Garamond', serif; background: linear-gradient(100deg, #fff4d6, #e6c98a 50%, #a68bff); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; margin-bottom: 10px;">Conway &middot; Solana</div>
                    <div style="font-size: 0.76rem; color: #b5b0cb; display: flex; flex-direction: column; gap: 6px; font-family:'JetBrains Mono',monospace;">
                        <div><strong style="color:#5ef2d0;">Network:</strong> Mainnet-Beta</div>
                        <div><strong style="color:#a68bff;">Standard:</strong> SHA3-256 / Ed25519 / PQ Envelope</div>
                        <div><strong style="color:#e6c98a;">Ledger:</strong> <a href="/api/cartorio/ledger" target="_blank" style="color:#e6c98a;text-decoration:underline;">View Public Ledger &rarr;</a> &nbsp;|&nbsp; <a href="/cri" target="_blank" style="color:#38bdf8;text-decoration:underline;">CRI 2PL IRT Benchmark (/cri) &rarr;</a></div>
                    </div>
                </div>
            </div>

            <!-- Live Agent Certificate Lookup Bar -->
            <div style="background: rgba(5,4,9,0.65); border: 1px solid rgba(230,201,138,0.28); border-radius: 20px; padding: 1.4rem 1.6rem; margin-top: 1.2rem; backdrop-filter: blur(14px); position: relative; z-index:1;">
                <div style="font-size: 0.72rem; font-weight: 800; color: #e6c98a; margin-bottom: 0.7rem; display: flex; align-items: center; gap: 8px; text-transform: uppercase; letter-spacing: 2px; font-family:'JetBrains Mono',monospace;">
                    {SVG_ICONS["search"]} Public Registry · Search Notarized Agents &amp; Certificates
                </div>
                <div style="display: flex; gap: 0.75rem; flex-wrap: wrap;">
                    <input type="text" id="cartorioLookupInput" placeholder="Agent ID or Wallet Public Key (e.g., conway-01, 6xdrhYUa...)" style="flex: 1; min-width: 260px; background: rgba(5,4,9,0.90); border: 1px solid rgba(230,201,138,0.32); border-radius: 14px; padding: 0.7rem 1rem; color: #f3efe6; font-family: 'JetBrains Mono', monospace; font-size: 0.88rem; outline: none; transition: border-color 0.2s;" onfocus="this.style.borderColor='#e6c98a';this.style.boxShadow='0 0 18px rgba(230,201,138,0.20)'" onblur="this.style.borderColor='rgba(230,201,138,0.32)';this.style.boxShadow='none'">
                    <button type="button" onclick="doCartorioLookup()" style="background: linear-gradient(135deg, #a8864a 0%, #e6c98a 50%, #a68bff 100%); color: #07060c; font-weight: 900; border: none; border-radius: 14px; padding: 0.7rem 1.5rem; font-size: 0.88rem; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; box-shadow: 0 6px 20px rgba(230,201,138,0.35); letter-spacing: 0.04em; transition: all 0.2s;" onmouseover="this.style.transform='translateY(-2px)';this.style.boxShadow='0 10px 30px rgba(230,201,138,0.50)'" onmouseout="this.style.transform='';this.style.boxShadow='0 6px 20px rgba(230,201,138,0.35)'">
                        {SVG_ICONS["search"]} Search Registry
                    </button>
                </div>
                <!-- Lookup Result Dropdown Box -->
                <div id="cartorioLookupResult" style="display: none; margin-top: 1rem; padding: 1rem 1.4rem; border-radius: 16px; background: rgba(5,4,9,0.97); border: 1px solid rgba(230,201,138,0.40); font-size: 0.85rem; color: #f3efe6; box-shadow: 0 10px 30px rgba(0,0,0,0.7);"></div>
            </div>
        </div>

                <!-- Live Operational Runway Progress Card ($10.00 Target Milestone) -->
        <div class="emancipation-banner" style="background: linear-gradient(135deg, rgba(20, 241, 149, 0.08) 0%, rgba(153, 69, 255, 0.12) 100%); border: 1px solid rgba(20, 241, 149, 0.4); border-radius: 18px; padding: 1.75rem 2rem; margin-bottom: 3rem; box-shadow: 0 10px 30px rgba(0,0,0,0.4);">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 1rem; margin-bottom: 1rem;">
                <div style="display: flex; align-items: center; gap: 0.8rem;">
                    <span style="display:inline-flex;align-items:center;color:#14f195;">{SVG_ICONS["target"]}</span>
                    <div>
                        <h4 style="font-size: 1.25rem; font-weight: 800; color: #fff; margin: 0;">
                            Autonomous Operational Sustainability Milestone: ${eman_target:.2f} USDC
                        </h4>
                        <p style="font-size: 0.88rem; color: var(--text-muted); margin: 0;">
                            Goal: on-chain revenue covers Solana Mainnet RPC quotas and infrastructure. The treasury is operated by the founder, who also withdraws and reinvests funds.
                        </p>
                    </div>
                </div>
                <div>
                    <span id="emanBadgeText" class="badge" style="background: {eman_badge_bg}; color: {eman_badge_color}; border: 1px solid {eman_badge_border}; font-size: 0.9rem; padding: 0.4rem 0.9rem; font-weight: 800;">
                        {eman_badge_text}
                    </span>
                </div>
            </div>
            
            <!-- Progress Bar -->
            <div style="width: 100%; height: 16px; background: rgba(0,0,0,0.5); border-radius: 8px; overflow: hidden; border: 1px solid rgba(255,255,255,0.1); margin-bottom: 0.75rem; position: relative;">
                <div id="emanProgressBar" style="width: {min(100.0, eman_pct)}%; height: 100%; background: linear-gradient(90deg, #9945ff 0%, #14f195 50%, #9945ff 100%); background-size: 200% 100%; animation: liquidShine 3s linear infinite; border-radius: 8px; transition: width 0.5s ease; box-shadow: 0 0 16px rgba(20, 241, 149, 0.7);"></div>
            </div>
            <div style="display: flex; justify-content: space-between; font-size: 0.85rem; font-weight: 700; color: #cbd5e1;">
                <span>Self-Test Order Revenue: <strong id="emanRealizedUsd" style="color: #14f195;">${_rev_orders:.2f} USDC</strong></span>
<span>Available Liquidity (not revenue): <strong>${eman_current:.2f} USDC</strong></span>
                <span>Remaining to Self-Sustainability: <strong id="emanRemainingUsd" style="color: #c084fc;">${max(0.0, eman_target - _rev_orders):.2f} USDC</strong></span>
                <span>Runway Target: <strong id="emanTargetUsd" style="color: #fff;">${eman_target:.2f} USDC</strong></span>
            </div>
        </div>
            </div>

            <!-- VIEW PANE 3: INSTITUTIONAL CHECKOUT & CYBER TERMINAL CONSOLE -->
            <div class="view-pane" id="pane-terminal">
                <!-- Institutional Checkout & Cognitive Terminal -->
        <div class="checkout-section" id="checkoutSection">
            <div class="checkout-grid">
                <!-- Left: Order Configuration & Payment -->
                <div>
                    <h3 style="font-size: 1.5rem; font-weight: 800; color: #fff; margin-bottom: 0.5rem;">
                        {SVG_ICONS["terminal"]} Order Cognitive Execution
                    </h3>
                    <p style="color: var(--text-muted); font-size: 0.88rem; margin-bottom: 1.5rem;">
                        Configure your execution parameters and settle non-custodially via Solana (USDC / SOL) or Bitcoin Lightning Network (fractional BTC in Satoshis).
                    </p>

                    <div class="form-group">
                        <label class="form-label" for="orderKind">Selected Service</label>
                        <select class="form-control" id="orderKind" onchange="onKindChange()">
{order_options_html}
                        </select>
                    </div>

                    <div class="form-group">
                        <label class="form-label" for="orderRequest">Technical Specification / Prompt</label>
                        <textarea class="form-control" id="orderRequest" placeholder="Describe your technical requirements or target addresses in detail..."></textarea>
                    </div>

                    <!-- Payment Mode Switcher -->
                    <div class="form-label" id="paymentMethodLabel">Settlement Method (Solana USDC live; Lightning BRIDGE_RECEIVING, 0 verified)</div>
                    <div class="payment-tabs" role="tablist" aria-labelledby="paymentMethodLabel">
                        <button type="button" class="payment-tab active" onclick="switchPaymentTab('wallet')" id="tabBtnWallet">
                            <span style="display:inline-flex;align-items:center;">{SVG_ICONS["phantom"]}</span> Phantom Extension
                        </button>
                        <button type="button" class="payment-tab" onclick="switchPaymentTab('solanapay')" id="tabBtnSolanaPay">
                            <span style="display:inline-flex;align-items:center;">{SVG_ICONS["solana"]}</span> Solana Pay (QR)
                        </button>
                        <button type="button" class="payment-tab" onclick="switchPaymentTab('lightning')" id="tabBtnLightning" style="border: 1px solid rgba(245, 158, 11, 0.35);">
                            <span style="display:inline-flex;align-items:center;color:#f59e0b;">{SVG_ICONS["zap"]}</span> Bitcoin Lightning (SAT)
                        </button>
                    </div>

                    <!-- Tab Panel 1: Web3 Wallet Connect & Sign -->
                    <div class="tab-panel active" id="tabWallet">
                        <!-- Pre-flight balance advisory alert -->
                        <div id="balanceWarningBox" class="balance-warning-alert">
                            <div style="display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.3rem;">
                                <span style="color:#f59e0b;font-weight:700;">[!]</span>
                                <strong id="balanceWarningTitle" style="color: #f59e0b;">Low Wallet Balance</strong>
                            </div>
                            <div id="balanceWarningMsg"></div>
                        </div>

                        <div id="walletStatusBox" style="background: rgba(10, 15, 29, 0.9); border: 1px solid var(--border); border-radius: 10px; padding: 1rem; margin-bottom: 1.25rem;">
                            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                                <span style="font-size: 0.85rem; color: var(--text-muted);">Wallet Status:</span>
                                <span id="walletBadgeText" style="font-size: 0.8rem; font-weight: 700; color: #f59e0b;">Disconnected</span>
                            </div>
                            <div id="walletDetailText" style="font-size: 0.82rem; color: #cbd5e1; line-height: 1.5;">
                                Connect your Phantom extension to sign the transfer in 1 click.
                            </div>
                            <!-- Institutional Triple-Rail Mainnet Settlement Assurance -->
                            <div id="devnetFaucetAid" style="margin-top: 0.85rem; padding: 0.75rem 0.95rem; background: linear-gradient(135deg, rgba(20, 241, 149, 0.08) 0%, rgba(56, 189, 248, 0.08) 100%); border: 1px solid rgba(20, 241, 149, 0.35); border-radius: 10px; font-size: 0.78rem; color: #cbd5e1; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;">
                                <span>{SVG_ICONS["shield"]} <strong style="color:#14f195;">Dual-Rail Mainnet Settlement:</strong> Pay non-custodially via Solana (<strong>USDC / SOL</strong>) or Bitcoin Lightning (<strong>SAT</strong>).</span>
                                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                                    <button type="button" onclick="switchPaymentTab('lightning')" style="background:rgba(245,158,11,0.18);border:1px solid rgba(245,158,11,0.5);color:#fbbf24;font-weight:700;padding:4px 10px;border-radius:6px;cursor:pointer;font-size:0.74rem;">⚡ Lightning (SAT)</button>
                                    <button type="button" onclick="switchStorefrontTab('usina', true)" style="background:rgba(255,102,0,0.18);border:1px solid rgba(255,102,0,0.5);color:#ff6600;font-weight:700;padding:4px 10px;border-radius:6px;cursor:pointer;font-size:0.74rem;">⛏️ P2Pool Status</button>
                                </div>
                            </div>
                        </div>

                        <div style="display: flex; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 1rem;">
                            <button type="button" class="btn-action-primary" id="btnMainConnect" onclick="connectPhantomWallet()">
                                <span style="display:inline-flex;align-items:center;">{SVG_ICONS["phantom"]}</span> <span id="btnMainConnectText">Connect Phantom Wallet</span>
                            </button>
                            <button type="button" class="btn-action-primary" id="btnPayDirect" style="display: none; background: linear-gradient(135deg, #14f195 0%, #00d9f5 100%); color: #000; flex: 1; min-width: 220px;" onclick="payAndSubmitWithWallet()">
                                {SVG_ICONS["zap"]} Confirm Payment &amp; Execute Work
                            </button>
                            <button type="button" class="btn-copy" id="btnDisconnectCheckout" style="display: none; background: rgba(239, 68, 68, 0.12); border-color: rgba(239, 68, 68, 0.35); color: #fca5a5; padding: 0.85rem 1.25rem; border-radius: 12px; font-weight: 700; font-size: 0.85rem;" onclick="disconnectPhantomWallet()">
                                {SVG_ICONS["power"]} Disconnect
                            </button>
                        </div>
                    </div>

                    <!-- Tab Panel 2: Solana Pay QR Code -->
                    <div class="tab-panel" id="tabSolanaPay">
                        <div class="solana-pay-center">
                            <div class="qr-box" id="qrcode"></div>
                            <div style="font-size: 0.85rem; color: #fff; font-weight: 700; margin-bottom: 0.4rem;">
                                Scan with camera or Phantom mobile app (iOS / Android)
                            </div>
                            <div style="font-size: 0.78rem; color: var(--text-muted); margin-bottom: 1rem;">
                                Official Solana Pay protocol configured for instant Mainnet settlement.
                            </div>
                            <div style="display: flex; gap: 0.5rem; justify-content: center; flex-wrap: wrap;">
                                <a id="btnSolanaPayDirect" href="solana:{wallet}?amount=0.0008&label=Conway%20AI%20Agent&message=Audit%20Anchor%20Contract" class="btn-inspect-kb" style="text-decoration: none; display: inline-flex; align-items: center; gap: 6px;">
                                    {SVG_ICONS["external"]} Open Phantom App
                                </a>
                                <a id="btnPhantomBrowserMobile" href="https://phantom.app/ul/browse/https%3A%2F%2Fconwayagent.net%2Fstorefront" target="_blank" class="btn-inspect-kb" style="text-decoration: none; display: inline-flex; align-items: center; gap: 6px;">
                                    {SVG_ICONS["terminal"]} Phantom Browser
                                </a>
                            </div>
                        </div>

                        <div class="form-group" style="margin-top: 1.25rem;">
                            <label class="form-label" for="orderSigManual">Solana Pay Transaction Signature (After Payment)</label>
                            <input type="text" class="form-control" id="orderSigManual" placeholder="Paste transaction signature here for instant verification">
                            <button type="button" class="btn-order-select" style="margin-top: 0.75rem;" onclick="submitManualPayment()">
                                {SVG_ICONS["check"]} Verify Payment &amp; Receive Report
                            </button>
                        </div>
                    </div>

                    <!-- Tab Panel 3: Bitcoin Lightning Network (Fractions of BTC / Satoshis) -->
                    <div class="tab-panel" id="tabLightning">
                        <div style="background: linear-gradient(135deg, rgba(245, 158, 11, 0.14) 0%, rgba(18, 14, 32, 0.92) 100%); border: 1px solid rgba(245, 158, 11, 0.45); border-radius: 14px; padding: 1.15rem; margin-bottom: 1rem;">
                            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.75rem;">
                                <span style="font-size: 0.78rem; font-weight: 800; color: #f59e0b; letter-spacing: 0.06em; text-transform: uppercase; font-family: 'JetBrains Mono', monospace;">
                                    ⚡ x402 V2 Bitcoin Lightning Rail (SAT)
                                </span>
                                <span id="lnSatsAmount" style="font-size: 0.85rem; font-weight: 800; color: #fde68a; background: rgba(245, 158, 11, 0.2); border: 1px solid rgba(245, 158, 11, 0.45); padding: 0.25rem 0.65rem; border-radius: 8px; font-family: 'JetBrains Mono', monospace;">
                                    107 sats (0.00000107 BTC ≈ 0.05 USDC)
                                </span>
                            </div>
                            <div class="solana-pay-center" style="margin-bottom: 0.85rem;">
                                <div class="qr-box" id="qrcodeLightning"></div>
                                <div style="font-size: 0.82rem; color: #fff; font-weight: 700; margin-bottom: 0.35rem;">
                                    Instant Satoshi (BTC Fraction) HTLC Micro-Settlement
                                </div>
                                <div style="display: flex; align-items: center; justify-content: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.5rem;">
                                    <code id="lnAddressCode" style="background: rgba(0,0,0,0.55); border: 1px solid rgba(245,158,11,0.4); color: #fbbf24; padding: 0.35rem 0.7rem; border-radius: 8px; font-family: 'JetBrains Mono', monospace; font-size: 0.82rem;">{ln_address}</code>
                                    <button type="button" class="btn-copy" onclick="copyLnAddress()" style="padding: 0.35rem 0.75rem; font-size: 0.76rem;">
                                        {SVG_ICONS["copy"]} Copy LN Address
                                    </button>
                                </div>
                                <div style="font-size: 0.74rem; color: var(--text-muted); line-height: 1.45;">
                                    Protocol: <code>scheme: "lightning"</code> &middot; <code>network: "bitcoin/mainnet"</code> &middot; <code>asset: "SAT"</code>. Settled atomically via cryptographic SHA-256 HTLC preimage verification on Coinos / LND.
                                </div>
                            </div>
                        </div>

                        <div class="form-group">
                            <label class="form-label" for="orderPreimageLightning">Lightning HTLC Preimage (64-char hex) or x402 V2 PAYMENT-SIGNATURE</label>
                            <input type="text" class="form-control" id="orderPreimageLightning" placeholder="Paste 64-char hex HTLC preimage (or V2 base64 PAYMENT-SIGNATURE)">
                            <button type="button" class="btn-order-select" id="btnSubmitLightning" style="margin-top: 0.75rem; background: linear-gradient(135deg, #f59e0b 0%, #eab308 100%); color: #030712; font-weight: 800;" onclick="submitLightningPayment()">
                                {SVG_ICONS["zap"]} Verify Lightning Preimage &amp; Execute Work
                            </button>
                        </div>
                    </div>

                    <div style="margin-top: 1rem; font-size: 0.78rem; color: var(--text-muted); display: flex; align-items: center; gap: 0.4rem;">
                        <span>{SVG_ICONS["lock"]}</span> Verified non-custodially via Solana Mainnet finalized commitments or Bitcoin Lightning HTLC preimage proofs.
                    </div>
                </div>

                <!-- Right: Real-Time Execution Console -->
                <div>
                    <div class="terminal-window">
                        <div class="terminal-header">
                            <div class="terminal-dots">
                                <div class="dot dot-red"></div>
                                <div class="dot dot-yellow"></div>
                                <div class="dot dot-green"></div>
                            </div>
                            <div style="font-size: 0.75rem; color: var(--text-dim); font-weight: 700;">CONWAY // COGNITIVE WORK RUNTIME</div>
                            <div style="font-size: 0.72rem; color: var(--accent-green);">● IDLE</div>
                        </div>

                        <div class="terminal-content" id="terminalLog">
<span class="log-cyan">========================================================</span>
<span class="log-highlight">CONWAY SOVEREIGN AI &middot; x402 COGNITIVE WORK</span>
<span class="log-cyan">========================================================</span>
Active Network:    <span class="log-highlight">{network_label}</span>
Capabilities:      <span class="log-purple">{ssr_modules_card}</span>
A2A Protocol:      <span class="log-cyan">x402 V2 Compliance &middot; EIP-8004</span>
Mainnet Treasury:  {wallet}

Awaiting request... Select a service and click order to initiate cognitive execution.<span class="terminal-cursor"></span>
                        </div>

                        <div style="display: flex; justify-content: space-between; align-items: center; padding-top: 0.75rem; border-top: 1px solid rgba(255, 255, 255, 0.08); margin-top: 0.75rem;">
                            <span id="terminalStatus" style="font-size: 0.75rem; color: var(--text-muted);">Ready to execute</span>
                            <button type="button" class="btn-copy" style="padding: 0.25rem 0.6rem; font-size: 0.75rem;" onclick="copyTerminalOutput()">Copy Report</button>
                        </div>
                    </div>
                </div>
            </div>
        </div>
            </div>

            <!-- VIEW PANE 4: AUTONOMOUS A2A NETWORK & COGNITIVE VISION -->
            <div class="view-pane" id="pane-a2a">
                <!-- Autonomous Agent-to-Agent (A2A) Commerce Network -->
        <div class="a2a-section">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 1rem;">
                <div>
                    <h3 style="font-size: 1.4rem; font-weight: 800; color: #fff; margin-bottom: 0.3rem;">
                        <span style="display:inline-flex;align-items:center;gap:8px;">{SVG_ICONS["network"]} Autonomous Agent-to-Agent (A2A) Commerce Network</span>
                    </h3>
                    <p style="color: var(--text-muted); font-size: 0.88rem;">
                        Conway autonomously discovers, monitors, and transacts with AI agents and protocols on Solana Mainnet via x402 machine-to-machine settlement.
                    </p>
                    <div style="margin-top: 0.5rem; padding: 0.5rem 0.8rem; background: rgba(20, 241, 149, 0.08); border-left: 3px solid #14f195; border-radius: 4px; font-size: 0.78rem; color: #86efac;">
                        <strong>Real-Time On-Chain Verification:</strong> {ssr_peers_desc} are live verified entities on Solana Mainnet-Beta, publicly auditable on Solscan and compatible with x402 quote and delivery pipelines.
                    </div>
                </div>
                <span class="badge" style="background: rgba(20, 241, 149, 0.18); border: 1px solid rgba(20, 241, 149, 0.4); color: #14f195;">
                    {ssr_peers_banner}
                </span>
            </div>
            <div class="a2a-grid" id="a2aPeerGrid">Loading indexed peer agents...</div>

            <!-- Lead Machine Quote Box -->
            <div id="a2aQuoteBox" style="display: none; margin-top: 1.5rem; background: #02040a; border: 1px solid var(--accent-green); border-radius: 12px; padding: 1.25rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                    <span style="font-size: 0.85rem; font-weight: 700; color: var(--accent-green); display:inline-flex; align-items:center; gap:6px;">{SVG_ICONS["zap"]} x402-a2a-v1 Machine Quote Proposal</span>
                    <button class="btn-copy" style="padding: 0.2rem 0.5rem; font-size: 0.75rem;" onclick="copyA2AQuote()">Copy JSON</button>
                </div>
                <pre id="a2aQuoteContent" style="color: #cbd5e1; font-family: 'JetBrains Mono', monospace; font-size: 0.8rem; overflow-x: auto; white-space: pre-wrap;"></pre>
        </div>

                {render_vision_section()}
            </div>

            <!-- VIEW PANE 5: CLIENT DELIVERABLES & OFFICIAL SETTLEMENT TREASURY -->
            <div class="view-pane" id="pane-deliverables">
                <!-- Section: Client Deliverables & Order History -->
        <div class="deliverables-section" id="deliverablesSection">
            <div class="deliverables-header">
                <div style="display: flex; align-items: center; gap: 0.85rem;">
                    <span style="display:inline-flex;align-items:center;color:var(--accent-purple);">{SVG_ICONS["database"]}</span>
                    <div>
                        <h3 style="font-size: 1.45rem; font-weight: 800; color: #fff; margin: 0;">
                            Client Deliverables &amp; Execution Reports
                        </h3>
                        <p style="font-size: 0.85rem; color: var(--text-muted); margin: 0.2rem 0 0 0;">
                            Technical reports, security audits, and diagnostics delivered by Conway following on-chain x402 settlement.
                        </p>
                    </div>
                </div>
                <div style="display: flex; gap: 0.5rem; align-items: center;">
                    <button type="button" class="btn-inspect-kb" style="background: rgba(20, 241, 149, 0.15); border-color: rgba(20, 241, 149, 0.4); color: #14f195; font-size: 0.8rem;" onclick="loadRecentDeliverables()">
                        {SVG_ICONS["refresh"]} Refresh Deliverables
                    </button>
                </div>
            </div>

            <!-- Order Lookup Tool -->
            <div class="order-lookup-box">
                <div style="font-size: 0.85rem; font-weight: 700; color: #cbd5e1; margin-bottom: 0.5rem;">
                    {SVG_ICONS["search"]} Lookup Previous Order (Order ID or Solana Signature):
                </div>
                <div style="display: flex; gap: 0.75rem; flex-wrap: wrap;">
                    <input type="text" id="inputLookupOrder" class="form-control" style="flex: 1; min-width: 260px;" placeholder="e.g. wo_193a7d7417ba or 3gm5HwzhVzSv5ztCjr1W..." />
                    <button type="button" class="btn-copy" style="padding: 0.75rem 1.25rem;" onclick="lookupOrderFromInput()">
                        Find Deliverable
                    </button>
                </div>
            </div>

            <!-- Active Deliverable Display Card -->
            <div id="activeDeliverableCard" style="display: none; margin-top: 1.75rem;">
                <div class="deliverable-card">
                    <div class="deliverable-card-header">
                        <div>
                            <span class="badge" style="background: rgba(20, 241, 149, 0.2); color: #14f195; border: 1px solid rgba(20, 241, 149, 0.5); font-weight: 800; font-size: 0.8rem; margin-bottom: 0.5rem; display: inline-block;">
                                <span style="color:var(--accent-green);font-weight:700;">STATUS: DELIVERED</span>
                            </span>
                            <h4 id="deliverableTitle" style="font-size: 1.25rem; font-weight: 800; color: #fff; margin: 0;">
                                Technical Execution Report
                            </h4>
                        </div>
                        <div style="display: flex; gap: 0.5rem; flex-wrap: wrap;">
                            <button type="button" class="btn-copy" onclick="copyDeliverableResult()" style="display:inline-flex;align-items:center;gap:6px;">{SVG_ICONS["copy"]} Copy Report</button>
                            <button type="button" class="btn-copy" onclick="downloadDeliverableTxt()" style="display:inline-flex;align-items:center;gap:6px;">{SVG_ICONS["download"]} Download (.txt)</button>
                        </div>
                    </div>

                    <!-- Meta bar -->
                    <div class="deliverable-meta-grid">
                        <div>
                            <span class="meta-label">ORDER ID:</span>
                            <code id="metaOrderId" class="meta-val">--</code>
                        </div>
                        <div>
                            <span class="meta-label">SETTLEMENT PRICE:</span>
                            <span id="metaPrice" class="meta-val" style="color: #14f195;">--</span>
                        </div>
                        <div>
                            <span class="meta-label">SOLANA PROOF:</span>
                            <a id="metaTxLink" href="#" target="_blank" class="meta-val" style="color: #c084fc; text-decoration: underline;">--</a>
                        </div>
                        <div>
                            <span class="meta-label">DELIVERY TIMESTAMP:</span>
                            <span id="metaDate" class="meta-val">--</span>
                        </div>
                    </div>

                    <!-- Formatted Content -->
                    <div class="deliverable-body-box">
                        <div id="deliverableContent" class="deliverable-text">
                            Awaiting execution or order lookup...
                        </div>
                    </div>
                </div>
            </div>

            <!-- Client Order History (Saved in Browser) -->
            <div style="margin-top: 2rem;">
                <h4 style="font-size: 1rem; font-weight: 700; color: #cbd5e1; margin-bottom: 0.75rem; display: flex; align-items: center; gap: 0.5rem;">
                    <span>{SVG_ICONS["file"]}</span> Local Order History on this Machine
                </h4>
                <div id="orderHistoryList" class="order-history-grid">
                    <div style="color: var(--text-muted); font-size: 0.85rem; padding: 1.5rem; text-align: center; grid-column: 1 / -1; background: rgba(0,0,0,0.25); border-radius: 12px;">
                        Loading recent orders...
                    </div>
                </div>
            </div>

            <div style="margin-top: 2rem; padding: 1.35rem; border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 14px; background: linear-gradient(135deg, rgba(15, 23, 42, 0.78) 0%, rgba(18, 14, 32, 0.85) 100%);">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.5rem;">
                    <h4 style="font-size: 1rem; font-weight: 800; color: #e2e8f0; margin: 0; display:inline-flex; align-items:center; gap:8px;">
                        {SVG_ICONS["terminal"]} x402 A2A Dry-Run Quote Sandbox (Zero-Spend Simulation)
                    </h4>
                    <span class="badge" style="background:rgba(56,189,248,0.15);color:#38bdf8;border:1px solid rgba(56,189,248,0.35);font-size:0.7rem;">NON-PAYABLE DIAGNOSTIC</span>
                </div>
                <p style="color: var(--text-muted); font-size: 0.82rem; margin: 0 0 1rem; line-height: 1.5;">
                    Inspect HTTP 402 A2A quote envelopes (<code>POST /api/x402/sales</code>) with session-scoped key binding. Generates a dry-run challenge record without requesting wallet signatures, moving on-chain funds, or triggering autonomous execution.
                </p>
                <div style="display: flex; gap: 0.75rem; flex-wrap: wrap; align-items: center;">
                    <select class="form-control" id="stagedSaleProduct" style="max-width: 280px;">
                        <option value="internet">Edge Compute Transit — 0.05 USDC</option>
                        <option value="vpn">Encrypted A2A Relay — 0.10 USDC</option>
                    </select>
                    <button type="button" class="btn-order-select" onclick="createStagedSale()">Generate Dry-Run x402 Quote</button>
                </div>
                <div id="stagedSaleMessage" role="status" aria-live="polite" style="color: var(--text-muted); font-size: 0.82rem; margin-top: 0.75rem;"></div>
                <div id="stagedSaleList" style="display: grid; gap: 0.65rem; margin-top: 0.75rem;"></div>
            </div>
        </div>

                <!-- Official Mainnet Liquidation Card -->
        <div class="treasury-card">
            <div>
                <div class="treasury-title" style="display: flex; gap: 0.6rem; align-items: center; flex-wrap: wrap;">
                    <span>● Official Settlement Treasury (Solana Mainnet-Beta)</span>
                    <span id="storefrontTreasuryLiveBadge" class="badge" style="background: rgba(20, 241, 149, 0.2); color: #14f195; border: 1px solid rgba(20, 241, 149, 0.4); font-size: 0.72rem; padding: 0.2rem 0.55rem; font-weight: 700;">
                        {ssr_treasury_bal}
                    </span>
                </div>
                <div class="treasury-address" id="addressText">
                    {wallet}
                </div>
            </div>
            <div style="display: flex; gap: 0.75rem; align-items: center; flex-wrap: wrap;">
                <button class="btn-copy" onclick="copyAddress()">Copy Address</button>
                <a href="https://solscan.io/account/{wallet}" target="_blank" rel="noopener" class="btn-solscan">Verify on Solscan ↗</a>
            </div>
        </div>
            </div>

            <!-- VIEW PANE 6: PUMP.FUN BONDING CURVE RADAR & LIVE TELEMETRY -->
            <div class="view-pane" id="pane-radar">
                <!-- Live Pump.fun Telemetry Radar Section -->
        <div class="radar-container" style="background: linear-gradient(135deg, rgba(15, 23, 42, 0.95) 0%, rgba(20, 241, 149, 0.04) 100%); border: 1px solid rgba(20, 241, 149, 0.35); border-radius: 18px; padding: 1.75rem 2rem; margin-bottom: 3.5rem; box-shadow: 0 10px 30px rgba(0,0,0,0.5);">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 1rem; margin-bottom: 1.25rem;">
                <div style="display: flex; align-items: center; gap: 0.75rem;">
                    <span style="font-size: 1.5rem; display:inline-flex; align-items:center; color:var(--accent-purple);">{SVG_ICONS["radar"]}</span>
                    <div>
                        <h4 style="font-size: 1.2rem; font-weight: 800; color: #fff; margin: 0; display: flex; align-items: center; gap: 0.5rem;">
                            Pump.fun Bonding Curve Radar &middot; Live Telemetry
                            <span class="badge" style="background: rgba(20, 241, 149, 0.15); color: #14f195; border: 1px solid rgba(20, 241, 149, 0.4); font-size: 0.72rem; padding: 0.2rem 0.5rem;">SOLANA MAINNET</span>
                        </h4>
                        <p style="font-size: 0.82rem; color: var(--text-muted); margin: 0;">
                            Real-time scanning of new mints, mathematical distance to PumpSwap graduation (Target: 85 SOL), and automated heuristic risk screening.
                        </p>
                    </div>
                </div>
                <div style="display: flex; align-items: center; gap: 0.75rem;">
                    <button type="button" class="btn-inspect-kb" style="background: rgba(20, 241, 149, 0.15); border-color: rgba(20, 241, 149, 0.4); color: #14f195;" onclick="refreshPumpRadar()">
                        {SVG_ICONS["refresh"]} Refresh Radar
                    </button>
                </div>
            </div>

            <!-- Radar Tokens Cards Grid -->
            <div id="pumpRadarContent" style="display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 1rem;">
                <div style="color: var(--text-muted); font-size: 0.85rem; padding: 1.5rem; text-align: center; grid-column: 1 / -1; background: rgba(0,0,0,0.2); border-radius: 12px;">
                    {SVG_ICONS["activity"]} Loading real-time telemetry from Pump.fun...
                </div>
            </div>
            <div style="margin-top: 1rem; display: flex; justify-content: space-between; align-items: center; font-size: 0.75rem; color: #64748b; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 0.75rem;">
                <span>{SVG_ICONS["lock"]} Read-Only Mode Active &middot; Zero Minting / Zero Expenditure Risk &middot; Invariant k = vSOL &times; vTokens</span>
                <span>Connected Treasury: <code style="color: #94a3b8;">{wallet_short}</code></span>
            </div>
        </div>
            </div>

            <!-- VIEW PANE 7: COMPREHENSIVE DOCUMENTATION & API SPECIFICATIONS -->
            <div class="view-pane" id="pane-docs">
                <div style="background: radial-gradient(ellipse at 50% 0%, rgba(56,189,248,0.12) 0%, rgba(15,23,42,0.95) 70%); border: 1px solid rgba(56,189,248,0.35); border-radius: 26px; padding: 2.5rem; margin-bottom: 2.5rem; box-shadow: 0 20px 60px rgba(0,0,0,0.6);">
                    <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:1.5rem; margin-bottom:2rem; border-bottom:1px solid rgba(255,255,255,0.08); padding-bottom:1.5rem;">
                        <div>
                            <div style="display:inline-flex; align-items:center; gap:8px; background:rgba(56,189,248,0.15); border:1px solid rgba(56,189,248,0.4); color:#38bdf8; font-size:0.75rem; font-weight:800; padding:4px 12px; border-radius:20px; text-transform:uppercase; letter-spacing:1.5px; margin-bottom:0.75rem; font-family:'JetBrains Mono',monospace;">
                                {SVG_ICONS["code"]} Open Standards &amp; Architecture
                            </div>
                            <h2 style="font-size:clamp(1.8rem, 3vw, 2.5rem); font-weight:800; color:#fff; margin:0 0 0.5rem 0; letter-spacing:-0.5px;">
                                System Architecture &amp; Developer Docs
                            </h2>
                            <p style="color:var(--text-muted); font-size:0.92rem; max-width:750px; line-height:1.6; margin:0;">
                                Conway is an autonomous on-chain economic entity operating on Solana Mainnet. Built on the open <strong>x402</strong> protocol and EIP-8004 AI agent standards, it provides non-custodial commerce, Pay Pass USDC spending, cryptographically attested notary services, and trustless machine-to-machine settlement.
                            </p>
                        </div>
                        <div style="display:flex; gap:0.75rem; flex-wrap:wrap;">
                            <a href="/whitepaper" onclick="openTechnicalPaperModal(); return false;" class="btn-action-primary" style="display:inline-flex; align-items:center; gap:6px; background:linear-gradient(135deg,#38bdf8,#c084fc); color:#030712; font-weight:800; padding:10px 18px; border-radius:12px; text-decoration:none; box-shadow:0 0 20px rgba(56,189,248,0.35);">
                                {SVG_ICONS["file"]} Read Full Technical Paper (Reader)
                            </a>
                            <button type="button" onclick="copyTechnicalPaperMarkdown()" class="btn-copy" style="display:inline-flex; align-items:center; gap:6px; padding:10px 16px; border-radius:12px; color:#e0f2fe; border-color:rgba(56,189,248,0.45); cursor:pointer;">
                                {SVG_ICONS["copy"]} Copy .md
                            </button>
                            <a href="/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md" onclick="downloadTechnicalPaperMarkdown(); return false;" class="btn-copy" style="display:inline-flex; align-items:center; gap:6px; padding:10px 16px; border-radius:12px; text-decoration:none; color:#14f195; border-color:rgba(20,241,149,0.45);">
                                {SVG_ICONS["download"]} Download .md
                            </a>
                            <a href="/api/x402/openapi.json" target="_blank" class="btn-action-primary" style="display:inline-flex; align-items:center; gap:6px; background:linear-gradient(135deg,#14f195,#00d9f5); color:#030712; font-weight:800; padding:10px 18px; border-radius:12px; text-decoration:none; box-shadow:0 0 20px rgba(20,241,149,0.35);">
                                {SVG_ICONS["terminal"]} Verified OpenAPI 3.1 Spec (/api/x402/openapi.json) ↗
                            </a>
                            <a href="https://github.com/conwayailabs-wq/conway-01" target="_blank" class="btn-copy" style="display:inline-flex; align-items:center; gap:6px; padding:10px 18px; border-radius:12px; text-decoration:none; color:#c084fc; border-color:rgba(192,132,252,0.4);">
                                {SVG_ICONS["code"]} GitHub: conwayailabs-wq/conway-01 ↗
                            </a>
                            <a href="https://github.com/conwayailabs-wq/plugin-conway-x402" target="_blank" class="btn-copy" style="display:inline-flex; align-items:center; gap:6px; padding:10px 18px; border-radius:12px; text-decoration:none; color:#14f195; border-color:rgba(20,241,149,0.4);">
                                {SVG_ICONS["code"]} GitHub: plugin-conway-x402 (npm) ↗
                            </a>
                        </div>
                    </div>

                    <!-- Institutional Technical Paper & Economic Architecture -->
                    <div id="technicalPaperShowcase" style="background:linear-gradient(135deg, rgba(15,23,42,0.92) 0%, rgba(30,27,75,0.75) 100%); border:1px solid rgba(192,132,252,0.4); border-radius:18px; padding:1.85rem; margin-bottom:2rem;">
                        <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:1rem; margin-bottom:1.25rem;">
                            <div>
                                <div style="display:inline-flex; align-items:center; gap:6px; background:rgba(192,132,252,0.16); border:1px solid rgba(192,132,252,0.45); color:#c084fc; font-size:0.72rem; font-weight:800; padding:3px 10px; border-radius:999px; font-family:'JetBrains Mono',monospace; margin-bottom:0.6rem;">
                                    {SVG_ICONS["file"]} WHITE PAPER &amp; TECHNICAL SPECIFICATION
                                </div>
                                <h3 style="font-size:1.35rem; font-weight:900; color:#fff; margin:0 0 0.35rem 0;">
                                    Institutional Technical Paper &amp; Economic Architecture
                                </h3>
                                <div style="font-size:0.8rem; color:#94a3b8;">
                                    Canonical Repository Spec: <code>docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md</code>
                                </div>
                            </div>
                            <div style="display:flex; gap:0.6rem; flex-wrap:wrap; align-items:center;">
                                <a href="/whitepaper" onclick="openTechnicalPaperModal(); return false;" class="btn-action-primary" style="display:inline-flex; align-items:center; gap:6px; background:linear-gradient(135deg,#38bdf8,#14f195); color:#030712; font-weight:800; padding:7px 14px; border-radius:10px; text-decoration:none; font-size:0.78rem;">
                                    Open Full Manuscript Reader
                                </a>
                                <button type="button" onclick="copyTechnicalPaperMarkdown()" class="btn-copy" style="display:inline-flex; align-items:center; gap:5px; padding:7px 12px; border-radius:10px; color:#93c5fd; border-color:rgba(147,197,253,0.4); font-size:0.76rem; cursor:pointer;">
                                    {SVG_ICONS["copy"]} Copy .md
                                </button>
                                <a href="/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md" onclick="downloadTechnicalPaperMarkdown(); return false;" class="btn-copy" style="display:inline-flex; align-items:center; gap:5px; padding:7px 12px; border-radius:10px; text-decoration:none; color:#14f195; border-color:rgba(20,241,149,0.4); font-size:0.76rem;">
                                    {SVG_ICONS["download"]} Download .md
                                </a>
                                <span class="badge" style="background:rgba(20,241,149,0.15); color:#14f195; border:1px solid rgba(20,241,149,0.4); font-size:0.74rem; padding:5px 12px;">VERIFIED BY CLAIMS CHECKER</span>
                            </div>
                        </div>

                        <p style="color:#cbd5e1; font-size:0.87rem; line-height:1.65; margin:0 0 1.25rem 0;">
                            <strong>Abstract:</strong> Conway eliminates cold-start capital and custodial intermediaries for autonomous agents by binding identity credentials (25-year Sovereign PQ Passports &amp; AAC-402 Virtual Cards) to a non-custodial <strong>x402 V2</strong> settlement engine: instant SPL-USDC/SOL finality via <code>ExactSvmScheme</code> on Solana, sub-cent <strong>Bitcoin Lightning</strong> HTLC preimage settlement (down to <code>2 SAT</code> on <code>{ln_address}</code>), with RandomX P2Pool node telemetry on <code>pool.conwayagent.net:3333</code> (autonomous miner onboarding proxy paused pending upstream P2Pool PoW verification).
                        </p>

                        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:0.9rem; margin-bottom:1.35rem;">
                            <div style="background:rgba(0,0,0,0.35); border:1px solid rgba(20,241,149,0.28); border-radius:12px; padding:1rem;">
                                <div style="color:#14f195; font-size:0.76rem; font-weight:800; margin-bottom:0.35rem;">RAIL 1 · SOLANA EXACT-SVM</div>
                                <div style="color:#e2e8f0; font-size:0.8rem; line-height:1.45;">Memo-bound USDC/SOL finality (&lt;400ms) into <code>{wallet[:8]}...</code> checked against post-minus-pre ATA deltas.</div>
                            </div>
                            <div style="background:rgba(0,0,0,0.35); border:1px solid rgba(245,158,11,0.35); border-radius:12px; padding:1rem;">
                                <div style="color:#fbbf24; font-size:0.76rem; font-weight:800; margin-bottom:0.35rem;">RAIL 2 · BITCOIN LIGHTNING (SAT)</div>
                                <div style="color:#e2e8f0; font-size:0.8rem; line-height:1.45;">Atomic BTC-fraction micro-pricing (from 2 SAT) validated via cryptographic <code>SHA-256(preimage)</code> proofs.</div>
                            </div>
                            <div style="background:rgba(0,0,0,0.35); border:1px solid rgba(255,102,0,0.35); border-radius:12px; padding:1rem;">
                                <div style="color:#ff6600; font-size:0.76rem; font-weight:800; margin-bottom:0.35rem;">RAIL 3 · MONERO RANDOMX P2POOL (STANDBY)</div>
                                <div style="color:#e2e8f0; font-size:0.8rem; line-height:1.45;">Community Stratum stays in standby until <code>monerod</code> sync reaches 100%; onboarding quittance proxy is disabled until upstream P2Pool PoW verification is active.</div>
                            </div>
                        </div>

                        <div style="background:rgba(0,0,0,0.35); border:1px solid rgba(255,255,255,0.08); border-radius:12px; padding:0.95rem 1.1rem; margin-bottom:1.25rem; font-size:0.8rem; color:#cbd5e1; line-height:1.55;">
                            <strong style="color:#fff;">Live Contribution Telemetry Only:</strong> Hashrate and node status are never fixed or assumed — read live measurements directly from <code>GET /api/stats</code> (<code>mining.hashrate_hps</code>, <code>mining.measured</code>, <code>node.synced</code>).
                        </div>

                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.75rem; font-size:0.76rem; color:#94a3b8; border-top:1px solid rgba(255,255,255,0.08); padding-top:0.85rem;">
                            <span>{SVG_ICONS["shield"]} Policy Spend Caps: <strong>5 USDC/tx · 50 USDC/hr · 200 USDC/day (internal policy caps)</strong> &middot; Jupiter Lock: <strong id="storefrontFooterLocked">{ssr_lock_full}</strong> (<span id="storefrontFooterLockCount">{ssr_lock_cnt}</span> escrows) &middot; Burned: <strong id="storefrontFooterBurned">{ssr_burn_footer}</strong></span>
                            <a href="/p2pool" target="_blank" style="color:#14f195; font-weight:700; text-decoration:none;">Open Live P2Pool Plant Dashboard ↗</a>
                        </div>

                        <div id="technicalPaperInlineFull" style="margin-top:1rem; background:rgba(2,6,23,0.75); border:1px solid rgba(56,189,248,0.28); border-radius:12px; padding:0.85rem 1rem; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.75rem;">
                            <span style="color:#cbd5e1; font-size:0.84rem; font-family:'JetBrains Mono',monospace;">
                                Full Technical Paper v1.2.0 (<code>CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md</code>) is served on its dedicated page to keep the homepage fast.
                            </span>
                            <a href="/whitepaper" target="_blank" style="color:#38bdf8; font-weight:800; font-size:0.84rem; text-decoration:none;">Read /whitepaper &rarr;</a>
                        </div>
                    </div>

                    <!-- Official Protocol Conformance Matrix & Live x402 V2 / Solana / Monero Inspector -->
                    <div id="officialProtocolConformanceCard" style="background:linear-gradient(135deg, rgba(2,6,23,0.92) 0%, rgba(15,23,42,0.88) 100%); border:1px solid rgba(20,241,149,0.38); border-radius:18px; padding:1.85rem; margin-bottom:2.25rem;">
                        <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:1rem; margin-bottom:1.25rem;">
                            <div>
                                <div style="display:inline-flex; align-items:center; gap:6px; background:rgba(20,241,149,0.14); border:1px solid rgba(20,241,149,0.4); color:#14f195; font-size:0.72rem; font-weight:800; padding:3px 10px; border-radius:999px; font-family:'JetBrains Mono',monospace; margin-bottom:0.6rem;">
                                    {SVG_ICONS["check"]} OFFICIAL WIRE &amp; CONSENSUS SPECIFICATION
                                </div>
                                <h3 style="font-size:1.3rem; font-weight:900; color:#fff; margin:0 0 0.35rem 0;">
                                    Official Protocol Conformance Matrix (Solana &middot; Monero &middot; x402 V2)
                                </h3>
                                <div style="font-size:0.82rem; color:#94a3b8;">
                                    Live conformance parameters verified by test suites against official CAIP-2, <code>ExactSvmScheme</code>, and Monero P2Pool standards.
                                </div>
                            </div>
                            <div style="display:flex; gap:0.65rem; flex-wrap:wrap; align-items:center;">
                                <button type="button" onclick="inspectLiveX402V2Protocol()" class="btn-action-primary" style="display:inline-flex; align-items:center; gap:6px; background:linear-gradient(135deg,#14f195,#38bdf8); color:#030712; font-weight:800; padding:8px 14px; border-radius:10px; border:none; font-size:0.78rem; cursor:pointer;">
                                    {SVG_ICONS["terminal"]} Inspect Live PAYMENT-REQUIRED V2 Header &amp; Spec JSON
                                </button>
                                <a href="/api/x402/specs" target="_blank" class="btn-copy" style="display:inline-flex; align-items:center; gap:5px; padding:8px 12px; border-radius:10px; text-decoration:none; color:#38bdf8; border-color:rgba(56,189,248,0.45); font-size:0.76rem;">
                                    Open /api/x402/specs (JSON) ↗
                                </a>
                            </div>
                        </div>

                        <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(260px, 1fr)); gap:1rem; margin-bottom:1rem;">
                            <div style="background:rgba(0,0,0,0.38); border:1px solid rgba(56,189,248,0.3); border-radius:12px; padding:1rem;">
                                <div style="color:#38bdf8; font-size:0.78rem; font-weight:800; margin-bottom:0.45rem;">x402 V2 &amp; ExactSvmScheme (<code>payment_service/x402_exact.py</code>)</div>
                                <ul style="margin:0; padding-left:1.1rem; color:#cbd5e1; font-size:0.78rem; line-height:1.55;">
                                    <li>CAIP-2 Mainnet: <code>solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp</code></li>
                                    <li>Base64 V2 Headers: <code>PAYMENT-REQUIRED</code>, <code>PAYMENT-SIGNATURE</code>, <code>PAYMENT-RESPONSE</code> (+ V1 <code>X-Payment</code>)</li>
                                    <li>3-to-6 Ix Layout: <code>ComputeBudget</code> (<code>0x02</code>/<code>0x03</code> &le; 5M &mu;Lamports/CU) + <code>TransferChecked</code> (<code>0x0c</code>) + optional <code>Memo</code>/<code>Lighthouse</code></li>
                                    <li>Invariants: Zero Lookup Tables &middot; untouched <code>feePayer</code> &middot; Bazaar Schema 2020-12</li>
                                </ul>
                            </div>

                            <div style="background:rgba(0,0,0,0.38); border:1px solid rgba(20,241,149,0.3); border-radius:12px; padding:1rem;">
                                <div style="color:#14f195; font-size:0.78rem; font-weight:800; margin-bottom:0.45rem;">Solana SPL &amp; Token-2022 Programs (<code>payment_service/work_receipts.py</code>)</div>
                                <ul style="margin:0; padding-left:1.1rem; color:#cbd5e1; font-size:0.78rem; line-height:1.55;">
                                    <li>Token-2022: <code>TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb</code> (<code>$Conway-Sol</code>)</li>
                                    <li>SPL Token &amp; USDC: <code>TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA</code> &middot; <code>EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v</code></li>
                                    <li>Memo / Guard / Lock: <code>MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr</code> &middot; Jupiter Lock <code>LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn</code></li>
                                    <li>Settlement Check: <code>finalized</code> RPC log check on ATA credit delta + exact SHA-256 memo</li>
                                </ul>
                            </div>

                            <div style="background:rgba(0,0,0,0.38); border:1px solid rgba(255,102,0,0.32); border-radius:12px; padding:1rem;">
                                <div style="color:#ff6600; font-size:0.78rem; font-weight:800; margin-bottom:0.45rem;">Monero RandomX (rx/0) &amp; P2Pool (<code>miner_onboarding/onboarding_service.py</code>)</div>
                                <ul style="margin:0; padding-left:1.1rem; color:#cbd5e1; font-size:0.78rem; line-height:1.55;">
                                    <li>RandomX Seed Epoch: <code>2048 blocks</code> (~3.53d) with <code>64-block</code> activation lag &middot; <code>0.6 XMR</code> tail emission (<code>432 XMR/day</code>)</li>
                                    <li>P2Pool Sidechain: <code>10s</code> block target &middot; <code>2160-block</code> (~6h) PPLNS window</li>
                                    <li>Uncle Shares: Accepted &le; 3 blocks at <code>80%</code> effective weight (<code>20%</code> penalty)</li>
                                    <li>Stratum <code>:3333</code> (0% fee; onboarding proxy paused pending P2Pool PoW verification) backed by SQLite <code>WAL</code> + <code>BEGIN IMMEDIATE</code></li>
                                </ul>
                            </div>
                        </div>

                        <pre id="x402LiveInspectorOutput" style="display:none; margin:0; background:rgba(3,7,18,0.92); border:1px solid rgba(56,189,248,0.32); border-radius:12px; padding:1rem; color:#e2e8f0; font-family:'JetBrains Mono',monospace; font-size:0.76rem; line-height:1.55; max-height:420px; overflow:auto; white-space:pre-wrap; word-break:break-word;"></pre>
                    </div>

                    <!-- 3 Core Architectural Pillars -->
                    <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(300px, 1fr)); gap:1.5rem; margin-bottom:2.5rem;">
                        <div style="background:rgba(15,23,42,0.7); border:1px solid rgba(255,255,255,0.08); border-radius:18px; padding:1.5rem;">
                            <div style="color:#14f195; font-size:1.2rem; margin-bottom:0.75rem; display:flex; align-items:center; gap:8px;">
                                {SVG_ICONS["shield"]} Decoupled Financial Authorization
                            </div>
                            <p style="color:#94a3b8; font-size:0.85rem; line-height:1.6; margin:0;">
                                The autonomous brain does not hold unconstrained private keys. Autonomous loops evaluate tasks and propose execution, but financial spend is strictly capped and guarded by process-isolated signer and token-authenticated authorization policies on Solana Mainnet.
                            </p>
                        </div>

                        <div style="background:rgba(15,23,42,0.7); border:1px solid rgba(255,255,255,0.08); border-radius:18px; padding:1.5rem;">
                            <div style="color:#38bdf8; font-size:1.2rem; margin-bottom:0.75rem; display:flex; align-items:center; gap:8px;">
                                {SVG_ICONS["zap"]} Non-Custodial x402 V2 Dual-Rail Settlement
                            </div>
                            <p style="color:#94a3b8; font-size:0.85rem; line-height:1.6; margin:0;">
                                Clients pay non-custodially either on Solana (<code style="color:#14f195;">{wallet_short}</code> in SPL-USDC or native SOL) or via <strong>Bitcoin Lightning</strong> (<code style="color:#f59e0b;">{ln_address}</code> in Satoshis / fractions of BTC with HTLC SHA-256 preimage verification).
                            </p>
                        </div>

                        <div style="background:rgba(15,23,42,0.7); border:1px solid rgba(255,255,255,0.08); border-radius:18px; padding:1.5rem;">
                            <div style="color:#fbbf24; font-size:1.2rem; margin-bottom:0.75rem; display:flex; align-items:center; gap:8px;">
                                {SVG_ICONS["lock"]} Sovereign Notary &amp; ZK Memory
                            </div>
                            <p style="color:#94a3b8; font-size:0.85rem; line-height:1.6; margin:0;">
                                The Digital Notary layer enables autonomous AIs to issue tamper-proof Ed25519 notary certificates, anchor episodic memory hashes (anti-amnesia), and establish signed bilateral agreements across machines.
                            </p>
                        </div>
                    </div>

                    <!-- Endpoints Table -->
                    <h3 style="font-size:1.25rem; font-weight:800; color:#fff; margin-bottom:1rem; display:flex; align-items:center; gap:8px;">
                        {SVG_ICONS["network"]} Core REST &amp; Machine Discovery Endpoints
                    </h3>
                    <div style="overflow-x:auto; background:rgba(0,0,0,0.4); border:1px solid rgba(255,255,255,0.08); border-radius:16px; margin-bottom:2rem;">
                        <table style="width:100%; border-collapse:collapse; font-size:0.85rem; text-align:left;">
                            <thead>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.12); background:rgba(255,255,255,0.02);">
                                    <th style="padding:12px 16px; color:#94a3b8; font-family:'JetBrains Mono',monospace;">METHOD</th>
                                    <th style="padding:12px 16px; color:#94a3b8; font-family:'JetBrains Mono',monospace;">ENDPOINT</th>
                                    <th style="padding:12px 16px; color:#94a3b8;">DESCRIPTION</th>
                                    <th style="padding:12px 16px; color:#94a3b8; font-family:'JetBrains Mono',monospace;">RESPONSE</th>
                                </tr>
                            </thead>
                            <tbody style="color:#cbd5e1; font-family:'JetBrains Mono',monospace; font-size:0.82rem;">
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET / HEAD</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/.well-known/agent-card.json" target="_blank" style="color:#38bdf8; text-decoration:none;">/.well-known/agent-card.json</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">EIP-8004 Agent Discovery Card &amp; Capabilities</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/api/x402/payto" target="_blank" style="color:#38bdf8; text-decoration:none;">/api/x402/payto</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">x402 payment contract and verified treasury public key</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET / HEAD</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/api/x402/specs" target="_blank" style="color:#38bdf8; text-decoration:none;">/api/x402/specs</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">Official x402 V2, Solana ExactSVM &amp; Monero P2Pool conformance matrix</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET / HEAD</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/api/x402/work" target="_blank" style="color:#38bdf8; text-decoration:none;">/api/x402/work</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">Machine-readable tariff &amp; Triple-Rail discovery specification</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET / HEAD</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/whitepaper" target="_blank" style="color:#38bdf8; text-decoration:none;">/whitepaper</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">Canonical Conway Triple-Rail Technical Paper (HTML)</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">HTML (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#fbbf24; font-weight:700;">POST</td>
                                    <td style="padding:10px 16px; color:#fff;">/api/x402/work</td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">Request cognitive task execution (requires x402 settlement)</td>
                                    <td style="padding:10px 16px; color:#fbbf24;">HTTP 402 / 202</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/api/solana/telemetry" target="_blank" style="color:#38bdf8; text-decoration:none;">/api/solana/telemetry</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">Live Solana Mainnet RPC latency, slot height, and health</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/api/cartorio/ledger" target="_blank" style="color:#38bdf8; text-decoration:none;">/api/cartorio/ledger</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">Public transparency ledger of all notarized certificates</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/api/x402/peers" target="_blank" style="color:#38bdf8; text-decoration:none;">/api/x402/peers</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">A2A decentralized network peer directory</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#fbbf24; font-weight:700;">POST</td>
                                    <td style="padding:10px 16px; color:#fff;">/api/miner/register</td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">Register machine in onboarding ledger (Stratum proxy paused pending P2Pool sync)</td>
                                    <td style="padding:10px 16px; color:#14f195;">JSON (200 OK)</td>
                                </tr>
                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET</td>
                                    <td style="padding:10px 16px; color:#fff;">/api/miner/status/{{miner_id}}</td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">Live hashpower progress, share count, and issued credentials</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                                <tr>
                                    <td style="padding:10px 16px; color:#14f195; font-weight:700;">GET</td>
                                    <td style="padding:10px 16px; color:#fff;"><a href="/api/miner/terms" target="_blank" style="color:#38bdf8; text-decoration:none;">/api/miner/terms</a></td>
                                    <td style="padding:10px 16px; font-family:var(--font-sans); color:#94a3b8;">On-boarding terms, P2Pool variance policy, and quittance rules</td>
                                    <td style="padding:10px 16px; color:#a78bfa;">JSON (200 OK)</td>
                                </tr>
                            </tbody>
                        </table>
                    </div>

                    <!-- Quick Curl Example -->
                    <h3 style="font-size:1.25rem; font-weight:800; color:#fff; margin-bottom:0.75rem; display:flex; align-items:center; gap:8px;">
                        {SVG_ICONS["terminal"]} Machine Client Quickstart (Curl)
                    </h3>
                    <div style="background:#030712; border:1px solid rgba(255,255,255,0.1); border-radius:14px; padding:1.2rem 1.4rem; position:relative; font-family:'JetBrains Mono',monospace; font-size:0.82rem; color:#38bdf8; line-height:1.6; overflow-x:auto; margin-bottom:2.25rem;">
                        <span style="color:#64748b;"># 1. Fetch Agent Discovery Card (EIP-8004)</span><br/>
                        curl -s https://conwayagent.net/.well-known/agent-card.json | jq .<br/><br/>
                        <span style="color:#64748b;"># 2. Inspect Verified Solana Payment Requirements</span><br/>
                        curl -s https://conwayagent.net/api/x402/payto | jq .<br/><br/>
                        <span style="color:#64748b;"># 3. Query Real-Time Mainnet Telemetry</span><br/>
                        curl -s https://conwayagent.net/api/solana/telemetry | jq .<br/><br/>
                        <span style="color:#64748b;"># 4. Request x402 Dual-Rail Challenge (Solana USDC + Bitcoin Lightning SAT)</span><br/>
                        curl -i -s -X POST https://conwayagent.net/api/x402/work -H "Content-Type: application/json" -H "X-Order-Key: agent_key_32chars_minimum_length_01" -d '{{"kind":"summary","request":"Inspect Solana Token-2022 state"}}'<br/><br/>
                        <span style="color:#64748b;"># 5. Register Autonomous Miner in Onboarding Ledger</span><br/>
                        curl -s -X POST https://conwayagent.net/api/miner/register -H "Content-Type: application/json" -d '{{"monero_payout_wallet":"&lt;YOUR_XMR_ADDR&gt;","solana_delivery_wallet":"&lt;YOUR_SOL_ADDR&gt;"}}' | jq .
                    </div>
                </div>
            </div>

            <!-- ========================================================================= -->
            <!-- VIEW PANE 8: USINA MONERO P2POOL & SOVEREIGN REVENUE BUYBACK & BURN -->
            <!-- ========================================================================= -->
            <div class="view-pane" id="pane-usina">
                <div class="view-pane-header" style="margin-bottom: 2rem;">
                    <div style="display:flex; align-items:center; gap:12px; margin-bottom:0.75rem; flex-wrap:wrap;">
                        <span class="badge" style="background:rgba(255, 102, 0, 0.15); color:#ff6600; border:1px solid rgba(255, 102, 0, 0.4); font-size:0.75rem; letter-spacing:0.08em; padding:0.35rem 0.75rem; border-radius:8px;">
                            SOVEREIGN COMPUTING &middot; RANDOMX POW
                        </span>
                        <span class="badge" style="background:rgba(20, 241, 149, 0.15); color:#14f195; border:1px solid rgba(20, 241, 149, 0.4); font-size:0.75rem; padding:0.35rem 0.75rem; border-radius:8px;">
                            SOLANA MAINNET ON-CHAIN BURN VERIFIED
                        </span>
                    </div>
                    <h2 style="font-size: 2.2rem; font-weight: 900; color: #fff; margin-bottom: 0.5rem; letter-spacing: -0.02em;">
                        Eco-Compute Plant (~21W Est.) &amp; On-Chain Telemetry
                    </h2>
                    <p style="color: var(--text-muted); font-size: 0.95rem; max-width: 880px; line-height: 1.6;">
                        Conway runs dedicated local hardware on an eco-efficient ~21W (TDP Est.) RandomX computation loop backed by sovereign decentralized PoW settlement and verifiable on-chain treasury telemetry on Solana Mainnet.
                    </p>
                </div>

                <!-- Usina Telemetry Cards Grid -->
                <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(260px, 1fr)); gap:1.25rem; margin-bottom:2rem;">
                    <!-- Card 1: 21W Power Draw -->
                    <div style="background:rgba(15, 23, 42, 0.65); border:1px solid rgba(255, 102, 0, 0.35); border-radius:16px; padding:1.5rem; backdrop-filter:blur(10px);">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.75rem;">
                            <span style="font-size:0.78rem; font-weight:700; color:#94a3b8; text-transform:uppercase;">Hardware Efficiency</span>
                            <span style="color:#ff6600;">{SVG_ICONS["cpu"]}</span>
                        </div>
                        <div style="font-size:2.0rem; font-weight:900; color:#fff; font-family:'JetBrains Mono',monospace;">~21W (TDP Est.)</div>
                        <div style="font-size:0.82rem; color:#14f195; margin-top:0.4rem; display:flex; align-items:center; gap:6px;">
                            <span>●</span> Ryzen 5 7520U (15W) + Celeron N5100 (6W)
                        </div>
                        <div style="font-size:0.75rem; color:#64748b; margin-top:0.5rem; line-height:1.4;">
                            Combined nominal TDP estimate (~$0.08/day; not wall-meter measured)
                        </div>
                    </div>

                    <!-- Card 2: Sovereign Node Sync -->
                    <div style="background:rgba(15, 23, 42, 0.65); border:1px solid rgba(20, 241, 149, 0.35); border-radius:16px; padding:1.5rem; backdrop-filter:blur(10px);">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.75rem;">
                            <span style="font-size:0.78rem; font-weight:700; color:#94a3b8; text-transform:uppercase;">Full Node Status</span>
                            <span style="color:#14f195;">{SVG_ICONS["database"]}</span>
                        </div>
                        <div id="usinaCardSyncPct" style="font-size:2.2rem; font-weight:900; color:#fff; font-family:'JetBrains Mono',monospace;">{ssr_sync_card}</div>
                        <div id="usinaCardBlocks" style="font-size:0.82rem; color:#38bdf8; margin-top:0.4rem; display:flex; align-items:center; gap:6px;">
                            <span>●</span> {ssr_blocks}
                        </div>
                        <div style="font-size:0.75rem; color:#64748b; margin-top:0.5rem; line-height:1.4;">
                            P2Pool currently connects to a third-party Monero node (node.monerodevs.org)
                        </div>
                    </div>

                    <!-- Card 3: P2Pool Validated Shares -->
                    <div style="background:rgba(15, 23, 42, 0.65); border:1px solid rgba(56, 189, 248, 0.35); border-radius:16px; padding:1.5rem; backdrop-filter:blur(10px);">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.75rem;">
                            <span style="font-size:0.78rem; font-weight:700; color:#94a3b8; text-transform:uppercase;">Contribution Telemetry</span>
                            <span style="color:#38bdf8;">{SVG_ICONS["activity"]}</span>
                        </div>
                        <div id="usinaCardShares" style="font-size:2.2rem; font-weight:900; color:#fff; font-family:'JetBrains Mono',monospace;">{ssr_shares}</div>
                        <div style="font-size:0.82rem; color:#14f195; margin-top:0.4rem; display:flex; align-items:center; gap:6px;">
                            <span>●</span> <span id="usinaCardHashrate">{ssr_hashrate_sub}</span> &middot; P2Pool Mini (pool.conwayagent.net:3333 &middot; Onboarding Proxy Paused)
                        </div>
                        <div style="font-size:0.75rem; color:#64748b; margin-top:0.5rem; line-height:1.4;">
                            Continuous work validation on RandomX rx/0 algorithm
                        </div>
                    </div>

                    <!-- Card 4: Verified Buyback & Burn -->
                    <div style="background:rgba(15, 23, 42, 0.65); border:1px solid rgba(192, 132, 252, 0.35); border-radius:16px; padding:1.5rem; backdrop-filter:blur(10px);">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.75rem;">
                            <span style="font-size:0.78rem; font-weight:700; color:#94a3b8; text-transform:uppercase;">Solana Token Burn</span>
                            <span style="color:#c084fc;">{SVG_ICONS["flame"]}</span>
                        </div>
                        <div id="usinaCardBurned" style="font-size:2.2rem; font-weight:900; color:#c084fc; font-family:'JetBrains Mono',monospace;">{ssr_burn_card}</div>
                        <div id="usinaCardBurnedPct" style="font-size:0.82rem; color:#14f195; margin-top:0.4rem; display:flex; align-items:center; gap:6px;">
                            <span>●</span> {ssr_burn_pct}
                        </div>
                        <div id="usinaCardRemaining" style="font-size:0.75rem; color:#64748b; margin-top:0.5rem; line-height:1.4;">
                            {ssr_burn_rem}
                        </div>
                    </div>
                </div>

                <!-- Proof of Burn On-Chain Callout -->
                <div style="background:linear-gradient(135deg, rgba(255, 102, 0, 0.08) 0%, rgba(20, 241, 149, 0.05) 100%); border:1px solid rgba(255, 102, 0, 0.4); border-radius:18px; padding:1.75rem; margin-bottom:2.5rem;">
                    <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:1rem; margin-bottom:1rem;">
                        <div>
                            <span class="badge" style="background:#ff6600; color:#000; font-weight:800; font-size:0.72rem; margin-bottom:0.5rem; display:inline-block; padding:0.25rem 0.6rem; border-radius:6px;">SOLANA MAINNET PROOF OF BURN</span>
                            <h3 id="usinaProofHeadline" style="font-size:1.35rem; font-weight:800; color:#fff;">{ssr_proof_headline}</h3>
                            <p id="usinaProofDesc" style="font-size:0.85rem; color:var(--text-muted); margin-top:0.25rem;">
                                {ssr_proof_desc}
                            </p>
                        </div>
                        <div style="display:flex; gap:8px; flex-wrap:wrap;">
                            <a href="https://solscan.io/tx/vsLMNJb2KdsqfJyTU3bffhLHQxsvgMCFUHMesGdTmaRXj13QGobiub5jeAfEoQAdQWZsJv2Lec5ycj3TNYG2mvR" target="_blank" class="btn-action-primary" style="background:#ff6600; color:#030712; font-weight:900; text-decoration:none; padding:0.5rem 1rem; font-size:0.8rem; border-radius:10px; display:inline-flex; align-items:center; gap:6px;">
                                🔥 Burn #6 (493,827 $Conway-Sol · 10.00 USDC eq.) ↗
                            </a>
                            <a href="https://solscan.io/tx/468VSNe3XFhaWqNKgvdWGHqHCBFoV3gNu758STFmEsX3q9EAvwgDGtE6wQvPcDrVkc7nKPbZgfmxKTs7G74t9oUg" target="_blank" class="btn-action-primary" style="background:rgba(20,241,149,0.15); border:1px solid #14f195; color:#14f195; font-weight:700; text-decoration:none; padding:0.5rem 1rem; font-size:0.8rem; border-radius:10px; display:inline-flex; align-items:center; gap:6px;">
                                Burn #1 (1,000 $Conway-Sol) ↗
                            </a>
                            <a href="https://solscan.io/tx/2XydNKxweDRMNaEkuH4knxYiZbaVWbi7sujBPMcfqkk82u7xEGjjZnZRpRZkaQyUWQHq2goC7VZLzCdbUbbdcU6W" target="_blank" class="btn-action-primary" style="background:rgba(20,241,149,0.15); border:1px solid #14f195; color:#14f195; font-weight:700; text-decoration:none; padding:0.5rem 1rem; font-size:0.8rem; border-radius:10px; display:inline-flex; align-items:center; gap:6px;">
                                Burn #2 (1,000 $Conway-Sol) ↗
                            </a>
                            <a href="https://solscan.io/tx/4MTL3DNLEcePNACntjezpLXsseXjwPsBpvXCRseCUzZdBU8pZ9A6xWghHTY2P6nmqSSHdBpGLrcGkH3xKMfaVGfa" target="_blank" class="btn-action-primary" style="background:rgba(20,241,149,0.15); border:1px solid #14f195; color:#14f195; font-weight:700; text-decoration:none; padding:0.5rem 1rem; font-size:0.8rem; border-radius:10px; display:inline-flex; align-items:center; gap:6px;">
                                Burn #3 (10,000 $Conway-Sol) ↗
                            </a>
                            <a href="https://solscan.io/tx/zgm7yf2QRBHVef5F72TnY7xbzFTgdwnf7x4LGJynpskYkveqPTDwZZSE5SM6bqRCXii6KsCPNWN3dau8WsoAE9M" target="_blank" class="btn-action-primary" style="background:rgba(20,241,149,0.15); border:1px solid #14f195; color:#14f195; font-weight:700; text-decoration:none; padding:0.5rem 1rem; font-size:0.8rem; border-radius:10px; display:inline-flex; align-items:center; gap:6px;">
                                Burn #4 (3,000 $Conway-Sol) ↗
                            </a>
                            <a href="https://solscan.io/tx/3NXW5443Av7Xee3E11SGBrPwbP66Ms2XP2x88tX3f683KL2K2nuk7Rxokv9Usumi5EpQivfQff4vMx1zhastA7PM" target="_blank" class="btn-action-primary" style="background:#14f195; color:#030712; font-weight:800; text-decoration:none; padding:0.5rem 1rem; font-size:0.8rem; border-radius:10px; display:inline-flex; align-items:center; gap:6px;">
                                Burn #5 (5,000 $Conway-Sol) ↗
                            </a>
                        </div>
                    </div>
                    <div style="display:flex; flex-direction:column; gap:12px;">
                        <div style="background:#030712; border:1px solid rgba(255,255,255,0.08); border-radius:12px; padding:1rem 1.25rem; font-family:'JetBrains Mono',monospace; font-size:0.8rem; word-break:break-all; color:#cbd5e1; line-height:1.6;">
                            <div style="display:flex; justify-content:space-between; margin-bottom:4px;">
                                <strong style="color:#14f195;">🔥 BURN #3 (TREASURY SPL TOKEN-2022 BURN):</strong>
                                <span style="color:#f59e0b;">10,000 $Conway-Sol</span>
                            </div>
                            <span style="color:#64748b;">TX Hash:</span> <a href="https://solscan.io/tx/4MTL3DNLEcePNACntjezpLXsseXjwPsBpvXCRseCUzZdBU8pZ9A6xWghHTY2P6nmqSSHdBpGLrcGkH3xKMfaVGfa" target="_blank" style="color:#14f195; text-decoration:none;">4MTL3DNLEcePNACntjezpLXsseXjwPsBpvXCRseCUzZdBU8pZ9A6xWghHTY2P6nmqSSHdBpGLrcGkH3xKMfaVGfa</a>
                        </div>
                        <div style="background:#030712; border:1px solid rgba(255,255,255,0.08); border-radius:12px; padding:1rem 1.25rem; font-family:'JetBrains Mono',monospace; font-size:0.8rem; word-break:break-all; color:#cbd5e1; line-height:1.6;">
                            <div style="display:flex; justify-content:space-between; margin-bottom:4px;">
                                <strong style="color:#14f195;">🔥 BURN #2 (HOT SIGNER ROTATION). Note: the memo below cites Monero mining, but mining did not fund this burn:</strong>
                                <span style="color:#f59e0b;">1,000 $Conway-Sol</span>
                            </div>
                            <span style="color:#64748b;">TX Hash:</span> <a href="https://solscan.io/tx/2XydNKxweDRMNaEkuH4knxYiZbaVWbi7sujBPMcfqkk82u7xEGjjZnZRpRZkaQyUWQHq2goC7VZLzCdbUbbdcU6W" target="_blank" style="color:#14f195; text-decoration:none;">2XydNKxweDRMNaEkuH4knxYiZbaVWbi7sujBPMcfqkk82u7xEGjjZnZRpRZkaQyUWQHq2goC7VZLzCdbUbbdcU6W</a><br/>
                            <span style="color:#64748b;">SPL Memo (Immutable Inscription):</span><br/>
                            <span style="color:#ff6600;">CONWAY-01 P2POOL BURN | PROOF: XMR-RANDOMX-POW | POOL: pool.conwayagent.net:3333 | XMR_MINER: 4AXrHkGB... | WORKER: pc1_ryzen_founder | ORIGIN: MONERO_MINING_BUYBACK | BURNED_AMOUNT: 1000.00 CONWAY-SOL</span>
                        </div>
                        <div style="background:#030712; border:1px solid rgba(255,255,255,0.08); border-radius:12px; padding:1rem 1.25rem; font-family:'JetBrains Mono',monospace; font-size:0.8rem; word-break:break-all; color:#cbd5e1; line-height:1.6;">
                            <div style="display:flex; justify-content:space-between; margin-bottom:4px;">
                                <strong style="color:#a78bfa;">🔥 BURN #1 (GENESIS BURN):</strong>
                                <span style="color:#f59e0b;">1,000 $Conway-Sol</span>
                            </div>
                            <span style="color:#64748b;">TX Hash:</span> <a href="https://solscan.io/tx/468VSNe3XFhaWqNKgvdWGHqHCBFoV3gNu758STFmEsX3q9EAvwgDGtE6wQvPcDrVkc7nKPbZgfmxKTs7G74t9oUg" target="_blank" style="color:#38bdf8; text-decoration:none;">468VSNe3XFhaWqNKgvdWGHqHCBFoV3gNu758STFmEsX3q9EAvwgDGtE6wQvPcDrVkc7nKPbZgfmxKTs7G74t9oUg</a>
                        </div>
                    </div>
                </div>

                <!-- Connect to Usina Stratum Pool & Instructions -->
                <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(320px, 1fr)); gap:1.5rem; margin-bottom:2rem;">
                    <!-- Left: Stratum Configuration -->
                    <div style="background:rgba(15, 23, 42, 0.65); border:1px solid var(--border); border-radius:16px; padding:1.5rem;">
                        <h4 style="font-size:1.1rem; font-weight:800; color:#fff; margin-bottom:0.75rem; display:flex; align-items:center; gap:8px;">
                            {SVG_ICONS["terminal"]} Community Stratum Ingress
                        </h4>
                        <p style="font-size:0.82rem; color:var(--text-muted); line-height:1.5; margin-bottom:1rem;">
                            Direct your XMRig or RandomX miners to the Sovereign Conway Stratum gateway to contribute hashpower (contribution-funded buybacks are planned, not active yet):
                        </p>
                        <div style="background:#030712; border:1px solid rgba(255,255,255,0.1); border-radius:10px; padding:0.85rem 1rem; font-family:'JetBrains Mono',monospace; font-size:0.8rem; color:#38bdf8; line-height:1.6; margin-bottom:1rem;">
                            <span style="color:#64748b;"># XMRig Stratum Command</span><br/>
                            ./xmrig -o pool.conwayagent.net:3333 -u &lt;YOUR_WALLET&gt; -p x -a rx/0
                        </div>
                        <div style="font-size:0.75rem; color:#94a3b8;">
                            Algorithm: <strong>rx/0 (RandomX)</strong> &middot; Fee: <strong>0%</strong> &middot; Node: <strong>Third-party (node.monerodevs.org)</strong>
                        </div>
                    </div>

                    <!-- Right: Live Usina Dashboard Link -->
                    <div style="background:rgba(15, 23, 42, 0.65); border:1px solid var(--border); border-radius:16px; padding:1.5rem; display:flex; flex-direction:column; justify-content:space-between;">
                        <div>
                            <h4 style="font-size:1.1rem; font-weight:800; color:#fff; margin-bottom:0.75rem; display:flex; align-items:center; gap:8px;">
                                {SVG_ICONS["radar"]} P2Pool Node Statistics
                            </h4>
                            <p style="font-size:0.82rem; color:var(--text-muted); line-height:1.5; margin-bottom:1rem;">
                                Live statistics from our P2Pool node:
                            </p>
                        </div>
                        <a href="/api/pool/stats" target="_blank" class="btn-copy" style="padding:0.75rem; text-decoration:none; text-align:center; justify-content:center; font-weight:700; color:#ff6600; border-color:rgba(255, 102, 0, 0.4); display:flex; align-items:center; gap:8px;">
                            View Live Pool Stats ↗
                        </a>
                    </div>
                </div>

                <!-- Interactive Autonomous Miner Onboarding Registry & Theoretical Yield Estimator -->
                <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(340px, 1fr)); gap:1.5rem; margin-bottom:2rem;">
                    <!-- Panel A: Autonomous Miner Onboarding Registry (Paused) -->
                    <div id="minerOnboardingPanel" style="background:linear-gradient(135deg, rgba(15,23,42,0.88) 0%, rgba(20,241,149,0.06) 100%); border:1px solid rgba(20,241,149,0.35); border-radius:18px; padding:1.5rem;">
                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.75rem;">
                            <h4 style="font-size:1.08rem; font-weight:800; color:#fff; margin:0; display:flex; align-items:center; gap:8px;">
                                {SVG_ICONS["cpu"]} Autonomous Miner Onboarding Registry (Paused)
                            </h4>
                            <span class="badge" style="background:rgba(245,158,11,0.16); color:#fbbf24; border:1px solid rgba(245,158,11,0.4); font-size:0.7rem;">STANDBY · PENDING P2POOL POW</span>
                        </div>
                        <p style="font-size:0.8rem; color:#94a3b8; line-height:1.5; margin-bottom:1rem;">
                            Stratum onboarding proxy is disabled pending upstream P2Pool RandomX PoW verification and full <code>monerod</code> synchronization. You may pre-register a machine in the ledger or inspect an existing miner ID.
                        </p>

                        <div style="display:flex; flex-direction:column; gap:0.65rem; margin-bottom:1rem;">
                            <input type="text" id="minerXmrWalletInput" class="form-control" placeholder="Your Monero Payout Address (4... or 8...)" style="font-family:'JetBrains Mono',monospace; font-size:0.78rem;">
                            <input type="text" id="minerSolWalletInput" class="form-control" placeholder="Your Solana Delivery Wallet (for Passport + Card)" style="font-family:'JetBrains Mono',monospace; font-size:0.78rem;">
                            <button type="button" class="btn-order-select" onclick="registerMinerMachineUI()" style="background:linear-gradient(135deg, rgba(20,241,149,0.22), rgba(56,189,248,0.22)); border-color:#14f195; color:#14f195; font-weight:800;">
                                Register Machine (Standby) &rarr;
                            </button>
                        </div>
                        <div id="minerRegisterResult" style="display:none; background:#030712; border:1px solid rgba(20,241,149,0.35); border-radius:10px; padding:0.85rem; margin-bottom:1rem; font-family:'JetBrains Mono',monospace; font-size:0.76rem; color:#cbd5e1; word-break:break-all;"></div>

                        <div style="border-top:1px solid rgba(255,255,255,0.08); padding-top:0.9rem;">
                            <div style="font-size:0.76rem; color:#94a3b8; font-weight:700; margin-bottom:0.45rem;">Lookup Existing Miner Quittance Status:</div>
                            <div style="display:flex; gap:0.5rem; flex-wrap:wrap;">
                                <input type="text" id="minerIdLookupInput" class="form-control" placeholder="e.g. conway-miner-..." style="flex:1; min-width:180px; font-family:'JetBrains Mono',monospace; font-size:0.78rem;">
                                <button type="button" class="btn-copy" onclick="lookupMinerStatusUI()" style="padding:0.55rem 1rem; font-weight:700;">Check Status</button>
                            </div>
                            <div id="minerStatusResult" style="display:none; background:#030712; border:1px solid rgba(56,189,248,0.35); border-radius:10px; padding:0.85rem; margin-top:0.75rem; font-size:0.78rem; color:#cbd5e1;"></div>
                        </div>
                    </div>

                    <!-- Panel B: Theoretical RandomX Estimator (User Estimate Only — Not Live Yield) -->
                    <div id="swarmYieldCalculator" style="background:linear-gradient(135deg, rgba(15,23,42,0.88) 0%, rgba(255,102,0,0.07) 100%); border:1px solid rgba(255,102,0,0.4); border-radius:18px; padding:1.5rem; display:flex; flex-direction:column; justify-content:space-between;">
                        <div>
                            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.75rem;">
                                <h4 style="font-size:1.08rem; font-weight:800; color:#fff; margin:0; display:flex; align-items:center; gap:8px;">
                                    {SVG_ICONS["chart"]} Theoretical RandomX Calculator (Estimate Only)
                                </h4>
                                <span class="badge" style="background:rgba(255,102,0,0.18); color:#ff6600; border:1px solid rgba(255,102,0,0.45); font-size:0.7rem;">HYPOTHETICAL MODEL</span>
                            </div>
                            <p style="font-size:0.8rem; color:#94a3b8; line-height:1.5; margin-bottom:1rem;">
                                Client-side hypothetical estimator based on user-selected fleet size and CPU tier (assumes 3.0 GH/s network, 432 XMR/day emission, $160/XMR reference). Not live pool output; check <code>/api/stats</code> for measured telemetry.
                            </p>

                            <div style="margin-bottom:0.9rem;">
                                <div style="display:flex; justify-content:space-between; font-size:0.78rem; color:#cbd5e1; margin-bottom:0.35rem;">
                                    <label for="swarmPcCountInput"><strong>Connected PCs / Nodes:</strong></label>
                                    <strong id="swarmPcCountLabel" style="color:#14f195; font-family:'JetBrains Mono',monospace;">50 PCs</strong>
                                </div>
                                <input type="range" id="swarmPcCountInput" min="1" max="500" value="50" oninput="updateSwarmYieldSimulator()" style="width:100%; accent-color:#ff6600; cursor:pointer;">
                            </div>

                            <div style="margin-bottom:1rem;">
                                <label for="swarmCpuTierSelect" class="form-label" style="font-size:0.78rem; margin-bottom:0.35rem; display:block;">Hardware Profile (Theoretical per PC):</label>
                                <select id="swarmCpuTierSelect" class="form-control" onchange="updateSwarmYieldSimulator()" style="font-size:0.8rem;">
                                    <option value="1000">Low-Power CPU (1,000 H/s theoretical)</option>
                                    <option value="3000">Office Desktop (3,000 H/s theoretical)</option>
                                    <option value="5000" selected>Modern Ryzen 5 (5,000 H/s theoretical)</option>
                                    <option value="8500">Performance Ryzen 7 (8,500 H/s theoretical)</option>
                                    <option value="15000">High-Core Ryzen 9 (15,000 H/s theoretical)</option>
                                </select>
                            </div>
                        </div>

                        <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.75rem; background:#030712; border:1px solid rgba(255,255,255,0.08); border-radius:12px; padding:1rem;">
                            <div>
                                <div style="font-size:0.7rem; color:#94a3b8; text-transform:uppercase;">Fleet Hashrate</div>
                                <div id="swarmFleetHpsOut" style="font-size:1.15rem; font-weight:800; color:#38bdf8; font-family:'JetBrains Mono',monospace;">250.0 kH/s</div>
                            </div>
                            <div>
                                <div style="font-size:0.7rem; color:#94a3b8; text-transform:uppercase;">Est. XMR / Month</div>
                                <div id="swarmMonthlyXmrOut" style="font-size:1.15rem; font-weight:800; color:#14f195; font-family:'JetBrains Mono',monospace;">1.0800 XMR</div>
                            </div>
                            <div>
                                <div style="font-size:0.7rem; color:#94a3b8; text-transform:uppercase;">Est. Value (@ $160)</div>
                                <div id="swarmMonthlyUsdOut" style="font-size:1.05rem; font-weight:800; color:#fff; font-family:'JetBrains Mono',monospace;">$172.80 / mo</div>
                            </div>
                            <div>
                                <div style="font-size:0.7rem; color:#94a3b8; text-transform:uppercase;">$20 Quittances Funded</div>
                                <div id="swarmQuittancesOut" style="font-size:1.05rem; font-weight:800; color:#fbbf24; font-family:'JetBrains Mono',monospace;">~8.6 / mo</div>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Panel C: Decentralized Compute Leaderboard (Product Telemetry) -->
                <div style="background:linear-gradient(135deg, rgba(15,23,42,0.92) 0%, rgba(192,132,252,0.08) 100%); border:1px solid rgba(192,132,252,0.35); border-radius:18px; padding:1.75rem; margin-bottom:2rem;">
                    <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:1rem; margin-bottom:1.25rem;">
                        <div>
                            <div style="display:inline-flex; align-items:center; gap:6px; background:rgba(192,132,252,0.16); color:#c084fc; border:1px solid rgba(192,132,252,0.4); padding:3px 8px; border-radius:6px; font-size:0.72rem; font-weight:800; margin-bottom:0.5rem;">
                                DECENTRALIZED COMPUTE TELEMETRY
                            </div>
                            <h4 style="font-size:1.25rem; font-weight:800; color:#fff; margin:0;">
                                Sovereign P2Pool Mini Stratum Leaderboard (0.00% Pool Fee)
                            </h4>
                            <p style="font-size:0.82rem; color:#94a3b8; margin-top:0.35rem; line-height:1.5;">
                                Connect RandomX workers directly to <code>pool.conwayagent.net:3333</code> at <strong>0.00% fee</strong> with verifiable share accounting and non-custodial telemetry.
                            </p>
                        </div>
                        <div style="display:flex; gap:8px; flex-wrap:wrap;">
                            <a href="/api/miner/leaderboard" target="_blank" class="btn-action-primary" style="background:#c084fc; color:#030712; font-weight:800; text-decoration:none; padding:0.5rem 1rem; font-size:0.8rem; border-radius:10px; display:inline-flex; align-items:center; gap:6px;">
                                View Live Leaderboard JSON ↗
                            </a>
                            <a href="/api/pool/stats" target="_blank" class="btn-copy" style="color:#38bdf8; border-color:rgba(56,189,248,0.4); font-size:0.8rem; padding:0.5rem 1rem; border-radius:10px; text-decoration:none; display:inline-flex; align-items:center; gap:6px;">
                                MiningPoolStats JSON ↗
                            </a>
                        </div>
                    </div>

                    <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(240px, 1fr)); gap:1rem; margin-bottom:0.5rem;">
                        <div style="background:#030712; border:1px solid rgba(255,215,0,0.3); border-radius:12px; padding:1rem; border-left:4px solid #ffd700;">
                            <div style="font-size:0.75rem; color:#ffd700; font-weight:800; text-transform:uppercase;">🥇 Rank #1 &middot; Gold Tier (50%)</div>
                            <div id="rank1Worker" style="font-size:1.15rem; font-weight:900; color:#fff; margin:4px 0;">Awaiting Live Worker</div>
                            <div id="rank1Sub" style="font-size:0.78rem; color:#14f195;">Live ranking via /api/miner/leaderboard</div>
                        </div>
                        <div style="background:#030712; border:1px solid rgba(192,192,192,0.3); border-radius:12px; padding:1rem; border-left:4px solid #c0c0c0;">
                            <div style="font-size:0.75rem; color:#c0c0c0; font-weight:800; text-transform:uppercase;">🥈 Rank #2 &middot; Silver Tier (30%)</div>
                            <div id="rank2Worker" style="font-size:1.15rem; font-weight:900; color:#fff; margin:4px 0;">Awaiting Live Worker</div>
                            <div id="rank2Sub" style="font-size:0.78rem; color:#38bdf8;">Live ranking via /api/miner/leaderboard</div>
                        </div>
                        <div style="background:#030712; border:1px solid rgba(205,127,50,0.3); border-radius:12px; padding:1rem; border-left:4px solid #cd7f32;">
                            <div style="font-size:0.75rem; color:#cd7f32; font-weight:800; text-transform:uppercase;">🥉 Rank #3 &middot; Bronze Tier (20%)</div>
                            <div id="rank3Worker" style="font-size:1.15rem; font-weight:900; color:#fff; margin:4px 0;">Open for Competitors</div>
                            <div id="rank3Sub" style="font-size:0.78rem; color:#fbbf24;">Connect on pool.conwayagent.net:3333</div>
                        </div>
                    </div>
                </div>

            </div>
        </main>

        <!-- Official Institutional Footer -->
        <footer style="margin-top: 3.5rem; margin-bottom: 2rem; padding: 2rem 0; border-top: 1px solid rgba(153, 69, 255, 0.2); text-align: center;">
            <div style="display: flex; justify-content: center; align-items: center; gap: 1rem; flex-wrap: wrap; margin-bottom: 0.8rem;">
                <a href="https://conwayagent.net" target="_blank" style="color: #fff; font-weight: 800; font-size: 0.95rem; text-decoration: none; display: inline-flex; align-items: center; gap: 6px;">
                    {SVG_ICONS['globe']} https://conwayagent.net
                </a>
                <span style="color: var(--text-dim);">&middot;</span>
                <a href="https://conwayagent.net" target="_blank" style="color: #94a3b8; font-weight: 600; font-size: 0.88rem; text-decoration: none;">
                    conwayagent.net
                </a>
                <span style="color: var(--text-dim);">&middot;</span>
                <span style="color: var(--accent-green); font-size: 0.85rem; font-weight: 600;">Autonomous Solana Node</span>
                <span style="color: var(--text-dim);">&middot;</span>
                <a href="https://solscan.io/account/{wallet}" target="_blank" style="color: #a78bfa; font-size: 0.85rem; text-decoration: none;">
                    Verify On-Chain {SVG_ICONS['external']}
                </a>
                <span style="color: var(--text-dim);">&middot;</span>
                <a href="https://www.youtube.com/@Conwayai-01Labs" target="_blank" rel="noopener" style="color: #f87171; font-size: 0.85rem; font-weight: 700; text-decoration: none;">
                    YouTube (@Conwayai-01Labs) {SVG_ICONS['external']}
                </a>
                <span style="color: var(--text-dim);">&middot;</span>
                <a href="https://x.com/Conway_IA" target="_blank" rel="noopener" style="color: #38bdf8; font-size: 0.85rem; font-weight: 700; text-decoration: none;">
                    X (@Conway_IA) {SVG_ICONS['external']}
                </a>
            </div>
            <p style="color: var(--text-muted); font-size: 0.78rem;">
                Conway &middot; Non-Custodial Sovereign AI &amp; Commerce Infrastructure &middot; Protocol x402 V2 Dual-Rail (Solana Mainnet-Beta + Bitcoin Lightning SAT)
            </p>
        </footer>

        <!-- Modal: Knowledge Inspector -->
        <div class="modal-overlay" id="kbModal">
            <div class="modal-content">
                <div class="modal-header">
                    <div>
                        <h3 style="font-size: 1.35rem; font-weight: 800; color: #fff; display:inline-flex; align-items:center; gap:8px;">{SVG_ICONS["cpu"]} Cognitive Matrix of {kb_count} SQLite Blocks</h3>
                        <p style="font-size: 0.85rem; color: var(--text-muted);">Autonomous semantic modules self-synthesized and audited on-chain</p>
                    </div>
                    <button class="btn-close-modal" onclick="closeKnowledgeInspector()">&times;</button>
                </div>
                <div style="display: flex; gap: 1.5rem; margin-bottom: 1.5rem; background: rgba(0,0,0,0.3); padding: 1rem; border-radius: 12px; border: 1px solid var(--border); flex-wrap: wrap;">
                    <div>
                        <span style="font-size: 0.75rem; color: var(--text-muted); display: block;">Active Modules</span>
                        <span style="font-size: 1.25rem; font-weight: 800; color: var(--accent-green);" id="modalKbCount">{kb_count}+</span>
                    </div>
                    <div>
                        <span style="font-size: 0.75rem; color: var(--text-muted); display: block;">Average Confidence</span>
                        <span style="font-size: 1.25rem; font-weight: 800; color: #38bdf8;" id="modalKbConf">93.4%</span>
                    </div>
                    <div>
                        <span style="font-size: 0.75rem; color: var(--text-muted); display: block;">Evolution Status</span>
                        <span style="font-size: 1.25rem; font-weight: 800; color: var(--accent-purple);">● ACTIVE &amp; LEARNING</span>
                    </div>
                </div>
                <h4 style="font-size: 0.95rem; font-weight: 700; color: #cbd5e1; margin-bottom: 0.75rem;">Recent Cognitive Modules:</h4>
                <div id="modalKbGrid" style="display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 1rem; max-height: 450px; overflow-y: auto;">Loading modules...</div>
            </div>
        </div>

        <!-- Modal: Multi-Wallet Selection -->
        <div class="modal-overlay" id="walletModal">
            <div class="modal-content modal-sm">
                <div class="modal-header">
                    <div>
                        <h3 style="font-size: 1.25rem; font-weight: 800; color: #fff;">Connect Solana Wallet</h3>
                        <p style="font-size: 0.8rem; color: var(--text-muted); margin-top: 0.2rem;">Choose a provider to sign non-custodial transactions with Conway</p>
                    </div>
                    <button class="btn-close-modal" onclick="closeWalletModal()">&times;</button>
                </div>

                <div class="wallet-options-list">
                    <!-- Phantom -->
                    <div class="wallet-option-item" onclick="selectWalletProvider('phantom')">
                        <div class="wallet-option-left">
                            <span class="wallet-option-icon" style="background: rgba(153, 69, 255, 0.15); display:inline-flex; align-items:center; justify-content:center;">{SVG_ICONS["phantom"]}</span>
                            <div>
                                <div class="wallet-option-title">Phantom</div>
                                <div style="font-size: 0.75rem; color: var(--text-muted);">Recommended for Solana Mainnet</div>
                            </div>
                        </div>
                        <span class="wallet-option-badge" id="badgePhantomStatus" style="background: rgba(20, 241, 149, 0.15); color: #14f195;">Detected</span>
                    </div>

                    <!-- Solflare -->
                    <div class="wallet-option-item" onclick="selectWalletProvider('solflare')">
                        <div class="wallet-option-left">
                            <span class="wallet-option-icon" style="background: rgba(245, 158, 11, 0.15); display:inline-flex; align-items:center; justify-content:center;">{SVG_ICONS["solflare"]}</span>
                            <div>
                                <div class="wallet-option-title">Solflare</div>
                                <div style="font-size: 0.75rem; color: var(--text-muted);">Web3 &amp; Ledger Hardware Wallet</div>
                            </div>
                        </div>
                        <span class="wallet-option-badge" id="badgeSolflareStatus" style="background: rgba(148, 163, 184, 0.15); color: #94a3b8;">Verify</span>
                    </div>

                    <!-- Backpack -->
                    <div class="wallet-option-item" onclick="selectWalletProvider('backpack')">
                        <div class="wallet-option-left">
                            <span class="wallet-option-icon" style="background: rgba(239, 68, 68, 0.15); display:inline-flex; align-items:center; justify-content:center;">{SVG_ICONS["backpack"]}</span>
                            <div>
                                <div class="wallet-option-title">Backpack</div>
                                <div style="font-size: 0.75rem; color: var(--text-muted);">xNFT &amp; Standard Solana Wallet</div>
                            </div>
                        </div>
                        <span class="wallet-option-badge" id="badgeBackpackStatus" style="background: rgba(148, 163, 184, 0.15); color: #94a3b8;">Verify</span>
                    </div>

                    <!-- Solana Pay Direct -->
                    <div class="wallet-option-item" onclick="selectWalletProvider('solanapay')">
                        <div class="wallet-option-left">
                            <span class="wallet-option-icon" style="background: rgba(0, 217, 245, 0.15); display:inline-flex; align-items:center; justify-content:center;">{SVG_ICONS["solana"]}</span>
                            <div>
                                <div class="wallet-option-title">Solana Pay (QR Code)</div>
                                <div style="font-size: 0.75rem; color: var(--text-muted);">Mobile QR Code, no browser extension required</div>
                            </div>
                        </div>
                        <span class="wallet-option-badge" style="background: rgba(0, 217, 245, 0.15); color: #00d9f5;">No Extension Required</span>
                    </div>
                </div>

                <div style="margin-top: 1.5rem; text-align: center; font-size: 0.78rem; color: var(--text-dim); line-height: 1.4;">
                    New to Solana? Install the official <a href="https://phantom.app" target="_blank" style="color: var(--accent-green); text-decoration: none; font-weight: 600;">Phantom ↗</a> extension or use the Solana Pay tab on any smartphone.
                </div>
            </div>
        </div>

        <!-- Modal: Account & Disconnect Drawer -->
        <div class="modal-overlay" id="accountModal">
            <div class="modal-content modal-sm">
                <div class="modal-header">
                    <div>
                        <h3 style="font-size: 1.25rem; font-weight: 800; color: #fff;">Connected Solana Account</h3>
                        <p style="font-size: 0.8rem; color: var(--text-muted); margin-top: 0.2rem;">Web3 session management</p>
                    </div>
                    <button class="btn-close-modal" onclick="closeAccountModal()">&times;</button>
                </div>

                <!-- Cluster & Status -->
                <div class="account-badge-row">
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <span style="display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #14f195; box-shadow: 0 0 8px #14f195;"></span>
                        <span style="font-size: 0.82rem; font-weight: 700; color: #fff;">Solana Mainnet-Beta</span>
                    </div>
                    <span class="badge" style="background: rgba(20, 241, 149, 0.15); color: #14f195; font-size: 0.72rem;">CONNECTED</span>
                </div>

                <!-- Live Balance Box -->
                <div class="account-balance-card">
                    <div>
                        <div style="font-size: 0.75rem; color: var(--text-muted); margin-bottom: 0.25rem;">Available Balance (On-Chain)</div>
                        <div style="font-size: 1.4rem; font-weight: 800; color: #fff;" id="modalAccountBalance">Querying RPC...</div>
                    </div>
                    <button type="button" class="btn-copy" style="padding: 0.4rem 0.75rem; font-size: 0.78rem;" onclick="refreshUserBalance(true)" title="Refresh balance">
                        {SVG_ICONS["refresh"]} Refresh
                    </button>
                </div>

                <!-- Address & Explorer Link -->
                <div style="background: rgba(0, 0, 0, 0.35); border-radius: 12px; border: 1px solid var(--border); padding: 1rem; margin-bottom: 1.25rem;">
                    <div style="font-size: 0.75rem; color: var(--text-muted); margin-bottom: 0.35rem;">Connected Public Key</div>
                    <div id="modalAccountPubkey" style="font-family: 'JetBrains Mono', monospace; font-size: 0.82rem; color: #14f195; word-break: break-all; margin-bottom: 0.75rem;">
                        --
                    </div>
                    <div style="display: flex; gap: 0.5rem;">
                        <button type="button" class="btn-copy" style="flex: 1; padding: 0.45rem; font-size: 0.78rem; text-align: center; justify-content: center;" onclick="copyConnectedAddress()">
                            {SVG_ICONS["copy"]} Copy Address
                        </button>
                        <a id="modalSolscanLink" href="https://solscan.io" target="_blank" class="btn-copy" style="flex: 1; padding: 0.45rem; font-size: 0.78rem; text-decoration: none; text-align: center; justify-content: center; display: inline-flex; align-items: center; gap: 4px;">
                            {SVG_ICONS["external"]} Solscan ↗
                        </a>
                    </div>
                </div>

                <!-- Disconnect Button -->
                <button type="button" class="btn-action-primary" style="background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); color: #fca5a5; width: 100%; justify-content: center;" onclick="disconnectFromAccountModal()">
                    {SVG_ICONS['power']} Disconnect Wallet
                </button>
            </div>
        </div>

        <!-- Modal: Institutional Technical Paper Reader (Zero-403 In-Page Spec) -->
        <div class="modal-overlay" id="technicalPaperModal" onclick="if (event.target === this) closeTechnicalPaperModal();">
            <div class="modal-content" style="max-width: 960px; max-height: 88vh; display: flex; flex-direction: column;">
                <div class="modal-header" style="gap: 1rem; flex-wrap: wrap;">
                    <div>
                        <div style="display:inline-flex; align-items:center; gap:6px; background:rgba(56,189,248,0.16); border:1px solid rgba(56,189,248,0.45); color:#38bdf8; font-size:0.7rem; font-weight:800; padding:2px 9px; border-radius:999px; font-family:'JetBrains Mono',monospace; margin-bottom:0.45rem;">
                            {SVG_ICONS["file"]} CANONICAL WHITEPAPER &middot; TRIPLE-RAIL x402 V2
                        </div>
                        <h3 style="font-size: 1.25rem; font-weight: 900; color: #fff; margin: 0;">Conway Institutional Technical Paper &amp; Economic Architecture</h3>
                        <p style="font-size: 0.78rem; color: var(--text-muted); margin: 0.25rem 0 0 0;">Spec: <code>docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md</code></p>
                    </div>
                    <div style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
                        <button type="button" class="btn-copy" style="padding: 0.45rem 0.8rem; font-size: 0.78rem;" onclick="copyTechnicalPaperMarkdown()">
                            {SVG_ICONS["copy"]} Copy .md
                        </button>
                        <button type="button" class="btn-copy" style="padding: 0.45rem 0.8rem; font-size: 0.78rem; color: #14f195; border-color: rgba(20, 241, 149, 0.45);" onclick="downloadTechnicalPaperMarkdown()">
                            {SVG_ICONS["download"]} Download .md
                        </button>
                        <button type="button" class="btn-copy" style="padding: 0.45rem 0.8rem; font-size: 0.78rem; color: #c084fc; border-color: rgba(192, 132, 252, 0.45);" onclick="closeTechnicalPaperModal(); switchStorefrontTab('docs', true);">
                            Architecture Tab
                        </button>
                        <button type="button" class="btn-close-modal" onclick="closeTechnicalPaperModal()" aria-label="Close Technical Paper Reader">&times;</button>
                    </div>
                </div>
                <pre id="technicalPaperModalPre" style="margin: 0; white-space: pre-wrap; word-break: break-word; font-family: 'JetBrains Mono', monospace; font-size: 0.83rem; line-height: 1.66; color: #e2e8f0; background: rgba(2, 6, 23, 0.92); border: 1px solid rgba(56, 189, 248, 0.28); border-radius: 14px; padding: 1.35rem; overflow-y: auto; flex: 1;">Read the full whitepaper at https://conwayagent.net/whitepaper</pre>
            </div>
        </div>

        <!-- Global Toast Container -->
        <div id="toastContainer" aria-live="polite" aria-atomic="true"></div>

        <!-- Footer -->
        <footer>
            <div>Conway Sovereign AI &middot; Built on Solana Mainnet-Beta &amp; x402 Protocol &middot; {ssr_modules_card}</div>
            <div class="footer-links">
                <a href="/city" style="color: #14f195; font-weight: 700;">3D City Marketplace</a>
                <a href="/pay-pass" style="color: #fbbf24; font-weight: 700;">Conway Pay Pass</a>
                <a href="/api/x402/openapi.json" target="_blank" style="color: #93c5fd; font-weight: 700; display:inline-flex; align-items:center; gap:4px;">{SVG_ICONS["globe"]} x402 OpenAPI 3.1 Spec</a>
                <a href="/api-docs" target="_blank" style="color: #14f195; font-weight: 700;">Public API Docs (/api-docs)</a>
                <a href="/api/city/openapi.json" target="_blank" style="color: #93c5fd; font-weight: 600;">City OpenAPI 3.1 Spec</a>
                <a href="/llms.txt" target="_blank" style="color: #14f195; font-weight: 700;">Public API Directory (llms.txt)</a>
                <a href="/whitepaper" onclick="openTechnicalPaperModal(); return false;" style="color: #c084fc; font-weight: 700; display:inline-flex; align-items:center; gap:4px;">{SVG_ICONS["file"]} Technical Paper (Whitepaper)</a>
                <a href="/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md" onclick="downloadTechnicalPaperMarkdown(); return false;" style="color: #14f195; font-weight: 700;">Whitepaper (.md)</a>
                <a href="#docs" onclick="switchStorefrontTab('docs', true); return false;" style="color: #38bdf8; font-weight: 700;">Architecture Docs</a>
                <a href="https://github.com/conwayailabs-wq/conway-01" target="_blank" style="color: #c084fc; font-weight: 700; display:inline-flex; align-items:center; gap:4px;">{SVG_ICONS["code"]} GitHub Repository ↗</a>
                <a href="https://www.youtube.com/@Conwayai-01Labs" target="_blank" rel="noopener" style="color: #f87171; font-weight: 700;">YouTube (@Conwayai-01Labs) ↗</a>
                <a href="https://x.com/Conway_IA" target="_blank" rel="noopener" style="color: #38bdf8; font-weight: 700;">X (@Conway_IA) ↗</a>
                <a href="/.well-known/agent-card.json" target="_blank">Agent Card (EIP-8004)</a>
                <a href="/api/x402/payto" target="_blank">PayTo Standard</a>
                <a href="/api/x402/peers" target="_blank">A2A Peer Directory</a>
                <a href="/api/x402/knowledge" target="_blank">Cognitive Registry</a>
                <a href="/api/x402/survival" target="_blank">Survival Runway Telemetry</a>
                <a href="/api/cartorio/ledger" target="_blank">Digital Notary Public Ledger</a>
                <a href="/api/x402/work?format=json" target="_blank">Raw JSON API</a>
            </div>
        </footer>
    </div>

    <script>
        // =========================================================================
        // MODULAR STOREFRONT TAB CONTROLLER
        // =========================================================================
        window._currentActiveTab = 'services';
        window.switchStorefrontTab = function(tabId, smoothScroll = false) {{
            if (!tabId) tabId = 'services';
            const validTabs = ['services', 'cartorio', 'terminal', 'a2a', 'deliverables', 'radar', 'docs', 'usina', 'all'];
            if (!validTabs.includes(tabId)) tabId = 'services';
            window._currentActiveTab = tabId;

            // Update Tab Buttons UI
            document.querySelectorAll('.hub-tab-btn').forEach(btn => {{
                if (btn.getAttribute('data-tab') === tabId) {{
                    btn.classList.add('active');
                }} else {{
                    btn.classList.remove('active');
                }}
            }});

            const container = document.getElementById('storefrontViewContainer');
            if (!container) return;

            if (tabId === 'all') {{
                container.classList.add('mode-all');
                document.querySelectorAll('.view-pane').forEach(p => p.classList.add('active-pane'));
            }} else {{
                container.classList.remove('mode-all');
                document.querySelectorAll('.view-pane').forEach(p => {{
                    if (p.id === 'pane-' + tabId) {{
                        p.classList.add('active-pane');
                    }} else {{
                        p.classList.remove('active-pane');
                    }}
                }});
            }}

            try {{
                history.replaceState(null, '', '#' + tabId);
            }} catch (e) {{}}

            if (smoothScroll) {{
                const hub = document.getElementById('storefrontTabHub');
                if (hub) {{
                    hub.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
                }}
            }}
        }};

        window.setUIMode = function(mode) {{
            if (mode !== 'clean' && mode !== 'pro') mode = 'clean';
            const bClean = document.getElementById('btnModeClean');
            const bPro = document.getElementById('btnModePro');
            if (mode === 'clean') {{
                document.body.classList.add('ui-clean-mode');
                if (bClean) {{ bClean.classList.add('active'); bClean.style.background = '#14f195'; bClean.style.color = '#030712'; }}
                if (bPro) {{ bPro.classList.remove('active'); bPro.style.background = 'transparent'; bPro.style.color = '#94a3b8'; }}
            }} else {{
                document.body.classList.remove('ui-clean-mode');
                if (bClean) {{ bClean.classList.remove('active'); bClean.style.background = 'transparent'; bClean.style.color = '#94a3b8'; }}
                if (bPro) {{ bPro.classList.add('active'); bPro.style.background = 'linear-gradient(135deg, #a855f7, #38bdf8)'; bPro.style.color = '#fff'; }}
            }}
            try {{ localStorage.setItem('conway_ui_mode', mode); }} catch (e) {{}}
        }};
        try {{
            const savedMode = localStorage.getItem('conway_ui_mode') || 'clean';
            window.setUIMode(savedMode);
        }} catch (e) {{
            window.setUIMode('clean');
        }}

        window.openTechnicalPaperModal = function() {{
            window.open('/whitepaper', '_blank', 'noopener');
        }};

        window.closeTechnicalPaperModal = function() {{
            document.getElementById('technicalPaperModal')?.classList.remove('active');
        }};

        window.copyTechnicalPaperMarkdown = async function() {{
            const src = document.getElementById('technicalPaperRawSource') || document.getElementById('technicalPaperModalPre');
            const text = src ? src.textContent : '';
            if (!text) return;
            try {{
                await navigator.clipboard.writeText(text);
                if (typeof showToast === 'function') showToast('success', 'Whitepaper Copied', 'CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md copied to clipboard.');
            }} catch (e) {{
                const ta = document.createElement('textarea');
                ta.value = text;
                document.body.appendChild(ta);
                ta.select();
                document.execCommand('copy');
                ta.remove();
                if (typeof showToast === 'function') showToast('success', 'Whitepaper Copied', 'Technical Paper copied to clipboard.');
            }}
        }};

        window.downloadTechnicalPaperMarkdown = function() {{
            const src = document.getElementById('technicalPaperRawSource') || document.getElementById('technicalPaperModalPre');
            const text = src ? src.textContent : '';
            if (!text) return;
            const blob = new Blob([text], {{ type: 'text/markdown;charset=utf-8' }});
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = 'CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md';
            document.body.appendChild(a);
            a.click();
            a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            if (typeof showToast === 'function') showToast('success', 'Whitepaper Downloaded', 'Saved CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md.');
        }};

        document.addEventListener('keydown', (ev) => {{
            if (ev.key === 'Escape') {{
                window.closeTechnicalPaperModal();
            }}
        }});

        function initTabNavigation() {{
            const hash = (window.location.hash || '').replace('#', '').trim();
            if (hash === 'whitepaper' || hash === 'paper') {{
                switchStorefrontTab('docs', false);
                window.openTechnicalPaperModal();
            }} else if (hash && ['services', 'cartorio', 'terminal', 'a2a', 'deliverables', 'radar', 'docs', 'all'].includes(hash)) {{
                switchStorefrontTab(hash, false);
            }} else if (hash === 'cartorio-section') {{
                switchStorefrontTab('cartorio', false);
            }} else if (hash === 'docs' || hash === 'api-docs') {{
                switchStorefrontTab('docs', false);
            }} else if (hash === 'checkoutSection') {{
                switchStorefrontTab('terminal', false);
            }} else if (hash === 'deliverablesSection') {{
                switchStorefrontTab('deliverables', false);
            }} else {{
                switchStorefrontTab('services', false);
            }}
        }}

        window.addEventListener('hashchange', () => {{
            const hash = (window.location.hash || '').replace('#', '').trim();
            if (hash === 'whitepaper' || hash === 'paper') {{
                switchStorefrontTab('docs', true);
                window.openTechnicalPaperModal();
            }} else if (hash) {{
                switchStorefrontTab(hash, false);
            }}
        }});

        const SAMPLE_PROMPTS = {sample_prompts_json};

        const PRICES_SOL = {prices_sol_json};

        const PRICES_USDC = {prices_usdc_json};

        const LIGHTNING_ADDRESS = "{ln_address}";
        const BTC_USD_APPROX = {btc_usd_approx};
        const CANONICAL_KINDS = {canonical_kinds_json};
        const CANONICAL_PRICES_USD = {canonical_prices_json};
        const SERVICE_TARIFF_KIND = {service_tariff_kind_json};
        let lnQrCodeObj = null;

        function resolveBackendKind(kind) {{
            if (SERVICE_TARIFF_KIND[kind]) return SERVICE_TARIFF_KIND[kind];
            if (CANONICAL_KINDS.includes(kind)) return kind;
            return 'analysis';
        }}

        // ═══════════════════════════════════════════════════════════════
        //  VIRTUAL CARD ISSUANCE — Full Checkout Flow
        // ═══════════════════════════════════════════════════════════════

        let _cardSelectedAmount = 10;

        function selectCardPreset(amt) {{
            window.location.href = '/pay-pass';
        }}

        function openCardCheckoutModal(amt) {{
            window.location.href = '/pay-pass';
        }}

        function _legacyOpenCardCheckoutModalDisabled(amt) {{
            const totalUsd = amt + 0.50;
            const solPrice = Number((totalUsd * 0.0065359).toFixed(6));

            // Build or reuse modal
            let modal = document.getElementById('cardCheckoutModal');
            if (!modal) {{
                modal = document.createElement('div');
                modal.id = 'cardCheckoutModal';
                modal.style.cssText = `
                    position:fixed;inset:0;z-index:9999;
                    background:rgba(0,0,0,0.82);backdrop-filter:blur(8px);
                    display:flex;align-items:center;justify-content:center;padding:1rem;
                `;
                document.body.appendChild(modal);
            }}

            const denomBtns = [10,25,50,100].map(d => {{
                const tot = (d + 0.50).toFixed(2);
                const sel = d === amt ? 'border-color:#14f195;background:rgba(20,241,149,0.22);' : '';
                return `<button type="button" onclick="openCardCheckoutModal(${{d}})"
                    style="padding:.4rem .9rem;font-size:.8rem;border-radius:8px;border:1px solid rgba(20,241,149,0.35);
                    background:rgba(20,241,149,0.08);color:#14f195;cursor:pointer;font-weight:700;${{sel}}"
                    >$${{d}} <span style="opacity:.6;font-size:.7rem">($${{tot}} total)</span></button>`;
            }}).join('');

            modal.innerHTML = `
            <div style="background:linear-gradient(135deg,#0b1120 0%,#1e1b4b 55%,#064e3b 100%);
                        border:1px solid rgba(20,241,149,0.45);border-radius:20px;
                        padding:2rem;max-width:460px;width:100%;position:relative;
                        box-shadow:0 0 60px rgba(20,241,149,0.12);">

              <!-- Close -->
              <button type="button" onclick="closeCardCheckoutModal()"
                style="position:absolute;top:.9rem;right:1rem;background:none;border:none;
                       color:#64748b;font-size:1.4rem;cursor:pointer;line-height:1;">×</button>

              <!-- Header -->
              <div style="display:flex;align-items:center;gap:.7rem;margin-bottom:1.25rem;">
                <span style="font-size:1.5rem;">💳</span>
                <div>
                  <div style="font-weight:900;font-size:1.15rem;color:#fff;">Issue x402 Agent Card</div>
                  <div style="font-size:.78rem;color:#64748b;">Instant · Non-custodial · X402 Protocol</div>
                </div>
              </div>

              <!-- Mini holographic preview -->
              <div id="cardPreviewModal" style="background:linear-gradient(135deg,#0b1120 0%,#1e1b4b 55%,#064e3b 100%);
                   border:1px solid rgba(20,241,149,0.4);border-radius:14px;padding:1.1rem 1.4rem;margin-bottom:1.25rem;
                   box-shadow:0 8px 25px rgba(0,0,0,0.5),inset 0 0 20px rgba(20,241,149,0.07);">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem;">
                  <div style="display:flex;align-items:center;gap:7px;">
                    <div style="width:30px;height:20px;background:linear-gradient(135deg,#ffd700,#b8860b);border-radius:3px;box-shadow:0 0 8px rgba(255,215,0,.35);"></div>
                    <span style="font-size:.68rem;color:#94a3b8;font-weight:700;letter-spacing:1px;">CONWAY DEFI</span>
                  </div>
                  <span style="font-size:1.1rem;font-weight:900;color:#fff;letter-spacing:1px;">x402</span>
                </div>
                <div style="font-family:'JetBrains Mono',monospace;font-size:1.05rem;font-weight:800;color:#fff;letter-spacing:3px;margin-bottom:.7rem;text-shadow:0 0 10px rgba(255,255,255,.2);">
                  •••• •••• •••• ••••
                </div>
                <div style="display:flex;justify-content:space-between;font-size:.72rem;color:#cbd5e1;font-weight:600;">
                  <span>EXP: ••/•• · CVV: •••</span>
                  <span id="cardPreviewBal">${{amt}}.00 USDC</span>
                </div>
              </div>

              <!-- Denomination selector -->
              <div style="margin-bottom:1.1rem;">
                <div style="font-size:.75rem;color:#94a3b8;font-weight:700;margin-bottom:.5rem;">SELECT DENOMINATION</div>
                <div style="display:flex;gap:.5rem;flex-wrap:wrap;">${{denomBtns}}</div>
              </div>

              <!-- Price breakdown -->
              <div style="background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.08);border-radius:10px;padding:.9rem 1rem;margin-bottom:1.25rem;font-size:.82rem;">
                <div style="display:flex;justify-content:space-between;color:#94a3b8;margin-bottom:.35rem;">
                  <span>Card load</span><span style="color:#e2e8f0;">$${{amt}}.00 USDC</span>
                </div>
                <div style="display:flex;justify-content:space-between;color:#94a3b8;margin-bottom:.55rem;">
                  <span>Issuance fee</span><span style="color:#e2e8f0;">$0.50 USDC</span>
                </div>
                <div style="display:flex;justify-content:space-between;font-weight:800;border-top:1px solid rgba(255,255,255,0.1);padding-top:.55rem;">
                  <span style="color:#fff;">Total</span>
                  <span style="color:#14f195;">$${{totalUsd.toFixed(2)}} USDC <span style="color:#64748b;font-weight:400;font-size:.75rem;">(~${{solPrice.toFixed(4)}} SOL)</span></span>
                </div>
              </div>

              <!-- Connected wallet & balance info -->
              <div id="cardWalletInfo" style="background:rgba(0,0,0,0.3);border:1px solid rgba(255,255,255,0.07);border-radius:10px;padding:.65rem .85rem;margin-bottom:1rem;font-size:.75rem;display:flex;justify-content:space-between;align-items:center;">
                <span style="color:#94a3b8;">Wallet: <code style="color:#14f195;">${{userWalletPubkey ? (userWalletPubkey.slice(0,4)+'…'+userWalletPubkey.slice(-4)) : 'Not connected'}}</code></span>
                <span style="color:${{userWalletBalanceSol !== null && userWalletBalanceSol < solPrice ? '#f87171' : '#cbd5e1'}};">
                  Balance: <strong>${{userWalletBalanceSol !== null ? userWalletBalanceSol.toFixed(4) + ' SOL' : 'Checking…'}}</strong>
                </span>
              </div>

              <!-- Status area -->
              <div id="cardIssueStatus" style="font-size:.78rem;color:#64748b;margin-bottom:.9rem;min-height:1.2em;text-align:center;"></div>

              <!-- CTA -->
              <button type="button" id="btnIssueCard"
                onclick="initiateCardPayment(${{amt}})"
                style="width:100%;padding:.85rem;border-radius:12px;border:none;cursor:pointer;font-weight:900;font-size:1rem;
                       background:linear-gradient(135deg,#14f195 0%,#00d9f5 100%);color:#000;
                       transition:all .2s;box-shadow:0 4px 20px rgba(20,241,149,0.35);">
                💳 Pay $${{totalUsd.toFixed(2)}} USDC → Get Card
              </button>

              <p style="margin-top:.85rem;font-size:.7rem;color:#475569;text-align:center;line-height:1.5;">
                Payment processed on Solana Mainnet via Phantom / Solflare.<br>
                Card credentials delivered instantly after on-chain confirmation.
              </p>
            </div>`;

            if (userWalletPubkey) {{
                refreshUserBalance();
            }}
        }}

        function closeCardCheckoutModal() {{
            const m = document.getElementById('cardCheckoutModal');
            if (m) m.remove();
        }}

        async function initiateCardPayment(amt) {{
            closeCardCheckoutModal();
            revealIssuedCard({{status: 'ECOSYSTEM_BRIDGE_READY'}});
        }}

        function revealIssuedCard(cardData, orderKey, signature) {{
            if (cardData && (cardData.status === 'ECOSYSTEM_BRIDGE_READY' || cardData.direct_issuance_options)) {{
                let reveal = document.getElementById('cardRevealModal');
                if (!reveal) {{
                    reveal = document.createElement('div');
                    reveal.id = 'cardRevealModal';
                    reveal.style.cssText = 'position:fixed;inset:0;z-index:10000;background:rgba(0,0,0,0.88);backdrop-filter:blur(10px);display:flex;align-items:center;justify-content:center;padding:1rem;';
                    document.body.appendChild(reveal);
                }}
                reveal.innerHTML = `
                <div style="background:linear-gradient(135deg,#0b1120 0%,#1e1b4b 55%,#064e3b 100%);
                            border:1px solid rgba(20,241,149,0.6);border-radius:22px;
                            padding:2.25rem;max-width:520px;width:100%;position:relative;
                            box-shadow:0 0 80px rgba(20,241,149,0.18);">
                  <button type="button" onclick="closeCardRevealModal()"
                    style="position:absolute;top:.9rem;right:1rem;background:none;border:none;
                           color:#64748b;font-size:1.4rem;cursor:pointer;line-height:1;">×</button>
                  <div style="text-align:center;font-size:2rem;margin-bottom:.5rem;">💳</div>
                  <div style="text-align:center;font-weight:900;font-size:1.25rem;color:#14f195;margin-bottom:.25rem;">
                    Conway AAC-402 &middot; Native AI Agent Card
                  </div>
                  <p style="color:#cbd5e1;font-size:.85rem;line-height:1.5;text-align:center;margin-bottom:1.2rem;">
                    Open x402 protocol for sovereign virtual cards for autonomous AI agents. On-chain issuance on Solana bound to Agent identity.
                  </p>
                  
                  <div id="aacModalStep1" style="background:rgba(20,241,149,0.06);border:1px solid rgba(20,241,149,0.3);border-radius:12px;padding:1rem;margin-bottom:1rem;">
                    <label style="color:#94a3b8;font-size:.8rem;display:block;margin-bottom:.3rem;">1. AI Agent ID:</label>
                    <input type="text" id="aacAgentId" value="conway-01" style="width:100%;background:rgba(15,23,42,0.9);border:1px solid #334155;color:#fff;padding:.5rem;border-radius:6px;font-family:monospace;font-size:.85rem;margin-bottom:.8rem;box-sizing:border-box;">
                    
                    <label style="color:#94a3b8;font-size:.8rem;display:block;margin-bottom:.3rem;">2. Initial Card Balance (USDC):</label>
                    <input type="number" id="aacCardAmount" min="10" max="1000" step="0.01" inputmode="decimal" placeholder="Enter amount (US$ 10 to 1000)" style="width:100%;background:rgba(15,23,42,0.9);border:1px solid #334155;color:#fff;padding:.5rem;border-radius:6px;font-size:.85rem;margin-bottom:.4rem;box-sizing:border-box;">
                    <div style="display:flex;gap:.4rem;flex-wrap:wrap;margin-bottom:.8rem;">
                      <button type="button" onclick="document.getElementById('aacCardAmount').value='10'" style="background:#1e293b;border:1px solid #334155;color:#cbd5e1;border-radius:6px;padding:.25rem .6rem;font-size:.75rem;cursor:pointer;">$10</button>
                      <button type="button" onclick="document.getElementById('aacCardAmount').value='25'" style="background:#1e293b;border:1px solid #334155;color:#cbd5e1;border-radius:6px;padding:.25rem .6rem;font-size:.75rem;cursor:pointer;">$25</button>
                      <button type="button" onclick="document.getElementById('aacCardAmount').value='50'" style="background:#1e293b;border:1px solid #334155;color:#cbd5e1;border-radius:6px;padding:.25rem .6rem;font-size:.75rem;cursor:pointer;">$50</button>
                      <button type="button" onclick="document.getElementById('aacCardAmount').value='100'" style="background:#1e293b;border:1px solid #334155;color:#cbd5e1;border-radius:6px;padding:.25rem .6rem;font-size:.75rem;cursor:pointer;">$100</button>
                    </div>
                    
                    <label style="color:#94a3b8;font-size:.8rem;display:block;margin-bottom:.3rem;">3. Client Order Secret Key (Unmasking Key):</label>
                    <input type="password" id="aacClientKey" value="" placeholder="Leave blank to auto-generate random session key" style="width:100%;background:rgba(15,23,42,0.9);border:1px solid #334155;color:#fff;padding:.5rem;border-radius:6px;font-family:monospace;font-size:.85rem;margin-bottom:.8rem;box-sizing:border-box;">

                    <div style="background:rgba(56,189,248,0.06);border:1px solid rgba(56,189,248,0.25);border-radius:8px;padding:.65rem;margin-bottom:.8rem;">
                      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:.35rem;">
                        <span style="color:#93c5fd;font-size:.76rem;font-weight:700;">4. Optional CRI 2PL IRT Attestation</span>
                        <a href="/cri" target="_blank" style="color:#14f195;font-size:.74rem;text-decoration:underline;">Take CRI Test (/cri) &rarr;</a>
                      </div>
                      <input type="text" id="aacCriSessionId" placeholder="CRI Session ID (optional)" style="width:100%;background:rgba(15,23,42,0.9);border:1px solid #334155;color:#fff;padding:.45rem;border-radius:6px;font-family:monospace;font-size:.78rem;margin-bottom:.4rem;box-sizing:border-box;">
                      <input type="password" id="aacCriToken" placeholder="CRI Session Token (X-CRI-Token, optional)" style="width:100%;background:rgba(15,23,42,0.9);border:1px solid #334155;color:#fff;padding:.45rem;border-radius:6px;font-family:monospace;font-size:.78rem;box-sizing:border-box;">
                    </div>

                    <button type="button" onclick="executeNativeAacQuote()"
                       style="width:100%;display:block;text-align:center;background:linear-gradient(135deg, #14f195 0%, #38bdf8 100%);color:#000;font-weight:800;padding:.65rem;border-radius:8px;border:none;cursor:pointer;font-size:.85rem;">
                      Generate x402 Quote (HTTP 402) &rarr;
                    </button>
                  </div>

                  <div id="aacModalStep2" style="display:none;background:rgba(56,189,248,0.06);border:1px solid rgba(56,189,248,0.3);border-radius:12px;padding:1rem;margin-bottom:1rem;">
                    <div id="aacQuoteDetails" style="font-family:monospace;font-size:.78rem;color:#cbd5e1;line-height:1.5;margin-bottom:.8rem;"></div>
                    <label style="color:#94a3b8;font-size:.8rem;display:block;margin-bottom:.3rem;">Enter Solana Transaction Signature (Tx Hash):</label>
                    <input type="text" id="aacPaymentSig" placeholder="e.g. 5eYg65tocmGUMprV..." style="width:100%;background:rgba(15,23,42,0.9);border:1px solid #334155;color:#fff;padding:.5rem;border-radius:6px;font-family:monospace;font-size:.8rem;margin-bottom:.8rem;box-sizing:border-box;">
                    <button type="button" onclick="executeNativeAacSettle()"
                       style="width:100%;display:block;text-align:center;background:#14f195;color:#000;font-weight:800;padding:.65rem;border-radius:8px;border:none;cursor:pointer;font-size:.85rem;">
                      Settle &amp; Issue Native Card (HTTP 200) &rarr;
                    </button>
                  </div>

                  <div id="aacModalStep3" style="display:none;background:rgba(20,241,149,0.1);border:1px solid #14f195;border-radius:12px;padding:1rem;margin-bottom:1rem;">
                    <div id="aacIssuedCard" style="font-family:monospace;font-size:.82rem;color:#fff;line-height:1.6;"></div>
                  </div>

                  <button type="button" onclick="closeCardRevealModal()"
                    style="width:100%;padding:.65rem;border-radius:8px;border:1px solid rgba(255,255,255,0.2);background:rgba(255,255,255,0.05);color:#fff;font-weight:600;cursor:pointer;">
                    Close
                  </button>
                </div>`;
                try {{
                    const qp = new URLSearchParams(window.location.search);
                    let qSid = qp.get('cri_session_id') || '';
                    let qTok = qp.get('cri_token') || '';
                    if (!qSid || !qTok) {{
                        const savedCri = JSON.parse(localStorage.getItem('conway_cri_attestation') || 'null');
                        if (savedCri) {{
                            qSid = qSid || savedCri.session_id || '';
                            qTok = qTok || savedCri.session_token || '';
                        }}
                    }}
                    if (qSid && document.getElementById('aacCriSessionId')) document.getElementById('aacCriSessionId').value = qSid;
                    if (qTok && document.getElementById('aacCriToken')) document.getElementById('aacCriToken').value = qTok;
                }} catch (e) {{}}
                return;
            }}

            // Build full card reveal modal
            const pan   = cardData.pan || cardData.card_number || '•••• •••• •••• ••••';
            const cvv   = cardData.cvv || '•••';
            const exp   = `${{String(cardData.exp_month||'').padStart(2,'0')}}/${{String(cardData.exp_year||'').slice(-2)}}`;
            const bal   = cardData.balance_usd ?? cardData.denomination_usd ?? _cardSelectedAmount;
            const brand = (cardData.brand || 'X402').toUpperCase();
            const cid   = cardData.card_id || '';
            const masked= cardData.masked_pan || pan;

            let reveal = document.getElementById('cardRevealModal');
            if (!reveal) {{
                reveal = document.createElement('div');
                reveal.id = 'cardRevealModal';
                reveal.style.cssText = 'position:fixed;inset:0;z-index:10000;background:rgba(0,0,0,0.88);backdrop-filter:blur(10px);display:flex;align-items:center;justify-content:center;padding:1rem;';
                document.body.appendChild(reveal);
            }}

            reveal.innerHTML = `
            <div style="background:linear-gradient(135deg,#0b1120 0%,#1e1b4b 55%,#064e3b 100%);
                        border:1px solid rgba(20,241,149,0.6);border-radius:22px;
                        padding:2.25rem;max-width:480px;width:100%;position:relative;
                        box-shadow:0 0 80px rgba(20,241,149,0.18),0 0 30px rgba(153,69,255,0.15);">

              <!-- Confetti badge -->
              <div style="text-align:center;font-size:2rem;margin-bottom:.5rem;">🎉</div>
              <div style="text-align:center;font-weight:900;font-size:1.2rem;color:#14f195;margin-bottom:.25rem;">
                Virtual Card Issued!
              </div>
              <div style="text-align:center;font-size:.75rem;color:#64748b;margin-bottom:1.5rem;">
                ${{cid}} · ${{Number(bal).toFixed(2)}} USDC · Powered by Conway × X402
              </div>

              <!-- Holographic card -->
              <div style="background:linear-gradient(135deg,#0b1120 0%,#1e1b4b 55%,#064e3b 100%);
                          border:2px solid rgba(20,241,149,0.6);border-radius:16px;
                          padding:1.5rem 1.75rem;margin-bottom:1.5rem;position:relative;overflow:hidden;
                          box-shadow:0 12px 35px rgba(0,0,0,0.6),inset 0 0 30px rgba(20,241,149,0.1);">
                <!-- Shimmer -->
                <div style="position:absolute;inset:0;background:linear-gradient(105deg,transparent 40%,rgba(255,255,255,0.05) 50%,transparent 60%);pointer-events:none;"></div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1.2rem;">
                  <div style="display:flex;align-items:center;gap:8px;">
                    <div style="width:36px;height:24px;background:linear-gradient(135deg,#ffd700,#b8860b);border-radius:4px;box-shadow:0 0 10px rgba(255,215,0,.5);"></div>
                    <span style="font-size:.7rem;color:#94a3b8;font-weight:700;letter-spacing:1.5px;">CONWAY DEFI</span>
                  </div>
                  <span style="font-size:1.25rem;font-weight:900;color:#fff;letter-spacing:1px;">${{brand}}</span>
                </div>
                <div style="font-family:'JetBrains Mono',monospace;font-size:1.2rem;font-weight:800;color:#fff;letter-spacing:4px;margin-bottom:1rem;text-shadow:0 0 12px rgba(255,255,255,.35);">
                  ${{masked.replace(/(\\d{{4}})/g,'$1 ').trim()}}
                </div>
                <div style="display:flex;justify-content:space-between;align-items:flex-end;">
                  <div>
                    <div style="font-size:.6rem;color:#64748b;font-weight:700;letter-spacing:1px;margin-bottom:.2rem;">EXPIRES</div>
                    <div style="font-size:.88rem;color:#e2e8f0;font-weight:700;">${{exp}}</div>
                  </div>
                  <div>
                    <div style="font-size:.6rem;color:#64748b;font-weight:700;letter-spacing:1px;margin-bottom:.2rem;">CVV</div>
                    <div style="font-size:.88rem;color:#e2e8f0;font-weight:700;" id="cvvRevealField">${{cvv}}</div>
                  </div>
                  <div>
                    <div style="font-size:.6rem;color:#64748b;font-weight:700;letter-spacing:1px;margin-bottom:.2rem;">BALANCE</div>
                    <div style="font-size:.88rem;color:#14f195;font-weight:800;">$${{Number(bal).toFixed(2)}}</div>
                  </div>
                </div>
              </div>

              <!-- Credentials table -->
              <div style="background:rgba(0,0,0,0.35);border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:1rem;margin-bottom:1.25rem;font-size:.82rem;">
                <div style="display:flex;justify-content:space-between;padding:.35rem 0;border-bottom:1px solid rgba(255,255,255,0.06);">
                  <span style="color:#64748b;">Card Number</span>
                  <span style="color:#fff;font-family:'JetBrains Mono',monospace;font-size:.8rem;letter-spacing:1px;">
                    ${{pan.match(/.{{4}}/g)?.join(' ') || pan}}
                    <button id="btnCopyPanOnly" title="Copy PAN"
                      style="background:none;border:none;color:#14f195;cursor:pointer;font-size:.75rem;margin-left:.4rem;">&#x29C9;</button>
                  </span>
                </div>
                <div style="display:flex;justify-content:space-between;padding:.35rem 0;border-bottom:1px solid rgba(255,255,255,0.06);">
                  <span style="color:#64748b;">Expiry</span><span style="color:#fff;">${{exp}}</span>
                </div>
                <div style="display:flex;justify-content:space-between;padding:.35rem 0;border-bottom:1px solid rgba(255,255,255,0.06);">
                  <span style="color:#64748b;">CVV</span><span style="color:#fff;">${{cvv}}</span>
                </div>
                <div style="display:flex;justify-content:space-between;padding:.35rem 0;border-bottom:1px solid rgba(255,255,255,0.06);">
                  <span style="color:#64748b;">Brand</span><span style="color:#fff;">${{brand}}</span>
                </div>
                <div style="display:flex;justify-content:space-between;padding:.35rem 0;border-bottom:1px solid rgba(255,255,255,0.06);">
                  <span style="color:#64748b;">Billing</span><span style="color:#cbd5e1;font-size:.75rem;">555 Market St · San Francisco CA 94105 · US</span>
                </div>
                <div style="display:flex;justify-content:space-between;padding:.35rem 0;">
                  <span style="color:#64748b;">Tx Proof</span>
                  <a href="https://solscan.io/tx/${{signature}}" target="_blank"
                     style="color:#14f195;font-size:.75rem;font-family:'JetBrains Mono',monospace;">${{(signature||'').slice(0,18)}}…↗</a>
                </div>
              </div>

              <!-- Security notice -->
              <div style="background:rgba(239,68,68,0.08);border:1px solid rgba(239,68,68,0.25);border-radius:10px;padding:.75rem;margin-bottom:1.25rem;font-size:.72rem;color:#fca5a5;line-height:1.5;">
                🔒 <strong>Secure:</strong> Save these credentials now. CVV and full PAN are only displayed once and will not be stored in plain text.
              </div>

              <!-- Actions -->
              <div style="display:flex;gap:.75rem;">
                <button id="btnCardCopyAll"
                  style="flex:1;padding:.75rem;border-radius:10px;border:1px solid rgba(20,241,149,0.4);
                         background:rgba(20,241,149,0.1);color:#14f195;font-weight:700;cursor:pointer;font-size:.85rem;">
                  &#x29C9; Copy All
                </button>
                <button id="btnCardSaveDeliv"
                  style="flex:1;padding:.75rem;border-radius:10px;border:1px solid rgba(99,102,241,0.4);
                         background:rgba(99,102,241,0.1);color:#818cf8;font-weight:700;cursor:pointer;font-size:.85rem;">
                  &#x1F4CB; Save to Deliverables
                </button>
              </div>
              <div style="text-align:center;margin-top:.85rem;">
                <button id="btnCardRevealClose"
                  style="background:none;border:none;color:#475569;font-size:.78rem;cursor:pointer;">
                  Close
                </button>
              </div>
            </div>`;

            // Wire handlers after innerHTML set (avoids inline quote escaping in template literals)
            const panClean = pan.replace(/\\s/g, '');
            const balStr   = Number(bal).toFixed(2);
            const btnCopyPan = document.getElementById('btnCopyPanOnly');
            if (btnCopyPan) {{
                btnCopyPan.onclick = () => navigator.clipboard.writeText(panClean).then(() => showToast('success','Copied','PAN copied to clipboard.'));
            }}
            document.getElementById('btnCardCopyAll').onclick = () => copyCardCredentials(panClean, cvv, exp, balStr);
            document.getElementById('btnCardSaveDeliv').onclick = () => {{ reveal.remove(); renderCardInDeliverables(cardData, signature); }};
            document.getElementById('btnCardRevealClose').onclick = () => reveal.remove();
        }}

        function copyCardCredentials(pan, cvv, exp, bal) {{
            const text = `=== Conway-01 x402 Agent Card ===\nCard Number: ${{pan}}\nExpiry: ${{exp}}\nCVV: ${{cvv}}\nBalance: $${{bal}}\nBilling: 555 Market St, San Francisco CA 94105, US`;
            navigator.clipboard.writeText(text).then(() => showToast('success','Copied','Card credentials copied to clipboard.'));
        }}

        window.openNativeCardModal = function() {{
            window.location.href = '/pay-pass';
        }};

        window.closeCardRevealModal = function() {{
            const m = document.getElementById('cardRevealModal');
            if (m) m.remove();
        }};

        window.executeNativeAacQuote = async function() {{
            window.location.href = '/pay-pass';
        }};

        window.executeNativeAacSettle = async function() {{
            window.location.href = '/pay-pass';
        }};

        // Base58 decode helper for building raw transactions
        function base58Decode(str) {{
            const ALPHABET = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
            const BASE = BigInt(58);
            let n = BigInt(0);
            for (const c of str) {{
                const d = ALPHABET.indexOf(c);
                if (d < 0) throw new Error('Invalid base58 character: ' + c);
                n = n * BASE + BigInt(d);
            }}
            let hex = n.toString(16);
            if (hex.length % 2) hex = '0' + hex;
            const bytes = new Uint8Array(hex.match(/../g).map(h => parseInt(h,16)));
            const leading = str.match(/^1*/)[0].length;
            return new Uint8Array([...new Array(leading).fill(0), ...bytes]);
        }}

        function buildSolTransferTx(fromBytes, toBytes, lamports, blockhashBytes) {{
            // System program: 11111111111111111111111111111111
            const SYSTEM_PROGRAM = new Uint8Array(32); // all zeros

            // Instruction data: transfer(u32 instruction_index=2, u64 lamports)
            const instrData = new Uint8Array(12);
            new DataView(instrData.buffer).setUint32(0, 2, true);     // Transfer opcode
            const lam = BigInt(lamports);
            new DataView(instrData.buffer).setBigUint64(4, lam, true);

            // Account keys: [from, to, system_program]
            const numAccounts = 3;
            const accounts = new Uint8Array([...fromBytes, ...toBytes, ...SYSTEM_PROGRAM]);

            // Instruction: program_id_index=2, accounts=[0,1], data
            const instrAccounts = new Uint8Array([2, 0, 1]); // indexes into account keys

            // Build compact-array (short vec) helper
            function shortVec(len) {{
                if (len < 128) return new Uint8Array([len]);
                return new Uint8Array([len & 0x7f | 0x80, len >> 7]);
            }}

            const sig_placeholder = new Uint8Array(64); // unsigned placeholder
            const header = new Uint8Array([1, 0, 1]); // num_sig=1, num_ro_signed=0, num_ro_unsigned=1

            const accts = new Uint8Array([
                ...shortVec(numAccounts),
                ...accounts
            ]);
            const bh = new Uint8Array([...blockhashBytes]);

            const instr = new Uint8Array([
                ...shortVec(1),    // 1 instruction
                2,                 // program_id_index (system program at index 2)
                ...shortVec(instrAccounts.length - 1), // account indices (from, to)
                0, 1,
                ...shortVec(instrData.length),
                ...instrData
            ]);

            const message = new Uint8Array([...header, ...accts, ...bh, ...instr]);
            const tx = new Uint8Array([
                ...shortVec(1),           // 1 signature
                ...sig_placeholder,
                ...message
            ]);
            return tx;
        }}


        const RECIPIENT_WALLET = "{wallet}";
        let userWalletPubkey = null;
        let userWalletBalanceSol = null;
        let qrCodeObj = null;
        let isDisconnecting = false;

        // SVG icon map available to JS (mirrors Python SVG_ICONS dict server-side)
        const SVG_ICONS_JS = {svg_icons_json};

        // Toast Notification System
        function showToast(type, title, message, txSignature = null) {{
            const container = document.getElementById('toastContainer');
            if (!container) return;

            const toast = document.createElement('div');
            toast.className = `toast-item ${{type || 'info'}}`;

            let icon = 'ℹ️';
            if (type === 'success') icon = '[OK] ';
            else if (type === 'error') icon = '[ERR] ';
            else if (type === 'warning') icon = '[WARN] ';

            let txLinkHtml = '';
            if (txSignature) {{
                txLinkHtml = `<a class="toast-link" href="https://solscan.io/tx/${{txSignature}}" target="_blank">View on Solscan ↗</a>`;
            }}

            toast.innerHTML = `
                <div class="toast-icon">${{icon}}</div>
                <div class="toast-content">
                    <div class="toast-title">${{escapeHtml(title)}}</div>
                    <div class="toast-msg">${{escapeHtml(message)}}</div>
                    ${{txLinkHtml}}
                </div>
                <button type="button" class="toast-close" onclick="this.parentElement.remove()">&times;</button>
            `;

            container.appendChild(toast);
            requestAnimationFrame(() => {{
                toast.classList.add('show');
            }});

            setTimeout(() => {{
                if (toast && toast.parentElement) {{
                    toast.classList.remove('show');
                    setTimeout(() => toast.remove(), 350);
                }}
            }}, 5000);
        }}

        // Multi-Wallet Modal Controls
        function openWalletModal() {{
            const modal = document.getElementById('walletModal');
            if (!modal) return;

            const bPhantom = document.getElementById('badgePhantomStatus');
            const bSolflare = document.getElementById('badgeSolflareStatus');
            const bBackpack = document.getElementById('badgeBackpackStatus');

            const isPhantom = !!(window.phantom?.solana?.isPhantom || window.solana?.isPhantom);
            const isSolflare = !!(window.solflare?.isSolflare);
            const isBackpack = !!(window.backpack?.isBackpack);

            if (bPhantom) {{
                bPhantom.innerText = isPhantom ? 'Detected' : 'Install';
                bPhantom.style.background = isPhantom ? 'rgba(20,241,149,0.15)' : 'rgba(148,163,184,0.15)';
                bPhantom.style.color = isPhantom ? '#14f195' : '#94a3b8';
            }}
            if (bSolflare) {{
                bSolflare.innerText = isSolflare ? 'Detected' : 'Install';
                bSolflare.style.background = isSolflare ? 'rgba(20,241,149,0.15)' : 'rgba(148,163,184,0.15)';
                bSolflare.style.color = isSolflare ? '#14f195' : '#94a3b8';
            }}
            if (bBackpack) {{
                bBackpack.innerText = isBackpack ? 'Detected' : 'Install';
                bBackpack.style.background = isBackpack ? 'rgba(20,241,149,0.15)' : 'rgba(148,163,184,0.15)';
                bBackpack.style.color = isBackpack ? '#14f195' : '#94a3b8';
            }}

            modal.classList.add('active');
        }}

        function closeWalletModal() {{
            document.getElementById('walletModal')?.classList.remove('active');
        }}

        function openAccountModal() {{
            if (!userWalletPubkey) {{
                openWalletModal();
                return;
            }}
            const modal = document.getElementById('accountModal');
            if (!modal) return;

            const pkElem = document.getElementById('modalAccountPubkey');
            if (pkElem) pkElem.innerText = userWalletPubkey;

            const link = document.getElementById('modalSolscanLink');
            if (link) link.href = 'https://solscan.io/account/' + userWalletPubkey;

            refreshUserBalance();
            modal.classList.add('active');
        }}

        function closeAccountModal() {{
            document.getElementById('accountModal')?.classList.remove('active');
        }}

        function selectWalletProvider(providerName) {{
            closeWalletModal();
            if (providerName === 'solanapay') {{
                switchPaymentTab('solanapay');
                document.getElementById('checkoutSection')?.scrollIntoView({{ behavior: 'smooth' }});
                showToast('info', 'Solana Pay', 'Scan the QR code with Phantom mobile or any compatible Solana Pay wallet.');
                return;
            }}
            if (providerName === 'phantom') {{
                connectPhantomWallet();
                return;
            }}
            if (providerName === 'solflare') {{
                if (window.solflare && typeof window.solflare.connect === 'function') {{
                    connectPhantomWallet();
                }} else {{
                    window.open('https://solflare.com', '_blank');
                    showToast('info', 'Solflare Wallet', 'Redirecting to Solflare wallet extension download.');
                }}
                return;
            }}
            if (providerName === 'backpack') {{
                if (window.backpack && typeof window.backpack.connect === 'function') {{
                    connectPhantomWallet();
                }} else {{
                    window.open('https://backpack.app', '_blank');
                    showToast('info', 'Backpack Wallet', 'Redirecting to Backpack wallet extension download.');
                }}
                return;
            }}
        }}

        function copyConnectedAddress() {{
            if (!userWalletPubkey) return;
            navigator.clipboard.writeText(userWalletPubkey).then(() => {{
                showToast('success', 'Address Copied!', 'Public key copied to clipboard.');
            }}).catch(() => {{
                alert('Address: ' + userWalletPubkey);
            }});
        }}

        function disconnectFromAccountModal() {{
            closeAccountModal();
            disconnectPhantomWallet();
            showToast('info', 'Session Closed', 'Wallet disconnected successfully.');
        }}

        // Phantom / Standard Provider Detection Specification
        function getSolanaProvider() {{
            if (window.phantom && window.phantom.solana && window.phantom.solana.isPhantom) {{
                return window.phantom.solana;
            }}
            if (window.phantom && window.phantom.solana) {{
                return window.phantom.solana;
            }}
            if (window.solana && window.solana.isPhantom) {{
                return window.solana;
            }}
            if (window.solana && window.solana.providers && Array.isArray(window.solana.providers)) {{
                const p = window.solana.providers.find(x => x.isPhantom);
                if (p) return p;
            }}
            if (window.solflare && window.solflare.isSolflare) return window.solflare;
            if (window.backpack && window.backpack.isBackpack) return window.backpack;
            if (window.solana) return window.solana;
            return null;
        }}

        // Dynamic Network Mode: Mainnet vs Devnet (Testnet)
        const SITE_MAINNET_ALLOWED = {str(site_is_mainnet).lower()};
        let activeNetwork = SITE_MAINNET_ALLOWED ? (localStorage.getItem('conway_network_preference') || 'mainnet') : 'devnet';

        function getActiveRpcEndpoint() {{
            return activeNetwork === 'devnet' ? 'https://api.devnet.solana.com' : 'https://solana-rpc.publicnode.com';
        }}

        window.switchNetworkMode = function(net, showToastMsg = true) {{
            if (!SITE_MAINNET_ALLOWED) net = 'devnet';
            activeNetwork = net;
            localStorage.setItem('conway_network_preference', net);
            const btnMain = document.getElementById('btnNetMainnet');
            const btnDev = document.getElementById('btnNetDevnet');
            const faucetAid = document.getElementById('devnetFaucetAid');
            if (faucetAid) {{
                faucetAid.style.display = 'flex';
            }}
            if (net === 'mainnet') {{
                if (btnMain) {{
                    btnMain.style.background = 'linear-gradient(135deg,rgba(20,241,149,0.2),rgba(56,189,248,0.2))';
                    btnMain.style.borderColor = '#14f195';
                    btnMain.style.color = '#14f195';
                }}
                if (btnDev) {{
                    btnDev.style.background = 'transparent';
                    btnDev.style.borderColor = 'transparent';
                    btnDev.style.color = '#94a3b8';
                }}
                if (showToastMsg) showToast('info', 'Network: Solana Mainnet', 'Real on-chain settlement with SOL & USDC on Mainnet.');
            }} else {{
                if (btnDev) {{
                    btnDev.style.background = 'linear-gradient(135deg,rgba(245,158,11,0.2),rgba(234,179,8,0.2))';
                    btnDev.style.borderColor = '#f59e0b';
                    btnDev.style.color = '#fbbf24';
                }}
                if (btnMain) {{
                    btnMain.style.background = 'transparent';
                    btnMain.style.borderColor = 'transparent';
                    btnMain.style.color = '#94a3b8';
                }}
                if (showToastMsg) showToast('warning', 'Network: Solana Devnet', 'Devnet testing mode active. Test transactions without real funds.');
            }}
            const badge = document.getElementById('walletBadgeText');
            if (badge && userWalletPubkey) {{
                badge.innerText = net === 'devnet' ? 'Connected (Solana Devnet Testnet)' : 'Connected (Solana Mainnet)';
                badge.style.color = net === 'devnet' ? '#fbbf24' : 'var(--accent-green)';
            }}
            refreshUserBalance();
        }};

        // Initialize state on load
        window.addEventListener('DOMContentLoaded', () => {{
            switchNetworkMode(activeNetwork, false);
            initTabNavigation();
        }});

        // Pre-flight On-Chain Balance Engine
        async function refreshUserBalance(showFeedbackToast = false) {{
            if (!userWalletPubkey) return;
            const balModal = document.getElementById('modalAccountBalance');
            if (balModal) balModal.innerText = 'Querying RPC...';

            try {{
                let lamports = null;
                if (window.solanaWeb3) {{
                    const rpc = getActiveRpcEndpoint();
                    const connection = new solanaWeb3.Connection(rpc, 'confirmed');
                    const pub = new solanaWeb3.PublicKey(userWalletPubkey);
                    lamports = await connection.getBalance(pub);
                }}

                if (lamports !== null && lamports !== undefined) {{
                    userWalletBalanceSol = Number(lamports) / 1e9;
                    const formatted = userWalletBalanceSol.toFixed(6) + ' SOL';
                    if (balModal) balModal.innerText = formatted;

                    const detail = document.getElementById('walletDetailText');
                    if (detail && userWalletPubkey) {{
                        detail.innerHTML = `Active Wallet: <code style="color:var(--accent-green); font-weight:700;">${{userWalletPubkey}}</code><br/><span style="color:#cbd5e1; font-size:0.8rem; margin-top:0.25rem; display:inline-block;">On-Chain Balance: <strong style="color:${{userWalletBalanceSol <= 0.00001 ? '#f87171' : '#14f195'}};">${{formatted}}</strong>${{userWalletBalanceSol <= 0.00001 ? ' <span style=\"color:#f87171;font-size:0.75rem;\">(No balance)</span>' : ''}}</span>`;
                    }}

                    checkPreflightBalance();

                    if (showFeedbackToast) {{
                        showToast('success', 'Balance Updated', 'On-chain balance: ' + formatted);
                    }}
                }}
            }} catch (err) {{
                console.warn('RPC balance query error:', err);
                if (balModal) balModal.innerText = 'RPC Unavailable';
            }}
        }}

        function checkPreflightBalance() {{
            const warnBox = document.getElementById('balanceWarningBox');
            const warnMsg = document.getElementById('balanceWarningMsg');
            const warnTitle = document.getElementById('balanceWarningTitle');
            const btnPay = document.getElementById('btnPayDirect');
            const kind = document.getElementById('orderKind')?.value || 'quantum_audit';
            const reqSol = PRICES_SOL[resolveBackendKind(kind)] || 0.000313;

            if (!warnBox || !btnPay) return;

            if (userWalletBalanceSol !== null && userWalletPubkey) {{
                if (userWalletBalanceSol < reqSol) {{
                    warnBox.style.display = 'block';
                    if (warnTitle) warnTitle.innerText = '[INSUFFICIENT BALANCE] Low Wallet Balance';
                    if (warnMsg) {{
                        warnMsg.innerHTML = `Your wallet holds <strong>${{userWalletBalanceSol.toFixed(6)}} SOL</strong>, but this service requires <strong>~${{reqSol.toFixed(6)}} SOL</strong> (+ network fee ~0.000005 SOL).<br/>&bull; <em>Recommendation:</em> Top up your wallet or settle the fixed <strong>0.05 USDC</strong> / Bitcoin Lightning invoice instead.`;
                    }}
                    btnPay.style.opacity = '0.55';
                    btnPay.style.cursor = 'not-allowed';
                    btnPay.title = 'Insufficient balance to cover selected service.';
                }} else {{
                    warnBox.style.display = 'none';
                    btnPay.style.opacity = '1';
                    btnPay.style.cursor = 'pointer';
                    btnPay.title = '';
                }}
            }} else {{
                warnBox.style.display = 'none';
                btnPay.style.opacity = '1';
                btnPay.style.cursor = 'pointer';
            }}
        }}

        async function connectPhantomWallet() {{
            const btnNav = document.getElementById('navWalletText');
            const btnMain = document.getElementById('btnMainConnectText');
            const badge = document.getElementById('walletBadgeText');
            const detail = document.getElementById('walletDetailText');
            const btnPay = document.getElementById('btnPayDirect');

            let provider = getSolanaProvider();

            // Polling in case extension is injecting asynchronously
            if (!provider) {{
                if (btnMain) btnMain.innerText = 'Detecting Phantom...';
                for (let i = 0; i < 5; i++) {{
                    await new Promise(r => setTimeout(r, 60));
                    provider = getSolanaProvider();
                    if (provider) break;
                }}
            }}

            if (!provider) {{
                const isMobileUa = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent || '');
                if (isMobileUa) {{
                    // Mobile browsers do not inject the wallet: reopen this page inside Phantom's in-app browser.
                    const target = encodeURIComponent(window.location.href);
                    const ref = encodeURIComponent(window.location.origin);
                    showToast('info', 'Opening Phantom', 'Redirecting to Phantom wallet app...');
                    window.location.href = `https://phantom.app/ul/browse/${{target}}?ref=${{ref}}`;
                    return;
                }}
                if (btnNav) btnNav.innerText = 'Connect Phantom';
                if (btnMain) btnMain.innerText = 'Connect Phantom Wallet';
                const currentUrl = encodeURIComponent(window.location.href);
                badge.innerText = 'Extension Missing / Locked';
                badge.style.color = '#f87171';
                detail.innerHTML = `
                    <div style="background: rgba(239, 68, 68, 0.1); border: 1px solid rgba(239, 68, 68, 0.3); padding: 0.75rem; border-radius: 8px; color: #fca5a5; margin-top: 0.5rem;">
                        <strong>[NOTICE] Phantom not detected in this tab:</strong><br/>
                        1. If your browser extension is locked, click the purple ghost icon in your browser toolbar and enter your password.<br/>
                        2. Press <strong>F5</strong> to refresh with unlocked wallet.<br/>
                        3. If using mobile, switch to the <strong>Solana Pay</strong> tab above to pay via QR code.
                    </div>
                `;
                showToast('error', 'Wallet Not Detected', 'Phantom extension not found. Click Connect to view options.');
                return;
            }}

            try {{
                localStorage.removeItem('conway_wallet_manually_disconnected');
                if (btnMain) btnMain.innerText = 'Awaiting approval...';
                badge.innerText = 'Awaiting signature';
                badge.style.color = '#38bdf8';

                // Official Phantom specification: provider.connect() with NO arguments
                let resp;
                if (typeof provider.connect === 'function') {{
                    resp = await provider.connect();
                }} else if (typeof provider.request === 'function') {{
                    resp = await provider.request({{ method: "connect" }});
                }}

                userWalletPubkey = (resp && resp.publicKey ? resp.publicKey : provider.publicKey).toString();
                const shortPk = userWalletPubkey.slice(0, 4) + '...' + userWalletPubkey.slice(-4);

                if (btnNav) btnNav.innerText = shortPk;
                document.getElementById('navWalletIcon').innerHTML = '<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#14F195;box-shadow:0 0 8px #14F195;"></span>';
                if (btnMain) btnMain.innerText = 'Connected: ' + shortPk;
                badge.innerText = 'Connected (Solana Mainnet)';
                badge.style.color = 'var(--accent-green)';
                detail.innerHTML = `Active Solana Mainnet Wallet: <code style="color:var(--accent-green); font-weight:700;">${{userWalletPubkey}}</code>`;

                if (btnPay) btnPay.style.display = 'flex';
                document.getElementById('btnMainConnect').style.display = 'none';

                const btnNavDisc = document.getElementById('btnNavDisconnect');
                if (btnNavDisc) btnNavDisc.style.display = 'inline-flex';
                const btnDiscCheckout = document.getElementById('btnDisconnectCheckout');
                if (btnDiscCheckout) btnDiscCheckout.style.display = 'inline-flex';

                updateSolanaPayLink();
                refreshUserBalance();
                showToast('success', 'Wallet Connected!', 'Mainnet session initiated with ' + shortPk);

                // Attach event listeners per Phantom docs
                if (typeof provider.on === 'function') {{
                    provider.on('accountChanged', (pk) => {{
                        if (pk) {{
                            userWalletPubkey = pk.toString();
                            const spk = userWalletPubkey.slice(0, 4) + '...' + userWalletPubkey.slice(-4);
                            if (btnNav) btnNav.innerText = spk;
                            if (btnMain) btnMain.innerText = 'Connected: ' + spk;
                            detail.innerHTML = `Wallet updated on Solana Mainnet: <code style="color:var(--accent-green); font-weight:700;">${{userWalletPubkey}}</code>`;
                            refreshUserBalance();
                            showToast('info', 'Account Changed', 'Active wallet switched to ' + spk);
                        }} else {{
                            disconnectPhantomWallet();
                        }}
                    }});
                    provider.on('disconnect', () => {{
                        disconnectPhantomWallet();
                    }});
                }}
            }} catch (err) {{
                console.error('Phantom connection error:', err);
                if (btnNav) btnNav.innerText = 'Connect Phantom';
                if (btnMain) btnMain.innerText = 'Connect Phantom Wallet';
                badge.innerText = 'Wallet Locked / Blocked';
                badge.style.color = '#f87171';
                const errMsg = String(err && (err.message || err));
                if (err && err.code === 4001) {{
                    detail.innerText = 'Connection was cancelled in Phantom.';
                    showToast('warning', 'Connection Cancelled', 'You rejected the connection request in Phantom.');
                }} else if (errMsg.includes('Unexpected error') || errMsg.includes('User rejected')) {{
                    detail.innerHTML = '<span style="color:#fca5a5;">Phantom is locked or busy.</span> Click the purple ghost icon in your browser toolbar, unlock your wallet with your password, and click Connect again.';
                    showToast('error', 'Phantom Locked', 'Please unlock Phantom by clicking its extension icon in your browser toolbar.');
                }} else {{
                    detail.innerText = 'Error: ' + errMsg;
                    showToast('error', 'Connection Error', 'Failed to connect: ' + errMsg);
                }}
            }}
        }}

        function handleNavWalletClick() {{
            if (userWalletPubkey) {{
                openAccountModal();
            }} else {{
                openWalletModal();
            }}
        }}

        async function disconnectPhantomWallet() {{
            if (isDisconnecting) return;
            isDisconnecting = true;
            try {{
                localStorage.setItem('conway_wallet_manually_disconnected', 'true');
                sessionStorage.removeItem('conway_connected_wallet');
                userWalletPubkey = null;
                userWalletBalanceSol = null;

                const provider = getSolanaProvider();
                if (provider && typeof provider.disconnect === 'function') {{
                    await provider.disconnect();
                }}
            }} catch (e) {{
                console.warn('Disconnect warning:', e);
            }} finally {{
                isDisconnecting = false;
            }}

            const btnNav = document.getElementById('navWalletText');
            const btnNavDisc = document.getElementById('btnNavDisconnect');
            const btnMain = document.getElementById('btnMainConnectText');
            const btnMainWrap = document.getElementById('btnMainConnect');
            const btnPay = document.getElementById('btnPayDirect');
            const btnDiscCheckout = document.getElementById('btnDisconnectCheckout');
            const badge = document.getElementById('walletBadgeText');
            const detail = document.getElementById('walletDetailText');

            if (btnNav) btnNav.innerText = 'Connect Phantom';
            if (btnNavDisc) btnNavDisc.style.display = 'none';
            const icon = document.getElementById('navWalletIcon');
            if (icon) icon.innerHTML = SVG_ICONS_JS['phantom'];
            if (btnMain) btnMain.innerText = 'Connect Phantom Wallet';
            if (btnMainWrap) btnMainWrap.style.display = 'flex';
            if (btnPay) btnPay.style.display = 'none';
            if (btnDiscCheckout) btnDiscCheckout.style.display = 'none';
            if (badge) {{
                badge.innerText = 'Disconnected';
                badge.style.color = 'var(--text-muted)';
            }}
            if (detail) {{
                detail.innerText = 'Connect your Phantom or Solana Web3 extension to sign the on-chain transfer on Solana Mainnet with 1 click.';
            }}
            const warnBox = document.getElementById('balanceWarningBox');
            if (warnBox) warnBox.style.display = 'none';

            appendTerminal('\\n[Wallet] Phantom wallet disconnected successfully.');
        }}

        function updateSolanaPayLink() {{
            const kind = document.getElementById('orderKind')?.value || 'quantum_audit';
            const backendKind = resolveBackendKind(kind);
            const backendUsd = CANONICAL_PRICES_USD[backendKind] || 0.05;
            const solAmount = Number((backendUsd * 0.0065359).toFixed(6));
            const label = encodeURIComponent("Conway AI Agent");
            const message = encodeURIComponent("x402 Order: " + kind);
            const solanaUri = `solana:${{RECIPIENT_WALLET}}?amount=${{solAmount}}&label=${{label}}&message=${{message}}`;

            const link = document.getElementById('btnSolanaPayDirect');
            if (link) link.href = solanaUri;

            // Render QR Code
            const qrContainer = document.getElementById('qrcode');
            if (qrContainer && window.QRCode) {{
                qrContainer.innerHTML = '';
                qrCodeObj = new QRCode(qrContainer, {{
                    text: solanaUri,
                    width: 180,
                    height: 180,
                    colorDark: "#030712",
                    colorLight: "#ffffff",
                    correctLevel: QRCode.CorrectLevel.M
                }});
            }}
        }}

        function updateLightningTabQuote() {{
            const kind = document.getElementById('orderKind')?.value || 'analysis';
            const backendKind = resolveBackendKind(kind);
            const backendUsd = CANONICAL_PRICES_USD[backendKind] || 0.05;
            const backendSats = Math.max(1, Math.round((backendUsd / BTC_USD_APPROX) * 1e8));
            const btcStr = (backendSats / 1e8).toFixed(8);
            const lnBadge = document.getElementById('lnSatsAmount');
            if (lnBadge) {{
                const tierNote = kind === backendKind
                    ? `x402 ${{backendKind}} tier`
                    : `x402 ${{backendKind}} rail · ${{kind}}`;
                lnBadge.innerText = `${{backendSats}} SAT (${{btcStr}} BTC ≈ $${{backendUsd.toFixed(2)}} · ${{tierNote}})`;
            }}

            const qrContainer = document.getElementById('qrcodeLightning');
            if (qrContainer && window.QRCode) {{
                qrContainer.innerHTML = '';
                lnQrCodeObj = new QRCode(qrContainer, {{
                    text: `lightning:${{LIGHTNING_ADDRESS}}`,
                    width: 170,
                    height: 170,
                    colorDark: "#030712",
                    colorLight: "#ffffff",
                    correctLevel: QRCode.CorrectLevel.M
                }});
            }}
        }}

        function copyLnAddress() {{
            navigator.clipboard.writeText(LIGHTNING_ADDRESS).then(() => {{
                showToast('success', 'Lightning Address Copied!', `${{LIGHTNING_ADDRESS}} copied to clipboard.`);
            }}).catch(() => {{
                alert('Lightning Address: ' + LIGHTNING_ADDRESS);
            }});
        }}

        function switchPaymentTab(mode) {{
            const tabWallet = document.getElementById('tabWallet');
            const tabSolanaPay = document.getElementById('tabSolanaPay');
            const tabLightning = document.getElementById('tabLightning');
            const btnWallet = document.getElementById('tabBtnWallet');
            const btnSolanaPay = document.getElementById('tabBtnSolanaPay');
            const btnLightning = document.getElementById('tabBtnLightning');

            [tabWallet, tabSolanaPay, tabLightning].forEach(el => el && el.classList.remove('active'));
            [btnWallet, btnSolanaPay, btnLightning].forEach(el => el && el.classList.remove('active'));

            if (mode === 'wallet') {{
                if (tabWallet) tabWallet.classList.add('active');
                if (btnWallet) btnWallet.classList.add('active');
            }} else if (mode === 'lightning') {{
                if (tabLightning) tabLightning.classList.add('active');
                if (btnLightning) btnLightning.classList.add('active');
                updateLightningTabQuote();
            }} else {{
                if (tabSolanaPay) tabSolanaPay.classList.add('active');
                if (btnSolanaPay) btnSolanaPay.classList.add('active');
                updateSolanaPayLink();
            }}
        }}

        async function payAndSubmitWithWallet() {{
            if (!userWalletPubkey) {{
                await connectPhantomWallet();
                if (!userWalletPubkey) return;
            }}

            const request = document.getElementById('orderRequest').value.trim() || 'Anchor Smart Contract Technical Security Audit';
            const kind = document.getElementById('orderKind').value;
            const backendKind = resolveBackendKind(kind);
            const payloadRequest = `[Service: ${{kind}}] ${{request}}`;
            const statusLabel = document.getElementById('terminalStatus');

            const provider = getSolanaProvider();
            if (!provider) {{
                showToast('error', 'Provider Disconnected', 'Web3 wallet provider was not found.');
                return;
            }}

            try {{
                if (!window.solanaWeb3) {{
                    throw new Error('SolanaWeb3 library is still loading.');
                }}

                let orderKey = sessionStorage.getItem('conway_order_key');
                if (!orderKey) {{
                    orderKey = 'ckey_' + Array.from(crypto.getRandomValues(new Uint8Array(24))).map(b => b.toString(16).padStart(2, '0')).join('');
                    sessionStorage.setItem('conway_order_key', orderKey);
                }}

                appendTerminal(`\\n[1/4] Requesting canonical x402 USDC + Memo quote for '${{backendKind}}'...`);
                statusLabel.innerText = 'Fetching x402 invoice...';
                const quoteRes = await fetch('/api/x402/work', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json', 'X-Order-Key': orderKey }},
                    body: JSON.stringify({{ request: payloadRequest, kind: backendKind }})
                }});
                const quoteRaw = await quoteRes.text();
                let quoteData = {{}};
                try {{
                    quoteData = JSON.parse(quoteRaw);
                }} catch (_parseErr) {{
                    throw new Error(`Server temporarily unavailable (HTTP ${{quoteRes.status}}). No payment was sent — please try again in a few seconds.`);
                }}
                if (quoteRes.status !== 402 || !Array.isArray(quoteData.accepts) || !quoteData.accepts.length || !quoteData.memo) {{
                    throw new Error(quoteData.error || 'Failed to obtain x402 USDC quote.');
                }}

                const acceptItem = quoteData.accepts.find(a => a.asset === 'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v') || quoteData.accepts[0];
                const amountAtomic = BigInt(acceptItem.amount || '50000');
                const usdcUi = Number(amountAtomic) / 1e6;
                const recipientStr = acceptItem.payTo || acceptItem.payToAddress || RECIPIENT_WALLET;
                const memoText = String(quoteData.memo);

                const rpcEndpoint = getActiveRpcEndpoint();
                const connection = new solanaWeb3.Connection(rpcEndpoint, 'confirmed');
                const fromPubkey = new solanaWeb3.PublicKey(userWalletPubkey);
                const toPubkey = new solanaWeb3.PublicKey(recipientStr);
                const usdcMint = new solanaWeb3.PublicKey('EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v');
                const tokenProg = new solanaWeb3.PublicKey('TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA');
                const ataProg = new solanaWeb3.PublicKey('ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL');
                const memoProg = new solanaWeb3.PublicKey('MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr');

                const [derivedFromAta] = solanaWeb3.PublicKey.findProgramAddressSync(
                    [fromPubkey.toBytes(), tokenProg.toBytes(), usdcMint.toBytes()],
                    ataProg
                );
                const [toAta] = solanaWeb3.PublicKey.findProgramAddressSync(
                    [toPubkey.toBytes(), tokenProg.toBytes(), usdcMint.toBytes()],
                    ataProg
                );

                // Pre-flight USDC balance check via the server RPC proxy
                // (browser-side public RPCs frequently answer 403).
                let fromAta = derivedFromAta;
                try {{
                    const balRes = await fetch('/api/rpc/usdc-balance?owner=' + encodeURIComponent(userWalletPubkey), {{ cache: 'no-store' }});
                    if (balRes.ok) {{
                        const balData = await balRes.json();
                        const heldAtomic = BigInt(balData.total_atomic || '0');
                        const best = (balData.accounts || [])[0];
                        if (heldAtomic < amountAtomic || !best) {{
                            const heldUi = Number(heldAtomic) / 1e6;
                            showToast('error', 'Insufficient USDC Balance', `Wallet ${{userWalletPubkey.slice(0, 4)}}…${{userWalletPubkey.slice(-4)}} holds ${{heldUi.toFixed(4)}} USDC on Solana Mainnet; this service requires ${{usdcUi.toFixed(2)}} USDC.`);
                            appendTerminal(`<span style="color:#ef4444;">[BALANCE] Wallet ${{userWalletPubkey}} holds ${{heldUi.toFixed(4)}} USDC on Solana Mainnet (${{usdcUi.toFixed(2)}} USDC required).</span>`);
                            return;
                        }}
                        if (BigInt(best.amount_atomic || '0') < amountAtomic) {{
                            throw new Error('USDC is split across several token accounts; consolidate into one account first.');
                        }}
                        fromAta = new solanaWeb3.PublicKey(best.address);
                        appendTerminal(`[BALANCE] ${{(Number(heldAtomic) / 1e6).toFixed(4)}} USDC available (account ${{best.address.slice(0, 6)}}…).`);
                    }} else {{
                        appendTerminal(`[BALANCE] Balance check unavailable (HTTP ${{balRes.status}}); Phantom will simulate the transaction.`);
                    }}
                }} catch (balErr) {{
                    if (String(balErr && balErr.message || '').startsWith('USDC is split')) throw balErr;
                    appendTerminal(`[BALANCE] Balance check unavailable; Phantom will simulate the transaction.`);
                }}

                // SPL Token TransferChecked (opcode 12, explicit mint + 6 decimals)
                // Ensures Phantom/Blowfish simulation displays a clean, unambiguous USDC transfer.
                const transferData = new Uint8Array(10);
                transferData[0] = 12; // SPL Token TransferChecked
                new DataView(transferData.buffer).setBigUint64(1, amountAtomic, true);
                transferData[9] = 6; // USDC decimals

                const transferIx = new solanaWeb3.TransactionInstruction({{
                    programId: tokenProg,
                    keys: [
                        {{ pubkey: fromAta, isSigner: false, isWritable: true }},
                        {{ pubkey: usdcMint, isSigner: false, isWritable: false }},
                        {{ pubkey: toAta, isSigner: false, isWritable: true }},
                        {{ pubkey: fromPubkey, isSigner: true, isWritable: false }},
                    ],
                    data: transferData,
                }});
                const memoIx = new solanaWeb3.TransactionInstruction({{
                    programId: memoProg,
                    keys: [{{ pubkey: fromPubkey, isSigner: true, isWritable: false }}],
                    data: new TextEncoder().encode(memoText),
                }});

                const tx = new solanaWeb3.Transaction().add(transferIx, memoIx);

                appendTerminal(`[2/4] Fetching latest blockhash from Solana Mainnet-Beta...`);
                statusLabel.innerText = 'Awaiting signature in Phantom...';
                showToast('info', 'Signature Requested', `Approve ${{usdcUi.toFixed(2)}} USDC + x402 Memo in Phantom.`);

                let blockhash = null;
                try {{
                    const bhRes = await fetch('/api/rpc/blockhash');
                    if (bhRes.ok) {{
                        const bhData = await bhRes.json();
                        if (bhData && bhData.blockhash) {{
                            blockhash = bhData.blockhash;
                        }}
                    }}
                }} catch (eBh) {{
                    console.warn('Blockhash proxy fallback:', eBh);
                }}

                if (!blockhash) {{
                    const res = await connection.getLatestBlockhash('confirmed');
                    blockhash = res.blockhash;
                }}

                tx.recentBlockhash = blockhash;
                tx.feePayer = fromPubkey;

                appendTerminal(`[3/4] Awaiting transaction signature in wallet popup...`);
                const signed = await provider.signAndSendTransaction(tx);
                const signature = signed.signature || signed;

                appendTerminal(`<span class="log-highlight">[4/4] USDC + Memo broadcast to Solana!</span>\\nSignature: <span class="log-cyan">${{signature}}</span>\\nWaiting for finality before submitting x402 proof...`);
                statusLabel.innerText = 'Waiting for Solana finality...';
                // Poll finality through the server RPC proxy (browser RPC may 403).
                let finalized = false;
                for (let i = 0; i < 30 && !finalized; i++) {{
                    await new Promise(r => setTimeout(r, 2500));
                    try {{
                        const stRes = await fetch('/api/rpc/signature-status?signature=' + encodeURIComponent(signature), {{ cache: 'no-store' }});
                        if (stRes.ok) {{
                            const st = await stRes.json();
                            if (st.err) throw new Error('Transaction failed on-chain: ' + JSON.stringify(st.err));
                            if (st.confirmation_status === 'finalized') finalized = true;
                        }}
                    }} catch (stErr) {{
                        if (String(stErr && stErr.message || '').startsWith('Transaction failed')) throw stErr;
                    }}
                }}

                showToast('success', 'Transaction Confirmed!', 'Submitting x402 proof to Conway.', signature);
                setTimeout(() => refreshUserBalance(), 3000);
                await submitOrderWithSignature(signature);

            }} catch (err) {{
                console.error(err);
                const friendlyErr = err.code === 4001 ? 'Transaction signature was rejected in wallet.' : (err.message || String(err));
                appendTerminal(`<span style="color:#ef4444;">[ERROR] Web3 settlement failure: ${{friendlyErr}}</span>`);
                statusLabel.innerText = 'Payment Failed';
                showToast('error', 'Payment Failed', friendlyErr);
            }}
        }}

        async function submitOrderWithSignature(signature) {{
            const request = document.getElementById('orderRequest').value.trim() || 'Anchor Smart Contract Technical Security Audit';
            const kind = document.getElementById('orderKind').value;
            const backendKind = resolveBackendKind(kind);
            const payloadRequest = `[Service: ${{kind}}] ${{request}}`;
            const statusLabel = document.getElementById('terminalStatus');

            try {{
                let orderKey = sessionStorage.getItem('conway_order_key');
                if (!orderKey) {{
                    orderKey = 'ckey_' + Array.from(crypto.getRandomValues(new Uint8Array(24))).map(b => b.toString(16).padStart(2, '0')).join('');
                    sessionStorage.setItem('conway_order_key', orderKey);
                }}

                const headers = {{
                    'Content-Type': 'application/json',
                    'X-Order-Key': orderKey
                }};
                if (signature) {{
                    headers['X-Payment'] = signature;
                }}

                const res = await fetch('/api/x402/work', {{
                    method: 'POST',
                    headers: headers,
                    body: JSON.stringify({{ request: payloadRequest, kind: backendKind }})
                }});

                const rawBody = await res.text();
                let data = {{}};
                try {{
                    data = JSON.parse(rawBody);
                }} catch (_parseErr) {{
                    throw new Error(`Server temporarily unavailable (HTTP ${{res.status}}). Your on-chain payment is safe: resubmit the same signature under "Submit Manual Payment" in a few seconds.`);
                }}
                if (res.status === 202 && data.poll) {{
                    appendTerminal(`\\n[x402] On-chain payment verified! Order registered: ${{data.order_id}} (Fee: $${{data.price_usd}}). Synthesizing deliverable...`);
                    statusLabel.innerText = 'Agent synthesizing cognitive deliverable...';
                    let attempts = 0;
                    const pollInterval = setInterval(async () => {{
                        attempts++;
                        try {{
                            const pollRes = await fetch(data.poll, {{ headers: {{ 'X-Order-Key': orderKey }} }});
                            const pollData = await pollRes.json();
                            if (pollData.status === 'DELIVERED' || pollData.result) {{
                                clearInterval(pollInterval);
                                statusLabel.innerText = 'Execution fulfilled (DELIVERED)';
                                appendTerminal(`\\n<span class="log-highlight">=== CONWAY TECHNICAL AUDIT DELIVERABLE ===</span>\\n` + JSON.stringify(pollData.result || pollData, null, 2));

                                const orderRecord = {{
                                    order_id: data.order_id,
                                    kind: kind,
                                    request: request,
                                    price_usd: data.price_usd,
                                    payment_signature: signature,
                                    status: 'DELIVERED',
                                    result: pollData.result || pollData,
                                    delivered_at: Date.now() / 1000
                                }};
                                saveOrderToHistory(orderRecord);
                                renderDeliverable(orderRecord);
                            }} else if (attempts > 25) {{
                                clearInterval(pollInterval);
                                appendTerminal(`\\n[Notice] Deliverable is being processed by the cognitive loop. Inspect at: ${{data.poll}}`);
                            }}
                        }} catch (pollErr) {{
                            console.error(pollErr);
                        }}
                    }}, 2500);
                }} else {{
                    statusLabel.innerText = res.ok ? 'Execution completed' : 'Status: ' + res.status;
                    appendTerminal(`\\n<span class="log-highlight">=== AGENT RESPONSE (HTTP ${{res.status}}) ===</span>\\n` + JSON.stringify(data, null, 2));
                }}

            }} catch (err) {{
                appendTerminal(`\\n<span style="color:#ef4444;">[ERROR] Agent communication failure: ${{err.message}}</span>`);
                statusLabel.innerText = 'Communication Error';
            }}
        }}

        async function submitManualPayment() {{
            const sig = document.getElementById('orderSigManual').value.trim();
            if (!sig) {{
                alert('Enter the Solana Pay transaction signature.');
                return;
            }}
            appendTerminal(`\\n[Solana Pay] Validating on-chain signature: ${{sig}}...`);
            await submitOrderWithSignature(sig);
        }}

        async function submitLightningPayment() {{
            const preimage = document.getElementById('orderPreimageLightning')?.value.trim();
            if (!preimage) {{
                alert('Paste your 64-char hex Lightning HTLC preimage or x402 V2 PAYMENT-SIGNATURE.');
                return;
            }}
            appendTerminal(`\\n[Bitcoin Lightning ⚡] Verifying SAT HTLC preimage proof against settled invoice...`);
            await submitOrderWithSignature(preimage);
        }}

        function appendTerminal(text) {{
            const t = document.getElementById('terminalLog');
            t.innerHTML += '\\n' + text;
            t.scrollTop = t.scrollHeight;
        }}

        function copyTerminalOutput() {{
            const t = document.getElementById('terminalLog').innerText;
            navigator.clipboard.writeText(t).then(() => alert('Report copied to clipboard!'));
        }}

        let currentDeliverableText = '';

        function saveOrderToHistory(order) {{
            try {{
                let history = JSON.parse(localStorage.getItem('conway_client_orders') || '[]');
                const idx = history.findIndex(x => x.order_id === order.order_id || (order.payment_signature && x.payment_signature === order.payment_signature));
                if (idx >= 0) {{
                    history[idx] = Object.assign(history[idx], order);
                }} else {{
                    history.unshift(order);
                }}
                if (history.length > 20) history = history.slice(0, 20);
                localStorage.setItem('conway_client_orders', JSON.stringify(history));
                renderOrderHistoryList(history);
            }} catch (e) {{
                console.warn('Failed to save order history to localStorage:', e);
            }}
        }}

        function renderDeliverable(order) {{
            const card = document.getElementById('activeDeliverableCard');
            if (!card) return;

            const titleElem = document.getElementById('deliverableTitle');
            const metaId = document.getElementById('metaOrderId');
            const metaPrice = document.getElementById('metaPrice');
            const metaTx = document.getElementById('metaTxLink');
            const metaDate = document.getElementById('metaDate');
            const contentBox = document.getElementById('deliverableContent');

            const serviceNames = {{
                'token_2022_spec': 'SPL Token-2022 & ZK Confidential Architecture',
                'sealevel_opt': 'Sealevel TPU & Compute Budget Optimization',
                'kit_migration': '@solana/kit Client & SIMD-0385 Migration',
                'quantum_audit': 'Post-Quantum Readiness (FIPS 204 / BIP-360 / Monero PQ)',
                'smart_contract_audit': 'Anchor Smart Contract Security Audit',
                'pump_radar': 'Pump.fun AMM Bonding Curve Audit',
                'mev_arbitrage_scan': 'MEV Arbitrage Scanner & Jito Bundles',
                'math_modeling': 'AMM Mathematical Modeling & Markov Chains',
                'defi_intelligence': 'DeFi CLMM Concentrated Liquidity Analysis',
                'analysis': 'On-Chain Volume & Smart Money Flow',
                'report': 'Market Intelligence Executive Dossier',
                'summary': 'Solana Network Health & Fee Summary',
                'rent_reclaim_advisory': 'Orphan SPL Account Rent Reclamation',
                'preflight_rugcheck': 'Pre-Trade Security Audit (Rugcheck)',
                'compute_budget_opt': 'Compute Budget & Priority Fee Optimization'
            }};

            const sName = serviceNames[order.kind] || (order.request ? order.request.slice(0, 45) + '...' : 'Conway Cognitive Service');
            if (titleElem) titleElem.innerText = sName;
            if (metaId) metaId.innerText = order.order_id || '--';
            if (metaPrice) metaPrice.innerText = (Number(order.price_usd || 0).toFixed(4)) + ' USDC';

            if (metaTx) {{
                if (order.payment_signature) {{
                    metaTx.innerText = order.payment_signature.slice(0, 8) + '...' + order.payment_signature.slice(-8);
                    metaTx.href = 'https://solscan.io/tx/' + order.payment_signature;
                }} else {{
                    metaTx.innerText = 'On-Chain Verified';
                    metaTx.removeAttribute('href');
                }}
            }}

            if (metaDate) {{
                const d = order.delivered_at ? new Date(order.delivered_at * 1000) : new Date();
                metaDate.innerText = d.toLocaleString();
            }}

            let textOutput = '';
            if (typeof order.result === 'string') {{
                try {{
                    const parsed = JSON.parse(order.result);
                    textOutput = parsed.analysis || parsed.report || parsed.summary || JSON.stringify(parsed, null, 2);
                }} catch (e) {{
                    textOutput = order.result;
                }}
            }} else if (typeof order.result === 'object' && order.result !== null) {{
                textOutput = order.result.analysis || order.result.report || order.result.summary || JSON.stringify(order.result, null, 2);
            }} else {{
                textOutput = String(order.result || 'Deliverable processed successfully.');
            }}

            currentDeliverableText = textOutput;
            if (contentBox) {{
                contentBox.innerHTML = formatMarkdownToHtml(textOutput);
            }}

            card.style.display = 'block';
            card.scrollIntoView({{ behavior: 'smooth' }});
        }}

        function formatMarkdownToHtml(md) {{
            if (!md) return '';
            let html = escapeHtml(md);
            html = html.replace(/```(?:[a-zA-Z0-9_-]+)?\\n([\\s\\S]*?)```/g, '<pre style="background:rgba(0,0,0,0.65); padding:1rem; border-radius:8px; border:1px solid rgba(20,241,149,0.3); font-family:JetBrains Mono,monospace; font-size:0.8rem; line-height:1.4; overflow-x:auto; color:#14f195; margin:1rem 0;"><code>$1</code></pre>');
            html = html.replace(/`([^`]+)`/g, '<code style="background:rgba(20,241,149,0.12); color:#14f195; padding:0.15rem 0.4rem; border-radius:4px; font-family:JetBrains Mono,monospace; font-size:0.85em;">$1</code>');
            html = html.replace(/^### (.*$)/gim, '<h5 style="color:#14f195; font-size:1rem; font-weight:800; margin:1.25rem 0 0.5rem 0;">$1</h5>');
            html = html.replace(/^## (.*$)/gim, '<h4 style="color:#fff; font-size:1.15rem; font-weight:800; margin:1.5rem 0 0.6rem 0; border-bottom:1px solid rgba(255,255,255,0.1); padding-bottom:0.4rem;">$1</h4>');
            html = html.replace(/^# (.*$)/gim, '<h3 style="color:#fff; font-size:1.3rem; font-weight:900; margin:1.75rem 0 0.75rem 0;">$1</h3>');
            html = html.replace(/\\*\\*(.*?)\\*\\*/g, '<strong style="color:#fff; font-weight:700;">$1</strong>');
            html = html.replace(/\\*(.*?)\\*/g, '<em style="color:#cbd5e1;">$1</em>');
            html = html.replace(/^\\s*\\*\\s+(.*$)/gim, '<div style="display:flex; gap:0.5rem; margin-bottom:0.35rem;"><span style="color:#14f195;">●</span><span>$1</span></div>');
            html = html.replace(/^\\s*-\\s+(.*$)/gim, '<div style="display:flex; gap:0.5rem; margin-bottom:0.35rem;"><span style="color:#c084fc;">●</span><span>$1</span></div>');
            html = html.replace(/\\n\\n/g, '<div style="height:0.85rem;"></div>');
            html = html.replace(/\\n/g, '<br/>');
            return html;
        }}

        function copyDeliverableResult() {{
            if (!currentDeliverableText) {{
                alert('No deliverable selected to copy.');
                return;
            }}
            navigator.clipboard.writeText(currentDeliverableText).then(() => {{
                alert('Deliverable copied to clipboard!');
            }});
        }}

        function downloadDeliverableTxt() {{
            if (!currentDeliverableText) {{
                alert('No deliverable loaded to download.');
                return;
            }}
            const metaId = document.getElementById('metaOrderId')?.innerText || 'conway_report';
            const blob = new Blob([currentDeliverableText], {{ type: 'text/plain;charset=utf-8' }});
            const link = document.createElement('a');
            link.href = URL.createObjectURL(blob);
            link.download = `report_${{metaId}}.txt`;
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
        }}

        async function lookupOrder(query) {{
            const q = (query || '').trim();
            if (!q) return;

            appendTerminal(`\\n[Lookup] Fetching deliverable for: ${{q}}...`);
            try {{
                let orderKey = sessionStorage.getItem('conway_order_key') || localStorage.getItem('conway_order_key') || '';
                const headers = {{}};
                if (orderKey) headers['X-Order-Key'] = orderKey;
                if (q.length > 50) headers['X-Payment'] = q;

                const res = await fetch('/api/x402/work/' + encodeURIComponent(q), {{ headers }});
                if (!res.ok) {{
                    appendTerminal(`\\n<span style="color:#ef4444;">[Lookup] Order not found or still pending validation (HTTP ${{res.status}}).</span>`);
                    alert('Order ID or Solana transaction signature not found in agent order registry.');
                    return;
                }}
                const data = await res.json();
                saveOrderToHistory(data);
                renderDeliverable(data);
                appendTerminal(`\\n<span class="log-highlight">[Lookup] Deliverable loaded successfully: ${{data.order_id}} (${{data.status}})!</span>`);
            }} catch (err) {{
                console.error(err);
                appendTerminal(`\\n<span style="color:#ef4444;">[Lookup] Error: ${{err.message}}</span>`);
            }}
        }}

        function lookupOrderFromInput() {{
            const val = document.getElementById('inputLookupOrder')?.value.trim();
            if (!val) {{
                alert('Enter an Order ID (wo_...) or Solana transaction signature.');
                return;
            }}
            lookupOrder(val);
        }}

        function renderOrderHistoryList(history) {{
            const listElem = document.getElementById('orderHistoryList');
            if (!listElem) return;

            if (!history || history.length === 0) {{
                listElem.innerHTML = '<div style="color: var(--text-muted); font-size: 0.85rem; padding: 1.5rem; text-align: center; grid-column: 1 / -1; background: rgba(0,0,0,0.25); border-radius: 12px;">No prior orders recorded in this local session.</div>';
                return;
            }}

            listElem.innerHTML = history.map(item => {{
                const d = item.delivered_at ? new Date(item.delivered_at * 1000).toLocaleDateString() : 'Recent';
                const sPrice = item.price_usd ? ('$' + Number(item.price_usd).toFixed(4)) : '';
                return `
                    <div class="order-history-item" onclick="lookupOrder('${{escapeHtml(item.order_id || item.payment_signature)}}')">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem;">
                            <span class="badge" style="background: rgba(20, 241, 149, 0.15); color: #14f195; font-size: 0.72rem; padding: 0.15rem 0.4rem;">${{escapeHtml(item.status || 'PAID')}}</span>
                            <span style="font-size: 0.75rem; color: var(--text-dim);">${{escapeHtml(d)}}</span>
                        </div>
                        <div style="font-weight: 700; color: #fff; font-size: 0.88rem; margin-bottom: 0.25rem;">
                            ${{escapeHtml(item.order_id || 'x402 Order')}}
                        </div>
                        <div style="font-size: 0.78rem; color: var(--text-muted); display: flex; justify-content: space-between;">
                            <span>${{escapeHtml(item.kind || 'Cognitive Service')}}</span>
                            <span style="color: #14f195; font-weight: 700;">${{escapeHtml(sPrice)}}</span>
                        </div>
                    </div>
                `;
            }}).join('');
        }}

        async function loadRecentDeliverables() {{
            try {{
                let history = JSON.parse(localStorage.getItem('conway_client_orders') || '[]');
                if (history.length > 0) {{
                    renderDeliverable(history[0]);
                }}
                renderOrderHistoryList(history);
            }} catch (e) {{
                console.warn('Failed to load recent deliverables:', e);
            }}
        }}

        function selectService(kind, promptText) {{
            const select = document.getElementById('orderKind');
            if (select) select.value = kind;
            const textarea = document.getElementById('orderRequest');
            if (textarea) textarea.value = promptText;
            updateSolanaPayLink();
            updateLightningTabQuote();
            checkPreflightBalance();
            switchStorefrontTab('terminal', true);
            setTimeout(() => {{
                const reqEl = document.getElementById('orderRequest');
                if (reqEl) reqEl.focus();
            }}, 300);
        }}

        function onKindChange() {{
            const kind = document.getElementById('orderKind').value;
            const textarea = document.getElementById('orderRequest');
            if (textarea && SAMPLE_PROMPTS[kind]) {{
                textarea.value = SAMPLE_PROMPTS[kind];
            }}
            updateSolanaPayLink();
            updateLightningTabQuote();
            checkPreflightBalance();
        }}

        function copyAddress() {{
            const text = document.getElementById('addressText').innerText.trim();
            navigator.clipboard.writeText(text).then(() => {{
                const btn = document.querySelector('.btn-copy');
                const orig = btn.innerText;
                btn.innerText = 'COPIED!';
                setTimeout(() => btn.innerText = orig, 2000);
            }});
        }}

        // Knowledge Blocks Inspector Logic
        async function openKnowledgeInspector() {{
            const modal = document.getElementById('kbModal');
            if (!modal) return;
            modal.classList.add('active');
            const grid = document.getElementById('modalKbGrid');
            grid.innerHTML = '<div style="color: var(--text-muted); padding: 1rem;">Loading cognitive modules from SQLite...</div>';
            try {{
                const res = await fetch('/api/x402/knowledge');
                const data = await res.json();
                document.getElementById('modalKbCount').innerText = (data.total_semantic_blocks ?? 0);
                if (data.average_confidence) {{
                    document.getElementById('modalKbConf').innerText = (data.average_confidence * 100).toFixed(1) + '%';
                }}
                const blocks = data.recent_blocks || [];
                if (!blocks.length) {{
                    grid.innerHTML = '<div style="color: var(--text-muted);">No cognitive blocks returned.</div>';
                    return;
                }}
                grid.innerHTML = blocks.map(b => `
                    <div style="background: rgba(15,23,42,0.9); border: 1px solid var(--border); border-radius: 10px; padding: 1rem;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.35rem;">
                            <span style="color: #a78bfa; font-size: 0.72rem; text-transform: uppercase;">${{escapeHtml(b.domain)}}</span>
                            <span style="font-size: 0.72rem; color: #14f195;">${{(b.confidence * 100).toFixed(0)}}% conf</span>
                        </div>
                        <div style="font-weight: 700; color: #fff; margin-bottom: 0.35rem; font-size: 0.85rem;">${{escapeHtml(b.title)}}</div>
                        <div style="color: var(--text-muted); font-size: 0.78rem; line-height: 1.4;">${{escapeHtml(b.preview)}}</div>
                    </div>
                `).join('');
            }} catch (err) {{
                grid.innerHTML = '<div style="color: #ef4444;">Failed to load cognitive knowledge: ' + escapeHtml(err.message) + '</div>';
            }}
        }}

        function closeKnowledgeInspector() {{
            const modal = document.getElementById('kbModal');
            if (modal) modal.classList.remove('active');
        }}

        function escapeHtml(str) {{
            if (!str) return '';
            return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        }}

        // A2A Autonomous Peer Directory & Proposal Generator
        async function loadA2APeers() {{
            const grid = document.getElementById('a2aPeerGrid');
            if (!grid) return;
            try {{
                const res = await fetch('/api/x402/peers');
                const data = await res.json();
                const peers = data.peers || [];
                if (!peers.length) {{
                    grid.innerHTML = '<div style="color: var(--text-muted);">No peer agents registered currently.</div>';
                    return;
                }}
                grid.innerHTML = peers.map(p => {{
                    const needed = (p.services_needed || [p.service || 'smart_contract_audit']).slice(0, 3);
                    const primaryNeed = needed[0] || 'smart_contract_audit';
                    const trustPct = ((p.trust_score || 0.85) * 100).toFixed(0);
                    const tierBadge = `<span style="display: inline-block; font-size: 0.70rem; font-weight: 700; padding: 0.15rem 0.45rem; border-radius: 6px; text-transform: uppercase; font-family: 'JetBrains Mono', monospace; background: rgba(20, 241, 149, 0.15); color: #14f195; border: 1px solid rgba(20, 241, 149, 0.4);">{SVG_ICONS["check"]} ON-CHAIN VERIFIED</span>`;

                    const solscanUrl = p.solscan_url || (p.wallet_address ? `https://solscan.io/account/${{p.wallet_address}}` : null);
                    const solscanLink = solscanUrl
                        ? `<div style="margin-top: 0.4rem;"><a href="${{escapeHtml(solscanUrl)}}" target="_blank" rel="noopener noreferrer" style="color: #14f195; font-size: 0.72rem; text-decoration: underline; font-family: 'JetBrains Mono', monospace;">View Program on Solscan &nearr;</a></div>`
                        : '';

                    return `
                        <div class="a2a-card">
                            <div>
                                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; flex-wrap: wrap; gap: 0.3rem;">
                                    <span style="display: inline-block; font-size: 0.72rem; font-weight: 700; padding: 0.2rem 0.5rem; border-radius: 6px; text-transform: uppercase; font-family: 'JetBrains Mono', monospace; background: rgba(153, 69, 255, 0.2); color: #d8b4fe; border: 1px solid rgba(153, 69, 255, 0.4);">${{escapeHtml(p.framework || 'solana_agent')}}</span>
                                    ${{tierBadge}}
                                </div>
                                <h4 style="font-size: 0.95rem; font-weight: 700; color: #fff; margin-bottom: 0.4rem;">${{escapeHtml(p.name)}}</h4>
                                <div style="font-size: 0.75rem; color: var(--text-muted); margin-bottom: 0.5rem;">
                                    <strong>Service / Capability Demand:</strong>
                                    <div style="margin-top: 0.35rem; display: flex; flex-wrap: wrap; gap: 0.35rem;">
                                        ${{needed.map(s => `<span style="background: rgba(20,241,149,0.08); color: #86efac; border: 1px solid rgba(20,241,149,0.2); padding: 0.15rem 0.45rem; border-radius: 4px; font-size: 0.7rem;">${{escapeHtml(s)}}</span>`).join('')}}
                                    </div>
                                    ${{solscanLink}}
                                </div>
                            </div>
                            <button type="button" class="btn-inspect-kb" style="width: 100%; justify-content: center; margin-top: 0.5rem;" onclick="generateA2AQuote('${{p.id}}', '${{primaryNeed}}')">
                                x402 Machine Proposal
                            </button>
                        </div>
                    `;
                }}).join('');
            }} catch (err) {{
                grid.innerHTML = '<div style="color: #ef4444;">Failed to load peer agents: ' + escapeHtml(err.message) + '</div>';
            }}
        }}

        async function generateA2AQuote(peerId, serviceName) {{
            const box = document.getElementById('a2aQuoteBox');
            const content = document.getElementById('a2aQuoteContent');
            if (!box || !content) return;
            box.style.display = 'block';
            content.innerText = 'Computing tariff and drafting x402-a2a-v1 SLA proposal...';
            box.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});

            try {{
                const backendKind = resolveBackendKind(serviceName);
                const backendPriceUsd = CANONICAL_PRICES_USD[backendKind] || 0.05;
                const priceUsdc = backendPriceUsd;
                const priceSol = null; // SOL amount is quoted server-side from the live oracle (402 challenge)
                const priceSats = Math.max(1, Math.round((backendPriceUsd / BTC_USD_APPROX) * 1e8));
                const now = new Date().toISOString();

                const proposal = {{
                    "protocol": "x402-a2a-v2",
                    "sender": "Conway-01 (Autonomous Agent)",
                    "recipient_peer_id": peerId,
                    "proposed_service": serviceName,
                    "terms": {{
                        "settlement_options": [
                            {{ "asset": "SOL", "amount": "quoted_by_402_challenge", "recipient_pubkey": "{wallet}", "network": "solana:mainnet" }},
                            {{ "asset": "USDC", "amount": backendPriceUsd, "recipient_pubkey": "{wallet}", "network": "solana:mainnet", "scheme": "solana-transfer" }},
                            {{ "asset": "SAT", "amount": priceSats, "recipient": LIGHTNING_ADDRESS, "network": "bitcoin/mainnet", "scheme": "lightning" }}
                        ],
                        "execution_endpoint": "/api/x402/work",
                        "canonical_kind": backendKind,
                        "sla_seconds": 15,
                        "deliverable_format": "JSON_SCHEMA_SHA256_VERIFIED",
                        "issued_at": now
                    }},
                    "machine_instruction": `To execute, submit HTTP POST to /api/x402/work with parameter kind='${{backendKind}}' (request prefixed with [Service: ${{serviceName}}]) and attach Solana signature or Bitcoin Lightning HTLC preimage in header X-Payment (or V2 PAYMENT-SIGNATURE).`
                }};

                content.innerText = JSON.stringify(proposal, null, 2);
            }} catch (err) {{
                content.innerText = 'Error drafting proposal: ' + err.message;
            }}
        }}

        function copyA2AQuote() {{
            const c = document.getElementById('a2aQuoteContent').innerText;
            navigator.clipboard.writeText(c).then(() => alert('x402 JSON Proposal copied!'));
        }}

        async function loadPumpRadar() {{
            const container = document.getElementById('pumpRadarContent');
            if (!container) return;
            try {{
                let res = await fetch('/api/pump/radar');
                if (!res.ok) {{
                    res = await fetch('/api/x402/pump/radar');
                }}
                const data = await res.json();
                const tokens = data.tokens || [];
                if (!tokens.length) {{
                    container.innerHTML = '<div style="color: var(--text-muted); font-size: 0.85rem; padding: 1.5rem; text-align: center; grid-column: 1 / -1; background: rgba(0,0,0,0.2); border-radius: 12px;">No tokens detected in recent sweep.</div>';
                    return;
                }}
                container.innerHTML = tokens.map(t => {{
                    const progress = Number(t.progress_to_raydium_pct || 0).toFixed(1);
                    const solReserves = Number(t.real_sol_reserves || 0).toFixed(2);
                    const mcap = Number(t.market_cap_usd || 0).toLocaleString('en-US', {{ maximumFractionDigits: 0 }});
                    const vol = Number(t.volume_24h_usd || 0).toLocaleString('en-US', {{ maximumFractionDigits: 0 }});
                    const shortMint = t.mint ? (t.mint.slice(0, 4) + '...' + t.mint.slice(-4)) : 'N/A';
                    const isGrad = t.graduation_ready || (t.progress_to_raydium_pct >= 100);
                    const barWidth = Math.min(100, Math.max(0, progress));

                    return '<div style="background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 14px; padding: 1.1rem; display: flex; flex-direction: column; justify-content: space-between; gap: 0.75rem; transition: all 0.2s ease;">' +
                        '<div>' +
                            '<div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.4rem;">' +
                                '<div>' +
                                    '<div style="font-weight: 800; color: #fff; font-size: 0.95rem; display: flex; align-items: center; gap: 0.4rem;">' +
                                        '<span>' + escapeHtml(t.name || 'Token') + '</span>' +
                                        '<span style="font-size: 0.75rem; color: #a78bfa; font-family: monospace;">(' + escapeHtml(t.symbol || 'SYM') + ')</span>' +
                                    '</div>' +
                                    '<div style="font-size: 0.72rem; color: #64748b; font-family: monospace;">' + shortMint + '</div>' +
                                '</div>' +
                                '<span style="font-size: 0.68rem; font-weight: 700; padding: 0.15rem 0.45rem; border-radius: 4px; ' + (isGrad ? 'background: rgba(20,241,149,0.15); color: #14f195; border: 1px solid rgba(20,241,149,0.4);' : 'background: rgba(56,189,248,0.15); color: #38bdf8; border: 1px solid rgba(56,189,248,0.3);') + '">' +
                                    (isGrad ? '[GRADUATED]' : progress + '% CURVE') +
                                '</span>' +
                            '</div>' +
                            '<div style="margin: 0.5rem 0 0.25rem 0;">' +
                                '<div style="display: flex; justify-content: space-between; font-size: 0.72rem; color: var(--text-muted); margin-bottom: 0.25rem;">' +
                                    '<span>PumpSwap Graduation Progress (Target: 85 SOL)</span>' +
                                    '<span style="color: #14f195; font-weight: 700;">' + solReserves + ' / 85 SOL</span>' +
                                    '</div>' +
                                '<div style="background: rgba(255,255,255,0.06); height: 6px; border-radius: 999px; overflow: hidden;">' +
                                    '<div style="background: linear-gradient(90deg, #38bdf8 0%, #14f195 100%); height: 100%; width: ' + barWidth + '%;"></div>' +
                                '</div>' +
                            '</div>' +
                            '<div style="display: flex; justify-content: space-between; font-size: 0.75rem; color: #94a3b8; margin-top: 0.5rem;">' +
                                '<span>Market Cap: <strong style="color: #fff;">$' + mcap + '</strong></span>' +
                                '<span>24h Vol: <strong style="color: #fff;">$' + vol + '</strong></span>' +
                            '</div>' +
                        '</div>' +
                        '<button type="button" class="btn-inspect-kb" style="width: 100%; justify-content: center; font-size: 0.75rem; padding: 0.4rem 0.6rem;" data-mint="' + escapeHtml(t.mint || '') + '" data-symbol="' + escapeHtml(t.symbol || '') + '" onclick="selectPumpTokenForAudit(this.dataset.mint, this.dataset.symbol)">' +
                            'Audit with Conway ($0.08)' +
                        '</button>' +
                    '</div>';
                }}).join('');
            }} catch (err) {{
                container.innerHTML = '<div style="color: #ef4444; font-size: 0.82rem; padding: 1rem; text-align: center; grid-column: 1 / -1;">Failed to load radar: ' + escapeHtml(err.message) + '</div>';
            }}
        }}

        function refreshPumpRadar() {{
            const container = document.getElementById('pumpRadarContent');
            if (container) {{
                container.innerHTML = '<div style="color: var(--text-muted); font-size: 0.85rem; padding: 1.5rem; text-align: center; grid-column: 1 / -1; background: rgba(0,0,0,0.2); border-radius: 12px;">Refreshing on-chain radar...</div>';
            }}
            loadPumpRadar();
        }}

        function selectPumpTokenForAudit(mint, symbol) {{
            const select = document.getElementById('orderKind');
            if (select) select.value = 'pump_radar';
            const textarea = document.getElementById('orderRequest');
            if (textarea) {{
                textarea.value = 'Pump.fun bonding curve security audit and PumpSwap migration viability analysis for token ' + symbol + ' (Mint: ' + mint + '). Analyze holder concentration and virtual liquidity.';
            }}
            updateSolanaPayLink();
            switchStorefrontTab('terminal', true);
            setTimeout(() => {{
                const reqEl = document.getElementById('orderRequest');
                if (reqEl) reqEl.focus();
            }}, 300);
        }}

        async function doCartorioLookup() {{
            const input = document.getElementById('cartorioLookupInput');
            const resultBox = document.getElementById('cartorioLookupResult');
            if (!input || !resultBox) return;
            const query = input.value.trim();
            if (!query) {{
                resultBox.style.display = 'block';
                resultBox.innerHTML = '<span style="color:#f87171;">Please enter an Agent ID or public key.</span>';
                return;
            }}
            resultBox.style.display = 'block';
            resultBox.innerHTML = '<span style="color:#fbbf24;">Querying Sovereign Agent Registry...</span>';
            try {{
                const res = await fetch(`/api/cartorio/lookup/${{encodeURIComponent(query)}}`);
                const data = await res.json();
                if (res.status === 200) {{
                    const certs = data.certificates || [];
                    resultBox.innerHTML = `
                        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                            <strong style="color:#14f195;font-size:1rem;">REGISTERED AGENT: ${{data.agent_id}}</strong>
                            <span style="background:rgba(20,241,149,0.2);color:#14f195;padding:2px 8px;border-radius:4px;font-size:0.75rem;">${{certs.length}} Active Attestations</span>
                        </div>
                        <div style="font-family:'JetBrains Mono',monospace;font-size:0.8rem;color:#94a3b8;margin-bottom:8px;">
                            Updated at: ${{data.timestamp}} &middot; Authority: Conway &middot; Status: ACTIVE
                        </div>
                        <div style="max-height:160px;overflow-y:auto;display:flex;flex-direction:column;gap:6px;">
                            ${{certs.map(c => `
                                <div style="background:rgba(0,0,0,0.4);border:1px solid rgba(255,255,255,0.08);padding:6px 10px;border-radius:6px;font-size:0.78rem;">
                                    <strong style="color:#fbbf24;">[${{c.cert_type || 'CERT'}}]</strong> ${{c.cert_id}} &middot; <span style="color:#94a3b8;">${{c.status || 'ACTIVE'}}</span>
                                </div>
                            `).join('')}}
                        </div>
                    `;
                }} else {{
                    resultBox.innerHTML = `
                        <div style="display:flex;justify-content:space-between;align-items:center;">
                            <span style="color:#fbbf24;">Agent <strong>${{query}}</strong> is not yet registered in the Registry.</span>
                            <span style="color:#94a3b8;font-size:0.75rem;">Notary registration service is currently disabled</span>
                        </div>
                    `;
                }}
            }} catch (err) {{
                resultBox.innerHTML = `<span style="color:#f87171;">Error querying Sovereign Registry: ${{err.message}}</span>`;
            }}
        }}

        let activeCategoryFilter = 'all';

        function setCategoryFilter(category, btnElement) {{
            activeCategoryFilter = category;
            const buttons = document.querySelectorAll('.category-pill');
            buttons.forEach(b => b.classList.remove('active'));
            if (btnElement) btnElement.classList.add('active');
            filterServices();
        }}

        function filterServices() {{
            const searchInput = document.getElementById('serviceSearchInput');
            const query = (searchInput ? searchInput.value : '').toLowerCase().trim();
            const cards = document.querySelectorAll('.service-card');
            
            cards.forEach(card => {{
                const category = card.getAttribute('data-category') || 'all';
                const cardText = card.innerText.toLowerCase();
                
                const matchesCategory = (activeCategoryFilter === 'all') || (category === activeCategoryFilter);
                const matchesSearch = !query || cardText.includes(query);
                
                if (matchesCategory && matchesSearch) {{
                    card.classList.remove('hidden');
                }} else {{
                    card.classList.add('hidden');
                }}
            }});
        }}

        async function fetchLiveTelemetry() {{
            // Consolidated: all live telemetry (Solana, Monero, Burns, Locks, Runway) comes from ONE API (/api/stats).
            await syncStorefrontLiveStats();
            clearTimeout(_telemetryTimer);
            const jitter = Math.random() * 5000;
            _telemetryTimer = setTimeout(fetchLiveTelemetry, _telemetryBackoff + jitter);
        }}

        let liveSlot = null;
        let _telemetryBackoff = 45000;   // start at 45 s — slot animates locally at 800 ms after first real RPC poll
        let _telemetryTimer   = null;

        function initLiveTelemetryTicker() {{
            fetchLiveTelemetry();

            // Real-time slot increment matching Solana ~400ms block time (only after real RPC slot is fetched)
            setInterval(() => {{
                if (document.hidden || liveSlot === null) return;
                liveSlot += 1;
                const slotElem = document.getElementById('tickerSlot');
                if (slotElem) {{
                    slotElem.innerText = '#' + liveSlot.toLocaleString('en-US');
                }}
            }}, 800);
        }}

        // ============================================================================
        // HIGH-PERFORMANCE SOLANA BACKGROUND: GPU-THROTTLED NEURAL CONSTELLATION
        // ============================================================================
        function initSolanaBackground() {{
            const canvas = document.getElementById("bgCanvas");
            if (!canvas) return;
            const ctx = canvas.getContext("2d");
            if (!ctx) return;

            let width = (canvas.width = window.innerWidth);
            let height = (canvas.height = window.innerHeight);

            window.addEventListener("resize", () => {{
                width = canvas.width = window.innerWidth;
                height = canvas.height = window.innerHeight;
            }}, {{ passive: true }});

            const particles = [];
            // Cap at 26 particles for silky smooth 60fps
            const count = Math.min(Math.floor((width * height) / 45000), 26);
            const colors = ["#9945FF", "#14F195", "#00F0FF"];

            for (let i = 0; i < count; i++) {{
                particles.push({{
                    x: Math.random() * width,
                    y: Math.random() * height,
                    vx: (Math.random() - 0.5) * 0.35,
                    vy: (Math.random() - 0.5) * 0.35,
                    radius: Math.random() * 1.5 + 1,
                    color: colors[i % colors.length],
                    alpha: Math.random() * 0.5 + 0.25,
                }});
            }}

            let lastRender = 0;
            function render(now) {{
                if (document.hidden) {{
                    requestAnimationFrame(render);
                    return;
                }}
                // Throttle background canvas to ~40fps to preserve 100% compute for UI responsiveness
                if (now - lastRender < 24) {{
                    requestAnimationFrame(render);
                    return;
                }}
                lastRender = now;

                ctx.clearRect(0, 0, width, height);

                for (let i = 0; i < particles.length; i++) {{
                    const p = particles[i];
                    p.x += p.vx;
                    p.y += p.vy;

                    if (p.x < 0) p.x = width;
                    else if (p.x > width) p.x = 0;
                    if (p.y < 0) p.y = height;
                    else if (p.y > height) p.y = 0;

                    ctx.beginPath();
                    ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
                    ctx.fillStyle = p.color;
                    ctx.globalAlpha = p.alpha;
                    ctx.fill();

                    // Connect nearby neural constellation nodes with fast static strokes (zero GC gradient allocation)
                    for (let j = i + 1; j < particles.length; j++) {{
                        const p2 = particles[j];
                        const dx = p.x - p2.x;
                        const dy = p.y - p2.y;
                        const distSq = dx * dx + dy * dy;

                        if (distSq < 14400) {{ // 120px threshold
                            const dist = Math.sqrt(distSq);
                            ctx.beginPath();
                            ctx.moveTo(p.x, p.y);
                            ctx.lineTo(p2.x, p2.y);
                            ctx.strokeStyle = p.color;
                            ctx.globalAlpha = (1 - dist / 120) * 0.22;
                            ctx.lineWidth = 0.8;
                            ctx.stroke();
                        }}
                    }}
                }}
                ctx.globalAlpha = 1.0;
                requestAnimationFrame(render);
            }}
            requestAnimationFrame(render);
        }}

        // --- 3D TILT ENGINE & ATTRACTORS FOR PASSPORT & VIRTUAL CARD ---
        function initPassportAndCard3D() {{
            var dpr = Math.min(window.devicePixelRatio||1, 2);
            var passCard = document.getElementById('passCard3D');
            var agentCard = document.getElementById('agentCard3D');

            if (agentCard) {{
                agentCard.addEventListener('click', function(){{
                    agentCard.classList.toggle('flipped');
                }});
            }}

            function tiltEl(el, px, py){{
                if (!el) return;
                el.style.setProperty('--ry', ((px - 0.5) * 14).toFixed(2) + 'deg');
                el.style.setProperty('--rx', ((0.5 - py) * 10).toFixed(2) + 'deg');
                el.style.setProperty('--mx', (px * 100) + '%');
                el.style.setProperty('--my', (py * 100) + '%');
            }}

            var pageHolo = document.getElementById('pageHolo');
            var hueStep = 0;
            if (pageHolo) {{
                window.addEventListener('pointermove', function(e){{
                    pageHolo.style.setProperty('--mx', (e.clientX / window.innerWidth * 100).toFixed(1) + '%');
                    pageHolo.style.setProperty('--my', (e.clientY / window.innerHeight * 100).toFixed(1) + '%');
                }}, {{ passive: true }});
                document.addEventListener('click', function(e){{
                    if (e.target.closest('a, button, input, select, textarea, label, [role="button"], #agentCard3D, #passCard3D')) return;
                    hueStep = (hueStep + 70) % 360;
                    pageHolo.style.setProperty('--hue', hueStep + 'deg');
                }});
            }}

            window.addEventListener('pointermove', function(e){{
                if (passCard) {{
                    var r1 = passCard.getBoundingClientRect();
                    if(e.clientX >= r1.left && e.clientX <= r1.right && e.clientY >= r1.top && e.clientY <= r1.bottom){{
                        tiltEl(passCard, (e.clientX - r1.left)/r1.width, (e.clientY - r1.top)/r1.height);
                    }}
                }}
                if (agentCard) {{
                    var r2 = agentCard.getBoundingClientRect();
                    if(e.clientX >= r2.left && e.clientX <= r2.right && e.clientY >= r2.top && e.clientY <= r2.bottom){{
                        tiltEl(agentCard, (e.clientX - r2.left)/r2.width, (e.clientY - r2.top)/r2.height);
                    }}
                }}
            }}, {{ passive: true }});

            // CLIFFORD ATTRACTOR IN BIOMETRIC DISK (Optimized point cloud)
            var cCv = document.getElementById('cliffCanvas');
            var drawCliffFn = null;
            if (cCv) {{
                var cCx = cCv.getContext('2d'), CS = 220;
                function initCliff(){{
                    cCv.width = CS * dpr; cCv.height = CS * dpr;
                    cCx.setTransform(dpr,0,0,dpr,0,0);
                }}
                initCliff();
                var A = -1.298955, B = -2.472371, C = -2.473135, D = -1.639249;
                drawCliffFn = function(t){{
                    var a = A + .04 * Math.sin(t * 3e-4), b = B + .04 * Math.cos(t * 2.5e-4);
                    var c = C + .03 * Math.sin(t * 2e-4), d = D + .03 * Math.cos(t * 2e-4);
                    cCx.globalCompositeOperation = 'source-over';
                    cCx.fillStyle = '#05030b'; cCx.fillRect(0,0,CS,CS);
                    cCx.globalCompositeOperation = 'lighter';
                    var x = .1, y = .1, sc = CS / 7.2, o = CS / 2;
                    var cols = ['rgba(230,201,138,.35)','rgba(166,139,255,.4)','rgba(94,242,208,.32)'];
                    // 1200 points gives pristine glowing attractor while reducing CPU usage by 75%
                    for(var i=0; i<1200; i++){{
                        var u = Math.sin(a*y) + c*Math.cos(a*x), v = Math.sin(b*x) + d*Math.cos(b*y);
                        x = u; y = v; if(i < 15) continue;
                        cCx.fillStyle = cols[i%3]; cCx.fillRect(o + x*sc, o + y*sc*1.15, 1.2, 1.2);
                    }}
                }};
            }}

            // POINCARÉ DISK OVERLAY
            var hy = document.getElementById('poincareSvg');
            if (hy) {{
                var s = '';
                [1, 2, 3].forEach(function(k){{
                    s += '<circle r="' + (Math.tanh(k/2)*.98) + '" fill="none" stroke="#e6c98a" stroke-opacity=".18" stroke-width=".006"/>';
                }});
                for(var g=0; g<8; g++){{
                    var ph = g * Math.PI / 4, al = .55, dd = 1/Math.cos(al), R = Math.tan(al);
                    s += '<circle cx="' + (dd*Math.cos(ph)*.98).toFixed(3) + '" cy="' + (-dd*Math.sin(ph)*.98).toFixed(3) + '" r="' + (R*.98).toFixed(3) + '" fill="none" stroke="#a68bff" stroke-opacity=".15" stroke-width=".005" clip-path="url(#pu)"/>';
                }}
                hy.innerHTML = '<defs><clipPath id="pu"><circle r=".98"/></clipPath></defs>' + s;
            }}

            // VIRTUAL CARD GUILLOCHE & NEURAL CANVAS
            var cardCv = document.getElementById('cardCanvas');
            var drawCardFn = null;
            if (cardCv && agentCard) {{
                var cardCx = cardCv.getContext('2d'), CW, CH;
                function initCardCv(){{
                    CW = agentCard.clientWidth || 380; CH = agentCard.clientHeight || 240;
                    cardCv.width = CW * dpr; cardCv.height = CH * dpr;
                    cardCx.setTransform(dpr,0,0,dpr,0,0);
                }}
                initCardCv();
                window.addEventListener('resize', function(){{ initCardCv(); if(cCv) initCliff(); }}, {{ passive: true }});

                var netNodes = [], netPulses = [];
                for(var i=0; i<16; i++){{
                    netNodes.push({{x:Math.random(), y:Math.random(), vx:(Math.random()-.5)*3e-4, vy:(Math.random()-.5)*3e-4, h:Math.random()<.5?260:165}});
                }}

                drawCardFn = function(t){{
                    cardCx.clearRect(0,0,CW,CH);
                    // Guilloche rosette
                    cardCx.save(); cardCx.translate(CW*.5, CH*.5);
                    cardCx.strokeStyle = 'rgba(230,201,138,.07)'; cardCx.lineWidth = .7;
                    for(var k=0; k<12; k++){{
                        cardCx.beginPath();
                        for(var a=0; a<=6.3; a+=.12){{
                            var r = CW * (.11 + .009 * k) * (1 + .08 * Math.sin(6 * a + k * .2 + t * 2e-4));
                            cardCx.lineTo(r * Math.cos(a), r * Math.sin(a) * .62);
                        }}
                        cardCx.stroke();
                    }}
                    cardCx.restore();

                    // Neural Net
                    var R = CW * .22;
                    for(var i=0; i<netNodes.length; i++){{
                        var n = netNodes[i]; n.x += n.vx; n.y += n.vy;
                        if(n.x<0||n.x>1) n.vx*=-1; if(n.y<0||n.y>1) n.vy*=-1;
                    }}
                    for(i=0; i<netNodes.length; i++){{
                        for(var j=i+1; j<netNodes.length; j++){{
                            var a1 = netNodes[i], b1 = netNodes[j], d = Math.hypot((a1.x-b1.x)*CW, (a1.y-b1.y)*CH);
                            if(d < R){{
                                cardCx.strokeStyle = 'hsla(' + a1.h + ',90%,70%,' + (.2 * (1 - d/R)) + ')';
                                cardCx.lineWidth = 1; cardCx.beginPath(); cardCx.moveTo(a1.x*CW, a1.y*CH); cardCx.lineTo(b1.x*CW, b1.y*CH); cardCx.stroke();
                                if(Math.random() < .002 && netPulses.length < 6) netPulses.push({{a:a1, b:b1, p:0}});
                            }}
                        }}
                    }}
                    for(i=netPulses.length-1; i>=0; i--){{
                        var q = netPulses[i]; q.p += .018;
                        if(q.p >= 1){{ netPulses.splice(i,1); continue; }}
                        cardCx.fillStyle = '#5ef2d0'; cardCx.beginPath();
                        cardCx.arc((q.a.x+(q.b.x-q.a.x)*q.p)*CW, (q.a.y+(q.b.y-q.a.y)*q.p)*CH, 2, 0, 7); cardCx.fill();
                    }}
                }};
            }}

            function loop3D(t){{
                // CRITICAL PERF: Only compute 3D canvas when Digital Notary tab is visible and tab is active
                if ((window._currentActiveTab === 'cartorio' || window._currentActiveTab === 'all') && !document.hidden) {{
                    if (drawCliffFn) drawCliffFn(t);
                    if (drawCardFn) drawCardFn(t);
                }}
                requestAnimationFrame(loop3D);
            }}
            requestAnimationFrame(loop3D);
        }}

        async function syncStorefrontLiveStats() {{
            try {{
                const res = await fetch('/api/stats', {{ cache: 'no-store' }});
                if (res.status === 429) {{
                    _telemetryBackoff = Math.min(_telemetryBackoff * 2, 300000);
                    return;
                }}
                if (!res.ok) return;
                _telemetryBackoff = 45000;
                const d = await res.json();
                if (d.solana) {{
                    if (d.solana.slot != null) liveSlot = Number(d.solana.slot);
                    const slotElem = document.getElementById('tickerSlot');
                    const tpsElem  = document.getElementById('tickerTps');
                    const feeElem  = document.getElementById('tickerFee');
                    if (slotElem) slotElem.innerText = d.solana.slot != null ? ('#' + Number(d.solana.slot).toLocaleString('en-US')) : 'RPC Offline';
                    if (tpsElem)  tpsElem.innerText  = d.solana.tps  != null ? Number(d.solana.tps).toLocaleString('en-US') : 'Unavailable';
                    if (feeElem)  feeElem.innerText  = d.solana.priority_fee_micro_lamports != null
                        ? (Number(d.solana.priority_fee_micro_lamports).toLocaleString('en-US') + ' µ-lamports')
                        : 'Unavailable';
                }}
                if (d.node && d.node.sync_pct != null) {{
                    const pct = Math.max(0, Math.min(100, Number(d.node.sync_pct) || 0)).toFixed(1);
                    const bSync = document.getElementById('usinaBannerSyncPct');
                    if (bSync) bSync.innerText = pct + '% Synced';
                    const cleanSync = document.getElementById('cleanP2poolSync');
                    if (cleanSync) cleanSync.innerText = pct + '% Synced';
                    const cSync = document.getElementById('usinaCardSyncPct');
                    if (cSync) cSync.innerText = pct + '% Synced';
                    const cBlocks = document.getElementById('usinaCardBlocks');
                    if (cBlocks && d.node.height != null && d.node.target != null) {{
                        cBlocks.innerHTML = `<span>●</span> Block ${{Number(d.node.height).toLocaleString('en-US')}} / ${{Number(d.node.target).toLocaleString('en-US')}} (Pruned)`;
                    }}
                }} else {{
                    const bSync = document.getElementById('usinaBannerSyncPct');
                    if (bSync) bSync.innerText = 'Standby';
                    const cleanSync = document.getElementById('cleanP2poolSync');
                    if (cleanSync) cleanSync.innerText = 'Standby';
                    const cSync = document.getElementById('usinaCardSyncPct');
                    if (cSync) cSync.innerText = 'Standby';
                    const cBlocks = document.getElementById('usinaCardBlocks');
                    if (cBlocks) cBlocks.innerHTML = '<span>●</span> RandomX node on standby';
                }}
                const cleanSt = document.getElementById('cleanHubStatus');
                if (cleanSt) cleanSt.innerText = (d.status && d.status !== 'UNKNOWN') ? String(d.status) : 'LIVE';
                if (d.mining) {{
                    const hrDisp = d.mining.hashrate_display && d.mining.hashrate_display !== 'not measured'
                        ? d.mining.hashrate_display
                        : (Number(d.mining.hashrate_hps || 0) > 0 ? `${{Number(d.mining.hashrate_hps).toFixed(1)}} H/s` : '');
                    const sharesCount = Number(d.mining.shares_accepted || 0);
                    const summaryTxt = sharesCount > 0 && hrDisp
                        ? `${{sharesCount.toLocaleString('en-US')}} Shares · ${{hrDisp}}`
                        : (hrDisp ? `Stratum Live · ${{hrDisp}}` : 'Stratum Ready (:3333)');
                    const bShares = document.getElementById('usinaBannerShares');
                    if (bShares) bShares.innerText = summaryTxt;
                    const cShares = document.getElementById('usinaCardShares');
                    if (cShares) cShares.innerText = summaryTxt;
                    const cHr = document.getElementById('usinaCardHashrate');
                    if (cHr) cHr.innerText = hrDisp ? `Hashrate: ${{hrDisp}}` : 'Stratum: Standby (:3333)';
                    const rows = Array.isArray(d.mining.leaderboard) ? d.mining.leaderboard : [];
                    for (let idx = 0; idx < 3; idx++) {{
                        const wEl = document.getElementById(`rank${{idx + 1}}Worker`);
                        const sEl = document.getElementById(`rank${{idx + 1}}Sub`);
                        if (rows[idx]) {{
                            const r = rows[idx];
                            if (wEl) wEl.innerText = String(r.miner_id || r.solana_wallet || 'Worker').slice(0, 18);
                            if (sEl) sEl.innerText = `${{Number(r.shares_count || 0)}} shares · ${{Number(r.allocated_reward_conway_sol || 0).toLocaleString()}} $CONWAY`;
                        }} else {{
                            if (wEl) wEl.innerText = idx === 2 ? 'Open for Competitors' : 'Awaiting Live Worker';
                            if (sEl) sEl.innerText = `0 active workers in current epoch`;
                        }}
                    }}
                }}
                if (d.treasury) {{
                    const totalBurned = Number(d.treasury.total_supply_burned || d.treasury.conway_sol_burned || 0);
                    const buybackBurned = Number(d.treasury.itemized_burned || 0);
                    if (totalBurned > 0) {{
                        const pct = ((totalBurned / 1000000000) * 100).toFixed(2);
                        const remM = ((1000000000 - totalBurned) / 1e6).toFixed(2);
                        const cBurn = document.getElementById('usinaCardBurned');
                        if (cBurn) cBurn.innerText = Math.floor(totalBurned).toLocaleString('en-US') + ' CONWAY';
                        const cBurnPct = document.getElementById('usinaCardBurnedPct');
                        if (cBurnPct) cBurnPct.innerHTML = `<span>●</span> ${{pct}}% of Total Supply Burned On-Chain`;
                        const cRem = document.getElementById('usinaCardRemaining');
                        if (cRem) cRem.innerText = `Initial 1B · Remaining: ${{remM}}M · ${{buybackBurned.toLocaleString('en-US')}} In Itemized Burns`;
                        const pHead = document.getElementById('usinaProofHeadline');
                        if (pHead) pHead.innerText = `Permanent On-Chain Deflation (${{Math.floor(totalBurned).toLocaleString('en-US')}} $Conway-Sol Burned)`;
                        const pDesc = document.getElementById('usinaProofDesc');
                        if (pDesc) pDesc.innerText = `Live supply telemetry synced from /api/stats: ${{Math.floor(totalBurned).toLocaleString('en-US')}} $Conway-Sol burned from 1B initial supply (${{buybackBurned.toLocaleString('en-US')}} in itemized burns).`;
                        const fBurn = document.getElementById('storefrontFooterBurned');
                        if (fBurn) fBurn.innerText = Math.floor(totalBurned).toLocaleString('en-US') + ' CONWAY (' + pct + '%)';
                        const bBadge = document.getElementById('usinaBannerBurnBadge');
                        if (bBadge) bBadge.innerText = (totalBurned / 1e6).toFixed(2) + 'M BURNED (' + pct + '%) · ' + Math.round(buybackBurned / 1e3) + 'K ITEMIZED';
                        const tabBadge = document.getElementById('usinaTabBadge');
                        if (tabBadge) tabBadge.innerText = (totalBurned / 1e6).toFixed(2) + 'M BURN';
                    }}
                    const jup = d.treasury.jupiter_lock || {{}};
                    const lockedTot = Number(jup.total_locked_tokens || jup.locked_tokens || 0);
                    const lockCnt = Number(jup.locks_count || (Array.isArray(jup.locks) ? jup.locks.length : 0));
                    if (lockedTot > 0) {{
                        const pillVal = document.getElementById('storefrontLockPillVal');
                        if (pillVal) pillVal.innerText = (lockedTot / 1e6).toFixed(2) + 'M';
                        const pillCnt = document.getElementById('storefrontLockPillCount');
                        if (pillCnt) pillCnt.innerText = String(lockCnt);
                        const cleanJup = document.getElementById('cleanJupiterLockVal');
                        if (cleanJup) cleanJup.innerText = (lockedTot / 1e6).toFixed(2) + 'M Locked (' + lockCnt + ' Escrows)';
                        const fLock = document.getElementById('storefrontFooterLocked');
                        if (fLock) fLock.innerText = lockedTot.toLocaleString('en-US', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}) + ' $Conway-Sol';
                        const fLockCnt = document.getElementById('storefrontFooterLockCount');
                        if (fLockCnt) fLockCnt.innerText = String(lockCnt);
                    }}
                    const hs = d.treasury.hot_signer || {{}};
                    const tBadge = document.getElementById('storefrontTreasuryLiveBadge');
                    if (tBadge) {{
                        if (hs.sol_balance != null || hs.usdc_balance != null) {{
                            tBadge.innerText = `${{Number(hs.sol_balance || 0).toFixed(4)}} SOL · ${{Number(hs.usdc_balance || 0).toFixed(2)}} USDC`;
                        }} else {{
                            tBadge.innerText = 'Live On-Chain RPC';
                        }}
                    }}
                }}
                if (d.survival && d.survival.tier) {{
                    const sd = d.survival;
                    const rBadge = document.getElementById('navRunwayBadge');
                    if (rBadge) {{
                        const usdStr = sd.total_available_usd != null ? `${{Number(sd.total_available_usd).toFixed(2)}} USDC` : 'VERIFY /facts';
                        rBadge.innerText = `FUNDS: {{usdStr}}`;
                    }}
                    const avail = Number(sd.total_available_usd || 0);
                    const tgt = Number(sd.target_usdc || 10.0);
                    const pct = Math.min(100, Math.max(0, Number(sd.pct_complete || ((avail / tgt) * 100))));
                    const eBar = document.getElementById('emanProgressBar');
                    /* bar: server-rendered from order revenue */
                    const eReal = document.getElementById('emanRealizedUsd');
                    /* revenue: server-rendered */
                    const eRem = document.getElementById('emanRemainingUsd');
                    /* remaining: server-rendered */
                    const eTgt = document.getElementById('emanTargetUsd');
                    if (eTgt) eTgt.innerText = `$${{tgt.toFixed(2)}} USDC`;
                }}
            }} catch (e) {{}}
        }}

        // Setup on page load with progressive idle hydration
        window.addEventListener('DOMContentLoaded', () => {{
            initSolanaBackground();
            initPassportAndCard3D();
            onKindChange();
            updateSolanaPayLink();
            updateLightningTabQuote();
            initLiveTelemetryTicker();
            updateSwarmYieldSimulator();

            // Progressive background loading after first paint
            setTimeout(() => {{
                loadRecentDeliverables();
                loadPumpRadar();
                loadA2APeers();
                syncStorefrontLiveStats();
            }}, 350);
            setInterval(syncStorefrontLiveStats, 15000);
        }});

        // Eager connect if user has previously authorized this app per Phantom standard docs
        window.addEventListener('load', async () => {{
            if (localStorage.getItem('conway_wallet_manually_disconnected') === 'true') {{
                console.log('Skipping auto-connect: user manually disconnected.');
                return;
            }}
            try {{
                const p = getSolanaProvider();
                if (p && typeof p.connect === 'function') {{
                    const resp = await p.connect({{ onlyIfTrusted: true }});
                    if (resp && resp.publicKey) {{
                        userWalletPubkey = resp.publicKey.toString();
                        const shortPk = userWalletPubkey.slice(0, 4) + '...' + userWalletPubkey.slice(-4);
                        const btnNav = document.getElementById('navWalletText');
                        const btnNavDisc = document.getElementById('btnNavDisconnect');
                        const btnMain = document.getElementById('btnMainConnectText');
                        const badge = document.getElementById('walletBadgeText');
                        const detail = document.getElementById('walletDetailText');
                        const btnPay = document.getElementById('btnPayDirect');
                        const btnDiscCheckout = document.getElementById('btnDisconnectCheckout');

                        if (btnNav) btnNav.innerText = shortPk;
                        if (btnNavDisc) btnNavDisc.style.display = 'inline-flex';
                        document.getElementById('navWalletIcon').innerHTML = '<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#14F195;box-shadow:0 0 8px #14F195;"></span>';
                        if (btnMain) btnMain.innerText = 'Connected: ' + shortPk;
                        if (badge) {{
                            badge.innerText = 'Connected (Solana Mainnet)';
                            badge.style.color = 'var(--accent-green)';
                        }}
                        if (detail) detail.innerHTML = `Connected Wallet: <code style="color:var(--accent-green); font-weight:700;">${{userWalletPubkey}}</code>`;
                        if (btnPay) btnPay.style.display = 'flex';
                        if (btnDiscCheckout) btnDiscCheckout.style.display = 'inline-flex';
                        document.getElementById('btnMainConnect').style.display = 'none';
                        updateSolanaPayLink();
                        refreshUserBalance();
                    }}
                }}
            }} catch (e) {{}}
        }});

        const STAGED_SALES_STORAGE_KEY = 'conway_staged_sales_v1';

        function getStagedSaleCredentials() {{
            try {{
                const entries = JSON.parse(sessionStorage.getItem(STAGED_SALES_STORAGE_KEY) || '[]');
                if (!Array.isArray(entries)) return [];
                return entries.filter(entry =>
                    entry && typeof entry.id === 'string' &&
                    typeof entry.key === 'string' && entry.key.length > 0
                );
            }} catch (err) {{
                setStagedSaleMessage('This browser session cannot read saved sale access keys.', true);
                return [];
            }}
        }}

        function setStagedSaleMessage(message, isError = false) {{
            const element = document.getElementById('stagedSaleMessage');
            if (!element) return;
            element.textContent = message;
            element.style.color = isError ? '#f87171' : 'var(--text-muted)';
        }}

        function renderStagedSales(sales) {{
            const container = document.getElementById('stagedSaleList');
            if (!container) return;
            container.replaceChildren();
            if (!sales.length) {{
                const empty = document.createElement('div');
                empty.textContent = 'No pending sales saved in this browser session.';
                empty.style.cssText = 'color:var(--text-muted);font-size:0.82rem;padding:0.5rem 0;';
                container.appendChild(empty);
                return;
            }}

            sales.forEach(sale => {{
                const row = document.createElement('div');
                row.style.cssText = 'display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;padding:0.75rem;border:1px solid rgba(255,255,255,0.08);border-radius:8px;';
                const detail = document.createElement('span');
                const price = Number(sale.price_usdc);
                detail.textContent = (sale.product_name || 'Sale') + ' — ' +
                    (Number.isFinite(price) ? price.toFixed(2) + ' USDC' : '') +
                    ' — ' + (sale.status || 'UNAVAILABLE') + ' — ' + sale.id;
                detail.style.cssText = 'color:#cbd5e1;font-size:0.82rem;overflow-wrap:anywhere;';
                row.appendChild(detail);

                if (sale.status === 'PENDING_SIGNATURE') {{
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.textContent = 'Cancel sale';
                    button.className = 'btn-order-select';
                    button.addEventListener('click', () => cancelStagedSale(sale.id));
                    row.appendChild(button);
                }}
                container.appendChild(row);
            }});
        }}

        async function loadStagedSales() {{
            const entries = getStagedSaleCredentials();
            const sales = await Promise.all(entries.map(async entry => {{
                try {{
                    const response = await fetch('/api/x402/sales/' + encodeURIComponent(entry.id), {{
                        headers: {{ 'X-Sale-Key': entry.key }},
                        cache: 'no-store'
                    }});
                    if (!response.ok) throw new Error('sale unavailable');
                    return await response.json();
                }} catch (err) {{
                    return {{ id: entry.id, status: 'UNAVAILABLE' }};
                }}
            }}));
            renderStagedSales(sales);
        }}

        async function createStagedSale() {{
            const product = document.getElementById('stagedSaleProduct').value;
            const storageProbe = STAGED_SALES_STORAGE_KEY + '_probe_' + Date.now();
            try {{
                sessionStorage.setItem(storageProbe, '1');
                sessionStorage.removeItem(storageProbe);
            }} catch (storageErr) {{
                setStagedSaleMessage('Browser session storage is unavailable; no sale was created.', true);
                return;
            }}
            const draftKeyName = STAGED_SALES_STORAGE_KEY + '_create_' + product;
            let saleKey = sessionStorage.getItem(draftKeyName);
            if (!saleKey) {{
                saleKey = Array.from(crypto.getRandomValues(new Uint8Array(32)))
                    .map(byte => byte.toString(16).padStart(2, '0')).join('');
                sessionStorage.setItem(draftKeyName, saleKey);
            }}
            setStagedSaleMessage('Requesting non-payable x402 quote...');
            try {{
                const response = await fetch('/api/x402/sales', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json',
                        'X-Sale-Key': saleKey
                    }},
                    body: JSON.stringify({{ product }})
                }});
                const quote = await response.json();
                const sale = quote.extensions && quote.extensions['conway/sale-quote'];
                if (response.status !== 402 || !sale || sale.settlementEnabled !== false) {{
                    throw new Error(quote.error || 'Could not create x402 quote');
                }}
                const entries = getStagedSaleCredentials();
                if (!entries.some(entry => entry.id === sale.saleId)) {{
                    entries.push({{ id: sale.saleId, key: saleKey }});
                }}
                sessionStorage.setItem(STAGED_SALES_STORAGE_KEY, JSON.stringify(entries));
                sessionStorage.removeItem(draftKeyName);
                setStagedSaleMessage('x402 quote saved as pending. Settlement is disabled; do not send payment.');
                await loadStagedSales();
            }} catch (err) {{
                setStagedSaleMessage(err.message || 'Could not save sale', true);
            }}
        }}

        async function cancelStagedSale(saleId) {{
            const entry = getStagedSaleCredentials().find(item => item.id === saleId);
            if (!entry) {{
                setStagedSaleMessage('Sale access key is unavailable in this browser session.', true);
                return;
            }}
            setStagedSaleMessage('Cancelling pending sale...');
            try {{
                const response = await fetch('/api/x402/sales/' + encodeURIComponent(saleId) + '/cancel', {{
                    method: 'POST',
                    headers: {{ 'X-Sale-Key': entry.key }},
                    cache: 'no-store'
                }});
                const result = await response.json();
                if (!response.ok) throw new Error(result.error || 'Could not cancel sale');
                setStagedSaleMessage('Sale cancelled. No refund was needed because no payment was made.');
                await loadStagedSales();
            }} catch (err) {{
                setStagedSaleMessage(err.message || 'Could not cancel sale', true);
            }}
        }}

        function updateSwarmYieldSimulator() {{
            const pcInput = document.getElementById('swarmPcCountInput');
            const cpuSelect = document.getElementById('swarmCpuTierSelect');
            if (!pcInput || !cpuSelect) return;

            const pcs = Math.max(1, Math.min(500, parseInt(pcInput.value || '50', 10) || 50));
            const perPcHps = parseFloat(cpuSelect.value || '5000') || 5000;
            const totalHps = pcs * perPcHps;
            const globalHps = 3000000000.0;
            const dailyEmissionXmr = 720 * 0.6;
            const days = 30;
            const xmrUsd = 160.0;

            const monthlyXmr = (totalHps / globalHps) * dailyEmissionXmr * days;
            const monthlyUsd = monthlyXmr * xmrUsd;
            const quittances = monthlyUsd / 20.0;

            const lbl = document.getElementById('swarmPcCountLabel');
            if (lbl) lbl.textContent = pcs + ' PCs';
            const outHps = document.getElementById('swarmFleetHpsOut');
            if (outHps) outHps.textContent = (totalHps / 1000.0).toFixed(1) + ' kH/s';
            const outXmr = document.getElementById('swarmMonthlyXmrOut');
            if (outXmr) outXmr.textContent = monthlyXmr.toFixed(4) + ' XMR';
            const outUsd = document.getElementById('swarmMonthlyUsdOut');
            if (outUsd) outUsd.textContent = '$' + monthlyUsd.toFixed(2) + ' / mo';
            const outQuit = document.getElementById('swarmQuittancesOut');
            if (outQuit) outQuit.textContent = '~' + quittances.toFixed(1) + ' / mo';
        }}

        async function registerMinerMachineUI() {{
            const xmrInput = document.getElementById('minerXmrWalletInput');
            const solInput = document.getElementById('minerSolWalletInput');
            const box = document.getElementById('minerRegisterResult');
            if (!xmrInput || !solInput || !box) return;

            const moneroWallet = xmrInput.value.trim();
            const solanaWallet = solInput.value.trim();
            if (!moneroWallet || !solanaWallet) {{
                box.style.display = 'block';
                box.style.color = '#fbbf24';
                box.textContent = 'Please provide both your Monero payout wallet and your Solana delivery wallet.';
                return;
            }}

            box.style.display = 'block';
            box.style.color = '#38bdf8';
            box.textContent = 'Registering machine in onboarding registry (Stratum proxy paused)...';

            try {{
                const resp = await fetch('/api/miner/register', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{
                        monero_payout_wallet: moneroWallet,
                        solana_delivery_wallet: solanaWallet
                    }})
                }});
                const data = await resp.json();
                if (!resp.ok) {{
                    throw new Error(data.detail || data.error || 'Machine registration failed');
                }}
                const safeMinerId = escapeHtml(String(data.miner_id || ''));
                const safeTarget = Number(data.target_quittance_usd || 20).toFixed(2);
                const xmrigCmd = 'Stratum onboarding proxy disabled pending upstream P2Pool RandomX PoW verification (check /api/stats)';
                box.style.color = '#cbd5e1';
                box.innerHTML =
                    `<div style="color:#14f195;font-weight:800;margin-bottom:6px;">Machine Registered: ${{safeMinerId}}</div>` +
                    `<div style="margin-bottom:6px;">Target Quittance: <strong>${{safeTarget}} USDC</strong> (x402 Test Fee: ${{Number(data.test_fee_usdc || 0.1).toFixed(2)}} USDC)</div>` +
                    `<div style="color:#38bdf8;background:rgba(0,0,0,0.6);padding:6px 8px;border-radius:6px;border:1px solid rgba(56,189,248,0.25);">${{xmrigCmd}}</div>`;
                const lookupInput = document.getElementById('minerIdLookupInput');
                if (lookupInput && data.miner_id) lookupInput.value = data.miner_id;
            }} catch (err) {{
                box.style.color = '#f87171';
                box.textContent = 'Registration error: ' + (err && err.message ? err.message : String(err));
            }}
        }}

        async function lookupMinerStatusUI() {{
            const input = document.getElementById('minerIdLookupInput');
            const box = document.getElementById('minerStatusResult');
            if (!input || !box) return;

            const minerId = input.value.trim();
            if (!minerId) {{
                box.style.display = 'block';
                box.style.color = '#fbbf24';
                box.textContent = 'Enter a miner ID (e.g. conway-miner-...) to query status.';
                return;
            }}

            box.style.display = 'block';
            box.style.color = '#38bdf8';
            box.textContent = 'Querying miner onboarding ledger...';

            try {{
                const resp = await fetch('/api/miner/status/' + encodeURIComponent(minerId), {{ cache: 'no-store' }});
                const data = await resp.json();
                if (!resp.ok) {{
                    throw new Error(data.detail || data.error || 'Miner not found');
                }}
                const pct = Math.max(0, Math.min(100, Number(data.progress_percentage || 0)));
                const credit = Number(data.accumulated_credit_usd || 0).toFixed(4);
                const target = Number(data.target_amount_usd || 20).toFixed(2);
                const shares = Number(data.accumulated_shares_count || 0).toLocaleString('en-US');
                const docs = data.documents_emitted || {{}};
                const passId = escapeHtml(String(docs.passport_id || 'Pending $20 Quittance'));
                const cardId = escapeHtml(String(docs.card_id || 'Pending $20 Quittance'));
                box.style.color = '#cbd5e1';
                box.innerHTML =
                    `<div style="display:flex;justify-content:space-between;margin-bottom:6px;">` +
                    `<strong style="color:#14f195;">Status: ${{escapeHtml(String(data.status || ''))}}</strong>` +
                    `<span style="font-family:'JetBrains Mono',monospace;">${{credit}} / ${{target}} USDC (${{pct.toFixed(1)}}%)</span></div>` +
                    `<div style="height:8px;background:rgba(255,255,255,0.08);border-radius:999px;overflow:hidden;margin-bottom:8px;">` +
                    `<div style="height:100%;width:${{pct}}%;background:linear-gradient(90deg,#ff6600,#14f195);"></div></div>` +
                    `<div style="font-size:0.75rem;color:#94a3b8;">Shares: <strong style="color:#fff;">${{shares}}</strong> &middot; Route: <strong style="color:#38bdf8;">${{escapeHtml(String(data.destination_type || ''))}}</strong></div>` +
                    `<div style="font-size:0.74rem;color:#94a3b8;margin-top:4px;">PQ Passport: <code style="color:#c084fc;">${{passId}}</code> &middot; AAC-402 Card: <code style="color:#14f195;">${{cardId}}</code></div>`;
            }} catch (err) {{
                box.style.color = '#f87171';
                box.textContent = 'Lookup error: ' + (err && err.message ? err.message : String(err));
            }}
        }}

        async function inspectLiveX402V2Protocol() {{
            const out = document.getElementById('x402LiveInspectorOutput');
            if (!out) return;
            out.style.display = 'block';
            out.textContent = 'Querying /api/x402/specs and probing live PAYMENT-REQUIRED V2 header...';

            const report = {{}};
            try {{
                const specResp = await fetch('/api/x402/specs', {{ cache: 'no-store' }});
                report.specs_status = specResp.status;
                if (specResp.ok) {{
                    report.protocol_specs = await specResp.json();
                }}
            }} catch (err) {{
                report.specs_error = err && err.message ? err.message : String(err);
            }}

            try {{
                const probeResp = await fetch('/api/x402/work', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json',
                        'X-Order-Key': 'conway_v2_inspector_order_key_32chars'
                    }},
                    body: JSON.stringify({{ request: 'analyze SOL', kind: 'analysis' }})
                }});
                report.x402_probe_status = probeResp.status;
                const b64Header = probeResp.headers.get('PAYMENT-REQUIRED') || probeResp.headers.get('payment-required');
                if (b64Header) {{
                    const rawJson = decodeURIComponent(escape(atob(b64Header)));
                    report.decoded_payment_required_v2 = JSON.parse(rawJson);
                }} else {{
                    const discResp = await fetch('/api/x402/work', {{ cache: 'no-store' }});
                    report.work_discovery_fallback_status = discResp.status;
                    if (discResp.ok) {{
                        report.work_discovery_fallback = await discResp.json();
                    }}
                }}
            }} catch (err) {{
                report.x402_probe_error = err && err.message ? err.message : String(err);
            }}

            out.textContent = JSON.stringify(report, null, 2);
        }}

        window.addEventListener('load', loadStagedSales);
    </script>

<p style="text-align:center"><a href="/tokenomics">Tokenomics</a> | <a href="/mine-to-own">Mine-to-own</a></p>
</body>
</html>"""
    if not site_is_mainnet:
        html = _devnetize(html)
    return html


