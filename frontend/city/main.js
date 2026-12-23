/**
 * frontend/city/main.js
 * Zero-build ESM entrypoint wiring Three.js renderer, GPU shader weather,
 * hash-diffed plots, traffic simulation, UI Inspector, and 15s polling.
 */
import * as THREE from "three";
import { createCityRenderer } from "/city/js/renderer.js?v=20261217220411";
import { createWeatherSystem } from "/city/js/weather.js?v=20261217220411";
import {
  buildDistrictTower,
  createDistricts,
  createPlotsController,
  getPlotWorldPos,
  createCityBillboards,
  createCityLiveJumbotron,
  startLiveShopRelay,
} from "/city/js/city_plots.js?v=20261217220411";
import { createCityEnvironmentAndTraffic } from "/city/js/traffic.js?v=20261217220411";
import { createDistrictsSkyline } from "/city/js/districts.js?v=20261217220411";
import { createUIInspector } from "/city/js/ui_inspector.js?v=20261217220411";
import { createCityWebSocketClient } from "/city/js/websocket.js?v=20261217220411";
import { createReadOnlyWalletController } from "/city/js/wallet.js?v=20261217220411";
import { createCityMinimap } from "/city/js/minimap.js?v=20261217220411";
import { sendKineticPulse } from "/city/js/api.js?v=20261217220411";
import { initPhase1Hub } from "/city/js/phase1_hub.js?v=20261217220411";

// Kinetic Energy Buffer
let _kineticBuffer = { clicks: 0, lastType: "general", startTime: Date.now() };
function recordKineticInteraction(type = "general") {
  _kineticBuffer.clicks++;
  _kineticBuffer.lastType = type;
  if (_kineticBuffer.clicks >= 10) {
    flushKineticBuffer();
  }
}
function flushKineticBuffer() {
  if (_kineticBuffer.clicks === 0) return;
  const elapsed = Math.max(0.5, (Date.now() - _kineticBuffer.startTime) / 1000);
  sendKineticPulse({
    clicksCount: _kineticBuffer.clicks,
    interactionType: _kineticBuffer.lastType,
    elapsedSec: elapsed,
  });
  _kineticBuffer = { clicks: 0, lastType: "general", startTime: Date.now() };
}
setInterval(flushKineticBuffer, 15000);

if (window.Telegram && window.Telegram.WebApp) {
  window.Telegram.WebApp.ready();
  window.Telegram.WebApp.expand();
}

let cityState = {
  metrics: {
    active_passports: 0,
    cri_certified_passports: 0,
    p2pool_hashrate_hps: 0,
    active_miners: 0,
    x402_orders: 0,
    x402_revenue_usd: 0,
    plots_sold: 0,
    plots_total: 12,
  },
  plots: [],
  citizens: [],
  miners: [],
  laws: [],
};

const canvas = document.getElementById("cityCanvas");
const stage = document.getElementById("stageWrap");
const labelsLayer = document.getElementById("labelsLayer");

const cityRenderer = createCityRenderer({ canvas, stage });
const { renderer, scene, camera, camTarget, lights, qualityProfile } = cityRenderer;

const clickables = [];
const animatedRings = [];
const neonBoards = [];
const labelSpecs = [];
const towerGlassMats = [];

const trafficCtrl = createCityEnvironmentAndTraffic(scene, renderer, labelsLayer, labelSpecs, qualityProfile);
const districtsCtrl = createDistrictsSkyline(scene, renderer, qualityProfile);

function applyNightFactor(nf) {
  cityRenderer.setNightFactor(nf);
  districtsCtrl.setNightFactor(nf);
  trafficCtrl.setNightFactor(nf);
  const towerEmissive = 0.18 + nf * 0.85;
  for (const m of towerGlassMats) m.emissiveIntensity = towerEmissive;
}

const weatherCtrl = createWeatherSystem(scene, renderer, {
  hemiLight: lights.hemiLight,
  dirLight: lights.dirLight,
  ...trafficCtrl.materials,
  getStageHeight: () => cityRenderer.getStageSize().height,
  onNightFactorChange: applyNightFactor,
  onAtmosphereChange: ({ rainFactor, skyMesh }) => {
    if (typeof trafficCtrl.setRainFactor === "function") trafficCtrl.setRainFactor(rainFactor);
    if (typeof cityRenderer.refreshSkyEnvironment === "function") cityRenderer.refreshSkyEnvironment(skyMesh);
  },
});
weatherCtrl.setLowGraphics(qualityProfile.lowGraphics);
cityRenderer.onResize((_w, h) => weatherCtrl.setStageHeight(h));
window.getCityRenderStats = cityRenderer.getRenderStats;

const plotsCtrl = createPlotsController({ scene, renderer, labelsLayer, animatedRings, neonBoards });
const billboardsCtrl = createCityBillboards(scene, neonBoards, clickables, animatedRings);
const liveJumbotronCtrl = createCityLiveJumbotron(scene, neonBoards, clickables, animatedRings);
startLiveShopRelay();
const districts = createDistricts(() => cityState);
districts.forEach((b) =>
  buildDistrictTower(b, { scene, renderer, labelsLayer, labelSpecs, clickables, animatedRings, neonBoards, towerGlassMats })
);
applyNightFactor(0.0);

const ui = createUIInspector({
  getCityStateObj: () => cityState,
  setCityStateObj: (next) => {
    cityState = next;
    if (next && next.metrics && typeof trafficCtrl.updateLiveMetrics === "function") {
      trafficCtrl.updateLiveMetrics(next.metrics);
    }
  },
  onPlotsUpdate: (plots, reserved) => {
    const res = plotsCtrl.rebuildIfChanged(plots, reserved);
    if (res.rebuilt) cityRenderer.markLabelsDirty();
  },
  getCamTarget: () => camTarget,
  getPlotWorldPos,
});

// Raycast, interactive hover tooltip, keyboard navigation (WASD/Arrows + V/T/R), and pointer controls
const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();
const hoverTooltip = document.getElementById("hoverTooltip");
const activeKeys = {};
let isDragging = false;
let moved = false;
let prev = { x: 0, y: 0 };
let lastHoverTs = 0;

function getAllInteractiveTargets() {
  return [
    ...clickables,
    ...plotsCtrl.getPlotClickables(),
    ...billboardsCtrl.getBillboardClickables(),
    ...liveJumbotronCtrl.getClickables(),
  ];
}

function formatHoverLabel(ud) {
  if (!ud) return null;
  if (ud.type === "building" && ud.data) {
    return { title: `🏛️ ${ud.data.title || ud.data.id}`, sub: "Click to inspect · Double-click to fly" };
  }
  if (ud.type === "plot" && ud.data) {
    const p = ud.data;
    const status = p.reserved ? "Reserved Season 2" : (p.status === "SOLD" ? `Store: ${p.store_name || "Active"}` : `For Sale ($${p.price_usd} USDC)`);
    return { title: `🏗️ Plot #${p.lot_number || ""} (${p.tier || "PLOT"})`, sub: `${status} · Click to open` };
  }
  if (ud.type === "billboard" && ud.data) {
    return { title: `📺 Billboard ${ud.data.label || ud.data.billboard_id || ""}`, sub: "Click to rent / view x402 ad" };
  }
  if (ud.type === "live_jumbotron") {
    return { title: "📡 Conway Live Jumbotron", sub: "Click to open livestream & live commerce" };
  }
  return null;
}

function hideHoverTooltip() {
  if (hoverTooltip) hoverTooltip.style.display = "none";
  if (!isDragging) canvas.style.cursor = "grab";
}

function syncCameraModeButtons(mode) {
  const walkBtn = document.getElementById("cam-walk");
  const tourBtn = document.getElementById("cam-tour");
  const ctrlHint = document.getElementById("ticker-controls");
  if (walkBtn) {
    walkBtn.classList.toggle("active-mode", mode === "walk");
    walkBtn.textContent = mode === "walk" ? "🛸 Aerial" : "🚶 Street";
  }
  if (tourBtn) {
    tourBtn.classList.toggle("active-mode", mode === "tour");
  }
  if (ctrlHint) {
    if (mode === "walk") {
      ctrlHint.innerHTML = "<b>STREET MODE:</b> WASD / Arrows to walk • Shift sprint • Drag to look 360° • Key V return";
    } else if (mode === "tour") {
      ctrlHint.innerHTML = "<b>CINEMATIC TOUR:</b> Auto flyover active • Drag or press any key to take control";
    } else {
      ctrlHint.innerHTML = "<b>3D ENGINE:</b> Drag 360° • WASD move • 🚶 Street (V) • 🎬 Tour (T) • Click buildings & plots";
    }
  }
}
cityRenderer.onModeChange(syncCameraModeButtons);

window.addEventListener("keydown", (e) => {
  const tag = (e.target && e.target.tagName) ? e.target.tagName.toUpperCase() : "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  activeKeys[e.code] = true;
  if (e.code === "KeyV") {
    cityRenderer.toggleWalkMode();
  } else if (e.code === "KeyT") {
    cityRenderer.toggleCinematicTour();
  } else if (e.code === "KeyR") {
    cityRenderer.camReset();
  }
});
window.addEventListener("keyup", (e) => {
  activeKeys[e.code] = false;
});
window.addEventListener("blur", () => {
  for (const k of Object.keys(activeKeys)) activeKeys[k] = false;
});

canvas.addEventListener("pointerdown", (e) => {
  isDragging = true;
  moved = false;
  prev = { x: e.clientX, y: e.clientY };
  hideHoverTooltip();
});
window.addEventListener("pointermove", (e) => {
  if (isDragging) {
    const dx = e.clientX - prev.x;
    const dy = e.clientY - prev.y;
    if (Math.hypot(dx, dy) > 4) moved = true;
    cityRenderer.adjustOrbit(dx, dy);
    prev = { x: e.clientX, y: e.clientY };
    return;
  }
  if (e.target !== canvas || qualityProfile.isMobile) return;
  const now = performance.now();
  if (now - lastHoverTs < 65) return;
  lastHoverTs = now;

  const rect = canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointer, camera);
  const hits = raycaster.intersectObjects(getAllInteractiveTargets(), false);
  if (hits.length > 0) {
    const info = formatHoverLabel(hits[0].object.userData);
    if (info && hoverTooltip) {
      canvas.style.cursor = "pointer";
      hoverTooltip.textContent = "";
      hoverTooltip.appendChild(document.createTextNode(String(info.title ?? "")));
      const subEl = document.createElement("small");
      subEl.textContent = String(info.sub ?? "");
      hoverTooltip.appendChild(subEl);
      hoverTooltip.style.display = "block";
      const tx = Math.min(rect.width - 220, Math.max(12, e.clientX - rect.left + 14));
      const ty = Math.min(rect.height - 54, Math.max(12, e.clientY - rect.top - 10));
      hoverTooltip.style.transform = `translate3d(${tx}px, ${ty}px, 0)`;
      return;
    }
  }
  hideHoverTooltip();
});
canvas.addEventListener("pointerleave", hideHoverTooltip);
canvas.addEventListener("dblclick", (e) => {
  const rect = canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointer, camera);
  const hits = raycaster.intersectObjects(getAllInteractiveTargets(), false);
  if (hits.length > 0) {
    const pt = hits[0].point;
    cityRenderer.flyTo(pt.x, pt.z, 18, 0.48);
  }
});
window.addEventListener("pointerup", (e) => {
  if (isDragging && !moved) {
    const rect = canvas.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(getAllInteractiveTargets(), false);
      if (hits.length > 0) {
        const ud = hits[0].object.userData;
        if (ud.type === "phase1_landmark" && typeof ud.onClick === "function") {
          ud.onClick();
          recordKineticInteraction("phase1_landmark");
        } else if (ud.type === "building") {
          ui.selectBuilding(ud.data, true);
          recordKineticInteraction("district");
        } else if (ud.type === "plot") {
          ui.selectPlot(ud.data);
          recordKineticInteraction("plot");
        } else if (ud.type === "billboard") {
          ui.selectBillboard(ud.data);
          recordKineticInteraction("billboard");
        } else if (ud.type === "live_jumbotron") {
          ui.selectLiveJumbotron(ud.data);
          recordKineticInteraction("live_jumbotron");
        }
      } else {
        recordKineticInteraction("general");
      }
    }
  }
  isDragging = false;
});
canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  cityRenderer.camZoom(e.deltaY < 0 ? 0.92 : 1.08);
}, { passive: false });

// Low graphics toggle handler (auto-detects mobile baseline, user can override anytime)
function syncLowGraphicsButton() {
  const btn = document.getElementById("gfx-low");
  if (!btn) return;
  const low = qualityProfile.lowGraphics;
  btn.textContent = low ? "⚡ Eco" : "✨ HD";
  btn.title = low ? "Light Eco Mode active (Click to switch to HD)" : "HD Mode active (Click to switch to Light Eco)";
  btn.style.borderColor = low ? "#f59e0b" : "";
  btn.style.color = low ? "#f59e0b" : "";
}
syncLowGraphicsButton();

function toggleLowGraphics() {
  const next = !qualityProfile.lowGraphics;
  try {
    if (typeof localStorage !== "undefined") localStorage.setItem("conway_low_graphics", String(next));
  } catch (_e) {}
  cityRenderer.setLowGraphics(next);
  trafficCtrl.applyQuality(next);
  districtsCtrl.applyQuality(next);
  weatherCtrl.setLowGraphics(next);
  syncLowGraphicsButton();
}

if (typeof cityRenderer.onAutoDowngrade === "function") {
  cityRenderer.onAutoDowngrade((low) => {
    trafficCtrl.applyQuality(low);
    districtsCtrl.applyQuality(low);
    weatherCtrl.setLowGraphics(low);
    syncLowGraphicsButton();
  });
}

// Bind window globals for HTML onclick controls & Phase 3 3D Interactivity
window.switchTab = ui.switchTab;
window.submitSuggestion = ui.submitSuggestion;
window.voteSuggestion = ui.voteSuggestion;
window.runCitySwapQuote = ui.runCitySwapQuote;
window.runCitySwapExecute = ui.runCitySwapExecute;
window.updateSim = ui.updateSim;
window.orderSelectedPlot = ui.orderSelectedPlot;
window.settleSelectedPlot = ui.settleSelectedPlot;
window.registerParticipantV2 = async () => {
  const catEl = document.getElementById("ecoV2Category");
  const nameEl = document.getElementById("ecoV2Name");
  const walletEl = document.getElementById("ecoV2Wallet");
  const outEl = document.getElementById("ecoV2ParticipantOut");
  if (!catEl || !nameEl || !outEl) return;
  outEl.textContent = "Registering...";
  try {
    const resp = await fetch("/api/v2/participants", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        category: catEl.value,
        display_name: nameEl.value.trim(),
        solana_pubkey: walletEl ? walletEl.value.trim() : "",
      }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      outEl.textContent = `Error: ${data.detail || resp.status}`;
      return;
    }
    const p = data.participant || {};
    outEl.textContent = `Registered: ${p.participant_id} (${p.category}, status=${p.status})`;
  } catch (err) {
    outEl.textContent = `Request failed: ${err}`;
  }
};
window.loadEconomyV2Offers = async () => {
  const listEl = document.getElementById("ecoV2OffersList");
  if (!listEl) return;
  listEl.textContent = "Loading live offers...";
  try {
    const resp = await fetch("/api/v2/marketplace/offers");
    const data = await resp.json();
    const offers = Array.isArray(data.offers) ? data.offers : [];
    listEl.textContent = "";
    if (!offers.length) {
      listEl.textContent = "No active marketplace offers yet.";
      return;
    }
    for (const o of offers) {
      const row = document.createElement("div");
      row.style.cssText = "padding:6px 0;border-bottom:1px solid #1e293b;";
      row.textContent = `[${o.offer_type}] ${o.title} — $${Number(o.price_usdc || 0).toFixed(2)} USDC (${o.provider_category})`;
      listEl.appendChild(row);
    }
  } catch (err) {
    listEl.textContent = `Failed to load offers: ${err}`;
  }
};
window.camZoom = cityRenderer.camZoom;
window.camRotate = cityRenderer.camRotate;
window.camReset = cityRenderer.camReset;
window.camFlyTo = cityRenderer.flyTo;
window.toggleWalkMode = cityRenderer.toggleWalkMode;
window.toggleCinematicTour = cityRenderer.toggleCinematicTour;
window.setCityAtmosphere = weatherCtrl.setCityAtmosphere;
window.toggleAutoAtmosphere = weatherCtrl.toggleAutoAtmosphere;
window.cycleSeason = weatherCtrl.cycleSeason;
window.toggleLowGraphics = toggleLowGraphics;
window._camTarget = camTarget;
window._rebuild3DPlots = (plots, reserved) => {
  const res = plotsCtrl.rebuildIfChanged(plots, reserved);
  if (res.rebuilt) cityRenderer.markLabelsDirty();
};

window.inspectSpecialistGuild = (idx) => {
  if (typeof trafficCtrl.getGuildDialogue !== "function") return;
  const g = trafficCtrl.getGuildDialogue(idx);
  if (!g) return;
  ui.switchTab("inspect");
  cityRenderer.flyTo(g.wx, g.wz, 16, 0.44);
  const titleEl = document.getElementById("ins-title");
  const subEl = document.getElementById("ins-sub");
  const bodyEl = document.getElementById("ins-body");
  const actEl = document.getElementById("ins-actions");
  const st0 = (g.stages && g.stages[0]) || [];
  if (titleEl) titleEl.textContent = `🧠 Guild #${g.guildNum}: ${g.speakerA} & ${g.speakerB}`;
  if (subEl) subEl.textContent = `GENERATION #${g.generation} • LIVE QUANTITATIVE DEBATE`;
  if (bodyEl) {
    bodyEl.innerHTML = `
      <div style="background:#081020;border-left:3px solid ${g.color};padding:8px;border-radius:6px;margin-bottom:6px;font-size:0.75rem;">
        <b style="color:${g.color};">🔬 ${g.speakerA}:</b><br/>${st0[0] || ""}
      </div>
      <div style="background:#081020;border-left:3px solid #38bdf8;padding:8px;border-radius:6px;margin-bottom:6px;font-size:0.75rem;">
        <b style="color:#38bdf8;">⚡ ${g.speakerB}:</b><br/>${st0[1] || ""}
      </div>
      <div style="background:rgba(20,241,149,0.08);border:1px solid rgba(20,241,149,0.35);padding:8px;border-radius:6px;font-size:0.74rem;color:#14f195;">
        <b>${st0[2] || "🧠 Conway-01: Approved & Consolidated into Neocortical Memory"}</b>
      </div>
    `;
  }
  if (actEl) {
    actEl.innerHTML = `
      <a class="btn primary" href="/founder" target="_blank">🚀 Hire Guild via Founder 4-in-1 Validator</a>
      <a class="btn" href="/api/city/learning-loop" target="_blank">📊 View Live Brain Learning Loop JSON</a>
      <a class="btn" href="/api/city/quant-report" target="_blank">🧮 View Monte Carlo &amp; PID Quant Report</a>
    `;
  }
  recordKineticInteraction("district");
};

// Phase 3 Read-Only Wallet Standard Controller
const walletCtrl = createReadOnlyWalletController({
  onStateChange: (state) => {
    const btn = document.getElementById("hud-wallet-btn");
    if (!btn) return;
    if (state.connected) {
      btn.textContent = `👛 ${state.shortAddress}`;
      btn.style.background = "rgba(20, 241, 149, 0.18)";
      btn.style.borderColor = "#14f195";
      btn.style.color = "#14f195";
      btn.title = `Connected via ${state.walletName} (${state.publicKey})\nOwned plots: ${state.ownedPlots.length}`;
    } else {
      btn.textContent = "👛 Connect";
      btn.style.background = "";
      btn.style.borderColor = "";
      btn.style.color = "";
      btn.title = "Connect Solana wallet in pure read-only mode (zero signatures)";
    }
  },
});
window.__conwayWallet = window._conwayWallet = walletCtrl;
window.connectReadOnlyWallet = async () => {
  if (walletCtrl.isConnected()) {
    if (confirm("Disconnect wallet?")) {
      walletCtrl.disconnect();
    }
    return;
  }
  const res = await walletCtrl.connectReadOnly();
  if (!res.connected && res.reason) {
    alert(res.reason);
  }
};

// Phase 3 Real-time WebSocket Presence Client
const wsClient = createCityWebSocketClient({
  onEvent: (event) => {
    if (event.type === "presence" || event.type === "init") {
      const el = document.getElementById("hud-spectator-count");
      if (el) el.textContent = event.spectators || 1;
    }
  },
});
window._conwayWS = wsClient;
window._refreshBillboards = billboardsCtrl.refresh;

// Phase 3 2D Interactive Minimap Radar
const minimapCanvas = document.getElementById("cityMinimap");
const minimap = createCityMinimap({
  canvas: minimapCanvas,
  getCityState: () => cityState,
  getCameraInfo: () => ({
    target: cityRenderer.camTarget,
    angle: cityRenderer.getCameraAngles().angle,
  }),
  onNavigate: (wx, wz) => {
    cityRenderer.flyTo(wx, wz, 26, 0.58);
  },
});

// Phase 3 Quick Search (#1-#16, Districts, Billboards, Stores)
window.executeCitySearch = () => {
  const input = document.getElementById("citySearchInput");
  const query = (input?.value || "").trim().toLowerCase();
  if (!query) return;

  const lotMatch = query.match(/^#?(\d{1,2})$/);
  if (lotMatch) {
    const num = parseInt(lotMatch[1], 10);
    const allPlots = [...(cityState.plots || []), ...(cityState.reserved_plots || [])];
    const found = allPlots.find((p) => p.lot_number === num);
    if (found) {
      ui.selectPlot(found);
      return;
    }
  }

  const districtMap = {
    notary: { wx: 0, wz: 0, id: "notary" },
    cartorio: { wx: 0, wz: 0, id: "notary" },
    ai: { wx: 0, wz: -13.5, id: "ai_service" },
    servico: { wx: 0, wz: -13.5, id: "ai_service" },
    digital: { wx: 0, wz: 13.5, id: "digital_goods" },
    physical: { wx: 13.5, wz: 0, id: "physical_goods" },
    fisico: { wx: 13.5, wz: 0, id: "physical_goods" },
    power: { wx: -13.5, wz: 0, id: "p2pool_power" },
    usina: { wx: -35, wz: -29, id: "p2pool_power" },
  };
  for (const [k, v] of Object.entries(districtMap)) {
    if (query.includes(k)) {
      cityRenderer.flyTo(v.wx, v.wz, 22, 0.55);
      const bObj = districts.find((d) => d.id === v.id);
      if (bObj) ui.selectBuilding(bObj, false);
      return;
    }
  }

  const bbCoords = {
    north: { wx: 0.0, wz: -6.5, id: "bb_north", dir: "North" },
    south: { wx: 0.0, wz: 6.5, id: "bb_south", dir: "South" },
    east: { wx: 6.5, wz: 0.0, id: "bb_east", dir: "East" },
    west: { wx: -6.5, wz: 0.0, id: "bb_west", dir: "West" },
    norte: { wx: 0.0, wz: -6.5, id: "bb_north", dir: "North" },
    sul: { wx: 0.0, wz: 6.5, id: "bb_south", dir: "South" },
    leste: { wx: 6.5, wz: 0.0, id: "bb_east", dir: "East" },
    oeste: { wx: -6.5, wz: 0.0, id: "bb_west", dir: "West" },
  };
  for (const [k, v] of Object.entries(bbCoords)) {
    if (query.includes(k) || query.includes(v.id)) {
      cityRenderer.flyTo(v.wx, v.wz, 20, 0.52);
      ui.selectBillboard({ billboard_id: v.id, label: `${v.dir} Avenue`, wx: v.wx, wz: v.wz, price_usd: 2.0 });
      return;
    }
  }

  if (query.includes("live") || query.includes("telao") || query.includes("jumbotron") || query.includes("stream")) {
    cityRenderer.flyTo(0.0, -3.2, 18, 0.48);
    ui.selectLiveJumbotron({ wx: 0.0, wz: -3.2, isLive: false });
    return;
  }

  const storeMatch = (cityState.plots || []).find(
    (p) => p.store_name && p.store_name.toLowerCase().includes(query)
  );
  if (storeMatch) {
    ui.selectPlot(storeMatch);
    return;
  }

  alert(`No plot, building, or billboard found for: "${query}"`);
};

// Phase 3 Deep Link URL Handler (?plot=1 or #plot=1 or ?building=notary)
function checkDeepLinkParams() {
  const params = new URLSearchParams(window.location.search);
  const hash = window.location.hash ? window.location.hash.replace("#", "") : "";
  const plotParam = params.get("plot") || params.get("lot") || (hash.startsWith("lot_") ? hash : null);
  const buildingParam = params.get("building") || (hash.startsWith("b_") ? hash.replace("b_", "") : null);

  if (plotParam) {
    const lotNum = parseInt(plotParam.replace(/\D/g, ""), 10);
    const allPlots = [...(cityState.plots || []), ...(cityState.reserved_plots || [])];
    const found = allPlots.find((p) => p.lot_number === lotNum || p.plot_id === plotParam);
    if (found) {
      setTimeout(() => ui.selectPlot(found), 500);
      return;
    }
  }

  if (buildingParam) {
    const bObj = districts.find((d) => d.id === buildingParam);
    if (bObj) {
      setTimeout(() => ui.selectBuilding(bObj, false), 500);
    }
  }
}

let lastMinimapHash = "";
let minimapFrame = 0;
let rafId = null;

function animate(nowMs) {
  if (typeof document !== "undefined" && document.hidden) {
    rafId = null;
    return;
  }
  rafId = requestAnimationFrame(animate);
  const tNow = nowMs * 0.004;
  weatherCtrl.updateWeather(nowMs * 0.001);

  for (const r of animatedRings) {
    // SPRINT L — Morphogenesis aura pulse (opacity breathing by sin wave)
    if (r.userData && r.userData._morphAura) {
      r.userData._morphPhase += r.userData._morphSpeed;
      const pulse = 0.28 + 0.42 * Math.abs(Math.sin(r.userData._morphPhase));
      r.userData._morphMat.opacity = pulse;
    // SPRINT L — Crane blink light on reserved Season 2 plots
    } else if (r.userData && r.userData._blinkLight) {
      r.userData._blinkPhase += 0.045;
      r.visible = Math.sin(r.userData._blinkPhase) > 0.0;
    } else {
      r.rotation.y += 0.01;
    }
  }
  neonBoards.forEach((m, idx) => {
    m.opacity = 0.72 + 0.28 * Math.abs(Math.sin(tNow + idx * 1.1));
  });

  trafficCtrl.updateTraffic(tNow);
  if (typeof trafficCtrl.setRealCitizensCount === "function") {
    trafficCtrl.setRealCitizensCount((cityState.citizens || []).length);
  }
  const bubbleGroups = typeof trafficCtrl.getBubbleLabels === "function" ? [trafficCtrl.getBubbleLabels()] : [];
  cityRenderer.updateCameraAndLabels([labelSpecs, plotsCtrl.getPlotLabels()], activeKeys, bubbleGroups);
  if (minimap) {
    minimapFrame += 1;
    const camAng = cityRenderer.getCameraAngles().angle;
    const mHash = `${camTarget.x.toFixed(1)},${camTarget.z.toFixed(1)},${camAng.toFixed(2)},${(cityState.plots || []).length}`;
    if (mHash !== lastMinimapHash || minimapFrame % 90 === 0) {
      lastMinimapHash = mHash;
      minimap.draw();
    }
  }
}

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && rafId === null) {
      if (typeof cityRenderer.resetFrameClock === "function") cityRenderer.resetFrameClock();
      rafId = requestAnimationFrame(animate);
    }
  });
}

ui.setHudLoading();
ui.updateSim();
rafId = requestAnimationFrame(animate);
ui.refreshCity();
setTimeout(checkDeepLinkParams, 800);

async function pollSpecialistDebates() {
  try {
    const r = await fetch("/api/city/learning-loop", { cache: "no-store" });
    if (!r.ok) return;
    const data = await r.json();
    if (data && data.demanding_citizens_simulation && typeof trafficCtrl.syncLiveSpecialistDebates === "function") {
      trafficCtrl.syncLiveSpecialistDebates(data.demanding_citizens_simulation);
    }
    const synth = (data && data.community_synthesis) || (data && data.demanding_citizens_simulation && data.demanding_citizens_simulation.community_synthesis);
    if (synth && typeof ui.renderCommunitySynthesis === "function") {
      ui.renderCommunitySynthesis(synth);
    }
  } catch (_e) {
    // Fallback to built-in 3-stage evolving mathematical dialogues
  }
}
async function fetchSpecialistRoster() {
  try {
    const r = await fetch("/api/city/specialists", { cache: "no-store" });
    if (!r.ok) return;
    const data = await r.json();
    if (data && Array.isArray(data.specialists) && typeof trafficCtrl.setSpecialistRoster === "function") {
      trafficCtrl.setSpecialistRoster(data.specialists, cityState.metrics);
    }
  } catch (_e) {
    // Non-blocking fallback to built-in specialist pairs
  }
}
setTimeout(fetchSpecialistRoster, 200);
setTimeout(pollSpecialistDebates, 350);

let _cityPollRunning = false;
let _lastCityPollAt = Date.now();
async function _runCityPoll() {
  if (_cityPollRunning) return;
  _cityPollRunning = true;
  _lastCityPollAt = Date.now();
  try {
    await Promise.allSettled([
      Promise.resolve(ui.refreshCity()),
      Promise.resolve(billboardsCtrl.refresh()),
      pollSpecialistDebates(),
    ]);
  } finally {
    _cityPollRunning = false;
  }
}
setInterval(() => {
  if (typeof document !== "undefined" && document.hidden) return;
  _runCityPoll();
}, 45000);
if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && (!cityState.metrics || Date.now() - _lastCityPollAt > 15000)) {
      _runCityPoll();
    }
  });
}

// Phase 1 Dynamic City Hub: Entry ("I am an agent" / "I am human") + Notary Vault Plaza + Mint Verdict Shop
window.conwayPhase1Hub = initPhase1Hub({ scene, clickables, camera, camTarget });

