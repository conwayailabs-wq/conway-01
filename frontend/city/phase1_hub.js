/**
 * frontend/city/phase1_hub.js
 * Phase 1 — Dynamic Conway-01 City:
 *   1. Entry Selector ("I am an agent" / "I am human") with Conway-01 avatar (/static/conway_c01_avatar.webp)
 *   2. Central Plaza = Live Notary Vault (Pump.fun claims, 30/70 split, LP proofs on Solscan, pending USDC)
 *   3. Shop = Live Mint Verdict inside the city (paste mint, pay active USDC price / BOLT11, live funnel counter, inline report)
 *
 * Strict Invariants:
 *   - Single source of truth: /api/facts (+ /api/vault/status for tx ledger). Zero hardcoded numbers.
 *   - Stale-while-revalidate 20s cache; never blocks Three.js rendering.
 *   - Professional en-US copy everywhere. Currency strictly USDC (never USD).
 *   - Movement/visual pulses ONLY when real on-chain/funnel event counts increase.
 *   - Honest states: LIVE / BRIDGE_RECEIVING / PASSPORT OPEN / BETA / ROADMAP (native PQC = ROADMAP).
 */
import * as THREE from "three";

const SWR_TTL_MS = 60_000; /*RATE1 menos pedidos, sem 429*/
const _swrCache = new Map();

async function fetchSWR(url, ttlMs = SWR_TTL_MS) {
  const now = Date.now();
  const entry = _swrCache.get(url);
  if (entry && now - entry.ts < ttlMs) {
    return entry.data;
  }
  const doFetch = async () => {
    try {
      const res = await fetch(url, { headers: { Accept: "application/json" } });
      if (!res.ok) return entry ? entry.data : null;
      const data = await res.json();
      _swrCache.set(url, { ts: Date.now(), data });
      return data;
    } catch (_e) {
      return entry ? entry.data : null;
    }
  };
  if (entry) {
    doFetch();
    return entry.data;
  }
  return doFetch();
}

function escHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function shortAddr(addr) {
  const s = String(addr || "");
  if (s.length <= 14) return s;
  return `${s.slice(0, 6)}…${s.slice(-6)}`;
}

function injectStyles() {
  if (document.getElementById("conway-p1-styles")) return;
  const style = document.createElement("style");
  style.id = "conway-p1-styles";
  style.textContent = `
    .cp1-dock {
      position: fixed;
      left: 50%;
      bottom: 64px;
      transform: translateX(-50%);
      display: flex;
      gap: 6px;
      padding: 5px 8px;
      background: rgba(7, 11, 22, 0.90);
      border: 1px solid rgba(56, 189, 248, 0.35);
      border-radius: 999px;
      backdrop-filter: blur(12px);
      z-index: 28;
      box-shadow: 0 10px 30px rgba(0, 0, 0, 0.55);
      max-width: calc(100vw - 16px);
      overflow-x: auto;
    }
    @media (max-width: 980px) { .cp1-dock { display: none; } }
    .cp1-btn {
      min-height: 34px;
      padding: 5px 11px;
      border-radius: 999px;
      border: 1px solid rgba(148, 163, 184, 0.28);
      background: rgba(15, 23, 42, 0.92);
      color: #f8fafc;
      font-size: 0.76rem;
      font-weight: 700;
      cursor: pointer;
      white-space: nowrap;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: border-color 0.15s ease, background 0.15s ease;
    }
    .cp1-btn:hover, .cp1-btn:focus-visible {
      border-color: #14f195;
      background: rgba(20, 241, 149, 0.14);
      outline: none;
    }
    .cp1-btn-primary {
      border-color: rgba(20, 241, 149, 0.6);
      background: rgba(20, 241, 149, 0.14);
      color: #14f195;
    }
    .cp1-modal-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(3, 6, 13, 0.78);
      backdrop-filter: blur(8px);
      z-index: 80;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 16px;
    }
    .cp1-modal {
      width: 100%;
      max-width: 520px;
      max-height: 90dvh;
      overflow-y: auto;
      background: #090f1d;
      border: 1px solid rgba(56, 189, 248, 0.4);
      border-radius: 16px;
      padding: 20px;
      color: #f8fafc;
      box-shadow: 0 20px 50px rgba(0, 0, 0, 0.7);
    }
    .cp1-drawer {
      position: fixed;
      right: 12px;
      top: 68px;
      bottom: 76px;
      width: min(440px, calc(100vw - 24px));
      background: rgba(9, 15, 29, 0.97);
      border: 1px solid rgba(56, 189, 248, 0.4);
      border-radius: 14px;
      padding: 16px;
      overflow-y: auto;
      z-index: 70;
      color: #f8fafc;
      box-shadow: 0 18px 48px rgba(0, 0, 0, 0.65);
      display: none;
    }
    .cp1-drawer.open { display: block; }
    .cp1-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      padding: 7px 0;
      border-bottom: 1px solid rgba(148, 163, 184, 0.14);
      font-size: 0.86rem;
    }
    .cp1-badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.72rem;
      font-weight: 800;
      letter-spacing: 0.4px;
      border: 1px solid rgba(20, 241, 149, 0.5);
      background: rgba(20, 241, 149, 0.12);
      color: #14f195;
    }
    .cp1-badge-warn {
      border-color: rgba(245, 158, 11, 0.55);
      background: rgba(245, 158, 11, 0.14);
      color: #fbbf24;
    }
    .cp1-badge-muted {
      border-color: rgba(148, 163, 184, 0.45);
      background: rgba(148, 163, 184, 0.14);
      color: #cbd5e1;
    }
    .cp1-card {
      background: rgba(15, 23, 42, 0.88);
      border: 1px solid rgba(56, 189, 248, 0.22);
      border-radius: 10px;
      padding: 12px;
      margin-top: 10px;
    }
    .cp1-input {
      width: 100%;
      min-height: 44px;
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid rgba(56, 189, 248, 0.4);
      background: #03060d;
      color: #f8fafc;
      font-size: 0.9rem;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }
    .cp1-code {
      display: block;
      background: #03060d;
      border: 1px solid rgba(148, 163, 184, 0.22);
      border-radius: 8px;
      padding: 10px;
      font-size: 0.76rem;
      overflow-x: auto;
      white-space: pre-wrap;
      word-break: break-all;
      color: #a5f3fc;
      margin-top: 8px;
    }
    .cp1-link { color: #38bdf8; text-decoration: none; font-weight: 600; }
    .cp1-link:hover { text-decoration: underline; }
    .cp1-avatar {
      width: 72px;
      height: 96px;
      border-radius: 12px;
      object-fit: cover;
      border: 2px solid rgba(56, 189, 248, 0.55);
      flex-shrink: 0;
    }
    .cp1-stat-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
      margin-top: 10px;
    }
    .cp1-stat {
      background: rgba(3, 6, 13, 0.72);
      border: 1px solid rgba(56, 189, 248, 0.2);
      border-radius: 8px;
      padding: 8px;
      text-align: center;
    }
    .cp1-stat-num { font-size: 1.05rem; font-weight: 800; color: #14f195; }
    .cp1-stat-lbl { font-size: 0.72rem; color: #94a3b8; margin-top: 2px; }
  `;
  document.head.appendChild(style);
}

function buildPhase1ThreeLandmarks({ scene, clickables, openDrawer }) {
  const created = { vaultRing: null, shopRing: null };
  if (!scene || !THREE) return created;

  // 1. Central Plaza — Notary Vault Monument (x: 0, z: -5.5)
  const vaultGroup = new THREE.Group();
  vaultGroup.position.set(0, -50, -5.5);
  const pedestal = new THREE.Mesh(
    new THREE.CylinderGeometry(1.5, 1.8, 0.5, 8),
    new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.5, roughness: 0.4 })
  );
  pedestal.position.y = 0.25;
  vaultGroup.add(pedestal);

  const core = new THREE.Mesh(
    new THREE.OctahedronGeometry(0.95, 0),
    new THREE.MeshStandardMaterial({
      color: 0x14f195,
      emissive: 0x0b6e4f,
      emissiveIntensity: 0.45,
      metalness: 0.6,
      roughness: 0.25,
    })
  );
  core.position.y = 1.6;
  core.userData = {
    type: "phase1_landmark",
    phase1Action: "vault",
    name: "Notary Vault Plaza",
    onClick: () => openDrawer("vault"),
  };
  vaultGroup.add(core);

  const vaultRing = new THREE.Mesh(
    new THREE.RingGeometry(1.75, 2.05, 32),
    new THREE.MeshBasicMaterial({ color: 0x14f195, side: THREE.DoubleSide, transparent: true, opacity: 0.35 })
  );
  vaultRing.rotation.x = -Math.PI / 2;
  vaultRing.position.y = 0.06;
  vaultGroup.add(vaultRing);
  scene.add(vaultGroup);
  created.vaultRing = vaultRing;

  // 2. Mint Verdict Storefront (x: 7.5, z: -5.5)
  const shopGroup = new THREE.Group();
  shopGroup.position.set(7.5, -50, -5.5);
  const shopBody = new THREE.Mesh(
    new THREE.BoxGeometry(2.6, 2.1, 2.2),
    new THREE.MeshStandardMaterial({ color: 0x0f172a, metalness: 0.35, roughness: 0.45 })
  );
  shopBody.position.y = 1.05;
  shopBody.userData = {
    type: "phase1_landmark",
    phase1Action: "verdict",
    name: "Mint Verdict Shop",
    onClick: () => openDrawer("verdict"),
  };
  shopGroup.add(shopBody);

  const shopBeacon = new THREE.Mesh(
    new THREE.BoxGeometry(2.7, 0.22, 2.3),
    new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 0.5,
    })
  );
  shopBeacon.position.y = 2.22;
  shopGroup.add(shopBeacon);

  const shopRing = new THREE.Mesh(
    new THREE.RingGeometry(1.85, 2.1, 32),
    new THREE.MeshBasicMaterial({ color: 0x38bdf8, side: THREE.DoubleSide, transparent: true, opacity: 0.35 })
  );
  shopRing.rotation.x = -Math.PI / 2;
  shopRing.position.y = 0.06;
  shopGroup.add(shopRing);
  scene.add(shopGroup);
  created.shopRing = shopRing;

  if (Array.isArray(clickables)) {
    clickables.push(core, shopBody);
  }
  return created;
}

export function initPhase1Hub({ scene, clickables, camera, camTarget } = {}) {
  injectStyles();

  let latestFacts = null;
  let latestVault = null;
  let activeDrawer = null;
  let prevEventCounters = { claims: null, lpTxs: null, paid: null };
  let activeQuote = null;
  let lastVerdictReport = null;

  const drawer = document.createElement("aside");
  drawer.id = "conway-p1-drawer";
  drawer.className = "cp1-drawer";
  drawer.setAttribute("aria-label", "Conway-01 City Phase 1 Live Panel");
  document.body.appendChild(drawer);

  const dock = document.createElement("nav");
  dock.className = "cp1-dock";dock.style.display="none";dock.style.display="none";
  dock.setAttribute("aria-label", "City Phase 1 Navigation");
  dock.innerHTML = `
    <button type="button" class="cp1-btn cp1-btn-primary" data-cp1="vault">Notary Vault Plaza</button>
    <button type="button" class="cp1-btn" data-cp1="verdict">Mint Verdict Shop</button>
    <button type="button" class="cp1-btn" data-cp1="entry">Agent / Human</button>
  `;
  document.body.appendChild(dock);

  function focusCamera(x, z) {
    if (camTarget && typeof camTarget.set === "function") {
      camTarget.set(x, 1.2, z);
    }
    if (camera && typeof camera.position?.set === "function") {
      camera.position.set(x + 8, 9, z + 11);
    }
  }

  function closeDrawer() {
    activeDrawer = null;
    drawer.classList.remove("open");
  }

  function renderVaultPanel() {
    const f = latestFacts || {};
    const v = f.vault || {};
    const vt = v.totals || {};
    const cr = f.creator_rewards || {};
    const vs = latestVault || {};
    const txs = Array.isArray(vs.movements) ? vs.movements : []; /*COFRE1*/

    const txRows = txs.length
      ? txs
          .slice(0, 6)
          .map((m) => {
            const sig = m.tx_signature || m.signature || "";
            const link = sig
              ? `<a class="cp1-link" href="https://solscan.io/tx/${escHtml(sig)}" target="_blank" rel="noopener">Solscan ↗</a>`
              : `<span style="color:#94a3b8;">Local ledger</span>`;
            const gross = m.gross_usdc != null ? `${Number(m.gross_usdc).toFixed(4)} USDC` : "—";
            return `
              <div class="cp1-row">
                <div>
                  <div style="font-weight:700;">${escHtml(m.movement_type || m.event_type || m.type || "MOVEMENT")}</div>
                  <div style="font-size:0.74rem;color:#94a3b8;">${escHtml(m.timestamp_utc || "")}</div>
                </div>
                <div style="text-align:right;">
                  <div>${escHtml(gross)}</div>
                  <div>${link}</div>
                </div>
              </div>
            `;
          })
          .join("")
      : `<div style="font-size:0.82rem;color:#94a3b8;padding:6px 0;">Loading verified vault ledger from /api/vault/status…</div>`;

    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <div>
          <div style="font-size:1.05rem;font-weight:800;">Notary Vault Plaza</div>
          <div style="font-size:0.78rem;color:#94a3b8;">Live source: /api/facts &amp; /api/vault/status</div>
        </div>
        <button type="button" class="cp1-btn" style="min-height:36px;padding:4px 10px;" data-cp1-close>Close</button>
      </div>
      <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;">
        <span class="cp1-badge">${escHtml(v.status || "LOADING")}</span>
        <span class="cp1-badge">Split 30% LP / 70% Ops</span>
      </div>
      <div class="cp1-stat-grid">
        <div class="cp1-stat">
          <div class="cp1-stat-num">${escHtml(cr.confirmed_claims_count ?? "—")}</div>
          <div class="cp1-stat-lbl">Pump Claims</div>
        </div>
        <div class="cp1-stat">
          <div class="cp1-stat-num">${escHtml(vt.lp_transactions_executed ?? "—")}</div>
          <div class="cp1-stat-lbl">LP Executed</div>
        </div>
        <div class="cp1-stat">
          <div class="cp1-stat-num">${vt.pending_lp_allocation_usdc != null ? Number(vt.pending_lp_allocation_usdc).toFixed(4) : "—"}</div>
          <div class="cp1-stat-lbl">Pending LP (USDC)</div>
        </div>
      </div>
      <div class="cp1-card">
        <div class="cp1-row"><span>Creator Rewards Status</span><b>${escHtml(cr.status || "—")}</b></div>
        <div class="cp1-row"><span>Total Claimed</span><b>${cr.total_claimed_sol != null ? `${Number(cr.total_claimed_sol).toFixed(6)} SOL` : "—"}</b></div>
        <div class="cp1-row"><span>LP Executed Value</span><b>${vt.lp_executed_usdc != null ? `${Number(vt.lp_executed_usdc).toFixed(4)} USDC` : "—"}</b></div>
        <div class="cp1-row"><span>Vault Wallet</span><a class="cp1-link" href="https://solscan.io/account/${escHtml(vs.wallets?.vault_wallet || v.vault_wallet || "")}" target="_blank" rel="noopener">${escHtml(shortAddr(vs.wallets?.vault_wallet || v.vault_wallet || "—"))} ↗</a></div>
      </div>
      <div class="cp1-card">
        <div style="font-weight:700;font-size:0.86rem;margin-bottom:4px;">On-Chain Vault Proofs (Solscan)</div>
        ${txRows}
      </div>
      <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;">
        <a class="cp1-btn cp1-btn-primary" href="/vault" style="text-decoration:none;">Open Full /vault ↗</a>
        <a class="cp1-btn" href="/facts" style="text-decoration:none;">Verify /facts ↗</a>
      </div>
    `;
  }

  function renderVerdictPanel() {
    const f = latestFacts || {};
    const star = f.star_service || {};
    const fn = f.funnel_metrics || {};
    const counts = fn.counts || fn || {};
    const price = star.active_price_usdc != null ? Number(star.active_price_usdc).toFixed(2) : "—";
    const lnRail = (f.payment_rails || {}).bitcoin_lightning || {};

    let quoteHtml = "";
    if (activeQuote) {
      const solAcc = (activeQuote.accepts || []).find((a) => a.scheme === "exact" || a.scheme === "solana-transfer");
      const lnAcc = (activeQuote.accepts || []).find((a) => a.scheme === "lightning");
      const bolt11 = lnAcc?.extra?.bolt11 || "";
      quoteHtml = `
        <div class="cp1-card" style="border-color:rgba(20,241,149,0.5);">
          <div style="font-weight:800;color:#14f195;">HTTP 402 Payment Quote Issued</div>
          <div class="cp1-row"><span>Amount</span><b>${escHtml(price)} USDC</b></div>
          <div class="cp1-row"><span>Pay To (Solana)</span><code>${escHtml(shortAddr(solAcc?.payTo || solAcc?.payToAddress || ""))}</code></div>
          <div class="cp1-row"><span>Memo</span><code>${escHtml(shortAddr(activeQuote.memo || ""))}</code></div>
          ${
            bolt11
              ? `<div style="margin-top:8px;font-size:0.78rem;color:#fbbf24;">Lightning BOLT11 (${escHtml(lnAcc.amount || "")} sats):</div>
                 <code class="cp1-code">${escHtml(bolt11)}</code>`
              : ""
          }
          <div style="margin-top:10px;">
            <label for="cp1-sig-input" style="font-size:0.78rem;color:#94a3b8;display:block;margin-bottom:4px;">Submit Solana tx signature or Lightning payment hash:</label>
            <input id="cp1-sig-input" class="cp1-input" placeholder="Paste payment signature / preimage" />
            <button type="button" class="cp1-btn cp1-btn-primary" style="margin-top:8px;width:100%;justify-content:center;" data-cp1-submit-payment>Verify Payment &amp; Run Verdict</button>
          </div>
        </div>
      `;
    }

    let reportHtml = "";
    if (lastVerdictReport) {
      const vd = lastVerdictReport.verdict || {};
      const rug = (lastVerdictReport.layers || {}).preflight_rugcheck || {};
      const flags = Array.isArray(rug.flags) ? rug.flags : [];
      reportHtml = `
        <div class="cp1-card" style="border-color:#38bdf8;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <b>Mint Verdict Report</b>
            <span class="cp1-badge">${escHtml(vd.tier || "COMPLETE")} (${escHtml(vd.risk_score_0_100 ?? "—")}/100)</span>
          </div>
          <p style="font-size:0.84rem;color:#e2e8f0;margin:8px 0;">${escHtml(vd.summary || "")}</p>
          <ul style="margin:6px 0 0 18px;padding:0;font-size:0.8rem;color:#cbd5e1;">
            ${flags.map((fl) => `<li>${escHtml(fl)}</li>`).join("")}
          </ul>
          <div style="font-size:0.72rem;color:#94a3b8;margin-top:8px;">${escHtml(vd.disclaimer || "")}</div>
        </div>
      `;
    }

    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <div>
          <div style="font-size:1.05rem;font-weight:800;">Mint Verdict Shop</div>
          <div style="font-size:0.78rem;color:#94a3b8;">Automated Solana token check · ${escHtml(price)} USDC</div>
        </div>
        <button type="button" class="cp1-btn" style="min-height:36px;padding:4px 10px;" data-cp1-close>Close</button>
      </div>
      <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;">
        <span class="cp1-badge">Solana USDC: LIVE</span>
        <span class="cp1-badge cp1-badge-warn">Lightning: ${escHtml(lnRail.status || "BRIDGE_RECEIVING")}</span>
      </div>
      <div class="cp1-stat-grid">
        <div class="cp1-stat">
          <div class="cp1-stat-num">${escHtml(counts.star_page_views ?? "—")}</div>
          <div class="cp1-stat-lbl">Visits</div>
        </div>
        <div class="cp1-stat">
          <div class="cp1-stat-num">${escHtml(counts.star_quotes_started ?? "—")}</div>
          <div class="cp1-stat-lbl">Quotes</div>
        </div>
        <div class="cp1-stat">
          <div class="cp1-stat-num">${escHtml(counts.star_orders_paid ?? "—")}</div>
          <div class="cp1-stat-lbl">Paid Orders</div>
        </div>
      </div>
      <div class="cp1-card">
        <label for="cp1-mint-input" style="font-size:0.82rem;font-weight:700;display:block;margin-bottom:6px;">Paste Solana Token Mint Address</label>
        <input id="cp1-mint-input" class="cp1-input" placeholder="e.g. 5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" />
        <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;">
          <button type="button" class="cp1-btn cp1-btn-primary" style="flex:1;justify-content:center;" data-cp1-quote>Get ${escHtml(price)} USDC Quote</button>
          <a class="cp1-btn" href="/verdict" style="text-decoration:none;">Full Checkout ↗</a>
        </div>
        <div id="cp1-verdict-msg" style="font-size:0.8rem;color:#94a3b8;margin-top:6px;"></div>
      </div>
      ${quoteHtml}
      ${reportHtml}
    `;
  }

  function renderAgentDrawer() {
    const f = latestFacts || {};
    const rails = f.payment_rails || {};
    const pqcStatus = "ROADMAP (active envelope: Ed25519+SHAKE256, WOTS+)";
    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <div style="display:flex;align-items:center;gap:10px;">
          <img src="/static/conway_c01_avatar.webp" alt="Conway-01 Avatar" class="cp1-avatar" style="width:48px;height:64px;" />
          <div>
            <div style="font-size:1.05rem;font-weight:800;">Agent Commerce Entry</div>
            <div style="font-size:0.78rem;color:#94a3b8;">x402 V2 · Non-Custodial · Zero Signup</div>
          </div>
        </div>
        <button type="button" class="cp1-btn" style="min-height:36px;padding:4px 10px;" data-cp1-close>Close</button>
      </div>
      <div class="cp1-card">
        <div class="cp1-row"><span>Solana x402 USDC</span><span class="cp1-badge">LIVE</span></div>
        <div class="cp1-row"><span>Bitcoin Lightning</span><span class="cp1-badge cp1-badge-warn">${escHtml(rails.bitcoin_lightning?.status || "BRIDGE_RECEIVING")}</span></div>
        <div class="cp1-row"><span>Sovereign Passport</span><span class="cp1-badge cp1-badge-muted">PASSPORT OPEN</span></div>
        <div class="cp1-row"><span>3D City / Plots</span><span class="cp1-badge cp1-badge-muted">BETA</span></div>
        <div class="cp1-row"><span>Native Lattice PQC</span><span class="cp1-badge cp1-badge-muted">${escHtml(pqcStatus)}</span></div>
      </div>
      <div class="cp1-card">
        <div style="font-weight:700;font-size:0.85rem;">Machine Discovery Endpoints</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
          <a class="cp1-link" href="/api/facts" target="_blank">/api/facts</a> ·
          <a class="cp1-link" href="/llms.txt" target="_blank">/llms.txt</a> ·
          <a class="cp1-link" href="/.well-known/agent-card.json" target="_blank">agent-card.json</a> ·
          <a class="cp1-link" href="/openapi.json" target="_blank">/openapi.json</a>
        </div>
        <code class="cp1-code">curl -i -X POST https://conwayagent.net/api/x402/work \
  -H "Content-Type: application/json" \
  -H "X-Order-Key: agent-order-000000000000000000000001" \
  -d '{"service":"analysis","request":"Analyze SOL liquidity"}'</code>
      </div>
    `;
  }

  function openDrawer(kind) {
    activeDrawer = kind;
    drawer.classList.add("open");
    if (kind === "vault") {
      focusCamera(0, -5.5);
      renderVaultPanel();
    } else if (kind === "verdict") {
      focusCamera(7.5, -5.5);
      renderVerdictPanel();
    } else if (kind === "agent") {
      renderAgentDrawer();
    }
    refreshData(true);
  }

  function showEntryModal() {
    if (document.getElementById("cp1-entry-modal")) return;
    const backdrop = document.createElement("div");
    backdrop.id = "cp1-entry-modal";
    backdrop.className = "cp1-modal-backdrop";
    backdrop.innerHTML = `
      <div class="cp1-modal" role="dialog" aria-modal="true" aria-labelledby="cp1-entry-title">
        <div style="display:flex;gap:14px;align-items:center;">
          <img src="/static/conway_c01_avatar.webp" alt="Conway-01 C01 Avatar" class="cp1-avatar" width="72" height="96" />
          <div>
            <div id="cp1-entry-title" style="font-size:1.15rem;font-weight:900;color:#14f195;">Welcome to Conway-01 City</div>
            <div style="font-size:0.84rem;color:#cbd5e1;margin-top:4px;">
              Non-custodial human &amp; machine commerce on Solana USDC, Bitcoin Lightning, and Monero P2Pool. All figures live from <code>/api/facts</code>.
            </div>
          </div>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:16px;">
          <button type="button" class="cp1-btn cp1-btn-primary" style="justify-content:center;" data-cp1-role="human">I am human</button>
          <button type="button" class="cp1-btn" style="justify-content:center;border-color:#38bdf8;color:#38bdf8;" data-cp1-role="agent">I am an agent</button>
        </div>
        <div style="margin-top:12px;font-size:0.74rem;color:#94a3b8;text-align:center;">
          3D City: <b>BETA</b> · Solana x402: <b>LIVE</b> · Lightning: <b>BRIDGE_RECEIVING</b> · Native PQC: <b>ROADMAP</b>
        </div>
      </div>
    `;
    backdrop.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-cp1-role]");
      if (btn) {
        const role = btn.getAttribute("data-cp1-role");
        try { sessionStorage.setItem("conway_city_role", role); } catch (_e) {}
        backdrop.remove();
        if (role === "agent") openDrawer("agent"); /*BUG2_ENTRY humano entra livre*/
      } else if (ev.target === backdrop) {
        backdrop.remove();
      }
    });
    document.body.appendChild(backdrop);
  }

  dock.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-cp1]");
    if (!btn) return;
    const action = btn.getAttribute("data-cp1");
    if (action === "entry") {
      showEntryModal();
    } else {
      openDrawer(action);
    }
  });

  drawer.addEventListener("click", async (ev) => {
    if (ev.target.closest("[data-cp1-close]")) {
      closeDrawer();
      return;
    }
    if (ev.target.closest("[data-cp1-quote]")) {
      const input = document.getElementById("cp1-mint-input");
      const msg = document.getElementById("cp1-verdict-msg");
      const mint = (input?.value || "").trim();
      if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mint)) {
        if (msg) { msg.textContent = "Enter a valid Solana mint address (32-44 Base58 chars)."; msg.style.color = "#f87171"; }
        return;
      }
      if (msg) { msg.textContent = "Requesting live x402 quote…"; msg.style.color = "#38bdf8"; }
      try {
        const res = await fetch("/api/v1/verdict/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mint }),
        });
        const data = await res.json();
        if (res.status === 402) {
          activeQuote = { ...data, mint };
          renderVerdictPanel();
        } else if (res.ok) {
          lastVerdictReport = data;
          activeQuote = null;
          renderVerdictPanel();
        } else {
          if (msg) { msg.textContent = data?.detail || `HTTP ${res.status}`; msg.style.color = "#f87171"; }
        }
      } catch (err) {
        if (msg) { msg.textContent = String(err?.message || "Quote request failed"); msg.style.color = "#f87171"; }
      }
      return;
    }
    if (ev.target.closest("[data-cp1-submit-payment]")) {
      const sigInput = document.getElementById("cp1-sig-input");
      const msg = document.getElementById("cp1-verdict-msg");
      const sig = (sigInput?.value || "").trim();
      if (!sig || !activeQuote?.mint) {
        if (msg) { msg.textContent = "Paste a valid payment signature or Lightning hash."; msg.style.color = "#f87171"; }
        return;
      }
      if (msg) { msg.textContent = "Verifying on-chain payment…"; msg.style.color = "#38bdf8"; }
      try {
        const res = await fetch("/api/v1/verdict/run", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Payment": sig },
          body: JSON.stringify({ mint: activeQuote.mint, payment_signature: sig }),
        });
        const data = await res.json();
        if (res.ok) {
          lastVerdictReport = data;
          activeQuote = null;
          renderVerdictPanel();
          refreshData(true);
        } else {
          if (msg) { msg.textContent = data?.detail || `Verification returned HTTP ${res.status}`; msg.style.color = "#f87171"; }
        }
      } catch (err) {
        if (msg) { msg.textContent = String(err?.message || "Payment verification failed"); msg.style.color = "#f87171"; }
      }
    }
  });

  const landmarks = buildPhase1ThreeLandmarks({ scene, clickables, openDrawer });

  function pulseRingOnce(ringMesh) {
    if (!ringMesh || !ringMesh.material) return;
    ringMesh.material.opacity = 0.95;
    ringMesh.scale.set(1.22, 1.22, 1.22);
    setTimeout(() => {
      if (ringMesh.material) ringMesh.material.opacity = 0.35;
      ringMesh.scale.set(1.0, 1.0, 1.0);
    }, 900);
  }

  async function refreshData(forceRender = false) {
    const [facts, vault] = await Promise.all([
      fetchSWR("/api/facts", SWR_TTL_MS),
      fetchSWR("/api/vault/status", SWR_TTL_MS),
    ]);
    if (facts) {
      latestFacts = facts;
      const claims = facts?.creator_rewards?.confirmed_claims_count ?? null;
      const lpTxs = facts?.vault?.totals?.lp_transactions_executed ?? null;
      const paid = facts?.funnel_metrics?.counts?.star_orders_paid ?? facts?.revenue_x402?.paid_orders_count ?? null;

      // Movement ONLY when a real event count increases (zero fake idle animation)
      if (prevEventCounters.claims !== null && claims > prevEventCounters.claims) pulseRingOnce(landmarks.vaultRing);
      if (prevEventCounters.lpTxs !== null && lpTxs > prevEventCounters.lpTxs) pulseRingOnce(landmarks.vaultRing);
      if (prevEventCounters.paid !== null && paid > prevEventCounters.paid) pulseRingOnce(landmarks.shopRing);
      prevEventCounters = { claims, lpTxs, paid };
    }
    if (vault) latestVault = vault;

    if (forceRender || activeDrawer) {
      if (activeDrawer === "vault") renderVaultPanel();
      else if (activeDrawer === "verdict") renderVerdictPanel();
      else if (activeDrawer === "agent") renderAgentDrawer();
    }
  }

  refreshData(false);
  setInterval(() => {
    if (!document.hidden) refreshData(false);
  }, 25_000);

  // Entry opens straight into playable 3D; users can open the Agent/Human drawer via the HUD buttons.
  return { openDrawer, closeDrawer, refreshData };
}




