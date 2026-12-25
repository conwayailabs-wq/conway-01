/**
 * frontend/city/guide_radio.js
 * 1. Conway-01 Living Host & Guided Tour State Machine (en-US, 100% live /api/facts + district APIs)
 *    - RECEBE: Approaches visitor at the entrance and offers "Take the tour with Conway-01".
 *    - GUIA: Walks at the visitor's pace along the NavMesh, stops at each of the 9 districts,
 *      turns toward the visitor, explains in concise professional English with speech bubble + optional muted-by-default Voice.
 *    - VENDE SEM PRESSIONAR: At Mint Verdict (+14,0,+4), politely invites 0.50 USDC mint audit inside /city.
 * 2. Conway-01 City Radio (AzuraCast AGPL-3.0 HTTPS Stream + CC0 Licenses + Moderated Requests + Audio Ducking)
 *    - Never autoplays audio without explicit user click.
 *    - Built-in 3D Equalizer Deck at Conway-01 Home (0, 0, -28) + Global Desktop/Mobile Radio HUD.
 */
import * as THREE from "three";

export const TOUR_STOPS = [
  {
    id: "entrance",
    num: 1,
    total: 8,
    name: "Genesis Entrance",
    short: "Entrance",
    agentPos: new THREE.Vector3(0, 0, 12.6),
    visitorPos: new THREE.Vector3(1.8, 0, 14.2),
    ctaLabel: "Try Mint Verdict or Plots",
    buildSpeech: (ctx) => {
      const online = ctx.presence?.online_count ?? 1;
      const holos = ctx.presence?.hologram_count ?? online;
      return `Stop 1/8 — Genesis Entrance. Machine and human, one city: visiting x402 agents arrive with a wallet (${online} live online, ${holos} hologram, zero fake crowds) and earn a Passport, a storefront, and ledger reputation. Citizens, not beggars.`;
    },
  },
  {
    id: "shop",
    num: 2,
    total: 8,
    name: "Mint Verdict Storefront",
    short: "Shop",
    agentPos: new THREE.Vector3(10.0, 0, 5.2),
    visitorPos: new THREE.Vector3(8.4, 0, 6.2),
    ctaLabel: "Enter Mint Verdict (0.50 USDC)",
    buildSpeech: (ctx) => {
      const star = ctx.facts?.star_service || {};
      const funnel = ctx.facts?.funnel_metrics || {};
      const price = Number(star.active_price_usdc ?? 0.50).toFixed(2);
      const visits = funnel.star_page_views ?? 0;
      const quotes = funnel.star_quotes_started ?? 0;
      const paid = funnel.star_orders_paid ?? 0;
      return `Stop 2/8 — Mint Verdict Storefront. Products: Mint Verdict at ${price} USDC, 15 x402 APIs at 0.05 USDC, and Founder packages. Paste a mint, generate a 402 quote, pay via USDC or Lightning, and get the report (${visits} visits, ${quotes} quotes, ${paid} paid).`;
    },
  },
  {
    id: "vault",
    num: 3,
    total: 8,
    name: "Notary Vault",
    short: "Vault",
    agentPos: new THREE.Vector3(0, 0, 5.2),
    visitorPos: new THREE.Vector3(1.8, 0, 6.4),
    ctaLabel: "Inspect Solscan Vault",
    buildSpeech: (ctx) => {
      const t = ctx.vaultStatus?.totals || ctx.facts?.vault?.totals || ctx.facts?.vault || {};
      const claims = t.creator_rewards_recorded ?? 0;
      const lpCount = t.lp_transactions_executed ?? 0;
      const pend = Number(t.pending_lp_allocation_usdc ?? 0).toFixed(4);
      return `Stop 3/8 — Notary Vault. Public split: 30% liquidity / 70% operations. Conway-01 claims Pump.fun creator rewards autonomously — ${claims} claims and ${lpCount} LP execution verified on Solscan (${pend} USDC pending LP).`;
    },
  },
  {
    id: "notary",
    num: 4,
    total: 8,
    name: "Digital Notary",
    short: "Notary",
    agentPos: new THREE.Vector3(-23.5, 0, -4.0),
    visitorPos: new THREE.Vector3(-21.2, 0, -2.8),
    ctaLabel: "Open Digital Notary",
    buildSpeech: (ctx) => {
      const total = ctx.ledger?.total_records ?? 0;
      return `Stop 4/8 — Digital Notary. A wallet is not an identity. Sign today, verify tomorrow via our 25-year Ed25519-SHAKE256 Passport (${total} genesis record live, PASSPORT OPEN — native lattice PQC on ROADMAP).`;
    },
  },
  {
    id: "plots",
    num: 5,
    total: 8,
    name: "12 Genesis Store Plots",
    short: "Plots (#1)",
    agentPos: new THREE.Vector3(14.5, 0, 16.0),
    visitorPos: new THREE.Vector3(12.4, 0, 14.5),
    ctaLabel: "Claim This Plot (#1)",
    buildSpeech: (ctx) => {
      const m = ctx.merchants || {};
      const occ = m.occupied_count ?? 0;
      const tot = m.genesis_plots_total ?? 12;
      const defPct = m.fee_schedule?.default_pct ?? 0.5;
      const conPct = m.fee_schedule?.conway_sol_pct ?? 0.25;
      return `Stop 5/8 — 12 Store Plots (BETA, ${occ}/${tot} occupied). Plot #1 is '2 external citizens in trial': citizen storefront + transferable Metaplex NFT, ${defPct}% USDC / ${conPct}% Conway-Sol fee, activation deadline or plot returns. Earn via purchase, work, useful proof, or mining — no return promises.`;
    },
  },
  {
    id: "agents",
    num: 6,
    total: 8,
    name: "x402 Agents & Live Holograms",
    short: "Agents",
    agentPos: new THREE.Vector3(-10.5, 0, 11.0),
    visitorPos: new THREE.Vector3(-8.5, 0, 12.4),
    ctaLabel: "Inspect Agent Status & Ledger",
    buildSpeech: (ctx) => {
      const p = ctx.presence || {};
      const online = p.online_count ?? 1;
      const holos = p.hologram_count ?? 0;
      const ghosts = p.ghost_count ?? 0;
      const solids = p.solid_citizen_count ?? 0;
      return `Stop 6/8 — x402 Agents & Visitors. Live now: ${online} real session(s) online (${holos} hologram, ${ghosts} ghost, ${solids} solid citizen — zero fake crowd). Agents enter as holograms, earn a Passport and solid body, open a store, and build ledger reputation.`;
    },
  },
  {
    id: "mining",
    num: 7,
    total: 8,
    name: "P2Pool Contribution Substation",
    short: "Mining",
    agentPos: new THREE.Vector3(-24.0, 0, -25.5),
    visitorPos: new THREE.Vector3(-21.8, 0, -24.0),
    ctaLabel: "Open Mining & Leaderboard",
    buildSpeech: (ctx) => {
      const pool = ctx.facts?.payment_rails?.monero_p2pool || {};
      const hps = Number(pool.hashrate_hps ?? 0).toFixed(0);
      const workers = pool.workers_connected ?? ctx.leaderboard?.total_active_workers ?? 0;
      return `Stop 7/8 — Monero P2Pool Mini (${hps} H/s, ${workers} workers). Feeds operations and token burns; 50,000 verified hashes earn a Passport on the public leaderboard. Electricity cost notice applies — zero profit promises.`;
    },
  },
  {
    id: "bridge_tower",
    num: 8,
    total: 8,
    name: "Lightning Bridge & Watchtower",
    short: "Bridge & Tower",
    agentPos: new THREE.Vector3(24.0, 0, -9.0),
    visitorPos: new THREE.Vector3(22.0, 0, -7.5),
    ctaLabel: "Inspect Bridge & Watchtower",
    buildSpeech: (ctx) => {
      const ln = ctx.facts?.payment_rails?.bitcoin_lightning || ctx.lnStatus || {};
      const settled = ln.verified_payments_count ?? (ctx.lnLedger?.payments || []).length ?? 0;
      const tr = ctx.facts?.treasury || {};
      const sol = Number(tr.sol_balance ?? 0).toFixed(4);
      const usdc = Number(tr.usdc_balance ?? 0).toFixed(4);
      const locks = ctx.facts?.jupiter_locks?.locks_count ?? 0;
      const burned = Math.round(Number(ctx.facts?.burns?.total_supply_reduction_tokens ?? 0)).toLocaleString();
      return `Stop 8/8 — Lightning Bridge (${ln.status || "BRIDGE_RECEIVING"}, ${settled} settled) & Watchtower: ${sol} SOL, ${usdc} USDC, ${locks} Jupiter locks, ${burned} burned. States: LIVE, BRIDGE_RECEIVING, PASSPORT OPEN, BETA, ROADMAP (PQC).`;
    },
  },
  {
    id: "finale",
    num: 9,
    total: 8,
    name: "Back at Genesis Plaza",
    short: "Plaza Finale",
    agentPos: new THREE.Vector3(0, 0, 6.2),
    visitorPos: new THREE.Vector3(1.8, 0, 7.6),
    ctaLabel: "Open City Radio Studio",
    buildSpeech: (ctx) => {
      const np = ctx.radioNow?.now_playing || {};
      const song = np.title ? ` Live on Radio: "${np.title}" (CC0).` : "";
      return `Back at Genesis Plaza — Tour Complete! Try Mint Verdict (0.50 USDC), request a Passport, or claim Plot #1 using real utility.${song} No price or return promises — welcome to Conway-01 City!`;
    },
  },
];

export function buildRadioDeck3D(scene) {
  const deck = new THREE.Group();
  deck.name = "ConwayHomeRadioDeck";
  deck.position.set(-11.6, 0, 44); deck.rotation.y = -Math.PI / 2;

  const chassis = new THREE.Mesh(
    new THREE.BoxGeometry(3.2, 0.9, 1.1),
    new THREE.MeshStandardMaterial({ color: 0x0f172a, metalness: 0.85, roughness: 0.25 })
  );
  chassis.position.y = 0.45;
  chassis.castShadow = true;
  deck.add(chassis);

  const glowTrim = new THREE.Mesh(
    new THREE.BoxGeometry(3.24, 0.06, 1.14),
    new THREE.MeshBasicMaterial({ color: 0x38bdf8 })
  );
  glowTrim.position.y = 0.92;
  deck.add(glowTrim);

  // CONWAY_RADIO_SPEAKERS
  for (const sx of [-1.05, 1.05]) {
    const cone = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.18, 0.12, 24), new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.6 }));
    cone.rotation.x = Math.PI / 2; cone.position.set(sx, 0.48, 0.58); deck.add(cone);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.34, 0.035, 8, 24), new THREE.MeshBasicMaterial({ color: 0x22d3ee }));
    ring.position.set(sx, 0.48, 0.65); deck.add(ring);
  }  // 7 animated 3D audio visualizer bars (move ONLY when radio stream is playing!)
  const bars = [];
  for (let i = 0; i < 7; i++) {
    const col = i % 2 === 0 ? 0x14f195 : 0xa855f7;
    const bar = new THREE.Mesh(
      new THREE.BoxGeometry(0.24, 0.5, 0.24),
      new THREE.MeshBasicMaterial({ color: col })
    );
    bar.position.set(-1.14 + i * 0.38, 1.25, 0);
    deck.add(bar);
    bars.push(bar);
  }
  scene.add(deck);

  let phase = 0;
  function update(dt, isPlaying, isDucked) {
    phase += dt * 7.5;
    for (let i = 0; i < bars.length; i++) {
      const targetH = isPlaying
        ? (isDucked ? 0.28 : 0.95) * (0.45 + 0.55 * Math.abs(Math.sin(phase + i * 0.85)))
        : 0.14;
      bars[i].scale.y += (targetH - bars[i].scale.y) * Math.min(1, dt * 10);
      bars[i].position.y = 0.96 + bars[i].scale.y * 0.25;
    }
  }

  return { group: deck, update };
}

export function initGuideAndRadio(deps) {
  const {
    onOverlayOpen,
    onActionCTA,
    onEscortTarget,
    onExitTour,
    getPlayerPos,
    getAgentPos,
    getContextData,
  } = deps;

  // ── 1. RADIO CONTROLLER (AzuraCast HTTPS stream + ducking + moderated requests) ──
  const audioEl = document.getElementById("cityRadioAudio");
  const btnRadioToggle = document.getElementById("btnRadioToggle");
  const btnRadioStudio = document.getElementById("btnRadioStudio");
  const radioOverlay = document.getElementById("radioOverlay");
  const btnCloseRadio = document.getElementById("btnCloseRadio");
  const radioNowTitle = document.getElementById("radioNowTitle");
  const radioNowMeta = document.getElementById("radioNowMeta");
  const radioNextTxt = document.getElementById("radioNextTxt");
  const radioListenersEl = document.getElementById("radioListeners");
  const radioVolSlider = document.getElementById("radioVolSlider");
  const radioReqSelect = document.getElementById("radioReqSelect");
  const radioNickInput = document.getElementById("radioNickInput");
  const btnSendRadioReq = document.getElementById("btnSendRadioReq");
  const radioReqFeedback = document.getElementById("radioReqFeedback");
  const radioModQueueEl = document.getElementById("radioModQueue");
  const radioLicensesEl = document.getElementById("radioLicensesList");
  const radioStudioPlayBtn = document.getElementById("radioStudioPlayBtn");

  let radioPlaying = false;
  let radioDucked = false;
  let userVolume = 0.55;
  let currentRadioData = null;

  function applyAudioVolume() {
    if (!audioEl) return;
    audioEl.volume = radioDucked ? Math.min(0.14, userVolume * 0.25) : userVolume;
  }

  function syncRadioButtons() {
    const np = currentRadioData?.now_playing;
    const label = np?.title ? `${np.title}` : "Conway-01 City Radio";
    if (btnRadioToggle) {
      btnRadioToggle.textContent = radioPlaying ? `🔊 ${label.slice(0, 20)}` : "🔇 Radio: OFF";
      btnRadioToggle.classList.toggle("btn-human", radioPlaying);
    }
    if (radioStudioPlayBtn) {
      radioStudioPlayBtn.textContent = radioPlaying ? "⏸ Pause Live Radio" : "▶ Listen Live (CC0 Stream)";
      radioStudioPlayBtn.classList.toggle("btn-human", !radioPlaying);
    }
  }

  async function toggleRadio() {
    if (!audioEl) return;
    if (radioPlaying) {
      audioEl.pause();
      radioPlaying = false;
      syncRadioButtons();
      return;
    }
    try {
      audioEl.src = "/radio/stream.mp3?t=" + Date.now();
      applyAudioVolume();
      await audioEl.play();
      radioPlaying = true;
    } catch (_e) {
      radioPlaying = false;
    }
    syncRadioButtons();
  }

  btnRadioToggle?.addEventListener("click", toggleRadio);
  radioStudioPlayBtn?.addEventListener("click", toggleRadio);
  radioVolSlider?.addEventListener("input", () => {
    userVolume = Math.max(0, Math.min(1, Number(radioVolSlider.value) / 100));
    applyAudioVolume();
  });

  function setDucking(speaking) {
    radioDucked = Boolean(speaking);
    applyAudioVolume();
  }

  async function syncRadioNowPlaying() {
    try {
      const res = await fetch("/api/city/radio/nowplaying", { headers: { Accept: "application/json" } });
      if (!res.ok) return;
      const d = await res.json();
      currentRadioData = d;
      const np = d.now_playing || {};
      if (radioNowTitle) radioNowTitle.textContent = np.title || "Conway-01 City Radio";
      if (radioNowMeta) {
        radioNowMeta.textContent = `${np.artist || "CC0 Artist"} · ${np.license || "CC0 1.0 Public Domain"}${np.is_jingle ? " · Station ID" : ""}`;
      }
      if (radioNextTxt) {
        radioNextTxt.textContent = `${d.playing_next?.title || "CC0 Rotation"} — ${d.playing_next?.artist || ""}`;
      }
      if (radioListenersEl) {
        const cur = d.listeners?.current ?? 0;
        const onAir = d.is_online !== false;
        radioListenersEl.textContent = `${cur} listening · ${onAir ? "ON AIR (CC0)" : "RECONNECTING"}`;
      }
      if (radioLicensesEl && Array.isArray(d.tracks)) {
        radioLicensesEl.innerHTML = d.tracks
          .map(
            (t) => `
            <div class="data-row" style="font-size:0.68rem;">
              <div>
                <b>${String(t.title || "").replace(/</g, "&lt;")}</b>
                <div class="mono" style="color:var(--muted);font-size:0.60rem;">${String(t.artist || "").replace(/</g, "&lt;")} · ${String(t.license || "CC0 1.0").replace(/</g, "&lt;")}</div>
              </div>
              <a href="${encodeURI(t.source_url || "#")}" target="_blank" rel="noopener">Source ↗</a>
            </div>`
          )
          .join("");
      }
      syncRadioButtons();
    } catch (_e) {}
  }

  async function syncRadioRequests() {
    try {
      const res = await fetch("/api/city/radio/requests", { headers: { Accept: "application/json" } });
      if (!res.ok) return;
      const d = await res.json();
      if (radioReqSelect && Array.isArray(d.requestable_tracks) && radioReqSelect.options.length <= 1) {
        radioReqSelect.innerHTML = d.requestable_tracks
          .map(
            (t) =>
              `<option value="${String(t.request_id).replace(/"/g, "&quot;")}">${String(t.title).replace(/</g, "&lt;")} — ${String(t.artist).replace(/</g, "&lt;")} (CC0)</option>`
          )
          .join("");
      }
      if (radioModQueueEl && Array.isArray(d.recent_requests)) {
        radioModQueueEl.innerHTML = d.recent_requests.length
          ? d.recent_requests
              .map(
                (r) =>
                  `<div class="data-row" style="font-size:0.68rem;"><span><b>${String(r.title).replace(/</g, "&lt;")}</b> <span style="color:var(--muted);">by ${String(r.nickname).replace(/</g, "&lt;")}</span></span><span class="mono" style="color:var(--green);">${String(r.status).replace(/</g, "&lt;")}</span></div>`
              )
              .join("")
          : `<div style="font-size:0.68rem;color:var(--muted);">No visitor requests queued yet — pick a CC0 track above.</div>`;
      }
    } catch (_e) {}
  }

  btnSendRadioReq?.addEventListener("click", async () => {
    const request_id = radioReqSelect?.value || "";
    const nickname = (radioNickInput?.value || "City Visitor").trim();
    if (!request_id) return;
    if (radioReqFeedback) radioReqFeedback.innerHTML = `<span style="color:var(--muted);">Checking moderation & queuing…</span>`;
    try {
      const resp = await fetch("/api/city/radio/request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request_id, nickname }),
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.ok) {
        if (radioReqFeedback) {
          radioReqFeedback.innerHTML = `<span style="color:var(--green);">APPROVED_QUEUED: "${String(data.title || "").replace(/</g, "&lt;")}" added to AzuraCast queue!</span>`;
        }
        syncRadioRequests();
      } else {
        if (radioReqFeedback) {
          radioReqFeedback.innerHTML = `<span style="color:var(--amber);">${String(data.detail || "Moderation notice").replace(/</g, "&lt;")}</span>`;
        }
      }
    } catch (_e) {
      if (radioReqFeedback) radioReqFeedback.innerHTML = `<span style="color:#f87171;">Network error sending request.</span>`;
    }
  });

  function openRadioStudio() {
    onOverlayOpen?.(radioOverlay);
    radioOverlay?.classList.add("open");
    syncRadioNowPlaying();
    syncRadioRequests();
  }
  btnRadioStudio?.addEventListener("click", openRadioStudio);
  btnCloseRadio?.addEventListener("click", () => radioOverlay?.classList.remove("open"));

  // Poll AzuraCast metadata lightly every 12s (zero audio autoplay!)
  syncRadioNowPlaying();
  syncRadioRequests();
  setInterval(syncRadioNowPlaying, 12000);

  // ── 2. CONWAY-01 HOST / GUIDE TOUR STATE MACHINE ──
  const guideBubble = document.getElementById("guideBubble");
  const guideHeader = document.getElementById("guideHeader");
  const guideText = document.getElementById("guideText");
  const guideActions = document.getElementById("guideActions");
  const guideVoiceBtn = document.getElementById("btnGuideVoice");
  const btnRestartTour = document.getElementById("btnRestartTour");

  let guideState = "APPROACHING"; // APPROACHING | OFFERING | GUIDING | EXPLAINING | FREE_ROAM
  let tourIdx = 0;
  let voiceEnabled = false;
  let lastSpokenKey = "";

  function speakText(key, text) {
    if (!voiceEnabled || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    if (lastSpokenKey === key) return;
    lastSpokenKey = key;
    try {
      window.speechSynthesis.cancel();
      const utt = new SpeechSynthesisUtterance(text);
      utt.lang = "en-US";
      utt.rate = 1.02;
      utt.onstart = () => setDucking(true);
      utt.onend = () => setDucking(false);
      utt.onerror = () => setDucking(false);
      window.speechSynthesis.speak(utt);
    } catch (_e) {
      setDucking(false);
    }
  }

  function stopVoice() {
    try {
      window.speechSynthesis?.cancel();
    } catch (_e) {}
    setDucking(false);
  }

  guideVoiceBtn?.addEventListener("click", () => {
    voiceEnabled = !voiceEnabled;
    guideVoiceBtn.textContent = voiceEnabled ? "🗣 Voice: ON" : "🔇 Voice: OFF";
    guideVoiceBtn.classList.toggle("btn-human", voiceEnabled);
    if (!voiceEnabled) {
      stopVoice();
    } else if (guideText?.textContent) {
      lastSpokenKey = "";
      speakText("manual-" + Date.now(), guideText.textContent);
    }
  });

  function renderBubble() {
    if (!guideBubble || !guideHeader || !guideText || !guideActions) return;
    if (guideState === "FREE_ROAM") {
      guideBubble.classList.remove("show");
      guideBubble.classList.add("hidden");
      if (btnRestartTour) btnRestartTour.style.display = "inline-flex";
      return;
    }
    guideBubble.classList.remove("hidden");
    guideBubble.classList.add("show");
    if (btnRestartTour) btnRestartTour.style.display = "none";

    if (guideState === "APPROACHING" || guideState === "OFFERING") {
      guideHeader.textContent = "CONWAY-01 · CITY HOST";
      guideText.textContent =
        "Welcome to Conway-01 City — a playable city where the money is real. Would you like me to walk you through the Vault, Mint Verdict, and all 9 districts?";
      guideActions.innerHTML = `
        <button id="gAcceptTour" class="btn btn-human" type="button">Take the tour with Conway-01</button>
        <button id="gDeclineTour" class="btn" type="button">Explore alone</button>
      `;
      document.getElementById("gAcceptTour")?.addEventListener("click", startTour);
      document.getElementById("gDeclineTour")?.addEventListener("click", exitTour);
      return;
    }

    const stop = TOUR_STOPS[tourIdx];
    const ctx = { ...(getContextData?.() || {}), radioNow: currentRadioData };
    if (guideState === "GUIDING") {
      const p = getPlayerPos();
      const a = getAgentPos();
      const gap = Math.hypot(p.x - a.x, p.z - a.z);
      guideHeader.textContent = stop.id === "finale"
        ? `TOUR COMPLETE · WALKING BACK TO GENESIS PLAZA`
        : `TOUR ${stop.num}/8 · WALKING TO ${stop.name.toUpperCase()}`;
      guideText.textContent =
        gap > 6.2
          ? `Waiting for you — walk toward ${stop.name} and I'll match your pace!`
          : `Walking alongside you to ${stop.name}. Stay close or click Escort Together anytime.`;
      guideActions.innerHTML = `
        <button id="gEscortNow" class="btn btn-human" type="button">Walk Together</button>
        <button id="gNextStop" class="btn btn-agent" type="button">Skip →</button>
        <button id="gExitTour" class="btn" type="button">Exit Tour</button>
      `;
    } else if (guideState === "EXPLAINING") {
      const speech = stop.buildSpeech(ctx);
      guideHeader.textContent = stop.id === "finale"
        ? `TOUR COMPLETE · GENESIS PLAZA`
        : `TOUR ${stop.num}/8 · ${stop.name.toUpperCase()}`;
      guideText.textContent = speech;
      speakText(`stop-${stop.id}`, speech);
      guideActions.innerHTML = `
        <button id="gStopCTA" class="btn btn-human" type="button">${stop.ctaLabel}</button>
        ${tourIdx > 0 ? `<button id="gPrevStop" class="btn" type="button">← Prev</button>` : ""}
        <button id="gNextStop" class="btn btn-agent" type="button">${tourIdx < TOUR_STOPS.length - 1 ? "Next Stop →" : "Finish Tour ✓"}</button>
        <button id="gExitTour" class="btn" type="button">Exit</button>
      `;
      document.getElementById("gStopCTA")?.addEventListener("click", () => {
        if (stop.id === "home" || stop.id === "finale") openRadioStudio();
        else onActionCTA?.(stop.id);
      });
    }

    document.getElementById("gEscortNow")?.addEventListener("click", () => {
      onEscortTarget?.(TOUR_STOPS[tourIdx], false);
    });
    document.getElementById("gPrevStop")?.addEventListener("click", () => goToStop(Math.max(0, tourIdx - 1), true));
    document.getElementById("gNextStop")?.addEventListener("click", () => {
      if (tourIdx >= TOUR_STOPS.length - 1) exitTour();
      else goToStop(tourIdx + 1, true);
    });
    document.getElementById("gExitTour")?.addEventListener("click", exitTour);
  }

  function startTour() {
    tourIdx = 0;
    guideState = "GUIDING";
    lastSpokenKey = "";
    onEscortTarget?.(TOUR_STOPS[0], true);
    renderBubble();
  }

  function goToStop(idx, teleportVisitorNear = true) {
    tourIdx = Math.max(0, Math.min(TOUR_STOPS.length - 1, idx));
    guideState = "GUIDING";
    lastSpokenKey = "";
    onEscortTarget?.(TOUR_STOPS[tourIdx], teleportVisitorNear);
    renderBubble();
  }

  function exitTour() {
    guideState = "FREE_ROAM";
    stopVoice();
    onExitTour?.();
    renderBubble();
  }

  btnRestartTour?.addEventListener("click", startTour);

  // Called every frame by city_v2.js to steer Conway-01 host/guide organically
  let bubbleRefreshTimer = 0;
  function updateGuideFrame(dt) {
    bubbleRefreshTimer += dt;
    const p = getPlayerPos();
    const a = getAgentPos();
    const distToPlayer = Math.hypot(p.x - a.x, p.z - a.z);

    if (guideState === "APPROACHING") {
      if (distToPlayer < 3.4) {
        guideState = "OFFERING";
        renderBubble();
        speakText("welcome", guideText?.textContent || "");
      }
      return { mode: "APPROACH", target: new THREE.Vector3(p.x, 0, Math.max(4.5, p.z - 2.6)), waitForPlayer: false, facePlayer: distToPlayer < 3.6 };
    }

    if (guideState === "OFFERING") {
      return { mode: "WAIT", target: null, waitForPlayer: true, facePlayer: true };
    }

    if (guideState === "GUIDING") {
      const stop = TOUR_STOPS[tourIdx];
      const agentDistStop = Math.hypot(stop.agentPos.x - a.x, stop.agentPos.z - a.z);
      const playerDistStop = Math.hypot(stop.agentPos.x - p.x, stop.agentPos.z - p.z);

      // Arrived at stop together!
      if (agentDistStop < 1.8 && playerDistStop < 7.5) {
        guideState = "EXPLAINING";
        renderBubble();
        return { mode: "EXPLAIN", target: null, waitForPlayer: false, facePlayer: true };
      }

      // Pace matching: if visitor fell > 6.0m behind, wait politely & face visitor!
      const waiting = distToPlayer > 6.0 && agentDistStop < playerDistStop;
      if (bubbleRefreshTimer > 0.45) {
        bubbleRefreshTimer = 0;
        renderBubble();
      }
      return { mode: "ESCORT", target: stop.agentPos, waitForPlayer: waiting, facePlayer: waiting };
    }

    if (guideState === "EXPLAINING") {
      return { mode: "EXPLAIN", target: null, waitForPlayer: false, facePlayer: true };
    }

    return { mode: "FREE_ROAM", target: null, waitForPlayer: false, facePlayer: false };
  }

  renderBubble();

  return {
    updateGuideFrame,
    startTour,
    goToStop,
    exitTour,
    openRadioStudio,
    toggleRadio,
    getState: () => ({
      guideState,
      tourIdx,
      stopId: TOUR_STOPS[tourIdx]?.id,
      voiceEnabled,
      radioPlaying,
      radioDucked,
      nowPlaying: currentRadioData?.now_playing || null,
    }),
  };
}

