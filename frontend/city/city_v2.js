/**
 * frontend/city/city_v2.js
 * Conway-01 Playable 3D City — Phase B (GTA-Night Real Streets + Interior Mapping + Wet Asphalt
 * + Rapier KinematicCharacterController & Anti-Wall Camera + NavMesh + Mint Verdict Storefront)
 */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { DRACOLoader } from "three/addons/loaders/DRACOLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
import { RGBELoader } from "three/addons/loaders/RGBELoader.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";
import { ShaderPass } from "three/addons/postprocessing/ShaderPass.js";
import { FXAAShader } from "three/addons/shaders/FXAAShader.js";
import * as BufferGeometryUtils from "three/addons/utils/BufferGeometryUtils.js";
import { mergeGeometries as bld1Merge } from "three/addons/utils/BufferGeometryUtils.js";
import RAPIER from "@dimforge/rapier3d-compat";
import { Pathfinding } from "three-pathfinding";
import { buildConwayCharacter } from "/city/js/conway_character.js?v=20261217220411";
import { createInteriorMappingMaterial, createNightSkyDome, createWetAsphaltMaterial } from "/city/js/shaders.js?v=20261218003955";
import { entrarSalaPublica } from "/city/js/salas_publicas.js?v=20261221065500";
import { buildPhaseDDistricts, DISTRICT_TRIGGERS, renderDistrictPanelHTML } from "/city/js/districts_phase_d.js?v=20261221080800";
import { buildUrbanLife, createMiniRadar } from "/city/js/urban_life.js?v=20261218193500";
import { buildRadioDeck3D, initGuideAndRadio } from "/city/js/guide_radio.js?v=20261219073000";
import { buildCitizenBotAvatar } from "/city/js/citizen_avatar.js?v=20261221062600";
import { createCityBillboards, createCityLiveJumbotron, createPlotsController } from "/city/js/city_plots.js?v=20261221081800";
import { createWeatherSystem } from "/city/js/weather.js?v=20261218092000";
import { createCityWebSocketClient } from "/city/js/websocket.js?v=20261217220411";
import { createReadOnlyWalletController } from "/city/js/wallet.js?v=20261217220411";

import { initPhase1Hub } from "/city/js/phase1_hub.js?v=20261218092000";
import { createUIInspector } from "/city/js/ui_inspector.js?v=202612222153";

import { Reflector } from "three/addons/objects/Reflector.js";
import { montarCenario } from "/city/js/cenario.js?v=20261217220411";

const SWR_TTL_MS = 60_000; /*RATE1 menos pedidos, sem 429*/
const _cache = new Map();

async function fetchSWR(url) {
  const now = Date.now();
  const hit = _cache.get(url);
  if (hit && now - hit.ts < SWR_TTL_MS) return hit.data;
  try {
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    if (!res.ok) return hit ? hit.data : null;
    const data = await res.json();
    _cache.set(url, { ts: Date.now(), data });
    return data;
  } catch (_e) {
    return hit ? hit.data : null;
  }
}

function esc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ── Urban Masterplan (Exact 120x120m Master Order Coordinates, 14m Genesis Plaza) ──
const ROAD_CENTERS = [-28, 0, 28];
const BUILDING_BLOCKS = [
  // Inner Downtown Blocks framing 14m Genesis / Notary Plaza
  { id: "blk_nw", x: -20, z: -20, w: 8, d: 8, h: 18, glb: "commercial_building-skyscraper-a.glb", accent: 0xa855f7 },
  { id: "blk_ne", x: 20, z: -20, w: 8, d: 8, h: 21, glb: "commercial_building-skyscraper-b.glb", accent: 0x38bdf8 },
  { id: "blk_sw", x: -20, z: 20, w: 8, d: 8, h: 15, glb: "commercial_building-a.glb", accent: 0x14f195 },
  { id: "blk_se", x: 20, z: 20, w: 8, d: 8, h: 14, glb: "commercial_building-b.glb", accent: 0xf59e0b },

  // Outer Perimeter Towers (GTA Night Skyline — 3-Level LOD)
  { id: "out_n1", x: -18, z: -42, w: 10, d: 10, h: 28, glb: "commercial_building-skyscraper-c.glb", accent: 0xa855f7 },
  { id: "out_n2", x: 18, z: -42, w: 10, d: 10, h: 32, glb: "commercial_building-skyscraper-d.glb", accent: 0x38bdf8 },
  { id: "out_w1", x: -42, z: -18, w: 10, d: 10, h: 25, glb: "commercial_building-skyscraper-b.glb", accent: 0xa855f7 },
  { id: "out_w2", x: -42, z: 18, w: 10, d: 10, h: 21, glb: "commercial_building-c.glb", accent: 0x14f195 },
  { id: "out_e1", x: 42, z: -18, w: 10, d: 10, h: 28, glb: "commercial_building-skyscraper-a.glb", accent: 0x38bdf8 },
  { id: "out_e2", x: 42, z: 18, w: 10, d: 10, h: 22, glb: "commercial_building-d.glb", accent: 0x38bdf8 },
  { id: "out_s1", x: -18, z: 42, w: 10, d: 10, h: 23, glb: "commercial_building-e.glb", accent: 0xa855f7 },
  { id: "out_s2", x: 18, z: 42, w: 10, d: 10, h: 25, glb: "commercial_building-f.glb", accent: 0x14f195 },
  { id: "out_nw", x: -42, z: -42, w: 11, d: 11, h: 34, glb: "commercial_building-skyscraper-d.glb", accent: 0xa855f7 },
  { id: "out_ne", x: 42, z: -42, w: 11, d: 11, h: 36, glb: "commercial_building-skyscraper-c.glb", accent: 0x38bdf8 },
  { id: "out_sw", x: -42, z: 42, w: 11, d: 11, h: 29, glb: "commercial_building-skyscraper-a.glb", accent: 0x14f195 },
  { id: "out_se", x: 42, z: 42, w: 11, d: 11, h: 30, glb: "commercial_building-skyscraper-b.glb", accent: 0x38bdf8 },
];

const VAULT_MONUMENT = { id: "vault_core", x: 0, z: 0, w: 5.4, d: 5.4 };
const SHOP_DOOR_TRIGGER = new THREE.Vector3(14.6, 0, 20.0);  // Right in front of Mint Verdict Shop door
const VAULT_DOOR_TRIGGER = new THREE.Vector3(0.0, 0, 4.8);
const CONWAY_SOL_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump";

function shortAddr(s) {
  const t = String(s || "");
  return t.length > 14 ? `${t.slice(0, 6)}…${t.slice(-6)}` : t;
}

const WAYPOINTS = {
  plazaSouth: new THREE.Vector3(0, 0, 10.5),
  plazaEast: new THREE.Vector3(10.0, 0, 4.0),
  plazaNorth: new THREE.Vector3(0, 0, -10.5),
  plazaWest: new THREE.Vector3(-10.5, 0, 0),
  shopFront: new THREE.Vector3(10.5, 0, 20.0),
  homeFront: new THREE.Vector3(-35.0, 0, 35.0),
  notaryCorner: new THREE.Vector3(-23.8, 0, -4.0),
  bridgeCorner: new THREE.Vector3(28.0, 0, -8.0),
};

// Build exact triangulated NavMesh covering ONLY walkable streets & plaza ring
function buildStreetNavMeshGeometry() {
  const rects = [];
  function addRect(x0, x1, z0, z1) {
    const w = x1 - x0;
    const d = z1 - z0;
    const g = new THREE.PlaneGeometry(w, d, Math.max(1, Math.round(w / 4)), Math.max(1, Math.round(d / 4)));
    g.rotateX(-Math.PI / 2);
    g.translate((x0 + x1) / 2, 0, (z0 + z1) / 2);
    rects.push(g);
  }
  const stripHalf = 3.2;
  const xs = [-24, 0, 24];
  const zs = [-24, 0, 24];

  for (const cx of xs) {
    for (const cz of zs) {
      if (cx === 0 && cz === 0) continue;
      addRect(cx - stripHalf, cx + stripHalf, cz - stripHalf, cz + stripHalf);
    }
  }
  for (const cz of zs) {
    if (cz === 0) {
      addRect(-24 + stripHalf, -8.2, -stripHalf, stripHalf);
      addRect(8.2, 24 - stripHalf, -stripHalf, stripHalf);
    } else {
      addRect(-24 + stripHalf, -stripHalf, cz - stripHalf, cz + stripHalf);
      addRect(stripHalf, 24 - stripHalf, cz - stripHalf, cz + stripHalf);
    }
  }
  for (const cx of xs) {
    if (cx === 0) {
      addRect(-stripHalf, stripHalf, -24 + stripHalf, -8.2);
      addRect(-stripHalf, stripHalf, 8.2, 24 - stripHalf);
    } else {
      addRect(cx - stripHalf, cx + stripHalf, -24 + stripHalf, -stripHalf);
      addRect(cx - stripHalf, cx + stripHalf, stripHalf, 24 - stripHalf);
    }
  }
  // Central Plaza walkable ring around Notary Vault
  addRect(-8.2, 8.2, 3.4, 8.2);
  addRect(-8.2, 8.2, -8.2, -3.4);
  addRect(-8.2, -3.4, -3.4, 3.4);
  addRect(3.4, 8.2, -3.4, 3.4);

  const merged = BufferGeometryUtils.mergeGeometries(rects, false);
  return BufferGeometryUtils.mergeVertices(merged, 0.05);
}

// Create high-resolution architectural storefront neon fascia sign
function createStorefrontSignTexture(title, subtitle) {
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 128;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#06101f";
  ctx.fillRect(0, 0, 512, 128);
  ctx.strokeStyle = "#14f195";
  ctx.lineWidth = 6;
  ctx.strokeRect(6, 6, 500, 116);
  ctx.fillStyle = "#14f195";
  ctx.font = "900 44px 'Segoe UI', system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(title, 256, 62);
  ctx.fillStyle = "#38bdf8";
  ctx.font = "700 22px monospace";
  ctx.fillText(subtitle, 256, 100);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

async function bootPlayableCity() {
  const canvas = document.getElementById("cityCanvas");
  const wrap = document.getElementById("viewport3d");
  const engineChip = document.getElementById("chipEngine");
  const statusEl = document.getElementById("agentStatusText");
  const signAgentSub = document.getElementById("signAgentSub");
  const streetPrompt = document.getElementById("streetPrompt");
  const streetPromptText = document.getElementById("streetPromptText");
  const shopOverlay = document.getElementById("shopOverlay");
  const vaultOverlay = document.getElementById("vaultOverlay");
  const agentOverlay = document.getElementById("agentOverlay");
  const districtOverlay = document.getElementById("districtOverlay");
  const mapOverlay = document.getElementById("mapOverlay");
  const radioOverlay = document.getElementById("radioOverlay");

  // ── 1. Rapier3D Physics + KinematicCharacterController + Anti-Wall Camera Colliders ──
  let rapierWorld = null;
  let playerBody = null;
  let playerCollider = null;
  let charController = null;
  let rapierReady = false;
  try {
    await RAPIER.init();
    rapierWorld = new RAPIER.World({ x: 0, y: -9.81, z: 0 });
    rapierWorld.createCollider(RAPIER.ColliderDesc.cuboid(70, 0.5, 70).setTranslation(0, -0.5, 0));
    for (const b of BUILDING_BLOCKS) {
      rapierWorld.createCollider(
        RAPIER.ColliderDesc.cuboid(b.w / 2 + 0.35, b.h / 2, b.d / 2 + 0.35).setTranslation(b.x, b.h / 2, b.z)
      );
    }
    rapierWorld.createCollider(
      RAPIER.ColliderDesc.cuboid(VAULT_MONUMENT.w / 2, 3.0, VAULT_MONUMENT.d / 2).setTranslation(0, 3.0, 0)
    );
    // CONWAY_SOLID_ALL
    for(const [x,z,w,d] of [[35,-35,9,7],[16.9,20,2.2,6.4],[11.6,38,4,2],[12.6,38,2,2]]){
      rapierWorld.createCollider(RAPIER.ColliderDesc.cuboid(w/2+0.35,3,d/2+0.35).setTranslation(x,3,z));
    }    playerBody = rapierWorld.createRigidBody(
      RAPIER.RigidBodyDesc.kinematicPositionBased().setTranslation(0, 0.9, 22.0)
    );
    playerCollider = rapierWorld.createCollider(RAPIER.ColliderDesc.capsule(0.45, 0.38), playerBody);
    charController = rapierWorld.createCharacterController(0.08);
    charController.enableAutostep(0.35, 0.2, true);
    charController.enableSnapToGround(0.3);
    rapierReady = true;
  } catch (err) {
    console.warn("Rapier fallback:", err);
  }

  // ── 2. three-pathfinding NavMesh ──
  const pathfinding = new Pathfinding();
  const ZONE = "city";
  pathfinding.setZoneData(ZONE, Pathfinding.createZone(buildStreetNavMeshGeometry()));

  // ── 3. Three.js Renderer (WebGPU capability + WebGL2 ACES + Selective Bloom + Soft Shadows) ──
  const hasWebGPU = typeof navigator !== "undefined" && "gpu" in navigator;
  const isMobile = window.innerWidth <= 680;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: !isMobile, powerPreference: "high-performance" }); window.__conwayRenderer=renderer;renderer.info.autoReset=false;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.0));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.25; /*BUG6_LUZ*/
  renderer.shadowMap.enabled = !isMobile && new URLSearchParams(window.location.search).get("shadows") === "1";
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  if (engineChip) {
    engineChip.innerHTML = `Engine: <b>${hasWebGPU ? "WebGPU-Ready/GL2" : "WebGL2"} · ACES · Rapier · InteriorMap</b>`;
  }

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x060a16); /*NOITE1*/
  scene.fog = new THREE.FogExp2(0x060a16, 0.0058); /*NOITE1*/
  scene.add(createNightSkyDome());

  // conwayHorizonte: skyline distante pintada em textura (custo quase zero) para a cidade pequena parecer metropole
  try {
    const SW = 2048, SH = 256, skyCv = document.createElement("canvas");
    skyCv.width = SW; skyCv.height = SH;
    const sg = skyCv.getContext("2d");
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const neon = ["#38bdf8", "#a855f7", "#ff9f1c", "#14f195"];
    for (let x = 0; x < SW; ) {
      const bw = 26 + rnd() * 70, bh = 50 + Math.pow(rnd(), 1.6) * 190;
      const gr = sg.createLinearGradient(0, SH - bh, 0, SH);
      gr.addColorStop(0, "#0d1530"); gr.addColorStop(1, "#070b18");
      sg.fillStyle = gr; sg.fillRect(x, SH - bh, bw, bh);
      if (rnd() < 0.3) { sg.fillStyle = "#0d1530"; sg.fillRect(x + bw * 0.42, SH - bh - 18, bw * 0.16, 18); }
      for (let wy = SH - bh + 8; wy < SH - 6; wy += 7)
        for (let wx = x + 4; wx < x + bw - 5; wx += 6)
          if (rnd() < 0.34) { sg.fillStyle = rnd() < 0.8 ? "rgba(255,206,130,0.8)" : "rgba(120,220,255,0.85)"; sg.fillRect(wx, wy, 3, 4); }
      if (rnd() < 0.2) { sg.fillStyle = neon[Math.floor(rnd() * neon.length)]; sg.fillRect(x + bw * 0.5 - 1, SH - bh, 2, bh); }
      x += bw + rnd() * 8;
    }
    const sf = sg.createLinearGradient(0, SH - 90, 0, SH);
    sf.addColorStop(0, "rgba(50,60,140,0)"); sf.addColorStop(1, "rgba(70,80,170,0.55)");
    sg.fillStyle = sf; sg.fillRect(0, SH - 90, SW, 90);
    const skyTex = new THREE.CanvasTexture(skyCv);
    if (THREE.SRGBColorSpace) skyTex.colorSpace = THREE.SRGBColorSpace;
    skyTex.anisotropy = 4;
    const skyRing = new THREE.Mesh(
      new THREE.CylinderGeometry(135, 135, 80, 64, 1, true),
      new THREE.MeshBasicMaterial({ map: skyTex, side: THREE.BackSide, transparent: true, depthWrite: false, fog: false, toneMapped: false })
    );
    skyRing.position.y = 38;
    scene.add(skyRing);
  } catch (e) { console.warn("horizonte", e); }

  // conwayFundoRef: as torres da imagem de referencia (CONWAY-01, aguia, ponte jardim, cupula, obelisco C01) ao fundo das 4 avenidas
  import("/city/js/city_horizon_data.js?v=20261217220411").then((m) => {
    new THREE.TextureLoader().load(m.default, (tex) => {
      if (THREE.SRGBColorSpace) tex.colorSpace = THREE.SRGBColorSpace;
      tex.anisotropy = 4;
      const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, fog: false, toneMapped: false, side: THREE.DoubleSide, color: 0xe0e0e0 });
      const H = 100, W = H * (510 / 640), D = 100;
      [[0, -D, 0, 1], [D, 0, -Math.PI / 2, -1], [0, D, Math.PI, 1], [-D, 0, Math.PI / 2, -1]].forEach(([x, z, ry, flip]) => {
        const p = new THREE.Mesh(new THREE.PlaneGeometry(W, H), mat);
        p.position.set(x, H / 2 - 4, z);
        p.rotation.y = ry;
        p.scale.x = flip;
        scene.add(p);
      });
    });
  }).catch((e) => console.warn("fundo de referencia", e));

  const camera = new THREE.PerspectiveCamera(isMobile ? 60 : 52, wrap.clientWidth / wrap.clientHeight, 0.8, 220);
  camera.position.set(isMobile ? -1.8 : -3.2, isMobile ? 4.4 : 4.0, isMobile ? 27.0 : 21.0);
  camera.lookAt(0, 1.3, 10.5);

  const composer = new EffectComposer(renderer);
  composer.addPass(new RenderPass(scene, camera));
  const bloomPass = new UnrealBloomPass(
    new THREE.Vector2(Math.max(1, Math.floor(wrap.clientWidth / 4)), Math.max(1, Math.floor(wrap.clientHeight / 4))), /*CEL15_BLOOM*/
    isMobile ? 0.16 : 0.22, /*NOITE1*/
    0.45, /*NOITE1*/
    0.92 // NOITE1 selective bloom: only neon signs & vault crystal glow, zero plaza blowout!
  );
  composer.addPass(bloomPass); composer.addPass(new OutputPass());
  if (!isMobile) {
    const fxaa = new ShaderPass(FXAAShader);
    fxaa.material.uniforms.resolution.value.set(1 / (wrap.clientWidth * renderer.getPixelRatio()), 1 / (wrap.clientHeight * renderer.getPixelRatio()));
    composer.addPass(fxaa);
  }
  window.__conwayDirectRender = !/[?&]bloom=1/.test(location.search);

  // ── 4. Poly Haven CC0 HDRI (256x128 prefiltered IBL reflection map ONLY at 0.28 intensity — fast <135 KB load!) ──
  const pmrem = new THREE.PMREMGenerator(renderer);
  new RGBELoader().load("/static/city/assets/hdri/shanghai_bund_1k.hdr?v=256", (hdrTex) => {
    const envMap = pmrem.fromEquirectangular(hdrTex).texture;
    scene.environment = envMap;
    scene.environmentIntensity = 0.22; /*NOITE1*/
    hdrTex.dispose();
    pmrem.dispose();
  });

  // Dramatic GTA Night Lighting + Crisp ShadowMap (calibrated for zero blowout)
  scene.add(new THREE.HemisphereLight(0x24365e, 0x1a2233, 0.85));
  const moonLight = new THREE.DirectionalLight(0x8fb4ff, 0.80);
  const hemiLight = scene.children.find((o) => o.isHemisphereLight);
  function applyCityClock() {
    const h = new Date().getHours() + new Date().getMinutes() / 60;
    const day = 0; // Conway City is neon night, always
    if (hemiLight) hemiLight.intensity = 0.26 + day * 0.75; /*NOITE1*/
    moonLight.intensity = 0.50 + day * 1.5; /*NOITE1*/
    scene.fog.density = 0.0058 - day * 0.003; /*NOITE1*/
  }
  applyCityClock(); setInterval(applyCityClock, 60000);
  moonLight.position.set(20, 32, 22);
  moonLight.castShadow = true;
  moonLight.shadow.mapSize.set(1024, 1024);
  moonLight.shadow.camera.near = 2;
  moonLight.shadow.camera.far = 110;
  const sc = 42;
  moonLight.shadow.camera.left = -sc;
  moonLight.shadow.camera.right = sc;
  moonLight.shadow.camera.top = sc;
  moonLight.shadow.camera.bottom = -sc;
  moonLight.shadow.bias = -0.0005;
  scene.add(moonLight); window.__scene = scene;

  // REAL7_ESTUDO luz cacheada, PBR certo, contacto, hierarquia emissive
  try{const testLighting = new URLSearchParams(window.location.search).get("lighting") !== "0";if(testLighting){const rim=new THREE.PointLight(0x38bdf8,0.9,10);rim.position.set(3,2.5,3);scene.add(rim);const fill=new THREE.PointLight(0xa855f7,0.5,10);fill.position.set(-3,2,-3);scene.add(fill);}
  const pool=(x,z,c,s)=>{const m=new THREE.Mesh(new THREE.CircleGeometry(s,32),new THREE.MeshBasicMaterial({color:c,transparent:true,opacity:0.025,depthWrite:false}));m.rotation.x=-Math.PI/2;m.position.set(x,0.03,z);scene.add(m);};
  setTimeout(()=>scene.traverse(o=>{if(o.isMesh&&o.material&&o.material.isMeshStandardMaterial){const m=o.material;if(m.emissiveIntensity>0.9)m.emissiveIntensity=0.9;if(m.metalness>0&&m.metalness<0.9&&m.roughness>0.7)m.metalness=0;}}),1500);}catch(e){console.warn("real7",e)}
  // PERF_BENCH benchmark automatico (so roda com ?bench=1 na URL)
  if (/[?&]bench=1/.test(location.search)) setTimeout(async () => {
    const S = window.__scene, R = window.__conwayRenderer;
    const box = document.createElement("pre");
    box.style.cssText = "position:fixed;left:8px;top:8px;z-index:99999;background:rgba(0,0,0,.88);color:#7dd3fc;font:12px monospace;padding:10px;border-radius:8px;max-width:92vw;white-space:pre-wrap";
    document.body.appendChild(box);
    const say = (t) => { box.textContent = t; };
    if (!S || !R) { say("BENCH: faltam window.__scene / window.__conwayRenderer"); return; }
    const orig = R.render, auto = R.info.autoReset, pr0 = R.getPixelRatio();
    let dc = 0, dt = 0, nr = 0;
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const find = (fn) => { const a = []; S.traverse((o) => { if (fn(o)) a.push(o); }); return a; };
    const hide = (objs) => { const p = objs.map((o) => o.visible); objs.forEach((o) => { o.visible = false; }); return () => objs.forEach((o, i) => { o.visible = p[i]; }); };
    const sample = (ms) => new Promise((res) => {
      dc = 0; dt = 0; nr = 0; let f = 0; const t0 = performance.now();
      const loop = () => { f++; if (performance.now() - t0 < ms) requestAnimationFrame(loop); else { const s = (performance.now() - t0) / 1000; res({ fps: +(f / s).toFixed(1), calls: Math.round(dc / f), tri: Math.round(dt / f), rpf: +(nr / f).toFixed(2) }); } };
      requestAnimationFrame(loop);
    });
    const carros = find((o) => o.name && o.name.startsWith("Supercar_"));
    const urban = S.children.filter((o) => o.name === "UrbanLife");
    const preds = S.children.filter((o) => o.isGroup && !o.name && o.children.some((c) => c.isLOD));
    const phase = S.children.filter((o) => o.name === "PhaseDDistricts");
    const refl = find((o) => o.isReflector || /reflect|mirror/i.test(o.name || ""));
    const luzes = find((o) => o.isPointLight && o.visible);
    const variantes = [
      ["base", () => () => {}],
      ["sem point lights (" + luzes.length + ")", () => hide(luzes)],
      ["base2", () => () => {}],
      ["direct render", () => { const p = window.__conwayDirectRender; window.__conwayDirectRender = true; return () => { window.__conwayDirectRender = p; }; }],
      ["sem specialists", () => hide((window.__specialists || []).map((a) => a.group))],
      ["sem mist", () => hide([mistPoints])],

      ["pixelRatio 0.65", () => { R.setPixelRatio(0.65); return () => R.setPixelRatio(pr0); }]
    ];
    let gpu = "n/d";
    try { const gl = R.getContext(), ext = gl.getExtension("WEBGL_debug_renderer_info"); if (ext) gpu = gl.getParameter(ext.UNMASKED_RENDERER_WEBGL); } catch (e) {}
    const head = "GPU: " + gpu + "\ncanvas " + R.domElement.width + "x" + R.domElement.height + " | pixelRatio " + pr0 + " | dpr " + devicePixelRatio + " | sombras " + R.shadowMap.enabled;
    const linhas = [];
    R.info.autoReset = false;
    R.render = function () { const a = R.info.render.calls, b = R.info.render.triangles; const r = orig.apply(this, arguments); dc += R.info.render.calls - a; dt += R.info.render.triangles - b; nr++; return r; };
    try {
      for (let i = 0; i < variantes.length; i++) {
        const [nome, aplicar] = variantes[i];
        say(head + "\nNAO MEXA na camera. Rodando " + (i + 1) + "/" + variantes.length + ": " + nome + "\n" + linhas.join("\n"));
        const undo = aplicar(); await wait(600);
        const r = await sample(3000);
        linhas.push(nome.padEnd(26) + " fps " + String(r.fps).padStart(5) + " | calls " + String(r.calls).padStart(5) + " | tri " + String(r.tri).padStart(8) + " | renders/frame " + r.rpf);
        undo(); await wait(600);
      }
    } catch (e) { linhas.push("ERRO: " + e); }
    finally { R.render = orig; R.info.autoReset = auto; R.setPixelRatio(pr0); }
    const texto = head + "\n" + linhas.join("\n");
    say(texto + "\n\n(captura esta caixa e me manda)");
    try { navigator.clipboard.writeText(texto); } catch (e) {}
    console.log("PERF_BENCH\n" + texto);
  }, 10000);
  // REAL10_FPS medir estudo camada 0
  try{const d=document.createElement("div");d.id="conwayPerf";d.style.cssText="display:"+(location.search.includes("debug")?"block":"none")+";position:fixed;top:70px;left:50%;z-index:9999; /*BUG1_FPS*/background:rgba(0,0,0,.75);color:#7dd3fc;font:12px monospace;padding:6px 8px;border-radius:8px";document.body.appendChild(d);let n=0,last=performance.now(),lowFpsStreak=0;const tick=()=>{n++;const now=performance.now();if(now-last>=1000){const i=window.__conwayRenderer?window.__conwayRenderer.info.render:{calls:0,triangles:0};const fps=Math.round(n*1000/(now-last));d.textContent="FPS "+fps+" calls "+Math.round(i.calls/n)+" tri "+Math.round(i.triangles/n);window.__conwayRenderer.info.reset();try{const r=window.__conwayRenderer,pr=r.getPixelRatio();if(fps<28&&!location.search.includes('bench')){lowFpsStreak++;if(pr>0.86){const nextPr=Math.max(0.85,+(pr-0.15).toFixed(2));if(Math.abs(nextPr-pr)>0.01){r.setPixelRatio(nextPr);resize();console.log("CEL16_DYNRES",nextPr);}}else if(!window.__conwayDirectRender&&lowFpsStreak>=2){window.__conwayDirectRender=true;console.log("CEL16_DIRECT_RENDER",fps);}}else{lowFpsStreak=0;if(fps>58&&pr<1.24&&!location.search.includes('bench')){window.__cel17up=(window.__cel17up||0)+1;if(window.__cel17up>=5){window.__cel17up=0;const nextPr=Math.min(1.25,+(pr+0.1).toFixed(2));if(Math.abs(nextPr-pr)>0.01){r.setPixelRatio(nextPr);resize();console.log("CEL17_HYST",nextPr);}}}else{window.__cel17up=0;}}}catch(e){}n=0;last=now;}requestAnimationFrame(tick);};tick();}catch(e){}
  // Keep PBR materials intact (do not downgrade wet asphalt/metallic materials to Lambert)
  // Frustum culling + LOD + FogExp2 handle distance visibility without per-second scene traversals
  const plazaLight = new THREE.PointLight(0x14f195, 0.18, 14);
  plazaLight.position.set(0, 5.4, 0);
  //scene.add(plazaLight);
  const shopFrontLight = new THREE.PointLight(0x14f195, 0.20, 12);
  shopFrontLight.position.set(8.6, 3.8, 12.0);
  //scene.add(shopFrontLight);
  // Warm amber sodium streetlamps contrasting against cool midnight blue/purple sky (GTA night signature)
  const warmLamp1 = new THREE.PointLight(0xffb454, 0.55, 18);
  warmLamp1.position.set(-5.2, 5.0, 14.0);
  scene.add(warmLamp1);
  const warmLamp2 = new THREE.PointLight(0xffb454, 0.55, 18);
  warmLamp2.position.set(5.2, 5.0, -14.0);
  scene.add(warmLamp2);
  const neonSpill1 = new THREE.PointLight(0xa855f7, 0.65, 22); neonSpill1.position.set(-12, 3.5, 12); scene.add(neonSpill1);
  const neonSpill2 = new THREE.PointLight(0x38bdf8, 0.65, 22); neonSpill2.position.set(12, 3.5, -12); scene.add(neonSpill2);
  const fillPurple = new THREE.HemisphereLight(0x4c1d95, 0x0b1020, 0.12); scene.add(fillPurple); try { const mk=(txt,col,x,z,ry)=>{ const cv=document.createElement("canvas"); cv.width=1024; cv.height=256; const g=cv.getContext("2d"); const draw=(a)=>{ g.fillStyle="#000208"; g.fillRect(0,0,1024,256); g.strokeStyle=col; g.globalAlpha=a; g.lineWidth=4; g.shadowColor=col; g.shadowBlur=8*a; g.strokeRect(14,14,996,228); g.globalAlpha=1; g.fillStyle="#ffffff"; g.font="600 58px system-ui"; g.textAlign="center"; g.fillText(txt,512,128); g.font="600 30px system-ui"; g.fillStyle=col; g.fillText("CONWAY-01 DISTRICT",512,190); }; draw(1); const tex=new THREE.CanvasTexture(cv); const m=new THREE.Mesh(new THREE.PlaneGeometry(4.8,1.2),new THREE.MeshBasicMaterial({map:tex,side:THREE.DoubleSide})); m.position.set(x,5.6,z); m.rotation.y=ry; scene.add(m); }; mk("PASSPORT SECURITY","#a855f7",-18,-12.4,0); mk("MONERO MINING","#ff6b00",18,12.4,Math.PI); mk("PLOTS MERCHANTS","#14f195",-18,12.4,Math.PI); mk("SOLANA","#9945ff",-12.4,-18,Math.PI/2); } catch(e){console.warn("district signs",e);}  try { [[0,3.5,18,0xff9f1c],[0,3.5,-18,0xff2e88]].forEach(([x,y,z,col])=>{ const l=new THREE.PointLight(col,0.45,16); l.position.set(x,y,z); }); } catch(e){console.warn("warm lights",e);}  try { const cv=document.createElement("canvas"); cv.width=1024; cv.height=256; const g=cv.getContext("2d"); const draw=(a)=>{ g.fillStyle="#000208"; g.fillRect(0,0,1024,256); g.strokeStyle=`rgba(56,189,248,${a})`; g.lineWidth=4; g.shadowColor="#38bdf8"; g.shadowBlur=8*a; g.strokeRect(14,14,996,228); g.fillStyle="#e0f2fe"; g.font="600 84px system-ui"; g.textAlign="center"; g.fillText("X402 COMMERCE",512,128); g.font="600 32px system-ui"; g.fillStyle="#7dd3fc"; g.fillText("CONWAY-01 DISTRICT",512,190); }; draw(1); const tex=new THREE.CanvasTexture(cv); const sign=new THREE.Mesh(new THREE.PlaneGeometry(4.8,1.2), new THREE.MeshBasicMaterial({map:tex,transparent:true,side:THREE.DoubleSide})); sign.position.set(18,5.6,-12.4); scene.add(sign); } catch(e){console.warn("neon sign",e);}  try { [].forEach(([t,x,z,col])=>{ const cv=document.createElement("canvas"); cv.width=640; cv.height=80; const g=cv.getContext("2d"); g.fillStyle="#050814"; g.fillRect(0,0,640,80); g.strokeStyle=col; g.lineWidth=5; g.strokeRect(4,4,632,72); g.fillStyle="#eafff5"; g.font="700 38px system-ui"; g.textAlign="center"; g.textBaseline="middle"; g.fillText(t,320,42); const m=new THREE.Mesh(new THREE.PlaneGeometry(7,0.9), new THREE.MeshBasicMaterial({map:new THREE.CanvasTexture(cv)})); m.position.set(x,3.4,z); m.rotation.y=z<0?0:Math.PI; scene.add(m); }); } catch(e){console.warn("districts",e);} try { [["NORTH AVENUE",-9,-22,0],["SOUTH AVENUE",9,22,Math.PI],["EAST AVENUE",22,-9,-Math.PI/2],["WEST AVENUE",-22,9,Math.PI/2]].forEach(([t,x,z,r])=>{ const cv=document.createElement("canvas"); cv.width=512; cv.height=96; const g=cv.getContext("2d"); g.fillStyle="#050a14"; g.fillRect(0,0,512,96); g.strokeStyle="#14f195"; g.lineWidth=3; g.strokeRect(4,4,504,88); g.fillStyle="#eafff5"; g.font="600 40px system-ui"; g.textAlign="center"; g.textBaseline="middle"; g.fillText(t,256,50); const m=new THREE.Mesh(new THREE.PlaneGeometry(2.8,0.52), new THREE.MeshBasicMaterial({map:new THREE.CanvasTexture(cv), side:THREE.DoubleSide})); m.position.set(x,3.2,z); m.rotation.y=r; scene.add(m); const p=new THREE.Mesh(new THREE.CylinderGeometry(0.06,0.06,3.2), new THREE.MeshStandardMaterial({color:0x222222})); p.position.set(x,1.6,z); scene.add(p); }); } catch(e){console.warn("street signs",e);} try { createCityBillboards(scene, [], [], []); createCityLiveJumbotron(scene, [], [], []); window.__specialists=[];for(let i=0;i<0;i++){const a=buildCitizenBotAvatar({form:"ghost",scale:1.62,color:[0x22d3ee,0xa855f7,0xec4899,0x22c55e,0xf97316,0xeab308,0xef4444,0x3b82f6][i%8]});const g=i/30*Math.PI*2;a.group.position.set(Math.cos(g)*(12+i%10),0,Math.sin(g)*(12+i%10));scene.add(a.group);window.__specialists.push(a);} window.__cityUI = createUIInspector({ getCityStateObj: () => window.__cityState || {}, setCityStateObj: (n) => { window.__cityState = n; }, onPlotsUpdate: (p, r) => { if (window.__cityPlots) window.__cityPlots.rebuildIfChanged(p, r); }, getCamTarget: () => camera, getPlotWorldPos: () => null }); window.conwayPhase1Hub = initPhase1Hub({ scene, clickables: [], camera, camTarget: camera }); window.__citySkyline = null; window.__cityPlots = createPlotsController({ scene, renderer, labelsLayer: null, animatedRings: [], neonBoards: [] }); window.__cityWeather = createWeatherSystem(scene, renderer, { hemiLight, dirLight: moonLight }); window.__cityWeather.setCityAtmosphere("night", true); window.__cityWallet = createReadOnlyWalletController({ onStateChange: (s) => { const b = document.getElementById("hud-wallet-btn"); if (b) b.textContent = s.connected ? "👛 " + s.shortAddress : "👛 Connect"; } }); window._conwayWS = createCityWebSocketClient({ onEvent: (e) => { if (e.type === "presence" || e.type === "init") { const el = document.getElementById("hud-spectator-count"); if (el) el.textContent = e.spectators || 1; } } }); } catch (e) { console.warn("billboards", e); }

  // ── 5. ambientCG CC0 PBR Wet Asphalt with Rain Puddles + Concrete Plaza + Zebra Crosswalks ──
  const texLoader = new THREE.TextureLoader();
  function loadPBR(base, repeatX, repeatY, aniso = 4) {
    const map = texLoader.load(`/static/city/assets/pbr/${base}_color.webp`);
    const normalMap = texLoader.load(`/static/city/assets/pbr/${base}_normal.webp`);
    const roughnessMap = texLoader.load(`/static/city/assets/pbr/${base}_roughness.webp`);
    map.colorSpace = THREE.SRGBColorSpace;
    for (const t of [map, normalMap, roughnessMap]) {
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.repeat.set(repeatX, repeatY);
      t.anisotropy = aniso;
    }
    return { map, normalMap, roughnessMap };
  }

  const asphaltPBR = loadPBR("asphalt012", 44, 44, isMobile ? 4 : 16);
  const concretePBR = loadPBR("concrete034", 12, 12, 4);
  const metalPBR = loadPBR("metal032", 4, 4, 4);
  const sidewalkPBR = loadPBR("concrete034", 7, 42, 8);
  const avenuePBR = loadPBR("asphalt012", 5, 42, 8);

  const roadGround = new THREE.Mesh(
    new THREE.PlaneGeometry(140, 140),
    createWetAsphaltMaterial(asphaltPBR)
  );
  roadGround.rotation.x = -Math.PI / 2;
  roadGround.receiveShadow = true;
  roadGround.name = "WalkableRoad";
  scene.add(roadGround);

  // Realistic road lane markings & zebra crosswalks around Genesis Plaza
  const paintWhite = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.6, metalness: 0.1 });
  const paintAmber = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.55, emissive: 0x78350f, emissiveIntensity: 0.2 });
  for (const r of []) {
    for (let s = -36; s <= 36; s += 6) {
      if (r === 0) continue;
      const dashH = new THREE.Mesh(new THREE.PlaneGeometry(3.0, 0.16), paintAmber);
      dashH.rotation.x = -Math.PI / 2;
      dashH.position.set(s, 0.014, r);
      scene.add(dashH);

      const dashV = new THREE.Mesh(new THREE.PlaneGeometry(0.16, 3.0), paintAmber);
      dashV.rotation.x = -Math.PI / 2;
      dashV.position.set(r, 0.014, s);
      scene.add(dashV);
    }
  }
  try { const swMat=new THREE.MeshStandardMaterial({map:sidewalkPBR.map,normalMap:sidewalkPBR.normalMap,roughnessMap:sidewalkPBR.roughnessMap,color:0x1c2533,roughness:0.88,metalness:0.0,envMapIntensity:0.15}); /*CHAO4*/ const rdMat=new THREE.MeshStandardMaterial({map:avenuePBR.map,normalMap:avenuePBR.normalMap,roughnessMap:avenuePBR.roughnessMap,color:0x141a24,roughness:0.62,metalness:0.0,envMapIntensity:0.15}); const curbMat=new THREE.MeshStandardMaterial({color:0x334155,emissive:0x22d3ee,emissiveIntensity:0.08,roughness:0.35}); const band=(x,z,w,d,mat,y)=>{const m=new THREE.Mesh(new THREE.PlaneGeometry(w,d),mat);m.rotation.x=-Math.PI/2;m.position.set(x,y,z);m.receiveShadow=true;scene.add(m);}; for(const s of [1,-1]){ band(0,s*28,10,28,rdMat,0.010); band(s*28,0,28,10,rdMat,0.010); for(const c of [-37.5,-14,14,37.5]){const len=Math.abs(c)>30?9:18;band(-9.2,c,8.4,len,swMat,0.012);band(9.2,c,8.4,len,swMat,0.012);band(c,-9.2,len,8.4,swMat,0.012);band(c,9.2,len,8.4,swMat,0.012);} band(-5.05,s*28,0.12,28,curbMat,0.014); band(5.05,s*28,0.12,28,curbMat,0.014); band(s*28,-5.05,28,0.12,curbMat,0.014); band(s*28,5.05,28,0.12,curbMat,0.014); band(s*28,0,10,84,rdMat,0.009); band(0,s*28,84,10,rdMat,0.009); } } catch(e){console.warn("bands",e);} // 4 Zebra Crosswalks entering 14m Genesis Plaza
  for (const [cx, cz, horiz] of [[0, 15.2, true], [0, -15.2, true], [15.2, 0, false], [-15.2, 0, false]]) {
    for (let k = -2.4; k <= 2.4; k += 0.8) {
      const stripe = new THREE.Mesh(
        new THREE.PlaneGeometry(horiz ? 0.42 : 2.2, horiz ? 2.2 : 0.42),
        paintWhite
      );
      stripe.rotation.x = -Math.PI / 2;
      stripe.position.set(horiz ? cx + k : cx, 0.016, horiz ? cz : cz + k);
      scene.add(stripe);
    }
  }

  // Central 14m Genesis / Notary Plaza Concrete Deck + Live Planar Mirror Reflections (Desktop)
  const plazaDeck = new THREE.Mesh(
    new THREE.CylinderGeometry(14.0, 14.4, 0.18, 56),
    new THREE.MeshStandardMaterial({ normalMap:sidewalkPBR.normalMap,roughnessMap:sidewalkPBR.roughnessMap,color:0x131b28,roughness:0.86,metalness:0.0,envMapIntensity:0.12 /*LUZ1*/ })
  );
  plazaDeck.position.y = -0.07;
  plazaDeck.receiveShadow = true;
  scene.add(plazaDeck);

  let plazaReflector = null;
  if (!isMobile) {
    plazaReflector = new Reflector(new THREE.CircleGeometry(13.8, 48), {
      clipBias: 0.003,
      textureWidth: 384,
      textureHeight: 384,
      color: 0x0b1220,
    });
    plazaReflector.rotation.x = -Math.PI / 2;
    plazaReflector.position.y = 0.012;
    /* plaza reflector removed */
  }

  // Notary Vault Citadel Core (Emerald LP Ring + Cyan Ops Ring)
  const lpRing = new THREE.Mesh(
    new THREE.RingGeometry(3.0, 3.35, 48),
    new THREE.MeshBasicMaterial({ color: 0x14f195, side: THREE.DoubleSide })
  );
  lpRing.rotation.x = -Math.PI / 2;
  lpRing.position.y = 0.03;
  scene.add(lpRing);

  const opsRing = new THREE.Mesh(
    new THREE.RingGeometry(3.55, 3.72, 48),
    new THREE.MeshBasicMaterial({ color: 0x38bdf8, side: THREE.DoubleSide })
  );
  opsRing.rotation.x = -Math.PI / 2;
  opsRing.position.y = 0.03;
  scene.add(opsRing);

  const vaultBase = new THREE.Mesh(
    new THREE.CylinderGeometry(2.1, 2.5, 1.35, 8),
    new THREE.MeshStandardMaterial({ color: 0x111827, metalness: 0.85, roughness: 0.22 })
  );
  vaultBase.position.y = 0.68;
  vaultBase.castShadow = true;
  vaultBase.receiveShadow = true;
  scene.add(vaultBase);

  const vaultCore = new THREE.Mesh(
    new THREE.OctahedronGeometry(1.2, 0),
    new THREE.MeshStandardMaterial({
      color: 0x14f195,
      emissive: 0x14f195,
      emissiveIntensity: 1.4,
      metalness: 0.25,
      roughness: 0.15,
    })
  );
  vaultCore.position.y = 2.95;
  vaultCore.castShadow = true;
  vaultCore.visible = false; vaultCore.scale.setScalar(0.001); /*PRACA1 losango fora*/
  scene.add(vaultCore);

  // ── Visible Money Engineering on Genesis Plaza (30% LP Emerald Conduit -> Pending LP Tank; 70% Ops Cyan Conduit) ──
  const lpConduit = new THREE.Mesh(
    new THREE.BoxGeometry(5.8, 0.06, 0.22),
    new THREE.MeshBasicMaterial({ color: 0x14f195 })
  );
  lpConduit.position.set(-5.6, 0.04, 0);
  scene.add(lpConduit);

  const opsConduit = new THREE.Mesh(
    new THREE.BoxGeometry(0.22, 0.06, 6.2),
    new THREE.MeshBasicMaterial({ color: 0x38bdf8 })
  );
  opsConduit.position.set(0, 0.04, -5.8);
  scene.add(opsConduit);

  // Physical 30% Pending LP Glass Tank on West side of Plaza (-8.5, 0, 0)
  const lpTankGroup = new THREE.Group();
  lpTankGroup.position.set(-11.5, 0.04, 0); lpTankGroup.scale.setScalar(0.72);
  const tankPedestal = new THREE.Mesh(
    new THREE.CylinderGeometry(1.05, 1.2, 0.35, 16),
    new THREE.MeshStandardMaterial({ color: 0x111827, metalness: 0.85, roughness: 0.25 })
  );
  tankPedestal.position.y = 0.18;
  lpTankGroup.add(tankPedestal);
  const tankShell = new THREE.Mesh(
    new THREE.CylinderGeometry(0.88, 0.88, 2.5, 20, 1, true),
    new THREE.MeshPhysicalMaterial({ color: 0x14f195, transparent: true, opacity: 0.22, roughness: 0.1, metalness: 0.1 })
  );
  tankShell.position.y = 1.6;
  lpTankGroup.add(tankShell);
  const tankLiquid = new THREE.Mesh(
    new THREE.CylinderGeometry(0.76, 0.76, 1.4, 20),
    new THREE.MeshStandardMaterial({ color: 0x14f195, emissive: 0x14f195, emissiveIntensity: 1.7, roughness: 0.2 })
  );
  tankLiquid.position.y = 1.05;
  lpTankGroup.add(tankLiquid);
  const tankCap = new THREE.Mesh(
    new THREE.CylinderGeometry(0.96, 0.96, 0.16, 16),
    new THREE.MeshStandardMaterial({ color: 0x111827, metalness: 0.88, roughness: 0.22 })
  );
  tankCap.position.y = 2.92;
  lpTankGroup.add(tankCap);
  const tankSignTex = createStorefrontSignTexture("30% LP RESERVE", "PENDING USDC · SOLSCAN");
  const tankSign = new THREE.Mesh(
    new THREE.PlaneGeometry(2.6, 0.65),
    new THREE.MeshBasicMaterial({ map: tankSignTex, side: THREE.DoubleSide })
  );
  tankSign.visible=false; tankSign.position.set(0, 3.45, 0);
  tankSign.rotation.y = Math.PI / 4;
  lpTankGroup.add(tankSign);
  scene.add(lpTankGroup);

  // Traveling real-split energy packets along 30% LP and 70% Ops conduits (active only when real claims > 0)
  const lpPulseOrb = new THREE.Mesh(
    new THREE.SphereGeometry(0.16, 10, 10),
    new THREE.MeshBasicMaterial({ color: 0x14f195 })
  );
  lpPulseOrb.position.set(-2.8, 0.18, 0);
  scene.add(lpPulseOrb);
  const opsPulseOrb = new THREE.Mesh(
    new THREE.SphereGeometry(0.16, 10, 10),
    new THREE.MeshBasicMaterial({ color: 0x38bdf8 })
  );
  opsPulseOrb.position.set(0, 0.18, -2.8);
  scene.add(opsPulseOrb);

  // ── 6. Real Urban Architecture: Kenney CC0 GLBs + Interior Mapping Parallax Shader ──
  const interiorMats = {
    0xa855f7: conwayFachada("#4a3b55", "#a855f7"),
    0x38bdf8: conwayFachada("#2f4560", "#38bdf8"),
    0x14f195: conwayFachada("#2e4a47", "#14f195"), 0xf59e0b: conwayFachada("#55452e", "#f59e0b"), 0xec4899: conwayFachada("#55304a", "#ec4899"), 0x22d3ee: conwayFachada("#2e4a55", "#22d3ee"), 0x84cc16: conwayFachada("#3d552e", "#84cc16"),
  };
  const bordaMat = new THREE.MeshStandardMaterial({ color: 0x1a2133, roughness: 0.6 });
  const lojaMats = { 0xa855f7: conwayLoja("#a855f7"), 0x38bdf8: conwayLoja("#38bdf8"), 0x14f195: conwayLoja("#14f195") };

  const gltfLoader = new GLTFLoader();
  const dracoLoader = new DRACOLoader();
  dracoLoader.setDecoderPath("https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/libs/draco/");
  gltfLoader.setDRACOLoader(dracoLoader);
  gltfLoader.setMeshoptDecoder(MeshoptDecoder);

  // Load real binary city_navmesh.glb into three-pathfinding (upgrades procedural NavMesh seamlessly)
  gltfLoader.load("/static/city/assets/glb/city_navmesh.glb", (gltf) => {
    gltf.scene.traverse((c) => {
      if (c.isMesh && c.geometry) {
        try {
          pathfinding.setZoneData(ZONE, Pathfinding.createZone(c.geometry));
        } catch (_e) {}
      }
    });
  });

  const buildingGroup = new THREE.Group();
  scene.add(buildingGroup);

  // BLD1_MERGE merge estatico por predio: pecas filhas do midMesh fundidas por material (mesmo visual, menos draw calls)
  const __bld1 = { predios: 0, antes: 0, depois: 0 };
  function bld1MergeBuilding(midMesh) {
    try {
      const groups = new Map();
      for (const c of [...midMesh.children]) {
        if (!c.isMesh || c.children.length || !c.geometry || Array.isArray(c.material) || !c.material) continue;
        if (c.material === midMesh.material) continue;              // fachada (interior mapping) fica no espaco de objeto original
        if (c.material.transparent || c.material.isShaderMaterial) continue;
        if (Object.keys(c.userData || {}).length) continue;          // preserva clique/userData
        if (!c.visible) continue;
        __bld1.antes++;
        c.updateMatrix();
        const key = c.material.uuid + "|" + (c.castShadow ? 1 : 0) + (c.receiveShadow ? 1 : 0);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(c);
      }
      for (const members of groups.values()) {
        if (members.length < 2) { __bld1.depois += members.length; continue; }
        const geos = members.map((mm0) => { const g = mm0.geometry.clone(); g.applyMatrix4(mm0.matrix); return g; });
        const merged = bld1Merge(geos, false);
        geos.forEach((g) => g.dispose());
        if (!merged) { __bld1.depois += members.length; continue; }   // atributos diferentes: nao mexe
        const ref = members[0];
        const mm = new THREE.Mesh(merged, ref.material);
        mm.castShadow = ref.castShadow; mm.receiveShadow = ref.receiveShadow; mm.name = "BLD1_merged";
        midMesh.add(mm);
        members.forEach((x) => { midMesh.remove(x); x.geometry.dispose(); });
        __bld1.depois++;
      }
      __bld1.predios++;
    } catch (e) { console.warn("BLD1 merge", e); }
  }
  const lodNodes = new Map();
  for (const b of BUILDING_BLOCKS) {
    // Elevated +0.18m concrete sidewalk with curb
    const sidewalk = new THREE.Mesh(
      new THREE.BoxGeometry(b.w + 2.2, 0.18, b.d + 2.2),
      new THREE.MeshStandardMaterial({ map: sidewalkPBR.map, normalMap: sidewalkPBR.normalMap, roughnessMap: sidewalkPBR.roughnessMap, color: 0x2a3444, roughness: 0.95, metalness: 0.0, envMapIntensity: 0.15 })
    );
    sidewalk.position.set(b.x, 0.09, b.z);
    sidewalk.receiveShadow = true;
    buildingGroup.add(sidewalk);

    // 3-Level THREE.LOD per skyline block (0-42m Kenney GLB, 42-85m InteriorMapping box, 85m+ silhouette)
    const lod = new THREE.LOD();
    lod.position.set(b.x, 0.18, b.z);
    const fachada = new THREE.MeshStandardMaterial({color:0x141c28,roughness:0.85,metalness:0.2}); /*SEM FACHADA*/
    const corpo = conwayLadrilhar(new THREE.BoxGeometry(b.w, b.h, b.d), b.w, b.h, b.d, 15, 17); /*FACHADA3 imagem inteira por face*/
    const midMesh = new THREE.Mesh(corpo, fachada);
    midMesh.position.y = b.h / 2;
    midMesh.castShadow = !isMobile;
    midMesh.receiveShadow = true;
    const peca = (w, h, d, mat, y) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
      m.position.y = y;
      midMesh.add(m);
      return m;
    };
    // cornija no topo, casa das maquinas e terreo com montras
    peca(b.w + 0.4, 0.35, b.d + 0.4, bordaMat, b.h / 2);
    peca(b.w * 0.4, 1.1, b.d * 0.4, bordaMat, b.h / 2 + 0.7);
    const terreo = peca(b.w + 0.12, 2.8, b.d + 0.12, lojaMats[b.accent] || lojaMats[0x38bdf8], 1.4 - b.h / 2);
    conwayLadrilhar(terreo.geometry, b.w, 2.8, b.d, 4, 0);
    peca(b.w + 0.7, 0.18, b.d + 0.7, bordaMat, 3 - b.h / 2);
    // CONWAY_ARCH_LAYERS: podium, fins, balconies, setback and crown break the box silhouette.
    const archMat = new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.42, metalness: 0.55 });
    const accentMat = new THREE.MeshStandardMaterial({ color: b.accent, emissive: b.accent, emissiveIntensity: 0.22, roughness: 0.3 });
    const addArch = (w, h, d, x, y, z, mat = archMat) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
      m.position.set(x, y, z); m.castShadow = !isMobile; m.receiveShadow = true; midMesh.add(m); return m;
    };
    for (const sx of [-1, 1]) for (const sz of [-1, 1])
      addArch(0.34, b.h - 2.6, 0.34, sx * (b.w / 2 + 0.08), 1.3, sz * (b.d / 2 + 0.08));
    const variante=(b.id.charCodeAt(4)+b.id.length)%4; for (let y = 5.4+variante*0.7; y < b.h - 2.2; y += 2.6+variante*0.45) {
      const yy = y - b.h / 2;
      addArch(b.w * 0.72, 0.16, 0.72, 0, yy, b.d / 2 + 0.36);
      addArch(b.w * 0.72, 0.16, 0.72, 0, yy, -b.d / 2 - 0.36);
      addArch(0.72, 0.16, b.d * 0.72, b.w / 2 + 0.36, yy, 0);
      addArch(0.72, 0.16, b.d * 0.72, -b.w / 2 - 0.36, yy, 0);
      addArch(b.w * 0.72, 0.05, 0.05, 0, yy + 0.48, b.d / 2 + 0.72, accentMat);
      addArch(b.w * 0.72, 0.05, 0.05, 0, yy + 0.48, -b.d / 2 - 0.72, accentMat);
    }
    addArch(b.w * (0.62+variante*0.08), 2.2, b.d * (0.62+variante*0.08), (variante-1.5)*0.55, b.h / 2 + 1.1, (1.5-variante)*0.4, fachada);
    addArch(b.w * 0.86, 0.22, b.d * 0.86, 0, b.h / 2 + 2.28, 0, accentMat);
    addArch(b.w * 0.42, 1.5, b.d * 0.42, 0, b.h / 2 + 3.05, 0, archMat);
    addArch(0.12, 1.6+variante*0.7, 0.12, (variante-1.5)*0.55, b.h / 2 + 4.6+variante*0.35, (1.5-variante)*0.4, accentMat);
    const farMesh = new THREE.Mesh(corpo, fachada);
    farMesh.position.y = b.h / 2;

    lod.addLevel(midMesh, 0);
    farMesh.visible=false;
    buildingGroup.add(lod);
    lodNodes.set(b.id, { lod, midMesh, farMesh });
    bld1MergeBuilding(midMesh);
  }

  console.log("BLD1 merge", JSON.stringify(__bld1));

  // Solana Vertical 3D Billboard on blk_nw East dark facade (-20, 0, -20) — exact 9:16 loop, no crop, emissive bezel
  try {
    const solBB = new THREE.Group();
    solBB.name = "SolanaBillboard3D";
    solBB.position.set(-15.16, 9.2, -20.0);solBB.scale.setScalar(1.18);
    solBB.rotation.y = Math.PI / 2;

    const screenW = 5.40;
    const screenH = 9.60; // exact 9:16 (540x960) — zero crop / zero stretch
    const bezelW = screenW + 0.56;
    const bezelH = screenH + 0.56;
    const bezelD = 0.24;

    const bezelMat = new THREE.MeshStandardMaterial({
      color: 0x070a10,
      roughness: 0.42,
      metalness: 0.72,
    });
    const bezel = new THREE.Mesh(new THREE.BoxGeometry(bezelW, bezelH, bezelD), bezelMat);
    bezel.position.z = -bezelD / 2;
    bezel.castShadow = false;
    bezel.receiveShadow = false;
    solBB.add(bezel);

    // Subtle hairline emissive margins (Solana purple sides + cyan/green top & bottom)
    const trimPurple = new THREE.MeshStandardMaterial({
      color: 0x9945ff,
      emissive: 0x9945ff,
      emissiveIntensity: 1.7,
      roughness: 0.25,
      metalness: 0.2,
    });
    const trimGreen = new THREE.MeshStandardMaterial({
      color: 0x14f195,
      emissive: 0x14f195,
      emissiveIntensity: 1.7,
      roughness: 0.25,
      metalness: 0.2,
    });
    const tSideGeo = new THREE.BoxGeometry(0.045, bezelH + 0.04, 0.05);
    const tTopGeo = new THREE.BoxGeometry(bezelW + 0.04, 0.045, 0.05);
    const tLeft = new THREE.Mesh(tSideGeo, trimPurple); tLeft.position.set(-bezelW / 2, 0, 0.015);
    const tRight = new THREE.Mesh(tSideGeo, trimPurple); tRight.position.set(bezelW / 2, 0, 0.015);
    const tTop = new THREE.Mesh(tTopGeo, trimGreen); tTop.position.set(0, bezelH / 2, 0.015);
    const tBot = new THREE.Mesh(tTopGeo, trimGreen); tBot.position.set(0, -bezelH / 2, 0.015);
    solBB.add(tLeft, tRight, tTop, tBot);

    const solVideo = document.createElement("video");
    solVideo.src = "/static/city/assets/solana-billboard-vertical-loop.webm?v=20261218212500";
    solVideo.loop = true;
    solVideo.muted = true;
    solVideo.defaultMuted = true;
    solVideo.playsInline = true;
    solVideo.autoplay = true;
    solVideo.crossOrigin = "anonymous";
    solVideo.preload = "auto";
    solVideo.play().catch(() => {});
    const unlockSolVideo = () => {
      if (solVideo.paused) solVideo.play().catch(() => {});
    };
    window.addEventListener("pointerdown", unlockSolVideo, { once: true });
    window.addEventListener("keydown", unlockSolVideo, { once: true });

    const solTex = new THREE.VideoTexture(solVideo);
    solTex.colorSpace = THREE.SRGBColorSpace;
    solTex.minFilter = THREE.LinearFilter;
    solTex.magFilter = THREE.LinearFilter;
    solTex.generateMipmaps = false;

    const screenMat = new THREE.MeshStandardMaterial({
      color: 0x05070d,
      map: solTex,
      emissive: 0xffffff,
      emissiveMap: solTex,
      emissiveIntensity: 1.45,
      roughness: 0.18,
      metalness: 0.05,
      toneMapped: true,
    });
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(screenW, screenH), screenMat);
    screen.name = "SolanaBillboardScreen";
    screen.position.z = 0.025;
    solBB.add(screen);

    scene.add(solBB);
    (window.__cityBillboardVideos = window.__cityBillboardVideos || []).push({ video: solVideo, pos: solBB.position, normal: new THREE.Vector3(1, 0, 0) });
  } catch (e) { console.warn("SolanaBillboard3D", e); }

try{const jkBB=new THREE.Group();jkBB.name="ConwayJacketBillboard3D";jkBB.position.set(20,9.2,-15.16);jkBB.rotation.y=0;jkBB.scale.setScalar(1.18);const bezel=new THREE.Mesh(new THREE.BoxGeometry(5.96,10.16,0.24),new THREE.MeshStandardMaterial({color:0x070a10,roughness:0.42,metalness:0.72}));bezel.position.z=-0.12;jkBB.add(bezel);const trimC=new THREE.MeshStandardMaterial({color:0x22d3ee,emissive:0x22d3ee,emissiveIntensity:1.7,roughness:0.25});const trimV=new THREE.MeshStandardMaterial({color:0xa855f7,emissive:0xa855f7,emissiveIntensity:1.7,roughness:0.25});const sideG=new THREE.BoxGeometry(0.05,10.2,0.05);const topG=new THREE.BoxGeometry(6.0,0.05,0.05);const l=new THREE.Mesh(sideG,trimC);l.position.set(-2.98,0,0.02);const r=new THREE.Mesh(sideG,trimV);r.position.set(2.98,0,0.02);const t=new THREE.Mesh(topG,trimC);t.position.set(0,5.08,0.02);const bo=new THREE.Mesh(topG,trimV);bo.position.set(0,-5.08,0.02);jkBB.add(l,r,t,bo);const jkVideo=document.createElement("video");jkVideo.src="/static/city/assets/conway-jacket-billboard.mp4?v=20261221075500";jkVideo.loop=true;jkVideo.muted=true;jkVideo.defaultMuted=true;jkVideo.playsInline=true;jkVideo.autoplay=true;jkVideo.preload="auto";jkVideo.play().catch(()=>{});window.addEventListener("pointerdown",()=>{if(jkVideo.paused)jkVideo.play().catch(()=>{});},{once:true});const jkTex=new THREE.VideoTexture(jkVideo);jkTex.colorSpace=THREE.SRGBColorSpace;jkTex.minFilter=THREE.LinearFilter;jkTex.magFilter=THREE.LinearFilter;jkTex.generateMipmaps=false;const jkScreen=new THREE.Mesh(new THREE.PlaneGeometry(5.4,9.6),new THREE.MeshStandardMaterial({color:0x05070d,map:jkTex,emissive:0xffffff,emissiveMap:jkTex,emissiveIntensity:1.45,roughness:0.18,metalness:0.05}));jkScreen.position.z=0.025;jkBB.add(jkScreen);scene.add(jkBB);}catch(e){console.warn("ConwayJacketBillboard3D",e);}
  // Monero Mining Vertical 3D Billboard on blk_se North dark facade (20, 0, 20) — exact 9:16 loop, no crop, emissive bezel
  try {
    const xmrBB = new THREE.Group();
    xmrBB.name = "MoneroMiningBillboard3D";
    xmrBB.position.set(20.0, 8.2, 15.16);xmrBB.scale.setScalar(1.18);
    xmrBB.rotation.y = Math.PI;

    const screenW = 4.68;
    const screenH = 8.32; // exact 9:16 (540x960) — zero crop / zero stretch
    const bezelW = screenW + 0.48;
    const bezelH = screenH + 0.48;
    const bezelD = 0.24;

    const bezelMat = new THREE.MeshStandardMaterial({
      color: 0x0a0705,
      roughness: 0.42,
      metalness: 0.72,
    });
    const bezel = new THREE.Mesh(new THREE.BoxGeometry(bezelW, bezelH, bezelD), bezelMat);
    bezel.position.z = -bezelD / 2;
    bezel.castShadow = false;
    bezel.receiveShadow = false;
    xmrBB.add(bezel);

    // Subtle hairline emissive margins (Monero orange sides + amber top & bottom)
    const trimOrange = new THREE.MeshStandardMaterial({
      color: 0xff6b00,
      emissive: 0xff6b00,
      emissiveIntensity: 1.7,
      roughness: 0.25,
      metalness: 0.2,
    });
    const trimAmber = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xf59e0b,
      emissiveIntensity: 1.7,
      roughness: 0.25,
      metalness: 0.2,
    });
    const tSideGeo = new THREE.BoxGeometry(0.045, bezelH + 0.04, 0.05);
    const tTopGeo = new THREE.BoxGeometry(bezelW + 0.04, 0.045, 0.05);
    const tLeft = new THREE.Mesh(tSideGeo, trimOrange); tLeft.position.set(-bezelW / 2, 0, 0.015);
    const tRight = new THREE.Mesh(tSideGeo, trimOrange); tRight.position.set(bezelW / 2, 0, 0.015);
    const tTop = new THREE.Mesh(tTopGeo, trimAmber); tTop.position.set(0, bezelH / 2, 0.015);
    const tBot = new THREE.Mesh(tTopGeo, trimAmber); tBot.position.set(0, -bezelH / 2, 0.015);
    xmrBB.add(tLeft, tRight, tTop, tBot);

    const xmrVideo = document.createElement("video");
    xmrVideo.src = "/static/city/assets/monero-mining-billboard-vertical-loop.webm?v=20261218213500";
    xmrVideo.loop = true;
    xmrVideo.muted = true;
    xmrVideo.defaultMuted = true;
    xmrVideo.playsInline = true;
    xmrVideo.autoplay = true;
    xmrVideo.crossOrigin = "anonymous";
    xmrVideo.preload = "auto";
    xmrVideo.play().catch(() => {});
    const unlockXmrVideo = () => {
      if (xmrVideo.paused) xmrVideo.play().catch(() => {});
    };
    window.addEventListener("pointerdown", unlockXmrVideo, { once: true });
    window.addEventListener("keydown", unlockXmrVideo, { once: true });

    const xmrTex = new THREE.VideoTexture(xmrVideo);
    xmrTex.colorSpace = THREE.SRGBColorSpace;
    xmrTex.minFilter = THREE.LinearFilter;
    xmrTex.magFilter = THREE.LinearFilter;
    xmrTex.generateMipmaps = false;

    const screenMat = new THREE.MeshStandardMaterial({
      color: 0x05070d,
      map: xmrTex,
      emissive: 0xffffff,
      emissiveMap: xmrTex,
      emissiveIntensity: 1.45,
      roughness: 0.18,
      metalness: 0.05,
      toneMapped: true,
    });
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(screenW, screenH), screenMat);
    screen.name = "MoneroMiningBillboardScreen";
    screen.position.z = 0.025;
    xmrBB.add(screen);

    scene.add(xmrBB);
    (window.__cityBillboardVideos = window.__cityBillboardVideos || []).push({ video: xmrVideo, pos: xmrBB.position, normal: new THREE.Vector3(0, 0, -1) });
  } catch (e) { console.warn("MoneroMiningBillboard3D", e); }

  // Passport Office (Cartorio) Vertical 3D Billboard on blk_nw South dark facade (-20, 0, -20) — exact 9:16 loop, no crop, emissive bezel
  try {
    const passBB = new THREE.Group();
    passBB.name = "PassportOfficeBillboard3D";
    passBB.position.set(-20.0, 11.45, -15.16);
    passBB.rotation.y = 0;

    const screenW = 5.40;
    const screenH = 9.60; // exact 9:16 (360x640) — zero crop / zero stretch
    const bezelW = screenW + 0.56;
    const bezelH = screenH + 0.56;
    const bezelD = 0.24;

    const bezelMat = new THREE.MeshStandardMaterial({
      color: 0x07060f,
      roughness: 0.42,
      metalness: 0.72,
    });
    const bezel = new THREE.Mesh(new THREE.BoxGeometry(bezelW, bezelH, bezelD), bezelMat);
    bezel.position.z = -bezelD / 2;
    bezel.castShadow = false;
    bezel.receiveShadow = false;
    passBB.add(bezel);

    // Subtle hairline emissive margins (Notary purple sides + cyan top & bottom)
    const trimViolet = new THREE.MeshStandardMaterial({
      color: 0xa855f7,
      emissive: 0xa855f7,
      emissiveIntensity: 1.7,
      roughness: 0.25,
      metalness: 0.2,
    });
    const trimCyan = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 1.7,
      roughness: 0.25,
      metalness: 0.2,
    });
    const tSideGeo = new THREE.BoxGeometry(0.045, bezelH + 0.04, 0.05);
    const tTopGeo = new THREE.BoxGeometry(bezelW + 0.04, 0.045, 0.05);
    const tLeft = new THREE.Mesh(tSideGeo, trimViolet); tLeft.position.set(-bezelW / 2, 0, 0.015);
    const tRight = new THREE.Mesh(tSideGeo, trimViolet); tRight.position.set(bezelW / 2, 0, 0.015);
    const tTop = new THREE.Mesh(tTopGeo, trimCyan); tTop.position.set(0, bezelH / 2, 0.015);
    const tBot = new THREE.Mesh(tTopGeo, trimCyan); tBot.position.set(0, -bezelH / 2, 0.015);
    passBB.add(tLeft, tRight, tTop, tBot);

    const passVideo = document.createElement("video");
    passVideo.src = "/static/city/assets/outdoor-passport-office.webm?v=20261218213500";
    passVideo.loop = true;
    passVideo.muted = true;
    passVideo.defaultMuted = true;
    passVideo.playsInline = true;
    passVideo.autoplay = true;
    passVideo.crossOrigin = "anonymous";
    passVideo.preload = "auto";
    passVideo.play().catch(() => {});

    const passTex = new THREE.VideoTexture(passVideo);
    passTex.colorSpace = THREE.SRGBColorSpace;
    passTex.minFilter = THREE.LinearFilter;
    passTex.magFilter = THREE.LinearFilter;
    passTex.generateMipmaps = false;

    const screenMat = new THREE.MeshStandardMaterial({
      color: 0x05070d,
      map: passTex,
      emissive: 0xffffff,
      emissiveMap: passTex,
      emissiveIntensity: 1.45,
      roughness: 0.18,
      metalness: 0.05,
      toneMapped: true,
    });
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(screenW, screenH), screenMat);
    screen.name = "PassportOfficeBillboardScreen";
    screen.position.z = 0.025;
    passBB.add(screen);

    scene.add(passBB);
    (window.__cityBillboardVideos = window.__cityBillboardVideos || []).push({ video: passVideo, pos: passBB.position, normal: new THREE.Vector3(0, 0, 1) });
  } catch (e) { console.warn("PassportOfficeBillboard3D", e); }

  // Lightweight distance + tab-visibility throttle for 3D video billboards (eliminates multi-video decode lag)
  if (!window.__cityBillboardPerfInit) {
    window.__cityBillboardPerfInit = true;
    const _toCam = new THREE.Vector3();
    const updateBillboards = () => {
      const list = window.__cityBillboardVideos;
      if (!list || !list.length) return;
      if (document.hidden) {
        for (const item of list) { if (!item.video.paused) item.video.pause(); }
        return;
      }
      for (const item of list) {
        _toCam.subVectors(camera.position, item.pos);
        const distSq = _toCam.lengthSq();
        const frontFacing = _toCam.dot(item.normal) > -2.0;
        const shouldPlay = distSq < 58 * 58 && frontFacing;
        if (shouldPlay && item.video.paused) item.video.play().catch(() => {});
        else if (!shouldPlay && !item.video.paused) item.video.pause();
      }
    };
    document.addEventListener("visibilitychange", updateBillboards);
    setInterval(updateBillboards, 1000);
  }

  // Floating "OPEN" holograms + subtle glowing floor rings right in front of every room/shop door (clickable + auto-enter)
  try {
    const enterDoors = [
      { x:  14.6, z:  20.0, col: "#14f195", kind: "shop", target: "Mint Verdict" },      // Mint Verdict Shop
      { x: -18.0, z: -12.4, col: "#a855f7", kind: "loja", target: "Passport Security" }, // Digital Notary / Cartorio
      { x: -14.4, z: -18.0, col: "#9945ff", kind: "loja", target: "Solana" },            // Solana Memecoins
      { x:  18.0, z: -12.4, col: "#38bdf8", kind: "loja", target: "x402 Commerce" },     // x402 Commerce
      { x:  18.0, z:  12.4, col: "#ff6b00", kind: "loja", target: "Monero Mining" },     // Monero Mining
      { x: -18.0, z:  12.4, col: "#14f195", kind: "loja", target: "Plots Merchants" },   // Plots Merchants
      { x:  35.6, z:  18.0, col: "#38bdf8", kind: "loja", target: "Startup Launch" },    // Startup Launch
      { x: -22, z: 14.6, col: "#ff6b00", kind: "sala", target: "mining" },            // Contribution Substation
      { x: 22, z: -14.6, col: "#fbbf24", kind: "sala", target: "bridge" },            // Lightning Bridge
      { x: -14.6, z: 22, col: "#a855f7", kind: "sala", target: "home" },              // Conway-01 Home
      { x: 14.6, z: -22, col: "#22c55e", kind: "sala", target: "ledger" },            // Live Ledger Wall
      { x: -22, z: -14.6, col: "#38bdf8", kind: "sala", target: "watchtower" },        // Watchtower
      { x: -14.6, z: 18, col: "#fbbf24", kind: "sala", target: "auction" },           // Conway Auction
      { x: 14.6, z: -18, col: "#38bdf8", kind: "sala", target: "brokerage" },         // Conway Brokerage
    ];
    const texCache = new Map();
    const ringGeo = new THREE.RingGeometry(0.68, 0.86, 24);
    ringGeo.rotateX(-Math.PI / 2);
    const getEnterTex = (hex) => {
      if (texCache.has(hex)) return texCache.get(hex);
      const cv = document.createElement("canvas");
      cv.width = 256;
      cv.height = 128;
      const g = cv.getContext("2d");
      g.clearRect(0, 0, 256, 128);
      // Soft outer halo
      g.shadowColor = hex;
      g.shadowBlur = 6;
      g.fillStyle = "rgba(4, 10, 20, 0.72)";
      g.strokeStyle = hex;
      g.lineWidth = 3;
      g.beginPath();
      g.roundRect(22, 16, 212, 68, 12);
      g.fill();
      g.stroke();
      // Crisp English label
      g.shadowBlur = 10;
      g.fillStyle = "#ffffff";
      g.font = "600 34px system-ui, Segoe UI, Arial, sans-serif";
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.fillText("OPEN", 128, 51);
      // Downward chevron arrow
      g.fillStyle = hex;
      g.beginPath();
      g.moveTo(112, 94);
      g.lineTo(144, 94);
      g.lineTo(128, 114);
      g.closePath();
      g.fill();
      const tex = new THREE.CanvasTexture(cv);
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.minFilter = THREE.LinearFilter;
      tex.magFilter = THREE.LinearFilter;
      texCache.set(hex, tex);
      return tex;
    };
    const enterGroup = new THREE.Group();
    enterGroup.name = "DoorEnterHolograms";
    const holoList = [];
    enterDoors.forEach((d, i) => {
      const spriteMat = new THREE.SpriteMaterial({
        map: getEnterTex(d.col),
        transparent: true,
        opacity: 0.92,
        depthWrite: false,
      });
      const sprite = new THREE.Sprite(spriteMat);
      sprite.position.set(d.x, 1.6, d.z);
      sprite.scale.set(0.78, 0.39, 1);
      sprite.userData.door = d;
      enterGroup.add(sprite);

      const ringMat = new THREE.MeshBasicMaterial({
        color: new THREE.Color(d.col),
        transparent: true,
        opacity: 0.62,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const ring = new THREE.Mesh(ringGeo, ringMat);
      ring.position.set(d.x, 0.045, d.z);
      ring.userData.door = d;
      enterGroup.add(ring);

      holoList.push({ sprite, ring, baseY: 2.05, phase: i * 0.7, door: d });
    });
    scene.add(enterGroup);
    window.__cityEnterHolograms = holoList;
    window.__cityEnterClickables = holoList.flatMap((h) => [h.sprite, h.ring]);
    window.__triggerDoorEntry = (d) => {
      if (!d) return;
      if (d.kind === "shop") openShop();
      else if (d.kind === "loja") window.__enterConwayShop?.(d.target);
      else if (d.kind === "sala") entrarSalaPublica(d.target);
    };
  } catch (e) { console.warn("DoorEnterHolograms", e); }
  // Progressive Staged District Chunk Streaming (loads inner downtown first, outer skyline 2 GLBs per batch!)
  const glbCache = new Map();
  function attachBlockGLB(b) {
    return; // os GLB esticados substituiam as fachadas
    const proto = glbCache.get(b.glb);
    const entry = lodNodes.get(b.id);
    if (!proto || !entry) return;
    const clone = proto.clone(true);
    const box = new THREE.Box3().setFromObject(clone);
    const size = box.getSize(new THREE.Vector3());
    clone.scale.set(
      size.x > 0.01 ? (b.w * 0.98) / size.x : 1,
      size.y > 0.01 ? b.h / size.y : 1,
      size.z > 0.01 ? (b.d * 0.98) / size.z : 1
    );
    const mat = interiorMats[b.accent] || interiorMats[0x38bdf8];
    clone.traverse((c) => {
      if (c.isMesh) {
        c.castShadow = !isMobile;
        c.receiveShadow = true;
        c.material = mat;
      }
    });
    entry.lod.levels.length = 0;
    entry.lod.clear();
    entry.lod.addLevel(clone, 0);
    entry.lod.addLevel(entry.midMesh, isMobile ? 34 : 44);
    entry.lod.addLevel(entry.farMesh, isMobile ? 62 : 90);
  }

  const innerGlbs = [...new Set(BUILDING_BLOCKS.filter((b) => b.id.startsWith("blk_")).map((b) => b.glb))];
  const outerGlbs = [...new Set(BUILDING_BLOCKS.filter((b) => !b.id.startsWith("blk_") && !innerGlbs.includes(b.glb)).map((b) => b.glb))];

  async function loadGlbBatch(names) {
    await Promise.all(
      names.map(
        (name) =>
          new Promise((resolve) => {
            gltfLoader.load(
              `/static/city/assets/glb/${name}`,
              (gltf) => { glbCache.set(name, gltf.scene); resolve(); },
              undefined,
              () => resolve()
            );
          })
      )
    );
    for (const b of BUILDING_BLOCKS) {
      if (names.includes(b.glb) || (glbCache.has(b.glb) && lodNodes.get(b.id)?.lod.levels.length < 3)) {
        attachBlockGLB(b);
      }
    }
  }

  // Architectural blocks use procedural merged geometry + LOD; skip unused GLB downloads at boot.

  // ── 7. Real Glass Storefront: MINT VERDICT SHOP at blk_se West facade (+15.85, 0, +20.0) ──
  const storefront = new THREE.Group();
  storefront.position.set(15.85, 0.18, 20.0);
  storefront.rotation.y = -Math.PI / 2;
  storefront.visible = true; // Visible glass doorway + neon sign facing West toward Plaza/avenue!

  const metalFrame = new THREE.MeshStandardMaterial({ ...metalPBR, color: 0x111827, metalness: 0.88, roughness: 0.24 });
  // Awning / Canopy + Structural Columns
  const awning = new THREE.Mesh(new THREE.BoxGeometry(6.8, 0.28, 1.8), metalFrame);
  awning.position.set(0, 3.65, 0.75);
  awning.castShadow = true;
  storefront.add(awning);

  // Illuminated Neon Fascia Sign ("MINT VERDICT · 0.50 USDC")
  const signTex = createStorefrontSignTexture("MINT VERDICT", "0.50 USDC · SOLANA & LIGHTNING");
  const fascia = new THREE.Mesh(
    new THREE.PlaneGeometry(6.2, 1.35),
    new THREE.MeshBasicMaterial({ map: signTex })
  );
  fascia.position.set(0, 4.45, 0.28);
  storefront.add(fascia);

  // Recessed 3D Architectural Showroom Interior (well-lit navy interior, never a black clipping wall)
  const roomShell = new THREE.Mesh(
    new THREE.BoxGeometry(6.4, 3.5, 2.2),
    new THREE.MeshStandardMaterial({ color: 0x16243d, emissive: 0x091326, emissiveIntensity: 0.35, roughness: 0.65, metalness: 0.2, side: THREE.BackSide })
  );
  roomShell.position.set(0, 1.75, -1.05);
  storefront.add(roomShell);

  // Startup Launch visible glass doorway & neon sign on out_e2 West facade (36.9, 0, 18.0)
  try {
    const stDoor = new THREE.Group();
    stDoor.position.set(36.9, 0.18, 18.0);
    stDoor.rotation.y = -Math.PI / 2;
    stDoor.add(new THREE.Mesh(new THREE.BoxGeometry(3.4, 3.2, 0.18), new THREE.MeshBasicMaterial({ color: 0x38bdf8 })));
    const stGlass = new THREE.Mesh(new THREE.PlaneGeometry(2.8, 2.8), new THREE.MeshBasicMaterial({ color: 0x0c4a6e, transparent: true, opacity: 0.72 }));
    stGlass.position.set(0, 1.4, 0.12);
    stDoor.add(stGlass);
    const stSignTex = createStorefrontSignTexture("STARTUP LAUNCH", "29 USDC X402 · FOUNDER PACK");
    const stFascia = new THREE.Mesh(new THREE.PlaneGeometry(5.2, 1.15), new THREE.MeshBasicMaterial({ map: stSignTex }));
    stFascia.position.set(0, 3.85, 0.22);
    stDoor.add(stFascia);
    scene.add(stDoor);
  } catch (_e) {}

  // Interior Back Wall Live Display Screen (crisp CanvasTexture visible through clear glass)
  const screenCanvas = document.createElement("canvas");
  screenCanvas.width = 512;
  screenCanvas.height = 256;
  const sctx = screenCanvas.getContext("2d");
  sctx.fillStyle = "#07131e";
  sctx.fillRect(0, 0, 512, 256);
  sctx.strokeStyle = "#14f195";
  sctx.lineWidth = 4;
  sctx.strokeRect(10, 10, 492, 236);
  sctx.fillStyle = "#14f195";
  sctx.font = "700 28px Inter, Arial, sans-serif";
  sctx.fillText("LIVE SOLANA MINT AUDIT", 32, 66);
  sctx.fillStyle = "#e2e8f0";
  sctx.font = "600 22px Inter, Arial, sans-serif";
  sctx.fillText("0.50 USDC  ·  HTTP 402  ·  BOLT11", 32, 114);
  sctx.fillStyle = "#38bdf8";
  sctx.font = "500 18px monospace";
  sctx.fillText("> PASTE TOKEN MINT -> INSTANT VERDICT", 32, 166);
  sctx.fillStyle = "#a855f7";
  sctx.fillText("> VERIFIED ON-CHAIN · ZERO SPECULATION", 32, 204);
  const screenTex = new THREE.CanvasTexture(screenCanvas);
  screenTex.colorSpace = THREE.SRGBColorSpace;
  const interiorScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(4.4, 1.9),
    new THREE.MeshBasicMaterial({ map: screenTex })
  );
  interiorScreen.position.set(0.4, 2.05, -1.95);
  storefront.add(interiorScreen);

  // Interior Showroom Desk / Checkout Counter
  const desk = new THREE.Mesh(
    new THREE.BoxGeometry(3.4, 0.92, 0.65),
    new THREE.MeshStandardMaterial({ color: 0x162235, metalness: 0.6, roughness: 0.35 })
  );
  desk.position.set(0.5, 0.46, -0.95);
  storefront.add(desk);
  const deskTrim = new THREE.Mesh(
    new THREE.BoxGeometry(3.42, 0.05, 0.67),
    new THREE.MeshBasicMaterial({ color: 0x14f195 })
  );
  deskTrim.position.set(0.5, 0.93, -0.95);
  storefront.add(deskTrim);

  // Dark Anodized Aluminum Window Mullions + Entrance Door Frame
  for (const mx of [-3.1, -1.25, 0.85, 3.1]) {
    const mullion = new THREE.Mesh(new THREE.BoxGeometry(0.14, 3.55, 0.18), metalFrame);
    mullion.position.set(mx, 1.78, 0.08);
    storefront.add(mullion);
  }
  const transom = new THREE.Mesh(new THREE.BoxGeometry(6.35, 0.14, 0.18), metalFrame);
  transom.position.set(0, 2.75, 0.08);
  storefront.add(transom);
  const baseKick = new THREE.Mesh(new THREE.BoxGeometry(4.4, 0.42, 0.2), metalFrame);
  baseKick.position.set(0.92, 0.21, 0.08);
  storefront.add(baseKick);

  // Clear Architectural Display Glass (subtle Fresnel reflections, full visibility into showroom)
  const glassPane = new THREE.Mesh(
    new THREE.PlaneGeometry(6.05, 3.35),
    new THREE.MeshPhysicalMaterial({
      color: 0xdbeafe,
      roughness: 0.06,
      metalness: 0.18,
      transparent: true,
      opacity: 0.18,
      depthWrite: false,
    })
  );
  glassPane.position.set(0, 1.72, 0.12);
  glassPane.name = "MintVerdictWindow";
  storefront.add(glassPane);

  // Ground welcome threshold strip on sidewalk in front of entrance door (left bay)
  const welcomeMat = new THREE.Mesh(
    new THREE.PlaneGeometry(1.9, 1.25),
    new THREE.MeshBasicMaterial({ color: 0x14f195, transparent: true, opacity: 0.45 })
  );
  welcomeMat.rotation.x = -Math.PI / 2;
  welcomeMat.position.set(-2.15, 0.04, 1.05);
  storefront.add(welcomeMat);
   scene.add(storefront);

  // Kenney CC0 Curved Streetlights along main avenues
  gltfLoader.load("/static/city/assets/glb/roads_light-curved.glb", (gltf) => {
    const lampProto = gltf.scene;
    const spots = [];
    for (const d of [20, 38]) {
      spots.push([-11.6, -d, 0], [11.6, -d, Math.PI], [-11.6, d, 0], [11.6, d, Math.PI]);
      spots.push([-d, -11.6, Math.PI / 2], [d, -11.6, Math.PI / 2], [-d, 11.6, -Math.PI / 2], [d, 11.6, -Math.PI / 2]);
    }
    for (const [lx, lz, rot] of spots) {
      const lamp = lampProto.clone(true);
      lamp.scale.setScalar(2.6);
      lamp.position.set(lx, 0, lz);
      lamp.rotation.y = rot;
      lamp.traverse((c) => {
        if (c.isMesh) c.material = new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.85, roughness: 0.25 });
      });
      scene.add(lamp);
      const bulb = new THREE.Mesh(
        new THREE.SphereGeometry(0.07, 8, 8),
        new THREE.MeshBasicMaterial({ color: 0xffc87a })
      );
      bulb.position.set(lx, 4.2, lz); (window.__lampBulbs = window.__lampBulbs || []).push(bulb);
      
    }
  });

  try { montarCenario(scene); } catch (e) { console.warn("cenario", e); }
  for(const [x,z] of [[9,9],[-9,9],[9,-9],[-9,-9]]){const grama=new THREE.Mesh(new THREE.CircleGeometry(2.2,28),new THREE.MeshStandardMaterial({color:0x14532d,roughness:0.95}));grama.rotation.x=-Math.PI/2;grama.position.set(x,0.025,z);grama.receiveShadow=true;scene.add(grama);} // GRAMA_PRACA
  // Dubai street pack: CC0 palm / bench / bin along avenues
  const dubaiPack = [
    ["/static/city/assets/glb/street_palm_real.glb", [[-9,-9,1],[9,9,2],[-9,9,3]]],
    ["/static/city/assets/glb/street_bench_real.glb", [[12.5,-1,-Math.PI/2],[-10,5,Math.PI/2],[5,10,Math.PI],[-5,-10,0]]],
    ["/static/city/assets/glb/street_bin.glb", [38,-38].flatMap(d=>[[11.0,d,0],[-11.0,d,0],[d,11.0,0],[d,-11.0,0]])]
  ];
  for (const [url, spots] of dubaiPack) gltfLoader.load(url, (g) => {
    for (const [px,pz,rot] of spots) {
      const o=g.scene.clone(true); o.position.set(px,0,pz); o.rotation.y=rot;
      if (url.includes("street_bench_real")) { o.position.y=0.38; o.scale.setScalar(0.95); } if (url.includes("street_palm_real")) { o.position.y=3.79;
        o.scale.setScalar(4);
        o.traverse((c)=>{ if(c.isMesh){ c.castShadow=!isMobile; c.receiveShadow=true; if(c.material){ c.material=c.material.clone(); c.material.roughness=0.82; if(c.material.color) c.material.color.multiplyScalar(0.72); } } });
      }
      scene.add(o);
    }
  });
  // DETALHE_FACHADA
  scene.traverse(o=>{if(o.isMesh&&o.material&&o.material.isMeshStandardMaterial){o.receiveShadow=true}});  // CONWAY_REAL_PROPS
  for (const [url,x,y,z,rot,s] of [
    ["/static/city/assets/glb/bus_stop_real.glb",11.2,1.2,-38,-Math.PI/2,1.35],
    ["/static/city/assets/glb/bike_rack_real.glb",38,0.29,-11.2,0,1],
    ["/static/city/assets/glb/magnolia_real.glb",-11.6,2.27,-36,0,2.4],
  ]) gltfLoader.load(url,(g)=>{const o=g.scene;o.position.set(x,y,z);o.rotation.y=rot;o.scale.setScalar(s);o.traverse(c=>{if(c.isMesh){c.castShadow=!isMobile;c.receiveShadow=true}});scene.add(o)});  // CONWAY_FLOWERS_SIDEWALK
  for (const [url,x,y,z,rot,s] of [
    ["/static/city/assets/glb/azalea_real.glb",11.6,0.55,44,0,0.7],
    ["/static/city/assets/glb/lilac_real.glb",-11.6,0.55,38,1,0.65],
    ["/static/city/assets/glb/azalea_real.glb",11.6,0.55,-44,2,0.7],
    ["/static/city/assets/glb/lilac_real.glb",-11.6,0.55,-44,3,0.65]
  ]) gltfLoader.load(url,(g)=>{const o=g.scene;o.position.set(x,y,z);o.rotation.y=rot;o.scale.setScalar(s);scene.add(o)});  // CONWAY_VENDING_TOKYO
  gltfLoader.load("/static/city/assets/glb/vending_real.glb",(g)=>{const o=g.scene;o.position.set(12.6,0.91,38);o.rotation.y=-Math.PI/2;o.scale.setScalar(0.95);scene.add(o)});  // CONWAY_TOKYO_VERTICAL_SIGNS
  for (const [txt,x,z,c] of [["PASSPORT",13.3,20,"#22d3ee"],["x402 WORK",13.3,-20,"#a855f7"],["MINING",-13.3,20,"#f59e0b"],["SHOPS",-13.3,-20,"#22c55e"]]) {
    const cv=document.createElement("canvas");cv.width=128;cv.height=512;const ctx=cv.getContext("2d");
    ctx.fillStyle="#020617";ctx.fillRect(0,0,128,512);ctx.strokeStyle=c;ctx.lineWidth=3;ctx.strokeRect(6,6,116,500);
    ctx.fillStyle=c;ctx.font="600 34px Arial";ctx.textAlign="center";ctx.save();ctx.translate(64,256);ctx.rotate(-Math.PI/2);ctx.fillText(txt,0,14);ctx.restore();
    const tex=new THREE.CanvasTexture(cv);const sign=new THREE.Mesh(new THREE.PlaneGeometry(0.55,2.2),new THREE.MeshBasicMaterial({map:tex,side:THREE.DoubleSide}));
    sign.position.set(x,5.4,z);sign.rotation.y=x>0?-Math.PI/2:Math.PI/2;scene.add(sign);
  }  // CONWAY_DUBAI_TOWERS: podium, recessed shaft, fins, crown.
  const towerMat=new THREE.MeshStandardMaterial({color:0x0f172a,roughness:0.35,metalness:0.65});
  const finMat=new THREE.MeshBasicMaterial({color:0x22d3ee});
  for(const [x,z,h] of []){
    const tower=new THREE.Mesh(new THREE.BoxGeometry(12,h,12),towerMat);tower.position.set(x,h/2,z);scene.add(tower);
    const crown=new THREE.Mesh(new THREE.BoxGeometry(12.4,0.35,12.4),finMat);crown.position.set(x,h+0.2,z);scene.add(crown);
    for(let i=-2;i<=2;i++){const fin=new THREE.Mesh(new THREE.BoxGeometry(0.18,h*0.82,0.18),finMat);fin.position.set(x+i*2.2,h*0.48,z+(z>0?-6.1:6.1));scene.add(fin)}
  }  // CONWAY_POWER_STATION: mining building feeds poles, wires, smart traffic lights.
  const poleMat=new THREE.MeshStandardMaterial({color:0x1e293b,metalness:0.85,roughness:0.3});
  const wireMat=new THREE.LineBasicMaterial({color:0x38bdf8,transparent:true,opacity:0.75});
  const poleTops=[];
  for(const [x,z] of [[11.6,16],[11.6,42],[-11.6,16],[-11.6,42],[16,11.6],[42,11.6],[-16,-11.6],[-42,-11.6]]){
    const pole=new THREE.Mesh(new THREE.CylinderGeometry(0.09,0.12,6.2,10),poleMat);pole.position.set(x,3.1,z);scene.add(pole);
    const arm=new THREE.Mesh(new THREE.BoxGeometry(1.5,0.12,0.12),poleMat);arm.position.set(x,6.05,z);scene.add(arm);
    poleTops.push(new THREE.Vector3(x,6.1,z));
  }
  for(let i=0;i<poleTops.length-1;i++){
    const a=poleTops[i],b=poleTops[i+1],mid=a.clone().add(b).multiplyScalar(0.5);mid.y-=0.55;
    const curve=new THREE.QuadraticBezierCurve3(a,mid,b);
    scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(24)),wireMat));
  }
  window.__smartLights=[];
  for(const [x,z] of []){
    const box=new THREE.Mesh(new THREE.BoxGeometry(0.42,1.05,0.32),poleMat);box.position.set(x,3.6,z);scene.add(box);
    const lamps=[];
    for(const [dy,c] of [[0.32,0xef4444],[0,0xf59e0b],[-0.32,0x22c55e]]){
      const lamp=new THREE.Mesh(new THREE.SphereGeometry(0.13,12,12),new THREE.MeshBasicMaterial({color:c}));
      lamp.position.set(x,3.6+dy,z);scene.add(lamp);lamps.push(lamp);
    }
    window.__smartLights.push(lamps);
  }
  // SEMAFORO_F1
  for(const [x,z,rot] of [[28,20,0],[-28,-20,Math.PI],[20,28,Math.PI/2],[-20,-28,-Math.PI/2]]){
    const g=new THREE.Group();g.position.set(x,0,z);g.rotation.y=rot;scene.add(g);
    for(const sx of [-6,6]){const post=new THREE.Mesh(new THREE.CylinderGeometry(0.12,0.12,6,10),poleMat);post.position.set(sx,3,0);g.add(post)}
    const bar=new THREE.Mesh(new THREE.BoxGeometry(12.4,0.35,0.35),poleMat);bar.position.set(0,6,0);g.add(bar);const caixa=new THREE.Mesh(new THREE.BoxGeometry(3.2,0.9,0.45),new THREE.MeshStandardMaterial({color:0x050505,roughness:0.4}));caixa.position.set(0,5.45,0);g.add(caixa);
    for(const [i,c] of [[0,0xef4444],[1,0xf59e0b],[2,0x22c55e]]){const lamp=new THREE.Mesh(new THREE.SphereGeometry(0.18,16,16),new THREE.MeshBasicMaterial({color:c}));lamp.position.set(-1+i,5.45,0.25);g.add(lamp);(window.__semaforoF1??=[]).push(lamp)}
  }  // CICLO_SEMAFORO
  setInterval(()=>{const f=Math.floor(Date.now()/4000)%3;(window.__semaforoF1||[]).forEach((l,i)=>{const ativo=i%3===f;l.material.color.setHex(ativo?[0xef4444,0xf59e0b,0x22c55e][i%3]:0x1f2937)})},250);  setInterval(()=>{const phase=Math.floor(Date.now()/4000)%3;window.__smartLights.forEach((lamps,i)=>lamps.forEach((lamp,j)=>lamp.material.color.setHex(j===phase?[0xef4444,0xf59e0b,0x22c55e][j]:0x1f2937)))},500);  // CONWAY_CEP_SIGNS
  for(const [txt,x,z] of []||[["NORTH AVE\nCC-N020",11.6,20],["SOUTH AVE\nCC-S020",11.6,-20],["EAST AVE\nCC-E020",20,11.6],["WEST AVE\nCC-W020",-20,11.6]]){
    const cv=document.createElement("canvas");cv.width=512;cv.height=160;const ctx=cv.getContext("2d");
    ctx.fillStyle="#064e3b";ctx.fillRect(0,0,512,160);ctx.strokeStyle="#fff";ctx.lineWidth=6;ctx.strokeRect(5,5,502,150);
    ctx.fillStyle="#fff";ctx.textAlign="center";ctx.font="bold 52px Arial";const parts=txt.split("\n");ctx.fillText(parts[0],256,68);ctx.font="600 34px Arial";ctx.fillText(parts[1],256,126);
    const sign=new THREE.Mesh(new THREE.PlaneGeometry(2.6,0.8),new THREE.MeshBasicMaterial({map:new THREE.CanvasTexture(cv),side:THREE.DoubleSide}));
    sign.position.set(x,3.2,z);scene.add(sign);
  }  // ROBOS_INTERAGEM







  // CONWAY_PLOT_SIGNS_GRASS
  const plotCoords=[[52,18],[58,18],[64,18],[52,-18],[58,-18],[64,-18],[-52,18],[-58,18],[-64,18],[-52,-18],[-58,-18],[-64,-18]];
  plotCoords.forEach(([x,z],i)=>{
    const cv=document.createElement("canvas");cv.width=512;cv.height=256;const ctx=cv.getContext("2d");
    ctx.fillStyle="#052e16";ctx.fillRect(0,0,512,256);ctx.strokeStyle="#22c55e";ctx.lineWidth=10;ctx.strokeRect(8,8,496,240);
    ctx.fillStyle="#fff";ctx.textAlign="center";ctx.font="bold 58px Arial";ctx.fillText(`LOT ${i+1} AVAILABLE`,256,82);
    ctx.font="600 34px Arial";ctx.fillStyle="#86efac";ctx.fillText(x>0?"EAST AVENUE":"WEST AVENUE",256,145);
    ctx.font="36px Arial";ctx.fillStyle="#fff";ctx.fillText(`CC-${x>0?"E":"W"}${String(Math.abs(z)).padStart(3,"0")}`,256,205);
    const sign=new THREE.Mesh(new THREE.PlaneGeometry(2.8,1.4),new THREE.MeshBasicMaterial({map:new THREE.CanvasTexture(cv),side:THREE.DoubleSide}));
    sign.position.set(x,2.2,z>0?13.8:-13.8);sign.rotation.y=z>0?Math.PI:0;scene.add(sign);
    const post=new THREE.Mesh(new THREE.CylinderGeometry(0.06,0.06,2.2,8),new THREE.MeshStandardMaterial({color:0x1e293b}));
    post.position.set(x,1.1,z>0?13.8:-13.8);scene.add(post);    // LOTE_CERCADO
    const lote=new THREE.Mesh(new THREE.BoxGeometry(5,0.08,8),new THREE.MeshStandardMaterial({color:0x14532d,roughness:1}));
    lote.position.set(x,0.04,z);scene.add(lote);
    const cercaMat=new THREE.MeshStandardMaterial({color:0x94a3b8,metalness:0.8,roughness:0.35});
    for(const [cx,cz,w,d] of [[x,z-4,5,0.08],[x,z+4,5,0.08],[x-2.5,z,0.08,8],[x+2.5,z,0.08,8]]){
      for(const ry of [0.45,0.9]){const rail=new THREE.Mesh(new THREE.BoxGeometry(w,0.06,d),cercaMat);rail.position.set(cx,ry,cz);scene.add(rail)}
    }
        // LOTE_LUZ
    // OPTIMIZATION: removida PointLight de intensidade zero; luminaria visual preservada.
    const poste=new THREE.Mesh(new THREE.CylinderGeometry(0.07,0.07,3.2,8),cercaMat);poste.position.set(x+2.2,1.6,z>0?12:-12);scene.add(poste);
    const lampada=new THREE.Mesh(new THREE.SphereGeometry(0.16,12,12),new THREE.MeshBasicMaterial({color:0xbbf7d0}));lampada.position.set(x+2.2,3.25,z>0?12:-12);scene.add(lampada);    for(let fx=-2.5;fx<=2.5;fx+=2.5)for(const fz of [-4,4]){const fp=new THREE.Mesh(new THREE.CylinderGeometry(0.05,0.05,1,8),cercaMat);fp.position.set(x+fx,0.5,z+fz);scene.add(fp)}
  });
  const grassMat=new THREE.MeshStandardMaterial({color:0x166534,roughness:1});
  for(const [x,z,w,d] of []||[[11.6,20,2.2,5],[-11.6,20,2.2,5],[11.6,-20,2.2,5],[-11.6,-20,2.2,5],[20,11.6,5,2.2],[-20,11.6,5,2.2],[20,-11.6,5,2.2],[-20,-11.6,5,2.2]]){
    const grass=new THREE.Mesh(new THREE.BoxGeometry(w,0.08,d),grassMat);grass.position.set(x,0.04,z);scene.add(grass);
  }  // CONWAY_BROKER_AUCTION
  const makePublic=(name,sub,x,z,color)=>{
    const g=new THREE.Group();g.position.set(x,0,z);scene.add(g);
    const shell=new THREE.Mesh(new THREE.BoxGeometry(9,5.4,0.35),new THREE.MeshStandardMaterial({color:0x111827,metalness:0.65,roughness:0.35}));
    shell.position.set(0,2.7,z>0?3.2:-3.2);g.add(shell);
    for(const sx of [-4.4,4.4]){const wall=new THREE.Mesh(new THREE.BoxGeometry(0.3,5.4,6.4),shell.material);wall.position.set(sx,2.7,0);g.add(wall)}
    const roof=new THREE.Mesh(new THREE.BoxGeometry(9.2,0.3,6.8),shell.material);roof.position.set(0,5.55,0);g.add(roof);
    const cv=document.createElement("canvas");cv.width=768;cv.height=192;const ctx=cv.getContext("2d");
    ctx.fillStyle="#020617";ctx.fillRect(0,0,768,192);ctx.strokeStyle=color;ctx.lineWidth=8;ctx.strokeRect(6,6,756,180);
    ctx.fillStyle="#fff";ctx.textAlign="center";ctx.font="bold 62px Arial";ctx.fillText(name,384,82);
    ctx.font="34px Arial";ctx.fillStyle=color;ctx.fillText(sub,384,142);
    const sign=new THREE.Mesh(new THREE.PlaneGeometry(7,1.75),new THREE.MeshBasicMaterial({map:new THREE.CanvasTexture(cv),side:THREE.DoubleSide}));
    sign.position.set(0,4.6,z>0?-3.35:3.35);g.add(sign);
    const counter=new THREE.Mesh(new THREE.BoxGeometry(4.8,1.05,1),new THREE.MeshStandardMaterial({color:0x1f2937,metalness:0.6}));
    counter.position.set(0,0.55,z>0?1.4:-1.4);g.add(counter);
  };
  if(false) makePublic("CONWAY BROKERAGE","MARKET · STOCKS · CRYPTO",35,12,"#22d3ee");
  if(false) makePublic("CONWAY AUCTION","LOTS · BILLBOARDS · BIDS",-35,12,"#f59e0b");  // CONWAY_PUBLIC_FACADE
  for(const [x,z,c] of []){ // SEM FACHADAS PUBLICAS
    const glass=new THREE.Mesh(new THREE.PlaneGeometry(7.6,3.6),new THREE.MeshBasicMaterial({color:0x164e63,transparent:true,opacity:0.78,side:THREE.DoubleSide}));
    glass.position.set(x,2.2,z-3.3);scene.add(glass);
    for(let i=-3;i<=3;i++){const m=new THREE.Mesh(new THREE.BoxGeometry(0.12,3.7,0.12),new THREE.MeshStandardMaterial({color:0x0f172a}));m.position.set(x+i*1.15,2.2,z-3.25);scene.add(m)}
    const trim=new THREE.Mesh(new THREE.BoxGeometry(8.2,0.18,0.18),new THREE.MeshBasicMaterial({color:c}));trim.position.set(x,4.15,z-3.3);scene.add(trim);
    const door=new THREE.Mesh(new THREE.BoxGeometry(1.6,2.9,0.14),new THREE.MeshBasicMaterial({color:0x082f49}));door.position.set(x+1.3,1.45,z-3.28);door.rotation.y=0.7;scene.add(door);
  }  // Build Phase D 3D Districts + Urban Life (GT Supercars in Cinza/Preto/Vermelho & Street Furniture)
  buildPhaseDDistricts(scene, gltfLoader, metalPBR);
  const urbanLife = buildUrbanLife(scene, gltfLoader);
  /*CHAO6*/ setTimeout(async()=>{try{const tx=await new Promise(r=>new THREE.TextureLoader().load("/static/city/assets/plaza_ground.webp",r)); /*CHAO6B espera imagem*/tx.wrapS=tx.wrapT=THREE.RepeatWrapping;tx.colorSpace=THREE.SRGBColorSpace;tx.anisotropy=4;let n=0;scene.traverse(o=>{if(!o.isMesh||!o.geometry||Array.isArray(o.material))return;const g=o.geometry;if(!g.parameters||!g.parameters.width||g.parameters.width<18||!g.parameters.height||g.parameters.height<8 /*CHAO6C passeios tambem*/)return;const wp=new THREE.Vector3();o.getWorldPosition(wp);if(Math.abs(wp.y)>1.2)return;const m=o.material.clone();const t2=tx.clone();t2.needsUpdate=true;t2.repeat.set(g.parameters.width/6,g.parameters.height/6);m.map=t2;m.color=new THREE.Color(0xffffff);m.roughness=0.55;m.envMapIntensity=0.35;o.material=m;n++});console.log("CHAO6 chao texturizado",n);/*CHAO7 estradas asfalto*/const ta=await new Promise(r=>new THREE.TextureLoader().load("/static/city/assets/road_asphalt.webp",r));ta.wrapS=ta.wrapT=THREE.RepeatWrapping;ta.colorSpace=THREE.SRGBColorSpace;ta.anisotropy=4;let nr=0;scene.traverse(o=>{if(!o.isMesh||!o.geometry?.parameters||Array.isArray(o.material))return;const g=o.geometry.parameters;if(g.height!==10||g.width<28)return;const e=o.matrixWorld.elements;if(Math.abs(e[13])>1.2)return;const m=o.material.clone();const t3=ta.clone();t3.needsUpdate=true;t3.repeat.set(g.width/8,g.height/8);m.map=t3;m.color=new THREE.Color(0xffffff);m.roughness=0.42;m.envMapIntensity=0.4;o.material=m;nr++});console.log("CHAO7 estradas",nr);/*REALCAR1 pintura carro + robot PBR*/let nc=0,nb=0;scene.traverse(o=>{if(!o.isMesh||Array.isArray(o.material))return;const m=o.material;if(o.name==="ConwaySupercar"&&m.isMeshPhysicalMaterial){m.roughness=0.16;m.metalness=0.08;m.clearcoat=1;m.clearcoatRoughness=0.07;m.envMapIntensity=1.5;m.needsUpdate=true;nc++}if(/^Mannequin/.test(o.name||"")&&m.isMeshStandardMaterial){m.roughness=0.3;m.metalness=0.6;m.envMapIntensity=1.15;m.needsUpdate=true;nb++}});console.log("REALCAR1 carros",nc,"robot pecas",nb);/*PASSEIO1 passeio escuro*/let np=0;scene.traverse(o=>{if(!o.isMesh||Array.isArray(o.material)||!o.geometry?.parameters)return;const g=o.geometry.parameters;if(o.geometry.type==="BoxGeometry"&&g.height===0.18&&g.width>=10){o.material=o.material.clone();o.material.color=new THREE.Color(0x111927);o.material.roughness=0.85;if("envMapIntensity" in o.material)o.material.envMapIntensity=0.1;o.material.needsUpdate=true;np++}});console.log("PASSEIO1 passeios",np);/*MONTRA1 montras imagem*/const tm=await new Promise(r=>new THREE.TextureLoader().load("/static/city/assets/shopfront.webp",r));tm.colorSpace=THREE.SRGBColorSpace;tm.anisotropy=4;let nm=0;scene.traverse(o=>{if(!o.isMesh||Array.isArray(o.material)||!o.geometry?.parameters)return;const g=o.geometry.parameters;const e=o.matrixWorld.elements;if(o.geometry.type==="BoxGeometry"&&g.height===2.8&&g.width>=8&&e[13]>0.8&&e[13]<4){o.material=new THREE.MeshBasicMaterial({map:tm,color:0x777777});nm++}});console.log("MONTRA1 montras",nm)}catch(e){console.warn("CHAO6",e)}},300); /*PRE1 textura antes da camera*/
  // CEL13_MERGE static roots once at 1.2s; cars/avatar/click/animated preserved
  setTimeout(() => {
    try {
      const badName = /supercar|citizen|conway01|pulse|ring|blink|beam|proxy|lod/i;
      const matKey = (m) => [m.type, m.color?.getHexString(), m.emissive?.getHexString(), m.emissiveIntensity, m.roughness, m.metalness, m.map?.uuid || "", m.opacity, m.side, m.toneMapped, m.flatShading, m.vertexColors].join("|");
      const mergeRoot = (root, directOnly) => {
        if (!root) return;
        root.updateWorldMatrix(true, true);
        const inv = new THREE.Matrix4().copy(root.matrixWorld).invert();
        const groups = new Map(); let antes = 0, depois = 0;
        (directOnly ? root.children : (() => { const arr = []; root.traverse((x) => arr.push(x)); return arr; })()).forEach((o) => {
          if (!o.isMesh || o.isSkinnedMesh || !o.visible || !o.geometry || Array.isArray(o.material) || !o.material) return;
          if (o.material.transparent || o.material.isShaderMaterial) return;
          if (Object.keys(o.userData || {}).length) return;
          let p = o, bad = false;
          while (p && p !== root) { if (badName.test(p.name || "") || p.isLOD) { bad = true; break; } p = p.parent; }
          if (bad) return;
          antes++;
          const key = matKey(o.material) + "|" + (o.castShadow ? 1 : 0) + (o.receiveShadow ? 1 : 0) + "|" + (o.geometry.index ? 1 : 0);
          if (!groups.has(key)) groups.set(key, []);
          groups.get(key).push(o);
        });
        for (const members of groups.values()) {
          if (members.length < 2) { depois += members.length; continue; }
          const geos = members.map((m) => {
            const g = m.geometry.clone();
            for (const a of Object.keys(g.attributes)) if (!["position", "normal", "uv"].includes(a)) g.deleteAttribute(a);
            if (!g.attributes.uv) g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(g.attributes.position.count * 2), 2));
            if (!g.attributes.normal) g.computeVertexNormals();
            g.morphAttributes = {}; g.clearGroups();
            g.applyMatrix4(new THREE.Matrix4().multiplyMatrices(inv, m.matrixWorld));
            return g;
          });
          const merged = bld1Merge(geos, false);
          geos.forEach((g) => g.dispose());
          if (!merged) { depois += members.length; continue; }
          const ref = members[0];
          const mm = new THREE.Mesh(merged, ref.material);
          mm.castShadow = ref.castShadow; mm.receiveShadow = ref.receiveShadow; mm.name = "CEL13_merged";
          root.add(mm);
          members.forEach((m) => { if (m.parent) m.parent.remove(m); });
          depois++;
        }
        console.log("CEL13 merge", root.name || root.type, antes, "->", depois);
      };
      mergeRoot(scene, true); // CEL18_SCENE_MERGE direct static meshes
      for (const root of [...scene.children]) {
        if (root === buildingGroup || root.name === "CitizenBotAvatar" || root.name === "Conway01Character") continue;
        let n = 0; root.traverse((o) => { if (o.isMesh) n++; });
        if (root.name === "UrbanLife" || root.name === "PhaseDDistricts" || (n >= 4 && n <= 140)) mergeRoot(root); /*INST1*/
      }
    } catch (e) { console.warn("CEL13 merge", e); }
  }, 1200);
  setTimeout(() => { try { /*CEL23_MAT partilha materiais iguais*/
    const cache = new Map(); let antes = 0, depois = 0;
    scene.traverse((o) => {
      if (!o.isMesh || !o.material || Array.isArray(o.material) || o.isSkinnedMesh) return;
      let r = o; while (r.parent && r.parent !== scene) r = r.parent;
      if (/Citizen|Supercar|UrbanLife|Conway01/.test(r.name || "")) return;
      const m = o.material;
      const key = [m.type, m.color?.getHexString(), m.emissive?.getHexString(), m.emissiveIntensity, m.roughness, m.metalness, m.map?.uuid || "", m.emissiveMap?.uuid || "", m.normalMap?.uuid || "", m.roughnessMap?.uuid || "", m.opacity, m.transparent, m.side, m.toneMapped, m.flatShading, m.vertexColors, m.depthWrite].join("|");
      antes++;
      if (!cache.has(key)) cache.set(key, m);
      o.material = cache.get(key); depois = cache.size;
    });
    console.log("CEL23 materiais", antes, "->", depois);
  } catch (e) { console.warn("CEL23", e); } }, 1500);
  const radioDeck = { update: () => {} };
  const miniRadar = createMiniRadar(document.getElementById("cityRadarCanvas"), () => {
    const wasOpen = mapOverlay?.classList.contains("open");
    closeAllOverlays();
    if (!wasOpen) mapOverlay?.classList.add("open");
  });

  // Subtle atmospheric night mist particles (240 points — zero perf hit)
  const pCount = isMobile ? 120 : 240;
  const pPos = new Float32Array(pCount * 3);
  for (let i = 0; i < pCount; i++) {
    pPos[i * 3] = (Math.random() - 0.5) * 76;
    pPos[i * 3 + 1] = 0.5 + Math.random() * 18;
    pPos[i * 3 + 2] = (Math.random() - 0.5) * 76;
  }
  const pGeo = new THREE.BufferGeometry();
  pGeo.setAttribute("position", new THREE.BufferAttribute(pPos, 3));
  const mistPoints = new THREE.Points(
    pGeo,
    new THREE.PointsMaterial({ color: 0x93c5fd, size: 0.14, transparent: true, opacity: 0.35 })
  );
  scene.add(mistPoints);

  // ── 8. Conway-01 Character (Path 1 Faithful Official Eagle — Host / Guide) ──
  const conway = buildConwayCharacter(texLoader);
  conway.group.position.set(0, 0, 10.5);
  scene.add(conway.group);

  const patrolStops = [
    { name: "NOTARY VAULT PLAZA", pos: WAYPOINTS.plazaEast },
    { name: "MINT VERDICT AVENUE", pos: WAYPOINTS.shopFront },
    { name: "LIGHTNING BRIDGE APPROACH", pos: WAYPOINTS.bridgeCorner },
    { name: "CONWAY-01 HOME", pos: WAYPOINTS.homeFront },
    { name: "NOTARY DISTRICT", pos: WAYPOINTS.notaryCorner },
    { name: "GENESIS PLAZA SOUTH", pos: WAYPOINTS.plazaSouth },
  ];
  let stopIdx = 0;
  let activePath = [];
  let pauseTimer = 0.5;
  let currentDestinationName = "GENESIS ENTRANCE";
  let currentEscortGoalKey = "";
  const AGENT_SPEED = 2.6;

  function routeAgentTo(targetVec, label) {
    const start = conway.group.position.clone();
    start.y = 0;
    const goal = targetVec.clone();
    goal.y = 0;
    const groupID = pathfinding.getGroup(ZONE, start);
    const cs = pathfinding.getClosestNode(start, ZONE, groupID);
    const cg = pathfinding.getClosestNode(goal, ZONE, groupID);
    if (cs && cg) {
      const path = pathfinding.findPath(cs.centroid, cg.centroid, ZONE, groupID);
      if (path && path.length > 0) {
        const last = path[path.length - 1];
        if (Math.hypot(last.x - goal.x, last.z - goal.z) > 0.4) {
          path.push(goal);
        }
        activePath = path;
        currentDestinationName = label;
        pauseTimer = 0;
        return true;
      }
    }
    // Direct NavMesh fallback so tour/events never stall if a stop sits near a curb
    activePath = [goal];
    currentDestinationName = label;
    pauseTimer = 0;
    return true;
  }

  // ── 9. Playable Controls (WASD / Joystick / Gamepad API / Click Road / Enter Mint Verdict) ──
  let followC01 = false;
  let activePromptZone = null; // "shop" | "vault" | null
  let realClaimsCount = 0;
  const keys = new Set();
  const joyVec = { x: 0, y: 0 };
  const playerPos = new THREE.Vector3((Math.random() - 0.5) * 2.2, 1.05, 16.5 + (Math.random() - 0.5) * 1.0);
  let camAzimuth = -0.38;
  let camElevation = isMobile ? 0.44 : 0.38;
  let camDist = isMobile ? 10.5 : 10.5; /*CAM1*/

  const liveState = {
    facts: null,
    vaultStatus: null,
    ledger: null,
    leaderboard: null,
    lnStatus: null,
    lnLedger: null,
    merchants: null,
    presence: null,
  };

  // ── 9b. Real-Only Online Visitor Holograms / x402 Ghosts / Solid Passport Citizens (Single GLB) ──
  const SESSION_ID =
    "c01_" +
    (typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID().replace(/-/g, "").slice(0, 16)
      : Math.random().toString(36).slice(2, 18));
  let localAgentType = "visitor"; // "visitor" -> hologram | "x402_agent" -> ghost | active Passport -> solid
  let localPassportId = "";
  let localYaw = Math.PI;
  let lastPlayerX = playerPos.x;
  let lastPlayerZ = playerPos.z;
  let lastPresenceData = null;

  const localVisitor = buildCitizenBotAvatar({ form: "hologram", scale: 1.62 });
  localVisitor.group.position.set(playerPos.x, 0, playerPos.z);
  localVisitor.group.rotation.y = localYaw;
  scene.add(localVisitor.group);
  /*SIM1 simulated ghost specialists walking*/ window.__specialists=[]; for(let i=0;i<8;i++){const g=buildCitizenBotAvatar({form:"ghost",scale:1.62,color:[0x22d3ee,0xa855f7,0xec4899,0x22c55e,0xf97316,0xeab308,0xef4444,0x3b82f6][i%8]}); scene.add(g.group); const PAL=[0x22d3ee,0xa855f7,0xec4899,0x22c55e,0xf97316,0xeab308,0xef4444,0x3b82f6]; const cor=PAL[i%PAL.length]; g.group.traverse(o=>{if(o.isMesh&&o.material&&o.material.color){o.material=o.material.clone(); o.material.color.setHex(cor); if(o.material.emissive)o.material.emissive.setHex(cor);}}); /*SIM2 cores imagem*/ /*SIM5 tablet holograma realista*/
const mkTablet=(cor)=>{const cv=document.createElement("canvas");cv.width=512;cv.height=360;const g=cv.getContext("2d");
g.fillStyle="rgba(4,20,40,0.72)";g.fillRect(0,0,512,360);
g.strokeStyle=cor;g.lineWidth=6;g.shadowColor=cor;g.shadowBlur=18;g.strokeRect(10,10,492,340);
g.shadowBlur=0;g.fillStyle="#e0f2fe";g.font="800 34px system-ui";g.fillText("x402  LIVE",32,58);
g.fillStyle=cor;g.font="700 26px system-ui";g.fillText("Passport  OK",32,104);g.fillText("Reputation  87",32,146);
g.strokeStyle=cor;g.lineWidth=4;g.beginPath();
[0,1,2,3,4,5,6].forEach((k)=>{const x=40+k*68,y=300-[40,90,65,130,95,160,185][k];k?g.lineTo(x,y):g.moveTo(x,y);});
g.stroke();
for(let r=0;r<4;r++){g.fillStyle="rgba(224,242,254,0.55)";g.fillRect(330,84+r*34,140,14);}
const tx=new THREE.CanvasTexture(cv);tx.colorSpace=THREE.SRGBColorSpace;
return new THREE.Mesh(new THREE.PlaneGeometry(0.62,0.44),new THREE.MeshBasicMaterial({map:tx,transparent:true,opacity:0.92,side:THREE.DoubleSide,depthWrite:false}));};
/*SIM4 calibrated city-wide sidewalk routes (2 on central plaza + 6 strolling all 4 downtown blocks)*/
function _blockLoop(cx, cz, h) {
  return [
    [cx - h, cz - h],
    [cx + h, cz - h],
    [cx + h, cz + h],
    [cx - h, cz + h],
  ];
}
const BOT_ROUTES = [
  // Pair 1 — Central Plaza (opposite rings, meet every ~12s)
  { type: "ring", r: 5.4, ang: 0.0, dir: 1, spd: 0.85 },
  { type: "ring", r: 6.7, ang: Math.PI, dir: -1, spd: 0.80 },
  // Pair 2 — SE Block: Mint Verdict / Plots (opposite directions on outer sidewalk, meet twice per lap)
  { type: "poly", pts: _blockLoop(20, 20, 5.4), seg: 0, t: 0.1, dir: 1, spd: 1.15 },
  // Pair 4 — West Boulevard Promenade connecting SW Home & NW Notary (Green N->S, Yellow S->N)
  { type: "poly", pts: [[-25.4, -25.4], [-25.4, 25.4], [-26.7, 25.4], [-26.7, -25.4]], seg: 0, t: 0.25, dir: 1, spd: 1.18 },
  // Pair 3 — NE Block: x402 Commerce (Orange CW, Blue CCW, meet twice per lap)
  { type: "poly", pts: _blockLoop(20, -20, 5.4), seg: 0, t: 0.1, dir: 1, spd: 1.15 },
  // Pair 4 partner — West Boulevard Promenade opposite direction
  { type: "poly", pts: [[-25.4, -25.4], [-25.4, 25.4], [-26.7, 25.4], [-26.7, -25.4]], seg: 2, t: 0.25, dir: 1, spd: 1.18 },
  // Pair 2 partner — SE Block opposite direction
  { type: "poly", pts: _blockLoop(20, 20, 6.2), seg: 1, t: 0.6, dir: -1, spd: 1.10 },
  // Pair 3 partner — NE Block opposite direction
  { type: "poly", pts: _blockLoop(20, -20, 6.2), seg: 1, t: 0.6, dir: -1, spd: 1.10 },
];
const _br = BOT_ROUTES[i];
g._routeCfg = _br;
if (_br.type === "ring") {
  g._laneR = _br.r;
  g._laneAng = _br.ang;
  g._laneDir = _br.dir;
  g._laneSpd = _br.spd;
  g.group.position.set(Math.cos(_br.ang) * _br.r, 0, Math.sin(_br.ang) * _br.r);
  g.group.rotation.y = Math.atan2(-Math.sin(_br.ang) * _br.dir, Math.cos(_br.ang) * _br.dir);
} else {
  g._polySeg = _br.seg;
  g._polyT = _br.t;
  const p0 = _br.pts[_br.seg];
  const p1 = _br.pts[(_br.seg + 1) % _br.pts.length];
  g.group.position.set(p0[0] + (p1[0] - p0[0]) * _br.t, 0, p0[1] + (p1[1] - p0[1]) * _br.t);
  g.group.rotation.y = Math.atan2((p1[0] - p0[0]) * _br.dir, (p1[1] - p0[1]) * _br.dir);
}
if (i === 1 || i === 4) {
  const tab = mkTablet(i === 1 ? "#22d3ee" : "#a855f7");
  tab.position.set(0, 1.22, 0.48); tab.rotation.x = -0.35; tab.scale.setScalar(0.72); tab.visible = false;
  g.group.add(tab); g._tablet = tab;
}
/*SIM8 atividades praca: bola xadrez pipa fone danca sentar*/
g._props={};
{const bola=new THREE.Mesh(new THREE.SphereGeometry(0.22,16,12),new THREE.MeshStandardMaterial({color:0xffffff,roughness:0.4}));
 bola.position.set(0.45,0.25,0.45);g.group.add(bola);g._props.bola=bola;
 const cv=document.createElement("canvas");cv.width=cv.height=256;const gg=cv.getContext("2d");
 for(let x=0;x<8;x++)for(let y=0;y<8;y++){gg.fillStyle=(x+y)%2?"#111827":"#f8fafc";gg.fillRect(x*32,y*32,32,32);}
 const tx=new THREE.CanvasTexture(cv);
 const tab=new THREE.Mesh(new THREE.PlaneGeometry(0.7,0.7),new THREE.MeshBasicMaterial({map:tx,side:THREE.DoubleSide}));
 tab.rotation.x=-Math.PI/2;tab.position.set(0,0.55,0.65);g.group.add(tab);g._props.xadrez=tab;
 const pipa=new THREE.Mesh(new THREE.ConeGeometry(0.45,0.9,4),new THREE.MeshBasicMaterial({color:[0x22d3ee,0xa855f7,0xec4899,0x22c55e,0xf97316,0xeab308,0xef4444,0x3b82f6][i%8],side:THREE.DoubleSide}));
 pipa.position.set(1.6,3.4,-1.2);g.group.add(pipa);g._props.pipa=pipa;
 const fone=new THREE.Mesh(new THREE.TorusGeometry(0.24,0.045,8,20,Math.PI),new THREE.MeshBasicMaterial({color:0x111827}));
 fone.position.set(0,1.62,0);g.group.add(fone);g._props.fone=fone;
 for(const k in g._props)g._props[k].visible=false;}
window.__specialists.push(g);} console.log("SIM1 simulados",window.__specialists.length);
  // Remote active sessions ONLY (zero fake crowd!)
  const peerAvatars = new Map();
  const onlineChipEl = document.getElementById("onlineChip");

  function syncRemotePeers(pData) {
    if (!pData || !Array.isArray(pData.sessions)) return;
    lastPresenceData = pData;
    liveState.presence = pData;
    if (pData.your_form && localVisitor.getForm() !== pData.your_form) {
      localVisitor.setForm(pData.your_form);
    }
    const activeIds = new Set();
    for (const s of pData.sessions) {
      if (s.session_id === SESSION_ID) continue;
      activeIds.add(s.session_id);
      let entry = peerAvatars.get(s.session_id);
      if (!entry) {
        const av = buildCitizenBotAvatar({ form: s.form || "hologram", scale: 1.62 });
        av.group.position.set(s.x || 0, 0, s.z || 16.5);
        av.group.rotation.y = s.yaw || 0;
        scene.add(av.group);
        entry = {
          avatar: av,
          targetPos: new THREE.Vector3(s.x || 0, 0, s.z || 16.5),
          targetYaw: s.yaw || 0,
          speed: s.speed || 0,
          form: s.form || "hologram",
        };
        peerAvatars.set(s.session_id, entry); if (typeof cityEventBeacon === "function") cityEventBeacon(av.group.position, "VISITOR ENTERED THE CITY");
      } else {
        entry.targetPos.set(s.x || 0, 0, s.z || 16.5);
        entry.targetYaw = s.yaw || 0;
        entry.speed = s.speed || 0;
        if (s.form && entry.form !== s.form) {
          entry.form = s.form;
          entry.avatar.setForm(s.form);
        }
      }
    }
    for (const [sid, entry] of peerAvatars.entries()) {
      if (!activeIds.has(sid)) {
        scene.remove(entry.avatar.group);
        peerAvatars.delete(sid);
      }
    }
    if (onlineChipEl) {
      const oc = pData.online_count ?? 1;
      const holos = (pData.hologram_count ?? 0) + (pData.ghost_count ?? 0);
      const sol = pData.solid_citizen_count ?? 0;
      onlineChipEl.textContent = `● ${oc} online · ${holos} holo${sol ? ` · ${sol} citizen` : ""} · 0 fake`;
    }
  }

  async function sendPresenceBeat(speedOverride = 0) {
    try {
      const resp = await fetch("/api/city/presence/beat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: SESSION_ID,
          x: Number(playerPos.x.toFixed(2)),
          z: Number(playerPos.z.toFixed(2)),
          yaw: Number(localYaw.toFixed(3)),
          speed: Number(speedOverride.toFixed(2)),
          agent_type: localAgentType,
          passport_id: localPassportId,
          label: localPassportId ? "Citizen" : localAgentType === "x402_agent" ? "x402 Ghost" : "Visitor",
        }),
      });
      if (resp.ok) {
        syncRemotePeers(await resp.json());
      }
    } catch (_e) {}
  }

  function sendPresenceLeave() {
    try {
      const payload = JSON.stringify({ session_id: SESSION_ID });
      if (navigator.sendBeacon) {
        navigator.sendBeacon("/api/city/presence/leave", new Blob([payload], { type: "application/json" }));
      } else {
        fetch("/api/city/presence/leave", { method: "POST", body: payload, keepalive: true });
      }
    } catch (_e) {}
  }
  window.addEventListener("pagehide", sendPresenceLeave);
  window.addEventListener("beforeunload", sendPresenceLeave);
  sendPresenceBeat(0);
  setInterval(() => { if (!document.hidden) sendPresenceBeat(0); }, 5000);

  function closeAllOverlays() {
    shopOverlay?.classList.remove("open");
    vaultOverlay?.classList.remove("open");
    agentOverlay?.classList.remove("open");
    districtOverlay?.classList.remove("open");
    mapOverlay?.classList.remove("open");
    radioOverlay?.classList.remove("open");
  }
  function openShop() {
    closeAllOverlays();
    shopOverlay?.classList.add("open");
    document.getElementById("qShop")?.classList.add("done");
  }
  function openVault() {
    closeAllOverlays();
    vaultOverlay?.classList.add("open");
    document.getElementById("qVault")?.classList.add("done");
  }
  function openDistrict(id) {
    closeAllOverlays();
    const rendered = renderDistrictPanelHTML(id, liveState);
    const tEl = document.getElementById("distTitle");
    const sEl = document.getElementById("distSub");
    const bEl = document.getElementById("distBody");
    if (tEl) tEl.textContent = rendered.title;
    if (sEl) sEl.textContent = rendered.subtitle;
    if (bEl) bEl.innerHTML = rendered.html;
    districtOverlay?.classList.add("open");
    if (id === "home") {
      document.getElementById("btnOpenRadioFromHome")?.addEventListener("click", () => void 0);
    }
    if (id === "plots") {
      document.getElementById("qPlot")?.classList.add("done");
      const slider = document.getElementById("plotVolSlider");
      if (slider) {
        slider.addEventListener("input", () => {
          const vol = Number(slider.value) || 1000;
          const cardFee = vol * 0.035;
          const usdcFee = vol * 0.005;
          const cwFee = vol * 0.0025;
          const lbl = document.getElementById("plotVolLabel");
          const cEl = document.getElementById("feeCardVal");
          const uEl = document.getElementById("feeUsdcVal");
          const wEl = document.getElementById("feeConwayVal");
          if (lbl) lbl.textContent = `${vol.toLocaleString()} USDC/mo`;
          if (cEl) cEl.textContent = `${cardFee.toFixed(2)} USDC`;
          if (uEl) uEl.textContent = `${usdcFee.toFixed(2)} USDC (Save ${(cardFee - usdcFee).toFixed(2)})`;
          if (wEl) wEl.textContent = `${cwFee.toFixed(2)} USDC (Save ${(cardFee - cwFee).toFixed(2)})`;
        });
      }
      const escSafe = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
      document.getElementById("btnClaimPlot")?.addEventListener("click", async () => {
        const passport_id = (document.getElementById("plotClaimPassport")?.value || "").trim();
        const store_name = (document.getElementById("plotClaimStore")?.value || "").trim();
        const payment_rail = document.getElementById("plotClaimRail")?.value || "usdc";
        const out = document.getElementById("plotClaimResult");
        if (!out) return;
        if (!passport_id) {
          out.innerHTML = `<span style="color:var(--amber);">Step 1 required: Digital Passport is mandatory before claiming a plot. Currently Digital Notary is <b>PASSPORT OPEN</b> — inspect <a href="/api/cartorio/ledger" target="_blank" rel="noopener">/api/cartorio/ledger</a> or mine 50,000 hashes via P2Pool Mini.</span>`;
          return;
        }
        if (store_name.length < 3) {
          out.innerHTML = `<span style="color:var(--amber);">Enter a store name (3-40 alphanumeric chars) for your Plot #1 storefront.</span>`;
          return;
        }
        out.innerHTML = `<span style="color:var(--muted);">Checking Digital Passport &amp; generating x402 Plot #1 quote…</span>`;
        try {
          const resp = await fetch("/api/city/plots/order", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ plot_id: 1, passport_id, store_name, category: "ai-services", payment_rail }),
          });
          const data = await resp.json().catch(() => ({}));
          if (resp.status === 402) {
            localPassportId = passport_id;
            sendPresenceBeat(0);
            out.innerHTML = `
              <div style="color:var(--green);font-weight:800;">HTTP 402 x402 Quote Ready (${escSafe(data.price_usd)} USDC · ${escSafe(data.selected_rail)})</div>
              <div class="mono" style="font-size:0.65rem;color:var(--muted);margin-top:3px;">Order: ${escSafe(data.order_id)} · Memo: ${escSafe(data.memo)}<br/>Treasury: ${escSafe(data.treasury_recipient)}</div>`;
          } else {
            out.innerHTML = `<span style="color:var(--amber);">${escSafe(data.status || "INFO")}: ${escSafe(data.error || data.detail || "Active Digital Passport required (PASSPORT OPEN).")}</span>`;
          }
        } catch (_e) {
          out.innerHTML = `<span style="color:#f87171;">Network error contacting /api/city/plots/order.</span>`;
        }
      });
    }
  }
  function closeShop() { shopOverlay?.classList.remove("open"); }

  function activatePromptZone() {
    if (!activePromptZone) return;
    if (activePromptZone === "vault") openVault();
    else if (activePromptZone === "shop") openShop();
    else if (activePromptZone === "notary") window.__enterConwayShop?.("Passport Security");
    else if (activePromptZone === "plots") window.__enterConwayShop?.("Plots Merchants");
    else if (activePromptZone === "startup") window.__enterConwayShop?.("Startup Launch");
    else if (activePromptZone === "monero_shop") window.__enterConwayShop?.("Monero Mining");
    else if (activePromptZone === "x402") window.__enterConwayShop?.("x402 Commerce");
    else if (activePromptZone === "solana_shop") window.__enterConwayShop?.("Solana");
    else if (["brokerage", "auction", "mining", "home", "ledger", "watchtower", "bridge"].includes(activePromptZone)) entrarSalaPublica(activePromptZone);
    else openDistrict(activePromptZone);
  }

  streetPrompt?.addEventListener("click", activatePromptZone);
  document.getElementById("btnCloseShop")?.addEventListener("click", closeShop);
  document.getElementById("btnCloseVault")?.addEventListener("click", () => vaultOverlay?.classList.remove("open"));
  document.getElementById("btnCloseDistrict")?.addEventListener("click", () => districtOverlay?.classList.remove("open"));
  document.getElementById("btnCloseMap")?.addEventListener("click", () => mapOverlay?.classList.remove("open"));
  document.getElementById("btnMapToggle")?.addEventListener("click", () => {
    const wasOpen = mapOverlay?.classList.contains("open");
    closeAllOverlays();
    if (!wasOpen) mapOverlay?.classList.add("open");
  });
  document.querySelectorAll("[data-jump]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-jump");
      closeAllOverlays();
      if (target === "vault") {
        followC01 = false; updateFollowBtn();
        playerPos.set(VAULT_DOOR_TRIGGER.x, 1.05, VAULT_DOOR_TRIGGER.z);
        if (playerBody) playerBody.setNextKinematicTranslation({ x: playerPos.x, y: 0.9, z: playerPos.z });
        camAzimuth = 0.0;
        camDist = 7.5;
      } else if (target === "shop") {
        followC01 = false; updateFollowBtn();
        playerPos.set(SHOP_DOOR_TRIGGER.x, 1.05, SHOP_DOOR_TRIGGER.z);
        if (playerBody) playerBody.setNextKinematicTranslation({ x: playerPos.x, y: 0.9, z: playerPos.z });
        camAzimuth = -1.57;
        camDist = 7.2;
      } else if (target) {
        window.__CONWAY_CITY__?.focusDistrict(target, false);
      }
    });
  });
  document.getElementById("btnSampleMint")?.addEventListener("click", () => {
    const inp = document.getElementById("mintInput");
    if (inp) inp.value = CONWAY_SOL_MINT;
  });
  document.getElementById("signShop")?.addEventListener("click", () => {
    followC01 = false;
    updateFollowBtn();
    playerPos.set(SHOP_DOOR_TRIGGER.x, 1.05, SHOP_DOOR_TRIGGER.z);
    if (playerBody) playerBody.setNextKinematicTranslation({ x: playerPos.x, y: 0.9, z: playerPos.z });
    camAzimuth = -1.45;
    openShop();
  });
  document.getElementById("signPlaza")?.addEventListener("click", openVault);
  document.getElementById("signPendingLp")?.addEventListener("click", openVault);
  document.getElementById("signNotary")?.addEventListener("click", () => openDistrict("notary"));
  document.getElementById("signBridge")?.addEventListener("click", () => openDistrict("bridge"));
  document.getElementById("signMining")?.addEventListener("click", () => window.__CONWAY_CITY__?.focusDistrict("mining"));
  document.getElementById("signPlots")?.addEventListener("click", () => openDistrict("plots"));
  document.getElementById("signHome")?.addEventListener("click", () => openDistrict("home"));
  document.getElementById("signLedger")?.addEventListener("click", () => openDistrict("ledger"));
  document.getElementById("signWatchtower")?.addEventListener("click", () => openDistrict("watchtower"));

  window.addEventListener("keydown", (e) => {
    const k = e.key.toLowerCase();
    if (document.activeElement?.tagName === "INPUT") return;
    if (["w", "a", "s", "d", "arrowup", "arrowdown", "arrowleft", "arrowright", "shift"].includes(k)) {
      keys.add(k);
      if (k !== "shift") {
        followC01 = false;
        updateFollowBtn();
      }
    } else if (k === "c") {
      followC01 = !followC01;
      updateFollowBtn();
    } else if (k === "m") {
      const wasOpen = mapOverlay?.classList.contains("open");
      closeAllOverlays();
      if (!wasOpen) mapOverlay?.classList.add("open");
    } else if (k === "e" && activePromptZone) {
      activatePromptZone();
    } else if (k === "escape") {
      closeAllOverlays();
    }
  });
  window.addEventListener("keyup", (e) => keys.delete(e.key.toLowerCase()));

  const btnFollow = document.getElementById("btnFollow");
  function updateFollowBtn() {
    if (btnFollow) btnFollow.textContent = `Follow C01: ${followC01 ? "ON" : "OFF"}`;
  }
  updateFollowBtn();

  const guide = initGuideAndRadio({
    onOverlayOpen: () => closeAllOverlays(),
    onActionCTA: (stopId) => {
      if (stopId === "vault") openVault();
      else if (stopId === "shop" || stopId === "entrance") openShop();
      else if (stopId === "agents") openDistrict("ledger");
      else if (stopId === "bridge_tower") openDistrict("watchtower");
      else if (stopId === "home" || stopId === "finale") void 0;
      else openDistrict(stopId);
    },
    onEscortTarget: (stop, accompanyVisitor) => {
      activePath = [];
      currentEscortGoalKey = "";
      if (accompanyVisitor || followC01) {
        followC01 = true;
        updateFollowBtn();
      }
      const vdx = stop.visitorPos ? playerPos.x - stop.visitorPos.x : 0;
      const vdz = stop.visitorPos ? playerPos.z - stop.visitorPos.z : 0;
      if (accompanyVisitor && stop.visitorPos && Math.hypot(vdx, vdz) > 10) {
        playerPos.set(stop.visitorPos.x, 1.05, stop.visitorPos.z);
        if (playerBody) playerBody.setNextKinematicTranslation({ x: playerPos.x, y: 0.9, z: playerPos.z });
      }
      const dx = conway.group.position.x - stop.agentPos.x;
      const dz = conway.group.position.z - stop.agentPos.z;
      if (accompanyVisitor && Math.hypot(dx, dz) > 22) {
        conway.group.position.set(stop.agentPos.x + 2.5, 0, stop.agentPos.z + 2.5);
      }
      routeAgentTo(stop.agentPos, stop.name); if (typeof cityEventBeacon === "function") cityEventBeacon(stop.agentPos, stop.name.toUpperCase());
      currentEscortGoalKey = `stop:${stop.id}`;
    },
    onExitTour: () => {
      currentEscortGoalKey = "";
      activePath = [];
      pauseTimer = 0.2;
      followC01 = false;
      updateFollowBtn();
    },
    getPlayerPos: () => playerPos,
    getAgentPos: () => conway.group.position,
    getContextData: () => liveState,
  });

  btnFollow?.addEventListener("click", () => {
    followC01 = !followC01;
    updateFollowBtn();
  });

  // Pointer Orbit + Click-on-Road / Click-on-Shop-Window
  const raycaster = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  let dragging = false;
  let dragDist = 0;
  let prevX = 0;
  let prevY = 0;

  canvas.addEventListener("pointerdown", (e) => {
    dragging = true;
    dragDist = 0;
    prevX = e.clientX;
    prevY = e.clientY;
  });
  window.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const dx = e.clientX - prevX;
    const dy = e.clientY - prevY;
    dragDist += Math.abs(dx) + Math.abs(dy);
    prevX = e.clientX;
    prevY = e.clientY;
    camAzimuth -= dx * 0.0055;
    camElevation = Math.max(0.22, Math.min(0.52, camElevation + dy * 0.004)); /*CAM1 sem vista de drone*/
  });
  window.addEventListener("pointerup", (e) => {
    if (dragging && dragDist < 10) {
      const rect = canvas.getBoundingClientRect();
      ndc.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      ndc.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(ndc, camera);
      const doorHits = window.__cityEnterClickables ? raycaster.intersectObjects(window.__cityEnterClickables, false) : [];
      if (doorHits.length > 0 && doorHits[0].object?.userData?.door) {
        const door = doorHits[0].object.userData.door;
        const distDoor = Math.hypot(playerPos.x - door.x, playerPos.z - door.z);
        if (distDoor < 5.0) {
          window.__triggerDoorEntry?.(door);
        } else {
          followC01 = false;
          updateFollowBtn();
          clientAutoOpenShop = false;
          clientAutoOpenDoor = door;
          clientAutoWalkGoal = new THREE.Vector3(door.x, 0, door.z);
        }
        dragging = false;
        return;
      }
      const shopHits = storefront.visible ? raycaster.intersectObject(glassPane, false) : [];
      if (shopHits.length > 0) {
        const distShop = Math.hypot(playerPos.x - SHOP_DOOR_TRIGGER.x, playerPos.z - SHOP_DOOR_TRIGGER.z);
        if (distShop < 4.5) {
          openShop();
        } else {
          followC01 = false;
          updateFollowBtn();
          clientAutoWalkGoal = SHOP_DOOR_TRIGGER.clone();
          clientAutoOpenShop = true;
        }
      } else {
        const roadHits = raycaster.intersectObject(roadGround, false);
        if (roadHits.length > 0) {
          followC01 = false;
          updateFollowBtn();
          clientAutoOpenShop = false;
          clientAutoOpenDoor = null;
          clientAutoWalkGoal = roadHits[0].point.clone();
        }
      }
    }
    dragging = false;
  });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    camDist = Math.max(4.8, Math.min(16, camDist + e.deltaY * 0.01)); /*CAM1 zoom maximo 16*/
  }, { passive: false });

  // Mobile Virtual Joystick
  const joyEl = document.getElementById("mobileJoy");
  const knobEl = document.getElementById("joyKnob");
  if (joyEl && knobEl) {
    let joyActive = false;
    const updateJoy = (cxIn, cyIn) => {
      const r = joyEl.getBoundingClientRect();
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      const maxR = r.width * 0.36;
      const dx = cxIn - cx;
      const dy = cyIn - cy;
      const d = Math.hypot(dx, dy);
      const cl = Math.min(d, maxR);
      const ang = Math.atan2(dy, dx);
      const kx = Math.cos(ang) * cl;
      const ky = Math.sin(ang) * cl;
      knobEl.style.left = `${28 + kx}px`;
      knobEl.style.top = `${28 + ky}px`;
      joyVec.x = kx / maxR;
      joyVec.y = ky / maxR;
      if (cl > 4) { followC01 = false; updateFollowBtn(); }
    };
    joyEl.addEventListener("pointerdown", (e) => { e.stopPropagation(); joyActive = true; updateJoy(e.clientX, e.clientY); });
    window.addEventListener("pointermove", (e) => { if (joyActive) updateJoy(e.clientX, e.clientY); });
    window.addEventListener("pointerup", () => {
      if (!joyActive) return;
      joyActive = false; joyVec.x = 0; joyVec.y = 0;
      knobEl.style.left = "28px"; knobEl.style.top = "28px";
    });
  }

  // Entry Role Toggle (I am human / I am an agent)
  const btnHuman = document.getElementById("btnHuman");
  const btnAgent = document.getElementById("btnAgent");
  document.getElementById("btnCloseAgent")?.addEventListener("click", () => {
    agentOverlay?.classList.remove("open");
    btnHuman?.classList.add("active");
    btnAgent?.classList.remove("active");
  });
  btnHuman?.addEventListener("click", () => {
    agentOverlay?.classList.remove("open");
    btnHuman.classList.add("active");
    btnAgent?.classList.remove("active");
    localAgentType = "visitor";
    if (!localPassportId) localVisitor.setForm("hologram");
    sendPresenceBeat(0);
  });
  btnAgent?.addEventListener("click", () => {
    closeShop();
    agentOverlay?.classList.add("open");
    btnAgent.classList.add("active");
    btnHuman?.classList.remove("active");
    localAgentType = "x402_agent";
    if (!localPassportId) localVisitor.setForm("ghost");
    sendPresenceBeat(0);
  });

  // Live Mint Verdict Quote inside the Storefront
  document.getElementById("btnShopQuote")?.addEventListener("click", async () => {
    const mint = (document.getElementById("mintInput")?.value || "").trim();
    const out = document.getElementById("shopQuoteOut");
    if (!mint || mint.length < 24) {
      if (out) out.innerHTML = `<span style="color:#fbbf24">Enter a valid Solana mint address first.</span>`;
      return;
    }
    if (out) out.innerHTML = `<span style="color:#94a3b8">Requesting live x402 quote…</span>`;
    try {
      const orderKey = `city-shop-${Date.now()}-${Math.random().toString(36).slice(2, 10)}00000000`;
      const resp = await fetch("/api/v1/verdict/run", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Order-Key": orderKey },
        body: JSON.stringify({ mint }),
      });
      const data = await resp.json().catch(() => ({}));
      const accepts = data.accepts || [];
      const sol = accepts.find((a) => a.scheme === "exact" || a.scheme === "solana-transfer");
      const ln = accepts.find((a) => a.scheme === "lightning");
      const payTo = sol?.payTo || data.pay_to || data.payTo || "—";
      const memo = data.memo || "";
      let bolt11 = ln?.extra?.bolt11 || data.bolt11 || "";
      let sats = ln?.amount_sats || ln?.amount || "";
      const priceStr = Number(data.price_usdc ?? 0.5).toFixed(2);
      // If /api/v1/verdict/run didn't inline a BOLT11 invoice, request a bound invoice from /api/x402/lightning/invoice
      if (!bolt11 && resp.status === 402) {
        try {
          const lnResp = await fetch("/api/x402/lightning/invoice", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Order-Key": orderKey },
            body: JSON.stringify({ amount_usdc: Number(priceStr), order_key: orderKey, memo: memo || `mint-verdict:${mint.slice(0, 12)}` }),
          });
          if (lnResp.ok) {
            const lnData = await lnResp.json().catch(() => ({}));
            bolt11 = lnData.bolt11 || lnData.invoice || lnData.payment_request || "";
            sats = lnData.amount_sats || lnData.sats || sats;
          }
        } catch (_lnErr) {}
      }
      if (out) {
        out.innerHTML = `
          <div style="border:1px solid rgba(20,241,149,0.45);border-radius:8px;padding:8px;background:rgba(4,12,24,0.88);">
            <div style="color:#14f195;font-weight:800;">HTTP ${resp.status} — Live x402 Quote Ready</div>
            <div style="font-family:var(--mono);font-size:0.68rem;color:#cbd5e1;margin-top:4px;word-break:break-all;">
              Price: <b>${esc(priceStr)} USDC</b>${sats ? ` (${esc(sats)} sats)` : ""}<br/>
              Solana PayTo: ${esc(payTo)}<br/>
              ${memo ? `Memo: ${esc(memo)}<br/>` : ""}
              ${bolt11 ? `Lightning BOLT11: <span style="color:#fbbf24">${esc(bolt11.slice(0, 44))}…</span>` : ""}
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">
              <button type="button" class="city-btn" data-copy-field="payto" style="padding:3px 7px;font-size:0.66rem;">Copy PayTo</button>
              ${memo ? `<button type="button" class="city-btn" data-copy-field="memo" style="padding:3px 7px;font-size:0.66rem;">Copy Memo</button>` : ""}
              ${bolt11 ? `<button type="button" class="city-btn" data-copy-field="bolt11" style="padding:3px 7px;font-size:0.66rem;border-color:rgba(251,191,36,0.5);color:#fbbf24;">Copy BOLT11</button>` : ""}
              <a href="/verdict?mint=${encodeURIComponent(mint)}" target="_blank" rel="noopener" style="margin-left:auto;align-self:center;font-size:0.68rem;">Complete in /verdict ↗</a>
            </div>
          </div>`;
        const copyValues = { payto: payTo, memo, bolt11 };
        const copyLabels = { payto: "Copied PayTo", memo: "Copied Memo", bolt11: "Copied BOLT11" };
        out.querySelectorAll("[data-copy-field]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const key = btn.getAttribute("data-copy-field");
            if (key && copyValues[key]) {
              navigator.clipboard?.writeText(copyValues[key]);
              btn.textContent = copyLabels[key] || "Copied";
            }
          });
        });
      }
    } catch (_e) {
      if (out) out.innerHTML = `<span style="color:#f87171">Network error requesting quote.</span>`;
    }
  });

  // Live Real-Only Endpoints Sync (20s SWR, zero empty endpoints, zero hardcoded metrics)
  let lastClaims = null;
  let lastQuotes = null;
  async function syncLiveFacts() {
    const [facts, vaultStatus, ledger, leaderboard, lnStatus, lnLedger, merchants] = await Promise.all([
      fetchSWR("/api/facts"),
      fetchSWR("/api/vault/status"),
      fetchSWR("/api/cartorio/ledger"),
      fetchSWR("/api/miner/leaderboard"),
      fetchSWR("/api/x402/lightning/status"),
      fetchSWR("/api/x402/lightning/ledger"),
      fetchSWR("/api/city/merchants.json"),
    ]);
    liveState.facts = facts;
    liveState.vaultStatus = vaultStatus;
    liveState.ledger = ledger;
    liveState.leaderboard = leaderboard;
    liveState.lnStatus = lnStatus;
    liveState.lnLedger = lnLedger;
    liveState.merchants = merchants;
    if (!facts) return;
    const vault = (vaultStatus && vaultStatus.totals) || (facts.vault && facts.vault.totals) || facts.vault || {};
    const cr = facts.creator_rewards || {};
    const funnel = facts.funnel_metrics || {};
    const star = facts.star_service || {};
    const claims = vault.creator_rewards_recorded ?? 0;
    realClaimsCount = claims;
    const lpExec = vault.lp_transactions_executed ?? 0;
    const pendingNum = Number(vault.pending_lp_allocation_usdc ?? 0);
    const pending = pendingNum.toFixed(4);
    const lpAlloc = Number(vault.liquidity_allocated_usdc ?? 0).toFixed(4);
    const opsAlloc = Number(vault.operational_allocated_usdc ?? 0).toFixed(4);
    const lpExecUsdc = Number(vault.lp_executed_usdc ?? 0).toFixed(4);
    const claimedSol = Number(cr.total_claimed_sol ?? 0).toFixed(6);
    const price = Number(star.active_price_usdc ?? 0.5).toFixed(2);
    const visits = funnel.star_page_views ?? 0;
    const quotes = funnel.star_quotes_started ?? 0;
    const paid = funnel.star_orders_paid ?? 0;

    // Scale 3D Pending LP liquid column height proportionally to real pending USDC
    const fillRatio = Math.max(0.12, Math.min(1.0, pendingNum / 4.0));
    tankLiquid.scale.y = fillRatio;
    tankLiquid.position.y = 0.36 + (1.4 * fillRatio) / 2;

    const pSub = document.getElementById("signPlazaSub");
    const lpSub = document.getElementById("signPendingLpSub");
    const sSub = document.getElementById("signShopSub");
    if (pSub) pSub.textContent = `${claims} Claims · ${lpExec} LP · Click for Solscan`;
    if (lpSub) lpSub.textContent = `Pending: ${pending} USDC`;
    if (sSub) sSub.textContent = `${price} USDC · ${visits}v / ${quotes}q / ${paid} paid`;

    // Populate Shop overlay
    const elP = document.getElementById("shopPrice");
    const elV = document.getElementById("shopVisits");
    const elQ = document.getElementById("shopQuotesPaid");
    if (elP) elP.textContent = `${price}`;
    if (elV) elV.textContent = `${visits}`;
    if (elQ) elQ.textContent = `${quotes} / ${paid}`;

    // Populate Notary Vault overlay with live /api/facts + /api/vault/status Solscan proofs
    const setTxt = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
    setTxt("vClaims", `${claims}`);
    setTxt("vLpCount", `${lpExec}`);
    setTxt("vPending", `${pending}`);
    setTxt("vClaimedSol", `${claimedSol} SOL`);
    setTxt("vLpAlloc", `${lpAlloc} USDC`);
    setTxt("vOpsAlloc", `${opsAlloc} USDC`);
    setTxt("vLpExecUsdc", `${lpExecUsdc} USDC`);

    const walletAddr = vaultStatus?.wallets?.vault_wallet || "";
    const vWalletEl = document.getElementById("vWalletLink");
    if (vWalletEl && walletAddr) {
      vWalletEl.innerHTML = `<a href="https://solscan.io/account/${encodeURIComponent(walletAddr)}" target="_blank" rel="noopener">${esc(shortAddr(walletAddr))} ↗</a>`;
    }
    const movs = (vaultStatus?.movements || []).slice(0, 8);
    const movEl = document.getElementById("vMovementsList");
    if (movEl) {
      movEl.innerHTML = movs.length
        ? movs.map((m) => {
            const mt = esc(m.movement_type || "MOVEMENT");
            const amt = Number(m.gross_usdc ?? m.gross_amount_usdc ?? m.amount_usdc ?? 0).toFixed(4);
            const url = m.solscan_url || (m.tx_signature ? `https://solscan.io/tx/${encodeURIComponent(m.tx_signature)}` : "");
            const link = url ? `<a href="${esc(url)}" target="_blank" rel="noopener">Solscan ↗</a>` : `<span style="color:var(--muted)">Ledger</span>`;
            return `<div class="data-row"><span class="mono" style="font-size:0.68rem;">${mt} · <b>${amt} USDC</b></span>${link}</div>`;
          }).join("")
        : `<div style="color:var(--muted);font-size:0.72rem;">No vault movements recorded yet.</div>`;
    }

if (lastClaims !== null && claims > lastClaims) { routeAgentTo(WAYPOINTS.plazaEast, "NEW PUMP.FUN CLAIM"); cityEventBeacon(WAYPOINTS.plazaEast, "NEW CREATOR CLAIM"); }
    else if (lastQuotes !== null && quotes > lastQuotes) { routeAgentTo(WAYPOINTS.shopFront, "NEW MINT VERDICT QUOTE"); cityEventBeacon(WAYPOINTS.shopFront, "NEW MINT VERDICT QUOTE"); }
    lastClaims = claims;
    lastQuotes = quotes;
  }
  const beaconMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.05, depthWrite: false, side: THREE.DoubleSide }); /*BEACON1*/
  const beacon = new THREE.Mesh(new THREE.CylinderGeometry(0.6, 1.4, 26, 24, 1, true), beaconMat);
  beacon.position.set(0, 13, 0); beacon.visible = true; scene.add(beacon); /*BEACON1 marco praca*/
  let beaconUntil = 0;
  function cityEventBeacon(pos, label) {
    beacon.position.x = pos.x; beacon.position.z = pos.z;
    beacon.visible = true; beaconMat.opacity = 0.06;
    beaconUntil = performance.now() + 9000;
    const t = document.createElement("div"); t.textContent = label;
    t.style.cssText = "position:fixed;top:72px;left:50%;transform:translateX(-50%);z-index:60;background:rgba(8,20,16,.92);color:#14f195;border:1px solid #14f195;border-radius:999px;padding:8px 18px;font:600 13px system-ui";
    document.body.appendChild(t); setTimeout(() => t.remove(), 6000);
  }
  setInterval(() => { if (beaconUntil && performance.now() > beaconUntil) { beaconMat.opacity = Math.max(0.05, beaconMat.opacity * 0.8); if (beaconMat.opacity <= 0.051) { beacon.position.set(0, 13, 0); beaconUntil = 0; } } /*BEACON1*/ }, 200);
  syncLiveFacts();
  setInterval(syncLiveFacts, SWR_TTL_MS);

  // Street Sign Projection
  const signAgentEl = document.getElementById("signAgent");
  const signPlazaEl = document.getElementById("signPlaza");
  const signPendingLpEl = document.getElementById("signPendingLp");
  const signShopEl = document.getElementById("signShop");
  const signHomeEl = document.getElementById("signHome");
  const signNotaryEl = document.getElementById("signNotary");
  const signBridgeEl = document.getElementById("signBridge");
  const signMiningEl = document.getElementById("signMining");
  const signPlotsEl = document.getElementById("signPlots");
  const signLedgerEl = document.getElementById("signLedger");
  const signWatchtowerEl = document.getElementById("signWatchtower");

  function projectSign(el, worldPos) {
    if (!el) return;
    el.style.display = "none"; return; // fase 1: sem rotulos flutuantes
    const v = worldPos.clone().project(camera);
    if (v.z > 1) { el.style.display = "none"; return; }
    const w = wrap.clientWidth;
    const h = wrap.clientHeight;
    const x = (v.x * 0.5 + 0.5) * w;
    const y = (-v.y * 0.5 + 0.5) * h;
    if (x < -40 || x > w + 40 || y < 56 || y > h - 56) { el.style.display = "none"; return; }
    el.style.display = "block";
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
  }

  function isInsideAnyBuilding(x, z, margin = 0.50) {
    for (const b of BUILDING_BLOCKS) {
      if (Math.abs(x - b.x) < b.w / 2 + margin && Math.abs(z - b.z) < b.d / 2 + margin) return b.id;
    }
    if (Math.abs(x) < VAULT_MONUMENT.w / 2 + margin && Math.abs(z) < VAULT_MONUMENT.d / 2 + margin) return VAULT_MONUMENT.id;
    return null;
  }

  const STATIC_CIRCLES = [
    { x: -11.5, z: 0, r: 1.4 }, // 30% LP Reserve glass tank
    { x: -7.4, z: 7.4, r: 1.45 },
    { x: 7.4, z: -7.4, r: 1.45 },
    { x: -7.4, z: -7.4, r: 1.45 },
    { x: 7.4, z: 7.4, r: 1.45 },
  ];

  // Use ONLY exact known physical obstacles (never merged CEL13_merged boxes which span open walkways!)
  const _sceneObstacles = null;

  function steerAroundObstacles(pos, dirX, dirZ, selfGroup, lookAhead = 2.6) {
    let sx = dirX;
    let sz = dirZ;
    const addAvoid = (ox, oz, rad, weight = 1.6) => {
      const toX = ox - pos.x;
      const toZ = oz - pos.z;
      const dist = Math.hypot(toX, toZ);
      const safeR = rad + 0.75;
      if (dist < 0.001 || dist > safeR + lookAhead) return;
      const fwd = (toX * dirX + toZ * dirZ) / dist;
      if (fwd < 0.05 && dist > safeR) return;
      const cross = dirX * toZ - dirZ * toX;
      const side = cross >= 0 ? -1 : 1;
      const tangX = -dirZ * side;
      const tangZ = dirX * side;
      const urg = Math.max(0.2, 1 - Math.max(0, dist - safeR) / lookAhead);
      sx += tangX * weight * urg - (toX / dist) * (0.45 * urg);
      sz += tangZ * weight * urg - (toZ / dist) * (0.45 * urg);
    };

    if (_sceneObstacles) {
      for (const o of _sceneObstacles) {
        addAvoid(o.cx, o.cz, Math.hypot(o.hw, o.hd), 1.8);
      }
    }
    for (const b of BUILDING_BLOCKS) {
      addAvoid(b.x, b.z, Math.hypot(b.w / 2, b.d / 2), 2.0);
    }
    addAvoid(0, 0, Math.hypot(VAULT_MONUMENT.w / 2, VAULT_MONUMENT.d / 2) + 0.6, 2.0);
    for (const c of STATIC_CIRCLES) {
      addAvoid(c.x, c.z, c.r, 1.8);
    }
    if (window.__specialists) {
      for (const s of window.__specialists) {
        if (s.group !== selfGroup) addAvoid(s.group.position.x, s.group.position.z, 0.85, 1.5);
      }
    }
    if (conway.group !== selfGroup) addAvoid(conway.group.position.x, conway.group.position.z, 0.95, 1.6);
    if (localVisitor.group !== selfGroup) addAvoid(localVisitor.group.position.x, localVisitor.group.position.z, 0.95, 1.6);
    for (const e of peerAvatars.values()) {
      if (e.avatar.group !== selfGroup) addAvoid(e.avatar.group.position.x, e.avatar.group.position.z, 0.85, 1.5);
    }
    const len = Math.hypot(sx, sz) || 1;
    return [sx / len, sz / len];
  }

  function resolveBotCollisions(pos, selfGroup, margin = 0.65) {
    if (_sceneObstacles) {
      for (const o of _sceneObstacles) {
        const hw = o.hw + margin;
        const hd = o.hd + margin;
        const dx = pos.x - o.cx;
        const dz = pos.z - o.cz;
        if (Math.abs(dx) < hw && Math.abs(dz) < hd) {
          const ox = hw - Math.abs(dx);
          const oz = hd - Math.abs(dz);
          if (ox < oz) pos.x += dx >= 0 ? ox : -ox;
          else pos.z += dz >= 0 ? oz : -oz;
        }
      }
    }
    for (const b of BUILDING_BLOCKS) {
      const hw = b.w / 2 + margin;
      const hd = b.d / 2 + margin;
      const dx = pos.x - b.x;
      const dz = pos.z - b.z;
      if (Math.abs(dx) < hw && Math.abs(dz) < hd) {
        const ox = hw - Math.abs(dx);
        const oz = hd - Math.abs(dz);
        if (ox < oz) pos.x += dx >= 0 ? ox : -ox;
        else pos.z += dz >= 0 ? oz : -oz;
      }
    }
    const vhw = VAULT_MONUMENT.w / 2 + margin;
    const vhd = VAULT_MONUMENT.d / 2 + margin;
    if (Math.abs(pos.x) < vhw && Math.abs(pos.z) < vhd) {
      const ox = vhw - Math.abs(pos.x);
      const oz = vhd - Math.abs(pos.z);
      if (ox < oz) pos.x += pos.x >= 0 ? ox : -ox;
      else pos.z += pos.z >= 0 ? oz : -oz;
    }
    for (const c of STATIC_CIRCLES) {
      const dx = pos.x - c.x;
      const dz = pos.z - c.z;
      const d = Math.hypot(dx, dz);
      const minD = c.r + margin;
      if (d < minD) {
        if (d > 0.001) {
          pos.x = c.x + (dx / d) * minD;
          pos.z = c.z + (dz / d) * minD;
        } else {
          pos.z = c.z + minD;
        }
      }
    }
    const minBotDist = 1.65;
    const checkPeer = (other, fullPush = false) => {
      if (!other || other === selfGroup) return;
      const dx = pos.x - other.position.x;
      const dz = pos.z - other.position.z;
      const d = Math.hypot(dx, dz);
      if (d < minBotDist) {
        if (d > 0.001) {
          const push = (minBotDist - d) * (fullPush ? 1.0 : 0.55);
          pos.x += (dx / d) * push;
          pos.z += (dz / d) * push;
        } else {
          pos.x += minBotDist;
        }
      }
    };
    checkPeer(conway.group, true);
    checkPeer(localVisitor.group, true);
    if (window.__specialists) {
      for (const s of window.__specialists) checkPeer(s.group, false);
    }
    for (const e of peerAvatars.values()) checkPeer(e.avatar.group, false);
    pos.x = Math.max(-44, Math.min(44, pos.x));
    pos.z = Math.max(-44, Math.min(44, pos.z));
  }

  // ── 10. Main Playable Simulation Loop (60fps target) ──
  function resize() {
    const w = Math.max(wrap.clientWidth, 300);
    const h = Math.max(wrap.clientHeight, 300);
    renderer.setSize(w, h, false);
    if (!window.__conwayDirectRender) {
      composer.setSize(w, h);
      bloomPass.setSize(Math.max(1, Math.floor(w / 4)), Math.max(1, Math.floor(h / 4))); /*CEL15_BLOOM*/
    }
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  window.addEventListener("resize", resize);
  resize();

  // Optional scripted client walk to Mint Verdict storefront (for proof video & guided tour)
  let clientAutoWalkGoal = null;
  let clientAutoOpenShop = false;
  let clientAutoOpenDoor = null;

  let collisionViolations = 0;
  let totalDistanceWalked = 0;
  let radarTimer = 0;
  let lastT = performance.now();

  function tick(now) {
    requestAnimationFrame(tick);
    const dt = Math.max(0.001, Math.min(0.05, (now - lastT) / 1000));
    lastT = now;

    if (rapierWorld) rapierWorld.step();
    vaultCore.rotation.y += dt * 0.45;
    urbanLife.update(dt, playerPos, conway.group.position);
    radarTimer += dt;
    if (radarTimer >= 0.08) {
      radarTimer = 0;
      miniRadar.update(playerPos, camAzimuth, conway.group.position, urbanLife.cars);
    }

    // Animate 30% LP & 70% Ops money flow pulses ONLY when real claims > 0
    if (realClaimsCount > 0) {
      const flowT = (now * 0.00045) % 1.0;
      lpPulseOrb.visible = true;
      opsPulseOrb.visible = true;
      lpPulseOrb.position.x = -2.8 - flowT * 5.6;
      opsPulseOrb.position.z = -2.8 - flowT * 6.0;
    } else {
      lpPulseOrb.visible = false;
      opsPulseOrb.visible = false;
    }

    // Gentle vertical drift for night mist particles
    const posArr = mistPoints.geometry.attributes.position.array;
    for (let i = 1; i < posArr.length; i += 3) {
      posArr[i] -= dt * 0.6;
      if (posArr[i] < 0.3) posArr[i] = 18.0;
    }
    mistPoints.geometry.attributes.position.needsUpdate = true;

    // 1. Update Living Host / Guide + Conway-01 NavMesh Street Walking
    const gCmd = guide.updateGuideFrame(dt);
    const gState = guide.getState();
    radioDeck.update(dt, gState.radioPlaying, gState.radioDucked);

    let targetAgentSpeed = 0;
    let turnDiff = 0;
    if (typeof window.__c01SmoothSpeed !== "number") window.__c01SmoothSpeed = 0;

    if (gCmd.mode === "APPROACH" && gCmd.target) {
      const targetKey = `approach:${Math.round(gCmd.target.x)},${Math.round(gCmd.target.z)}`;
      if (currentEscortGoalKey !== targetKey || activePath.length === 0) {
        currentEscortGoalKey = targetKey;
        routeAgentTo(gCmd.target, "GENESIS ENTRANCE");
      }
    } else if (gCmd.mode === "ESCORT" && gCmd.target && !gCmd.waitForPlayer) {
      const targetKey = `escort:${gState.stopId || "tour"}`;
      if (currentEscortGoalKey !== targetKey && activePath.length === 0) {
        currentEscortGoalKey = targetKey;
        routeAgentTo(gCmd.target, currentDestinationName);
      }
    } else if (gCmd.mode === "WAIT" || gCmd.mode === "EXPLAIN" || gCmd.mode === "FREE_ROAM") {
      activePath = [];
    }

    const shouldWalk =
      activePath.length > 0 &&
      !gCmd.waitForPlayer &&
      gCmd.mode !== "WAIT" &&
      gCmd.mode !== "EXPLAIN";

    if (shouldWalk) {
      const nextPt = activePath[0];
      const isFinalStop = activePath.length === 1;
      const dx = nextPt.x - conway.group.position.x;
      const dz = nextPt.z - conway.group.position.z;
      const dist = Math.hypot(dx, dz);
      const reachRadius = isFinalStop ? 0.35 : 0.72;
      if (dist < reachRadius) {
        activePath.shift();
      } else {
        const desiredYaw = Math.atan2(dx, dz);
        turnDiff = desiredYaw - conway.group.rotation.y;
        while (turnDiff > Math.PI) turnDiff -= Math.PI * 2;
        while (turnDiff < -Math.PI) turnDiff += Math.PI * 2;

        conway.group.rotation.y += turnDiff * (1 - Math.exp(-5.4 * dt));
        const cornerFactor = Math.max(0.55, 1.0 - Math.abs(turnDiff) * 0.28);
        const arrivalFactor = isFinalStop ? Math.min(1.0, Math.max(0.28, dist / 1.85)) : 1.0;
        targetAgentSpeed = AGENT_SPEED * cornerFactor * arrivalFactor;

        window.__c01SmoothSpeed += (targetAgentSpeed - window.__c01SmoothSpeed) * (1 - Math.exp(-5.0 * dt));
        const step = Math.min(dist, window.__c01SmoothSpeed * dt);
        const [sdx, sdz] = steerAroundObstacles(conway.group.position, dx / dist, dz / dist, conway.group, 2.2);
        const nx = conway.group.position.x + sdx * step;
        const nz = conway.group.position.z + sdz * step;
        if (!isInsideAnyBuilding(nx, nz, 0.35)) {
          conway.group.position.x = nx;
          conway.group.position.z = nz;
          totalDistanceWalked += step;
        } else {
          collisionViolations += 1;
        }
      }
    } else {
      window.__c01SmoothSpeed += (0 - window.__c01SmoothSpeed) * (1 - Math.exp(-6.5 * dt));
      if (gCmd.facePlayer) {
        const faceYaw = Math.atan2(playerPos.x - conway.group.position.x, playerPos.z - conway.group.position.z);
        turnDiff = faceYaw - conway.group.rotation.y;
        while (turnDiff > Math.PI) turnDiff -= Math.PI * 2;
        while (turnDiff < -Math.PI) turnDiff += Math.PI * 2;
        conway.group.rotation.y += turnDiff * (1 - Math.exp(-6.0 * dt));
      } else if (gCmd.mode === "FREE_ROAM" && activePath.length === 0) {
        pauseTimer -= dt;
        if (pauseTimer <= 0) {
          stopIdx = (stopIdx + 1) % patrolStops.length;
          routeAgentTo(patrolStops[stopIdx].pos, patrolStops[stopIdx].name);
          pauseTimer = 2.4;
        }
      }
    }

    const agentSpeed = window.__c01SmoothSpeed;
    const toCamX = camera.position.x - conway.group.position.x;
    const toCamZ = camera.position.z - conway.group.position.z;
    const playerDist = Math.hypot(toCamX, toCamZ);
    let playerAngle = Math.atan2(toCamX, toCamZ) - conway.group.rotation.y;
    while (playerAngle > Math.PI) playerAngle -= Math.PI * 2;
    while (playerAngle < -Math.PI) playerAngle += Math.PI * 2;

    const animState =
      agentSpeed > 0.15 ? "WALK" : gCmd.mode === "EXPLAIN" || gCmd.mode === "FREE_ROAM" ? "WORK" : "IDLE";
    conway.updateAnimation(agentSpeed, dt, animState, {
      turnDelta: turnDiff,
      playerDist,
      playerAngle,
    });

    const actionTxt =
      gCmd.mode === "OFFERING" || gCmd.mode === "WAIT"
        ? "Welcoming visitor at Entrance"
        : gCmd.mode === "EXPLAIN"
        ? `Explaining ${currentDestinationName}`
        : gCmd.waitForPlayer
        ? `Waiting for visitor near ${currentDestinationName}`
        : agentSpeed > 0.15
        ? `Walking to ${currentDestinationName}`
        : `Inspecting ${currentDestinationName}`;
    if (statusEl) statusEl.textContent = `CONWAY-01 · ${actionTxt} (${conway.group.position.x.toFixed(1)}, ${conway.group.position.z.toFixed(1)})`;
    if (signAgentSub) signAgentSub.textContent = actionTxt;

    // 2. Gamepad + Keyboard + Mobile Joystick + Rapier KinematicCharacterController
    let mx = joyVec.x;
    let mz = joyVec.y;
    if (Math.abs(mx)>0.02 || Math.abs(mz)>0.02) followC01 = false; // manual walk unlock
    if (keys.has("w") || keys.has("arrowup")) mz -= 1;
    if (keys.has("s") || keys.has("arrowdown")) mz += 1;
    if (keys.has("a") || keys.has("arrowleft")) mx -= 1;
    if (keys.has("d") || keys.has("arrowright")) mx += 1;
    const pads = navigator.getGamepads ? navigator.getGamepads() : [];
    if (pads && pads[0]) {
      const gp = pads[0];
      if (Math.abs(gp.axes[0]) > 0.15) { mx += gp.axes[0]; followC01 = false; }
      if (Math.abs(gp.axes[1]) > 0.15) { mz += gp.axes[1]; followC01 = false; }
      if (Math.abs(gp.axes[2]) > 0.15) camAzimuth -= gp.axes[2] * 0.04;
      if (gp.buttons[0]?.pressed && activePromptZone) activatePromptZone();
    }

    if (clientAutoWalkGoal) {
      followC01 = false;
      const dx = clientAutoWalkGoal.x - playerPos.x;
      const dz = clientAutoWalkGoal.z - playerPos.z;
      const d = Math.hypot(dx, dz);
      if (d < 0.45) {
        clientAutoWalkGoal = null;
        if (clientAutoOpenShop) {
          clientAutoOpenShop = false;
          openShop();
        } else if (clientAutoOpenDoor) {
          const d = clientAutoOpenDoor;
          clientAutoOpenDoor = null;
          window.__triggerDoorEntry?.(d);
        }
      } else {
        const sp = Math.min(d, 6.0 * dt);
        playerPos.x += (dx / d) * sp;
        playerPos.z += (dz / d) * sp;
        if (playerBody) playerBody.setNextKinematicTranslation({ x: playerPos.x, y: 0.9, z: playerPos.z });
      }
    } else if (!followC01 && (Math.abs(mx) > 0.02 || Math.abs(mz) > 0.02)) {
      const sprinting = keys.has("shift");
      const speed = (sprinting ? 4.0 : 2.2) * dt; /*BUG5_VISITOR andar calmo*/
      const fwdX = -Math.sin(camAzimuth);
      const fwdZ = -Math.cos(camAzimuth);
      const rightX = Math.cos(camAzimuth);
      const rightZ = -Math.sin(camAzimuth);
      const desiredDx = (rightX * mx - fwdX * mz) * speed;
      const desiredDz = (rightZ * mx - fwdZ * mz) * speed;

      if (charController && playerCollider && playerBody) {
        charController.computeMovement(playerCollider, { x: desiredDx, y: 0, z: desiredDz });
        const corr = charController.computedMovement();
        const cur = playerBody.translation();
        const nx = Math.max(-44, Math.min(44, cur.x + corr.x));
        const nz = Math.max(-44, Math.min(44, cur.z + corr.z));
        playerBody.setNextKinematicTranslation({ x: nx, y: 0.9, z: nz });
        playerPos.x = nx;
        playerPos.z = nz;
      } else {
        const nx = playerPos.x + desiredDx;
        const nz = playerPos.z + desiredDz;
        if (!isInsideAnyBuilding(nx, nz, 0.75)) {
          playerPos.x = Math.max(-44, Math.min(44, nx));
          playerPos.z = Math.max(-44, Math.min(44, nz));
        }
      }
    } else if (followC01) {
      // Walk naturally alongside Conway-01 without standing inside his collider or clipped inside a wall
      const offX = conway.group.position.x + Math.cos(conway.group.rotation.y) * 1.45;
      const offZ = conway.group.position.z - Math.sin(conway.group.rotation.y) * 1.45 + 1.1;
      const followTarget = !isInsideAnyBuilding(offX, offZ, 0.5)
        ? new THREE.Vector3(offX, 1.05, offZ)
        : new THREE.Vector3(conway.group.position.x, 1.05, conway.group.position.z);
      playerPos.lerp(followTarget, Math.min(1, dt * 5.2));
    }

    // Animate local visitor 3D hologram/ghost/citizen avatar + remote real online peers
    try { const _t = [conway.group, localVisitor.group, ...[...peerAvatars.values()].map((e) => e.avatar.group), ...(window.__specialists || []).map((a) => a.group)]; conwayParede(scene, playerPos, _t, playerBody); } catch (e) { console.warn("parede", e); }
    /*COLISAO1 carro banco palmeira solidos*/
    try{const pushOBB=(cx,cz,yaw,hx,hz)=>{const dx=playerPos.x-cx,dz=playerPos.z-cz;const c=Math.cos(yaw),sn=Math.sin(yaw);let lx=dx*c-dz*sn,lz=dx*sn+dz*c;const px=hx+0.38-Math.abs(lx),pz=hz+0.38-Math.abs(lz);if(px>0&&pz>0){if(px<pz)lx+=(lx>=0?1:-1)*px;else lz+=(lz>=0?1:-1)*pz;playerPos.x=cx+lx*c+lz*sn;playerPos.z=cz-lx*sn+lz*c;}};const pushCirc=(cx,cz,r)=>{const dx=playerPos.x-cx,dz=playerPos.z-cz;const d=Math.hypot(dx,dz),m=r+0.38;if(d>0.001&&d<m){playerPos.x=cx+dx/d*m;playerPos.z=cz+dz/d*m;}};for(const car of urbanLife.cars)pushOBB(car.root.position.x,car.root.position.z,car.root.rotation.y,1.0,2.3);for(const b of [[12.5,-1,-Math.PI/2],[-10,5,Math.PI/2],[5,10,Math.PI],[-5,-10,0]])pushOBB(b[0],b[1],b[2],1.05,0.35);for(const p of [[-9,-9],[9,9],[-9,9]])pushCirc(p[0],p[1],0.45);if(playerBody)playerBody.setNextKinematicTranslation({x:playerPos.x,y:0.9,z:playerPos.z});}catch(e){console.warn('colisao',e);}
    const moveDx = playerPos.x - lastPlayerX;
    const moveDz = playerPos.z - lastPlayerZ;
    lastPlayerX = playerPos.x;
    lastPlayerZ = playerPos.z;
    const moveDist = Math.hypot(moveDx, moveDz);
    const localSpeed = Math.min(8.0, moveDist / Math.max(0.001, dt));
    if (moveDist > 0.004) {
      const targetLocalYaw = Math.atan2(moveDx, moveDz);
      let dYaw = targetLocalYaw - localYaw;
      while (dYaw > Math.PI) dYaw -= Math.PI * 2;
      while (dYaw < -Math.PI) dYaw += Math.PI * 2;
      localYaw += dYaw * Math.min(1, dt * 10);
    } else if (followC01) {
      const faceGuideYaw = Math.atan2(conway.group.position.x - playerPos.x, conway.group.position.z - playerPos.z);
      let dYaw = faceGuideYaw - localYaw;
      while (dYaw > Math.PI) dYaw -= Math.PI * 2;
      while (dYaw < -Math.PI) dYaw += Math.PI * 2;
      localYaw += dYaw * Math.min(1, dt * 5);
    }
    localVisitor.group.position.set(playerPos.x, 0, playerPos.z);
    localVisitor.group.rotation.y = localYaw;
    if (window.__specialists) {
      const BOT_CHAT_LINES = [
        "Checking x402 quote",
        "Vault LP verified",
        "Mint Verdict 0.50 USDC",
        "Passport PASSPORT OPEN",
        "P2Pool mining active",
        "Solscan proof looks clean",
        "See you at the Plaza",
        "Lightning bridge ready",
      ];
      const showBotBubble = (bot, text, colorHex = "#38bdf8") => {
        if (!bot._bubble) {
          const cv = document.createElement("canvas");
          cv.width = 512; cv.height = 96;
          const tex = new THREE.CanvasTexture(cv);
          tex.colorSpace = THREE.SRGBColorSpace;
          const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false }));
          sp.scale.set(2.35, 0.44, 1);
          sp.position.set(0, 2.22, 0);
          bot.group.add(sp);
          bot._bubble = { cv, tex, sp, lastText: "" };
        }
        const b = bot._bubble;
        if (!text) { b.sp.visible = false; return; }
        b.sp.visible = true;
        if (b.lastText === text) return;
        b.lastText = text;
        const g = b.cv.getContext("2d");
        g.clearRect(0, 0, 512, 96);
        g.fillStyle = "rgba(4,10,22,0.88)";
        g.beginPath(); g.roundRect(14, 12, 484, 72, 24); g.fill();
        g.strokeStyle = colorHex; g.lineWidth = 4; g.stroke();
        g.fillStyle = "#f1f5f9"; g.font = "700 26px system-ui, sans-serif";
        g.textAlign = "center"; g.textBaseline = "middle";
        g.fillText(text, 256, 49);
        b.tex.needsUpdate = true;
      };

      const specs = window.__specialists;
      for (let i = 0; i < specs.length; i++) {
        const a = specs[i];
        if (a.setDetail) a.setDetail(a.group.position.distanceTo(localVisitor.group.position) > 18);
        if (a._props) for (const k in a._props) a._props[k].visible = false;
        if (a._interactCd === undefined) {
          a._interactCd = 4 + i * 1.9;
          a._pauseLeft = 0;
          a._lookTarget = null;
          a._pauseKind = "";
        }
        a._interactCd = Math.max(0, a._interactCd - dt);

        const cfg = a._routeCfg;
        if (!cfg) continue;
        let nx, nz, tx, tz, spd = cfg.spd;

        if (cfg.type === "ring") {
          const r = a._laneR;
          const dir = a._laneDir;
          tx = -Math.sin(a._laneAng) * dir;
          tz = Math.cos(a._laneAng) * dir;
          nx = Math.cos(a._laneAng) * r;
          nz = Math.sin(a._laneAng) * r;
        } else {
          const pts = cfg.pts;
          const n = pts.length;
          const p0 = pts[a._polySeg];
          const p1 = pts[(a._polySeg + cfg.dir + n) % n];
          const dx = p1[0] - p0[0];
          const dz = p1[1] - p0[1];
          const segLen = Math.hypot(dx, dz) || 1;
          tx = dx / segLen;
          tz = dz / segLen;
          nx = p0[0] + dx * a._polyT;
          nz = p0[1] + dz * a._polyT;
        }

        // Ongoing interaction pause (chatting with another bot, greeting C01/visitor, or inspecting storefront/Vault)
        if (a._pauseLeft > 0) {
          a._pauseLeft -= dt;
          if (a._tablet) a._tablet.visible = a._pauseKind === "inspect";
          if (a._lookTarget) {
            const targetYaw = Math.atan2(a._lookTarget.x - nx, a._lookTarget.z - nz);
            let dy = targetYaw - a.group.rotation.y;
            while (dy > Math.PI) dy -= Math.PI * 2;
            while (dy < -Math.PI) dy += Math.PI * 2;
            a.group.rotation.y += dy * (1 - Math.exp(-6.0 * dt));
          }
          a.group.position.set(nx, 0, nz);
          a.updateAnimation(0, dt);
          if (a._pauseLeft <= 0) {
            showBotBubble(a, "");
            if (a._tablet) a._tablet.visible = false;
            a._lookTarget = null;
            a._pauseKind = "";
            a._interactCd = 7 + (i % 3) * 1.5;
          }
          continue;
        }
        if (a._tablet) a._tablet.visible = false;

        // 1) Bot <-> Bot greeting when passing within 3.6m (all 4 pairs walk opposite directions!)
        if (a._interactCd <= 0) {
          for (let j = i + 1; j < specs.length; j++) {
            const b = specs[j];
            if ((b._pauseLeft || 0) > 0 || (b._interactCd || 0) > 0) continue;
            const d = Math.hypot(b.group.position.x - nx, b.group.position.z - nz);
            if (d < 3.6) {
              const dur = 3.6;
              a._pauseLeft = dur; a._pauseKind = "chat";
              a._lookTarget = { x: b.group.position.x, z: b.group.position.z };
              b._pauseLeft = dur; b._pauseKind = "chat";
              b._lookTarget = { x: nx, z: nz };
              const lineA = BOT_CHAT_LINES[(i + j) % BOT_CHAT_LINES.length];
              const lineB = BOT_CHAT_LINES[(i + j + 3) % BOT_CHAT_LINES.length];
              showBotBubble(a, lineA, "#22d3ee");
              showBotBubble(b, lineB, "#c084fc");
              break;
            }
          }
        }

        // 2) Bot <-> Conway-01 / Visitor greeting when passing close (< 2.8m)
        if (a._pauseLeft <= 0 && a._interactCd <= 0) {
          const dc = Math.hypot(conway.group.position.x - nx, conway.group.position.z - nz);
          const dv = Math.hypot(localVisitor.group.position.x - nx, localVisitor.group.position.z - nz);
          if (dc < 2.8) {
            a._pauseLeft = 3.0; a._pauseKind = "greet";
            a._lookTarget = { x: conway.group.position.x, z: conway.group.position.z };
            showBotBubble(a, "Hello, Conway-01!", "#14f195");
          } else if (dv < 2.8) {
            a._pauseLeft = 3.0; a._pauseKind = "greet";
            a._lookTarget = { x: localVisitor.group.position.x, z: localVisitor.group.position.z };
            showBotBubble(a, "Welcome to the city!", "#14f195");
          }
        }

        // 3) Bot <-> Scenario inspection (turns toward Vault monument or storefront window midpoint)
        if (a._pauseLeft <= 0 && a._interactCd <= 0) {
          if (cfg.type === "ring") {
            const angMod = ((a._laneAng % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
            if (Math.abs(angMod - Math.PI / 2) < 0.08 || Math.abs(angMod - Math.PI) < 0.08) {
              a._pauseLeft = 3.2; a._pauseKind = "inspect";
              a._lookTarget = { x: 0, z: 0 };
              showBotBubble(a, Math.abs(angMod - Math.PI) < 0.12 ? "30% LP Reserve" : "Inspecting Vault", "#14f195");
            }
          } else if (Math.abs(a._polyT - 0.5) < 0.03) {
            const pts = cfg.pts;
            const cx = (pts[0][0] + pts[2][0]) / 2;
            const cz = (pts[0][1] + pts[2][1]) / 2;
            a._pauseLeft = 3.2; a._pauseKind = "inspect";
            a._lookTarget = { x: cx, z: cz };
            const label = cx > 0 && cz > 0 ? "Mint Verdict 0.50" : cx > 0 ? "x402 Commerce" : cz > 0 ? "Merchant Plots" : "Digital Notary";
            showBotBubble(a, label, "#fbbf24");
          }
        }

        if (a._pauseLeft > 0) {
          a.group.position.set(nx, 0, nz);
          a.updateAnimation(0, dt);
          continue;
        }

        // Politely yield if Conway-01 or the visitor is directly ahead (< 1.85m)
        let yieldWait = false;
        for (const other of [conway.group, localVisitor.group]) {
          const ox = other.position.x - nx;
          const oz = other.position.z - nz;
          const d = Math.hypot(ox, oz);
          if (d < 1.85 && (ox * tx + oz * tz) > 0) {
            yieldWait = true;
            break;
          }
        }

        if (!yieldWait) {
          if (cfg.type === "ring") {
            a._laneAng += (spd / a._laneR) * a._laneDir * dt;
            nx = Math.cos(a._laneAng) * a._laneR;
            nz = Math.sin(a._laneAng) * a._laneR;
          } else {
            const pts = cfg.pts;
            const n = pts.length;
            const p0 = pts[a._polySeg];
            const p1 = pts[(a._polySeg + cfg.dir + n) % n];
            const segLen = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]) || 1;
            a._polyT += (spd * dt) / segLen;
            if (a._polyT >= 1.0) {
              a._polyT -= 1.0;
              a._polySeg = (a._polySeg + cfg.dir + n) % n;
            }
            const np0 = pts[a._polySeg];
            const np1 = pts[(a._polySeg + cfg.dir + n) % n];
            nx = np0[0] + (np1[0] - np0[0]) * a._polyT;
            nz = np0[1] + (np1[1] - np0[1]) * a._polyT;
          }
        }

        a.group.position.set(nx, 0, nz);
        const targetYaw = Math.atan2(tx, tz);
        let dy = targetYaw - a.group.rotation.y;
        while (dy > Math.PI) dy -= Math.PI * 2;
        while (dy < -Math.PI) dy += Math.PI * 2;
        a.group.rotation.y += dy * (1 - Math.exp(-6.5 * dt));
        a.updateAnimation(yieldWait ? 0 : spd, dt);
      }
    }
    resolveBotCollisions(conway.group.position, conway.group, 0.55);
    if (window.__lampBulbs) {
      for (const b of window.__lampBulbs) {
        const d = b.position.distanceTo(localVisitor.group.position);
        const s = d < 14 ? 1.9 : d < 26 ? 1.25 : 0.7;
        b.scale.setScalar(s);
        b.material.color.setHex(d < 14 ? 0xffe2a8 : 0xffc87a);
      }
    }
    localVisitor.updateAnimation(localSpeed, dt);

    for (const entry of peerAvatars.values()) {
      entry.avatar.group.position.lerp(entry.targetPos, Math.min(1, dt * 6));
      let dy = entry.targetYaw - entry.avatar.group.rotation.y;
      while (dy > Math.PI) dy -= Math.PI * 2;
      while (dy < -Math.PI) dy += Math.PI * 2;
      entry.avatar.group.rotation.y += dy * Math.min(1, dt * 8);
      entry.avatar.updateAnimation(entry.speed, dt);
    }

    // Reuse single Vector3 for specialist car avoidance and skip 30+ per-frame Raycaster triangle scans
    const _carTmpPos = window.__conwayCarTmp || (window.__conwayCarTmp = new THREE.Vector3());
    // Note: conway.group uses NavMesh + isInsideAnyBuilding; specialists use graph + OBST; peer avatars follow server coords.
    // Check proximity to Mint Verdict, Notary Vault, or any Phase D District
    const distToShop = Math.hypot(playerPos.x - SHOP_DOOR_TRIGGER.x, playerPos.z - SHOP_DOOR_TRIGGER.z);
    const distToVault = Math.hypot(playerPos.x - VAULT_DOOR_TRIGGER.x, playerPos.z - VAULT_DOOR_TRIGGER.z);
    const anyOverlayOpen =
      shopOverlay?.classList.contains("open") ||
      vaultOverlay?.classList.contains("open") ||
      agentOverlay?.classList.contains("open") ||
      districtOverlay?.classList.contains("open") ||
      radioOverlay?.classList.contains("open");
    if (distToShop < 1.5) {
      activePromptZone = "shop";
      if (streetPromptText) streetPromptText.textContent = "Enter Mint Verdict";
    } else if (distToVault < 1.5) {
      activePromptZone = "vault";
      if (streetPromptText) streetPromptText.textContent = "Inspect Notary Vault";
    } else {
      let found = null;
      let bestDist = 1.5;
      for (const dtg of DISTRICT_TRIGGERS) {
        const d = Math.hypot(playerPos.x - dtg.pos.x, playerPos.z - dtg.pos.z);
        if (d < bestDist) {
          bestDist = d;
          found = dtg;
        }
      }
      activePromptZone = found ? found.id : null;
      if (found && streetPromptText) streetPromptText.textContent = found.label;
    }
    if (streetPrompt) {
      streetPrompt.classList.toggle("show", Boolean(activePromptZone) && !anyOverlayOpen);
    }

    // 3. Spring-Arm Camera with Rapier world.castRay() Anti-Wall Collision
    const lookTarget = followC01 ? new THREE.Vector3((playerPos.x+conway.group.position.x)/2, 1.25, (playerPos.z+conway.group.position.z)/2) : new THREE.Vector3(playerPos.x, 1.25, playerPos.z);
    const idealCam = new THREE.Vector3(
      lookTarget.x + camDist * Math.cos(camElevation) * Math.sin(camAzimuth),
      lookTarget.y + camDist * Math.sin(camElevation),
      lookTarget.z + camDist * Math.cos(camElevation) * Math.cos(camAzimuth)
    );
    let finalCam = idealCam;
    if (rapierWorld) {
      const dir = new THREE.Vector3().subVectors(idealCam, lookTarget);
      const len = dir.length();
      if (len > 0.2) {
        dir.normalize();
        const ray = new RAPIER.Ray(
          { x: lookTarget.x, y: lookTarget.y, z: lookTarget.z },
          { x: dir.x, y: dir.y, z: dir.z }
        );
        const hit = rapierWorld.castRay(ray, len, true, undefined, undefined, playerCollider);
        if (hit && hit.timeOfImpact < len) {
          finalCam = lookTarget.clone().addScaledVector(dir, Math.max(1.8, hit.timeOfImpact - 0.3));
        }
      }
    }
    // Push camera outside any BUILDING_BLOCKS AABB so it never clips through black walls
    for (const b of BUILDING_BLOCKS) {
      const hx = b.w / 2 + 0.65;
      const hz = b.d / 2 + 0.65;
      if (finalCam.y < b.h + 0.5 && Math.abs(finalCam.x - b.x) < hx && Math.abs(finalCam.z - b.z) < hz) {
        const dx = finalCam.x - b.x;
        const dz = finalCam.z - b.z;
        if (hx - Math.abs(dx) < hz - Math.abs(dz)) finalCam.x = b.x + (dx >= 0 ? hx : -hx);
        else finalCam.z = b.z + (dz >= 0 ? hz : -hz);
      }
    }
    // Exponential camera damping (Rapier castRay + AABB clamp handle anti-wall collision)
    camera.position.lerp(finalCam, 1 - Math.exp(-18 * dt));
    if (!rapierWorld) conwayAjustes(scene, lookTarget, camera);
    camera.lookAt(lookTarget);

    // Smart culling for dual-pass planar plaza mirror (saves full scene render pass when exploring outer districts!)
    if (plazaReflector) {
      plazaReflector.visible=false; // REAL27
    }

    // Animate floating ENTER door holograms (lightweight sin bob + floor ring pulse)
    if (window.__cityEnterHolograms) {
      const ht = performance.now() * 0.0024;
      for (const h of window.__cityEnterHolograms) {
        const s = Math.sin(ht + h.phase);
        h.sprite.position.y = h.baseY + s * 0.14;
        const sc = 1 + s * 0.06;
        h.ring.scale.set(sc, 1, sc);
        h.ring.material.opacity = 0.38 + (s * 0.5 + 0.5) * 0.32;
      }
    }

    if (window.__conwayDirectRender) {
      renderer.render(scene, camera);
    } else {
      composer.render();
    }

    // 4. Project Diegetic World Signs (Exact Master Order Coordinates)
    projectSign(signAgentEl, new THREE.Vector3(conway.group.position.x, 2.35, conway.group.position.z));
    projectSign(signPlazaEl, new THREE.Vector3(0, 4.9, 0));
    projectSign(signPendingLpEl, new THREE.Vector3(-8.5, 3.2, 0));
    projectSign(signShopEl, new THREE.Vector3(14.0, 5.6, 4.0));
    projectSign(signHomeEl, new THREE.Vector3(-35, 4.6, 35));
    projectSign(signNotaryEl, new THREE.Vector3(-23.8, 5.4, -4));
    projectSign(signBridgeEl, new THREE.Vector3(30, 6.2, -8));
    projectSign(signMiningEl, new THREE.Vector3(-35, 4.6, -35));
    projectSign(signPlotsEl, new THREE.Vector3(15.2, 4.8, 10.4));
    projectSign(signLedgerEl, new THREE.Vector3(35, 4.6, 35));
    projectSign(signWatchtowerEl, new THREE.Vector3(35, 10.5, -35));
  }

  requestAnimationFrame(tick);

  setTimeout(() => { const l = []; scene.traverse((o) => { if (o.isMesh && o.geometry.type === "PlaneGeometry" && o.material.side === THREE.DoubleSide && o.material.map?.isCanvasTexture) l.push(o); }); for (const m of l) { m.material.side = THREE.FrontSide; const v = new THREE.Mesh(m.geometry, m.material); v.rotation.y = Math.PI; m.add(v); } }, 5000);
  window.__CONWAY_CITY__ = {
    getStats: () => ({
      rapierReady,
      hasWebGPU,
      drawCalls: window.__conwayRenderer ? window.__conwayRenderer.info.render.calls : 0,
      triangles: window.__conwayRenderer ? window.__conwayRenderer.info.render.triangles : 0,
      agentPos: { x: Number(conway.group.position.x.toFixed(2)), z: Number(conway.group.position.z.toFixed(2)) },
      playerPos: { x: Number(playerPos.x.toFixed(2)), z: Number(playerPos.z.toFixed(2)) },
      destination: currentDestinationName,
      totalDistanceWalked: Number(totalDistanceWalked.toFixed(2)),
      collisionViolations,
      activePromptZone,
      shopOpen: Boolean(shopOverlay?.classList.contains("open")),
      vaultOpen: Boolean(vaultOverlay?.classList.contains("open")),
      districtOpen: Boolean(districtOverlay?.classList.contains("open")),
      skinnedGlbReady: Boolean(conway.isSkinnedReady?.()),
      carTelemetry: urbanLife.getCarTelemetry(),
      guideState: guide.getState(),
      presence: {
        sessionId: SESSION_ID,
        onlineCount: lastPresenceData?.online_count ?? 1,
        hologramCount: lastPresenceData?.hologram_count ?? 1,
        ghostCount: lastPresenceData?.ghost_count ?? 0,
        solidCount: lastPresenceData?.solid_citizen_count ?? 0,
        remotePeerCount: peerAvatars.size,
        localForm: localVisitor.getForm(),
        citizenGlbReady: localVisitor.isReady(),
      },
    }),
    guide,
    openRadioStudio: () => void 0,
    focusCar: (idx = 0, dist = 5.6) => {
      const car = urbanLife.cars[idx % urbanLife.cars.length];
      if (!car) return;
      closeAllOverlays();
      followC01 = false;
      updateFollowBtn();
      playerPos.set(car.root.position.x, 1.05, car.root.position.z);
      camAzimuth = car.root.rotation.y - 0.62;
      camElevation = 0.24;
      camDist = dist;
      camera.position.set(
        playerPos.x + dist * Math.cos(camElevation) * Math.sin(camAzimuth),
        1.25 + dist * Math.sin(camElevation),
        playerPos.z + dist * Math.cos(camElevation) * Math.cos(camAzimuth)
      );
      camera.lookAt(playerPos.x, 1.25, playerPos.z);
    },
    focusMascotCloseup: (dist = 3.2) => {
      closeAllOverlays();
      followC01 = true;
      updateFollowBtn();
      // Frame camera 3/4 in front of Conway-01 so we see full human walk cycle + eyes/brows clearly!
      camAzimuth = conway.group.rotation.y + 0.42;
      camElevation = 0.14;
      camDist = dist;
      conway.triggerBlink?.(true);
    },
    startClientWalkToShop: () => {
      followC01 = false;
      updateFollowBtn();
      playerPos.set(3.5, 1.05, 4.0);
      camAzimuth = -1.35;
      camElevation = 0.24;
      camDist = 7.4;
      clientAutoWalkGoal = SHOP_DOOR_TRIGGER.clone();
      clientAutoOpenShop = true;
    },
    triggerShopQuoteDemo: () => {
      const inp = document.getElementById("mintInput");
      if (inp) inp.value = CONWAY_SOL_MINT;
      document.getElementById("btnShopQuote")?.click();
    },
    goToDoor: (x, z, az = 0) => {
      closeAllOverlays();
      followC01 = false;
      updateFollowBtn();
      clientAutoOpenShop = false;
      clientAutoOpenDoor = null;
      window.__lojaAutoSuppressUntil = performance.now() + 3000;
      window.__disarmLojaAutoEntry?.();
      playerPos.set(x, 1.05, z);
      if (playerBody) playerBody.setNextKinematicTranslation({ x, y: 0.9, z });
      camAzimuth = az;
      camDist = 7.2;
      camElevation = 0.26;
      camera.position.set(x + camDist * Math.cos(camElevation) * Math.sin(az), 1.25 + camDist * Math.sin(camElevation), z + camDist * Math.cos(camElevation) * Math.cos(az));
    },
    focusDistrict: (id, openPanel = true) => { closeAllOverlays();
      followC01 = false;
      updateFollowBtn();
      window.__lojaAutoSuppressUntil = performance.now() + 3000;
      window.__disarmLojaAutoEntry?.();
      const VIEWS = {
        notary:     { x: -18.0, z: -12.4, az:  3.14, dist:  7.2, el: 0.26 },
        bridge:     { x: 22, z: -14.6, az: 3.14, dist: 7.5, el: 0.26 },
        mining:     { x: -22, z: 14.6, az: 3.14, dist: 7.5, el: 0.26 },
        plots:      { x: -18.0, z:  12.4, az:  3.14, dist:  7.2, el: 0.26 },
        brokerage:  { x: 14.6, z: -18, az: -1.57, dist: 7.5, el: 0.26 },
        x402:       { x:  18.0, z: -12.4, az:  3.14, dist:  7.2, el: 0.26 },
        solana:     { x: -14.4, z: -18.0, az:  1.57, dist:  7.2, el: 0.26 },
        startup:    { x:  35.6, z:  18.0, az: -1.57, dist:  7.2, el: 0.26 },
        auction:    { x: -14.6, z: 18, az: 1.57, dist: 7.5, el: 0.26 },
        home:       { x: -14.6, z: 22, az: 1.57, dist: 7.5, el: 0.26 },
        agents:     { x: 14.6, z: -20.0, az: -1.57, dist: 7.2, el: 0.26 },
        ledger:     { x: 14.6, z: -22, az: -1.57, dist: 7.5, el: 0.26 },
        watchtower: { x: -22, z: -14.6, az: 3.14, dist: 7.5, el: 0.26 },
      };
      const v = VIEWS[id];
      const t = DISTRICT_TRIGGERS.find((d) => d.id === id);
      if (v) {
        playerPos.set(v.x, 1.05, v.z);
        if (playerBody) playerBody.setNextKinematicTranslation({ x: v.x, y: 0.9, z: v.z });
        camAzimuth = v.az;
        camDist = v.dist;
        camElevation = v.el; camera.position.set(v.x+v.dist*Math.cos(v.el)*Math.sin(v.az),1.25+v.dist*Math.sin(v.el),v.z+v.dist*Math.cos(v.el)*Math.cos(v.az));
      } else if (t) {
        playerPos.set(t.pos.x, 1.05, t.pos.z);
        if (playerBody) playerBody.setNextKinematicTranslation({ x: t.pos.x, y: 0.9, z: t.pos.z });
        camDist = 11.5;
        camElevation = 0.30;
      }
      if (openPanel && id !== "agents") openDistrict(id);
    },
    openShop,
    openVault,
    openDistrict,
  };
}

bootPlayableCity();

let _predios = null;
const _raio = new THREE.Raycaster(), _dir = new THREE.Vector3();
function conwayAjustes(scene, alvo, camera) {
  if (!_predios) {
    _predios = [];
    const placas = [], caixa = new THREE.Box3(), t = new THREE.Vector3();
    scene.updateMatrixWorld(true);
    scene.traverse(o => {
      if (!o.isMesh || o.isSkinnedMesh) return;
      if (o.geometry.type === "PlaneGeometry" && o.material.side === THREE.DoubleSide && o.material.map?.isCanvasTexture) placas.push(o);
      caixa.setFromObject(o).getSize(t);
      if (t.y > 4 && t.x > 1.5 && t.z > 1.5 && t.x < 60 && t.z < 60) _predios.push(o);
    });
    for (const m of placas) {
      m.material.side = THREE.FrontSide;
      const verso = new THREE.Mesh(m.geometry, m.material);
      verso.rotation.y = Math.PI;
      m.add(verso);
    }
  }
  _dir.subVectors(camera.position, alvo);
  const d = _dir.length();
  _raio.set(alvo, _dir.normalize());
  _raio.far = d + 0.3;
  const bate = _raio.intersectObjects(_predios, false)[0];
  if (bate) camera.position.copy(alvo).addScaledVector(_dir, Math.max(bate.distance - 0.3, 0.8));
}

function conwayTextura(w, h, pintar) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  pintar(c.getContext("2d"));
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.anisotropy = 4;
  return t;
}

function conwayFachada(parede, detalhe) {
  const seed = parede.length * 17 + detalhe.length * 31;
  const rnd = (i) => { const x = Math.sin(seed + i * 127.1) * 43758.5453; return x - Math.floor(x); };
  const pintar = (luz) => (g) => {
    const grad = g.createLinearGradient(0, 0, 256, 256);
    grad.addColorStop(0, luz ? "#000" : "#0b1224");
    grad.addColorStop(0.55, luz ? "#000" : parede);
    grad.addColorStop(1, luz ? "#000" : "#070d1d");
    g.fillStyle = grad; g.fillRect(0, 0, 256, 256);
    if (!luz) {
      g.strokeStyle = "rgba(148,163,184,.16)"; g.lineWidth = 1;
      for (let x = 0; x <= 256; x += 32) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, 256); g.stroke(); }
      for (let y = 0; y <= 256; y += 64) { g.beginPath(); g.moveTo(0, y); g.lineTo(256, y); g.stroke(); }
    }
    for (let i = 0; i < 16; i++) {
      const x = (i % 4) * 64 + 11, y = Math.floor(i / 4) * 64 + 9;
      const acesa = rnd(i) > 0.64;
      const quente = rnd(i + 40) > 0.22;
      if (!luz) {
        g.fillStyle = "#050914"; g.fillRect(x - 4, y - 4, 50, 54);
        g.fillStyle = "rgba(203,213,225,.55)"; g.fillRect(x - 6, y + 49, 54, 3);
        g.fillStyle = "rgba(15,23,42,.9)"; g.fillRect(x - 7, y + 42, 56, 7);
        g.strokeStyle = "rgba(125,211,252,.35)"; g.strokeRect(x - 7, y + 34, 56, 12);
      }
      const wg = g.createLinearGradient(x, y, x + 42, y + 46);
      if (acesa && quente) { wg.addColorStop(0, "#fff3c4"); wg.addColorStop(0.55, "#d97706"); wg.addColorStop(1, "#92400e"); }
      else if (acesa) { wg.addColorStop(0, "#e0f2fe"); wg.addColorStop(1, "#0369a1"); }
      else { wg.addColorStop(0, luz ? "#000" : "#1e3a5f"); wg.addColorStop(1, luz ? "#000" : "#0f172a"); }
      g.fillStyle = luz && !acesa ? "#000" : wg; g.fillRect(x, y, 42, 46);
      if (!luz && acesa) {
        g.fillStyle = "rgba(69,26,3,.45)";
        if (rnd(i + 80) > 0.5) g.fillRect(x, y, 9, 46); else g.fillRect(x + 33, y, 9, 46);
        g.fillStyle = "rgba(255,255,255,.20)"; g.beginPath();
        g.moveTo(x + 5, y + 46); g.lineTo(x + 24, y); g.lineTo(x + 33, y); g.lineTo(x + 14, y + 46); g.fill();
      }
      g.fillStyle = luz ? "#000" : "#0b1224";
      g.fillRect(x + 20, y, 2, 46); g.fillRect(x, y + 22, 42, 2);
    }
    if (!luz) { g.fillStyle = detalhe; g.globalAlpha = 0.85; g.fillRect(0, 0, 3, 256); g.fillRect(253, 0, 3, 256); g.globalAlpha = 1; }
  };
  return new THREE.MeshStandardMaterial({
    map: conwayTextura(512, 512, pintar(false)),
    emissive: 0xffffff, emissiveMap: conwayTextura(512, 512, pintar(true)),
    emissiveIntensity: 0.62, roughness: 0.42, metalness: 0.42,
  });
}

function conwayLoja(cor) {
  return new THREE.MeshBasicMaterial({ map: conwayTextura(512, 256, (g) => {
    g.fillStyle = "#090f1e"; g.fillRect(0, 0, 512, 256);
    const grad = g.createLinearGradient(0, 40, 0, 256);
    grad.addColorStop(0, "#f5c66b"); grad.addColorStop(0.45, "#9a5a18"); grad.addColorStop(1, "#451a03");
    g.fillStyle = grad; g.fillRect(18, 58, 330, 180);
    g.fillStyle = "rgba(69,26,3,.42)";
    for (let s = 0; s < 3; s++) { g.fillRect(38, 105 + s * 42, 285, 7); for (let i = 0; i < 7; i++) g.fillRect(48 + i * 40, 82 + s * 42, 18, 23); }
    g.fillStyle = "rgba(255,255,255,.9)";
    for (let i = 0; i < 5; i++) { g.beginPath(); g.arc(58 + i * 66, 76, 6, 0, 7); g.fill(); g.fillRect(57 + i * 66, 58, 2, 13); }
    g.fillStyle = "rgba(15,23,42,.88)"; g.fillRect(70, 190, 210, 48);
    g.fillStyle = "#f59e0b"; g.fillRect(70, 190, 210, 6);
    g.fillStyle = "#78350f"; g.fillRect(366, 58, 118, 180);
    g.fillStyle = "#fbbf24"; g.fillRect(382, 76, 86, 118);
    g.fillStyle = "#451a03"; g.fillRect(421, 76, 5, 162);
    g.fillStyle = "#111827";
    for (let x = 18; x <= 348; x += 82) g.fillRect(x, 58, 6, 180);
    g.fillStyle = cor; g.fillRect(14, 24, 484, 12);
    g.fillStyle = "rgba(255,255,255,.16)"; g.beginPath();
    g.moveTo(40, 238); g.lineTo(170, 58); g.lineTo(215, 58); g.lineTo(85, 238); g.fill();
  }) });
}

// repete a textura conforme o tamanho; o topo e o fundo usam um ponto da parede
function conwayLadrilhar(geo, w, h, d, tx, ty) {
  const uv = geo.attributes.uv;
  for (let i = 0; i < 24; i++) {
    const face = Math.floor(i / 4);
    if (face === 2 || face === 3) { uv.setXY(i, 0.01, 0.01); continue; }
    uv.setXY(i,
      uv.getX(i) * Math.max(1, Math.round((face < 2 ? d : w) / tx)),
      uv.getY(i) * (ty ? Math.max(1, Math.round(h / ty)) : 1));
  }
  return geo;
}

let _paredes = null, _rever = 0;
const _antes = new WeakMap(), _feixe = new THREE.Raycaster(), _o = new THREE.Vector3(), _d = new THREE.Vector3();
function conwayParede(scene, pos, ignorar, body) {
  if (!_paredes) {
    _paredes = [];
    const c = new THREE.Box3();
    scene.updateMatrixWorld(true);
    (function ver(o) {
      if (!o.visible || ignorar.includes(o) || o.isSkinnedMesh) return;
      if (o.isMesh && (o.name !== "PortaCidade" && (!o.material.transparent || o.name === "MintVerdictWindow"))) {
        c.setFromObject(o);
        if (c.min.y < 1 && c.max.y > 1.2) { o.userData._cx = (c.min.x + c.max.x) / 2; o.userData._cz = (c.min.z + c.max.z) / 2; o.userData._cr = Math.hypot(c.max.x - c.min.x, c.max.z - c.min.z) / 2; _paredes.push(o); } // CEL20_PAREDE
      }
      o.children.forEach(ver);
    })(scene);
  }
  const p = _antes.get(pos);
  if (!p) { _antes.set(pos, { x: pos.x, z: pos.z }); return; }
  const livre = (x, z) => {
    const dx = x - p.x, dz = z - p.z, n = Math.hypot(dx, dz);
    if (n < 0.001 || n > 2) return true;
    _d.set(dx / n, 0, dz / n);
    _feixe.far = n + 0.45;
    return [-0.3, 0, 0.3].every((l) => {
      _o.set(p.x - _d.z * l, 0.9, p.z + _d.x * l);
      _feixe.set(_o, _d);
      const perto = _paredes.filter((o) => Math.hypot(o.userData._cx - p.x, o.userData._cz - p.z) < o.userData._cr + 2); return _feixe.intersectObjects(perto, false).length === 0;
    });
  };
  if (!livre(pos.x, pos.z)) {
    if (livre(pos.x, p.z)) pos.z = p.z;
    else if (livre(p.x, pos.z)) pos.x = p.x;
    else { pos.x = p.x; pos.z = p.z; }
    if (body) body.setNextKinematicTranslation({ x: pos.x, y: 0.9, z: pos.z });
  }
  p.x = pos.x; p.z = pos.z;
}



































