import * as THREE from "three";
import { buildCitizenBotAvatar } from "/city/js/citizen_avatar.js?v=20261218080403";

export function entrarSalaPublica(tipo) {
  if (window.__salaPublicaAberta) return;
  window.__salaPublicaAberta = true;
  try { history.replaceState(null, "", "/city#room=" + encodeURIComponent(tipo)); } catch (_e) {}

  const infos = {
    auction: ["CONWAY AUCTION", "LOTS · BILLBOARDS · BIDS", 0xf59e0b],
    brokerage: ["CONWAY BROKERAGE", "MARKET · DATA · X402", 0x22d3ee],
    mining: ["MINING POWER STATION", "MONERO · P2POOL · CITY ENERGY", 0xfb923c],
    home: ["CONWAY-01 HOME", "RADIO · STUDIO · GUIDE", 0xa855f7],
    ledger: ["LIVE LEDGER", "TRANSACTIONS · PROOF · VAULT", 0x22c55e],
    watchtower: ["WATCHTOWER", "TELEMETRY · SECURITY · CITY", 0x38bdf8],
    bridge: ["LIGHTNING BRIDGE", "RECEIVING · VERIFIED PAYMENTS", 0xfacc15],
    plots: ["STORE PLOTS", "12 LOTS · SHOPS · OWNERS", 0x86efac],
  };
  const info = infos[tipo] || infos.brokerage;

  const tela = document.createElement("div");
  tela.style.cssText = "position:fixed;inset:0;z-index:2147483002;background:#05060a;opacity:0;transition:opacity .5s ease";
  document.body.appendChild(tela); requestAnimationFrame(() => { tela.style.opacity = "1"; });
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  renderer.setSize(innerWidth, innerHeight);
  tela.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x07080d);
  const camera = new THREE.PerspectiveCamera(innerWidth < innerHeight ? 70 : 55, innerWidth / innerHeight, 0.1, 60);
  camera.position.set(0, 3.4, 11.5);
  camera.lookAt(0, 1.4, -3);

  const box = (w, h, d, c, x, y, z) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial({ color: c, roughness: 0.55, metalness: 0.35 }));
    m.position.set(x, y, z);
    scene.add(m);
    return m;
  };
  box(14, 0.1, 14, 0x11131a, 0, -0.05, 1);
  box(14, 0.1, 14, 0x0c0d12, 0, 4.6, 1);
  box(14, 4.6, 0.2, 0x1c2028, 0, 2.3, -5.1);
  box(14, 4.6, 0.2, 0x1c2028, 0, 2.3, 8.1);
  box(0.2, 4.6, 14, 0x1c2028, -7.1, 2.3, 1);
  box(0.2, 4.6, 14, 0x1c2028, 7.1, 2.3, 1);

  if (["mining", "brokerage", "auction", "home", "ledger", "watchtower", "bridge", "plots"].includes(tipo)) {
    const tl = new THREE.TextureLoader();
    const parede = (url, w, h, x, y, z, ry = 0, rx = 0) =>
      tl.load(url, (t) => {
        t.colorSpace = THREE.SRGBColorSpace;
        const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: t }));
        m.position.set(x, y, z);
        m.rotation.set(rx, ry, 0);
        scene.add(m);
      });
    parede(`/static/city/assets/${tipo}_chao.webp`, 14, 14, 0, 0.03, 1, 0, -Math.PI / 2);
    parede(`/static/city/assets/${tipo}_fundo.webp`, 14, 4.6, 0, 2.3, -4.96);
    parede(`/static/city/assets/${tipo}_esquerda.webp`, 14, 4.6, -6.96, 2.3, 1, Math.PI / 2);
    parede(`/static/city/assets/${tipo}_direita.webp`, 14, 4.6, 6.96, 2.3, 1, -Math.PI / 2);
  }

  scene.add(new THREE.HemisphereLight(0xffe0bd, 0x2a1a12, 1.6));
  for (const [x, z] of [[-4, 2], [4, 2], [0, -2]]) {
    const l = new THREE.PointLight(0xffb060, 28, 14, 2);
    l.position.set(x, 3.4, z);
    scene.add(l);
  }

  const cv = document.createElement("canvas");
  cv.width = 1024; cv.height = 256;
  const ctx = cv.getContext("2d");
  ctx.fillStyle = "#020617"; ctx.fillRect(0, 0, 1024, 256);
  ctx.strokeStyle = "#" + info[2].toString(16).padStart(6, "0"); ctx.lineWidth = 10; ctx.strokeRect(8, 8, 1008, 240);
  ctx.fillStyle = "#fff"; ctx.textAlign = "center"; ctx.font = "bold 76px Arial"; ctx.fillText(info[0], 512, 110);
  ctx.font = "42px Arial"; ctx.fillText(info[1], 512, 190);
  const sign = new THREE.Mesh(new THREE.PlaneGeometry(7, 1.75), new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(cv) }));
  sign.position.set(0, 3.65, -4.92);
  scene.add(sign);

  // Textured counter + accent trim
  box(6.4, 1.1, 1.2, 0x1e293b, 0, 0.55, -2.7);
  const trim = new THREE.Mesh(new THREE.BoxGeometry(6.44, 0.08, 1.24), new THREE.MeshBasicMaterial({ color: info[2] }));
  trim.position.set(0, 1.12, -2.7);
  scene.add(trim);

  const robo = buildCitizenBotAvatar({ form: "citizen", scale: 1.45 });
  robo.group.position.set(1.8, 0, -3.9); scene.add(robo.group);
  const eu = buildCitizenBotAvatar({ form: "hologram", scale: 1.62 });
  eu.group.position.set(0, 0, 7); eu.group.rotation.y = Math.PI; scene.add(eu.group);
  const guia = buildCitizenBotAvatar({ form: "citizen", scale: 1.5 });
  guia.group.position.set(1.6, 0, 6); guia.group.rotation.y = Math.PI; scene.add(guia.group);

  // Live TV / Screen for Home (Radio Studio) and Live Ledger Wall
  const extraTimers = [];
  if (tipo === "home") {
    const tvc = document.createElement("canvas"); tvc.width = 768; tvc.height = 384;
    const tg = tvc.getContext("2d");
    const tvTex = new THREE.CanvasTexture(tvc); tvTex.colorSpace = THREE.SRGBColorSpace;
    const tvMesh = new THREE.Mesh(new THREE.PlaneGeometry(4.8, 2.4), new THREE.MeshBasicMaterial({ map: tvTex }));
    tvMesh.position.set(0, 2.15, -4.88);
    scene.add(tvMesh);
    let trackTitle = "Conway-01 City Radio (CC0 Stream)";
    let listeners = 0;
    fetch("/api/city/radio/nowplaying", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.now_playing?.title) trackTitle = d.now_playing.title;
        listeners = d?.listeners?.current ?? 0;
      })
      .catch(() => {});
    const drawTV = () => {
      const t = performance.now() * 0.004;
      tg.fillStyle = "#060b18"; tg.fillRect(0, 0, 768, 384);
      tg.strokeStyle = "#a855f7"; tg.lineWidth = 8; tg.strokeRect(8, 8, 752, 368);
      tg.fillStyle = "#14f195"; tg.font = "900 32px system-ui"; tg.textAlign = "left";
      tg.fillText("ON AIR · CONWAY-01 RADIO", 36, 62);
      tg.fillStyle = "#f8fafc"; tg.font = "700 28px system-ui";
      tg.fillText(String(trackTitle).slice(0, 38), 36, 114);
      tg.fillStyle = "#94a3b8"; tg.font = "600 22px monospace";
      tg.fillText(`${listeners} listening · CC0 Public Domain`, 36, 152);
      for (let i = 0; i < 20; i++) {
        const bh = 24 + Math.abs(Math.sin(t + i * 0.45)) * 115;
        tg.fillStyle = i % 2 === 0 ? "#a855f7" : "#38bdf8";
        tg.fillRect(36 + i * 35, 344 - bh, 24, bh);
      }
      tvTex.needsUpdate = true;
    };
    drawTV();
    extraTimers.push(setInterval(drawTV, 150));
  } else if (tipo === "ledger") {
    const lc = document.createElement("canvas"); lc.width = 960; lc.height = 480;
    const lg = lc.getContext("2d");
    const lTex = new THREE.CanvasTexture(lc); lTex.colorSpace = THREE.SRGBColorSpace;
    const lMesh = new THREE.Mesh(new THREE.PlaneGeometry(5.8, 2.5), new THREE.MeshBasicMaterial({ map: lTex }));
    lMesh.position.set(0, 2.15, -4.88);
    scene.add(lMesh);
    const drawLedger = (rows) => {
      lg.fillStyle = "#040a16"; lg.fillRect(0, 0, 960, 480);
      lg.strokeStyle = "#22c55e"; lg.lineWidth = 8; lg.strokeRect(8, 8, 944, 464);
      lg.fillStyle = "#22c55e"; lg.font = "900 34px system-ui"; lg.textAlign = "left";
      lg.fillText("LIVE LEDGER · VERIFIED ON-CHAIN FACTS", 34, 58);
      lg.fillStyle = "#e2e8f0"; lg.font = "600 22px monospace";
      rows.slice(0, 8).forEach((line, idx) => {
        lg.fillText(line.slice(0, 68), 34, 112 + idx * 42);
      });
      lTex.needsUpdate = true;
    };
    drawLedger(["Loading live /api/facts & /api/cartorio/ledger..."]);
    Promise.all([
      fetch("/api/facts", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("/api/cartorio/ledger", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]).then(([f, c]) => {
      const rev = f?.revenue || {};
      const lines = [
        `Paid x402 Orders: ${rev.paid_orders_count ?? 0} (${Number(rev.accumulated_revenue_usdc ?? 0).toFixed(2)} USDC)`,
        `Mint Verdict Agent: 0.01 USDC | Human: 0.50 USDC`,
        `Vault Split: 30% LP / 70% Operations (Solscan Verified)`,
        `Digital Notary Records: ${c?.total_records ?? (c?.records || []).length ?? 0} (PASSPORT OPEN)`,
      ];
      (rev.recent_paid_orders || []).slice(0, 4).forEach((o) => {
        lines.push(`TX ${String(o.order_id || "").slice(0, 14)} · ${Number(o.price_usdc || 0).toFixed(2)} USDC · ${o.status || "VERIFIED"}`);
      });
      drawLedger(lines);
    });
  }

  const pc = document.createElement("canvas"); pc.width = 1024; pc.height = 200;
  const pg = pc.getContext("2d");
  pg.fillStyle = "rgba(4,12,20,0.9)"; pg.fillRect(0, 0, 1024, 200);
  pg.strokeStyle = "#7fe9ff"; pg.lineWidth = 8; pg.strokeRect(8, 8, 1008, 184);
  pg.fillStyle = "#bff6ff"; pg.font = "700 72px system-ui"; pg.textAlign = "center"; pg.textBaseline = "middle";
  pg.fillText(info[0], 512, 104);
  const prompt = new THREE.Mesh(new THREE.PlaneGeometry(3.4, 0.66), new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(pc), transparent: true }));
  prompt.position.set(0, 1.7, -2.2); prompt.visible = false; scene.add(prompt);

  if (tipo === "mining") {
    const hc = document.createElement("canvas"); hc.width = 768; hc.height = 1024; const h = hc.getContext("2d");
    h.fillStyle = "#111827"; h.fillRect(0, 0, 768, 1024); h.strokeStyle = "#fb923c"; h.lineWidth = 10; h.strokeRect(10, 10, 748, 1004);
    h.fillStyle = "#fb923c"; h.textAlign = "center"; h.font = "bold 62px Arial"; h.fillText("MONERO", 384, 90);
    h.fillStyle = "#fff"; h.font = "34px Arial";
    ["Private digital money", "Born 2014", "CPU mining for everyone", "RandomX keeps mining fair", "P2Pool: no central pool", "Conway mines, city gains energy", "Hashrate proves real work"].forEach((s, i) => h.fillText(s, 384, 190 + i * 105));
    const wall = new THREE.Mesh(new THREE.PlaneGeometry(3.2, 4.2), new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(hc) }));
    wall.position.set(-6.95, 2.3, 0); wall.rotation.y = Math.PI / 2; scene.add(wall);
  }

  const sair = document.createElement("button");
  sair.textContent = "\u2190 Exit";
  sair.style.cssText = "position:absolute;left:10px;top:10px;z-index:3;padding:10px 16px;border-radius:10px;background:#0a1220;color:#fff;border:1px solid #38bdf8;font:700 14px system-ui;cursor:pointer";
  tela.appendChild(sair);

  let onKeyDown, onKeyUp, onResize;
  sair.onclick = () => {
    renderer.setAnimationLoop(null);
    extraTimers.forEach((t) => clearInterval(t));
    removeEventListener("keydown", onKeyDown);
    removeEventListener("keyup", onKeyUp);
    removeEventListener("resize", onResize);
    renderer.dispose();
    renderer.forceContextLoss();
    tela.remove();
    window.__salaPublicaAberta = false;
    window.__salaReentryBlockUntil = performance.now() + 2500;
    try { history.replaceState(null, "", "/city"); } catch (_e) {}
  };

  onResize = () => {
    renderer.setSize(innerWidth, innerHeight);
    camera.aspect = innerWidth / innerHeight;
    camera.fov = innerWidth < innerHeight ? 70 : 55;
    camera.updateProjectionMatrix();
  };

  let tingido = 0, tingidoT = 0;
  const tingir = (grupo, casca, junta) =>
    grupo.traverse((o) => {
      if (!o.isMesh || !o.material) return;
      const papel = o.userData && o.userData.role;
      if (papel === "eye" || papel === "visor") return;
      const m = o.material.clone(), cor = papel === "joint" ? junta : casca;
      if (m.color) m.color.setHex(cor);
      if (m.emissive) { m.emissive.setHex(cor); m.emissiveIntensity = 0.12; }
      m.metalness = 0.5; m.roughness = 0.25; m.transparent = false; m.opacity = 1;
      o.material = m;
    });

  const servicos = {
    auction: "Lots · Billboards · Bids",
    brokerage: "Market · Data · x402",
    mining: "Worker · Hashrate · P2Pool",
    home: "Radio Studio · CC0 · Guide",
    ledger: "Transactions · Proof · Vault",
    watchtower: "Telemetry · Security · City",
    bridge: "Lightning · Receiving · Verified",
    plots: "12 Lots · Shops · Owners",
  };
  const painel = document.createElement("div");
  painel.style.cssText = "position:absolute;left:50%;bottom:24px;transform:translateX(-50%);z-index:4;display:none;padding:14px 20px;border-radius:14px;background:rgba(4,12,20,.94);border:1px solid #7fe9ff;color:#fff;font:700 18px system-ui;cursor:pointer";
  painel.textContent = info[0] + " — " + servicos[tipo] + " ↗";
  painel.onclick = () => {
    if (tipo === "home") {
      sair.click();
      window.__CONWAY_CITY__?.openRadioStudio?.();
      return;
    }
    const links = { mining: "/mine-to-own", plots: "/plots", auction: "/plots", brokerage: "/facts", ledger: "/facts", bridge: "/facts", watchtower: "/facts" };
    if (links[tipo]) window.open(links[tipo], "_blank", "noopener");
  };
  tela.appendChild(painel);

  const teclas = new Set();
  let alvo = null;
  onKeyDown = (e) => {
    if (e.key === "Escape" && window.__salaPublicaAberta) { sair.click(); return; }
    teclas.add(e.key.toLowerCase());
  };
  onKeyUp = (e) => { teclas.delete(e.key.toLowerCase()); };
  addEventListener("keydown", onKeyDown);
  addEventListener("keyup", onKeyUp);
  addEventListener("resize", onResize);

  renderer.domElement.addEventListener("pointerup", (e) => {
    const r = new THREE.Raycaster();
    r.setFromCamera(new THREE.Vector2((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1), camera);
    alvo = r.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), new THREE.Vector3());
  });

  let antes = performance.now();
  const moverSala = (agora) => {
    const dt = Math.min(0.05, Math.max(0.001, (agora - antes) / 1000));
    antes = agora;
    const pos = eu.group.position;
    let dx = (teclas.has("d") || teclas.has("arrowright") ? 1 : 0) - (teclas.has("a") || teclas.has("arrowleft") ? 1 : 0);
    let dz = (teclas.has("s") || teclas.has("arrowdown") ? 1 : 0) - (teclas.has("w") || teclas.has("arrowup") ? 1 : 0);
    if (dx || dz) alvo = null;
    else if (alvo && Math.hypot(alvo.x - pos.x, alvo.z - pos.z) > 0.15) { dx = alvo.x - pos.x; dz = alvo.z - pos.z; }
    const n = Math.hypot(dx, dz), v = n ? 2.4 : 0;
    if (n) {
      pos.x += (dx / n) * v * dt; pos.z += (dz / n) * v * dt;
      pos.x = Math.max(-6.1, Math.min(6.1, pos.x));
      pos.z = Math.max(-4.4, Math.min(7.8, pos.z));
      if (pos.z < -1.55 && Math.abs(pos.x) < 3.75) pos.z = -1.55;
      eu.group.rotation.y = Math.atan2(dx, dz);
    }
    eu.updateAnimation(v, dt);
    robo.group.rotation.y = Math.atan2(pos.x - robo.group.position.x, pos.z - robo.group.position.z) * 0.4;
    robo.updateAnimation(0, dt);
    const g = guia.group.position, gx = 2.4 - g.x, gz = -0.6 - g.z, gd = Math.hypot(gx, gz);
    let gv = 0;
    if (agora > 1000 && gd > 0.15) { gv = 1.8; g.x += (gx / gd) * gv * dt; g.z += (gz / gd) * gv * dt; guia.group.rotation.y = Math.atan2(gx, gz); }
    else guia.group.rotation.y = Math.atan2(pos.x - g.x, pos.z - g.z);
    guia.updateAnimation(gv, dt);
    if (tingido < 1) {
      tingidoT += dt;
      if (tingidoT > 1) {
        tingidoT = 0;
        let temPele = false;
        robo.group.traverse((o) => { if (o.userData && o.userData.role) temPele = true; });
        if (temPele) { tingido = 1; tingir(robo.group, info[2], 0x7a4bf0); }
      }
    }
    prompt.visible = pos.z < 0.2 && Math.abs(pos.x) < 3.6;
    painel.style.display = prompt.visible ? "block" : "none";
    camera.position.lerp(
      new THREE.Vector3(Math.max(-6.4, Math.min(6.4, pos.x * 0.7)), 2.7, Math.max(-4.5, Math.min(7.8, pos.z + (innerWidth < innerHeight ? 6.2 : 4.6)))),
      1 - Math.pow(0.001, dt)
    );
    camera.lookAt(pos.x * 0.7, 1.3, pos.z - 3);
    renderer.render(scene, camera);
  };
  renderer.setAnimationLoop(moverSala);
}

