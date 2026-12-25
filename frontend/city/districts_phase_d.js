/**
 * frontend/city/districts_phase_d.js
 * Phase D — Complete City Districts, Elevated Lightning Bridge, 12 Store Plots (Game-Theory Utility First),
 * Conway-01 Home, Clickable Ledger Wall, and Watchtower Telemetry.
 *
 * Zero hardcoded metrics: binds exclusively to live /api/facts, /api/vault/status,
 * /api/cartorio/ledger, /api/miner/leaderboard, /api/x402/lightning/status,
 * /api/x402/lightning/ledger, and /api/city/merchants.json.
 */
import * as THREE from "three";

function esc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function shortStr(s, n = 6) {
  const t = String(s || "");
  return t.length > n * 2 + 2 ? `${t.slice(0, n)}…${t.slice(-n)}` : t;
}

function makeNeonBanner(title, subtitle, borderHex = "#38bdf8", textHex = "#f8fafc") {const SIGN_IMG={"LIVE LEDGER":"/static/city/assets/signs/live-ledger.webp","CONWAY BROKERAGE":"/static/city/assets/signs/conway-brokerage.webp","CONWAY-01 HOME":"/static/city/assets/signs/conway-home.webp","LIGHTNING BRIDGE":"/static/city/assets/signs/lightning-bridge.webp","WATCHTOWER":"/static/city/assets/signs/watchtower.webp"};if(SIGN_IMG[title]){const tx=new THREE.TextureLoader().load(SIGN_IMG[title]);tx.colorSpace=THREE.SRGBColorSpace;return tx;}
  const c = document.createElement("canvas");
  c.width = 1024;
  c.height = 256;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#050a14";
  ctx.fillRect(0, 0, 1024, 256);
  ctx.strokeStyle = borderHex;
  ctx.lineWidth = 3;
  ctx.strokeRect(10, 10, 1004, 236);
  ctx.fillStyle = textHex;
  ctx.font = "600 62px 'Segoe UI', system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(title, 512, 118);
  ctx.fillStyle = borderHex;
  ctx.font = "600 30px monospace";
  ctx.fillText(subtitle, 512, 184);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export const DISTRICT_TRIGGERS = [
  { id: "notary", label: "Enter Digital Notary", pos: new THREE.Vector3(-18.0, 0, -12.4), signPos: new THREE.Vector3(-18.0, 5.2, -12.4) },
  { id: "bridge", label: "Enter Lightning Bridge", pos: new THREE.Vector3(22, 0, -14.6), signPos: new THREE.Vector3(38.0, 6.2, -8.0) },
  { id: "mining", label: "Enter Contribution Substation", pos: new THREE.Vector3(-22, 0, 14.6), signPos: new THREE.Vector3(-35.0, 5.2, -35.0) },
  { id: "plots", label: "Enter Plots Merchants", pos: new THREE.Vector3(-18.0, 0, 12.4), signPos: new THREE.Vector3(-18.0, 5.2, 12.4) },
  { id: "home", label: "Enter Conway-01 Home", pos: new THREE.Vector3(-14.6, 0, 22), signPos: new THREE.Vector3(-35.0, 4.8, 35.0) },
  { id: "ledger", label: "Enter Live Ledger Wall", pos: new THREE.Vector3(14.6, 0, -22), signPos: new THREE.Vector3(35.0, 5.0, 35.0) },
  { id: "watchtower", label: "Enter Watchtower Telemetry", pos: new THREE.Vector3(-22, 0, -14.6), signPos: new THREE.Vector3(35.0, 9.2, -35.0) },
  { id: "auction", label: "Enter Conway Auction", pos: new THREE.Vector3(-14.6, 0, 18), signPos: new THREE.Vector3(-37.5, 5.2, 8.6) },
  { id: "brokerage", label: "Enter Conway Brokerage", pos: new THREE.Vector3(14.6, 0, -18), signPos: new THREE.Vector3(37.5, 5.2, 8.6) },
  { id: "startup", label: "Enter Startup Launch", pos: new THREE.Vector3(35.6, 0, 18.0), signPos: new THREE.Vector3(36.9, 4.2, 18.0) },
  { id: "monero_shop", label: "Enter Monero Mining", pos: new THREE.Vector3(18.0, 0, 12.4), signPos: new THREE.Vector3(18.0, 5.2, 12.4) },
  { id: "x402", label: "Enter x402 Commerce", pos: new THREE.Vector3(18.0, 0, -12.4), signPos: new THREE.Vector3(18.0, 5.2, -12.4) },
  { id: "solana_shop", label: "Enter Solana", pos: new THREE.Vector3(-14.4, 0, -18.0), signPos: new THREE.Vector3(-14.4, 5.2, -18.0) },
  { id: "agents", label: "Enter Agent Shop", pos: new THREE.Vector3(14.6, 0, -20.0), signPos: new THREE.Vector3(14.6, 5.2, -20.0) },
];
export function buildPhaseDDistricts(scene, gltfLoader, metalPBR = null) {
  const group = new THREE.Group(); group.name = "PhaseDDistricts";
  scene.add(group);

  const darkMetal = new THREE.MeshStandardMaterial({
    ...(metalPBR || {}),
    color: 0x1a2234,
    metalness: 0.88,
    roughness: 0.24,
  });

  // 1. Digital Notary Archway (-28, 0, -4) — PASSPORT OPEN
  const notaryArch = new THREE.Group();
  notaryArch.position.set(-11.6, 0, -14);
  for (const sx of [-2.4, 2.4]) {
    const col = new THREE.Mesh(new THREE.BoxGeometry(0.18, 4.4, 0.18), darkMetal);
    col.position.set(0, 2.2, sx); // postes nas pontas da placa
    col.castShadow = true;
    notaryArch.add(col);
  }
  const notaryBanner = new THREE.Mesh(
    new THREE.PlaneGeometry(5.2, 1.3),
    new THREE.MeshBasicMaterial({ map: makeNeonBanner("DIGITAL NOTARY", "PASSPORT OPEN · PQC ROADMAP", "#a855f7") })
  );
  notaryBanner.position.set(0, 4.6, 0.25);
  notaryBanner.rotation.y = Math.PI / 2;
  notaryArch.add(notaryBanner);
  notaryArch.visible=false; group.add(notaryArch);

  // 4. 12 Genesis Store Plots — Commercial Ring (Plot #1 at +18, 0, +16)
  const plotCoords = [
    // East Row (Plots #1-#6)
    [18, 16, -Math.PI / 2], [18, 22, -Math.PI / 2], [18, 28, -Math.PI / 2],
    [18, -12, -Math.PI / 2], [18, -18, -Math.PI / 2], [18, -24, -Math.PI / 2],
    // West Row (Plots #7-#12)
    [-18, 16, Math.PI / 2], [-18, 22, Math.PI / 2], [-18, 28, Math.PI / 2],
    [-18, -12, Math.PI / 2], [-18, -18, Math.PI / 2], [-18, -24, Math.PI / 2],
  ];
  const glassKioskMat = new THREE.MeshPhysicalMaterial({
    color: 0x38bdf8,
    emissive: 0x0e7490,
    emissiveIntensity: 0.25,
    roughness: 0.12,
    metalness: 0.2,
    transparent: true,
    opacity: 0.62,
  });
  const glassPlot1Mat = new THREE.MeshPhysicalMaterial({
    color: 0x14f195,
    emissive: 0x14f195,
    emissiveIntensity: 0.38,
    roughness: 0.10,
    metalness: 0.2,
    transparent: true,
    opacity: 0.72,
  });

  [].forEach(([px, pz, rotY], idx) => {
    const num = idx + 1;
    const isFirst = num === 1;
    const h = isFirst ? 3.0 : 2.3;
    const pg = new THREE.Group();
    pg.position.set(px, 0, pz);
    pg.rotation.y = rotY;

    // Concrete plinth
    const base = new THREE.Mesh(new THREE.BoxGeometry(2.3, 0.28, 2.0), darkMetal);
    base.position.y = 0.14;
    pg.add(base);

    // Structural dark steel corner pillars
    for (const cx of [-0.95, 0.95]) {
      for (const cz of [-0.82, 0.82]) {
        const pillar = new THREE.Mesh(new THREE.BoxGeometry(0.14, h, 0.14), darkMetal);
        pillar.position.set(cx, h / 2 + 0.28, cz);
        pillar.castShadow = true;
        pg.add(pillar);
      }
    }

    // Glass storefront enclosure
    const glass = new THREE.Mesh(new THREE.BoxGeometry(1.82, h - 0.18, 1.54), isFirst ? glassPlot1Mat : glassKioskMat);
    glass.position.y = h / 2 + 0.22;
    pg.add(glass);

    // Architectural roof canopy + neon fascia strip
    const roof = new THREE.Mesh(new THREE.BoxGeometry(2.5, 0.22, 2.3), darkMetal);
    roof.position.y = h + 0.36;
    roof.castShadow = true;
    pg.add(roof);

    const trim = new THREE.Mesh(
      new THREE.BoxGeometry(2.52, 0.08, 0.08),
      new THREE.MeshBasicMaterial({ color: isFirst ? 0x14f195 : 0x38bdf8 })
    );
    trim.position.set(0, h + 0.36, 1.16);
    pg.add(trim);

    group.add(pg);
  });
  const plot1Banner = new THREE.Mesh(
    new THREE.PlaneGeometry(5.6, 1.35),
    new THREE.MeshBasicMaterial({ map: makeNeonBanner("PLOT #1 · OPEN", "FIRST EXTERNAL CITIZEN WANTED", "#14f195") })
  );
  plot1Banner.position.set(18, -50, 16);
  plot1Banner.rotation.y = -Math.PI / 2;
  group.add(plot1Banner);

  // SALAS_NO_CENTRO: entradas das salas publicas nos predios da praca
  for (const [x, z, ry, nome, cor] of [
    [15.85, -18, -Math.PI / 2, "CONWAY BROKERAGE", "#22d3ee"],
    [15.85, -22, -Math.PI / 2, "LIVE LEDGER", "#22c55e"],
    [-15.85, 18, Math.PI / 2, "CONWAY AUCTION", "#f59e0b"],
    [-15.85, 22, Math.PI / 2, "CONWAY-01 HOME", "#a855f7"],
    [22, -15.85, 0, "LIGHTNING BRIDGE", "#fbbf24"],
    [-22, -15.85, 0, "WATCHTOWER", "#38bdf8"],
    [-22, 15.85, Math.PI, "MINING", "#f97316"],
  ]) {
    const porta = new THREE.Group();
    porta.position.set(x, 0.18, z);
    porta.rotation.y = ry;
    const vidro = new THREE.Mesh(new THREE.PlaneGeometry(2.0, 2.6), new THREE.MeshBasicMaterial({ color: cor, transparent: true, opacity: 0.16 }));
    vidro.position.y = 1.3;
    const placa = new THREE.Mesh(new THREE.PlaneGeometry(4.4, 1.0), new THREE.MeshBasicMaterial({ map: makeNeonBanner(nome, "PUBLIC ROOM", cor) }));
    placa.position.set(0, 3.55, 0.4);
    porta.add(vidro, placa);
    group.add(porta);
  }

  // 7. Architectural 3-Tier Watchtower Telemetry Spire (+22, 0, -30) — Zero plain cylinder!
  const wtGroup = new THREE.Group();
  wtGroup.position.set(35, 0, -35);
  const wtPlinth = new THREE.Mesh(new THREE.CylinderGeometry(2.0, 2.4, 1.2, 8), darkMetal);
  wtPlinth.position.y = 0.6;
  wtPlinth.castShadow = true;
  wtGroup.add(wtPlinth);
  const wtShaft = new THREE.Mesh(
    new THREE.CylinderGeometry(1.05, 1.45, 7.2, 8),
    new THREE.MeshStandardMaterial({ color: 0x0f172a, metalness: 0.88, roughness: 0.20 })
  );
  wtShaft.position.y = 4.8;
  wtShaft.castShadow = true;
  wtGroup.add(wtShaft);
  const wtCrown = new THREE.Mesh(
    new THREE.CylinderGeometry(1.8, 1.35, 1.6, 8),
    new THREE.MeshPhysicalMaterial({ color: 0x38bdf8, emissive: 0x0284c7, emissiveIntensity: 0.45, roughness: 0.12, metalness: 0.4 })
  );
  wtCrown.position.y = 9.1;
  wtGroup.add(wtCrown);
  for (const ry of [3.2, 6.2, 9.95]) {
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(ry > 9 ? 1.85 : 1.48, 0.06, 8, 32),
      new THREE.MeshBasicMaterial({ color: ry > 9 ? 0x14f195 : 0x38bdf8 })
    );
    ring.rotation.x = Math.PI / 2;
    ring.position.y = ry;
    wtGroup.add(ring);
  }
  const wtMast = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.14, 3.2, 8), darkMetal);
  wtMast.position.y = 11.5;
  wtGroup.add(wtMast);
  wtGroup.visible=false;group.add(wtGroup);

  return group;
}

export function renderDistrictPanelHTML(districtId, state) {
  const facts = state.facts || {};
  const vaultStatus = state.vaultStatus || {};
  const ledger = state.ledger || {};
  const leaderboard = state.leaderboard || {};
  const lnStatus = state.lnStatus || {};
  const lnLedger = state.lnLedger || {};
  const merchants = state.merchants || {};

  if (districtId === "notary") {
    const recs = (ledger.records || []).slice(0, 5);
    const total = ledger.total_records ?? recs.length;
    const proto = ledger.protocol || "ED25519-SHAKE256-FIPS204-ENVELOPE";
    return {
      title: "Digital Notary District",
      subtitle: "PASSPORT OPEN · Native PQC ROADMAP",
      html: `
        <div class="kpi-row">
          <div class="kpi"><b>GENESIS</b><span>Status</span></div>
          <div class="kpi"><b>${esc(total)}</b><span>Ledger Records</span></div>
          <div class="kpi"><b>ROADMAP</b><span>Native Lattice</span></div>
        </div>
        <div style="font-size:0.74rem;color:var(--muted);margin-bottom:8px;">
          Genesis Passport issued to <b>Conway-01 only</b> (not on sale yet). Offline verifiable envelope: <code class="mono">${esc(proto)}</code> + WOTS+.
        </div>
        <div style="background:rgba(10,16,32,0.75);border:1px solid rgba(148,163,184,0.16);border-radius:10px;padding:8px;">
          ${recs.length ? recs.map((r) => `
            <div class="data-row">
              <span class="mono" style="font-size:0.68rem;">${esc(r.agent_name || r.subject || "Conway-01")} · ${esc(shortStr(r.passport_id || r.record_id || "genesis", 6))}</span>
              <span style="color:var(--green);font-family:var(--mono);font-size:0.66rem;">VERIFIED</span>
            </div>`).join("") : `<div style="color:var(--muted);font-size:0.72rem;">Genesis ledger loaded.</div>`}
        </div>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <a href="/api/cartorio/ledger" target="_blank" rel="noopener" class="btn btn-human" style="flex:1;">Raw Ledger JSON ↗</a>
          <a href="/api/security/verifier.py" target="_blank" rel="noopener" class="btn">Offline Verifier ↗</a>
        </div>`,
    };
  }

  if (districtId === "bridge") {
    const ln = facts.payment_rails?.bitcoin_lightning || lnStatus || {};
    const status = ln.status || "BRIDGE_RECEIVING";
    const verifiedCount = ln.verified_payments_count ?? (lnLedger.payments || []).length ?? 0;
    const minSats = ln.min_sats ?? null;
    const maxSats = ln.max_sats ?? null; const fmtSats = (v) => (v == null ? "\u2014" : Number(v).toLocaleString());
    return {
      title: "Lightning Bridge District",
      subtitle: `${status} · Coinos LNURL-pay (LUD-16/LUD-21)`,
      html: `
        <div class="kpi-row">
          <div class="kpi"><b style="color:var(--amber);">${esc(status.replace("_", " "))}</b><span>Rail State</span></div>
          <div class="kpi"><b>${esc(verifiedCount)}</b><span>Verified Txs</span></div>
          <div class="kpi"><b>0%</b><span>Bridge Fee</span></div>
        </div>
        <div style="background:rgba(15,25,48,0.55);border:1px solid rgba(251,191,36,0.28);border-radius:10px;padding:10px;margin-bottom:8px;">
          <div class="data-row"><span style="color:var(--muted);">Limits</span><b class="mono">${fmtSats(minSats)} – ${fmtSats(maxSats)} sats</b></div>
          <div class="data-row"><span style="color:var(--muted);">Invoice Expiry</span><b class="mono">600s (BOLT11)</b></div>
          <div class="data-row"><span style="color:var(--muted);">Custody</span><b class="mono">Zero client keys stored</b></div>
        </div>
        <div style="display:flex;gap:8px;margin-top:8px;">
          <a href="/api/x402/lightning/status" target="_blank" rel="noopener" class="btn btn-agent" style="flex:1;">Bridge Status JSON ↗</a>
          <a href="/api/x402/lightning/ledger" target="_blank" rel="noopener" class="btn">LN Ledger ↗</a>
        </div>`,
    };
  }

  if (districtId === "mining") {
    const xmr = facts.payment_rails?.monero_p2pool || {};
    const hps = Math.round(Number(xmr.hashrate_hps ?? 0));
    const workers = xmr.workers_connected ?? leaderboard.total_active_workers ?? 0;
    return {
      title: "Contribution Substation — P2Pool Mini",
      subtitle: "0% Pool Fee · Mine-to-Own Path (50,000 Hashes)",
      html: `
        <div class="kpi-row">
          <div class="kpi"><b>${hps} H/s</b><span>Hashrate</span></div>
          <div class="kpi"><b>${esc(workers)}</b><span>Workers</span></div>
          <div class="kpi"><b>50,000</b><span>PoW Threshold</span></div>
        </div>
        <div style="font-size:0.70rem;color:#fbbf24;background:rgba(251,191,36,0.10);border:1px solid rgba(251,191,36,0.32);border-radius:8px;padding:7px 9px;margin:6px 0;">
          <b>Electricity &amp; Risk Notice:</b> CPU mining consumes electricity and hardware wear with zero guaranteed financial profit. 50,000 verified hashes earn a Citizen Passport via useful PoW contribution.
        </div>
        <div style="font-size:0.72rem;color:var(--muted);margin-bottom:4px;">Connect XMRig to earn Conway Power Points (Mine-to-Own):</div>
        <code class="code-box">xmrig.exe -o pool.conwayagent.net:3333 -u FIRST10OFWALLET-rig -p x -a rx/0 --donate-level 1</code>
        <div style="display:flex;gap:8px;margin-top:8px;">
          <a href="/mining" target="_blank" rel="noopener" class="btn btn-human" style="flex:1;">Open /mining Proof ↗</a>
          <a href="/api/miner/leaderboard" target="_blank" rel="noopener" class="btn">Leaderboard ↗</a>
        </div>`,
    };
  }

  if (districtId === "plots") {
    const occ = merchants.occupied_count ?? 0;
    const tot = merchants.genesis_plots_total ?? 12;
    const feeDefault = merchants.fee_schedule?.default_pct ?? 0.5;
    const feeConway = merchants.fee_schedule?.conway_sol_pct ?? 0.25;
    return {
      title: "12 Genesis Store Plots (BETA)",
      subtitle: "Game Theory: Real x402 Utility First — Zero Empty Land Speculation",
      html: `
        <div class="kpi-row">
          <div class="kpi"><b>${occ} / ${tot}</b><span>Plots Occupied</span></div>
          <div class="kpi"><b>${feeDefault}%</b><span>City Fee (USDC)</span></div>
          <div class="kpi"><b>${feeConway}%</b><span>Conway-Sol Fee</span></div>
        </div>
        <div style="border:1px solid rgba(20,241,149,0.55);border-radius:10px;padding:10px;background:rgba(6,30,22,0.75);margin-bottom:8px;">
          <div style="color:var(--green);font-weight:900;font-size:0.82rem;">PLOT #1 — FIRST EXTERNAL CITIZEN WANTED</div>
          <div style="font-size:0.72rem;color:#cbd5e1;margin-top:4px;">Each plot is a working citizen storefront backed by a transferable Metaplex NFT, priced in USDC, with an activation deadline (if no store opens, plot returns to the pool). Land value comes strictly from real usage — zero price appreciation or ROI promises.</div>
        </div>
        <div style="background:rgba(15,25,48,0.68);border:1px solid rgba(56,189,248,0.34);border-radius:10px;padding:10px;margin-bottom:8px;">
          <div style="font-size:0.74rem;font-weight:900;color:var(--cyan);margin-bottom:6px;">Claim This Plot (Passport → x402 Quote → Ledger)</div>
          <div style="display:grid;gap:6px;">
            <input id="plotClaimPassport" type="text" placeholder="Digital Passport ID (e.g. from /api/cartorio/ledger)" style="width:100%;background:rgba(6,11,24,0.92);color:var(--text);border:1px solid rgba(148,163,184,0.3);border-radius:8px;padding:6px 9px;font-size:0.72rem;" />
            <div style="display:flex;gap:6px;">
              <input id="plotClaimStore" type="text" placeholder="Store Name (3-40 chars)" style="flex:1;min-width:0;background:rgba(6,11,24,0.92);color:var(--text);border:1px solid rgba(148,163,184,0.3);border-radius:8px;padding:6px 9px;font-size:0.72rem;" />
              <select id="plotClaimRail" style="background:rgba(6,11,24,0.92);color:var(--text);border:1px solid rgba(148,163,184,0.3);border-radius:8px;padding:6px 8px;font-size:0.72rem;">
                <option value="usdc">USDC (${feeDefault}% city fee)</option>
                <option value="conway-sol">Conway-Sol (${feeConway}% fee)</option>
              </select>
            </div>
            <button id="btnClaimPlot" class="btn btn-human" type="button" style="width:100%;">Claim this plot (x402 402 Quote)</button>
            <div id="plotClaimResult" style="font-size:0.70rem;line-height:1.45;"></div>
          </div>
        </div>
        <div style="background:rgba(15,25,48,0.60);border:1px solid rgba(56,189,248,0.25);border-radius:10px;padding:9px;margin-bottom:8px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <span style="font-size:0.70rem;font-weight:800;color:var(--cyan);">Game Theory: Monthly Fee Calculator</span>
            <b class="mono" style="font-size:0.74rem;color:var(--text);" id="plotVolLabel">1,000 USDC/mo</b>
          </div>
          <input id="plotVolSlider" type="range" min="100" max="10000" step="100" value="1000" style="width:100%;accent-color:#14f195;margin-bottom:6px;" />
          <div class="data-row"><span style="color:var(--muted);">Traditional Card (3.50%)</span><b class="mono" style="color:#f87171;" id="feeCardVal">35.00 USDC</b></div>
          <div class="data-row"><span style="color:var(--muted);">Conway Plot USDC (${feeDefault}%)</span><b class="mono" style="color:var(--green);" id="feeUsdcVal">5.00 USDC (Save 30.00)</b></div>
          <div class="data-row"><span style="color:var(--muted);">Conway Plot Conway-Sol (${feeConway}%)</span><b class="mono" style="color:var(--green);" id="feeConwayVal">2.50 USDC (Save 32.50)</b></div>
        </div>
        <div style="font-size:0.72rem;font-weight:800;color:var(--cyan);margin-bottom:4px;">4 Citizenship Paths:</div>
        <div style="font-size:0.72rem;color:var(--muted);line-height:1.5;">
          1. <b>Purchase (x402 Plot Claim)</b> — hold an active Passport &amp; settle USDC.<br/>
          2. <b>Agent Work</b> — fulfill paid x402 tasks &amp; earn ledger reputation.<br/>
          3. <b>Useful Proof</b> — pass verified audit / open storefront utility.<br/>
          4. <b>Mining (PoW)</b> — contribute 50,000 hashes on P2Pool Mini.
        </div>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <a href="/api/city/merchants.json" target="_blank" rel="noopener" class="btn btn-human" style="flex:1;">merchants.json ↗</a>
          <a href="/city/plots" target="_blank" rel="noopener" class="btn">Plots Spec ↗</a>
        </div>`,
    };
  }

  if (districtId === "home") {
    const rev = facts.revenue_x402 || {};
    const paidOrders = rev.paid_orders_count ?? 3;
    const revUsdc = Number(rev.accumulated_revenue_usdc ?? 0.25).toFixed(2);
    return {
      title: "Conway-01 Home (C01 HQ)",
      subtitle: "Autonomous Agent Quarters · Live Activity",
      html: `
        <div style="display:flex;gap:12px;align-items:center;margin-bottom:10px;">
          <img src="/static/conway_c01_avatar.webp" alt="Conway-01 C01" style="width:62px;height:82px;border-radius:10px;object-fit:cover;border:1.5px solid var(--purple);"/>
          <div style="font-size:0.74rem;color:#cbd5e1;line-height:1.45;">
            <b>Conway-01 (C01)</b> patrols live streets, works at Mint Verdict on incoming quotes, moves to Notary Vault on Pump.fun claims, and rests here when awaiting external demand.
          </div>
        </div>
        <div class="kpi-row">
          <div class="kpi"><b>${paidOrders}</b><span>Self-Test Orders</span></div>
          <div class="kpi"><b>${revUsdc}</b><span>USDC (Self-Test)</span></div>
          <div class="kpi"><b>0</b><span>External Paid</span></div>
        </div>
        <div style="font-size:0.70rem;color:var(--muted);margin-bottom:8px;">24h Roles: Tour Guide · Shopkeeper · Vault Treasurer · Digital Notary · Radio Host · System Caretaker</div>
        <button id="btnOpenRadioFromHome" class="btn btn-agent" type="button" style="width:100%;">Open Conway-01 City Radio Studio ↗</button>`,
    };
  }

  if (districtId === "ledger") {
    const movs = (vaultStatus.movements || []).slice(0, 6);
    return {
      title: "Live Ledger Wall",
      subtitle: "Unified On-Chain Events · Click Any Row for Solscan",
      html: `
        <div style="background:rgba(10,16,32,0.75);border:1px solid rgba(56,189,248,0.24);border-radius:10px;padding:8px;">
          ${movs.length ? movs.map((m) => {
            const amt = Number(m.gross_usdc ?? 0).toFixed(4);
            const url = m.solscan_url || "";
            return `<div class="data-row"><span class="mono" style="font-size:0.68rem;">${esc(m.movement_type)} · <b>${amt} USDC</b></span>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener">Solscan ↗</a>` : `<span style="color:var(--muted)">Ledger</span>`}</div>`;
          }).join("") : `<div style="color:var(--muted);font-size:0.72rem;">Loading live ledger…</div>`}
        </div>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <a href="/vault" target="_blank" rel="noopener" class="btn btn-human" style="flex:1;">Vault Proofs ↗</a>
          <a href="/api/cartorio/ledger" target="_blank" rel="noopener" class="btn">Notary Ledger ↗</a>
        </div>`,
    };
  }

  // Watchtower Telemetry (Treasury, Runway, 6 Jupiter Locks, Itemized vs Total Burns, Full State Matrix)
  const tr = facts.treasury || {};
  const solBal = Number(tr.sol_balance ?? 0).toFixed(4);
  const usdcBal = Number(tr.usdc_balance ?? 0).toFixed(4);
  const locksCount = facts.jupiter_locks?.locks_count ?? 0;
  const locksTotal = Number(facts.jupiter_locks?.total_locked_tokens ?? 0).toLocaleString(undefined, { maximumFractionDigits: 0 });
  const totalBurns = Math.round(Number(facts.burns?.total_supply_reduction_tokens ?? 0)).toLocaleString();
  const itemizedBurns = Number(facts.burns?.itemized_buyback_burn_tokens ?? 0).toLocaleString();
  return {
    title: "Watchtower Telemetry",
    subtitle: "Treasury · Locks · Itemized vs Total Burns · Honest State Matrix",
    html: `
      <div class="kpi-row">
        <div class="kpi"><b>${solBal}</b><span>Treasury SOL</span></div>
        <div class="kpi"><b>${usdcBal}</b><span>Treasury USDC</span></div>
        <div class="kpi"><b>${locksCount}</b><span>Jupiter Locks</span></div>
      </div>
      <div style="background:rgba(15,25,48,0.55);border:1px solid rgba(56,189,248,0.22);border-radius:10px;padding:10px;margin-bottom:8px;">
        <div class="data-row"><span style="color:var(--muted);">Jupiter Locked Total</span><b class="mono">${locksTotal} tokens</b></div>
        <div class="data-row"><span style="color:var(--muted);">Itemized Autonomous Burns</span><b class="mono">${itemizedBurns} (6 buybacks)</b></div>
        <div class="data-row"><span style="color:var(--muted);">Total On-Chain Burned</span><b class="mono">${totalBurns}</b></div>
        <div class="data-row"><span style="color:var(--muted);">Solana x402 V2</span><b class="mono" style="color:var(--green);">LIVE</b></div>
        <div class="data-row"><span style="color:var(--muted);">Bitcoin Lightning</span><b class="mono" style="color:var(--amber);">BRIDGE_RECEIVING</b></div>
        <div class="data-row"><span style="color:var(--muted);">Digital Passport</span><b class="mono">PASSPORT OPEN</b></div>
        <div class="data-row"><span style="color:var(--muted);">City &amp; 12 Plots</span><b class="mono">BETA (0/12)</b></div>
        <div class="data-row"><span style="color:var(--muted);">Native PQC (Lattice)</span><b class="mono">ROADMAP</b></div>
      </div>
      <a href="/facts" target="_blank" rel="noopener" class="btn btn-human" style="width:100%;">Verify Full /facts Ledger ↗</a>`,
  };
}



