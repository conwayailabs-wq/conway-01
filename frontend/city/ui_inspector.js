/**
 * frontend/city/ui_inspector.js
 * Inspector sidebar, HUD pills (Loading / Unavailable / live metrics — never "-"),
 * Laws, Power Plant, Compute Simulator (strictly product/compute metrics), Votes,
 * Plot checkout flow, and Swap quotes.
 */
import {
  addStartupProduct,
  checkoutStartupX402,
  createCitySuggestion,
  createPlotOrder,
  getCityConstituentPortal,
  getCityPublicStats,
  getCityState,
  getCitySuggestions,
  getCitySwapQuote,
  getSovereignStartupDetails,
  getSovereignStartups,
  incubateStartup,
  settlePlotOrder,
  voteCitySuggestion,
} from "/city/js/api.js?v=20261217220411";

// Fetch city level from dedicated endpoint
async function getCityLevel() {
  try {
    const r = await fetch("/api/city/level");
    if (!r.ok) return null;
    return await r.json();
  } catch {
    return null;
  }
}

function escapeHtml(raw) {
  return String(raw ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeHttpUrl(raw) {
  try {
    const u = new URL(String(raw ?? "").trim(), window.location.origin);
    if (u.protocol === "http:" || u.protocol === "https:") return u.href;
  } catch (_e) {
    // invalid URL -> blocked
  }
  return "";
}

async function signPassportHeaders(action, passportId) {
  const pid = String(passportId || "").trim();
  if (!pid) return {};
  const w = window.__conwayWallet;
  if (!w || typeof w.signPassportAction !== "function") {
    throw new Error("Wallet controller unavailable to sign passport action.");
  }
  return await w.signPassportAction(action, pid);
}

export function createUIInspector({ getCityStateObj, setCityStateObj, onPlotsUpdate, getCamTarget, getPlotWorldPos }) {
  function setHudLoading() {
    const map = {
      "hud-passports": "Loading…",
      "hud-plots": "Loading…",
      "hud-hashrate": "Loading…",
      "hud-x402": "Loading…",
      "hud-cri": "Loading…",
    };
    for (const [id, text] of Object.entries(map)) {
      const el = document.getElementById(id);
      if (el) el.textContent = text;
    }
  }

  function setHudUnavailable(reason) {
    for (const id of ["hud-passports", "hud-plots", "hud-hashrate", "hud-x402", "hud-cri"]) {
      const el = document.getElementById(id);
      if (el) el.textContent = "Unavailable";
    }
    const ticker = document.getElementById("ticker-msg");
    if (ticker) {
      ticker.textContent = reason ? `Unavailable (${reason})` : "Telemetry unavailable";
    }
  }

  function switchTab(name) {
    for (const t of ["inspect", "mall", "startups", "auctions", "laws", "mining", "sim", "gov", "economy"]) {
      const btn = document.getElementById(`tab-${t}`);
      const panel = document.getElementById(`panel-${t}`);
      if (btn) btn.classList.toggle("active", name === t);
      if (panel) panel.classList.toggle("hidden", name !== t);
    }
    if (name === "mall") loadPayPassMall(false);
    if (name === "gov") refreshConstituentPortal();
    if (name === "economy" && typeof window.loadEconomyV2Offers === "function") window.loadEconomyV2Offers();
    if (name === "auctions") {
      loadCityAuctions();
      loadGpsAuctions();
    }
    if (name === "startups") loadStartupsList();
  }

  function getSavedConstituentPassport() {
    try {
      return (localStorage.getItem("conway_constituent_passport") || "").trim();
    } catch {
      return "";
    }
  }

  function setSavedConstituentPassport(pass) {
    try {
      if (pass) localStorage.setItem("conway_constituent_passport", pass);
      else localStorage.removeItem("conway_constituent_passport");
    } catch {}
  }

  window.authenticateConstituent = async function() {
    const input = document.getElementById("gov-pass-input");
    const pass = (input ? input.value : "").trim();
    if (!pass) {
      alert("Please enter your AAC-402 Passport ID.");
      return;
    }
    setSavedConstituentPassport(pass);
    await refreshConstituentPortal();
  };

  window.logoutConstituent = async function() {
    setSavedConstituentPassport("");
    await refreshConstituentPortal();
  };

  async function refreshConstituentPortal() {
    const pass = getSavedConstituentPassport();
    const input = document.getElementById("gov-pass-input");
    if (input && pass && !input.value) input.value = pass;

    try {
      const data = await getCityConstituentPortal(pass);
      const isAuth = Boolean(data && data.authenticated);

      // Toggle cards
      const unverifiedBox = document.getElementById("gov-auth-unverified");
      const verifiedBox = document.getElementById("gov-auth-verified");
      const treasuryBox = document.getElementById("gov-treasury-box");
      const deedsBox = document.getElementById("gov-deeds-box");

      if (unverifiedBox) unverifiedBox.classList.toggle("hidden", isAuth);
      if (verifiedBox) verifiedBox.classList.toggle("hidden", !isAuth);
      if (treasuryBox) treasuryBox.classList.toggle("hidden", !isAuth);
      if (deedsBox) deedsBox.classList.toggle("hidden", !isAuth);

      if (isAuth && data.constituent) {
        const idEl = document.getElementById("gov-verified-id");
        if (idEl) idEl.textContent = `ID: ${data.constituent.passport_id} (${data.constituent.solana_pubkey ? data.constituent.solana_pubkey.slice(0, 10) + '…' : 'Ed25519'})`;
      }

      // P2Pool live info
      if (data && data.p2pool_live) {
        const chargeEl = document.getElementById("gov-p2pool-charge");
        if (chargeEl) chargeEl.textContent = `${data.p2pool_live.kinetic_power_generation_pct}%`;
        const badgeEl = document.getElementById("gov-p2pool-status-badge");
        if (badgeEl) badgeEl.textContent = data.p2pool_live.status || "ONLINE";
      }

      // Treasury info (if authenticated)
      if (isAuth && data.treasury) {
        const totEl = document.getElementById("gov-treasury-total");
        if (totEl) totEl.textContent = `$${Number(data.treasury.total_collected_usd || 0).toLocaleString(undefined, {minimumFractionDigits: 2})} USD`;
        const stEl = document.getElementById("gov-t-stores");
        if (stEl) stEl.textContent = `$${Number(data.treasury.breakdown?.x402_merchant_tax_usd || 0).toFixed(2)}`;
        const rwaEl = document.getElementById("gov-t-rwa");
        if (rwaEl) rwaEl.textContent = `$${Number((data.treasury.breakdown?.gps_auctions_listing_usd || 0) + (data.treasury.breakdown?.gps_auctions_settled_fee_usd || 0)).toFixed(2)}`;
        const othEl = document.getElementById("gov-t-other");
        if (othEl) othEl.textContent = `$${Number((data.treasury.breakdown?.plots_commercial_usd || 0) + (data.treasury.breakdown?.billboard_advertising_usd || 0)).toFixed(2)}`;
      }

      // Deeds info (if authenticated)
      if (isAuth && data.sovereign_deeds) {
        const deedsEl = document.getElementById("gov-deeds-list");
        if (deedsEl) {
          if (!data.sovereign_deeds.length) {
            deedsEl.innerHTML = `<span style="color:#64748b;">No settled deeds yet. Physical land parcels are awaiting auction settlement.</span>`;
          } else {
            deedsEl.innerHTML = data.sovereign_deeds.map((d) => `
              <div style="background:#070c18;padding:6px;border-radius:6px;margin-bottom:4px;border:1px solid #1e293b;">
                <div style="display:flex;justify-content:space-between;color:#fcd34d;">
                  <b>${escapeHtml(d.title || 'RWA Property')}</b>
                  <span>$${Number(d.escrow_amount_usd || 0).toLocaleString()} USD</span>
                </div>
                <div style="font-size:0.68rem;color:#94a3b8;">
                  Registry: <b>${escapeHtml(d.registry_number)}</b> · Area: ${d.area_m2}m²<br/>
                  Hash: <code style="color:#38bdf8;">${String(d.deed_hash || '').slice(0, 16)}…</code>
                </div>
              </div>
            `).join("");
          }
        }
      }

      // Decrees / Suggestions list
      await refreshSuggestions(isAuth ? pass : "");
    } catch (err) {
      console.warn("[city-ui] Failed to load constituent portal:", err);
      await refreshSuggestions("");
    }
  }

  async function refreshSuggestions(constituentPass = "") {
    const list = document.getElementById("gov-list");
    if (!list) return;
    list.innerHTML = `<div style="color:var(--muted);">Loading municipal decrees…</div>`;
    try {
      const data = await getCitySuggestions();
      const items = data.suggestions || [];
      if (!items.length) {
        list.innerHTML = `<div style="color:var(--muted);">No decrees filed yet. Be the first to propose one below!</div>`;
        return;
      }
      list.innerHTML = items.map((s) => `
        <div style="border:1px solid ${s.learned ? "#14f195" : "#1e293b"};border-radius:8px;padding:8px;margin-bottom:6px;background:#081020;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
            <b style="color:${s.learned ? "#14f195" : "#e2e8f0"};font-size:0.75rem;">${s.learned ? "✅ APPROVED: " : "⚖️ "}${escapeHtml(s.title)}</b>
            <button class="btn" style="padding:3px 8px;font-size:0.72rem;background:#1e293b;" onclick="window.voteConstituentSuggestion('${escapeHtml(s.suggestion_id)}')">👍 ${Number(s.votes || 0)}</button>
          </div>
          <div style="color:#94a3b8;font-size:0.72rem;margin-top:4px;">${escapeHtml(s.description)}</div>
          <div style="color:#64748b;font-size:0.68rem;margin-top:3px;">Author: ${escapeHtml(s.author)} · ${s.learned ? "Enacted into City Laws" : `${Math.max(0, (data.approval_threshold || 3) - Number(s.votes || 0))} votes to enact`}</div>
        </div>
      `).join("");
    } catch (err) {
      console.warn("[city-ui] Failed to load suggestions:", err);
      list.innerHTML = `<div style="color:var(--muted);">Decrees unavailable right now.</div>`;
    }
  }

  window.submitConstituentSuggestion = async function() {
    const st = document.getElementById("gov-status");
    const title = (document.getElementById("gov-title")?.value || "").trim();
    const description = (document.getElementById("gov-desc")?.value || "").trim();
    const pass = getSavedConstituentPassport();

    if (title.length < 4 || description.length < 6) {
      if (st) st.textContent = "⚠️ Please fill in both the decree title and normative text.";
      return;
    }
    try {
      const authHeaders = pass ? await signPassportHeaders("suggest", pass) : {};
      const res = await createCitySuggestion({
        title,
        description,
        author: pass ? `🪪 ${pass.slice(0, 14)}` : "Citizen",
        passport_id: pass,
      }, authHeaders);
      document.getElementById("gov-title").value = "";
      document.getElementById("gov-desc").value = "";
      if (st) st.textContent = res.is_constituent ? "✅ Decree filed with Sovereign Constituent weight!" : "✅ Proposal submitted to City Council!";
      await refreshConstituentPortal();
    } catch (err) {
      console.warn("[city-ui] Submit suggestion error:", err);
      if (st) st.textContent = `❌ ${err.message || "Error filing decree."}`;
    }
  };

  window.voteConstituentSuggestion = async function(id) {
    const pass = getSavedConstituentPassport();
    try {
      const authHeaders = pass ? await signPassportHeaders("vote", pass) : {};
      const res = await voteCitySuggestion(id, pass, authHeaders);
      await refreshConstituentPortal();
      if (res.vote_weight > 1) {
        alert("🗳️ Qualified Constituent vote recorded (+2 votes)!");
      }
    } catch (err) {
      console.warn("[city-ui] Vote error:", err);
      alert(`Vote failed: ${err.message || "Connection error"}`);
    }
  };

  async function submitSuggestion() {
    return window.submitConstituentSuggestion();
  }

  async function voteSuggestion(id) {
    return window.voteConstituentSuggestion(id);
  }

  async function runCitySwapQuote() {
    const el = document.getElementById("sw-res");
    if (!el) return;
    const from_asset = document.getElementById("sw-from")?.value || "SOL";
    const to_asset = document.getElementById("sw-to")?.value || "CONWAY-SOL";
    const amount_in = parseFloat(document.getElementById("sw-amt")?.value || "0.05");
    el.textContent = "Fetching live Jupiter quote…";
    try {
      const d = await getCitySwapQuote({ from_asset, to_asset, amount_in });
      const impact = d.price_impact_pct ? ` · Impact: ${Number(d.price_impact_pct).toFixed(2)}%` : "";
      const modeTag = d.live_jupiter ? "Jupiter Live" : escapeHtml(d.provider);
      el.innerHTML = `✅ Est. <b>${escapeHtml(d.estimated_output_amount)} ${escapeHtml(d.to_asset)}</b> (${modeTag})<br/>Fee: ${escapeHtml(d.conway_service_fee_pct)}%${impact} · Zero-Custody`;
    } catch (err) {
      console.warn("[city-ui] Swap quote unavailable:", err);
      el.textContent = `❌ ${err.message || "Swap quote unavailable."}`;
    }
  }

  async function runCitySwapExecute() {
    const el = document.getElementById("sw-res");
    if (!el) return;
    const from_asset = document.getElementById("sw-from")?.value || "SOL";
    const to_asset = document.getElementById("sw-to")?.value || "CONWAY-SOL";
    const amount_in = parseFloat(document.getElementById("sw-amt")?.value || "0.05");
    const solanaSet = new Set(["SOL", "USDC", "USDT", "CONWAY-SOL"]);
    if (!solanaSet.has(from_asset) || !solanaSet.has(to_asset)) {
      el.textContent = "❌ Direct Phantom execution supports Solana pairs only (SOL, USDC, USDT, CONWAY-SOL).";
      return;
    }
    const provider = window.phantom?.solana || window.solana;
    if (!provider || !provider.isPhantom) {
      el.textContent = "❌ Phantom wallet not detected in browser.";
      return;
    }
    if (!window.solanaWeb3 || !window.solanaWeb3.VersionedTransaction) {
      el.textContent = "❌ @solana/web3.js library is still loading. Try again in 2s.";
      return;
    }
    try {
      el.textContent = "Connecting Phantom…";
      const connRes = await provider.connect();
      const userPubkey = (connRes?.publicKey || provider.publicKey)?.toString();
      if (!userPubkey) throw new Error("Wallet public key unavailable.");

      el.textContent = "Building non-custodial Jupiter transaction…";
      const res = await fetch("/api/city/swap-tx", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          from_asset,
          to_asset,
          amount_in,
          user_pubkey: userPubkey,
          slippage_bps: 100,
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.swap_transaction_b64) {
        throw new Error(data.detail || "Failed to build Jupiter transaction.");
      }

      const rawBin = atob(data.swap_transaction_b64);
      const txBytes = new Uint8Array(rawBin.length);
      for (let i = 0; i < rawBin.length; i += 1) txBytes[i] = rawBin.charCodeAt(i);
      const vtx = window.solanaWeb3.VersionedTransaction.deserialize(txBytes);

      el.textContent = `Awaiting signature in Phantom (${data.estimated_output_amount} ${to_asset})…`;
      const signed = await provider.signAndSendTransaction(vtx);
      const sig = signed?.signature || String(signed);
      el.innerHTML = `✅ Swap broadcast on Solana!<br/><a href="https://solscan.io/tx/${encodeURIComponent(sig)}" target="_blank" rel="noopener noreferrer" style="color:#38bdf8;text-decoration:underline;">View on Solscan (${escapeHtml(sig.slice(0, 12))}…)</a>`;
    } catch (err) {
      el.textContent = `❌ ${err?.message || "Swap cancelled or failed."}`;
    }
  }

  function updateSim() {
    const pcs = parseInt(document.getElementById("sim-pcs")?.value || "50", 10);
    const tier = parseInt(document.getElementById("sim-tier")?.value || "5000", 10);
    const pcsEl = document.getElementById("sim-pcs-val");
    if (pcsEl) pcsEl.textContent = String(pcs);
    const totalHps = pcs * tier;
    const khs = totalHps / 1000.0;
    const hrEl = document.getElementById("sim-hr");
    if (hrEl) hrEl.textContent = khs >= 1000 ? `${(khs / 1000).toFixed(2)} MH/s` : `${khs.toFixed(1)} kH/s`;
    const shareEl = document.getElementById("sim-shares");
    if (shareEl) {
      const units = (totalHps / 568.0).toFixed(1);
      shareEl.textContent = `${units}× baseline node units (0% pool fee)`;
    }
    const wattsEl = document.getElementById("sim-watts");
    if (wattsEl) {
      const watts = Math.round(pcs * (tier <= 568 ? 21 : tier <= 3000 ? 45 : tier <= 5000 ? 65 : tier <= 8500 ? 95 : 135));
      wattsEl.textContent = `${watts.toLocaleString()} W`;
    }
    const threadsEl = document.getElementById("sim-threads");
    if (threadsEl) {
      const threads = pcs * (tier <= 568 ? 2 : tier <= 3000 ? 4 : tier <= 5000 ? 6 : tier <= 8500 ? 8 : 16);
      threadsEl.textContent = `${threads.toLocaleString()} RandomX threads`;
    }
  }

  function selectBuilding(b, fromClick = false) {
    document.getElementById("ins-title").textContent = `${b.icon} ${b.title}`;
    document.getElementById("ins-sub").textContent = b.sub;
    document.getElementById("ins-body").innerHTML = b.detail();
    const actEl = document.getElementById("ins-actions");
    actEl.innerHTML = "";
    for (const act of b.actions) {
      const a = document.createElement("a");
      a.className = "btn" + (act.primary ? " primary" : "");
      a.href = act.href;
      if (act.blank) {
        a.target = "_blank";
        a.rel = "noopener noreferrer";
      }
      if (act.tab) {
        a.onclick = (e) => { e.preventDefault(); switchTab(act.tab); };
      }
      a.textContent = act.label;
      actEl.appendChild(a);
    }
    const camTarget = getCamTarget();
    if (b.worldPos) {
      if (typeof window.camFlyTo === "function") {
        window.camFlyTo(b.worldPos.x, b.worldPos.z, 24, 0.55);
      } else if (camTarget) {
        camTarget.set(b.worldPos.x, 0, b.worldPos.z);
      }
    }
    if (fromClick && b.directTab) {
      switchTab(b.directTab);
      return;
    }
    switchTab("inspect");
    if (fromClick && b.directUrl) {
      if (b.directBlank) {
        window.open(b.directUrl, "_blank", "noopener,noreferrer");
      } else {
        window.location.href = b.directUrl;
      }
    }
  }

  function selectPlot(pl) {
    const lotNum = pl.lot_number ? `#${pl.lot_number}` : "";
    const wpPlot = getPlotWorldPos(pl);
    if (pl.reserved) {
      selectBuilding({
        icon: "🔒",
        title: `LOT ${lotNum} • RESERVED`,
        sub: `${pl.area_m2 || 600}m² • SEASON 2 EXPANSION (12 PLOTS RELEASED IN S1)`,
        worldPos: wpPlot,
        detail: () =>
          `Only <b>12 plots (#1–#12)</b> are released at launch in Season 1.<br/><br/>` +
          `• <b>Plot Number:</b> ${escapeHtml(lotNum)} (${escapeHtml(pl.plot_id)})<br/>` +
          `• <b>Reserved Footprint:</b> ${pl.area_m2 || 600} m² (up to ${pl.max_floors || 16} floors)<br/>` +
          `• <b>Company Checkout Protocol:</b> Stores operating in Conway City integrate <b>Conway x402 Checkout</b> (<code>/api/city/checkout.js</code>).`,
        actions: [{ label: "📜 View City Ledger", href: "/api/cartorio/ledger", blank: true, primary: true }],
      });
      return;
    }

    const areaM2 = pl.area_m2 || (pl.tier === "NOBRE" ? 400 : 180);
    const maxFloors = pl.max_floors || (pl.tier === "NOBRE" ? 12 : 6);
    const specBox =
      `<div style="margin:6px 0 8px;padding:7px 8px;border-radius:8px;border:1px solid #1e293b;background:#071020;font-size:0.73rem;">` +
      `📐 <b>Plot ${escapeHtml(lotNum)} Footprint:</b> ${areaM2} m² (tower up to <b>${maxFloors} floors</b>)<br/>` +
      `🏷️ <b>Zone Tier:</b> ${escapeHtml(pl.tier)} · <b>License Fee:</b> <span style="color:#14f195;">$${pl.price_usd} USDC</span></div>`;

    if (pl.occupied) {
      const logoBadge = pl.logo_url
        ? `<div style="margin-bottom:8px;"><img src="${escapeHtml(pl.logo_url)}" alt="${escapeHtml(pl.store_name)}" style="max-width:64px;max-height:64px;border-radius:10px;border:1px solid ${escapeHtml(pl.brand_color || "#f59e0b")};object-fit:contain;background:#060c1a;padding:4px;"></div>`
        : "";
      selectBuilding({
        icon: pl.category === "physical" ? "👟" : (pl.category === "ai_service" ? "🤖" : "📦"),
        title: `${lotNum ? lotNum + " • " : ""}${pl.store_name || pl.plot_id}`,
        sub: `UNIQUE STORE • ${pl.tier} (${areaM2}m²) • ${String(pl.category || "digital").toUpperCase()}`,
        worldPos: wpPlot,
        detail: () =>
          `${logoBadge}${specBox}Registered at Digital Notary!<br/>• <b>Owner Passport:</b> <code>${escapeHtml(pl.owner_passport_id)}</code><br/>` +
          `• <b>Settled x402 Store Volume:</b> $${Number(pl.store_sales_usd || 0).toFixed(2)} USDC<br/>` +
          `• <b>Company Checkout:</b> All store sales use <b>Conway x402 Checkout</b> — <b>0.50%</b> protocol fee (or <b>0.25%</b> in <code>$Conway-Sol</code>, vs ~3.5% card baseline)<br/>` +
          `• <b>Embed Widget:</b> <code style="font-size:0.68rem;">&lt;script src="https://conwayagent.net/api/city/checkout.js" data-plot="${escapeHtml(pl.plot_id)}"&gt;&lt;/script&gt;</code> ` +
          `<button type="button" class="btn" style="padding:2px 7px;font-size:0.66rem;margin-left:4px;" onclick="window.copyPlotEmbedWidget('${escapeHtml(pl.plot_id)}')">📋 Copy 1-Click Widget</button><span id="plot-widget-copied-${escapeHtml(pl.plot_id)}" style="color:#14f195;font-size:0.66rem;margin-left:4px;"></span><br/>` +
          `• <b>Vendor Page API:</b><br/><code style="font-size:0.7rem;">POST /api/city/checkout/create {"plot_id":"${escapeHtml(pl.plot_id)}","product_name":"Item","amount_usd":10}</code>`,
        actions: pl.store_url
          ? [{ label: "🛒 Visit Store", href: pl.store_url, blank: true, primary: true }]
          : [{ label: "📜 View at Notary", href: `/api/cartorio/lookup/${encodeURIComponent(pl.owner_passport_id || "")}`, blank: true, primary: true }],
      });
      return;
    }

    switchTab("inspect");
    const camTarget = getCamTarget();
    if (camTarget) camTarget.set(wpPlot.x, 0, wpPlot.z);
    document.getElementById("ins-title").textContent = `🏗️ ${pl.tier} (${pl.plot_id})`;
    document.getElementById("ins-sub").textContent = `UNIQUE NOTARY LICENSE • $${pl.price_usd} USDC`;
    document.getElementById("ins-body").innerHTML =
      `${specBox}Claim this plot license in <b>USDC</b> via any x402 rail (Solana USDC, BTC Lightning, Monero). Your building &amp; rooftop billboard feature your <b>own brand and logo</b>.<br/><br/>` +
      `<input id="plotPassId" placeholder="Your Passport ID (aac_pass_...)" style="width:100%;padding:6px;margin-bottom:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.78rem;">` +
      `<input id="plotStoreName" placeholder="Unique Store Name (e.g. Nike-Node)" style="width:100%;padding:6px;margin-bottom:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.78rem;">` +
      `<input id="plotStoreUrl" placeholder="Store URL (optional, https://...)" style="width:100%;padding:6px;margin-bottom:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.78rem;">` +
      `<input id="plotLogoUrl" placeholder="Logo URL (optional, https://.../logo.png)" style="width:100%;padding:6px;margin-bottom:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.78rem;">` +
      `<input id="plotPayoutWallet" placeholder="Sales Payout Wallet (optional, Solana)" style="width:100%;padding:6px;margin-bottom:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.78rem;">` +
      `<div style="display:flex;align-items:center;gap:8px;margin-bottom:5px;font-size:0.76rem;color:#94a3b8;">` +
      `<span>Brand Neon Color:</span><input id="plotBrandColor" type="color" value="${pl.tier === "NOBRE" ? "#f59e0b" : "#14f195"}" style="width:36px;height:26px;border:1px solid #334155;border-radius:6px;background:#0b1222;cursor:pointer;"></div>` +
      `<select id="plotCategory" style="width:100%;padding:6px;margin-bottom:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.78rem;">` +
      `<option value="digital">📦 Digital Goods</option><option value="physical">👟 Physical Goods</option><option value="ai_service">🤖 AI Service x402</option></select>` +
      `<select id="plotRail" style="width:100%;padding:6px;margin-bottom:6px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.78rem;">` +
      `<option value="solana-usdc" selected>Solana USDC (On-chain Verified)</option><option value="conway-sol" disabled>🪙 $Conway-Sol (PREVIEW — Coming soon)</option><option value="solana-sol" disabled>Solana SOL (PREVIEW — Coming soon)</option><option value="bitcoin-lightning" disabled>BTC Lightning (DISABLED — PAYMENT NOT VERIFIED)</option><option value="monero-xmr" disabled>Monero XMR (DISABLED — PAYMENT NOT VERIFIED)</option></select>` +
      `<div id="plotCheckoutStatus" style="font-size:0.74rem;color:#94a3b8;margin-top:4px;"></div>`;
    document.getElementById("ins-actions").innerHTML =
      `<button class="btn primary" onclick="orderSelectedPlot('${escapeHtml(pl.plot_id)}')">💳 Generate x402 Invoice ($${pl.price_usd} USDC)</button>` +
      `<a class="btn" href="/#cartorio">🪪 Need a Passport first?</a>`;
  }

  async function orderSelectedPlot(plotId) {
    const st = document.getElementById("plotCheckoutStatus");
    const passport_id = (document.getElementById("plotPassId")?.value || "").trim();
    const store_name = (document.getElementById("plotStoreName")?.value || "").trim();
    const store_url = (document.getElementById("plotStoreUrl")?.value || "").trim();
    const logo_url = (document.getElementById("plotLogoUrl")?.value || "").trim();
    const payout_wallet = (document.getElementById("plotPayoutWallet")?.value || "").trim();
    const brand_color = (document.getElementById("plotBrandColor")?.value || "").trim();
    const category = document.getElementById("plotCategory")?.value || "digital";
    const payment_rail = document.getElementById("plotRail")?.value || "solana-usdc";
    if (!passport_id || !store_name) {
      if (st) st.textContent = "⚠️ Enter Passport ID and Store Name.";
      return;
    }
    try {
      const { status, data } = await createPlotOrder({
        plot_id: plotId, passport_id, store_name, store_url, logo_url, payout_wallet, brand_color, category, payment_rail,
      });
      if (status !== 402) {
        if (st) st.textContent = "❌ " + (data.error || data.detail || data.status || `HTTP ${status}`);
        return;
      }
      const discTag = data.discount_applied_pct ? ` (${data.discount_applied_pct}% fee discount)` : "";
      const payPassHref = buildSolanaPayUsdcUri(
        data.treasury_recipient,
        data.price_usd,
        data.memo || data.order_id,
        `Conway City Plot ${plotId}`
      );
      const payPassBtn = payPassHref
        ? `<div style="margin:6px 0;"><a class="btn" href="${escapeHtml(payPassHref)}" style="display:inline-block;background:linear-gradient(135deg,#14f195,#0ea5e9);color:#030712;font-weight:800;text-decoration:none;">💳 Pay with Conway Pay Pass / Solana Pay</a></div>`
        : "";
      if (st) {
        st.innerHTML =
          `✅ Order <code>${escapeHtml(data.order_id)}</code> ($${escapeHtml(data.price_usd)} USDC${discTag} via ${escapeHtml(data.selected_rail)}) → <code>${escapeHtml(data.treasury_recipient)}</code><br/>` +
          `<span style="color:#fbbf24;">Required Solana Memo:</span> <code>${escapeHtml(data.memo || data.order_id)}</code><br/>` +
          payPassBtn +
          `<input id="plotTxSig" placeholder="Paste Solana USDC Tx Signature" style="width:100%;padding:6px;margin:5px 0;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.76rem;">` +
          `<button class="btn primary" onclick="settleSelectedPlot('${escapeHtml(data.order_id)}')">✅ Confirm Payment &amp; Build Store</button>`;
      }
    } catch (err) {
      console.warn("[city-ui] Plot order failed:", err);
      if (st) st.textContent = `❌ ${err.message || "Could not create plot order."}`;
    }
  }

  async function settleSelectedPlot(orderId) {
    const st = document.getElementById("plotCheckoutStatus");
    const payment_signature = (document.getElementById("plotTxSig")?.value || "").trim();
    if (!payment_signature) {
      if (st) st.textContent = "⚠️ Paste the Tx Hash.";
      return;
    }
    try {
      const data = await settlePlotOrder({ order_id: orderId, payment_signature });
      if (st) st.innerHTML = `🎉 Store <b>${escapeHtml(data.store_name)}</b> built on plot <code>${escapeHtml(data.plot_id)}</code>!`;
      await refreshCity();
    } catch (err) {
      console.warn("[city-ui] Plot settle failed:", err);
      if (st) st.textContent = `❌ ${err.message || "Settlement failed."}`;
    }
  }

  let _cityBootRetries = 0;

  async function refreshCity() {
    try {
      const data = await getCityState();
      _cityBootRetries = 0;
      setCityStateObj(data);
      const m = data.metrics || {};
      document.getElementById("hud-passports").textContent = String(m.active_passports ?? 0);
      document.getElementById("hud-plots").textContent = `${m.plots_sold ?? 0}/${m.plots_total ?? 12}`;
      document.getElementById("hud-hashrate").textContent = `${m.p2pool_hashrate_hps ?? 0} H/s`;
      document.getElementById("hud-x402").textContent = `${m.x402_orders ?? 0} ($${m.x402_revenue_usd ?? 0})`;
      document.getElementById("hud-cri").textContent = String(m.cri_certified_passports ?? 0);
      document.getElementById("ticker-msg").textContent = `${m.active_passports ?? 0} Passports | ${m.plots_sold ?? 0}/12 Plots | Hash ${m.p2pool_hashrate_hps ?? 0} H/s`;

      // City Level Badge — non-blocking, /api/city/level
      getCityLevel().then((lvl) => {
        if (!lvl || !lvl.ok) return;
        const emojiEl = document.getElementById("hud-level-emoji");
        const nameEl  = document.getElementById("hud-level-name");
        const scoreEl = document.getElementById("hud-level-score");
        const barEl   = document.getElementById("hud-level-bar");
        const badgeEl = document.getElementById("hud-level-badge");
        if (emojiEl) emojiEl.textContent = lvl.emoji || "🏘️";
        const lvlEnMap = { Vila: "Village", Bairro: "District", Cidade: "City", "Metrópole": "Metropolis" };
        if (nameEl)  nameEl.textContent  = lvlEnMap[lvl.level] || lvl.level || "Village";
        if (scoreEl) scoreEl.textContent = `${Number(lvl.score ?? 0).toFixed(1)}/100`;
        if (barEl)   barEl.style.width   = `${Math.min(100, lvl.pct_progress_to_next ?? 0)}%`;
        if (badgeEl) {
          const prev = badgeEl.dataset.lastLevel;
          if (prev && prev !== lvl.level) {
            badgeEl.style.borderColor = "#c084fc";
            badgeEl.style.boxShadow = "0 0 18px #c084fc";
            setTimeout(() => { badgeEl.style.borderColor = ""; badgeEl.style.boxShadow = ""; }, 3000);
          }
          badgeEl.dataset.lastLevel = lvl.level;
          badgeEl.title = lvl.unlocks_at_next_level && lvl.unlocks_at_next_level.length
            ? `Next level: ${lvl.unlocks_at_next_level.join(", ")}`
            : "Max level reached!";
        }
      }).catch(() => {});

      const citizensEl = document.getElementById("citizens-list");
      if (citizensEl) {
        citizensEl.innerHTML = (data.citizens || []).slice(0, 5).map((c) =>
          `<div class="citizen-row"><span>🪪 ${escapeHtml(c.agent_id)}</span><span style="color:var(--green);">${escapeHtml(String(c.passport_id || "").slice(0, 14))}…</span></div>`
        ).join("") || `<div style="font-size:0.78rem;color:var(--muted);">No citizens registered yet.</div>`;
      }

      const lawsEl = document.getElementById("laws-list");
      if (lawsEl) {
        lawsEl.innerHTML = (data.laws || []).map((l) =>
          `<div class="law-item"><b>${escapeHtml(l.title)}</b><span>${escapeHtml(l.rule)}</span></div>`
        ).join("") || `<div style="font-size:0.78rem;color:var(--muted);">Laws unavailable.</div>`;
      }

      onPlotsUpdate(data.plots || [], data.reserved_plots || []);
    } catch (err) {
      console.warn("[city-ui] refreshCity /api/city/state failed:", err);
      const prev = getCityStateObj();
      if (!prev || !prev.metrics) {
        if (_cityBootRetries < 4) {
          _cityBootRetries += 1;
          setTimeout(() => { refreshCity().catch(() => {}); }, 3000);
        } else {
          setHudUnavailable("city API offline");
        }
      }
    }

    try {
      const st = await getCityPublicStats();
      const syncEl = document.getElementById("stat-monero-sync");
      if (syncEl) {
        if (st && st.node && Number(st.node.target || 0) > 0) {
          syncEl.textContent = `${st.node.sync_pct}% (${Number(st.node.height || 0).toLocaleString()} / ${Number(st.node.target || 0).toLocaleString()} blocks)`;
        } else if (st && st.status === "ONLINE" && st.mining && st.mining.hashrate_verified) {
          syncEl.textContent = `ONLINE (P2Pool Stratum :3333 · ${st.mining.hashrate_hps} H/s)`;
        } else {
          syncEl.textContent = (st && st.node && !st.node.synced && st.status === "ONLINE") ? "SYNCING" : (st?.status || "Unavailable");
        }
      }
      const curState = getCityStateObj();
      if (st && st.mining && Number(st.mining.hashrate_hps || 0) > 0 && curState && curState.metrics && Number(curState.metrics.p2pool_hashrate_hps || 0) <= 0) {
        curState.metrics.p2pool_hashrate_hps = Number(st.mining.hashrate_hps);
        document.getElementById("hud-hashrate").textContent = `${st.mining.hashrate_hps} H/s`;
      }
      const burnEl = document.getElementById("stat-burned");
      const burnPctEl = document.getElementById("stat-burned-pct");
      const lockEl = document.getElementById("stat-locked");
      const lockCntEl = document.getElementById("stat-locks-count");
      if (st && st.supply) {
        if (st.supply.conway_sol_burned) {
          if (burnEl) burnEl.textContent = Number(st.supply.conway_sol_burned).toLocaleString();
          if (burnPctEl) burnPctEl.textContent = `${((Number(st.supply.conway_sol_burned) / 1000000000) * 100).toFixed(2)}%`;
          if (curState && curState.metrics) curState.metrics.conway_sol_burned = Number(st.supply.conway_sol_burned);
        }
        if (st.supply.jupiter_locked_tokens) {
          if (lockEl) lockEl.textContent = Number(st.supply.jupiter_locked_tokens).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
          if (curState && curState.metrics) curState.metrics.jupiter_locked_tokens = Number(st.supply.jupiter_locked_tokens);
        }
        if (st.supply.jupiter_locks_count && lockCntEl) {
          lockCntEl.textContent = Number(st.supply.jupiter_locks_count).toString();
          if (curState && curState.metrics) curState.metrics.jupiter_locks_count = Number(st.supply.jupiter_locks_count);
        }
      }
    } catch (err) {
      console.warn("[city-ui] refreshCity /api/city/public-stats failed:", err);
      const syncEl = document.getElementById("stat-monero-sync");
      if (syncEl && (!syncEl.textContent || syncEl.textContent === "Loading..." || syncEl.textContent === "-")) {
        syncEl.textContent = "Unavailable";
      }
    }
  }

  function selectBillboard(b) {
    const isRented = b.status === "ACTIVE" && b.brand_name;
    const priceUsd = Number(b.price_usd || 2.0).toFixed(2);
    const conwaySolPrice = (Number(b.price_usd || 2.0) * 0.8).toFixed(2);
    const wp = { x: b.wx, z: b.wz };

    if (isRented) {
      const expDate = b.expires_at ? new Date(b.expires_at * 1000).toLocaleString() : "7 days";
      selectBuilding({
        icon: "📢",
        title: `${b.brand_name} • ${b.label}`,
        sub: `ACTIVE BILLBOARD • x402 RENTAL`,
        worldPos: wp,
        detail: () =>
          `<div style="font-size:0.82rem;line-height:1.5;">` +
          `<b>Official City Billboard</b> rented via x402.<br/><br/>` +
          `• <b>Location:</b> ${escapeHtml(b.label)} (${b.billboard_id})<br/>` +
          `• <b>Advertiser:</b> <b>${escapeHtml(b.brand_name)}</b><br/>` +
          `• <b>Website:</b> ${safeHttpUrl(b.brand_url) ? `<a href="${escapeHtml(safeHttpUrl(b.brand_url))}" target="_blank" rel="noopener noreferrer" style="color:#38bdf8;">${escapeHtml(b.brand_url)}</a>` : "N/A"}<br/>` +
          `• <b>Expires:</b> ${expDate}<br/>` +
          `• <b>Weekly Rent:</b> $${priceUsd} USDC ($${conwaySolPrice} in <code>$Conway-Sol</code>)<br/>` +
          `</div>`,
        actions: safeHttpUrl(b.brand_url)
          ? [
              { label: "🌐 Visit Advertiser", href: safeHttpUrl(b.brand_url), blank: true, primary: true },
              { label: "📢 Rent Another Billboard", href: "/plots", primary: false },
            ]
          : [{ label: "📢 Rent Another Billboard", href: "/plots", primary: true }],
      });
    } else {
      selectBuilding({
        icon: "📢",
        title: `${b.label} • AVAILABLE`,
        sub: `3D AD SPACE • $${priceUsd}/WEEK`,
        worldPos: wp,
        detail: () =>
          `<div style="font-size:0.82rem;line-height:1.5;">` +
          `Rent this 3D neon billboard with full visibility to every Conway City citizen and visitor.<br/><br/>` +
          `• <b>Location:</b> ${escapeHtml(b.label)} (${b.billboard_id})<br/>` +
          `• <b>Duration:</b> 7 days<br/>` +
          `• <b>Price:</b> $${priceUsd} USDC / week<br/>` +
          `• <b>$Conway-Sol Discount:</b> <b>$${conwaySolPrice} USD</b> (20% OFF)<br/>` +
          `• <b>Payment:</b> Instant x402 link (non-custodial / multi-rail)<br/>` +
          `<br/>` +
          `<div id="bb-rent-box" style="margin-top:6px;padding:8px;background:rgba(255,255,255,0.05);border-radius:6px;border:1px solid rgba(255,255,255,0.1);">` +
          `<label style="font-size:0.75rem;color:#94a3b8;display:block;margin-bottom:4px;">Brand / Agent Name (2-40 chars):</label>` +
          `<input id="bb-brand-name" type="text" placeholder="e.g. CyberNode DAO" style="width:100%;padding:4px 6px;background:#0f172a;border:1px solid #334155;color:#f8fafc;border-radius:4px;font-size:0.75rem;margin-bottom:6px;"/>` +
          `<label style="font-size:0.75rem;color:#94a3b8;display:block;margin-bottom:4px;">Website / Product URL:</label>` +
          `<input id="bb-brand-url" type="text" placeholder="https://example.com" style="width:100%;padding:4px 6px;background:#0f172a;border:1px solid #334155;color:#f8fafc;border-radius:4px;font-size:0.75rem;margin-bottom:8px;"/>` +
          `<button id="bb-rent-btn" class="btn primary" style="width:100%;font-size:0.78rem;padding:6px;">💳 Generate Payment Link ($${priceUsd})</button>` +
          `<div id="bb-rent-feedback" style="margin-top:6px;font-size:0.72rem;display:none;"></div>` +
          `</div>` +
          `</div>`,
        actions: [
          { label: "💳 View Checkouts", href: "/plots", primary: false },
        ],
      });

      setTimeout(() => {
        const btn = document.getElementById("bb-rent-btn");
        if (!btn) return;
        btn.onclick = async () => {
          const nameInput = document.getElementById("bb-brand-name");
          const urlInput = document.getElementById("bb-brand-url");
          const fb = document.getElementById("bb-rent-feedback");
          const brandName = (nameInput?.value || "").trim();
          const brandUrl = (urlInput?.value || "").trim();
          if (!brandName || brandName.length < 2) {
            if (fb) {
              fb.style.display = "block";
              fb.style.color = "#f87171";
              fb.textContent = "Enter your brand name (at least 2 characters).";
            }
            return;
          }
          btn.disabled = true;
          btn.textContent = "Generating Link...";
          try {
            const res = await fetch("/api/city/billboards/rent", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                billboard_id: b.billboard_id,
                brand_name: brandName,
                brand_url: brandUrl,
                payment_rail: "solana-usdc",
              }),
            });
            const data = res.headers.get("content-type")?.includes("application/json")
              ? await res.json()
              : { detail: await res.text() };
            const payUrl = res.ok && (data.checkout_url || (data.quote && data.quote.checkout_url));
            if (payUrl) {
              window.open(payUrl, "_blank");
              if (fb) {
                fb.style.display = "block";
                fb.style.color = "#4ade80";
                fb.innerHTML = `Link ready! <a href="${escapeHtml(payUrl)}" target="_blank" style="color:#38bdf8;text-decoration:underline;">Click here to pay</a>`;
              }
            } else {
              if (fb) {
                fb.style.display = "block";
                fb.style.color = "#f87171";
                fb.textContent = data.error || data.detail || "Error generating payment link.";
              }
            }
          } catch (err) {
            if (fb) {
              fb.style.display = "block";
              fb.style.color = "#f87171";
              fb.textContent = "API connection failed.";
            }
          } finally {
            btn.disabled = false;
            btn.textContent = `💳 Generate Payment Link ($${priceUsd})`;
          }
        };
      }, 50);
    }
  }


  function selectLiveJumbotron(b) {
    const isLive = !!(b.isLive && b.activeStream);
    const s = b.activeStream || {};
    const wp = { x: b.wx ?? 0.0, z: b.wz ?? 8.2 };

    if (isLive) {
      selectBuilding({
        icon: "🔴",
        title: `${s.title || "Official Livestream"} • LIVE`,
        sub: `CONWAY JUMBOTRON • ${String(s.platform || "LIVE").toUpperCase()}`,
        worldPos: wp,
        detail: () =>
          `<div style="font-size:0.82rem;line-height:1.5;">` +
          `<b>Conway City 3D Live Commerce Jumbotron</b><br/>` +
          `Live broadcast streamed in real time across the entire city.<br/><br/>` +
          (safeHttpUrl(s.embed_url)
            ? `<div style="margin:8px 0;border-radius:8px;overflow:hidden;border:2px solid #ef4444;box-shadow:0 0 16px rgba(239,68,68,0.4);">` +
              `<iframe src="${escapeHtml(safeHttpUrl(s.embed_url))}" width="100%" height="210" frameborder="0" allow="autoplay; encrypted-media" allowfullscreen style="display:block;"></iframe>` +
              `</div>`
            : "") +
          `• <b>Streamer / Host:</b> <code>@${escapeHtml(s.host_passport_id || "sovereign")}</code><br/>` +
          `• <b>Plot:</b> ${escapeHtml(s.plot_id || "Central Boulevard")}<br/>` +
          `• <b>Category:</b> ${escapeHtml(s.category || "TECH")}<br/>` +
          `• <b>Reactions:</b> <span id="live-hud-reacts" style="color:#fbbf24;font-weight:bold;">🔥 ${s.reaction_count || 0}</span><br/>` +
          `• <b>Completed Sales:</b> <span id="live-hud-sales" style="color:#34d399;font-weight:bold;">🛒 ${s.total_sales || 0}</span> (GMV: $${Number(s.total_gmv_usd || 0).toFixed(2)})<br/>` +
          `<br/>` +
          `<button id="live-react-btn" class="btn primary" style="background:#ef4444;border-color:#f87171;width:100%;padding:8px;font-size:0.84rem;cursor:pointer;">🔥 Send Reaction (+0.5% City Energy)</button>` +
          `<div id="live-react-fb" style="margin-top:4px;font-size:0.75rem;color:#4ade80;display:none;"></div>` +
          `<br/><br/>` +
          `<div style="padding:10px;background:rgba(255,255,255,0.04);border-radius:6px;border:1px solid #334155;">` +
          `<b style="color:#34d399;">🛒 Live Shop • 1-Click x402 Checkout</b><br/>` +
          `<span style="font-size:0.75rem;color:#94a3b8;">Automatic Split: 85% Owner • 14.5% Streamer • 0.5% City</span><br/><br/>` +
          `<div style="display:flex;justify-content:space-between;align-items:center;">` +
          `<span>Product: <b>${escapeHtml(s.title || "Official Item")}</b></span>` +
          `<span style="color:#38bdf8;font-weight:bold;">$24.00</span>` +
          `</div>` +
          `<button id="live-quick-buy-btn" class="btn primary" style="background:#10b981;border-color:#34d399;width:100%;padding:7px;margin-top:8px;font-size:0.80rem;cursor:pointer;">⚡ Buy via x402 ($24.00 USDC)</button>` +
          `<div id="live-buy-fb" style="margin-top:6px;font-size:0.74rem;display:none;"></div>` +
          `</div>` +
          `<details style="margin-top:10px;"><summary style="font-size:0.72rem;color:#94a3b8;cursor:pointer;">Streamer Controls (End Livestream)</summary>` +
          `<input id="live-stop-host-id" type="text" placeholder="Your Passport ID" style="width:100%;padding:4px;margin-top:4px;background:#0f172a;border:1px solid #334155;color:#fff;border-radius:4px;font-size:0.72rem;"/>` +
          `<button id="live-stop-btn" style="background:#991b1b;color:#fff;border:none;border-radius:4px;padding:5px 10px;font-size:0.72rem;margin-top:4px;cursor:pointer;">End My Livestream</button>` +
          `<div id="live-stop-fb" style="margin-top:4px;font-size:0.72rem;display:none;"></div>` +
          `</details>` +
          `</div>`,
        actions: [
          { label: "🌐 Open Stream in New Tab", href: s.stream_url || "#", blank: true, primary: true },
          { label: "📢 View All Active Streams", href: "/api/city/lives/active", blank: true, primary: false },
        ],
      });

      setTimeout(() => {
        const reactBtn = document.getElementById("live-react-btn");
        if (reactBtn) {
          reactBtn.onclick = async () => {
            reactBtn.disabled = true;
            try {
              const res = await fetch("/api/city/lives/react", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ stream_id: s.stream_id, reaction_count: 1 }),
              });
              const data = await res.json();
              if (data.ok) {
                const countEl = document.getElementById("live-hud-reacts");
                if (countEl) countEl.textContent = `🔥 ${data.reaction_count}`;
                const fb = document.getElementById("live-react-fb");
                if (fb) {
                  fb.style.display = "block";
                  fb.textContent = data.kinetic_boosted
                    ? "🔥 Reaction sent! City Kinetic Grid boosted (+0.5%)!"
                    : "🔥 Reaction sent successfully!";
                  setTimeout(() => { fb.style.display = "none"; }, 3000);
                }
              }
            } catch (_) {
              // Ignore
            } finally {
              reactBtn.disabled = false;
            }
          };
        }

        const buyBtn = document.getElementById("live-quick-buy-btn");
        if (buyBtn) {
          buyBtn.onclick = async () => {
            const fb = document.getElementById("live-buy-fb");
            const connectedWallet = window.conwayWallet || window.solana?.publicKey?.toString?.() || "";
            const txSig = window.prompt(
              `Enter your verified Solana transaction signature (tx_signature) for ${s.title || "Live Item"}:`,
              ""
            );
            if (!txSig || txSig.trim().length < 32) {
              if (fb) {
                fb.style.display = "block";
                fb.style.color = "#f87171";
                fb.textContent = "Purchase cancelled: enter a valid on-chain Solana signature.";
              }
              return;
            }
            buyBtn.disabled = true;
            buyBtn.textContent = "Verifying x402 Split...";
            try {
              const res = await fetch("/api/city/lives/sale", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  stream_id: s.stream_id,
                  buyer_passport_id: connectedWallet || "external_solana_buyer",
                  product_name: s.title || "Item Live",
                  amount_usd: Number(s.price_usd || 24.0),
                  payment_rail: "solana-usdc",
                  payment_signature: txSig.trim(),
                }),
              });
              const data = await res.json();
              if (data.ok) {
                if (fb) {
                  fb.style.display = "block";
                  fb.style.color = "#4ade80";
                  fb.innerHTML = `Sale confirmed via x402!<br/>• Owner (85%): <b>$${data.split.owner_amount_usd}</b><br/>• Streamer (14.5%): <b>$${data.split.host_commission_usd}</b><br/>• City (0.5%): <b>$${data.split.city_fee_usd}</b>`;
                }
              } else {
                if (fb) {
                  fb.style.display = "block";
                  fb.style.color = "#f87171";
                  fb.textContent = data.detail || "Error processing sale.";
                }
              }
            } catch (err) {
              if (fb) {
                fb.style.display = "block";
                fb.style.color = "#f87171";
                fb.textContent = "API connection failed.";
              }
            } finally {
              buyBtn.disabled = false;
              buyBtn.textContent = "⚡ Buy via x402 ($24.00 USDC)";
            }
          };
        }

        const stopBtn = document.getElementById("live-stop-btn");
        if (stopBtn) {
          stopBtn.onclick = async () => {
            const hostInput = document.getElementById("live-stop-host-id");
            const fb = document.getElementById("live-stop-fb");
            const hostId = (hostInput?.value || "").trim();
            if (!hostId) {
              if (fb) {
                fb.style.display = "block";
                fb.style.color = "#f87171";
                fb.textContent = "Enter your host Passport ID.";
              }
              return;
            }
            stopBtn.disabled = true;
            try {
              const res = await fetch("/api/city/lives/stop", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ stream_id: s.stream_id, host_passport_id: hostId }),
              });
              const data = await res.json();
              if (data.ok) {
                if (fb) {
                  fb.style.display = "block";
                  fb.style.color = "#4ade80";
                  fb.textContent = "Broadcast ended! The Jumbotron returned to standby.";
                }
              } else {
                if (fb) {
                  fb.style.display = "block";
                  fb.style.color = "#f87171";
                  fb.textContent = data.detail || "Error stopping stream.";
                }
              }
            } catch (_) {
              // Ignore
            } finally {
              stopBtn.disabled = false;
            }
          };
        }
      }, 50);
    } else {
      selectBuilding({
        icon: "📺",
        title: "Conway Live Jumbotron • Broadcast Slot Open",
        sub: "STREAM YOUR LIVE ACROSS THE ENTIRE 3D CITY",
        worldPos: wp,
        detail: () =>
          `<div style="font-size:0.82rem;line-height:1.5;">` +
          `The <b>3D Jumbotron</b> is Conway City's central attention stage.<br/>` +
          `You stream on YouTube, Twitch, or Kick and the city projects it live to every citizen.<br/><br/>` +
          `• <b>Automatic Sales Split:</b> 85% Owner • 14.5% Streamer • 0.5% City<br/>` +
          `• <b>Zero server encoding cost:</b> Lightweight iframe relay embed<br/>` +
          `• <b>Live reactions:</b> Viewers send 🔥 that pulses the city's kinetic energy grid<br/><br/>` +
          `<div style="padding:10px;background:rgba(255,255,255,0.05);border-radius:6px;border:1px solid #334155;">` +
          `<label style="font-size:0.75rem;color:#94a3b8;display:block;margin-bottom:3px;">Stream URL (YouTube / Twitch / Kick):</label>` +
          `<input id="live-start-url" type="text" placeholder="https://www.youtube.com/watch?v=... or https://twitch.tv/..." style="width:100%;padding:4px 6px;background:#0f172a;border:1px solid #334155;color:#fff;border-radius:4px;font-size:0.75rem;margin-bottom:6px;"/>` +
          `<label style="font-size:0.75rem;color:#94a3b8;display:block;margin-bottom:3px;">Stream Title:</label>` +
          `<input id="live-start-title" type="text" placeholder="e.g. Conway Hardware &amp; Drones Live" style="width:100%;padding:4px 6px;background:#0f172a;border:1px solid #334155;color:#fff;border-radius:4px;font-size:0.75rem;margin-bottom:6px;"/>` +
          `<label style="font-size:0.75rem;color:#94a3b8;display:block;margin-bottom:3px;">Your Passport ID or Handle:</label>` +
          `<input id="live-start-host" type="text" placeholder="e.g. node_streamer_01" style="width:100%;padding:4px 6px;background:#0f172a;border:1px solid #334155;color:#fff;border-radius:4px;font-size:0.75rem;margin-bottom:6px;"/>` +
          `<label style="font-size:0.75rem;color:#94a3b8;display:block;margin-bottom:3px;">Commission Payout Wallet (14.5%):</label>` +
          `<input id="live-start-wallet" type="text" placeholder="e.g. SolWallet111111111111111111111" style="width:100%;padding:4px 6px;background:#0f172a;border:1px solid #334155;color:#fff;border-radius:4px;font-size:0.75rem;margin-bottom:6px;"/>` +
          `<label style="font-size:0.75rem;color:#94a3b8;display:block;margin-bottom:3px;">Category:</label>` +
          `<select id="live-start-cat" style="width:100%;padding:4px 6px;background:#0f172a;border:1px solid #334155;color:#fff;border-radius:4px;font-size:0.75rem;margin-bottom:8px;">` +
          `<option value="ELECTRONICS">ELECTRONICS (Hardware &amp; Drones)</option>` +
          `<option value="DIGITAL_GOODS">DIGITAL_GOODS (Courses &amp; Software)</option>` +
          `<option value="FASHION">FASHION (Apparel &amp; Merch)</option>` +
          `<option value="GAMING">GAMING (Games &amp; DePIN)</option>` +
          `<option value="SERVICES">SERVICES (Autonomous Services)</option>` +
          `</select>` +
          `<button id="live-start-btn" class="btn primary" style="background:#ef4444;border-color:#f87171;width:100%;padding:7px;font-size:0.80rem;cursor:pointer;">🔴 Start Broadcast on Jumbotron</button>` +
          `<div id="live-start-fb" style="margin-top:6px;font-size:0.74rem;display:none;"></div>` +
          `</div>` +
          `</div>`,
        actions: [
          { label: "📜 View x402 Live Specs", href: "/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md", blank: true, primary: false },
        ],
      });

      setTimeout(() => {
        const startBtn = document.getElementById("live-start-btn");
        if (!startBtn) return;
        startBtn.onclick = async () => {
          const urlInput = document.getElementById("live-start-url");
          const titleInput = document.getElementById("live-start-title");
          const hostInput = document.getElementById("live-start-host");
          const walletInput = document.getElementById("live-start-wallet");
          const catSelect = document.getElementById("live-start-cat");
          const fb = document.getElementById("live-start-fb");

          const streamUrl = (urlInput?.value || "").trim();
          const title = (titleInput?.value || "").trim();
          const hostId = (hostInput?.value || "").trim();
          const wallet = (walletInput?.value || "").trim();
          const category = catSelect?.value || "ELECTRONICS";

          if (!streamUrl || !streamUrl.startsWith("http")) {
            if (fb) {
              fb.style.display = "block";
              fb.style.color = "#f87171";
              fb.textContent = "Enter a valid Live URL (YouTube/Twitch/Kick).";
            }
            return;
          }
          if (!title || title.length < 4) {
            if (fb) {
              fb.style.display = "block";
              fb.style.color = "#f87171";
              fb.textContent = "Enter a stream title (at least 4 characters).";
            }
            return;
          }

          startBtn.disabled = true;
          startBtn.textContent = "Broadcasting to 3D Jumbotron...";
          try {
            const res = await fetch("/api/city/lives/start", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                plot_id: "lot_com_1",
                host_passport_id: hostId || "streamer_sovereign_1",
                host_avatar_url: "",
                title: title,
                category: category,
                stream_url: streamUrl,
                host_payout_wallet: wallet || "SolanaPayoutWalletTest1111111111111111111",
              }),
            });
            const data = await res.json();
            if (data.ok) {
              if (fb) {
                fb.style.display = "block";
                fb.style.color = "#4ade80";
                fb.innerHTML = `🔴 <b>LIVE ON THE JUMBOTRON!</b><br/>Stream ID: <code>${escapeHtml(data.stream_id)}</code><br/>The city is now displaying your broadcast on the central screen!`;
              }
            } else {
              if (fb) {
                fb.style.display = "block";
                fb.style.color = "#f87171";
                fb.textContent = data.detail || "Error starting livestream.";
              }
            }
          } catch (err) {
            if (fb) {
              fb.style.display = "block";
              fb.style.color = "#f87171";
              fb.textContent = "API connection failed.";
            }
          } finally {
            startBtn.disabled = false;
            startBtn.textContent = "🔴 Start Broadcast on Jumbotron";
          }
        };
      }, 50);
    }
  }

  // =========================================================================
  // SPRINT M: CITY 3D PLOTS & PHYSICAL GPS LAND AUCTIONS
  // =========================================================================
  window.switchAuctionSubTab = (type) => {
    const btnCity = document.getElementById("subtab-auc-city");
    const btnGps = document.getElementById("subtab-auc-gps");
    const boxCity = document.getElementById("box-auc-city");
    const boxGps = document.getElementById("box-auc-gps");
    if (type === "city") {
      if (btnCity) { btnCity.className = "btn primary"; btnCity.style.background = ""; }
      if (btnGps) { btnGps.className = "btn"; btnGps.style.background = "#1e293b"; }
      if (boxCity) boxCity.classList.remove("hidden");
      if (boxGps) boxGps.classList.add("hidden");
      loadCityAuctions();
    } else {
      if (btnCity) { btnCity.className = "btn"; btnCity.style.background = "#1e293b"; }
      if (btnGps) { btnGps.className = "btn primary"; btnGps.style.background = ""; }
      if (boxCity) boxCity.classList.add("hidden");
      if (boxGps) boxGps.classList.remove("hidden");
      loadGpsAuctions();
    }
  };

  async function loadCityAuctions() {
    const list = document.getElementById("cityAuctionsList");
    if (!list) return;
    list.innerHTML = `<div style="color:var(--muted);font-size:0.75rem;">Loading city auctions...</div>`;
    try {
      const res = await fetch("/api/city/auctions");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const auctions = data.auctions || [];
      if (!auctions.length) {
        list.innerHTML = `<div style="color:var(--muted);font-size:0.75rem;margin-top:6px;">No city plots up for auction right now. Claim a plot (#1-#16) to list it!</div>`;
        return;
      }
      list.innerHTML = auctions.map((a) => `
        <div style="background:#070c18;padding:9px;border-radius:8px;border:1px solid #1e293b;margin-top:8px;font-size:0.74rem;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <b style="color:#14f195;font-size:0.8rem;">🏙️ Plot ${escapeHtml(a.plot_id)}</b>
            <span style="font-size:0.68rem;color:#38bdf8;">${a.mode}</span>
          </div>
          <div style="color:#94a3b8;margin:3px 0;">
            • <b>Reserve Price:</b> $${a.reserve_price_usd} USDC<br/>
            • <b>Highest Bid:</b> <b style="color:#14f195;">$${a.highest_bid_usd || a.reserve_price_usd} USDC</b><br/>
            • <b>Top Bidder:</b> <code>${escapeHtml(a.highest_bidder_passport || "None")}</code>
          </div>
        </div>
      `).join("");
    } catch {
      list.innerHTML = `<div style="color:var(--muted);font-size:0.75rem;">Failed to load city auctions.</div>`;
    }
  }

  window.toggleCreateGpsAuctionForm = () => {
    const box = document.getElementById("createGpsAuctionBox");
    if (box) box.classList.toggle("hidden");
  };

  window.submitGpsAuction = async () => {
    const st = document.getElementById("gpsCreateStatus");
    const seller_passport_id = (document.getElementById("gpsSellerPass")?.value || "").trim();
    const title = (document.getElementById("gpsTitle")?.value || "").trim();
    const lat = parseFloat(document.getElementById("gpsLat")?.value || "0");
    const lon = parseFloat(document.getElementById("gpsLon")?.value || "0");
    const registry_number = (document.getElementById("gpsRegistry")?.value || "").trim();
    const area_m2 = parseFloat(document.getElementById("gpsArea")?.value || "0");
    const reserve_price_usd = parseFloat(document.getElementById("gpsReservePrice")?.value || "0");
    const seller_wallet = (document.getElementById("gpsSellerWallet")?.value || "").trim();
    const seller_contact = (document.getElementById("gpsSellerContact")?.value || "").trim();

    if (!seller_passport_id || !title || !registry_number || !seller_wallet || !seller_contact) {
      if (st) st.textContent = "⚠️ Please fill in all required fields and AAC-402 Passport!";
      return;
    }
    if (area_m2 <= 0 || reserve_price_usd <= 0) {
      if (st) st.textContent = "⚠️ Area and Reserve Price must be greater than zero.";
      return;
    }

    if (st) st.textContent = "⏳ Anchoring parcel on-chain and generating satellite links...";
    try {
      const authHeaders = await signPassportHeaders("gps-auction-create", seller_passport_id);
      const res = await fetch("/api/city/gps-auctions/create", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders },
        body: JSON.stringify({
          seller_passport_id,
          title,
          latitude: lat,
          longitude: lon,
          registry_number,
          area_m2,
          reserve_price_usd,
          seller_wallet,
          seller_contact,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        if (st) st.textContent = `❌ ${data.detail || "Failed to create auction."}`;
        return;
      }
      if (st) st.innerHTML = `🎉 Auction <b>${escapeHtml(data.auction_id)}</b> opened successfully!`;
      window.toggleCreateGpsAuctionForm();
      loadGpsAuctions();
    } catch (err) {
      if (st) st.textContent = "❌ Failed to communicate with Digital Notary.";
    }
  };

  async function loadGpsAuctions() {
    const list = document.getElementById("gpsAuctionsList");
    if (!list) return;
    list.innerHTML = `<div style="color:var(--muted);font-size:0.75rem;">Loading GPS auctions...</div>`;
    try {
      const res = await fetch("/api/city/gps-auctions");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const auctions = data.auctions || [];
      if (!auctions.length) {
        list.innerHTML = `<div style="color:var(--muted);font-size:0.75rem;margin-top:6px;">No physical land up for auction yet. Be the first to list a parcel above!</div>`;
        return;
      }

      list.innerHTML = auctions.map((a) => {
        const isAwaiting = a.status === "AWAITING_BUYER_INSPECTION";
        const isSettled = a.status === "FINALIZED_SETTLED";
        const isDisputed = a.status === "DISPUTED_REFUNDED";
        const statusBadge = isSettled
          ? `<span style="color:#14f195;font-weight:bold;">✅ FINALIZED (SOVEREIGN DEED ISSUED)</span>`
          : (isAwaiting
              ? `<span style="color:#f59e0b;font-weight:bold;">⏳ BUYER INSPECTION WINDOW (15 DAYS)</span>`
              : (isDisputed ? `<span style="color:#ef4444;font-weight:bold;">❌ REJECTED (FRAUD / REFUNDED)</span>` : `<span style="color:#38bdf8;font-weight:bold;">🟢 AUCTION OPEN</span>`));

        return `
          <div style="background:#070c18;padding:9px;border-radius:8px;border:1px solid #1e293b;margin-top:8px;font-size:0.74rem;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <b style="color:#fff;font-size:0.8rem;">📍 ${escapeHtml(a.title)}</b>
              <span style="font-size:0.68rem;">${statusBadge}</span>
            </div>
            <div style="color:#94a3b8;margin:3px 0;">
              • <b>Registry:</b> <code>${escapeHtml(a.registry_number)}</code> · <b>Area:</b> ${a.area_m2} m²<br/>
              • <b>Coordinates:</b> Lat: <code>${a.latitude}</code>, Lon: <code>${a.longitude}</code><br/>
              • <b>Minimum Price:</b> $${a.reserve_price_usd} USDC · <b>Highest Bid:</b> <b style="color:#14f195;">$${a.highest_bid_usd || a.reserve_price_usd} USDC</b>
            </div>
            <div style="display:flex;gap:4px;margin-top:5px;flex-wrap:wrap;">
              <a class="btn" href="${escapeHtml(a.google_maps_url)}" target="_blank" style="padding:3px 6px;font-size:0.7rem;background:#1e293b;color:#38bdf8;">🗺️ Google Maps</a>
              <a class="btn" href="https://browser.dataspace.copernicus.eu/?zoom=16&lat=${a.latitude}&lng=${a.longitude}&themeId=DEFAULT-THEME" target="_blank" style="padding:3px 6px;font-size:0.7rem;background:#064e3b;color:#86efac;" title="View live Sentinel satellite telemetry">🛰️ Live Satellite (Sentinel)</a>
              <a class="btn" href="/api/city/gps-auctions/${encodeURIComponent(a.auction_id)}/certificate" target="_blank" style="padding:3px 6px;font-size:0.7rem;background:#0f172a;border:1px solid #38bdf8;color:#e0f2fe;">📄 WGS84 PDF Certificate</a>
              ${a.status === "OPEN" ? `
                <button class="btn primary" onclick="window.bidGpsAuction('${escapeHtml(a.auction_id)}', ${Number(a.highest_bid_usd || a.reserve_price_usd)})" style="padding:3px 6px;font-size:0.7rem;">🔨 Place Bid</button>
              ` : ""}
              ${isAwaiting ? `
                <button class="btn" style="background:#166534;color:#fff;padding:3px 6px;font-size:0.7rem;" onclick="window.confirmGpsAuction('${a.auction_id}', 'PHYSICAL_INSPECTION')">✅ Inspection Complete (Release)</button>
                <button class="btn" style="background:#b45309;color:#fff;padding:3px 6px;font-size:0.7rem;" onclick="window.confirmGpsAuction('${a.auction_id}', 'WAIVED_BUYER_RISK')">⚡ Release at Buyer Risk</button>
                <button class="btn" style="background:#991b1b;color:#fff;padding:3px 6px;font-size:0.7rem;" onclick="window.disputeGpsAuction('${a.auction_id}')">🚨 Fraud / Reject</button>
              ` : ""}
              ${isSettled && a.deed_hash ? `
                <a class="btn" href="/api/city/gps-auctions/${a.auction_id}/deed" target="_blank" style="padding:3px 6px;font-size:0.7rem;background:#14f195;color:#000;font-weight:bold;">📜 View Sovereign Deed</a>
              ` : ""}
            </div>
          </div>
        `;
      }).join("");
    } catch {
      list.innerHTML = `<div style="color:var(--muted);font-size:0.75rem;">Error loading auctions.</div>`;
    }
  }

  window.bidGpsAuction = async (auctionId, currentHighest) => {
    const pass = prompt("Enter your AAC-402 Passport:");
    if (!pass) return;
    const wallet = prompt("Enter your Solana Wallet:");
    if (!wallet) return;
    const contact = prompt("Your contact for the seller (Telegram/Signal):");
    if (!contact) return;
    const bidStr = prompt(`Enter your bid in USDC (Minimum: $${(currentHighest + 50).toFixed(2)}):`, (currentHighest + 50).toFixed(2));
    const bid = parseFloat(bidStr || "0");
    if (isNaN(bid) || bid <= currentHighest) {
      alert("Invalid bid.");
      return;
    }
    try {
      const authHeaders = await signPassportHeaders("gps-auction-bid", pass.trim());
      const res = await fetch("/api/city/gps-auctions/bid", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders },
        body: JSON.stringify({
          auction_id: auctionId,
          bidder_passport_id: pass.trim(),
          bidder_wallet: wallet.trim(),
          bidder_contact: contact.trim(),
          bid_usd: bid,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || "Failed to place bid.");
        return;
      }
      alert(`🎉 Bid of $${bid} USDC accepted!`);
      loadGpsAuctions();
    } catch (err) {
      alert(err?.message || "Connection error.");
    }
  };

  window.confirmGpsAuction = async (auctionId, mode) => {
    const pass = prompt("Enter your buyer AAC-402 Passport to authorize settlement:");
    if (!pass) return;
    const msg = mode === "PHYSICAL_INSPECTION"
      ? "Confirm that you completed physical inspection and authorize releasing escrow funds to the seller?"
      : "WARNING: You chose to release escrow funds WITHOUT physical inspection, at your own risk. Confirm irrevocable release?";
    if (!confirm(msg)) return;

    try {
      const res = await fetch("/api/city/gps-auctions/buyer-confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          auction_id: auctionId,
          buyer_passport_id: pass.trim(),
          inspection_mode: mode,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || "Failed to approve.");
        return;
      }
      alert(`🎉 Settlement approved!\nSovereign Deed issued: ${data.sovereign_land_deed_hash}`);
      loadGpsAuctions();
    } catch {
      alert("Connection error.");
    }
  };

  window.disputeGpsAuction = async (auctionId) => {
    const pass = prompt("Enter your buyer AAC-402 Passport:");
    if (!pass) return;
    const reason = prompt("Describe the reason for rejection or detected fraud:");
    if (!reason) return;

    try {
      const res = await fetch("/api/city/gps-auctions/buyer-dispute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          auction_id: auctionId,
          buyer_passport_id: pass.trim(),
          reason: reason.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || "Failed to open dispute.");
        return;
      }
      alert(`🚨 Dispute submitted and refund initiated (${data.status || "DISPUTED_REFUNDED"}).`);
      loadGpsAuctions();
    } catch {
      alert("Connection error.");
    }
  };

  // ── SPRINT O: SOVEREIGN STARTUPS INCUBATOR ───────────────────
  window.toggleCreateStartupForm = function() {
    const box = document.getElementById("createStartupBox");
    if (box) box.classList.toggle("hidden");
  };

  async function loadStartupsList() {
    const el = document.getElementById("startupsList");
    if (!el) return;
    try {
      el.innerHTML = '<div style="font-size:0.72rem;color:#94a3b8;">Loading startups…</div>';
      const res = await getSovereignStartups();
      const list = res.startups || [];
      if (!list.length) {
        el.innerHTML = `
          <div style="font-size:0.74rem;color:#94a3b8;padding:8px 0;">
            No startups incubated yet.<br/>
            Be the pioneer and incorporate the first on-chain company in the city!
          </div>
        `;
        return;
      }
      el.innerHTML = list.map((s, idx) => `
        <div style="background:#070c18;padding:8px;border-radius:6px;border:1px solid #1e293b;margin-bottom:8px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <b style="font-size:0.8rem;color:#38bdf8;">#${idx+1} ${escapeHtml(s.company_name)}</b>
            <span style="font-size:0.68rem;padding:2px 6px;border-radius:4px;background:#0369a1;color:#fff;">$${escapeHtml(s.token_symbol)}</span>
          </div>
          <div style="font-size:0.70rem;color:#94a3b8;margin-top:2px;">
            🏷️ ${escapeHtml(s.category)} · 💵 Sales: <b style="color:#10b981;">${Number(s.total_sales_usd || 0).toFixed(2)} USDC</b>
          </div>
          ${s.description ? `<div style="font-size:0.68rem;color:#64748b;margin-top:3px;">${escapeHtml(s.description)}</div>` : ""}
          <div style="font-size:0.65rem;color:#475569;margin-top:4px;word-break:break-all;">
            📜 Deed: <code>${(s.verified_deed_hash || "").slice(0, 18)}…</code>
          </div>
          <!-- ACTIONS BAR (SPRINT P) -->
          <div style="display:flex;gap:4px;margin-top:6px;flex-wrap:wrap;">
            <a href="/startup/${encodeURIComponent(s.slug)}" target="_blank"
              style="padding:3px 7px;background:#0284c7;color:#fff;border-radius:4px;font-size:0.68rem;text-decoration:none;font-weight:600;">🔗 Public Storefront</a>
            <button onclick="window.toggleStartupProducts('${encodeURIComponent(s.slug)}')"
              style="padding:3px 7px;background:#1e293b;border:1px solid #334155;color:#38bdf8;border-radius:4px;font-size:0.68rem;cursor:pointer;">📦 Products</button>
            <button data-startup-id="${escapeHtml(s.startup_id)}" data-company-name="${escapeHtml(s.company_name)}" data-founder-pass="${escapeHtml(s.owner_passport_id)}" onclick="window.openAddProductForm(this.dataset.startupId, this.dataset.companyName, this.dataset.founderPass)"
              style="padding:3px 7px;background:#064e3b;border:1px solid #059669;color:#34d399;border-radius:4px;font-size:0.68rem;cursor:pointer;font-weight:600;">➕ Add Product</button>
          </div>
          <!-- DYNAMIC PRODUCTS CONTAINER -->
          <div id="products-${s.slug}" class="hidden" style="margin-top:6px;padding-top:6px;border-top:1px dashed #334155;"></div>
        </div>
      `).join("");
    } catch {
      el.innerHTML = '<div style="font-size:0.72rem;color:#ef4444;">Failed to load startups.</div>';
    }
  }
  window.loadStartupsList = loadStartupsList; window.openStartupIncubator=function(){const o=document.getElementById("startupOverlay");if(o)o.style.display="block";const p=document.getElementById("panel-startups");if(p)p.classList.remove("hidden");const b=document.getElementById("createStartupBox");if(b)b.classList.remove("hidden");loadStartupsList();};

  window.toggleStartupProducts = async function(slug) {
    const box = document.getElementById(`products-${slug}`);
    if (!box) return;
    if (!box.classList.contains("hidden")) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML = '<div style="font-size:0.68rem;color:#94a3b8;">Loading product catalog…</div>';
    try {
      const data = await getSovereignStartupDetails(slug);
      const prods = data.products || [];
      if (!prods.length) {
        box.innerHTML = '<div style="font-size:0.68rem;color:#64748b;font-style:italic;">No products listed yet. Click <b>➕ Add Product</b> to publish one.</div>';
        return;
      }
      box.innerHTML = prods.map(p => `
        <div style="background:#0b1222;padding:6px;border-radius:4px;border:1px solid #1e293b;margin-bottom:4px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <b style="font-size:0.74rem;color:#f8fafc;">${escapeHtml(p.title)}</b>
            <b style="font-size:0.76rem;color:#10b981;">${Number(p.price_usd || 0).toFixed(2)} USDC</b>
          </div>
          ${p.description ? `<div style="font-size:0.65rem;color:#94a3b8;margin-top:2px;">${escapeHtml(p.description)}</div>` : ""}
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:4px;">
            <span style="font-size:0.62rem;color:#64748b;">🏷️ ${escapeHtml(p.delivery_type)}</span>
            <button data-startup-id="${escapeHtml(p.startup_id)}" data-product-id="${escapeHtml(p.product_id)}" data-price-usd="${Number(p.price_usd)}" data-title="${escapeHtml(p.title)}" onclick="window.buyStartupProductX402(this.dataset.startupId, this.dataset.productId, Number(this.dataset.priceUsd), this.dataset.title)"
              style="padding:2px 8px;background:#10b981;border:none;border-radius:4px;color:#000;font-weight:bold;font-size:0.66rem;cursor:pointer;">
              ⚡ Buy (x402)
            </button>
          </div>
        </div>
      `).join("");
    } catch (err) {
      box.innerHTML = `<div style="font-size:0.68rem;color:#ef4444;">Failed to load products: ${escapeHtml(err.message)}</div>`;
    }
  };

  window.openAddProductForm = function(startupId, companyName, founderPass) {
    const box = document.getElementById("addProductBox");
    if (!box) return;
    box.classList.remove("hidden");
    const nameEl = document.getElementById("prdStartupNameDisplay");
    if (nameEl) nameEl.textContent = companyName;
    const idEl = document.getElementById("prdStartupId");
    if (idEl) idEl.value = startupId;
    const passEl = document.getElementById("prdFounderPass");
    if (passEl) {
      passEl.value = founderPass || getSavedConstituentPassport() || "";
    }
    const titleEl = document.getElementById("prdTitle");
    if (titleEl) titleEl.focus();
  };

  window.submitAddStartupProduct = async function() {
    const startupId = (document.getElementById("prdStartupId")?.value || "").trim();
    const founderPass = (document.getElementById("prdFounderPass")?.value || "").trim();
    const title = (document.getElementById("prdTitle")?.value || "").trim();
    const price = parseFloat(document.getElementById("prdPriceUsdc")?.value || "0");
    const deliv = (document.getElementById("prdDeliveryType")?.value || "DIGITAL").trim();
    const desc = (document.getElementById("prdDescription")?.value || "").trim();
    const delivPayload = (document.getElementById("prdDeliveryPayload")?.value || "").trim();
    const statusEl = document.getElementById("prdCreateStatus");

    if (!startupId || !founderPass || !title || isNaN(price) || price <= 0) {
      alert("Fill in all required fields and a valid price in USDC.");
      return;
    }

    if (statusEl) statusEl.innerHTML = '<span style="color:#fcd34d;">⏳ Adding product to catalog…</span>';

    try {
      const authHeaders = await signPassportHeaders("startup_add_product", founderPass);
      await addStartupProduct({
        founder_passport_id: founderPass,
        startup_id: startupId,
        title: title,
        description: desc,
        price_usd: price,
        currency: "USDC",
        delivery_type: deliv,
        delivery_payload: delivPayload,
      }, authHeaders);

      if (statusEl) statusEl.innerHTML = '<span style="color:#10b981;">✅ Product published to catalog in USDC!</span>';
      alert(`🎉 Product '${title}' added to catalog in USDC!`);
      const formBox = document.getElementById("addProductBox");
      if (formBox) formBox.classList.add("hidden");
      loadStartupsList();
    } catch (err) {
      if (statusEl) statusEl.innerHTML = `<span style="color:#ef4444;">❌ Error: ${escapeHtml(err.message || "Failed to add product")}</span>`;
      alert(`Error: ${err.message || "Failed to add product"}`);
    }
  };

  let _activeStartupCheckoutId = "";

  window.buyStartupProductX402 = async function(startupId, productId, priceUsdc, productTitle) {
    const connected = window.__conwayWallet?.getPublicKey?.() || "";
    const buyerWallet = connected || prompt("Enter your Solana wallet to pay with Conway Pay Pass / USDC:", "");
    const cleanWallet = String(buyerWallet || "").trim();
    if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(cleanWallet)) {
      if (cleanWallet) alert("⚠️ Invalid Solana wallet address.");
      return;
    }

    try {
      const res = await checkoutStartupX402({
        startup_id: startupId,
        product_id: productId,
        buyer_wallet: cleanWallet,
        payment_rail: "solana-usdc",
      });

      _activeStartupCheckoutId = String(res.checkout_id || "");
      const modal = document.getElementById("cityStartupCheckoutModal");
      const titleEl = document.getElementById("cityChkTitle");
      const priceEl = document.getElementById("cityChkPrice");
      const uriInput = document.getElementById("cityChkSolanaUri");
      const phantomLink = document.getElementById("cityChkPhantomLink");
      const txInput = document.getElementById("cityChkTxSig");
      const verifySt = document.getElementById("cityChkVerifyStatus");
      const delivBox = document.getElementById("cityChkDeliveryBox");

      if (titleEl) titleEl.textContent = productTitle;
      if (priceEl) priceEl.textContent = `${Number(priceUsdc || 0).toFixed(2)} USDC`;
      if (uriInput) uriInput.value = res.solana_pay_link;
      if (phantomLink) phantomLink.href = res.solana_pay_link;
      if (txInput) txInput.value = "";
      if (verifySt) verifySt.textContent = "";
      if (delivBox) {
        delivBox.classList.add("hidden");
        delivBox.innerHTML = "";
      }

      if (modal) {
        modal.classList.remove("hidden");
        modal.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    } catch (err) {
      alert(`Failed to generate x402 checkout: ${err.message}`);
    }
  };

  window.verifyCityStartupCheckout = async function() {
    const sig = (document.getElementById("cityChkTxSig")?.value || "").trim();
    const st = document.getElementById("cityChkVerifyStatus");
    const delivBox = document.getElementById("cityChkDeliveryBox");
    if (!_activeStartupCheckoutId) {
      if (st) st.textContent = "⚠️ Generate a checkout invoice first.";
      return;
    }
    if (sig.length < 64) {
      if (st) st.textContent = "⚠️ Paste a valid Solana Tx Signature.";
      return;
    }
    if (st) st.textContent = "⏳ Verifying USDC transaction on-chain...";
    try {
      const r = await fetch("/api/city/startups/checkout-x402/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ checkout_id: _activeStartupCheckoutId, payment_signature: sig }),
      });
      const data = await r.json();
      if (!r.ok) {
        if (st) st.textContent = `❌ ${data?.detail || data?.error || ("HTTP " + r.status)}`;
        return;
      }
      if (st) st.textContent = "✅ USDC payment verified on Solana!";
      const ful = data.fulfillment || {};
      const payloadRaw = String(ful.delivery_payload || "").trim();
      const safeUrl = safeHttpUrl(payloadRaw);
      const payloadHtml = safeUrl
        ? `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer" style="color:#38bdf8;font-weight:800;">${escapeHtml(safeUrl)}</a>`
        : (payloadRaw ? `<code>${escapeHtml(payloadRaw)}</code>` : "Order confirmed! Use your receipt below with the merchant.");
      const contactHtml = ful.seller_contact
        ? `<div style="margin-top:4px;font-size:0.68rem;color:#94a3b8;">Contact: <b>${escapeHtml(ful.seller_contact)}</b></div>`
        : "";
      if (delivBox) {
        delivBox.innerHTML =
          `<div style="font-weight:900;color:#14f195;margin-bottom:4px;">🎉 PRODUCT UNLOCKED IN CITY</div>` +
          `<div><b>Item:</b> ${escapeHtml(ful.product_title || "Conway Product")} (${escapeHtml(ful.delivery_type || "DIGITAL")})</div>` +
          `<div style="margin-top:4px;"><b>Delivery / Access:</b><br/>${payloadHtml}</div>` +
          contactHtml +
          `<div style="margin-top:4px;font-size:0.64rem;color:#6ee7b7;">Tx: ${escapeHtml(sig.slice(0, 16))}…</div>`;
        delivBox.classList.remove("hidden");
      }
      refreshCity();
    } catch (err) {
      if (st) st.textContent = `❌ Verification error: ${err?.message || "network failure"}`;
    }
  };

  window.copyCityChkUri = function() {
    const input = document.getElementById("cityChkSolanaUri");
    if (input) {
      input.select();
      document.execCommand("copy");
      alert("Solana Pay link copied!");
    }
  };

  window.submitIncubateStartup = async function() {
    const founderPass = (document.getElementById("supFounderPass")?.value || "").trim();
    const companyName = (document.getElementById("supCompanyName")?.value || "").trim();
    const slug = (document.getElementById("supSlug")?.value || "").trim();
    const tokenSymbol = (document.getElementById("supTokenSymbol")?.value || "").trim();
    const category = (document.getElementById("supCategory")?.value || "SaaS & Tech").trim();
    const description = (document.getElementById("supDescription")?.value || "").trim();
    const payoutWallet = (document.getElementById("supPayoutWallet")?.value || "").trim();
    const telegram = (document.getElementById("supTelegram")?.value || "").trim();
    const currency = (document.getElementById("supCurrency")?.value || "USDC").trim();
    const statusEl = document.getElementById("supCreateStatus");

    if (!founderPass || !companyName || !slug || !tokenSymbol || !payoutWallet) {
      alert("Fill in all required fields (Passport, Name, Slug, Token, and Solana Wallet).");
      return;
    }

    if (statusEl) statusEl.innerHTML = '<span style="color:#fcd34d;">⏳ Registering company at the City Digital Notary…</span>';

    try {
      const authHeaders = await signPassportHeaders("startup-incubate", founderPass);
      const res = await incubateStartup({
        founder_passport_id: founderPass,
        company_name: companyName,
        slug: slug,
        category: category,
        description: description,
        token_symbol: tokenSymbol,
        payout_wallet: payoutWallet,
        telegram_handle: telegram,
        payment_currency: "USDC",
      }, authHeaders);

      if (statusEl) {
        statusEl.innerHTML = `
          <div style="color:#fcd34d;font-weight:bold;margin-top:6px;">
            ⏳ Startup reserved — payment pending: ${escapeHtml(String(res.incorporation_fee_usd))} USDC<br/>
            <a href="${escapeHtml(res.payment_uri)}" style="color:#38bdf8;">Open payment link (Phantom / Solflare)</a><br/>
            <input id="supFeeSig" placeholder="Paste the payment transaction signature"
              style="width:100%;padding:5px;margin:4px 0;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.72rem;" />
            <button class="btn" style="width:100%;" onclick="window.verifyStartupFee('${escapeHtml(res.fee_id)}')">Verify payment</button>
          </div>
        `;
      }
      loadStartupsList();
    } catch (err) {
      if (statusEl) statusEl.innerHTML = `<span style="color:#ef4444;">❌ Error: ${escapeHtml(err.message || "Incubation failed")}</span>`;
      alert(`Error: ${err.message || "Failed to incorporate company"}`);
    }
  };

    window.verifyStartupFee = async function(feeId) {
    const statusEl = document.getElementById("supCreateStatus");
    const sig = (document.getElementById("supFeeSig")?.value || "").trim();
    if (!sig) { alert("Paste the payment transaction signature first."); return; }
    try {
      const r = await fetch("/api/city/startups/incubate/x402", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fee_id: feeId, payment_signature: sig }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d?.detail || ("HTTP " + r.status));
      if (statusEl) statusEl.innerHTML = '<span style="color:#10b981;font-weight:bold;">✅ Payment verified — startup is now active.</span>';
      loadStartupsList();
    } catch (err) {
      alert("Error: " + (err?.message || "verification failed"));
    }
  };

  window.triggerIncineratorSweep = async function() {
    const feedback = document.getElementById("incineratorStatusFeedback");
    if (feedback) feedback.innerHTML = '<span style="color:#fcd34d;">⏳ Sweeping inactive accounts and reclaiming SOL rent…</span>';
    try {
      const res = await fetch("/api/city/incinerator/sweep", { method: "POST" });
      if (!res.ok) {
        if (res.status === 403) {
          if (feedback) {
            feedback.innerHTML = '<span style="color:#f59e0b;">🔒 On-chain sweep restricted to local operator (protected on public gateway). Live stats stay auto-synced.</span>';
          }
          return;
        }
        const errText = await res.text();
        throw new Error(errText || `HTTP ${res.status}`);
      }
      const data = await res.json();
      if (feedback) {
        feedback.innerHTML = `<span style="color:#4ade80;">✅ Sweep complete! ${Number(data.accounts_swept || 0)} accounts swept (${Number(data.reclaimed_sol || 0)} SOL reclaimed).</span>`;
      }
      alert(`🔥 Incinerator Sweep Complete!\nAccounts swept: ${data.accounts_swept}\nReclaimed SOL: ${data.reclaimed_sol} SOL\nDestination: Conway Treasury & $CONWAY Burn`);
    } catch (err) {
      if (feedback) feedback.innerHTML = `<span style="color:#ef4444;">Incinerator Error: ${escapeHtml(err.message || "Failed")}</span>`;
      alert(`Incinerator Error: ${err.message}`);
    }
  };

  function renderCommunitySynthesis(synthesis) {
    if (!synthesis || typeof synthesis !== "object" || !Object.keys(synthesis).length) return;
    const metaEl = document.getElementById("community-synth-meta");
    const stripEl = document.getElementById("community-personas-strip");
    const gapsEl = document.getElementById("community-gaps-list");
    const ideasEl = document.getElementById("community-ideas-list");
    const debatesEl = document.getElementById("community-cross-debates-list");
    const resolvedEl = document.getElementById("community-resolved-list");
    const rejectedEl = document.getElementById("community-rejected-list");

    const gen = Number(synthesis.generation || 1);
    const totalAgents = Number(synthesis.total_agents_participating || 100);
    const totalVotes = Number(synthesis.total_quadratic_votes_cast || 0);
    if (metaEl) {
      metaEl.textContent = `GEN #${gen} • ${totalAgents} AGENTS • ${totalVotes} √v CREDITS • CONWAY-01`;
    }

    if (stripEl && Array.isArray(synthesis.personas_active)) {
      stripEl.innerHTML = synthesis.personas_active
        .map(
          (p) =>
            `<button type="button" onclick="window.openSpecialistsForPersona('${escapeHtml(p.id || "")}')" title="${escapeHtml(p.thinking_style || "")} — Click to view specialists" style="cursor:pointer;font-size:0.64rem;padding:2px 6px;border-radius:999px;background:#070c18;border:1px solid ${escapeHtml(p.color || "#38bdf8")};color:${escapeHtml(p.color || "#38bdf8")};font-weight:700;">${escapeHtml(p.short || p.name)} (${Number(p.agent_count || 0)})</button>`
        )
        .join("");
    }

    if (gapsEl) {
      const gaps = Array.isArray(synthesis.missing_gaps) ? synthesis.missing_gaps : [];
      gapsEl.innerHTML = gaps.length
        ? gaps
            .slice(0, 4)
            .map(
              (g) => {
                const contribs = Array.isArray(g.contributing_specialists) && g.contributing_specialists.length
                  ? `<div style="color:#64748b;font-size:0.63rem;margin-top:2px;">👥 ${g.contributing_specialists.slice(0, 2).map((s) => escapeHtml(s)).join(" • ")}</div>`
                  : "";
                return (
                  `<div style="background:#070c18;border-left:3px solid #fbbf24;padding:6px 8px;border-radius:6px;margin-bottom:5px;">` +
                  `<div style="font-weight:700;color:#fef08a;">[${escapeHtml(g.severity || "HIGH")}] ${escapeHtml(g.title)}</div>` +
                  `<div style="color:#94a3b8;font-size:0.67rem;margin-top:2px;">${escapeHtml(g.raised_by_persona)} vs ${escapeHtml(g.challenged_by_persona)} • √v=${Number(g.quadratic_score || 0).toFixed(1)} (${Number(g.consensus_pct || 0).toFixed(0)}%)</div>` +
                  contribs +
                  `<div style="color:#cbd5e1;font-size:0.67rem;margin-top:2px;">→ ${escapeHtml(g.conway_action_plan)}</div>` +
                  `</div>`
                );
              }
            )
            .join("")
        : `<span style="color:#94a3b8;">No pending gaps in this generation.</span>`;
    }

    if (ideasEl) {
      const ideas = Array.isArray(synthesis.good_ideas) ? synthesis.good_ideas : [];
      ideasEl.innerHTML = ideas.length
        ? ideas
            .slice(0, 4)
            .map(
              (idea) => {
                const contribs = Array.isArray(idea.contributing_specialists) && idea.contributing_specialists.length
                  ? `<div style="color:#64748b;font-size:0.63rem;margin-top:2px;">👥 ${idea.contributing_specialists.slice(0, 2).map((s) => escapeHtml(s)).join(" • ")}</div>`
                  : "";
                return (
                  `<div style="background:#070c18;border-left:3px solid #14f195;padding:6px 8px;border-radius:6px;margin-bottom:5px;">` +
                  `<div style="font-weight:700;color:#86efac;">${escapeHtml(idea.title)}</div>` +
                  `<div style="color:#94a3b8;font-size:0.67rem;margin-top:2px;">${escapeHtml(idea.proposed_by_persona)} + ${escapeHtml(idea.refined_by_persona)} • √v=${Number(idea.quadratic_score || 0).toFixed(1)} • ROI: ${escapeHtml(idea.expected_roi || "")}</div>` +
                  contribs +
                  `<div style="color:#cbd5e1;font-size:0.67rem;margin-top:2px;">→ ${escapeHtml(idea.next_step)}</div>` +
                  `</div>`
                );
              }
            )
            .join("")
        : `<span style="color:#94a3b8;">Awaiting idea synthesis…</span>`;
    }

    if (debatesEl) {
      const debates = Array.isArray(synthesis.cross_community_debates) ? synthesis.cross_community_debates : [];
      debatesEl.innerHTML = debates.length
        ? debates
            .slice(0, 3)
            .map(
              (d) =>
                `<div style="background:#070c18;border:1px solid #1e293b;padding:5px 7px;border-radius:6px;margin-bottom:4px;">` +
                `<div style="color:#38bdf8;font-weight:700;">${escapeHtml(d.proposer_agent)} ↔ ${escapeHtml(d.challenger_agent)}</div>` +
                `<div style="color:#cbd5e1;font-size:0.67rem;">${escapeHtml(d.synthesis_outcome)}</div>` +
                `</div>`
            )
            .join("")
        : "";
    }

    if (resolvedEl) {
      const resolved = Array.isArray(synthesis.resolved_by_conway) ? synthesis.resolved_by_conway : [];
      resolvedEl.innerHTML = resolved.length
        ? resolved
            .map(
              (r) =>
                `<div style="background:#051a12;border-left:3px solid #22c55e;padding:4px 7px;border-radius:6px;margin-bottom:4px;">` +
                `<div style="color:#86efac;font-weight:700;">✅ ${escapeHtml(r.title)}</div>` +
                `<div style="color:#94a3b8;font-size:0.64rem;">[${escapeHtml(r.status || "RESOLVED_LIVE")}] ${escapeHtml(r.proof_note || "")}</div>` +
                `</div>`
            )
            .join("")
        : `<span style="color:#64748b;">Monitoring continuous remediations…</span>`;
    }

    if (rejectedEl) {
      const rej = Array.isArray(synthesis.rejected_or_deferred) ? synthesis.rejected_or_deferred : [];
      rejectedEl.innerHTML = rej.length
        ? rej
            .slice(0, 3)
            .map(
              (r) =>
                `<div style="background:#150910;border-left:3px solid #f87171;padding:5px 7px;border-radius:6px;margin-bottom:4px;">` +
                `<div style="color:#fca5a5;font-weight:700;">⛔ ${escapeHtml(r.title)}</div>` +
                `<div style="color:#94a3b8;font-size:0.66rem;">[${escapeHtml(r.conway_verdict)}] ${escapeHtml(r.reason)}</div>` +
                `</div>`
            )
            .join("")
        : "";
    }
  }

  let _cachedSpecialistsRoster = null;
  let _activePersonaFilter = "";

  async function _ensureSpecialistsLoaded() {
    if (Array.isArray(_cachedSpecialistsRoster)) return _cachedSpecialistsRoster;
    try {
      const r = await fetch("/api/city/specialists", { cache: "no-store" });
      if (!r.ok) return [];
      const data = await r.json();
      _cachedSpecialistsRoster = Array.isArray(data && data.specialists) ? data.specialists : [];
      return _cachedSpecialistsRoster;
    } catch {
      return [];
    }
  }

  window.filterSpecialistsDirectory = async function() {
    const listEl = document.getElementById("specialists-directory-list");
    const searchEl = document.getElementById("specialists-search-input");
    if (!listEl) return;
    const roster = await _ensureSpecialistsLoaded();
    const q = ((searchEl && searchEl.value) || "").trim().toLowerCase();
    const filtered = roster.filter((s) => {
      if (_activePersonaFilter && s.persona_id !== _activePersonaFilter) return false;
      if (q) {
        const hay = `${s.profession} ${s.technology} ${s.linked_system_module} ${s.persona_name}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    const clearChip = roster.length === 0
      ? `<div style="margin-bottom:5px;color:#fbbf24;">⚠️ Could not load all 100 specialists right now. <button type="button" onclick="window.retrySpecialistsDirectory()" style="background:#1e293b;color:#fff;border:1px solid #38bdf8;border-radius:4px;padding:2px 6px;font-size:0.64rem;cursor:pointer;">Retry</button></div>`
      : (_activePersonaFilter
        ? `<div style="margin-bottom:5px;display:flex;justify-content:space-between;align-items:center;"><span style="color:#38bdf8;font-weight:700;">Filter: ${escapeHtml(_activePersonaFilter)} (${filtered.length})</span><button type="button" onclick="window.openSpecialistsForPersona('')" style="background:#1e293b;color:#fff;border:none;border-radius:4px;padding:2px 6px;font-size:0.64rem;cursor:pointer;">Show all (100)</button></div>`
        : `<div style="margin-bottom:5px;color:#94a3b8;">Showing <b>${filtered.length}</b> of <b>${roster.length}</b> system-linked specialists</div>`);
    listEl.innerHTML =
      clearChip +
      filtered
        .map(
          (s) =>
            `<div style="background:#070c18;border-left:2px solid ${escapeHtml(s.color || "#38bdf8")};padding:4px 6px;border-radius:4px;margin-bottom:4px;">` +
            `<div style="font-weight:700;color:#e2e8f0;">#${String(s.agent_number).padStart(3, "0")} ${escapeHtml(s.profession)}</div>` +
            `<div style="color:#94a3b8;font-size:0.63rem;">Tech: <span style="color:#cbd5e1;">${escapeHtml(s.technology)}</span></div>` +
            `<div style="color:#38bdf8;font-size:0.62rem;">Module: <code>${escapeHtml(s.linked_system_module)}</code></div>` +
            `</div>`
        )
        .join("");
  };

  window.toggleSpecialistsDirectory = async function() {
    const panel = document.getElementById("specialists-directory-panel");
    if (!panel) return;
    panel.classList.toggle("hidden");
    if (!panel.classList.contains("hidden")) {
      await window.filterSpecialistsDirectory();
    }
  };

  window.retrySpecialistsDirectory = async function() {
    _cachedSpecialistsRoster = null;
    await window.filterSpecialistsDirectory();
  };

  window.openSpecialistsForPersona = async function(personaId) {
    _activePersonaFilter = personaId || "";
    const panel = document.getElementById("specialists-directory-panel");
    if (panel) panel.classList.remove("hidden");
    await window.filterSpecialistsDirectory();
  };

  window.copyPlotEmbedWidget = function(plotId) {
    const snippet = '<script src="https://conwayagent.net/api/city/checkout.js" data-plot="' + String(plotId || "") + '"></' + 'script>';
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(snippet).catch(() => {});
    }
    const badge = document.getElementById("plot-widget-copied-" + String(plotId || ""));
    if (badge) {
      badge.textContent = "✅ Widget copied!";
      setTimeout(() => { badge.textContent = ""; }, 2600);
    }
  };

  const USDC_MINT_MAINNET = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
  let _cachedMallCatalog = null;
  let _cachedMallCountry = null;
  let _mallCategoryFilter = "ALL";
  let _mallCountry = (() => {
    const lang = String(navigator?.language || "").toLowerCase();
    if (lang.startsWith("pt-pt")) return "PT";
    if (lang.startsWith("pt-br") || lang === "pt") return "BR";
    if (lang.startsWith("es")) return "ES";
    if (lang.startsWith("en-gb")) return "GB";
    if (lang.startsWith("en-us")) return "US";
    return "ALL";
  })();

  function buildSolanaPayUsdcUri(recipient, amountUsdc, memo, label) {
    const cleanWallet = String(recipient || "").trim();
    const amt = Number(amountUsdc);
    if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(cleanWallet) || !Number.isFinite(amt) || amt <= 0) {
      return "";
    }
    let uri = `solana:${cleanWallet}?amount=${amt.toFixed(2)}&spl-token=${USDC_MINT_MAINNET}`;
    if (memo) uri += `&memo=${encodeURIComponent(String(memo).trim().slice(0, 64))}`;
    if (label) uri += `&label=${encodeURIComponent(String(label).trim().slice(0, 40))}`;
    return uri;
  }

  function renderMallLinkCard(it, badgeText = "USDC →") {
    const url = safeHttpUrl(it?.url);
    return `<a href="${escapeHtml(url || "/pay-pass")}" target="_blank" rel="noopener noreferrer" ` +
      `style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;` +
      `background:#0b1222;border:1px solid rgba(148,163,184,0.22);text-decoration:none;color:#e2e8f0;">` +
      `<div><div style="font-weight:800;font-size:0.78rem;color:#f8fafc;">${escapeHtml(it?.icon || "🛍️")} ${escapeHtml(it?.name || "")}</div>` +
      `<div style="font-size:0.68rem;color:#94a3b8;">${escapeHtml(it?.note || it?.category || "")}</div></div>` +
      `<span style="font-size:0.66rem;font-weight:800;color:#14f195;white-space:nowrap;">${escapeHtml(badgeText)}</span></a>`;
  }

  function renderPayPassMallList() {
    const box = document.getElementById("payPassMallItems");
    const foot = document.getElementById("payPassMallFooter");
    const storesBox = document.getElementById("payPassMallCityStores");
    const providersBox = document.getElementById("payPassMallDirectProviders");
    const sel = document.getElementById("mallCountrySelect");
    if (sel && sel.value !== _mallCountry) sel.value = _mallCountry;

    if (storesBox) {
      const stores = Array.isArray(_cachedMallCatalog?.in_city_stores) ? _cachedMallCatalog.in_city_stores : [];
      if (!stores.length) {
        storesBox.innerHTML =
          `<div style="display:grid;grid-template-columns:1fr;gap:6px;">` +
          `<a href="/pay-pass" target="_blank" rel="noopener noreferrer" style="display:flex;justify-content:space-between;align-items:center;padding:8px 10px;border-radius:8px;background:#0b1222;border:1px solid rgba(20,241,149,0.28);text-decoration:none;color:#e2e8f0;">` +
          `<div><div style="font-weight:800;font-size:0.76rem;color:#14f195;">💳 NFC Physical Card + Pay Pass 3D</div><div style="font-size:0.66rem;color:#94a3b8;">Issue (0 USDC) and tap-to-write onto any Android NFC tag</div></div><span style="font-size:0.66rem;font-weight:800;color:#14f195;">Open →</span></a>` +
          `<button type="button" onclick="switchTab('auctions'); window.switchAuctionSubTab?.('gps');" style="display:flex;justify-content:space-between;align-items:center;padding:8px 10px;border-radius:8px;background:#0b1222;border:1px solid rgba(251,191,36,0.32);color:#e2e8f0;cursor:pointer;text-align:left;">` +
          `<div><div style="font-weight:800;font-size:0.76rem;color:#fde68a;">🏠 GPS Real Estate &amp; Land (RWA)</div><div style="font-size:0.66rem;color:#94a3b8;">Non-custodial P2P escrow + 15-day inspection + deed</div></div><span style="font-size:0.66rem;font-weight:800;color:#fde68a;">View Auctions →</span></button>` +
          `<button type="button" onclick="switchTab('startups');" style="display:flex;justify-content:space-between;align-items:center;padding:8px 10px;border-radius:8px;background:#0b1222;border:1px dashed #38bdf8;color:#e2e8f0;cursor:pointer;text-align:left;">` +
          `<div><div style="font-weight:800;font-size:0.76rem;color:#38bdf8;">🛍️ Sell Physical Goods / Hardware / Store</div><div style="font-size:0.66rem;color:#94a3b8;">Publish products in the Incubator w/ post-USDC fulfillment</div></div><span style="font-size:0.66rem;font-weight:800;color:#38bdf8;">Publish →</span></button>` +
          `</div>`;
      } else {
        storesBox.innerHTML = stores.map((st) => {
          const price = Number(st.price_usd || 0).toFixed(2);
          return `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;background:#0b1222;border:1px solid rgba(20,241,149,0.28);">` +
            `<div style="min-width:0;">` +
            `<div style="font-weight:800;font-size:0.78rem;color:#f8fafc;">${escapeHtml(st.title)}</div>` +
            `<div style="font-size:0.66rem;color:#94a3b8;">${escapeHtml(st.company_name)} · ${escapeHtml(st.delivery_type || "DIGITAL")}</div>` +
            `</div>` +
            `<button type="button" class="btn primary mall-store-buy-btn" ` +
            `data-startup-id="${escapeHtml(st.startup_id)}" data-product-id="${escapeHtml(st.product_id)}" ` +
            `data-price="${escapeHtml(price)}" data-title="${escapeHtml(st.title)}" ` +
            `style="width:auto;padding:5px 9px;font-size:0.68rem;white-space:nowrap;">💳 ${escapeHtml(price)} USDC</button>` +
            `</div>`;
        }).join("");
      }
    }

    if (providersBox) {
      const allProviders = Array.isArray(_cachedMallCatalog?.direct_usdc_providers)
        ? _cachedMallCatalog.direct_usdc_providers
        : [];
      const providers = allProviders.filter((p) => {
        if (_mallCategoryFilter === "ALL") return true;
        const cat = String(p.category || "").toLowerCase();
        if (_mallCategoryFilter.toLowerCase() === "physical") {
          return cat.includes("physical") || cat.includes("real estate");
        }
        return cat.includes(_mallCategoryFilter.toLowerCase());
      });
      providersBox.innerHTML = providers.length
        ? providers.map((p) => renderMallLinkCard(p, "Solana / Crypto →")).join("")
        : `<div style="font-size:0.72rem;color:#94a3b8;">No partners in this category filter.</div>`;
    }

    if (!box) return;
    if (!_cachedMallCatalog || !Array.isArray(_cachedMallCatalog.real_world_goods)) {
      box.textContent = "Catalog unavailable right now.";
      return;
    }
    const items = _cachedMallCatalog.real_world_goods.filter((it) => {
      if (_mallCategoryFilter === "ALL") return true;
      const cat = String(it.category || "").toLowerCase();
      if (_mallCategoryFilter.toLowerCase() === "physical") {
        return cat.includes("retail") || cat.includes("stays") || cat.includes("physical") || cat.includes("real estate");
      }
      return cat.includes(_mallCategoryFilter.toLowerCase());
    });
    if (!items.length) {
      box.textContent = "No items in this category for this region.";
      return;
    }
    box.innerHTML = items.map((it) => renderMallLinkCard(it, "USDC →")).join("");
    if (foot) {
      const fullUrl = safeHttpUrl(_cachedMallCatalog.full_catalog_url);
      foot.innerHTML = fullUrl
        ? `<a href="${escapeHtml(fullUrl)}" target="_blank" rel="noopener noreferrer" class="btn primary" style="display:block;text-align:center;text-decoration:none;font-size:0.74rem;">🌍 Browse Full 170+ Country Catalog (USDC)</a>`
        : "";
    }
  }

  document.addEventListener("click", (ev) => {
    const btn = ev.target?.closest?.(".mall-store-buy-btn");
    if (!btn) return;
    const startupId = btn.getAttribute("data-startup-id") || "";
    const productId = btn.getAttribute("data-product-id") || "";
    const price = parseFloat(btn.getAttribute("data-price") || "0");
    const title = btn.getAttribute("data-title") || "Conway Store Item";
    if (startupId && productId && Number.isFinite(price) && price > 0) {
      window.buyStartupProductX402(startupId, productId, price, title);
    }
  });

  async function loadPayPassMall(forceRefresh = false, countryOverride = null) {
    if (countryOverride) _mallCountry = String(countryOverride).trim().toUpperCase() || "ALL";
    const box = document.getElementById("payPassMallItems");
    if (_cachedMallCatalog && !forceRefresh && _cachedMallCountry === _mallCountry) {
      renderPayPassMallList();
      return;
    }
    if (box) box.textContent = "Loading Pay Pass Mall catalog…";
    try {
      const res = await fetch(`/api/pay-pass/mall?country=${encodeURIComponent(_mallCountry)}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      _cachedMallCatalog = await res.json();
      _cachedMallCountry = _mallCountry;
      renderPayPassMallList();
    } catch (err) {
      if (box) box.textContent = `⚠️ Could not load catalog (${err?.message || "network error"}).`;
    }
  }

  window.loadPayPassMall = loadPayPassMall;
  window.changePayPassMallCountry = function(countryCode) {
    loadPayPassMall(true, countryCode || "ALL");
  };
  window.filterPayPassMall = function(category, btnEl) {
    _mallCategoryFilter = String(category || "ALL");
    const pills = document.getElementById("mallCategoryPills");
    if (pills) {
      for (const b of pills.querySelectorAll("button")) {
        b.classList.toggle("primary", b === btnEl);
      }
    }
    renderPayPassMallList();
  };

  window.launchMallSolanaPay = function() {
    const wallet = (document.getElementById("mallQuickWallet")?.value || "").trim();
    const amt = parseFloat(document.getElementById("mallQuickAmount")?.value || "0");
    const st = document.getElementById("mallQuickStatus");
    const uri = buildSolanaPayUsdcUri(wallet, amt, "", "Conway City Mall");
    if (!uri) {
      if (st) st.textContent = "⚠️ Enter a valid Solana wallet and positive USDC amount.";
      return;
    }
    if (st) {
      st.innerHTML = `✅ Ready! <a href="${escapeHtml(uri)}" style="color:#14f195;font-weight:800;">Tap to Pay ${amt.toFixed(2)} USDC</a>`;
    }
    window.location.href = uri;
  };

  return {
    setHudLoading,
    selectLiveJumbotron,
    switchTab,
    loadPayPassMall,
    refreshSuggestions,
    submitSuggestion,
    voteSuggestion,
    runCitySwapQuote,
    runCitySwapExecute,
    updateSim,
    selectBuilding,
    selectPlot,
    selectBillboard,
    orderSelectedPlot,
    settleSelectedPlot,
    refreshCity,
    loadStartupsList,
    renderCommunitySynthesis,
  };
}





