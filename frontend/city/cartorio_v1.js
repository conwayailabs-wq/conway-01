import * as THREE from "three";
import { buildCitizenBotAvatar } from "/city/js/citizen_avatar.js?v=20261218080403";

// Servico oficial do balcao. Vazio ate voce decidir o destino (ex.: "/plots").
// Vazio = o balcao so mostra dados reais do Cartorio, sem cobrar nada.
const SERVICO_OFICIAL = "/#cartorio";

const linkOk = (u) => /^(https:\/\/|\/(?!\/))/.test(u || "");
const el = (tag, css, texto, pai) => {
  const e = document.createElement(tag);
  e.style.cssText = css;
  e.textContent = texto || "";
  if (pai) pai.appendChild(e);
  return e;
};
const tex = (w, h, desenhar) => {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  desenhar(c.getContext("2d"), w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
};
const estilo = "padding:12px 18px;margin:5px;border-radius:999px;border:2px solid #7fe9ff;background:#0a1220;color:#fff;font:700 15px system-ui";

// obstaculos do interior: [x0, x1, z0, z1]
const CAIXAS = [[-3.3, 3.3, -3.4, -2.0]];
function fora(p, r) {
  for (const [x0, x1, z0, z1] of CAIXAS) {
    const e = p.x - (x0 - r), d = x1 + r - p.x, n = p.z - (z0 - r), f = z1 + r - p.z;
    const m = Math.min(e, d, n, f);
    if (m <= 0) continue;
    if (m === e) p.x = x0 - r; else if (m === d) p.x = x1 + r; else if (m === n) p.z = z0 - r; else p.z = z1 + r;
  }
}
function limitar(p, r, xmax, zmin, zmax) {
  p.x = THREE.MathUtils.clamp(p.x, -xmax, xmax);
  p.z = THREE.MathUtils.clamp(p.z, zmin, zmax);
  fora(p, r);
}

// ---- dados reais (somente leitura) ----
async function ler(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}
function resumo(dado, pai) {
  const linha = (t) => el("div", "padding:3px 0;border-bottom:1px solid #1d2a44;word-break:break-all", t, pai);
  const js = (x) => { try { return JSON.stringify(x).slice(0, 160); } catch { return String(x); } };
  if (dado === null || typeof dado !== "object") { linha(String(dado)); return; }
  if (Array.isArray(dado)) { linha("total: " + dado.length); dado.slice(-5).reverse().forEach((x) => linha(js(x))); return; }
  let n = 0;
  for (const [k, v] of Object.entries(dado)) {
    if (n++ >= 14) break;
    if (Array.isArray(v)) { linha(k + ": " + v.length + " itens"); v.slice(-3).reverse().forEach((x) => linha("  " + js(x))); }
    else if (v && typeof v === "object") linha(k + ": " + js(v));
    else linha(k + ": " + v);
  }
  if (!n) linha("(vazio)");
}
function abrirPainel(tela, aoFechar) {
  const fundo = el("div", "position:absolute;inset:0;z-index:5;overflow:auto;padding:16px;background:rgba(3,6,14,.93);color:#dbe7ff;font:14px system-ui", "", tela);
  const caixa = el("div", "max-width:560px;margin:0 auto", "", fundo);
  const topo = el("div", "display:flex;flex-wrap:wrap;margin-bottom:10px", "", caixa);
  const fechar = () => { fundo.remove(); if (typeof c01Wave !== "undefined") c01Wave.remove(); aoFechar(); };
  el("button", estilo, "\u2190 Back", topo).onclick = fechar;
  if (linkOk(SERVICO_OFICIAL)) {
    el("button", estilo, "Open official service", topo).onclick = () => {
      console.info("cartorio: servico oficial aberto");
      window.open(SERVICO_OFICIAL, "_blank", "noopener");
    };
  }
  el("button", estilo, "Earn by Mining", topo).onclick = () => window.open("/mine-to-own", "_blank", "noopener");
  el("button", estilo, "Earn by x402 Work", topo).onclick = () => window.open("/#services", "_blank", "noopener");  el("div", "color:#8aa0c8;margin-bottom:8px", "Somente leitura. Nada \u00e9 cobrado nesta tela.", caixa);
  const c01Wave = document.createElement("div");
  c01Wave.style.cssText = "position:fixed;right:408px;top:132px;width:130px;z-index:2147483646;pointer-events:none;opacity:0;transform:translateX(55px) rotate(4deg);transition:opacity .25s,transform .35s;filter:drop-shadow(0 18px 28px rgba(0,0,0,.65))";
  c01Wave.innerHTML = '<img src="/static/city/assets/mascot/conway_c01_wave.gif" alt="Conway-01" style="width:100%;display:block">';
  document.body.appendChild(c01Wave);
  const showC01Wave = () => {
    c01Wave.style.right = window.innerWidth > 900 ? "408px" : "12px";
    c01Wave.style.top = window.innerWidth > 900 ? "132px" : "auto";
    c01Wave.style.bottom = window.innerWidth > 900 ? "auto" : "18px";
    c01Wave.style.opacity = "1";
    c01Wave.style.transform = "translateX(0) rotate(0deg)";
  };
  const hideC01Wave = () => {
    c01Wave.style.opacity = "0";
    c01Wave.style.transform = "translateX(55px) rotate(4deg)";
  };  el("h3", "color:#bff6ff;margin:18px 0 6px", "Claim Passport by x402 Work", caixa);
  el("div", "color:#8aa0c8;margin-bottom:8px", "One paid x402 work order from your wallet earns one Passport. Sign only the claim message; no funds move.", caixa);
  const agentName = el("input", "width:100%;box-sizing:border-box;padding:12px;border-radius:10px;border:1px solid #7fe9ff;background:#0a1220;color:#fff;font-size:16px", "", caixa);
  agentName.placeholder = "Agent name";
  const claimOut = el("div", "margin-top:10px;font:13px ui-monospace,monospace;word-break:break-all", "", caixa);
  el("button", estilo, "Connect, Sign and Claim", caixa).onclick = async () => {
    try {
      const provider = window.phantom?.solana || window.solana;
      if (!provider?.connect || !provider?.signMessage) throw new Error("Phantom wallet not found");
      claimOut.textContent = "connecting wallet...";
      const connected = await provider.connect();
      const pubkey = (connected.publicKey || provider.publicKey).toString();
      const ts = Math.floor(Date.now() / 1000);
      const message = new TextEncoder().encode(`conway-x402-passport-claim|${pubkey}|${ts}`);
      showC01Wave(); const signed = await provider.signMessage(message, "utf8"); hideC01Wave();
      const signature = btoa(String.fromCharCode(...signed.signature));
      claimOut.textContent = "verifying paid x402 order...";
      const response = await fetch("/api/city/x402/claim-passport", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ solana_pubkey: pubkey, agent_name: agentName.value.trim(), ts, signature }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || data.error || data.status || ("HTTP " + response.status));
      claimOut.textContent = `${data.status}: ${data.passport_id} (${data.badge})`;
    } catch (error) {
      hideC01Wave(); claimOut.textContent = "Claim failed: " + error.message;
    }
  };  el("h3", "color:#bff6ff;margin:18px 0 6px", "Buy Passport with Phantom", caixa);
  el("div", "color:#8aa0c8;margin-bottom:8px", "10.00 USDC card balance + 0.50 USDC issuance fee. The fee enters the Notary Vault split: 30% liquidity / 70% operations.", caixa);
  const buyOut = el("div", "margin-top:10px;font:13px ui-monospace,monospace;word-break:break-all", "", caixa);
  el("button", estilo, "Buy with Phantom — 10.50 USDC", caixa).onclick = async () => {
    try {
      const provider = window.phantom?.solana || window.solana;
      if (!provider?.connect || !provider?.signAndSendTransaction) throw new Error("Phantom wallet not found");
      if (!window.solanaWeb3) {
        buyOut.textContent = "loading Solana library...";
        await new Promise((resolve, reject) => {
          const script = document.createElement("script");
          script.src = "https://unpkg.com/@solana/web3.js@1.95.3/lib/index.iife.min.js";
          script.onload = resolve;
          script.onerror = () => reject(new Error("Solana library failed to load"));
          document.head.appendChild(script);
        });
      }
      const web3 = window.solanaWeb3;
      buyOut.textContent = "connecting wallet...";
      const connected = await provider.connect();
      const from = new web3.PublicKey((connected.publicKey || provider.publicKey).toString());
      const agentId = agentName.value.trim() || `agent_${from.toString().slice(0, 10)}`;
      buyOut.textContent = "creating Passport order...";
      const orderResponse = await fetch("/api/x402/cards/native/order", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ amount_usd: 10, agent_id: agentId, currency: "USDC" }),
      });
      const order = await orderResponse.json().catch(() => ({}));
      if (!orderResponse.ok || !order.order_id || !order.pay_to) throw new Error(order.detail || order.error || "order failed");
      const usdcMint = new web3.PublicKey("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v");
      const tokenProg = new web3.PublicKey("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA");
      const ataProg = new web3.PublicKey("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL");
      const memoProg = new web3.PublicKey("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr");
      const to = new web3.PublicKey(order.pay_to);
      const [fromAta] = web3.PublicKey.findProgramAddressSync([from.toBytes(), tokenProg.toBytes(), usdcMint.toBytes()], ataProg);
      const [toAta] = web3.PublicKey.findProgramAddressSync([to.toBytes(), tokenProg.toBytes(), usdcMint.toBytes()], ataProg);
      const ixData = new Uint8Array(10);
      ixData[0] = 12;
      new DataView(ixData.buffer).setBigUint64(1, BigInt(Math.round(Number(order.total_usdc) * 1000000)), true);
      ixData[9] = 6;
      const tx = new web3.Transaction().add(
        new web3.TransactionInstruction({
          programId: tokenProg,
          keys: [
            { pubkey: fromAta, isSigner: false, isWritable: true },
            { pubkey: usdcMint, isSigner: false, isWritable: false },
            { pubkey: toAta, isSigner: false, isWritable: true },
            { pubkey: from, isSigner: true, isWritable: false },
          ],
          data: ixData,
        }),
        new web3.TransactionInstruction({
          programId: memoProg,
          keys: [{ pubkey: from, isSigner: true, isWritable: false }],
          data: new TextEncoder().encode(order.memo || order.order_id),
        }),
      );
      const bh = await fetch("/api/rpc/blockhash").then((r) => r.json());
      tx.recentBlockhash = bh.blockhash;
      tx.feePayer = from;
      buyOut.textContent = `confirm ${Number(order.total_usdc).toFixed(2)} USDC in Phantom...`;
      showC01Wave(); const sent = await provider.signAndSendTransaction(tx); hideC01Wave();
      const signature = sent.signature || sent;
      buyOut.textContent = "payment sent; waiting for finality...";
      for (let i = 0; i < 24; i++) {
        await new Promise((resolve) => setTimeout(resolve, 2500));
        const status = await fetch("/api/rpc/signature-status?signature=" + encodeURIComponent(signature), { cache: "no-store" }).then((r) => r.json()).catch(() => ({}));
        if (status.err) throw new Error("on-chain payment failed");
        if (status.confirmation_status === "finalized") break;
      }
      buyOut.textContent = "issuing Passport at the Notary...";
      const settleResponse = await fetch("/api/x402/cards/native/settle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          order_id: order.order_id,
          payment_signature: signature,
          amount_usd: 10,
          agent_id: agentId,
          solana_pubkey: from.toString(),
          memo: order.memo || order.order_id,
          currency: "USDC",
        }),
      });
      const settled = await settleResponse.json().catch(() => ({}));
      if (!settleResponse.ok) throw new Error(settled.detail || settled.error || settled.status || "issuance failed");
      buyOut.textContent = `${settled.status}: ${settled.passport_id} | Vault liquidity ${settled.vault_split?.liquidity_share_usdc ?? "pending"} USDC`;
    } catch (error) {
      hideC01Wave(); buyOut.textContent = "Buy failed: " + error.message;
    }
  };  el("h3", "color:#bff6ff;margin:14px 0 6px", "Livro-raz\u00e3o do Cart\u00f3rio (dados reais)", caixa);
  const ledger = el("div", "font:13px ui-monospace,monospace", "carregando...", caixa);
  ler("/api/cartorio/ledger").then((d) => { ledger.textContent = ""; resumo(d, ledger); }).catch((e) => { ledger.textContent = "Sem resposta da API: " + e.message; });
  el("h3", "color:#bff6ff;margin:18px 0 6px", "Verify Passport", caixa);
  const campo = el("input", "width:100%;box-sizing:border-box;padding:12px;border-radius:10px;border:1px solid #7fe9ff;background:#0a1220;color:#fff;font-size:16px", "", caixa);
  campo.placeholder = "ID do passaporte";
  const saida = el("div", "margin-top:10px;font:13px ui-monospace,monospace", "", caixa);
  el("button", estilo, "Verificar", caixa).onclick = () => {
    const id = campo.value.trim();
    saida.textContent = "";
    if (!/^[A-Za-z0-9_.:-]{3,80}$/.test(id)) { saida.textContent = "ID inv\u00e1lido."; return; }
    saida.textContent = "consultando...";
    ler("/api/cartorio/lookup/" + encodeURIComponent(id))
      .then((d) => { saida.textContent = ""; resumo(d, saida); })
      .catch((e) => { saida.textContent = "N\u00e3o encontrado ou sem resposta: " + e.message; });
  };
  return fechar;
}

export function entrarCartorio() {
  if (window.__cartorioAberto) return;
  window.__cartorioAberto = true;
  const retrato = innerWidth < innerHeight;
  const tela = el("div", "position:fixed;inset:0;z-index:2147483002;background:#05060a;touch-action:none", "", document.body);
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, retrato ? 1.25 : 1.5));
  renderer.setSize(innerWidth, innerHeight);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.92;
  tela.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x07080d);
  const camera = new THREE.PerspectiveCamera(retrato ? 70 : 55, innerWidth / innerHeight, 0.1, 60);

  const caixa = (w, h, d, cor, x, y, z, extra = {}) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial({ color: cor, roughness: 0.7, metalness: 0.3, ...extra }));
    m.position.set(x, y, z); scene.add(m); return m;
  };
  const brilho = (w, h, d, cor, x, y, z) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshBasicMaterial({ color: cor, toneMapped: false }));
    m.position.set(x, y, z); scene.add(m); return m;
  };
  const quadro = (w, h, pw, ph, desenhar, x, y, z, ry = 0) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: tex(pw, ph, desenhar), transparent: true, toneMapped: false }));
    m.position.set(x, y, z); m.rotation.y = ry; scene.add(m); return m;
  };
  const neon = (g, cor, b = 22) => { g.shadowColor = cor; g.shadowBlur = b; };
  const escudo = (g, cx, cy, s, cor) => {
    g.strokeStyle = cor; g.lineWidth = s * 0.07; neon(g, cor);
    g.beginPath(); g.moveTo(cx, cy - s); g.lineTo(cx + s * 0.8, cy - s * 0.6); g.lineTo(cx + s * 0.8, cy + s * 0.1);
    g.quadraticCurveTo(cx + s * 0.7, cy + s * 0.7, cx, cy + s); g.quadraticCurveTo(cx - s * 0.7, cy + s * 0.7, cx - s * 0.8, cy + s * 0.1);
    g.lineTo(cx - s * 0.8, cy - s * 0.6); g.closePath(); g.stroke();
    g.strokeRect(cx - s * 0.22, cy - s * 0.05, s * 0.44, s * 0.36);
    g.beginPath(); g.arc(cx, cy - s * 0.08, s * 0.16, Math.PI, 0); g.stroke();
  };

  // sala: piso, teto, paredes (com parede da frente para a camera nunca sair)
  caixa(14, 0.1, 14.2, 0x11131a, 0, -0.05, 2, { roughness: 0.3, metalness: 0.15 });
  caixa(14, 0.1, 14.2, 0x0c0d12, 0, 4.6, 2);
  caixa(14, 4.6, 0.2, 0x1c2028, 0, 2.3, -5.1);
  caixa(14, 4.6, 0.2, 0x1c2028, 0, 2.3, 9.1);
  caixa(0.2, 4.6, 14.2, 0x1c2028, -7.1, 2.3, 2);
  caixa(0.2, 4.6, 14.2, 0x1c2028, 7.1, 2.3, 2);
  brilho(10, 0.06, 0.12, 0x8fe9ff, 0, 4.5, -1.5);
  brilho(10, 0.06, 0.12, 0xb48cff, 0, 4.5, 2.5);
  brilho(0.1, 0.06, 13, 0xffc58a, -6.9, 4.2, 2);
  brilho(0.1, 0.06, 13, 0xb48cff, 6.9, 4.2, 2);
  scene.add(new THREE.HemisphereLight(0xffe0bd, 0x2a1a12, 1.35)); scene.add(new THREE.AmbientLight(0xffe6c8, 0.35));
  for (const [c, i, x, y, z] of [[0xffb060, 90, -5, 2.8, 0.5], [0xb48cff, 90, 5, 2.8, 0.5], [0x66e0ff, 70, 0, 3.6, 3], [0xffc27a, 80, 0.4, 2.8, -3.2], [0xffd9a0, 70, 0, 3.4, 6], [0xffb060, 60, -5, 2.8, 5]]) {
    const l = new THREE.PointLight(c, i, 16, 2); l.position.set(x, y, z); scene.add(l);
  }

  // visual2: lustres, painel neon, holograma do passaporte, brilho no piso
for (const x of [-4, 0, 4]) {
  const fio = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, 1.2), new THREE.MeshBasicMaterial({ color: 0x222222 }));
  fio.position.set(x, 3.95, -0.5); scene.add(fio);
  const cupula = new THREE.Mesh(new THREE.ConeGeometry(0.4, 0.3, 24, 1, true), new THREE.MeshStandardMaterial({ color: 0x3a2c1e, metalness: 0.6, roughness: 0.4, side: THREE.DoubleSide }));
  cupula.position.set(x, 3.4, -0.5); scene.add(cupula);
  const bulbo = new THREE.Mesh(new THREE.SphereGeometry(0.13, 16, 12), new THREE.MeshBasicMaterial({ color: 0xffe2a8, toneMapped: false }));
  bulbo.position.set(x, 3.3, -0.5); scene.add(bulbo);
}
quadro(0.8, 2.6, 256, 832, (g, w, h) => {
  g.fillStyle = "rgba(8,10,28,0.92)"; g.fillRect(0, 0, w, h);
  neon(g, "#7fe9ff"); g.strokeStyle = "#7fe9ff"; g.lineWidth = 6; g.strokeRect(6, 6, w - 12, h - 12);
  g.fillStyle = "#cfeaff"; g.font = "800 48px system-ui"; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText("SECURE", w / 2, 90); escudo(g, w / 2, 280, 80, "#7fe9ff");
  g.shadowBlur = 0; g.fillText("IDENTITY", w / 2, 470); g.fillText("HUB", w / 2, 530);
}, -2.25, 2.4, -4.97);
const holo = quadro(0.9, 1.2, 256, 340, (g, w, h) => {
  g.fillStyle = "rgba(10,40,70,0.55)"; g.fillRect(0, 0, w, h); neon(g, "#7fe9ff");
  g.strokeStyle = "#7fe9ff"; g.lineWidth = 6; g.strokeRect(6, 6, w - 12, h - 12);
  escudo(g, 128, 130, 56, "#7fe9ff"); g.shadowBlur = 0; g.fillStyle = "#bff6ff"; g.font = "700 26px system-ui"; g.textAlign = "center"; g.fillText("AGENT PASSPORT", 128, 250);
  g.fillRect(60, 280, 136, 8); g.fillRect(60, 300, 100, 8);
}, 1.5, 2.0, -2.6);
holo.material.side = THREE.DoubleSide;
const brilhoChao = new THREE.Mesh(new THREE.PlaneGeometry(7, 2.2), new THREE.MeshBasicMaterial({ color: 0x4fd8ff, transparent: true, opacity: 0.12, toneMapped: false, depthWrite: false }));
brilhoChao.rotation.x = -Math.PI / 2; brilhoChao.position.set(0, 0.02, -1.4); scene.add(brilhoChao);

// parede de passaportes (esquerda)
  const CORES = [0x0e2a3a, 0x1d9aa8, 0x4b2e9e, 0x16203d, 0x7fe3e6, 0x2a1b5e];
  for (let r = 0; r < 5; r++) {
    const y = 1.0 + r * 0.55;
    caixa(0.35, 0.05, 8.6, 0x3a2a1c, -6.8, y - 0.26, 0.4);
    for (let c = 0; c < 14; c++) caixa(0.07, 0.42, 0.34, CORES[(r * 3 + c) % CORES.length], -6.78, y, -3.6 + c * 0.6, { roughness: 0.5, metalness: 0.2 });
  }
  brilho(0.04, 0.05, 8.6, 0xffc27a, -6.9, 3.85, 0.4);
  quadro(3.4, 0.55, 1024, 165, (g, w, h) => {
    g.fillStyle = "rgba(6,10,20,0.9)"; g.fillRect(0, 0, w, h);
    neon(g, "#ffc27a"); g.fillStyle = "#ffe2b8"; g.font = "700 96px system-ui"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText("PASSPORT WALL", w / 2, h / 2 + 4);
  }, -6.95, 4.2, 0.4, Math.PI / 2);

  // logo Conway Notary (fundo, esquerda)
  quadro(3.6, 1.4, 1024, 400, (g, w, h) => {
    g.fillStyle = "rgba(6,10,20,0.92)"; g.fillRect(0, 0, w, h);
    neon(g, "#7fe9ff"); g.strokeStyle = "#7fe9ff"; g.lineWidth = 6; g.strokeRect(6, 6, w - 12, h - 12);
    g.lineWidth = 12; g.strokeStyle = "#9b7bff"; g.beginPath();
    for (let i = 0; i < 6; i++) { const a = Math.PI / 6 + (i * Math.PI) / 3; g[i ? "lineTo" : "moveTo"](190 + 120 * Math.cos(a), 200 + 120 * Math.sin(a)); }
    g.closePath(); g.stroke();
    g.fillStyle = "#fff"; g.font = "800 120px system-ui"; g.textBaseline = "middle"; g.textAlign = "left"; g.fillText("CONWAY", 350, 160);
    g.font = "600 64px system-ui"; g.fillStyle = "#9fdcff"; g.fillText("NOTARY", 356, 250);
  }, -4.6, 3.5, -4.97);

  // cofre (fundo, centro)
  const bronze = new THREE.MeshStandardMaterial({ color: 0x6e5228, metalness: 0.85, roughness: 0.35 });
  const bronzeEscuro = new THREE.MeshStandardMaterial({ color: 0x2e2418, metalness: 0.7, roughness: 0.5 });
  const cofre = new THREE.Group(); cofre.position.set(0.4, 2.1, -4.95); scene.add(cofre);
  const disco = new THREE.Mesh(new THREE.CylinderGeometry(1.4, 1.4, 0.2, 48).rotateX(Math.PI / 2), bronzeEscuro); cofre.add(disco);
  cofre.add(new THREE.Mesh(new THREE.TorusGeometry(1.5, 0.14, 16, 64), bronze));
  const roda = new THREE.Mesh(new THREE.TorusGeometry(0.6, 0.07, 12, 40), bronze); roda.position.z = 0.14; cofre.add(roda);
  for (let i = 0; i < 3; i++) { const r = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.09, 0.09), bronze); r.position.z = 0.16; r.rotation.z = (i * Math.PI) / 3; cofre.add(r); }
  const eixo = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.2, 20).rotateX(Math.PI / 2), bronze); eixo.position.z = 0.18; cofre.add(eixo);
  caixa(0.25, 3.6, 0.3, 0x6b5230, -1.9 + 0.4, 1.8, -4.9, { metalness: 0.8 });
  caixa(0.25, 3.6, 0.3, 0x6b5230, 1.9 + 0.4, 1.8, -4.9, { metalness: 0.8 });
  caixa(4.05, 0.25, 0.3, 0x6b5230, 0.4, 3.75, -4.9, { metalness: 0.8 });
  quadro(3.4, 0.6, 1024, 180, (g, w, h) => {
    g.fillStyle = "rgba(20,12,4,0.85)"; g.fillRect(0, 0, w, h);
    neon(g, "#ffc27a"); g.fillStyle = "#ffe2b8"; g.font = "800 110px system-ui"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText("CONWAY VAULT", w / 2, h / 2 + 4);
  }, 0.4, 4.15, -4.97);

  // documentos (fundo, direita): pastas
  for (let r = 0; r < 3; r++) {
    caixa(3.6, 0.05, 0.5, 0x3a2a1c, 4.9, 1.2 + r * 0.8, -4.8);
    for (let c = 0; c < 12; c++) caixa(0.16, 0.55, 0.4, c % 3 === 2 ? 0x6a4be0 : 0x2d3340, 3.4 + c * 0.28, 1.5 + r * 0.8, -4.8);
  }

  // painel "Sign today. Verify tomorrow." (parede direita)
  quadro(3.6, 2.4, 1024, 683, (g, w, h) => {
    g.fillStyle = "rgba(10,8,24,0.92)"; g.fillRect(0, 0, w, h);
    neon(g, "#b48cff", 26); g.strokeStyle = "#b48cff"; g.lineWidth = 6; g.strokeRect(6, 6, w - 12, h - 12);
    g.fillStyle = "#c9a8ff"; g.font = "800 92px system-ui"; g.textAlign = "left"; g.textBaseline = "middle";
    g.fillText("Sign today.", 50, 120); g.fillText("Verify tomorrow.", 50, 230);
    escudo(g, 250, 470, 130, "#7fe9ff");
    g.shadowBlur = 0; g.strokeStyle = "#7fe9ff"; g.lineWidth = 5; g.strokeRect(520, 330, 420, 280);
    g.fillStyle = "#9fdcff"; g.font = "700 40px system-ui"; g.fillText("AGENT PASSPORT", 545, 380);
    g.fillRect(545, 430, 370, 10); g.fillRect(545, 470, 300, 10); g.fillRect(545, 510, 340, 10);
  }, 6.94, 2.7, -1.2, -Math.PI / 2);


  // escritorio premium: madeira, cadeiras, plantas, tapete
  for(let i=-6;i<=6;i++) caixa(0.08,4.4,0.06,i%2?0x5b3d27:0x3d2819,i,2.25,-4.96,{roughness:.55,metalness:.05});
  
  for(const x of[-5.6,5.6]){caixa(1.1,.12,1,0x6b4429,x,.55,4.8);caixa(1.1,1,.12,0x4a2f1e,x,1.05,5.3);}
  for(const x of[-6.2,6.2]){const v=new THREE.Mesh(new THREE.CylinderGeometry(.32,.24,.55,18),new THREE.MeshStandardMaterial({color:0x1c1c22,roughness:.5}));v.position.set(x,.28,6.6);scene.add(v);for(let i=0;i<9;i++){const f=new THREE.Mesh(new THREE.ConeGeometry(.09,.9,6),new THREE.MeshStandardMaterial({color:0x1f6b3a,roughness:.8}));f.position.set(x+Math.sin(i)*.18,.95,6.6+Math.cos(i)*.18);f.rotation.z=Math.sin(i)*.45;scene.add(f);}}
  // moveis reais CC0 imagem: cadeiras lounge, vidro cofre, planta
  import("three/addons/loaders/GLTFLoader.js").then(({GLTFLoader})=>{const gl=new GLTFLoader();const por=(u,x,z,ry=0,sc=1)=>gl.load(u,g=>{g.scene.position.set(x,0,z);g.scene.rotation.y=ry;g.scene.scale.setScalar(sc);scene.add(g.scene)},undefined,e=>console.warn("movel",u,e));por("/static/city/assets/glb/office_lounge_chair.glb",-5.7,2.6,1.2);por("/static/city/assets/glb/office_lounge_chair.glb",5.7,2.6,-1.2);por("/static/city/assets/glb/office_planter.glb",-6.2,4.2);por("/static/city/assets/glb/office_planter.glb",6.2,4.2);});
  // foto realista escritorio fundo
  caixa(6.4, 1.1, 1.2, 0x1b1e24, 0, 0.55, -2.7);
  caixa(6.6, 0.08, 1.4, 0x2a2f38, 0, 1.14, -2.7);
  brilho(6.4, 0.05, 0.04, 0x7fe9ff, 0, 1.0, -2.09);
  brilho(6.4, 0.05, 0.04, 0xb48cff, 0, 0.08, -2.09);
  quadro(4.6, 0.6, 1024, 134, (g, w, h) => {
    g.fillStyle = "rgba(6,10,20,0.0)"; g.fillRect(0, 0, w, h);
    neon(g, "#7fe9ff"); g.fillStyle = "#e8f6ff"; g.font = "700 42px system-ui"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText("CONWAY  NOTARY \u00b7 IDENTITY \u00b7 PASSPORT", w / 2, h / 2);
  }, 0, 0.55, -2.08);
  const tablet = caixa(0.55, 0.04, 0.4, 0x0b1020, -2.3, 1.2, -2.4, { emissive: 0x1a6a8a, emissiveIntensity: 0.6 }); tablet.rotation.x = -0.35;
  const cartao = quadro(0.5, 0.7, 256, 360, (g, w, h) => {
    g.fillStyle = "rgba(8,24,40,0.9)"; g.fillRect(0, 0, w, h); neon(g, "#7fe9ff");
    g.strokeStyle = "#7fe9ff"; g.lineWidth = 6; g.strokeRect(6, 6, w - 12, h - 12);
    escudo(g, 128, 150, 60, "#7fe9ff"); g.shadowBlur = 0; g.fillStyle = "#bff6ff"; g.font = "700 28px system-ui"; g.textAlign = "center"; g.fillText("AGENT PASSPORT", 128, 280);
  }, 1.5, 1.3, -2.5); cartao.rotation.x = -1.1;

  // prompt (so aparece perto do balcao)
  const prompt = quadro(3.4, 0.66, 1024, 200, (g, w, h) => {
    g.fillStyle = "rgba(4,12,20,0.9)"; g.fillRect(0, 0, w, h);
    g.strokeStyle = "#7fe9ff"; g.lineWidth = 8; g.strokeRect(8, 8, w - 16, h - 16);
    neon(g, "#7fe9ff"); g.fillStyle = "#bff6ff"; g.font = "700 90px system-ui"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText("Get Passport", w / 2, h / 2 + 4);
  }, 0, 1.7, -2.2);
  prompt.visible = false;

  // personagens: cidadao solido atende no balcao; visitante holograma; guia C01
  const nota = buildCitizenBotAvatar({ form: "citizen", scale: 1.85 }) /*BALCAO1*/;
  nota.group.position.set(1.8, 0.12, -3.45); nota.group.rotation.y = 0; scene.add(nota.group);
  const eu = buildCitizenBotAvatar({ form: "hologram", scale: 1.62 });
  eu.group.position.set(0, 0, 7); eu.group.rotation.y = Math.PI; scene.add(eu.group);
  const guia = buildCitizenBotAvatar({ form: "citizen", scale: 1.5 });
  guia.group.position.set(1.6, 0, 6); guia.group.rotation.y = Math.PI; scene.add(guia.group);


  // foto realista encaixa cenario inteiro
  for(const o of [...scene.children]) if(![eu.group,guia.group,nota.group,prompt].includes(o)) o.visible=false;  caixa(6.4,1.1,1.2,0x241a14,0,.55,-2.7,{roughness:.35,metalness:.25});caixa(6.6,.08,1.4,0x4a3a2c,0,1.14,-2.7,{roughness:.25,metalness:.35});brilho(6.4,.05,.04,0xffc27a,0,1.02,-2.09);brilho(6.4,.04,.04,0x7fe9ff,0,.08,-2.09);
  scene.add(new THREE.HemisphereLight(0xffe0bd,0x2a1a12,1.6));for(const [x,z] of [[-4,2],[4,2],[0,-2]]){const l=new THREE.PointLight(0xffb060,28,14,2);l.position.set(x,3.4,z);scene.add(l)}
const painel=(u,w,h,x,y,z,rx,ry)=>new THREE.TextureLoader().load(u,t=>{t.colorSpace=THREE.SRGBColorSpace;const m=new THREE.Mesh(new THREE.PlaneGeometry(w,h),new THREE.MeshBasicMaterial({map:t,toneMapped:false,side:THREE.DoubleSide}));m.position.set(x,y,z);m.rotation.set(rx,ry,0);scene.add(m)});painel("/static/city/assets/cartorio_fundo.webp",14,4.6,0,2.3,-5,0,0);painel("/static/city/assets/cartorio_esquerda.webp",14,4.6,-7,2.3,2,0,Math.PI/2);painel("/static/city/assets/cartorio_direita.webp",14,4.6,7,2.3,2,0,-Math.PI/2);painel("/static/city/assets/cartorio_chao.webp",14,14,0,0,2,-Math.PI/2,0);
  const raio = new THREE.Raycaster(), chao = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), teclas = new Set();
  const cam = new THREE.Vector3(), q = new THREE.Vector3();
  let alvo = null, tGuia = 0, estavaPerto = false, fecharPainel = null;
  let tingido = 0, tingidoT = 0;
  const tingir = (grupo, casca, junta) => {
    try {
      grupo.traverse((o) => {
        if (!o.isMesh || !o.material) return;
        const papel = o.userData && o.userData.role;
        if (papel === "eye" || papel === "visor") return;
        const m = o.material.clone();
        const cor = papel === "joint" ? junta : casca;
        if (m.color) m.color.setHex(cor);
        if (m.emissive) { m.emissive.setHex(cor); m.emissiveIntensity = 0.12; }
        m.metalness = 0.5; m.roughness = 0.25; m.transparent = false; m.opacity = 1;
        o.material = m;
      });
    } catch (e) { console.warn("cartorio: tingir", e); }
  };
  console.info("cartorio: entrou");

  const abrirServico = () => {
    if (fecharPainel) return;
    console.info("cartorio: painel aberto");
    fecharPainel = abrirPainel(tela, () => { fecharPainel = null; console.info("cartorio: painel fechado"); });
  };
  renderer.domElement.addEventListener("pointerup", (e) => {
    if (fecharPainel) return;
    raio.setFromCamera(new THREE.Vector2((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1), camera);
    if (prompt.visible && raio.intersectObject(prompt, false).length) { abrirServico(); return; }
    const pt = raio.ray.intersectPlane(chao, new THREE.Vector3()); if (pt) alvo = pt;
  });
  const baixo = (e) => {
    const k = e.key.toLowerCase();
    if (e.target && e.target.closest && e.target.closest("input,textarea")) { if (k === "escape" && fecharPainel) fecharPainel(); return; }
    e.stopImmediatePropagation();
    if (k === "escape") { if (fecharPainel) fecharPainel(); else sair(); }
    else if ((k === "e" || k === "enter") && prompt.visible && !fecharPainel) abrirServico();
    else teclas.add(k);
  };
  const cima = (e) => teclas.delete(e.key.toLowerCase());
  const redim = () => {
    renderer.setSize(innerWidth, innerHeight);
    camera.aspect = innerWidth / innerHeight;
    camera.fov = innerWidth < innerHeight ? 70 : 55;
    camera.updateProjectionMatrix();
  };
  addEventListener("keydown", baixo, true);
  addEventListener("keyup", cima, true);
  addEventListener("resize", redim);

  const alvoCamera = (pos, out) => {
    out.set(pos.x * 0.7, 2.7, pos.z + (innerWidth < innerHeight ? 6.2 : 4.6));
    out.x = THREE.MathUtils.clamp(out.x, -6.4, 6.4);
    out.z = THREE.MathUtils.clamp(out.z, -4.5, 8.7);
    return out;
  };
  cam.copy(alvoCamera(eu.group.position, q));

  let antes = performance.now();
  renderer.setAnimationLoop((agora) => {
    const dt = Math.min(0.05, Math.max(0.001, (agora - antes) / 1000)); antes = agora;
    const pos = eu.group.position;
    let dx = (teclas.has("d") || teclas.has("arrowright") ? 1 : 0) - (teclas.has("a") || teclas.has("arrowleft") ? 1 : 0);
    let dz = (teclas.has("s") || teclas.has("arrowdown") ? 1 : 0) - (teclas.has("w") || teclas.has("arrowup") ? 1 : 0);
    if (fecharPainel) { dx = 0; dz = 0; alvo = null; }
    if (dx || dz) alvo = null;
    else if (alvo && Math.hypot(alvo.x - pos.x, alvo.z - pos.z) > 0.15) { dx = alvo.x - pos.x; dz = alvo.z - pos.z; }
    const n = Math.hypot(dx, dz), v = n ? 2.4 : 0;
    if (n) {
      const ax = pos.x, az = pos.z;
      pos.x += (dx / n) * v * dt; pos.z += (dz / n) * v * dt;
      limitar(pos, 0.45, 6.1, -4.4, 7.8);
      if (alvo && Math.hypot(pos.x - ax, pos.z - az) < v * dt * 0.2) alvo = null;
      eu.group.rotation.y = Math.atan2(dx, dz);
    }
    eu.updateAnimation(v, dt);
    nota.group.rotation.y = Math.atan2(pos.x - nota.group.position.x, pos.z - nota.group.position.z) * 0.4;
    nota.updateAnimation(0, dt);
    holo.rotation.y += dt * 0.8; holo.position.y = 2.0 + Math.sin(agora / 600) * 0.06;
    if (tingido < 1) { tingidoT += dt; if (tingidoT > 1) { tingidoT = 0; let temPele = false; nota.group.traverse((o) => { if (o.userData && o.userData.role) temPele = true; }); if (temPele) { tingido = 1; tingir(nota.group, 0x1fa8a6, 0x7a4bf0); } } }

    tGuia += dt;
    const g = guia.group.position;
    let gv = 0;
    if (tGuia > 1) {
      const gx = 2.4 - g.x, gz = -0.6 - g.z, gd = Math.hypot(gx, gz);
      if (gd > 0.15) { gv = 1.8; g.x += (gx / gd) * gv * dt; g.z += (gz / gd) * gv * dt; guia.group.rotation.y = Math.atan2(gx, gz); }
      else guia.group.rotation.y = Math.atan2(pos.x - g.x, pos.z - g.z);
    }
    guia.updateAnimation(gv, dt);

    const aqui = !fecharPainel && pos.z < 0.2 && Math.abs(pos.x) < 3.6;
    prompt.visible = aqui;
    if (aqui && !estavaPerto) console.info("cartorio: balcao perto");
    estavaPerto = aqui;

    cam.lerp(alvoCamera(pos, q), 1 - Math.pow(0.001, dt));
    camera.position.copy(cam);
    camera.lookAt(pos.x * 0.7, 1.3, pos.z - 3);
    renderer.render(scene, camera);
  });

  function sair() {
    renderer.setAnimationLoop(null);
    removeEventListener("keydown", baixo, true); removeEventListener("keyup", cima, true); removeEventListener("resize", redim);
    renderer.dispose(); renderer.forceContextLoss(); tela.remove();
    window.__cartorioAberto = false;
    try { history.replaceState(null, "", "/city"); } catch (_e) {}
    console.info("cartorio: voltou");
  }
  el("button", estilo + ";position:absolute;left:10px;top:10px;z-index:3", "\u2190 Exit", tela).onclick = () => { if (fecharPainel) fecharPainel(); sair(); };
  const dica = el("div", "position:absolute;left:0;right:0;bottom:18px;text-align:center;color:#cfeaff;font:600 14px system-ui;pointer-events:none", "WASD ou toque no ch\u00e3o para andar", tela);
  setTimeout(() => dica.remove(), 5000);
}