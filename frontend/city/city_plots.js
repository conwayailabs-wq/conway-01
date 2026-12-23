/**
 * frontend/city/city_plots.js
 * Sovereign City districts, 7 core landmarks, 12 Season-1 Genesis Plots,
 * 4 Season-2 Reserved Plots, state-hash diff rebuilds, and clean GPU disposal.
 */
import * as THREE from "three";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js"; // CEL4_MERGE
import { computePlotsStateHash } from "/city/js/api.js?v=20261217223144";

export const WORLD_SCALE = 4.2;

export function toWorld(gx, gy) {
  return { x: (gx - 4.5) * WORLD_SCALE, z: (gy - 4.5) * WORLD_SCALE };
}

export const PLOT_COORDS_BY_ID = {
  lot_nobre_1: { x: 0.0, z: -13.2 },
  lot_nobre_2: { x: 14.8, z: 0.0 },
  lot_nobre_3: { x: -13.2, z: 0.0 },
  lot_nobre_4: { x: 0.0, z: 13.2 },
  lot_com_1: { x: -15.2, z: -10.4 },
  lot_com_2: { x: -10.4, z: -15.2 },
  lot_com_3: { x: 15.2, z: -10.4 },
  lot_com_4: { x: 10.4, z: -15.2 },
  lot_com_5: { x: -15.2, z: 10.4 },
  lot_com_6: { x: -10.4, z: 15.2 },
  lot_com_7: { x: 15.2, z: 10.4 },
  lot_com_8: { x: 10.4, z: 15.2 },
};

export function getPlotWorldPos(pl) {
  if (PLOT_COORDS_BY_ID[pl.plot_id]) return PLOT_COORDS_BY_ID[pl.plot_id];
  if (typeof pl.wx === "number" && typeof pl.wz === "number") return { x: pl.wx, z: pl.wz };
  return toWorld(pl.gx + 0.5, pl.gy + 0.5);
}

export function createDistricts(getCityState) {
  const m = () => (getCityState()?.metrics) || {};
  return [
    {
      id: "notary", gx: 4.5, gy: 4.5, color: 0x14f195, hex: "#14f195", h: 9.8, w: 3.4, icon: "🏛️",
      title: "Digital Notary & Ledger", sub: "UNIQUE REGISTRY • ENVELOPE + WOTS+ VAULT",
      directUrl: "/api/cartorio/ledger", directBlank: true,
      detail: () => `Official City Ledger. Issues <b>AAC-402 Machine Passports</b> (Zero-KYC) and <b>1 unique license per store</b>. Active Passports: <b>${m().active_passports ?? 0}</b> | Plots allocated: <b>${m().plots_sold || 0}/12</b>.`,
      actions: [
        { label: "🪪 Issue Passport & Card", href: "/#cartorio", primary: true },
        { label: "💳 Conway Pay Pass (0 USDC)", href: "/pay-pass", blank: true },
        { label: "📜 View Public Ledger", href: "/api/cartorio/ledger", blank: true },
      ],
    },
    {
      id: "solana", gx: 1.8, gy: 1.8, color: 0x9945ff, hex: "#9945FF", h: 8.6, w: 3.1, icon: "🟣",
      title: "Solana Tower", sub: "$CONWAY-SOL • LOCKS • BURNS",
      directUrl: "/#cartorio",
      detail: () => {
        const burned = Number(m().conway_sol_burned || 38558131);
        const burnPct = ((burned / 1000000000) * 100).toFixed(2);
        const locked = Number(m().jupiter_locked_tokens || 13523775.21);
        const locksCnt = Number(m().jupiter_locks_count || 6);
        return `Solana Mainnet Rail: Token-2022 (<code>5wyV...pump</code>), <b>513,827</b> itemized BurnChecked (plus 38,044,304.51 historical unitemized = <b>${burned.toLocaleString()}</b> total / ${burnPct}%), <b>${locked.toLocaleString(undefined, { maximumFractionDigits: 2 })}</b> in <b>${locksCnt}</b> Jupiter Lock v2 escrows, and USDC settlement.`;
      },
      actions: [
        { label: "🪪 AAC-402 Passport & Card", href: "/#cartorio", primary: true },
        { label: "🔍 Audit $Conway-Sol on Solscan", href: "https://solscan.io/token/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump", blank: true },
        { label: "⛏️ View On-Chain Assets", href: "#mining", tab: "mining" },
      ],
    },
    {
      id: "monero", gx: 1.8, gy: 7.2, color: 0xff6600, hex: "#FF6600", h: 8.0, w: 3.1, icon: "🟠",
      title: "Monero Power Plant", sub: "P2POOL :3333 • 0% FEE",
      directTab: "mining",
      detail: () => `Anonymous City Power Plant (RandomX). Live Hashrate: <b>${m().p2pool_hashrate_hps ?? 0} H/s</b>. Mine Monero on 0% PPLNS pool infrastructure.`,
      actions: [
        { label: "⛏️ Open Power Plant & XMRig", href: "#mining", tab: "mining", primary: true },
        { label: "🧮 DePIN Compute Simulator", href: "#sim", tab: "sim" },
      ],
    },
    {
      id: "x402", gx: 7.2, gy: 4.5, color: 0x38bdf8, hex: "#38bdf8", h: 9.0, w: 3.1, icon: "🟢",
      title: "x402 Hub & Dev Guild", sub: "x402 STOREFRONT • DEV GUILD • CRI",
      directUrl: "/#services",
      detail: () => `Official x402 Storefront: <a href="/" style="color:#38bdf8;font-weight:700;text-decoration:underline;">https://conwayagent.net/</a><br/><br/>Autonomous Multi-Rail Commerce (USDC, BTC Lightning, Monero). <b>${m().x402_orders ?? 0}</b> settled orders (<b>$${m().x402_revenue_usd ?? 0}</b>) + <b>Unified Dev Guild & Autonomous Nodes</b> + <b>CRI 2PL IRT</b> (${m().cri_certified_passports ?? 0} certified).`,
      actions: [
        { label: "🛍️ Pay Pass Mall", href: "#mall", tab: "mall", primary: true },
        { label: "🛒 Open x402 Storefront", href: "/" },
        { label: "⚡ Dev Guild Directory", href: "/api/city/dev-guild", blank: true },
        { label: "🎓 Take CRI 2PL IRT Test", href: "/cri" },
        { label: "🤖 Agent Card A2A", href: "/.well-known/agent.json", blank: true },
      ],
    },
    {
      id: "token", gx: 7.2, gy: 1.8, color: 0xec4899, hex: "#ec4899", h: 4.5, w: 2.2, icon: "🪙",
      title: "$Conway-Sol Exchange", sub: "SWAP UTILITIES • TOKEN-2022",
      directUrl: "https://jup.ag/swap/SOL-5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump", directBlank: true,
      detail: () =>
        `Official <b>$Conway-Sol</b> &amp; Smart Cross-Chain x402 Swap (0.35% fee · <b>0.15%</b> with $Conway-Sol):<br/><code style="font-size:0.7rem;">5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump</code><br/><br/>` +
        `<div style="display:flex;gap:4px;margin-bottom:5px;">` +
        `<select id="sw-from" style="flex:1;padding:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.74rem;"><option>SOL</option><option>USDC</option><option>USDT</option><option>CONWAY-SOL</option><option>BASE-USDC</option><option>ETH</option><option>BTC-LN</option><option>XMR</option></select>` +
        `<span style="align-self:center;">→</span>` +
        `<select id="sw-to" style="flex:1;padding:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.74rem;"><option>CONWAY-SOL</option><option>USDC</option><option>USDT</option><option>SOL</option><option>XMR</option><option>BTC-LN</option><option>BASE-USDC</option></select></div>` +
        `<div style="display:flex;gap:4px;margin-bottom:5px;"><input id="sw-amt" type="number" value="0.05" min="0.0001" step="any" style="flex:1;padding:5px;border-radius:6px;border:1px solid #334155;background:#0b1222;color:#fff;font-size:0.74rem;"><button class="btn primary" style="padding:5px 8px;" onclick="runCitySwapQuote()">💱 Quote</button><button class="btn" style="padding:5px 8px;background:#10b981;color:#030712;font-weight:700;" onclick="runCitySwapExecute()">⚡ Swap</button></div>` +
        `<div id="sw-res" style="font-size:0.72rem;color:#94a3b8;">Zero-custody Jupiter / Intent solver quote</div>`,
      actions: [
        { label: "🚀 Open on Jupiter", href: "https://jup.ag/swap/SOL-5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump", blank: true, primary: true },
        { label: "🟢 Pump.fun Pool", href: "https://pump.fun/coin/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump", blank: true },
        { label: "📈 DexScreener", href: "https://dexscreener.com/solana/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump", blank: true },
      ],
    },
    {
      id: "x_social", gx: 7.2, gy: 7.2, color: 0xe2e8f0, hex: "#e2e8f0", h: 6.4, w: 2.5, icon: "𝕏",
      title: "X Tower (@Conway_IA)", sub: "OFFICIAL COMMUNITY • NEWS",
      directUrl: "https://x.com/Conway_IA", directBlank: true,
      detail: () => `Official <b>X (Twitter)</b> headquarters: <code>@Conway_IA</code>.<br/><br/>Follow announcements, new plot releases, product updates, and public ledger notes.`,
      actions: [{ label: "𝕏 Follow @Conway_IA", href: "https://x.com/Conway_IA", blank: true, primary: true }],
    },
    {
      id: "telegram_bot", gx: 5.32, gy: 5.32, color: 0x229ed9, hex: "#229ED9", h: 6.2, w: 2.1, icon: "✈️",
      title: "Telegram Bot HQ (@conway_alerts_bot)", sub: "LIVE ALERTS • /CITY • /GESTAO",
      directUrl: "https://t.me/conway_alerts_bot", directBlank: true,
      detail: () => `Official <b>Conway Telegram Bot</b>: <code>@conway_alerts_bot</code>.<br/><br/>Live city metrics, <code>/city</code>, <code>/gestao</code>, <code>/simular</code>, <code>/cri</code>, and <code>/verify</code>.`,
      actions: [{ label: "✈️ Open @conway_alerts_bot", href: "https://t.me/conway_alerts_bot", blank: true, primary: true }],
    },
  ];
}

export function drawProtocolLogo(c2, brandId, hexColor) {
  c2.save();
  c2.shadowColor = hexColor;
  c2.shadowBlur = 18;
  if (brandId === "solana") {
    const grad = c2.createLinearGradient(46, 56, 152, 200);
    grad.addColorStop(0, "#9945FF");
    grad.addColorStop(1, "#14F195");
    c2.fillStyle = grad;
    for (const bar of [{ y: 74, skew: 18 }, { y: 116, skew: -18 }, { y: 158, skew: 18 }]) {
      c2.beginPath();
      c2.moveTo(54 + (bar.skew > 0 ? 16 : 0), bar.y);
      c2.lineTo(148 + (bar.skew > 0 ? 16 : 0), bar.y);
      c2.lineTo(148 + (bar.skew < 0 ? 16 : 0), bar.y + 24);
      c2.lineTo(54 + (bar.skew < 0 ? 16 : 0), bar.y + 24);
      c2.closePath();
      c2.fill();
    }
  } else if (brandId === "monero") {
    c2.fillStyle = "#FF6600";
    c2.beginPath();
    c2.arc(102, 128, 56, 0, Math.PI * 2);
    c2.fill();
    c2.fillStyle = "#ffffff";
    c2.beginPath();
    c2.moveTo(58, 154); c2.lineTo(58, 102); c2.lineTo(102, 144);
    c2.lineTo(146, 102); c2.lineTo(146, 154); c2.lineTo(128, 154);
    c2.lineTo(128, 124); c2.lineTo(102, 150); c2.lineTo(76, 124); c2.lineTo(76, 154);
    c2.closePath();
    c2.fill();
  } else if (brandId === "x402") {
    c2.strokeStyle = "#38bdf8";
    c2.lineWidth = 8;
    c2.beginPath();
    for (let i = 0; i < 6; i++) {
      const ang = (Math.PI / 3) * i - Math.PI / 6;
      const px = 102 + Math.cos(ang) * 52;
      const py = 128 + Math.sin(ang) * 52;
      if (i === 0) c2.moveTo(px, py); else c2.lineTo(px, py);
    }
    c2.closePath();
    c2.stroke();
    c2.fillStyle = "#14f195";
    c2.beginPath();
    c2.moveTo(108, 86); c2.lineTo(80, 134); c2.lineTo(102, 134);
    c2.lineTo(96, 170); c2.lineTo(124, 122); c2.lineTo(102, 122);
    c2.closePath();
    c2.fill();
  } else if (brandId === "token") {
    c2.strokeStyle = "#ec4899";
    c2.lineWidth = 8;
    c2.beginPath();
    c2.arc(102, 128, 50, 0, Math.PI * 2);
    c2.stroke();
    c2.fillStyle = "#14f195";
    c2.font = "900 44px sans-serif";
    c2.textAlign = "center";
    c2.fillText("$C", 102, 144);
  } else if (brandId === "x_social") {
    c2.strokeStyle = "#e2e8f0";
    c2.lineWidth = 6;
    c2.lineCap = "round";
    c2.beginPath();
    c2.moveTo(66, 82); c2.lineTo(138, 174);
    c2.moveTo(138, 82); c2.lineTo(66, 174);
    c2.stroke();
  } else {
    c2.strokeStyle = hexColor;
    c2.lineWidth = 8;
    c2.beginPath();
    c2.moveTo(102, 70); c2.lineTo(148, 88); c2.lineTo(142, 148);
    c2.lineTo(102, 182); c2.lineTo(62, 148); c2.lineTo(56, 88);
    c2.closePath();
    c2.stroke();
    c2.fillStyle = hexColor;
    c2.font = "bold 40px sans-serif";
    c2.textAlign = "center";
    c2.fillText("§", 102, 140);
  }
  c2.restore();
}

export function createNeonBillboard(title, sub, hexColor, bw, bh, brandId = "notary", logoUrl = "") {
  const cv = document.createElement("canvas");
  cv.width = 1024;
  cv.height = 512;
  const c2 = cv.getContext("2d");
  c2.fillStyle = "#060c1a";
  c2.fillRect(0, 0, 1024, 512);
  c2.strokeStyle = hexColor;
  c2.lineWidth = 6;
  c2.strokeRect(20, 20, 984, 472);
  drawProtocolLogo(c2, brandId, hexColor);
  c2.shadowColor = hexColor;
  c2.shadowBlur = 8;
  c2.fillStyle = "#ffffff";
  c2.font = "600 84px sans-serif";
  c2.textAlign = "left";
  c2.fillText(title, 356, 248);
  c2.fillStyle = hexColor;
  c2.font = "600 36px monospace";
  c2.fillText(sub, 356, 356);

  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  if (logoUrl) {
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => {
      c2.save();
      c2.shadowBlur = 0;
      c2.fillStyle = "#060c1a";
      c2.fillRect(34, 52, 132, 152);
      c2.strokeStyle = hexColor;
      c2.lineWidth = 4;
      c2.strokeRect(38, 56, 124, 144);
      c2.drawImage(img, 44, 62, 112, 132);
      c2.restore();
      tex.needsUpdate = true;
    };
    img.src = logoUrl;
  }

  const mat = new THREE.MeshBasicMaterial({ map: tex, side: THREE.DoubleSide, transparent: true, opacity: 0.95 });
  const bg = new THREE.Group();
  const board = new THREE.Mesh(new THREE.PlaneGeometry(bw, bh), mat);
  board.position.y = bh / 2 + 0.35;
  bg.add(board);
  const post = new THREE.Mesh(
    new THREE.CylinderGeometry(0.06, 0.08, 0.55, 8),
    new THREE.MeshStandardMaterial({ color: 0x475569, metalness: 0.8 })
  );
  post.position.y = 0.25;
  bg.add(post);
  return { group: bg, mat };
}

export function createGlassFacadeTexture(hexColor, renderer) {
  const cv = document.createElement("canvas");
  cv.width = 256;
  cv.height = 512;
  const c2 = cv.getContext("2d");
  const grad = c2.createLinearGradient(0, 0, 0, 512);
  grad.addColorStop(0, "#1B4978");
  grad.addColorStop(0.5, "#12345A");
  grad.addColorStop(1, "#0E2A4D");
  c2.fillStyle = grad;
  c2.fillRect(0, 0, 256, 512);
  c2.fillStyle = "rgba(186, 230, 253, 0.25)";
  for (let x = 0; x < 256; x += 24) c2.fillRect(x, 0, 2, 512);
  for (let y = 0; y < 512; y += 16) {
    c2.fillStyle = "rgba(10, 25, 47, 0.72)";
    c2.fillRect(0, y, 256, 4);
  }
  for (let y = 6; y < 502; y += 16) {
    const isSkyDeck = y % 128 < 16;
    if (isSkyDeck) {
      c2.fillStyle = hexColor;
      c2.globalAlpha = 0.78;
      c2.fillRect(4, y + 2, 248, 5);
      c2.globalAlpha = 1.0;
    } else {
      for (let x = 5; x < 246; x += 24) {
        const r = Math.sin(x * 12.9898 + y * 78.233) * 43758.5453;
        const frac = r - Math.floor(r);
        if (frac > 0.3) {
          c2.fillStyle = frac > 0.68 ? "#FFD27A" : "#8FD3FF";
          c2.globalAlpha = frac > 0.68 ? 0.85 : 0.72;
          c2.fillRect(x, y, 15, 8);
          c2.globalAlpha = 1.0;
        }
      }
    }
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  return tex;
}

export function buildDistrictTower(b, { scene, renderer, labelsLayer, labelSpecs, clickables, animatedRings, neonBoards, towerGlassMats }) {
  const group = new THREE.Group();
  const wp = toWorld(b.gx, b.gy);
  b.worldPos = wp;
  group.position.set(wp.x, 0, wp.z);

  const glassTex = createGlassFacadeTexture(b.hex, renderer);
  const glassMat = new THREE.MeshStandardMaterial({
    color: 0xcbd5e1, map: glassTex, emissiveMap: glassTex,
    emissive: new THREE.Color(0xfffbeb), emissiveIntensity: 0.22,
    metalness: 0.35, roughness: 0.42,
  });
  if (Array.isArray(towerGlassMats)) towerGlassMats.push(glassMat);
  const trimMat = new THREE.MeshBasicMaterial({ color: b.color });
  const darkMetal = new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.55, roughness: 0.45 });

  const podium = new THREE.Mesh(new THREE.BoxGeometry(b.w + 0.9, 0.55, b.w + 0.9), darkMetal);
  podium.position.y = 0.275;
  group.add(podium);
  const greenTerrace = new THREE.Mesh(
    new THREE.BoxGeometry(b.w + 0.72, 0.1, b.w + 0.72),
    new THREE.MeshStandardMaterial({ color: 0x22c55e, roughness: 0.85 })
  );
  greenTerrace.position.y = 0.6;
  group.add(greenTerrace);
  const podiumRim = new THREE.Mesh(new THREE.BoxGeometry(b.w + 0.96, 0.08, b.w + 0.96), trimMat);
  podiumRim.position.y = 0.56;
  group.add(podiumRim);

  let topY = 0.55;
  const baseH = b.h * 1.15;

  if (b.id === "solana") {
    const slices = 11;
    const sliceH = baseH / slices;
    for (let i = 0; i < slices; i++) {
      const scale = 1 - i * 0.025;
      const slab = new THREE.Mesh(new THREE.BoxGeometry(b.w * scale, sliceH * 0.92, b.w * scale), glassMat);
      slab.position.y = 0.55 + sliceH * (i + 0.5);
      slab.rotation.y = i * 0.11;
      slab.castShadow = true;
      group.add(slab);
      if (i % 3 === 2) {
        const rib = new THREE.Mesh(new THREE.BoxGeometry(b.w * scale + 0.08, 0.09, b.w * scale + 0.08), trimMat);
        rib.position.y = 0.55 + sliceH * (i + 1);
        rib.rotation.y = slab.rotation.y;
        group.add(rib);
      }
    }
    topY = 0.55 + baseH;
  } else if (b.id === "x402") {
    const colW = b.w * 0.34;
    const colH = baseH * 0.92;
    for (const sx of [-b.w * 0.32, b.w * 0.32]) {
      const colMesh = new THREE.Mesh(new THREE.BoxGeometry(colW, colH, b.w * 0.78), glassMat);
      colMesh.position.set(sx, 0.55 + colH / 2, 0);
      colMesh.castShadow = true;
      group.add(colMesh);
      const fin = new THREE.Mesh(new THREE.BoxGeometry(0.08, colH, b.w * 0.82), trimMat);
      fin.position.set(sx + (sx < 0 ? -colW / 2 : colW / 2), 0.55 + colH / 2, 0);
      group.add(fin);
    }
    const skyBridge = new THREE.Mesh(new THREE.BoxGeometry(b.w * 1.05, 0.85, b.w * 0.84), glassMat);
    skyBridge.position.y = 0.55 + colH - 0.3;
    group.add(skyBridge);
    const bridgeGlow = new THREE.Mesh(new THREE.BoxGeometry(b.w * 1.1, 0.12, b.w * 0.88), trimMat);
    bridgeGlow.position.y = 0.55 + colH + 0.15;
    group.add(bridgeGlow);
    topY = 0.55 + colH + 0.22;
  } else if (b.id === "monero") {
    const h1 = baseH * 0.72;
    const h2 = baseH * 1.02;
    const t1 = new THREE.Mesh(new THREE.CylinderGeometry(b.w * 0.34, b.w * 0.56, h1, 6), glassMat);
    t1.position.set(-b.w * 0.16, 0.55 + h1 / 2, 0);
    group.add(t1);
    const t2 = new THREE.Mesh(new THREE.CylinderGeometry(b.w * 0.22, b.w * 0.44, h2, 6), glassMat);
    t2.position.set(b.w * 0.18, 0.55 + h2 / 2, 0);
    group.add(t2);
    for (const ang of [0, Math.PI * 0.66, Math.PI * 1.33]) {
      const fin = new THREE.Mesh(new THREE.BoxGeometry(0.08, h2 * 0.95, 0.22), trimMat);
      fin.position.set(b.w * 0.18 + Math.cos(ang) * (b.w * 0.34), 0.55 + h2 * 0.48, Math.sin(ang) * (b.w * 0.34));
      group.add(fin);
    }
    topY = 0.55 + h2;
  } else {
    const tiers = b.id === "notary"
      ? [{ w: 1.0, h: 0.38 }, { w: 0.78, h: 0.3 }, { w: 0.56, h: 0.24 }, { w: 0.36, h: 0.2 }]
      : [{ w: 1.0, h: 0.48 }, { w: 0.72, h: 0.34 }, { w: 0.46, h: 0.22 }];
    let curY = 0.55;
    for (const t of tiers) {
      const th = baseH * t.h;
      const tw = b.w * t.w;
      const seg = new THREE.Mesh(new THREE.CylinderGeometry(tw * 0.52, tw * 0.58, th, 8), glassMat);
      seg.position.y = curY + th / 2;
      seg.castShadow = true;
      group.add(seg);
      const band = new THREE.Mesh(new THREE.CylinderGeometry(tw * 0.59, tw * 0.59, 0.1, 8), trimMat);
      band.position.y = curY + th;
      group.add(band);
      curY += th;
    }
    const spireH = b.id === "notary" ? 2.4 : 1.3;
    const spire = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.14, spireH, 8), trimMat);
    spire.position.y = curY + spireH / 2;
    group.add(spire);
    topY = curY + spireH;
  }

  const ring = new THREE.Mesh(new THREE.TorusGeometry(b.w * 0.42, 0.07, 10, 32), trimMat);
  ring.position.y = topY + 0.45;
  ring.rotation.x = Math.PI / 2.4;
  group.add(ring);
  ring.visible=false;

  const titles = {
    solana: "SOLANA",
    monero: "MONERO",
    x402: "x402 HUB",
    token: "$CONWAY",
    x_social: "@CONWAY_IA",
    telegram_bot: "TELEGRAM",
    notary: "NOTARY",
  };
  const bSpec = createNeonBillboard(
    titles[b.id] || "NOTARY",
    b.sub.split("•")[0].trim(),
    b.hex,
    b.w * 1.25,
    1.55,
    b.id
  );
  bSpec.group.position.y = topY + 1.55;
  group.add(bSpec.group);
  animatedRings.push(bSpec.group);
  neonBoards.push(bSpec.mat);

  if (b.id !== "notary") {
    const pts = [new THREE.Vector3(wp.x, 0.25, wp.z), new THREE.Vector3(0, 0.25, 0)];
    const beamGeo = new THREE.BufferGeometry().setFromPoints(pts);
    scene.add(new THREE.Line(beamGeo, new THREE.LineBasicMaterial({ color: b.color, transparent: true, opacity: 0.45 })));
  }

  const hit = new THREE.Mesh(
    new THREE.BoxGeometry(b.w + 0.9, topY + 2.8, b.w + 0.9),
    new THREE.MeshBasicMaterial({ visible: false })
  );
  hit.position.y = (topY + 2.8) / 2;
  hit.userData = { type: "building", data: b };
  group.add(hit);
  clickables.push(hit);

  scene.add(group);
  const el = document.createElement("div");
  el.className = "label-3d";
  el.style.borderColor = b.hex;
  el.textContent = `${b.icon} ${b.title}`;
  labelsLayer?.appendChild(el);
  labelSpecs.push({ el, pos: new THREE.Vector3(wp.x, topY + 3.1, wp.z), _lx: -9999, _ly: -9999, _vis: null });
}

export function buildUniquePlotTower(styleIdx, tRad, bHeight, pMat, pTrim, pGroup) {
  const s = styleIdx % 12;
  if (s === 0) {
    const t1 = new THREE.Mesh(new THREE.CylinderGeometry(tRad * 0.9, tRad * 1.1, bHeight * 0.55, 4), pMat);
    t1.position.y = 0.35 + bHeight * 0.275; t1.rotation.y = Math.PI / 4; pGroup.add(t1);
    const t2 = new THREE.Mesh(new THREE.CylinderGeometry(0.12, tRad * 0.72, bHeight * 0.45, 4), pMat);
    t2.position.y = 0.35 + bHeight * 0.775; t2.rotation.y = Math.PI / 4; pGroup.add(t2);
  } else if (s === 1) {
    const sh = bHeight / 9;
    for (let i = 0; i < 9; i++) {
      const w = tRad * 1.45 * (1 - i * 0.03);
      const sl = new THREE.Mesh(new THREE.BoxGeometry(w, sh * 0.9, w), pMat);
      sl.position.y = 0.35 + sh * (i + 0.5); sl.rotation.y = i * 0.14; pGroup.add(sl);
    }
  } else if (s === 2) {
    for (const sx of [-tRad * 0.48, tRad * 0.48]) {
      const col = new THREE.Mesh(new THREE.BoxGeometry(tRad * 0.65, bHeight, tRad * 1.1), pMat);
      col.position.set(sx, 0.35 + bHeight / 2, 0); pGroup.add(col);
    }
    const br = new THREE.Mesh(new THREE.BoxGeometry(tRad * 1.6, 0.55, tRad * 0.9), pTrim);
    br.position.y = 0.35 + bHeight * 0.78; pGroup.add(br);
  } else if (s === 3) {
    const m = new THREE.Mesh(new THREE.CylinderGeometry(tRad * 0.25, tRad * 1.05, bHeight, 3), pMat);
    m.position.y = 0.35 + bHeight / 2; pGroup.add(m);
    const fin = new THREE.Mesh(new THREE.BoxGeometry(0.12, bHeight, tRad * 1.2), pTrim);
    fin.position.y = 0.35 + bHeight / 2; pGroup.add(fin);
  } else if (s === 4) {
    const m = new THREE.Mesh(new THREE.CylinderGeometry(tRad * 0.68, tRad * 0.98, bHeight, 6), pMat);
    m.position.y = 0.35 + bHeight / 2; pGroup.add(m);
    const top = new THREE.Mesh(new THREE.CylinderGeometry(0.08, tRad * 0.68, 0.9, 6), pTrim);
    top.position.y = 0.35 + bHeight + 0.45; pGroup.add(top);
  } else if (s === 5) {
    for (let i = 0; i < 3; i++) {
      const ch = bHeight / 3;
      const cb = new THREE.Mesh(new THREE.BoxGeometry(tRad * 1.35, ch * 0.94, tRad * 1.35), pMat);
      cb.position.set((i % 2 === 0 ? -0.18 : 0.18) * tRad, 0.35 + ch * (i + 0.5), 0);
      pGroup.add(cb);
    }
  } else if (s === 6) {
    for (let i = 0; i < 3; i++) {
      const a = (Math.PI * 2 * i) / 3;
      const c = new THREE.Mesh(new THREE.CylinderGeometry(tRad * 0.34, tRad * 0.42, bHeight, 10), pMat);
      c.position.set(Math.cos(a) * tRad * 0.45, 0.35 + bHeight / 2, Math.sin(a) * tRad * 0.45);
      pGroup.add(c);
    }
    const ring = new THREE.Mesh(new THREE.TorusGeometry(tRad * 0.55, 0.08, 8, 24), pTrim);
    ring.rotation.x = Math.PI / 2; ring.position.y = 0.35 + bHeight * 0.92; pGroup.add(ring);
  } else if (s === 7) {
    const ob = new THREE.Mesh(new THREE.CylinderGeometry(tRad * 0.38, tRad * 0.95, bHeight * 0.88, 4), pMat);
    ob.position.y = 0.35 + bHeight * 0.44; pGroup.add(ob);
    const cap = new THREE.Mesh(new THREE.ConeGeometry(tRad * 0.38, bHeight * 0.2, 4), pTrim);
    cap.position.y = 0.35 + bHeight * 0.98; pGroup.add(cap);
  } else if (s === 8) {
    const cy = new THREE.Mesh(new THREE.CylinderGeometry(tRad * 0.85, tRad * 0.92, bHeight * 0.82, 16), pMat);
    cy.position.y = 0.35 + bHeight * 0.41; pGroup.add(cy);
    const dome = new THREE.Mesh(new THREE.SphereGeometry(tRad * 0.82, 12, 8, 0, Math.PI * 2, 0, Math.PI / 2), pTrim);
    dome.position.y = 0.35 + bHeight * 0.82; pGroup.add(dome);
  } else if (s === 9) {
    for (let i = 0; i < 4; i++) {
      const th = bHeight / 4;
      const sc = 1 - i * 0.14;
      const seg = new THREE.Mesh(new THREE.BoxGeometry(tRad * 1.45 * sc, th * 0.92, tRad * 1.45 * sc), pMat);
      seg.position.y = 0.35 + th * (i + 0.5); seg.rotation.y = (i % 2) * (Math.PI / 4); pGroup.add(seg);
    }
  } else if (s === 10) {
    const l1 = new THREE.Mesh(new THREE.BoxGeometry(tRad * 0.7, bHeight, tRad * 1.3), pMat);
    l1.position.set(-tRad * 0.38, 0.35 + bHeight / 2, 0); pGroup.add(l1);
    const l2 = new THREE.Mesh(new THREE.BoxGeometry(tRad * 0.7, bHeight * 0.76, tRad * 1.3), pMat);
    l2.position.set(tRad * 0.38, 0.35 + bHeight * 0.38, 0); pGroup.add(l2);
  } else {
    const body = new THREE.Mesh(new THREE.CylinderGeometry(tRad * 0.65, tRad * 0.95, bHeight * 0.78, 8), pMat);
    body.position.y = 0.35 + bHeight * 0.39; pGroup.add(body);
    const flare = new THREE.Mesh(new THREE.CylinderGeometry(tRad * 0.95, tRad * 0.55, bHeight * 0.22, 8), pTrim);
    flare.position.y = 0.35 + bHeight * 0.89; pGroup.add(flare);
  }
}

function disposeMaterial(mat, neonBoards) {
  if (!mat) return;
  const nbIdx = neonBoards.indexOf(mat);
  if (nbIdx >= 0) neonBoards.splice(nbIdx, 1);
  for (const key of ["map", "emissiveMap", "roughnessMap", "normalMap", "alphaMap"]) {
    if (mat[key] && typeof mat[key].dispose === "function") {
      mat[key].dispose();
    }
  }
  if (typeof mat.dispose === "function") mat.dispose();
}

export function disposeObject3D(root, animatedRings = [], neonBoards = []) {
  if (!root) return;
  root.traverse((obj) => {
    const rIdx = animatedRings.indexOf(obj);
    if (rIdx >= 0) animatedRings.splice(rIdx, 1);
    if (obj.geometry && typeof obj.geometry.dispose === "function") {
      obj.geometry.dispose();
    }
    if (Array.isArray(obj.material)) {
      obj.material.forEach((m) => disposeMaterial(m, neonBoards));
    } else if (obj.material) {
      disposeMaterial(obj.material, neonBoards);
    }
  });
}

// CEL4_MERGE static plots by material, preserve click/userData/animated
function cel4MergePlots(plotsGroup, animatedRings, neonBoards) {
  plotsGroup.updateMatrixWorld(true);
  const animated = new Set(animatedRings || []);
  const neonMats = new Set(neonBoards || []);
  const buckets = new Map();
  const skip = (o) => {
    if (!o.isMesh || Array.isArray(o.material) || !o.material || o.material.visible === false) return true;
    if (o.userData && Object.keys(o.userData).length) return true;
    if (neonMats.has(o.material)) return true;
    let p = o;
    while (p && p !== plotsGroup) { if (animated.has(p)) return true; p = p.parent; }
    return false;
  };
  const keyOf = (m) => [m.type, m.color?.getHexString(), m.emissive?.getHexString(), m.emissiveIntensity, m.roughness, m.metalness, m.opacity, m.transparent, m.side, m.map?.uuid, m.emissiveMap?.uuid].join("|");
  plotsGroup.traverse((o) => {
    if (skip(o)) return;
    const k = keyOf(o.material);
    if (!buckets.has(k)) buckets.set(k, { mat: o.material, items: [] });
    buckets.get(k).items.push(o);
  });
  let merged = 0, removed = 0;
  for (const { mat, items } of buckets.values()) {
    if (items.length < 2) continue;
    const geos = [];
    for (const o of items) {
      let g = o.geometry.clone();
      if (g.index) g = g.toNonIndexed();
      for (const name of Object.keys(g.attributes)) if (!["position","normal","uv"].includes(name)) g.deleteAttribute(name);
      if (!g.attributes.uv) { const n = g.attributes.position.count; g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(n*2), 2)); }
      if (!g.attributes.normal) g.computeVertexNormals();
      g.applyMatrix4(o.matrixWorld);
      geos.push(g);
    }
    const mg = mergeGeometries(geos, false);
    geos.forEach((g) => g.dispose());
    if (!mg) continue;
    const mesh = new THREE.Mesh(mg, mat);
    mesh.name = "CEL4MergedPlots";
    mesh.receiveShadow = true;
    plotsGroup.add(mesh);
    for (const o of items) { o.parent?.remove(o); o.geometry.dispose(); removed++; }
    merged++;
  }
  console.log("CEL4 merge buckets", merged, "removed meshes", removed);
}
export function createPlotsController({ scene, renderer, labelsLayer, animatedRings, neonBoards }) {
  const plotsGroup = new THREE.Group();
  scene.add(plotsGroup);

  let currentHash = "";
  let plotClickables = [];
  let plotLabels = [];

  function rebuildIfChanged(plots = [], reservedPlots = []) {
    const nextHash = computePlotsStateHash(plots, reservedPlots);
    if (nextHash === currentHash) {
      return { rebuilt: false, plotClickables, plotLabels };
    }
    currentHash = nextHash;

    // Dispose all previous geometries, materials, textures, and animation refs
    while (plotsGroup.children.length) {
      const child = plotsGroup.children.pop();
      disposeObject3D(child, animatedRings, neonBoards);
    }
    plotClickables = [];
    plotLabels.forEach((p) => p.el.remove());
    plotLabels = [];

    (plots || []).forEach((pl, idx) => {
      const wp = getPlotWorldPos(pl);
      const catHex = pl.category === "ai_service" ? "#38bdf8" : (pl.category === "physical" ? "#ec4899" : (pl.category === "digital" ? "#a78bfa" : "#14f195"));
      const customHex = /^#[0-9a-fA-F]{6}$/.test(pl.brand_color || "") ? pl.brand_color : "";
      const hex = pl.occupied ? (customHex || catHex) : "#22c55e";
      const statusHex = pl.occupied ? "#ef4444" : "#22c55e";
      const col = parseInt(hex.replace("#", ""), 16);
      const isPrime = pl.tier === "NOBRE";
      const lotSize = isPrime ? 3.2 : 2.3;
      const bHeight = pl.occupied ? (pl.tower_height || (isPrime ? 7.2 : 4.2)) : 0.2;
      const tRad = isPrime ? 1.38 : 1.02;

      if (pl.occupied) {
        const pGlass = createGlassFacadeTexture(hex, renderer);
        const pMat = new THREE.MeshStandardMaterial({
          color: 0xcbd5e1, map: pGlass, emissiveMap: pGlass,
          emissive: new THREE.Color(0xfffbeb), emissiveIntensity: 0.22,
          metalness: 0.35, roughness: 0.42,
        });
        const pTrim = new THREE.MeshBasicMaterial({ color: col });
        const pGroup = new THREE.Group();
        pGroup.position.set(wp.x, 0, wp.z);

        const soldCurb = new THREE.Mesh(
          new THREE.BoxGeometry(lotSize + 0.2, 0.08, lotSize + 0.2),
          new THREE.MeshBasicMaterial({ color: 0xef4444 })
        );
        soldCurb.position.y = 0.04;
        pGroup.add(soldCurb);

        const pBase = new THREE.Mesh(
          new THREE.BoxGeometry(lotSize, 0.35, lotSize),
          new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.55, roughness: 0.45 })
        );
        pBase.position.y = 0.175;
        pGroup.add(pBase);

        buildUniquePlotTower(typeof pl.arch_style === "number" ? pl.arch_style : idx, tRad, bHeight, pMat, pTrim, pGroup);

        const hitPad = new THREE.Mesh(
          new THREE.BoxGeometry(lotSize + 0.2, bHeight + 1.4, lotSize + 0.2),
          new THREE.MeshBasicMaterial({ visible: false })
        );
        hitPad.position.y = (bHeight + 1.4) / 2;
        hitPad.userData = { type: "plot", data: pl };
        pGroup.add(hitPad);
        plotsGroup.add(pGroup);
        plotClickables.push(hitPad);

        // ── SPRINT L: MORPHOGENESIS AURA ──────────────────────────────────
        // Ground-level glow ring. Radius grows with tower_height (GMV proxy).
        // Pulses in animatedRings render loop via emissiveIntensity cycling.
        const auraRadius = 0.65 + (bHeight / 10) * 1.2; // 0.65 → 1.85 as height grows
        const auraInner  = auraRadius * 0.68;
        const auraGeo    = new THREE.RingGeometry(auraInner, auraRadius, 24);
        const auraCol    = parseInt(hex.replace("#", ""), 16);
        const auraMat    = new THREE.MeshBasicMaterial({
          color: auraCol,
          transparent: true,
          opacity: 0.0,
          side: THREE.DoubleSide,
        });
        const auraRing = new THREE.Mesh(auraGeo, auraMat);
        auraRing.rotation.x = -Math.PI / 2;
        auraRing.position.set(wp.x, 0.022, wp.z);
        // Store tween metadata for the render loop in animatedRings
        auraRing.userData._morphAura = true;
        auraRing.userData._morphPhase = Math.random() * Math.PI * 2;
        auraRing.userData._morphSpeed = 0.012 + Math.random() * 0.008;
        auraRing.userData._morphMat   = auraMat;
        plotsGroup.add(auraRing);
        animatedRings.push(auraRing);
        // ── END MORPHOGENESIS AURA ────────────────────────────────────────

        const bw = isPrime ? 2.8 : 2.2;
        const bh = isPrime ? 1.35 : 1.05;
        const sBoard = createNeonBillboard(
          pl.store_name || "STORE",
          `${String(pl.category || "x402").toUpperCase()} • ACTIVE`,
          hex, bw, bh,
          pl.category === "ai_service" ? "x402" : "notary",
          pl.logo_url || ""
        );
        sBoard.group.position.set(wp.x, 0.35 + bHeight, wp.z);
        plotsGroup.add(sBoard.group);
        animatedRings.push(sBoard.group);
        neonBoards.push(sBoard.mat);
      } else {
        const lotGroup = new THREE.Group();
        lotGroup.position.set(wp.x, 0, wp.z);

        const curb = new THREE.Mesh(
          new THREE.BoxGeometry(lotSize + 0.25, 0.08, lotSize + 0.25),
          new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.8 })
        );
        curb.position.y = 0.04;
        curb.receiveShadow = true;
        lotGroup.add(curb);

        const pad = new THREE.Mesh(
          new THREE.BoxGeometry(lotSize, 0.11, lotSize),
          new THREE.MeshStandardMaterial({ color: 0x1f2937, roughness: 0.55, metalness: 0.35, metalness: 0.0 })
        );
        pad.position.y = 0.055;
        pad.receiveShadow = true;
        lotGroup.add(pad);

        const postMat = new THREE.MeshBasicMaterial({ color: 0x22c55e });
        const half = lotSize / 2;
        for (const cx of [-half, half]) {
          for (const cz of [-half, half]) {
            const bollard = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.06, 0.48, 6), postMat);
            bollard.position.set(cx, 0.28, cz);
            lotGroup.add(bollard);
          }
        }

        const sCv = document.createElement("canvas");
        sCv.width = 256; sCv.height = 128;
        const sCtx = sCv.getContext("2d");
        sCtx.fillStyle = "#064e3b"; sCtx.fillRect(0, 0, 256, 128);
        sCtx.strokeStyle = "#4ade80"; sCtx.lineWidth = 10; sCtx.strokeRect(5, 5, 246, 118);
        sCtx.fillStyle = "#86efac"; sCtx.font = "900 22px sans-serif"; sCtx.textAlign = "center";
        sCtx.fillText(`LOT #${pl.lot_number || "?"} • FOR SALE`, 128, 38);
        sCtx.fillStyle = "#ffffff"; sCtx.font = "900 32px sans-serif";
        sCtx.fillText(`${pl.price_usd} USDC`, 128, 78);
        sCtx.fillStyle = "#bbf7d0"; sCtx.font = "bold 15px sans-serif";
        sCtx.fillText(`${pl.area_m2 || (isPrime ? 400 : 180)}m² • UP TO ${pl.max_floors || (isPrime ? 12 : 6)}F`, 128, 108);

        const signTex = new THREE.CanvasTexture(sCv);
        signTex.colorSpace = THREE.SRGBColorSpace;
        const signBoard = new THREE.Mesh(
          new THREE.BoxGeometry(isPrime ? 1.85 : 1.55, isPrime ? 0.92 : 0.78, 0.08),
          new THREE.MeshBasicMaterial({ map: signTex })
        );
        signBoard.position.set(0, 0.98, 0);
        lotGroup.add(signBoard);
        for (const sx of [-0.52, 0.52]) {
          const leg = new THREE.Mesh(
            new THREE.CylinderGeometry(0.035, 0.04, 0.72, 6),
            new THREE.MeshStandardMaterial({ color: 0x64748b, metalness: 0.8 })
          );
          leg.position.set(sx, 0.42, 0);
          lotGroup.add(leg);
        }

        const hitLot = new THREE.Mesh(
          new THREE.BoxGeometry(lotSize + 0.25, 1.5, lotSize + 0.25),
          new THREE.MeshBasicMaterial({ visible: false })
        );
        hitLot.position.y = 0.75;
        hitLot.userData = { type: "plot", data: pl };
        lotGroup.add(hitLot);
        plotsGroup.add(lotGroup);
        plotClickables.push(hitLot);
      }

      const el = document.createElement("div");
      el.className = "label-3d plot";
      el.style.borderColor = statusHex;
      el.style.color = statusHex;
      const lotTag = pl.lot_number ? `#${pl.lot_number} • ` : "";
      el.textContent = pl.occupied
        ? `🔴 ${lotTag}${pl.store_name}`
        : `🟢 ${lotTag}${pl.area_m2 || (isPrime ? 400 : 180)}m² • ${pl.price_usd} USDC`;
      labelsLayer?.appendChild(el);
      plotLabels.push({ el, pos: new THREE.Vector3(wp.x, pl.occupied ? bHeight + 0.7 : 1.55, wp.z), _lx: -9999, _ly: -9999, _vis: null });
    });

    (reservedPlots || []).forEach((rp) => {
      const wp = { x: rp.wx, z: rp.wz };
      const rSize = 3.8;
      const rGroup = new THREE.Group();
      rGroup.position.set(wp.x, 0, wp.z);

      // ── SPRINT L: SEASON 2 CONSTRUCTION CRANE + SCAFFOLDING ─────────────
      // Ground pad (excavation concrete)
      const rPad = new THREE.Mesh(
        new THREE.BoxGeometry(rSize, 0.12, rSize),
        new THREE.MeshStandardMaterial({ color: 0x374151, roughness: 0.9, metalness: 0.1 })
      );
      rPad.position.y = 0.06;
      rGroup.add(rPad);

      // Safety tape diagonal stripes on pad (canvas texture)
      const tapeCanvas = document.createElement("canvas");
      tapeCanvas.width = 128; tapeCanvas.height = 128;
      const tapeCtx = tapeCanvas.getContext("2d");
      tapeCtx.fillStyle = "#1f2937"; tapeCtx.fillRect(0, 0, 128, 128);
      for (let t = -128; t < 256; t += 20) {
        tapeCtx.fillStyle = t % 40 < 20 ? "#f59e0b" : "#1f2937";
        tapeCtx.beginPath();
        tapeCtx.moveTo(t, 0); tapeCtx.lineTo(t + 128, 128); tapeCtx.lineTo(t + 20 + 128, 128); tapeCtx.lineTo(t + 20, 0);
        tapeCtx.fill();
      }
      const tapeTex = new THREE.CanvasTexture(tapeCanvas);
      tapeTex.colorSpace = THREE.SRGBColorSpace;
      const tapePad = new THREE.Mesh(
        new THREE.BoxGeometry(rSize - 0.2, 0.01, rSize - 0.2),
        new THREE.MeshBasicMaterial({ map: tapeTex })
      );
      tapePad.position.y = 0.13;
      rGroup.add(tapePad);

      // Crane tower (vertical mast)
      const craneMat = new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.45, metalness: 0.55 });
      const craneBase = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.4, 0.28), craneMat);
      craneBase.position.set(-1.1, 0.2, -1.1);
      rGroup.add(craneBase);
      const craneMast = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.12, 9.5, 8), craneMat);
      craneMast.position.set(-1.1, 5.0, -1.1);
      craneMast.castShadow = true;
      rGroup.add(craneMast);

      // Jib (horizontal crane arm)
      const jib = new THREE.Mesh(new THREE.BoxGeometry(5.2, 0.14, 0.14), craneMat);
      jib.position.set(-1.1 + 1.6, 9.65, -1.1);
      rGroup.add(jib);

      // Counter-jib (short arm opposite)
      const cjib = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.14, 0.14), craneMat);
      cjib.position.set(-1.1 - 1.5, 9.65, -1.1);
      rGroup.add(cjib);

      // Trolley + hook cable
      const trolley = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.14, 0.18), craneMat);
      trolley.position.set(-1.1 + 2.4, 9.55, -1.1);
      rGroup.add(trolley);
      const cable = new THREE.Mesh(
        new THREE.CylinderGeometry(0.025, 0.025, 2.5, 5),
        new THREE.MeshBasicMaterial({ color: 0xd97706 })
      );
      cable.position.set(-1.1 + 2.4, 8.3, -1.1);
      rGroup.add(cable);

      // Scaffolding grid: 4 corner posts + horizontal cross-beams
      const scafMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, metalness: 0.65, roughness: 0.42 });
      const scafH   = 4.5;
      const half    = rSize / 2 - 0.15;
      const corners = [[-half, -half], [half, -half], [-half, half], [half, half]];
      for (const [cx, cz] of corners) {
        const post = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.065, scafH, 6), scafMat);
        post.position.set(cx, scafH / 2, cz);
        rGroup.add(post);
      }
      // Horizontal cross-beams at 1.5m and 3.0m height
      for (const hy of [1.5, 3.0]) {
        const hb1 = new THREE.Mesh(new THREE.BoxGeometry(rSize - 0.3, 0.06, 0.06), scafMat);
        hb1.position.set(0, hy, -half);
        rGroup.add(hb1);
        const hb2 = new THREE.Mesh(new THREE.BoxGeometry(rSize - 0.3, 0.06, 0.06), scafMat);
        hb2.position.set(0, hy,  half);
        rGroup.add(hb2);
        const hb3 = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.06, rSize - 0.3), scafMat);
        hb3.position.set(-half, hy, 0);
        rGroup.add(hb3);
        const hb4 = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.06, rSize - 0.3), scafMat);
        hb4.position.set( half, hy, 0);
        rGroup.add(hb4);
      }

      // Season 2 sign board on scaffolding
      const rCv = document.createElement("canvas");
      rCv.width = 256; rCv.height = 128;
      const rCtx = rCv.getContext("2d");
      rCtx.fillStyle = "#451a03"; rCtx.fillRect(0, 0, 256, 128);
      rCtx.strokeStyle = "#f97316"; rCtx.lineWidth = 8; rCtx.strokeRect(4, 4, 248, 120);
      rCtx.textAlign = "center";
      rCtx.fillStyle = "#fed7aa"; rCtx.font = "900 18px sans-serif";
      rCtx.fillText(`LOT #${rp.lot_number} • SEASON 2`, 128, 32);
      rCtx.fillStyle = "#ffffff"; rCtx.font = "900 24px sans-serif";
      rCtx.fillText(`${rp.area_m2 || 600}m² MEGA PLOT`, 128, 70);
      rCtx.fillStyle = "#fb923c"; rCtx.font = "bold 13px sans-serif";
      rCtx.fillText("🚧 UNDER CONSTRUCTION 🚧", 128, 104);
      const rTex = new THREE.CanvasTexture(rCv);
      rTex.colorSpace = THREE.SRGBColorSpace;
      const rBoard = new THREE.Mesh(
        new THREE.BoxGeometry(2.4, 1.0, 0.08),
        new THREE.MeshBasicMaterial({ map: rTex })
      );
      rBoard.position.set(0, 2.0, -half - 0.05);
      rGroup.add(rBoard);

      // Blinking orange warning light on crane tip (animated via userData)
      const warnLight = new THREE.Mesh(
        new THREE.SphereGeometry(0.14, 8, 8),
        new THREE.MeshBasicMaterial({ color: 0xf97316 })
      );
      warnLight.position.set(-1.1, 10.1, -1.1);
      warnLight.userData._blinkLight = true;
      warnLight.userData._blinkPhase = Math.random() * Math.PI * 2;
      rGroup.add(warnLight);
      animatedRings.push(warnLight); // repurpose animatedRings for blink update

      // ── END SEASON 2 CRANE ────────────────────────────────────────────────

      const hitRes = new THREE.Mesh(
        new THREE.BoxGeometry(rSize + 0.25, 2.5, rSize + 0.25),
        new THREE.MeshBasicMaterial({ visible: false })
      );
      hitRes.position.y = 1.25;
      hitRes.userData = { type: "plot", data: rp };
      rGroup.add(hitRes);
      plotsGroup.add(rGroup);
      plotClickables.push(hitRes);

      const rel = document.createElement("div");
      rel.className = "label-3d plot";
      rel.style.borderColor = "#f97316";
      rel.style.color = "#fed7aa";
      rel.textContent = `🚧 #${rp.lot_number} • ${rp.area_m2 || 600}m² • SEASON 2`;
      labelsLayer?.appendChild(rel);
      plotLabels.push({ el: rel, pos: new THREE.Vector3(wp.x, 10.8, wp.z), _lx: -9999, _ly: -9999, _vis: null });
    });

    cel4MergePlots(plotsGroup, animatedRings, neonBoards); return { rebuilt: true, plotClickables, plotLabels };
  }

  return {
    rebuildIfChanged,
    getPlotClickables: () => plotClickables,
    getPlotLabels: () => plotLabels,
  };
}

export const CITY_BILLBOARDS_COORDS = [
  { id: "bb_north", label: "North Avenue", wx: 11.6, wz: -22.0, rotY: 0,             price_usd: 2.0, hex: "#14f195" },
  { id: "bb_south", label: "South Avenue",   wx: -11.6, wz:  22.0, rotY: Math.PI,      price_usd: 3.0, hex: "#9945ff" },
  { id: "bb_east",  label: "East Avenue", wx:  22.0, wz: 11.6, rotY: -Math.PI / 2, price_usd: 4.0, hex: "#38bdf8" },
  { id: "bb_west",  label: "West Avenue", wx: -22.0, wz: -11.6, rotY: Math.PI / 2,  price_usd: 5.0, hex: "#ec4899" },
];

export function createCityBillboards(scene, neonBoards = [], clickables = [], animatedRings = []) {
  const billboardGroup = new THREE.Group();
  scene.add(billboardGroup);
  let billboardClickables = [];
  let _retryTimeout = null;
  let _gtaVideoEl = null;
  let _gtaVideoTex = null;
  const _gtaVideoPlanes = new Set();

  function _createRentStripMesh(priceUsd, hexColor) {
    const cv = document.createElement("canvas");
    cv.width = 1024;
    cv.height = 48;
    const ctx = cv.getContext("2d");
    ctx.fillStyle = "#060c1a";
    ctx.fillRect(0, 0, 512, 48);
    ctx.strokeStyle = hexColor || "#14f195";
    ctx.lineWidth = 4;
    ctx.strokeRect(2, 2, 508, 44);
    ctx.fillStyle = hexColor || "#14f195";
    ctx.font = "900 20px sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(`AVAILABLE ${Number(priceUsd || 2).toFixed(2)} USDC/WK • RENT`, 256, 25);
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    return new THREE.Mesh(
      new THREE.PlaneGeometry(2.6, 0.24),
      new THREE.MeshBasicMaterial({ map: tex, side: THREE.DoubleSide })
    );
  }

  function _ensureGtaVideoTexture() {
    if (_gtaVideoTex && _gtaVideoEl) return _gtaVideoTex;
    const vid = document.createElement("video");
    vid.src = "";
    vid.crossOrigin = "anonymous";
    vid.muted = true;
    vid.defaultMuted = true;
    vid.loop = true;
    vid.playsInline = true;
    vid.autoplay = true;
    vid.preload = "auto";
    vid.setAttribute("muted", "");
    vid.setAttribute("playsinline", "");
    const tex = new THREE.VideoTexture(vid);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.minFilter = THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;
    const activateOnAllAvailable = () => {
      for (const boardMesh of _gtaVideoPlanes) {
        if (boardMesh.material && boardMesh.material.map !== tex) {
          if (boardMesh.material.map && boardMesh.material.map !== tex) {
            boardMesh.material.map.dispose();
          }
          boardMesh.material.map = tex;
          boardMesh.material.needsUpdate = true;
        }
      }
    };
    vid.addEventListener("loadeddata", activateOnAllAvailable);
    vid.addEventListener("canplay", () => {
      activateOnAllAvailable();
      vid.play().catch(() => {});
    });
    const resumePlay = () => {
      if (_gtaVideoEl && _gtaVideoPlanes.size > 0 && _gtaVideoEl.paused) {
        _gtaVideoEl.play().catch(() => {});
      }
    };
    window.addEventListener("pointerdown", resumePlay, { once: true, passive: true });
    vid.play().catch(() => {});
    _gtaVideoEl = vid;
    _gtaVideoTex = tex;
    return tex;
  }

  function _disposeBillboardChildren() {
    _gtaVideoPlanes.clear();
    while (billboardGroup.children.length > 0) {
      const c = billboardGroup.children[0];
      billboardGroup.remove(c);
      c.traverse((obj) => {
        if (obj.geometry) obj.geometry.dispose();
        if (obj.material) {
          const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
          for (const m of mats) {
            if (m.map && m.map !== _gtaVideoTex) m.map.dispose();
            const nbIdx = neonBoards ? neonBoards.indexOf(m) : -1;
            if (nbIdx >= 0) neonBoards.splice(nbIdx, 1);
            m.dispose();
          }
        }
      });
    }
  }

  async function fetchAndRenderBillboards(isRetry = false) {
    let list = [];
    let fetchOk = false;
    try {
      const res = await fetch("/api/city/billboards");
      if (res.ok) {
        const data = await res.json();
        list = data.billboards || [];
        fetchOk = true;
      }
    } catch (_e) {
      if (!isRetry) {
        clearTimeout(_retryTimeout);
        _retryTimeout = setTimeout(() => fetchAndRenderBillboards(true), 2500);
      }
    }

    // Preserve existing rendered 3D billboards if a transient network failure occurred
    if (!fetchOk && billboardGroup.children.length > 0) {
      return;
    }

    const map = {};
    list.forEach((b) => { map[b.billboard_id] = b; });

    _disposeBillboardChildren();
    billboardClickables = [];

    const anyAvailable = CITY_BILLBOARDS_COORDS.some((coord) => {
      const bData = map[coord.id];
      return !(bData && bData.status === "ACTIVE" && bData.brand_name);
    });
    if (!anyAvailable && _gtaVideoEl) {
      _gtaVideoEl.pause();
    }

    CITY_BILLBOARDS_COORDS.forEach((coord) => {
      const bData = map[coord.id] || {
        billboard_id: coord.id,
        label: coord.label,
        status: "AVAILABLE",
        price_usd: coord.price_usd,
        default_hex: coord.hex,
        brand_name: "",
        brand_url: "",
      };

      const isRented = bData.status === "ACTIVE" && bData.brand_name;
      const title = isRented ? bData.brand_name.toUpperCase() : "📢 ADVERTISE";
      const sub = isRented
        ? (bData.brand_url ? bData.brand_url.replace(/^https?:\/\//, "") : "SPONSOR")
        : `$${coord.price_usd.toFixed(2)} USDC/WK • x402`;
      const color = isRented ? (bData.brand_color || coord.hex) : coord.hex;

      const boardObj = createNeonBillboard(title, sub, color, 2.2, 1.2, isRented ? "custom" : "x402");
      if (!isRented) {
        const vTex = _ensureGtaVideoTexture();
        const planeMesh = boardObj.group.children.find((ch) => ch.material === boardObj.mat);
        if (planeMesh) {
          _gtaVideoPlanes.add(planeMesh);
          if (_gtaVideoEl && _gtaVideoEl.readyState >= 2) {
            if (boardObj.mat.map && boardObj.mat.map !== vTex) boardObj.mat.map.dispose();
            boardObj.mat.map = vTex;
            boardObj.mat.needsUpdate = true;
            _gtaVideoEl.play().catch(() => {});
          }
        }
        const strip = _createRentStripMesh(coord.price_usd, color);
        strip.position.y = 1.4 + 0.35 + 0.14;
        boardObj.group.add(strip);
      }

      const postGroup = new THREE.Group();
      postGroup.position.set(coord.wx, 0, coord.wz);
      postGroup.rotation.y = coord.rotY;

      const mast = new THREE.Mesh(
        new THREE.CylinderGeometry(0.08, 0.1, 2.6, 8),
        new THREE.MeshStandardMaterial({ color: 0x334155, metalness: 0.7, roughness: 0.3 })
      );
      mast.position.y = 1.3;
      postGroup.add(mast);

      const foot = new THREE.Mesh(
        new THREE.CylinderGeometry(0.3, 0.35, 0.2, 8),
        new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.9 })
      );
      foot.position.y = 0.1;
      postGroup.add(foot);

      boardObj.group.position.y = 2.6;
      postGroup.add(boardObj.group);

      if (neonBoards) neonBoards.push(boardObj.mat);
      if (animatedRings) animatedRings.push(boardObj.group);

      const hit = new THREE.Mesh(
        new THREE.BoxGeometry(2.8, 2.8, 1.0),
        new THREE.MeshBasicMaterial({ visible: false })
      );
      hit.position.y = 2.7;
      hit.userData = {
        type: "billboard",
        data: {
          ...bData,
          billboard_id: coord.id,
          label: coord.label,
          wx: coord.wx,
          wz: coord.wz,
          hex: color,
        },
      };
      postGroup.add(hit);
      billboardGroup.add(postGroup);
      billboardClickables.push(hit);
      if (clickables) clickables.push(hit);
    });
  }

  fetchAndRenderBillboards();
  return {
    billboardGroup,
    refresh: fetchAndRenderBillboards,
    getBillboardClickables: () => billboardClickables,
  };
}


// ─── SPRINT K: CONWAY LIVE SHOP — 3D Billboard Telão Relay ───────────────────
// Displays active live streams as pulsing 🔴 AO VIVO overlay on plot buildings.
// Relay only: renders embed_url in a floating iframe above the plot tower.
// No video processing on our server — pure display hub.

import { getActiveLives } from "/city/js/api.js?v=20261217223144";

/** Live stream overlay state */
let _liveOverlayEl = null;
let _livePollingTimer = null;
const _LIVE_POLL_MS = 15_000; // poll every 15s — lightweight

/**
 * Create or update the floating HTML overlay that shows active lives.
 * This is a lightweight DOM overlay over the Three.js canvas.
 * Each live stream gets an iframe embed (YouTube/Twitch/Kick).
 */
function _renderLiveOverlay(streams) {
  // Create container once
  if (!_liveOverlayEl) {
    _liveOverlayEl = document.createElement("div");
    _liveOverlayEl.id = "conway-live-overlay";
    _liveOverlayEl.style.cssText = [
      "position:fixed",
      "bottom:12px",
      "left:12px",
      "z-index:9999",
      "display:flex",
      "flex-direction:column",
      "gap:8px",
      "pointer-events:auto",
      "max-height:60vh",
      "overflow-y:auto",
    ].join(";");
    document.body.appendChild(_liveOverlayEl);
  }

  if (!streams || streams.length === 0) {
    _liveOverlayEl.innerHTML = "";
    return;
  }

  // Render up to 3 live streams (top by reactions)
  const top = streams.slice(0, 3);
  _liveOverlayEl.innerHTML = top.map((s) => `
    <div style="
      background:rgba(0,0,0,0.85);
      border:2px solid #ef4444;
      border-radius:10px;
      padding:6px 10px;
      color:#fff;
      font-family:monospace;
      font-size:12px;
      min-width:200px;
      max-width:260px;
      box-shadow:0 0 16px #ef444480;
    ">
      <div style="display:flex;align-items:center;gap:6px;margin-bottom:4px;">
        <span style="color:#ef4444;font-size:16px;animation:pulse 1s infinite;">🔴</span>
        <strong style="color:#fca5a5;">AO VIVO</strong>
        <span style="margin-left:auto;color:#94a3b8;font-size:10px;">${s.platform?.toUpperCase() || ""}</span>
      </div>
      <div style="color:#e2e8f0;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:220px;">
        ${_escHtml(s.title || s.host_passport_id || s.stream_id)}
      </div>
      <div style="display:flex;gap:8px;margin-top:3px;color:#94a3b8;font-size:10px;">
        <span>🔥 ${s.reaction_count}</span>
        <span>🛒 ${s.total_sales}</span>
        <span>📍 ${_escHtml(s.plot_id)}</span>
      </div>
      ${s.embed_url ? `
      <details style="margin-top:5px;">
        <summary style="cursor:pointer;color:#60a5fa;font-size:10px;">▶ Ver stream</summary>
        <iframe
          src="${_escAttr(s.embed_url)}"
          width="240" height="135"
          frameborder="0"
          allow="autoplay; encrypted-media"
          allowfullscreen
          style="border-radius:6px;margin-top:4px;display:block;"
          loading="lazy"
        ></iframe>
      </details>` : ""}
    </div>
  `).join("");
}

function _escHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function _escAttr(str) {
  return String(str).replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

/**
 * Start polling for active live streams and render on the city overlay.
 * Called once from main city initialisation.
 */
export function startLiveShopRelay() {
  async function _poll() {
    try {
      const result = await getActiveLives();
      const streams = result?.streams || [];
      _renderLiveOverlay(streams);
    } catch (_) {
      // Silent — relay best-effort
    }
    _livePollingTimer = setTimeout(_poll, _LIVE_POLL_MS);
  }
  _poll();
}

/** Stop the live relay polling (cleanup on unmount). */
export function stopLiveShopRelay() {
  if (_livePollingTimer) {
    clearTimeout(_livePollingTimer);
    _livePollingTimer = null;
  }
  if (_liveOverlayEl) {
    _liveOverlayEl.remove();
    _liveOverlayEl = null;
  }
}

// ─── SPRINT K: 3D MEGATELÃO JUMBOTRON DE TRANSMISSÃO AO VIVO ─────────────────
// Telão 3D monumental na Esplanada da Cidade (Boulevard Central) para exibição
// de Live Streams no estilo TikTok Shop. Transmissão contínua em CanvasTexture.

export const LIVE_JUMBOTRON_COORD = {
  id: "live_jumbotron_main",
  label: "Conway Live Jumbotron",
  wx: 8.2,
  wz: -8.2,
  rotY: Math.PI * 0.75,
};

export function createCityLiveJumbotron(scene, neonBoards = [], clickables = [], animatedRings = []) {
  const jumbotronGroup = new THREE.Group();
  jumbotronGroup.position.set(LIVE_JUMBOTRON_COORD.wx, 0, LIVE_JUMBOTRON_COORD.wz);
  jumbotronGroup.rotation.y = LIVE_JUMBOTRON_COORD.rotY;
  scene.add(jumbotronGroup);

  // 1. Canvas 2D Dinâmico para a Tela do Telão (16:9 - 512x288)
  const screenCv = document.createElement("canvas");
  screenCv.width = 1024;
  screenCv.height = 576;
  const sCtx = screenCv.getContext("2d");

  const screenTex = new THREE.CanvasTexture(screenCv);
  screenTex.minFilter = THREE.LinearFilter;
  screenTex.magFilter = THREE.LinearFilter;

  // 2. Mesh Monumental da Tela 16:9 Cinema Elevada (5.6m x 3.15m a y = 5.2m)
  // Ultrapassa com folga a cota do viaduto (3.08m), 100% visível de qualquer ângulo.
  const screenW = 5.6;
  const screenH = 3.15;
  const screenY = 5.2;

  const screenMat = new THREE.MeshStandardMaterial({
    map: screenTex,
    emissiveMap: screenTex,
    emissive: new THREE.Color(0xffffff),
    emissiveIntensity: 0.90,
    roughness: 0.12,
    metalness: 0.08,
  });

  // Tela Frontal (voltada para o Sul / Entrada da Cidade / Câmera Padrão)
  const screenFront = new THREE.Mesh(new THREE.PlaneGeometry(screenW, screenH), screenMat);
  screenFront.position.set(0, screenY, 0.22);
  jumbotronGroup.add(screenFront);

  // Tela Traseira Bifacial (voltada para o Norte / Centro Cívico e Metrô)
  const screenBack = new THREE.Mesh(new THREE.PlaneGeometry(screenW, screenH), screenMat);
  screenBack.position.set(0, screenY, -0.22);
  screenBack.rotation.y = Math.PI;
  jumbotronGroup.add(screenBack);

  // 3. Moldura Estrutural do Telão (Gabinete de Titânio Chanfrado)
  const caseMat = new THREE.MeshStandardMaterial({
    color: 0x0a0f1d,
    metalness: 0.88,
    roughness: 0.20,
  });
  const caseMesh = new THREE.Mesh(new THREE.BoxGeometry(screenW + 0.38, screenH + 0.38, 0.42), caseMat);
  caseMesh.position.set(0, screenY, 0);
  jumbotronGroup.add(caseMesh);

  // 4. Faixas Neon LED (Topo e Base do Telão)
  const neonLedMat = new THREE.MeshBasicMaterial({ color: 0xef4444 });
  const neonTop = new THREE.Mesh(new THREE.BoxGeometry(screenW + 0.42, 0.09, 0.46), neonLedMat);
  neonTop.position.set(0, screenY + screenH / 2 + 0.13, 0);
  jumbotronGroup.add(neonTop);

  const neonBot = new THREE.Mesh(new THREE.BoxGeometry(screenW + 0.42, 0.09, 0.46), neonLedMat);
  neonBot.position.set(0, screenY - screenH / 2 - 0.13, 0);
  jumbotronGroup.add(neonBot);

  // Letreiro no topo do Gabinete: "🔴 CONWAY LIVE HUB"
  const signMesh = new THREE.Mesh(
    new THREE.BoxGeometry(3.0, 0.38, 0.22),
    new THREE.MeshStandardMaterial({ color: 0x881337, emissive: 0xef4444, emissiveIntensity: 0.75 })
  );
  signMesh.position.set(0, screenY + screenH / 2 + 0.36, 0.12);
  jumbotronGroup.add(signMesh);

  // 5. Twin Sky-Beams (Holofotes Verticais de Feixe de Luz para o Céu)
  const skyBeamGeo = new THREE.CylinderGeometry(0.12, 0.55, 24, 16);
  skyBeamGeo.translate(0, 12, 0);
  const skyBeamMat = new THREE.MeshBasicMaterial({
    color: 0xef4444,
    transparent: true,
    opacity: 0.28,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  const skyBeamLeft = new THREE.Mesh(skyBeamGeo, skyBeamMat);
  skyBeamLeft.position.set(-screenW / 2 + 0.4, screenY + screenH / 2 + 0.2, 0);
  jumbotronGroup.add(skyBeamLeft);

  const skyBeamRight = new THREE.Mesh(skyBeamGeo, skyBeamMat);
  skyBeamRight.position.set(screenW / 2 - 0.4, screenY + screenH / 2 + 0.2, 0);
  jumbotronGroup.add(skyBeamRight);

  // 6. Pilares Quádruplos de Sustentação Metálica com Treliças Arquitetônicas
  const pillarMat = new THREE.MeshStandardMaterial({ color: 0x334155, metalness: 0.92, roughness: 0.28 });
  const pilarHeight = screenY - screenH / 2 + 0.2;
  const pilarCoords = [
    [-1.9, -0.14],
    [-1.9,  0.14],
    [ 1.9, -0.14],
    [ 1.9,  0.14],
  ];
  for (const [px, pz] of pilarCoords) {
    const col = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.14, pilarHeight, 12), pillarMat);
    col.position.set(px, pilarHeight / 2, pz);
    jumbotronGroup.add(col);
  }

  // Travessas Horizontais e Diagonais da Treliça Espacial
  const trussMat = new THREE.MeshStandardMaterial({ color: 0x475569, metalness: 0.85, roughness: 0.35 });
  for (const ty of [pilarHeight * 0.33, pilarHeight * 0.66, pilarHeight * 0.95]) {
    const crossBar = new THREE.Mesh(new THREE.BoxGeometry(4.0, 0.08, 0.32), trussMat);
    crossBar.position.set(0, ty, 0);
    jumbotronGroup.add(crossBar);
  }

  // Base Escalonada Monumental (Podium de Granito com Degraus Iluminados)
  const baseStep = new THREE.Mesh(
    new THREE.BoxGeometry(screenW + 1.6, 0.16, 2.8),
    new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.82 })
  );
  baseStep.position.set(0, 0.08, 0);
  jumbotronGroup.add(baseStep);

  const concreteBase = new THREE.Mesh(
    new THREE.BoxGeometry(screenW + 0.9, 0.24, 2.0),
    new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.75 })
  );
  concreteBase.position.set(0, 0.20, 0);
  jumbotronGroup.add(concreteBase);

  // Faixa de LED no chão ao redor da base
  const floorLed = new THREE.Mesh(
    new THREE.BoxGeometry(screenW + 1.68, 0.04, 2.88),
    neonLedMat
  );
  floorLed.position.set(0, 0.02, 0);
  jumbotronGroup.add(floorLed);

  // 7. Hitbox Ampliada para Clique Seguro no Raycaster
  const hit = new THREE.Mesh(
    new THREE.BoxGeometry(screenW + 1.2, screenH + 2.2, 2.8),
    new THREE.MeshBasicMaterial({ visible: false })
  );
  hit.position.set(0, screenY, 0);
  hit.userData = {
    type: "live_jumbotron",
    data: {
      id: LIVE_JUMBOTRON_COORD.id,
      label: LIVE_JUMBOTRON_COORD.label,
      wx: LIVE_JUMBOTRON_COORD.wx,
      wz: LIVE_JUMBOTRON_COORD.wz,
      isLive: false,
      activeStream: null,
    },
  };
  jumbotronGroup.add(hit);
  if (clickables) clickables.push(hit);

  // 8. Renderizador Gráfico da Tela no Canvas + Vídeo Idle GTA 6 (sai automaticamente quando há live paga)
  let _currentStreamData = null;
  let _jumboVideoEl = null;
  let _jumboVideoTex = null;

  function _ensureJumboVideo() {
    if (_jumboVideoEl && _jumboVideoTex) return _jumboVideoTex;
    const vid = document.createElement("video");
    vid.src = "";
    vid.crossOrigin = "anonymous";
    vid.muted = true;
    vid.defaultMuted = true;
    vid.loop = true;
    vid.playsInline = true;
    vid.autoplay = true;
    vid.preload = "auto";
    vid.setAttribute("muted", "");
    vid.setAttribute("playsinline", "");
    const tex = new THREE.VideoTexture(vid);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.minFilter = THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;

    const applyIdleVideo = () => {
      if (_currentStreamData) return;
      screenMat.map = tex;
      screenMat.emissiveMap = tex;
      screenMat.needsUpdate = true;
      neonLedMat.color.setHex(0x14f195);
      skyBeamMat.color.setHex(0x14f195);
      skyBeamMat.opacity = 0.16;
    };
    vid.addEventListener("loadeddata", applyIdleVideo);
    vid.addEventListener("canplay", () => {
      applyIdleVideo();
      if (!_currentStreamData) vid.play().catch(() => {});
    });
    const resumePlay = () => {
      if (_jumboVideoEl && !_currentStreamData && _jumboVideoEl.paused) {
        _jumboVideoEl.play().catch(() => {});
      }
    };
    window.addEventListener("pointerdown", resumePlay, { once: true, passive: true });
    vid.play().catch(() => {});
    _jumboVideoEl = vid;
    _jumboVideoTex = tex;
    return tex;
  }

  let _marketData = null;
  let _marketPage = 0;
  const _fmtPrice = (value) => {
    const n = Number(value || 0);
    return n >= 1000 ? n.toLocaleString("en-US", { maximumFractionDigits: 0 }) : n >= 1 ? n.toFixed(2) : n.toFixed(4);
  };
  const _fmtChange = (value) => `${Number(value || 0) >= 0 ? "+" : ""}${Number(value || 0).toFixed(2)}%`;
  function _drawMarketScreen() {
    const w = 512, h = 288; sCtx.setTransform(2,0,0,2,0,0);
    if (screenMat.map !== screenTex) { screenMat.map = screenTex; screenMat.emissiveMap = screenTex; screenMat.needsUpdate = true; }
    const bg=sCtx.createLinearGradient(0,0,w,h);bg.addColorStop(0,"#0a1220");bg.addColorStop(.55,"#050a14");bg.addColorStop(1,"#120a24");sCtx.fillStyle=bg;sCtx.fillRect(0,0,w,h);
    sCtx.fillStyle = "rgba(255,255,255,.025)";
    for (let y = 0; y < h; y += 4) sCtx.fillRect(0, y, w, 2);
    sCtx.strokeStyle = "#22d3ee"; sCtx.lineWidth = 1.5; sCtx.strokeRect(7, 7, w - 14, h - 14);
    const pages = [
      { title: "CRYPTO MARKETS", rows: (_marketData?.crypto || []).slice(0, 8) },
      { title: "GOLD · SILVER · STOCKS", rows: (_marketData?.tradfi || []).slice(0, 8) },
      { title: "POLYMARKET LIVE", rows: (_marketData?.polymarket || []).slice(0, 5) },
    ].filter((page) => page.rows.length);
    if (!pages.length) return false;
    const page = pages[_marketPage % pages.length];
    sCtx.strokeStyle = "#22d3ee"; sCtx.lineWidth = 1; sCtx.beginPath(); sCtx.roundRect(20, 16, 62, 26, 13); sCtx.stroke();
    sCtx.fillStyle = "#22d3ee"; sCtx.font = "600 12px sans-serif"; sCtx.fillText("● LIVE", 31, 33);
    sCtx.fillStyle = "#f8fafc"; sCtx.font = "600 19px sans-serif"; sCtx.fillText(page.title, 96, 36);
    sCtx.fillStyle = "#64748b"; sCtx.font = "12px monospace"; sCtx.textAlign = "right";
    sCtx.fillText(String(_marketData.updated_at || "").slice(11, 19) + " UTC", w - 20, 37); sCtx.textAlign = "left";
    sCtx.strokeStyle = "rgba(148,163,184,.35)"; sCtx.beginPath(); sCtx.moveTo(20, 56); sCtx.lineTo(w - 20, 56); sCtx.stroke();
    if (page.title.startsWith("POLYMARKET")) {
      page.rows.forEach((row, i) => {
        const y = 88 + i * 38;
        sCtx.fillStyle = "#e2e8f0"; sCtx.font = "bold 14px sans-serif";
        const question = String(row.question || ""); sCtx.fillText(question.length > 58 ? question.slice(0, 56) + "…" : question, 22, y);
        sCtx.fillStyle = "#14f195"; sCtx.font = "bold 17px monospace"; sCtx.textAlign = "right";
        sCtx.fillText(`YES ${Number(row.yes_pct || 0).toFixed(1)}%`, w - 22, y); sCtx.textAlign = "left";
        sCtx.fillStyle = "#1e293b"; sCtx.fillRect(22, y + 8, w - 44, 5);
        sCtx.fillStyle = "#14f195"; sCtx.fillRect(22, y + 8, (w - 44) * Math.min(1, Number(row.yes_pct || 0) / 100), 5);
      });
    } else {
      sCtx.fillStyle = "#64748b"; sCtx.font = "bold 12px monospace";
      sCtx.fillText("ASSET", 22, 76); sCtx.fillText("PRICE USD", 210, 76); sCtx.fillText("24H", 350, 76); sCtx.fillText("MARKET CAP", 430, 76);
      page.rows.forEach((row, i) => {
        const y = 104 + i * 24, up = Number(row.change_24h_pct || 0) >= 0;
        sCtx.fillStyle = "rgba(148,163,184,.14)"; sCtx.fillRect(20, y + 6, w - 40, 1);
        sCtx.fillStyle = "#f8fafc"; sCtx.font = "600 14px sans-serif"; sCtx.fillText(String(row.symbol || ""), 22, y);
        sCtx.fillStyle = "#e2e8f0"; sCtx.fillText(_fmtPrice(row.price_usd), 210, y);
        sCtx.fillStyle = up ? "#14f195" : "#fb7185"; sCtx.fillText(`${up ? "▲" : "▼"} ${_fmtChange(row.change_24h_pct)}`, 350, y);
        sCtx.fillStyle = "#94a3b8"; sCtx.font = "13px monospace";
        sCtx.fillText(row.market_cap_usd ? "$" + (Number(row.market_cap_usd) / 1e9).toFixed(1) + "B" : "—", 430, y);
      });
    }
    const ticker = [...(_marketData.crypto || []), ...(_marketData.tradfi || [])]
      .map((row) => `${row.symbol} ${_fmtPrice(row.price_usd)} ${_fmtChange(row.change_24h_pct)}`).join("   •   ");
    sCtx.fillStyle = "rgba(5,10,20,.92)"; sCtx.fillRect(8, h - 34, w - 16, 26);
    sCtx.fillStyle = "#67e8f9"; sCtx.font = "600 12px sans-serif";
    const offset = Math.floor(Date.now() / 45) % Math.max(1, ticker.length * 8);
    sCtx.fillText(ticker + "   •   " + ticker, 18 - offset, h - 16);
    neonLedMat.color.setHex(0x14f195); skyBeamMat.color.setHex(0x14f195); skyBeamMat.opacity = 0.12;
    sCtx.setTransform(1,0,0,1,0,0); screenTex.needsUpdate = true;
    return true;
  }
  async function _refreshMarketScreen() {
    try {
      const response = await fetch("/api/city/market-screen", { cache: "no-store" });
      if (!response.ok) return;
      _marketData = await response.json();
      if (!_currentStreamData) _drawMarketScreen();
    } catch (_) {}
  }
  function _drawScreen(stream) {
    _currentStreamData = stream;
    hit.userData.data.isLive = !!stream;
    hit.userData.data.activeStream = stream;
    if (!stream && _marketData && _drawMarketScreen()) return;

    const w = screenCv.width;
    const h = screenCv.height;

    if (stream) {
      // ── ESTADO 1: AO VIVO (LIVE ATIVA — substitui imediatamente o corte GTA 6) ──
      if (_jumboVideoEl && !_jumboVideoEl.paused) {
        _jumboVideoEl.pause();
      }
      if (screenMat.map !== screenTex) {
        screenMat.map = screenTex;
        screenMat.emissiveMap = screenTex;
        screenMat.needsUpdate = true;
      }
      // Fundo gradiente escuro com toque vermelho/magenta
      const bgGrad = sCtx.createLinearGradient(0, 0, 0, h);
      bgGrad.addColorStop(0, "#450a0a");
      bgGrad.addColorStop(0.5, "#180509");
      bgGrad.addColorStop(1, "#09090b");
      sCtx.fillStyle = bgGrad;
      sCtx.fillRect(0, 0, w, h);

      // Efeito sutil de scanlines / painel de LED
      sCtx.fillStyle = "rgba(0, 0, 0, 0.22)";
      for (let y = 0; y < h; y += 4) {
        sCtx.fillRect(0, y, w, 2);
      }

      // Moldura interna luminosa
      sCtx.strokeStyle = "#ef4444";
      sCtx.lineWidth = 6;
      sCtx.strokeRect(6, 6, w - 12, h - 12);

      // Barra superior: Badge 🔴 AO VIVO + Plataforma
      sCtx.fillStyle = "#ef4444";
      sCtx.beginPath();
      sCtx.roundRect(24, 20, 140, 34, 6);
      sCtx.fill();

      sCtx.fillStyle = "#ffffff";
      sCtx.font = "bold 18px sans-serif";
      sCtx.fillText("🔴 LIVE", 40, 44);

      sCtx.fillStyle = "#94a3b8";
      sCtx.font = "bold 16px monospace";
      sCtx.fillText((stream.platform || "LIVE").toUpperCase(), 180, 43);

      sCtx.fillStyle = "#38bdf8";
      sCtx.font = "14px sans-serif";
      sCtx.fillText(`PLOT: ${stream.plot_id || "CENTRAL"}`, w - 140, 43);

      // Linha divisória
      sCtx.strokeStyle = "rgba(255,255,255,0.15)";
      sCtx.lineWidth = 1;
      sCtx.beginPath();
      sCtx.moveTo(24, 68);
      sCtx.lineTo(w - 24, 68);
      sCtx.stroke();

      // Título da Live
      sCtx.fillStyle = "#f8fafc";
      sCtx.font = "bold 24px sans-serif";
      const title = stream.title || "Conway Official Stream";
      const truncatedTitle = title.length > 34 ? title.substring(0, 32) + "..." : title;
      sCtx.fillText(truncatedTitle, 24, 112);

      // Host / Streamer
      sCtx.fillStyle = "#c084fc";
      sCtx.font = "16px monospace";
      sCtx.fillText(`Streamer: @${stream.host_passport_id || "node_sovereign"}`, 24, 148);

      // Categoria
      sCtx.fillStyle = "#64748b";
      sCtx.font = "14px sans-serif";
      sCtx.fillText(`Category: ${stream.category || "TECH"}`, 24, 175);

      // Caixa de Métricas da Live em tempo real
      sCtx.fillStyle = "rgba(0, 0, 0, 0.65)";
      sCtx.beginPath();
      sCtx.roundRect(24, 196, w - 48, 44, 8);
      sCtx.fill();
      sCtx.strokeStyle = "#334155";
      sCtx.stroke();

      sCtx.fillStyle = "#fbbf24";
      sCtx.font = "bold 16px sans-serif";
      sCtx.fillText(`🔥 ${stream.reaction_count || 0} Reactions`, 40, 224);

      sCtx.fillStyle = "#34d399";
      sCtx.fillText(`🛒 ${stream.total_sales || 0} Sales`, 200, 224);

      sCtx.fillStyle = "#60a5fa";
      sCtx.fillText(`GMV: $${Number(stream.total_gmv_usd || 0).toFixed(2)}`, 340, 224);

      // Rodapé CTA
      sCtx.fillStyle = "#f43f5e";
      sCtx.font = "bold 15px sans-serif";
      sCtx.textAlign = "center";
      sCtx.fillText("▶ CLICK TO OPEN LIVE PLAYER & BUY", w / 2, 270);
      sCtx.textAlign = "left";

      neonLedMat.color.setHex(0xef4444);
      skyBeamMat.color.setHex(0xef4444);
      skyBeamMat.opacity = 0.05;
    } else {
      // ── ESTADO 2: ESPERA (CONVITE PARA STREAMERS TRANSMITIREM) ──
      // Fundo gradiente azul petróleo / cyberpunk
      const bgGrad = sCtx.createLinearGradient(0, 0, 0, h);
      bgGrad.addColorStop(0, "#0369a1");
      bgGrad.addColorStop(0.4, "#0f172a");
      bgGrad.addColorStop(1, "#020617");
      sCtx.fillStyle = bgGrad;
      sCtx.fillRect(0, 0, w, h);

      // Scanlines de TV
      sCtx.fillStyle = "rgba(0, 0, 0, 0.25)";
      for (let y = 0; y < h; y += 4) {
        sCtx.fillRect(0, y, w, 2);
      }

      // Moldura interna ciano/azul
      sCtx.strokeStyle = "#0284c7";
      sCtx.lineWidth = 5;
      sCtx.strokeRect(6, 6, w - 12, h - 12);

      // Cabeçalho da Cidade
      sCtx.fillStyle = "#38bdf8";
      sCtx.font = "bold 18px monospace";
      sCtx.fillText("📺 CONWAY CITY • OFFICIAL JUMBOTRON", 24, 38);

      // Título Central
      sCtx.fillStyle = "#f8fafc";
      sCtx.font = "bold 26px sans-serif";
      sCtx.fillText("STREAM YOUR LIVE HERE", 24, 85);

      sCtx.fillStyle = "#94a3b8";
      sCtx.font = "15px sans-serif";
      sCtx.fillText("Broadcast YouTube, Twitch, or Kick to the entire City", 24, 116);

      // Destaques do Telão
      sCtx.fillStyle = "#e2e8f0";
      sCtx.font = "14px sans-serif";
      sCtx.fillText("✓ Zero server encoding: we render the jumbotron, you stream", 28, 154);
      sCtx.fillText("✓ Live commerce with automatic x402 split (85% / 14.5% / 0.5%)", 28, 182);
      sCtx.fillText("✓ Audience reactions pulse kinetic energy across the 3D City", 28, 210);

      // Barra de Ação
      sCtx.fillStyle = "#0284c7";
      sCtx.beginPath();
      sCtx.roundRect(24, 238, w - 48, 36, 6);
      sCtx.fill();

      sCtx.fillStyle = "#ffffff";
      sCtx.font = "bold 15px sans-serif";
      sCtx.textAlign = "center";
      sCtx.fillText("🔴 CLICK HERE TO START YOUR LIVESTREAM", w / 2, 262);
      sCtx.textAlign = "left";

      neonLedMat.color.setHex(0x0284c7);
      skyBeamMat.color.setHex(0x0284c7);
      skyBeamMat.opacity = 0.12;

      const vTex = _ensureJumboVideo();
      if (_jumboVideoEl) {
        if (_jumboVideoEl.readyState >= 2) {
          screenMat.map = vTex;
          screenMat.emissiveMap = vTex;
          screenMat.needsUpdate = true;
        }
        _jumboVideoEl.play().catch(() => {});
      }
    }

    sCtx.setTransform(1,0,0,1,0,0); screenTex.needsUpdate = true;
  }

  // Desenho inicial em modo espera
  _drawScreen(null);

  // Sincronização periódica com a API de Lives ativas (a cada 30s, pausado em aba oculta)
  async function refreshLiveScreen() {
    if (typeof document !== "undefined" && document.hidden) return;
    try {
      const res = await getActiveLives();
      const streams = res?.streams || [];
      if (streams.length > 0) {
        _drawScreen(streams[0]);
      } else {
        _drawScreen(null);
      }
    } catch (_) {
      // Best-effort
    }
  }

  refreshLiveScreen();
  _refreshMarketScreen();
  setInterval(_refreshMarketScreen, 60000);
  let _marketTick = 0;
  setInterval(() => { if (!_currentStreamData && _marketData && !document.hidden) { _marketTick++; if (_marketTick % 24 === 0) _marketPage++; _drawMarketScreen(); } }, 250);
  const pollTimer = setInterval(refreshLiveScreen, 30000);

  return {
    jumbotronGroup,
    refresh: refreshLiveScreen,
    getClickables: () => [hit],
    dispose: () => {
      clearInterval(pollTimer);
      if (_jumboVideoEl) {
        _jumboVideoEl.pause();
        _jumboVideoEl.removeAttribute("src");
        _jumboVideoEl.load();
      }
      if (_jumboVideoTex) _jumboVideoTex.dispose();
      scene.remove(jumbotronGroup);
      screenTex.dispose();
      screenMat.dispose();
      caseMat.dispose();
      neonLedMat.dispose();
      skyBeamGeo.dispose();
      skyBeamMat.dispose();
      pillarMat.dispose();
    },
  };
}

