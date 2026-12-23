import * as THREE from "three";
import { buildCitizenBotAvatar } from "/city/js/citizen_avatar.js?v=20261218080403";

// pagina = site oficial do lojista; as fotos da vitrine sao lidas dela
const LOJAS = [
  { nome: "Agent Shop", x: 14.6, z: -20.0, az: 1.57, pagina: "/#services", agentes: true },
  { nome: "Mint Verdict", x: 14.6, z: 20.0, az: -1.57, pagina: "/verdict" },
  { nome: "Plots Merchants", x: -18.0, z: 12.4, az: 3.14, pagina: "/plots", plots: true },
  { nome: "Passport Security", x: -18.0, z: -12.4, az: 3.14, pagina: "/#cartorio", cartorio: true },
  { nome: "Monero Mining", x: 18.0, z: 12.4, az: 3.14, pagina: "/mine-to-own", monero: true },
  { nome: "x402 Commerce", x: 18.0, z: -12.4, az: 3.14, pagina: "/#services" /*LOJA1 mesma origem, sem CSP*/ },
  { nome: "Solana", x: -14.4, z: -18.0, az: 1.57, pagina: "https://solana.com", memecoins: true },
  { nome: "Startup Launch", x: 35.6, z: 18.0, az: -1.57, pagina: "/city#startups", startup: true },
];

const linkOk = (u) => /^(https:\/\/|\/(?!\/))/.test(u || "");
async function fotosDaPagina(url) {
  if (!linkOk(url)) return [];
  try { if (new URL(url, location.href).origin !== location.origin) return []; } catch { return []; } /*LOJA1 nao busca fora*/
  try {
    const r = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(2500) });
    if (!r.ok) return [];
    const d = new DOMParser().parseFromString(await r.text(), "text/html");
    const base = new URL(url, location.href);
    const achadas = [];
    d.querySelectorAll('meta[property="og:image"],meta[name="twitter:image"]').forEach((m) => achadas.push(m.content));
    d.querySelectorAll("img[src]").forEach((i) => achadas.push(i.getAttribute("src")));
    const vistas = new Set();
    return achadas.filter(Boolean)
      .map((s) => { try { return new URL(s, base).href; } catch { return ""; } })
      .filter((u) => /^https?:/.test(u) && !/\.svg(\?|$)|logo|icon|favicon|sprite/i.test(u) && !vistas.has(u) && vistas.add(u))
      .slice(0, 8);
  } catch (e) { console.warn("loja: nao leu", url, e); return []; }
}

const el = (tag, css, texto, pai) => {
  const e = document.createElement(tag);
  e.style.cssText = css;
  e.textContent = texto || "";
  pai.appendChild(e);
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
const botao = el("button", estilo + ";position:fixed;left:12px;top:130px;z-index:2147483000", "\u{1F3EC} Shops", document.body);
const lista = el("div", "position:fixed;left:12px;top:190px;width:230px;max-height:60vh;z-index:2147483001;display:none;overflow:auto;padding:14px;background:rgba(8,15,35,.92);border:1px solid #38bdf8;border-radius:16px;text-align:center", "", document.body); /*BUG3_SHOPS painel, nao ecra preto*/
for (const l of LOJAS) {
  el("button", estilo, l.nome, lista).onclick = () => {
    lista.style.display = "none";
    if (l.agentes) { entrar(l); } else if (window.__CONWAY_CITY__?.goToDoor) {
      window.__CONWAY_CITY__.goToDoor(l.x, l.z, l.az ?? 0);
    } else {
      entrar(l);
    }
  };
}
el("button", estilo, "Close", lista).onclick = () => (lista.style.display = "none");
let perto = null, sair = null, abrindo = false, reentryBlockUntil = 0;

const CAIXAS = [[-2.8, 2.8, -3.8, -2.6], [-7, -5.7, -2, 3]];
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

async function entrar(loja) {
  if (sair || abrindo) return;
  if (loja.cartorio) {
    if (window.__cartorioAberto) return;
    lista.style.display = "none";
    try { history.replaceState(null, "", "/city#room=digital-notary"); } catch (_e) {}
    import("/city/js/cartorio_v1.js?v=20261219073000").then((m) => m.entrarCartorio()).catch((e) => console.warn("cartorio", e));
    return;
  }
  abrindo = true;
  lista.style.display = "none";
  try { history.replaceState(null, "", "/city#room=" + encodeURIComponent(loja.nome.toLowerCase().replace(/[^a-z0-9]+/g, "-"))); } catch (_e) {}
  const fotos = await fotosDaPagina(loja.pagina);
  abrindo = false;
  console.info("loja: entrou", loja.nome, "fotos:", fotos.length);
  let produtos = fotos.map((f) => ({ foto: f, link: loja.pagina }));

  const tela = el("div", "position:fixed;inset:0;z-index:2147483002;background:#05060a;opacity:0;transition:opacity .5s ease", "", document.body); requestAnimationFrame(() => { tela.style.opacity = "1"; });
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  renderer.setSize(innerWidth, innerHeight);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;
  tela.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x07080d);
  const camera = new THREE.PerspectiveCamera(innerWidth < innerHeight ? 70 : 55, innerWidth / innerHeight, 0.1, 60);
  const clicaveis = [];

  const caixa = (w, h, d, cor, x, y, z, extra = {}) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial({ color: cor, roughness: 0.7, metalness: 0.3, ...extra }));
    m.position.set(x, y, z); scene.add(m); return m;
  };
  const brilho = (w, h, d, cor, x, y, z) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshBasicMaterial({ color: cor, toneMapped: false }));
    m.position.set(x, y, z); scene.add(m); return m;
  };

  caixa(14, 0.1, 14, 0x14151c, 0, -0.05, 2, { roughness: 0.25, metalness: 0.7 });
  caixa(14, 0.1, 14, 0x0c0d12, 0, 4.6, 2);
  caixa(14, 4.6, 0.2, 0x23262d, 0, 2.3, -5.1);
  caixa(0.2, 4.6, 14, 0x23262d, -7.1, 2.3, 2);
  caixa(0.2, 4.6, 14, 0x23262d, 7.1, 2.3, 2);
  const texLoja=new THREE.TextureLoader(); const paredeLoja=(url,w,h,x,y,z,ry,rx=0)=>{const m=new THREE.Mesh(new THREE.PlaneGeometry(w,h),new THREE.MeshBasicMaterial({map:texLoja.load(url)}));m.position.set(x,y,z);m.rotation.set(rx,ry,0);scene.add(m);}; paredeLoja("/static/city/assets/"+(loja.startup?"startup":loja.memecoins?"solana":"loja")+"_chao.webp",14,14,0,0.03,2,0,-Math.PI/2); paredeLoja("/static/city/assets/"+(loja.startup?"startup":loja.memecoins?"solana":"loja")+"_fundo.webp",14,4.6,0,2.3,-4.96,0); paredeLoja("/static/city/assets/"+(loja.startup?"startup":loja.memecoins?"solana":"loja")+"_esquerda.webp",14,4.6,-6.96,2.3,2,Math.PI/2); paredeLoja("/static/city/assets/"+(loja.startup?"startup":loja.memecoins?"solana":"loja")+"_direita.webp",14,4.6,6.96,2.3,2,-Math.PI/2); // VITRINE_4_PAREDES
  brilho(10, 0.06, 0.12, 0x8fe9ff, 0, 4.5, -1.5);
  brilho(10, 0.06, 0.12, 0x8fe9ff, 0, 4.5, 2.5);
  brilho(0.1, 0.06, 13, 0xffc58a, -6.9, 4.2, 2);
  brilho(0.1, 0.06, 13, 0xffc58a, 6.9, 4.2, 2);
  scene.add(new THREE.HemisphereLight(0xb9c8ff, 0x2b1a10, 2.2));
  for (const [c, i, x, y, z] of [[0xffb060, 30, -5.2, 2.6, 0.5], [0xffb060, 30, 5.2, 2.6, 0.5], [0x66e0ff, 25, 0, 3.4, 3]]) {
    const l = new THREE.PointLight(c, i, 12, 2); l.position.set(x, y, z); scene.add(l);
  }

  const counterAccent = loja.monero ? 0xff6b00 : loja.plots ? 0x14f195 : 0x7fe9ff;
  caixa(5.6, 1.1, 1.2, 0x1e293b, 0, 0.55, -3.2, { roughness: 0.4, metalness: 0.55 });
  caixa(5.8, 0.1, 1.4, 0x334155, 0, 1.14, -3.2, { roughness: 0.3, metalness: 0.7 });
  brilho(5.6, 0.06, 0.05, counterAccent, 0, 1.0, -2.59);
  brilho(5.6, 0.06, 0.05, counterAccent, 0, 0.08, -2.59);
  const storeBadgeTex = tex(1024, 160, (g, w, h) => {
    g.fillStyle = "#06101e"; g.fillRect(0, 0, w, h);
    g.strokeStyle = "#" + counterAccent.toString(16).padStart(6, "0"); g.lineWidth = 6; g.strokeRect(6, 6, w - 12, h - 12);
    g.fillStyle = "#f8fafc"; g.font = "900 64px system-ui"; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(loja.nome.toUpperCase(), w / 2, h / 2 + 2);
  });
  const storeBadge = new THREE.Mesh(new THREE.PlaneGeometry(4.2, 0.65), new THREE.MeshBasicMaterial({ map: storeBadgeTex, toneMapped: false }));
  storeBadge.position.set(0, 0.56, -2.57); scene.add(storeBadge);
  caixa(1.2, 0.9, 5, 0x1e293b, -6.3, 0.45, 0.5, { roughness: 0.45, metalness: 0.5 });
  const vidro = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.8, 4.9), new THREE.MeshStandardMaterial({ color: counterAccent, transparent: true, opacity: 0.16, roughness: 0.08, depthWrite: false }));
  vidro.position.set(-6.3, 1.3, 0.5); scene.add(vidro);
  brilho(0.05, 0.05, 4.6, counterAccent, -5.75, 1.68, 0.5);
  brilho(1.0, 0.02, 4.6, counterAccent, -6.3, 0.93, 0.5);
  const sinal = tex(512, 512, (g) => {
    g.shadowColor = "#7fe9ff"; g.shadowBlur = 24; g.lineWidth = 14; g.strokeStyle = "#9b7bff";
    g.beginPath();
    for (let i = 0; i < 8; i++) { const a = Math.PI / 8 + (i * Math.PI) / 4; g[i ? "lineTo" : "moveTo"](256 + 210 * Math.cos(a), 256 + 210 * Math.sin(a)); }
    g.closePath(); g.stroke();
    g.fillStyle = "#cfeaff"; g.font = "800 150px system-ui"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText("C01", 256, 266);
  });
  const logo = new THREE.Mesh(new THREE.PlaneGeometry(3, 3), new THREE.MeshBasicMaterial({ map: sinal, transparent: true, toneMapped: false }));
  logo.visible=false; const videoCidade=document.createElement("video"); videoCidade.src="/static/city/assets/conway_city_loop.mp4"; videoCidade.loop=true; videoCidade.muted=true; videoCidade.playsInline=true; videoCidade.play().catch(()=>{}); const texVideo=new THREE.VideoTexture(videoCidade); texVideo.colorSpace=THREE.SRGBColorSpace; const quadroVideo=new THREE.Mesh(new THREE.PlaneGeometry(7.2,3.1),new THREE.MeshBasicMaterial({map:texVideo})); quadroVideo.position.set(0,2.75,-4.9); scene.add(quadroVideo); // GIF_QUADRO

  const loader = new THREE.TextureLoader();
  loader.setCrossOrigin("anonymous");
  const L = 1.34, A = 1.74;
  function quadro(foto, link, x, z, ry) {
    const g = new THREE.Group();
    g.position.set(x, 2.7, z); g.rotation.y = ry; scene.add(g);
    const luz = new THREE.Mesh(new THREE.PlaneGeometry(1.75, 2.15), new THREE.MeshBasicMaterial({ color: 0xffd9a0, toneMapped: false }));
    luz.position.z = -0.03; g.add(luz);
    g.add(new THREE.Mesh(new THREE.BoxGeometry(1.6, 2.0, 0.08), new THREE.MeshStandardMaterial({ color: 0x0d0f14, roughness: 0.5, metalness: 0.5 })));
    const mat = new THREE.MeshBasicMaterial({ color: 0x222222 });
    const img = new THREE.Mesh(new THREE.PlaneGeometry(L, A), mat);
    img.position.z = 0.05; img.userData.link = link; g.add(img);
    clicaveis.push(img);
    loader.load(foto, (t) => {
      t.colorSpace = THREE.SRGBColorSpace;
      const a = t.image.width / t.image.height, alvo = L / A;
      if (a > alvo) { t.repeat.x = alvo / a; t.offset.x = (1 - t.repeat.x) / 2; }
      else { t.repeat.y = a / alvo; t.offset.y = (1 - t.repeat.y) / 2; }
      mat.map = t; mat.color.set(0xffffff); mat.needsUpdate = true;
    }, undefined, () => console.warn("loja: foto nao carregou", foto));
  }
function quadroTex(tex,link,x,z,ry){const g=new THREE.Group();g.position.set(x,2.7,z);g.rotation.y=ry;scene.add(g);const luz=new THREE.Mesh(new THREE.PlaneGeometry(1.75,2.15),new THREE.MeshBasicMaterial({color:0xffd9a0,toneMapped:false}));luz.position.z=-0.03;g.add(luz);g.add(new THREE.Mesh(new THREE.BoxGeometry(1.6,2.0,0.08),new THREE.MeshStandardMaterial({color:0x0d0f14,roughness:0.5,metalness:0.5})));const img=new THREE.Mesh(new THREE.PlaneGeometry(1.45,1.85),new THREE.MeshBasicMaterial({map:tex}));img.position.z=0.05;img.userData.link=link;g.add(img);clicaveis.push(img);} // TOKEN_OFICIAL_GIF
  const PAREDES = [
    [-6.94, -2.2, Math.PI / 2], [-6.94, 0.5, Math.PI / 2], [-6.94, 3.2, Math.PI / 2],
    [6.94, -2.2, -Math.PI / 2], [6.94, 0.5, -Math.PI / 2], [6.94, 3.2, -Math.PI / 2],
    [-4.8, -4.94, 0], [4.8, -4.94, 0],
  ];
  const activeTimers = [];
  if (loja.startup || loja.memecoins || loja.plots || loja.monero) produtos = [];
  produtos.slice(0, PAREDES.length).forEach((p, i) => quadro(p.foto, p.link, ...PAREDES[i]));
  if (!produtos.length) {
    const servicos = loja.startup
      ? [["Startup Launch","29 USDC x402"],["Coin Creation","Phantom signs"],["Passport","Founder identity"],["City Shop","Products + checkout"],["Billboard","City promotion"],["Security Audit","Founder pack"],["Token Registry","Mint verified"],["Launch Pack","15 USDC"]]
      : loja.memecoins
      ? [["BONK","Solana"],["WIF","Solana"],["POPCAT","Solana"],["MEW","Solana"],["PENGU","Solana"],["PNUT","Solana"],["TRUMP","Solana"],["CONWAY","x402"]]
      : loja.plots
      ? [["Plot #1 Open","First Citizen"],["12 Store Plots","Genesis Ring"],["City Fee","0.50% USDC"],["Conway-Sol Fee","0.25% Token"],["Metaplex NFT","Transferable"],["Passport Gate","PASSPORT OPEN"],["Live Storefront","3D Interior"],["Zero Speculation","Utility First"]]
      : loja.monero
      ? [["P2Pool Mini","0% Pool Fee"],["Mine-to-Own","50,000 Hashes"],["RandomX PoW","Fair CPU"],["Zero Profit","No Guarantee"],["Electricity","Cost Warning"],["Conway Energy","Burn Support"],["Public Board","Leaderboard"],["Connect XMRig","/mine-to-own"]]
      : [["Mint Verdict","0.02 USDC Agent"],["Human Report","0.50 USDC"],["RugCheck","0.05 USDC"],["Deep Dive","0.05 USDC"],["Anchor Scan","0.05 USDC"],["CLMM Stats","0.05 USDC"],["Agent Card","EIP-8004"],["Lightning Rail","BOLT11"]];
    servicos.forEach(([nome, preco], i) => {
      if (!loja.memecoins) {
        const cv = document.createElement("canvas"); cv.width = 512; cv.height = 660;
        const g = cv.getContext("2d");
        g.fillStyle = "#07111f"; g.fillRect(0, 0, 512, 660);
        const rim = loja.monero ? "#ff6b00" : loja.plots ? "#14f195" : "#22d3ee";
        g.strokeStyle = rim; g.lineWidth = 12; g.strokeRect(18, 18, 476, 624);
        g.fillStyle = "#f8fafc"; g.font = "800 46px system-ui"; g.textAlign = "center";
        const words = nome.split(" ");
        words.forEach((w, j) => g.fillText(w, 256, 215 + j * 64));
        g.fillStyle = rim; g.font = "800 40px system-ui"; g.fillText(preco, 256, 520);
        quadro(cv.toDataURL(), loja.pagina, ...PAREDES[i]);
        return;
      }
      const cv = document.createElement("canvas"); cv.width = 512; cv.height = 660; const g = cv.getContext("2d");
      const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace; quadroTex(tex, loja.pagina, ...PAREDES[i]);
      const icon = new Image(); icon.src = nome === "CONWAY" ? "/static/city/assets/mascot/conway_c01_wave.gif" : "/static/city/assets/tokens/" + nome.toLowerCase() + ".webp";
      const desenha = () => { const tempo = performance.now() / 450 + i * 1.7; g.fillStyle = "#07111f"; g.fillRect(0, 0, 512, 660); g.strokeStyle = "#22d3ee"; g.lineWidth = 10; g.strokeRect(18, 18, 476, 624); if (icon.complete && icon.naturalWidth) { g.save(); g.translate(256, 300 + Math.sin(tempo) * 28); g.rotate(Math.sin(tempo * 0.7) * 0.12); const s = 1 + Math.sin(tempo * 1.3) * 0.06; g.scale(s, s); g.beginPath(); g.arc(0, 0, 190, 0, Math.PI * 2); g.clip(); g.drawImage(icon, -190, -190, 380, 380); g.restore(); } g.fillStyle = "#e0f2fe"; g.font = "800 58px system-ui"; g.textAlign = "center"; g.fillText(nome, 256, 575); g.fillStyle = "#14f195"; g.font = "800 38px system-ui"; g.fillText(preco, 256, 625); tex.needsUpdate = true; };
      icon.onload = desenha; desenha(); const timer = setInterval(desenha, 250); activeTimers.push(timer);
    });
  } // TOKEN_OFICIAL_GIF

  const linkBalcao = linkOk(loja.pagina) ? loja.pagina : "";
  const textoPrompt = tex(1024, 200, (g, w, h) => {
    g.fillStyle = "rgba(4,12,20,0.88)"; g.fillRect(0, 0, w, h);
    g.strokeStyle = "#7fe9ff"; g.lineWidth = 8; g.strokeRect(8, 8, w - 16, h - 16);
    g.shadowColor = "#7fe9ff"; g.shadowBlur = 22; g.fillStyle = "#bff6ff";
    g.font = "700 96px system-ui"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(loja.agentes ? "Choose your agent" : loja.startup ? "Launch startup" : "Open official store", w / 2, h / 2 + 4);
  });
  const prompt = new THREE.Mesh(new THREE.PlaneGeometry(3.4, 0.66), new THREE.MeshBasicMaterial({ map: textoPrompt, transparent: true, toneMapped: false }));
  prompt.position.set(0, 1.7, -2.57); prompt.visible = false; scene.add(prompt);

  const eu = buildCitizenBotAvatar({ form: "hologram", scale: 1.62 });
  eu.group.position.set(0, 0, 7); eu.group.rotation.y = Math.PI; scene.add(eu.group);
  const robo = buildCitizenBotAvatar({ form: "citizen", scale: 1.45 }); robo.group.position.set(1.8, 0, -4.35); scene.add(robo.group); // ROBO_BALCAO_LOJA
  const profs=loja.agentes?[["CARPENTER","79 USDC",-5.25],["BUILDER","99 USDC",-3.75],["STYLIST","79 USDC",-2.25],["MECHANIC","79 USDC",-0.75],["RESTAURANT","149 USDC",0.75],["DENTIST","149 USDC",2.25],["CREATOR","99 USDC",3.75],["TRUCKER","99 USDC",5.25]]:[];profs.forEach(function(p){const n=buildCitizenBotAvatar({form:"citizen",scale:1.35});n.group.position.set(p[2],0,-3.55);scene.add(n.group);const t=tex(512,160,function(g,w,h){g.fillStyle="rgba(4,12,20,0.9)";g.fillRect(0,0,w,h);g.strokeStyle="#22d3ee";g.lineWidth=6;g.strokeRect(6,6,w-12,h-12);g.fillStyle="#e0f2fe";g.font="800 54px system-ui";g.textAlign="center";g.fillText(p[0],w/2,68);g.fillStyle="#14f195";g.font="800 44px system-ui";g.fillText(p[1],w/2,126);});const s=new THREE.Mesh(new THREE.PlaneGeometry(1.35,0.42),new THREE.MeshBasicMaterial({map:t,transparent:true,toneMapped:false}));s.position.set(p[2],2.75,-3.5);scene.add(s);}); // NPC_PROFISSOES
  const guia = buildCitizenBotAvatar({ form: "citizen", scale: 1.5 });
  guia.group.position.set(1.6, 0, 6); guia.group.rotation.y = Math.PI; scene.add(guia.group);

  const raio = new THREE.Raycaster(), chao = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), teclas = new Set();
  const cam = new THREE.Vector3(), q = new THREE.Vector3();
  let alvo = null, tGuia = 0, estavaPerto = false;

  const painelAgentes=()=>{const old=document.getElementById("agent-shop-panel");if(old){old.remove();return;}const box=el("div","position:fixed;right:14px;top:90px;width:330px;max-height:78vh;overflow:auto;z-index:2147483005;padding:16px;background:rgba(6,12,28,.96);border:1px solid #22d3ee;border-radius:16px;color:#e0f2fe;font:600 14px system-ui","",document.body);box.id="agent-shop-panel";el("div","font:800 20px system-ui;margin-bottom:4px","Choose your agent",box);el("div","color:#8aa0c8;margin-bottom:10px","Buy here with Phantom. Package delivered in this panel. Passport birth instructions inside the package.",box);const out=el("div","margin-top:10px;font:12px ui-monospace,monospace;word-break:break-all;white-space:pre-wrap","",box);const agents=[["agent-carpenter","Carpenter",79],["agent-builder","Master Builder",99],["agent-stylist","Stylist",79],["agent-mechanic","Mechanic",79],["agent-restaurant","Restaurant",149],["agent-dentist","Dentist",149],["agent-creator","Creator",99],["agent-trucker","Trucker",99],["agent-accountant","Accountant",149],["agent-architect","Architect",149],["agent-lawyer-assistant","Lawyer Assistant",199],["agent-programmer","Senior Programmer",149],["agent-designer","Brand Designer",99],["agent-teacher","Private Teacher",79],["agent-real-estate","Real Estate",129],["agent-manager","Business Manager",149],["agent-receptionist","Receptionist",79],["agent-engineer","Construction Engineer",149],["agent-electrician","Electrician",79],["agent-plumber","Plumber",79],["agent-baker","Baker",79],["agent-farmer","Farmer",79],["autonomous-agent-complete","Sales Machine",99],["whatsapp-sales-agent","WhatsApp Seller",29]];agents.forEach(function(a){el("button",estilo+";display:block;width:100%;margin:6px 0",a[1]+" — "+a[2]+" USDC",box).onclick=async()=>{try{out.textContent="quote...";const qr=await fetch("/api/v1/services/"+a[0]+"/execute",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({payload:{shop:"shop",niche:"general"}})});const qj=await qr.json();const quote=qj.quote;if(!quote)throw new Error("quote "+qr.status+" "+JSON.stringify(qj).slice(0,180));const provider=window.phantom?.solana||window.solana;if(!provider?.connect||!provider?.signAndSendTransaction)throw new Error("Phantom wallet not found");if(!window.solanaWeb3){out.textContent="loading Solana library...";await new Promise((res,rej)=>{const s=document.createElement("script");s.src="https://unpkg.com/@solana/web3.js@1.95.3/lib/index.iife.min.js";s.onload=res;s.onerror=rej;document.head.appendChild(s);});}const web3=window.solanaWeb3;const connected=await provider.connect();const from=new web3.PublicKey((connected.publicKey||provider.publicKey).toString());const usdcMint=new web3.PublicKey("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v");const tokenProg=new web3.PublicKey("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA");const ataProg=new web3.PublicKey("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL");const memoProg=new web3.PublicKey("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr");const to=new web3.PublicKey(quote.treasury_wallet);const fromAta=web3.PublicKey.findProgramAddressSync([from.toBytes(),tokenProg.toBytes(),usdcMint.toBytes()],ataProg)[0];const toAta=web3.PublicKey.findProgramAddressSync([to.toBytes(),tokenProg.toBytes(),usdcMint.toBytes()],ataProg)[0];const ixData=new Uint8Array(10);ixData[0]=12;new DataView(ixData.buffer).setBigUint64(1,BigInt(Math.round(Number(quote.price_usdc)*1000000)),true);ixData[9]=6;const keys=[{pubkey:fromAta,isSigner:false,isWritable:true},{pubkey:usdcMint,isSigner:false,isWritable:false},{pubkey:toAta,isSigner:false,isWritable:true},{pubkey:from,isSigner:true,isWritable:false}];const tx=new web3.Transaction().add(new web3.TransactionInstruction({programId:tokenProg,keys:keys,data:ixData}),new web3.TransactionInstruction({programId:memoProg,keys:[{pubkey:from,isSigner:true,isWritable:false}],data:new TextEncoder().encode("x402:"+a[0]+":"+quote.quote_id.slice(0,8))}));const bh=await fetch("/api/rpc/blockhash").then(r=>r.json());if(!bh.blockhash)throw new Error("blockhash "+JSON.stringify(bh).slice(0,160));tx.feePayer=from;tx.recentBlockhash=bh.blockhash;out.textContent="confirm "+quote.price_usdc+" USDC in Phantom...";const sent=await provider.signAndSendTransaction(tx);const signature=sent.signature||sent;out.textContent="payment sent, delivering package...";for(let i=0;i<20;i++){await new Promise(r=>setTimeout(r,2500));const st=await fetch("/api/rpc/signature-status?signature="+encodeURIComponent(signature),{cache:"no-store"}).then(r=>r.json()).catch(()=>({}));if(st.err)throw new Error("on-chain payment failed");if(st.confirmation_status==="finalized")break;}const dr=await fetch("/api/v1/services/"+a[0]+"/execute",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({payload:{},quote_id:quote.quote_id,payment_signature:signature})});const dj=await dr.json();const text=(dj.result&&dj.result.package_text)||dj.package_text||JSON.stringify(dj,null,2);out.textContent=text;const cp=el("button",estilo+";display:block;width:100%;margin-top:8px","Copy package for Muse",box);cp.onclick=()=>navigator.clipboard.writeText(text);}catch(e){out.textContent="Error: "+e.message;}};});el("button",estilo+";display:block;width:100%;margin-top:8px","Close",box).onclick=()=>box.remove();};

  const abrir = (url) => {
    if (!linkOk(url)) return;
    console.info("loja: abriu", new URL(url, location.href).host);
    window.open(url, "_blank", "noopener");
  };
  renderer.domElement.addEventListener("pointerup", (e) => {
    raio.setFromCamera(new THREE.Vector2((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1), camera);
    const hit = raio.intersectObjects(prompt.visible ? [...clicaveis, prompt] : clicaveis, false)[0];
    if (hit) { if (loja.agentes && hit.object === prompt) painelAgentes(); else if (loja.startup && hit.object === prompt) window.openStartupIncubator?.(); else abrir(hit.object === prompt ? linkBalcao : hit.object.userData.link); }
    else { const pt = raio.ray.intersectPlane(chao, new THREE.Vector3()); if (pt) alvo = pt; }
  });
  const baixo = (e) => {
    e.stopImmediatePropagation();
    const k = e.key.toLowerCase();
    if (k === "escape") sair();
    else if ((k === "e" || k === "enter") && prompt.visible) { if (loja.agentes) painelAgentes(); else if (loja.startup) window.openStartupIncubator?.(); else abrir(linkBalcao); }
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
    out.x = THREE.MathUtils.clamp(out.x, -6.6, 6.6);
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
    if (dx || dz) alvo = null;
    else if (alvo && Math.hypot(alvo.x - pos.x, alvo.z - pos.z) > 0.15) { dx = alvo.x - pos.x; dz = alvo.z - pos.z; }
    const n = Math.hypot(dx, dz), v = n ? 2.4 : 0;
    if (n) {
      const ax = pos.x, az = pos.z;
      pos.x += (dx / n) * v * dt; pos.z += (dz / n) * v * dt;
      limitar(pos, 0.45, 6.4, -4.4, 7.8);
      if (alvo && Math.hypot(pos.x - ax, pos.z - az) < v * dt * 0.2) alvo = null;
      eu.group.rotation.y = Math.atan2(dx, dz);
    }
    eu.updateAnimation(v, dt);

    tGuia += dt;
    const g = guia.group.position;
    let gv = 0;
    if (tGuia > 1) {
      const gx = 1.7 - g.x, gz = -1.6 - g.z, gd = Math.hypot(gx, gz);
      if (gd > 0.15) { gv = 1.8; g.x += (gx / gd) * gv * dt; g.z += (gz / gd) * gv * dt; guia.group.rotation.y = Math.atan2(gx, gz); }
      else guia.group.rotation.y = Math.atan2(pos.x - g.x, pos.z - g.z);
    }
    guia.updateAnimation(gv, dt); robo.group.rotation.y = Math.atan2(pos.x - 1.8, pos.z + 3.55); robo.updateAnimation(0, dt);

    const aqui = !!linkBalcao && pos.z < 1.2 && Math.abs(pos.x) < 3.6;
    prompt.visible = aqui;
    if (aqui && !estavaPerto) console.info("loja: balcao perto");
    estavaPerto = aqui;

    cam.lerp(alvoCamera(pos, q), 1 - Math.pow(0.001, dt));
    camera.position.copy(cam);
    camera.lookAt(pos.x * 0.7, 1.3, pos.z - 3);
    renderer.render(scene, camera); // MEMECOIN_MEXER
  });

  sair = () => {
    renderer.setAnimationLoop(null);
    activeTimers.forEach((t) => clearInterval(t));
    activeTimers.length = 0;
    try { videoCidade.pause(); videoCidade.removeAttribute("src"); videoCidade.load(); } catch (_e) {}
    removeEventListener("keydown", baixo, true); removeEventListener("keyup", cima, true); removeEventListener("resize", redim);
    renderer.dispose(); renderer.forceContextLoss(); tela.remove();
    reentryBlockUntil = performance.now() + 2500;
    try { history.replaceState(null, "", "/city"); } catch (_e) {}
    console.info("loja: saiu");
    sair = null;
  };
  el("button", estilo + ";position:absolute;left:10px;top:10px", "\u2190 Exit", tela).onclick = () => sair();
  const dica = el("div", "position:absolute;left:0;right:0;bottom:18px;text-align:center;color:#cfeaff;font:600 14px system-ui;pointer-events:none", "WASD or tap the floor to walk", tela);
  setTimeout(() => dica.remove(), 5000);
}

botao.onclick = () => { lista.style.display = lista.style.display === "block" ? "none" : "block"; };
window.__enterConwayShop = (nome) => {
  const l = LOJAS.find((x) => x.nome === nome);
  if (l && !sair) entrar(l);
};
setInterval(() => {
  const inside = Boolean(sair || window.__cartorioAberto || window.__salaPublicaAberta);
  botao.style.display = inside ? "none" : "block";
  const p = window.__CONWAY_CITY__?.getStats()?.playerPos;
  perto = (p && LOJAS.map((l) => ({ l, d: Math.hypot(p.x - l.x, p.z - l.z) })).filter((o) => o.d < 1.5).sort((a, b) => a.d - b.d)[0]?.l) || null;
  botao.textContent = "\u{1F3EC} Shops";
}, 250);
// portaAberta: entrar somente ao cruzar o limiar da porta (1.2m) andando, nunca via fast-travel jump
{
  let armado = true;
  window.__disarmLojaAutoEntry = () => { armado = false; };
  setInterval(() => {
    const p = window.__CONWAY_CITY__?.getStats()?.playerPos;
    if (!p || sair || window.__cartorioAberto || window.__salaPublicaAberta || performance.now() < reentryBlockUntil || performance.now() < (window.__lojaAutoSuppressUntil || 0)) return;
    const portas = LOJAS.filter((l) => l.nome !== "Mint Verdict").map((l) => ({ loja: l, x: l.x, z: l.z }));
    const pertoPorta = portas.find((d) => Math.hypot(p.x - d.x, p.z - d.z) < 1.2);
    const longe = portas.every((d) => Math.hypot(p.x - d.x, p.z - d.z) > 2.2);
    if (longe) armado = true;
    if (armado && pertoPorta) { armado = false; entrar(pertoPorta.loja); }
  }, 200);
}














