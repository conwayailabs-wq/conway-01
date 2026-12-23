import * as THREE from "three";

function textura(w, h, pintar) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  pintar(c.getContext("2d"));
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
const luz = (opts) => new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, ...opts });

export function montarCenario(scene) {
  const plano = (w, d, mat, x, y, z) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, d), mat);
    m.rotation.x = -Math.PI / 2;
    m.position.set(x, y, z);
    scene.add(m);
  };

  // CONWAY_ROUNDABOUT: circular carriageway around Genesis Plaza island.
  const ring = new THREE.Mesh(new THREE.RingGeometry(14.2, 18.6, 72), new THREE.MeshStandardMaterial({ color: 0x1b2536, roughness: 0.38, metalness: 0.06 }));
  ring.rotation.x = -Math.PI / 2; ring.position.y = 0.026; ring.receiveShadow = true; scene.add(ring);
  for (const r of [14.35, 18.45]) {
    const edge = new THREE.Mesh(new THREE.RingGeometry(r, r + 0.12, 72), new THREE.MeshBasicMaterial({ color: 0xdbeafe }));
    edge.rotation.x = -Math.PI / 2; edge.position.y = 0.032; scene.add(edge);
  }  // CONWAY_INTERSECTIONS: four zebra crossings, furniture-free corners.
  const zebraMat = new THREE.MeshBasicMaterial({ color: 0xe2e8f0 });
  for (const cx of [-28, 28]) for (const cz of [-28, 28]) {
    for (const side of [-7, 7]) for (let i = -3; i <= 3; i++) {
      const a = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.02, 1.6), zebraMat);
      a.position.set(cx + i * 1, 0.04, cz + side); scene.add(a);
      const b = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.02, 0.45), zebraMat);
      b.position.set(cx + side, 0.04, cz + i * 1); scene.add(b);
    }
  }  // CONWAY_ROAD_MARKS: reflective lane paint, clear of crossings.
  const paintY = new THREE.MeshBasicMaterial({ color: 0xfacc15 });
  const paintW = new THREE.MeshBasicMaterial({ color: 0xf8fafc });
  const mark = (w,d,x,z,mat) => { const m=new THREE.Mesh(new THREE.BoxGeometry(w,0.025,d),mat); m.position.set(x,0.07,z); scene.add(m); };
  for (const s of [-1,1]) for (const d of [36,38,40]) {
    mark(0.3,2,0,s*d,paintW); mark(2,0.3,s*d,0,paintW);
    mark(0.22,2.4,-4.8,s*d,paintY); mark(0.22,2.4,4.8,s*d,paintY);
    mark(2.4,0.22,s*d,-4.8,paintY); mark(2.4,0.22,s*d,4.8,paintY);
  }  // CONWAY_TOKYO_TACTILE: yellow guide strips on sidewalks, stop lines before zebras.
  const tactileMat = new THREE.MeshBasicMaterial({ color: 0xfacc15 });
  const tactile = (w,d,x,z) => { const m=new THREE.Mesh(new THREE.BoxGeometry(w,0.025,d),tactileMat); m.position.set(x,0.055,z); scene.add(m); };
  for (const s of [-1,1]) for (const d of [20,38]) {
    tactile(0.35,5,s*8.5,d); tactile(0.35,5,s*8.5,-d);
    tactile(5,0.35,d,s*8.5); tactile(5,0.35,-d,s*8.5);
  }
  const stopMat = new THREE.MeshBasicMaterial({ color: 0xf8fafc });
  const stop = (w,d,x,z) => { const m=new THREE.Mesh(new THREE.BoxGeometry(w,0.025,d),stopMat); m.position.set(x,0.06,z); scene.add(m); };
  for (const s of [-1,1]) { stop(2.2,0.28,2.5,s*17.4); stop(0.28,2.2,s*17.4,2.5); }  const bike = textura(128, 512, (g) => {
    g.fillStyle = "#7f1d2d"; g.fillRect(0, 0, 128, 512);
    g.strokeStyle = "#eafff5"; g.lineWidth = 5;
    g.fillStyle = "#eafff5"; g.fillRect(4, 0, 5, 512); g.fillRect(119, 0, 5, 512);
    for (const x of [38, 90]) { g.beginPath(); g.arc(x, 270, 20, 0, 7); g.stroke(); }
    g.beginPath(); g.moveTo(38, 270); g.lineTo(56, 235); g.lineTo(82, 235); g.lineTo(64, 270); g.lineTo(38, 270);
    g.moveTo(90, 270); g.lineTo(78, 222); g.stroke();
  });
  bike.wrapT = THREE.RepeatWrapping; bike.repeat.set(1, 4);
  const faixa = new THREE.MeshStandardMaterial({ map: bike, roughness: 0.5 });
  for (const x of [-5.7, 5.7]) for (const z of [-38,-20,20,38]) plano(1.1, Math.abs(z)>30?8:6, faixa, x, 0.024, z);
  for (const z of [-5.7, 5.7]) for (const x of [-38,-20,20,38]) plano(Math.abs(x)>30?8:6, 1.1, faixa, x, 0.024, z);


  // CONWAY_LANDSCAPE: layered planting, hedge edge, pale stone and ground uplights.
  const hedgeMat = new THREE.MeshStandardMaterial({ color: 0x10281d, roughness: 1 });
  const stoneMat = new THREE.MeshStandardMaterial({ color: 0xd6d3d1, roughness: 0.8 });
  const uplightMat = new THREE.MeshStandardMaterial({ color: 0xffb454, emissive: 0xffb454, emissiveIntensity: 1.6 });
  const hedgeBox = (w, d, x, z) => { const m = new THREE.Mesh(new THREE.BoxGeometry(w, 0.42, d), hedgeMat); m.position.set(x, 0.42, z); m.castShadow = true; scene.add(m); };
  for (const s of [-1, 1]) {
    for (const d of [36,38,40]) {
      for (const [x, z] of [[0, s * d], [s * d, 0]]) {
        const stone = new THREE.Mesh(new THREE.SphereGeometry(0.17, 8, 6), stoneMat);
        stone.position.set(x + (d % 5.5 ? 0.34 : -0.34), 0.38, z + (d % 5.5 ? -0.2 : 0.2)); stone.scale.y = 0.55; scene.add(stone);
        const up = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.09, 0.1, 10), uplightMat);
        up.position.set(x, 0.36, z); scene.add(up);
      }
    }
  }

  // CONWAY_MEDIAN: flower median divides each avenue outside the plaza/crosswalks.
  const medianSoil = new THREE.MeshStandardMaterial({ color: 0x166534, emissive: 0x052e16, emissiveIntensity: 0.35, roughness: 0.95 });
  const medianCurb = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.55, metalness: 0.15 });
  const medianBox = (w, d, x, z) => {
    const curb = new THREE.Mesh(new THREE.BoxGeometry(w + 0.24, 0.36, d + 0.24), medianCurb);
    curb.position.set(x, 0.18, z); curb.receiveShadow = true; scene.add(curb);
    const soil = new THREE.Mesh(new THREE.BoxGeometry(w, 0.42, d), medianSoil);
    soil.position.set(x, 0.28, z); soil.receiveShadow = true; scene.add(soil);
  };
  const flowerColors = [0xec4899, 0xf59e0b, 0xa855f7, 0xffffff, 0xef4444];
  const flowerGeo = new THREE.SphereGeometry(0.045, 7, 5);
  const shrubGeo = new THREE.IcosahedronGeometry(0.38, 1);
  const shrubMat = new THREE.MeshStandardMaterial({ color: 0x173d28, roughness: 0.95 });
  let flowerIndex = 0;
  const addPlanting = (x, z) => {
    const shrub = new THREE.Mesh(shrubGeo, shrubMat);
    shrub.position.set(x, 0.46, z); shrub.scale.set(1.05, 0.52, 0.9); shrub.rotation.y = flowerIndex * 0.73; shrub.castShadow = true; scene.add(shrub);
    for (let k = 0; k < 0; k++) {
      const c = flowerColors[(flowerIndex + k) % flowerColors.length];
      const flower = new THREE.Mesh(flowerGeo, new THREE.MeshStandardMaterial({ color: c, roughness: 0.7, emissive: c, emissiveIntensity: 0.18 }));
      const a = (flowerIndex * 1.7 + k * 1.256) % 6.283;
      flower.position.set(x + Math.cos(a) * (0.16 + (k % 5) * 0.055), 0.58 + (k % 4) * 0.055, z + Math.sin(a) * (0.16 + (k % 5) * 0.055));
      scene.add(flower);
    }
    flowerIndex++;
  };
  for (const s of [-1, 1]) for (const d of []) { addPlanting(0, s * d); addPlanting(s * d, 0); }
  const postes = [];
  for (const d of [20, 38]) for (const s of [-1, 1]) postes.push([-11.6, s * d], [11.6, s * d], [s * d, -11.6], [s * d, 11.6]);
  const halo = textura(128, 128, (g) => {
    const r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    r.addColorStop(0, "rgba(255,190,110,0.16)"); r.addColorStop(1, "rgba(255,190,110,0)");
    g.fillStyle = r; g.fillRect(0, 0, 128, 128);
  });
  const chao = new THREE.InstancedMesh(new THREE.PlaneGeometry(4.2, 4.2).rotateX(-Math.PI / 2), luz({ map: halo }), postes.length);
  const cone = new THREE.InstancedMesh(new THREE.ConeGeometry(1.8, 4.2, 20, 1, true), luz({ color: 0xffb454, opacity: 0.018, side: THREE.DoubleSide }), postes.length);
  const m = new THREE.Matrix4();
  postes.forEach(([x, z], i) => {
    chao.setMatrixAt(i, m.makeTranslation(x, 0.035, z));
    cone.setMatrixAt(i, m.makeTranslation(x, 2.1, z));
  });
  scene.add(chao);

  for (const [x, z, cor] of [[-18, 13.3, "#14f195"], [-18, -13.3, "#a855f7"], [18, 13.3, "#ff8c1a"], [18, -13.3, "#38bdf8"]]) {
    const frente = textura(512, 256, (g) => {
      g.fillStyle = "#07101f"; g.fillRect(0, 0, 512, 256);
      g.strokeStyle = cor; g.lineWidth = 8; g.shadowColor = cor; g.shadowBlur = 18;
      for (const [px, w] of [[16, 150], [346, 150], [196, 120]]) g.strokeRect(px, 30, w, 216);
      g.shadowBlur = 0; g.fillStyle = cor;
      for (const px of [40, 100, 370, 430]) { g.fillRect(px, 120, 42, 50); g.fillRect(px - 8, 180, 58, 8); }
      g.font = "700 30px system-ui"; g.textAlign = "center"; const lg = g.createLinearGradient(0, 30, 0, 246); lg.addColorStop(0, "#ffd9a0"); lg.addColorStop(1, "#7a4a1c"); g.fillStyle = lg; g.fillRect(200, 34, 112, 208); g.fillStyle = "#04120d"; g.font = "800 24px system-ui"; g.fillText("ABERTO", 256, 62);
    });
    const porta = new THREE.Mesh(new THREE.PlaneGeometry(5.6, 2.8), new THREE.MeshBasicMaterial({ transparent:true, opacity:0, depthWrite:false })); /*PORTA5 invisivel clicavel*/
    porta.position.set(x, 1.6, z); porta.name = "PortaCidade";
    porta.rotation.y = z > 0 ? Math.PI : 0;
    scene.add(porta);
    plano(5.6, 2.6, luz({ map: halo, color: cor }), x, 0.035, z - Math.sign(z) * 1.3);
  }
}

