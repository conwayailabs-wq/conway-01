/**
 * frontend/city/districts.js
 * Architectural Outer Skyline — 4 Distinct Districts rendered via InstancedMesh
 * (Finance NW, Energy SW, Market NE, Residential SE) with:
 *   - Dedicated pure-black-masked emissiveMap (ONLY windows glow at night, never walls)
 *   - Procedural roughnessMap (matte concrete vs reflective glass)
 *   - Architectural rooftop setbacks & spires
 *   - Strictly placed in outer metropolitan ring (radius 30..38), mathematically
 *     clear of all 7 Civic Landmarks, 12 Genesis Plots (#1-#12), and 4 Reserved Plots (#13-#16).
 */
import * as THREE from "three";

function createDistrictPBRMaps(baseTop, baseBot, winWarm, winCool, accentHex, renderer) {
  const w = 128;
  const h = 256;

  // 1. Diffuse facade canvas
  const diffCv = document.createElement("canvas");
  diffCv.width = w;
  diffCv.height = h;
  const dCtx = diffCv.getContext("2d");
  const g = dCtx.createLinearGradient(0, 0, 0, h);
  g.addColorStop(0, baseTop);
  g.addColorStop(1, baseBot);
  dCtx.fillStyle = g;
  dCtx.fillRect(0, 0, w, h);

  // 2. Pure-black emissive mask (ONLY lit windows emit light at night)
  const emCv = document.createElement("canvas");
  emCv.width = w;
  emCv.height = h;
  const eCtx = emCv.getContext("2d");
  eCtx.fillStyle = "#000000";
  eCtx.fillRect(0, 0, w, h);

  // 3. Roughness map (bright = matte concrete ~0.82, dark = reflective glass ~0.16)
  const rghCv = document.createElement("canvas");
  rghCv.width = w;
  rghCv.height = h;
  const rCtx = rghCv.getContext("2d");
  rCtx.fillStyle = "#d4d4d4";
  rCtx.fillRect(0, 0, w, h);

  // 4. Bump/Height map (recessed window bays = dark, raised concrete mullions/spandrels = bright)
  const bmpCv = document.createElement("canvas");
  bmpCv.width = w;
  bmpCv.height = h;
  const bCtx = bmpCv.getContext("2d");
  bCtx.fillStyle = "#c8c8c8";
  bCtx.fillRect(0, 0, w, h);

  // Structural concrete spandrels & vertical mullions
  dCtx.fillStyle = "rgba(10, 15, 28, 0.52)";
  bCtx.fillStyle = "#ffffff";
  for (let y = 0; y < h; y += 16) {
    dCtx.fillRect(0, y, w, 3);
    bCtx.fillRect(0, y, w, 3);
  }
  for (let x = 0; x < w; x += 16) {
    dCtx.fillRect(x, 0, 2, h);
    bCtx.fillRect(x, 0, 2, h);
  }

  for (let y = 4; y < h - 6; y += 16) {
    // Mechanical / accent floor band every 4 stories
    if (y % 64 < 16) {
      dCtx.fillStyle = accentHex;
      dCtx.globalAlpha = 0.55;
      dCtx.fillRect(2, y + 3, w - 4, 4);
      dCtx.globalAlpha = 1.0;

      eCtx.fillStyle = accentHex;
      eCtx.globalAlpha = 0.75;
      eCtx.fillRect(2, y + 3, w - 4, 3);
      eCtx.globalAlpha = 1.0;

      bCtx.fillStyle = "#606060";
      bCtx.fillRect(2, y + 2, w - 4, 6);
      continue;
    }

    for (let x = 4; x < w - 6; x += 16) {
      // Every window pane is smooth reflective glass in roughnessMap & recessed in bumpMap
      rCtx.fillStyle = "#202020";
      rCtx.fillRect(x, y, 10, 9);
      bCtx.fillStyle = "#242424";
      bCtx.fillRect(x, y, 10, 9);

      // Deterministic pseudo-random occupancy per window
      const hash = Math.sin(x * 19.31 + y * 91.17) * 43758.5453;
      const frac = hash - Math.floor(hash);

      // Daytime subtle glass reflection tint on diffuse
      dCtx.fillStyle = frac > 0.5 ? "rgba(148, 197, 255, 0.35)" : "rgba(30, 58, 95, 0.55)";
      dCtx.fillRect(x, y, 10, 9);

      // Nighttime lit windows ONLY in emissiveMap (walls stay #000000!)
      if (frac > 0.42) {
        eCtx.fillStyle = frac > 0.72 ? winWarm : winCool;
        eCtx.globalAlpha = 0.55 + (frac - 0.42) * 0.75;
        eCtx.fillRect(x + 1, y + 1, 8, 7);
        eCtx.globalAlpha = 1.0;
      }
    }
  }

  const maxAniso = Math.min(4, renderer.capabilities.getMaxAnisotropy());
  const map = new THREE.CanvasTexture(diffCv);
  map.colorSpace = THREE.SRGBColorSpace;
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  map.anisotropy = maxAniso;

  const emissiveMap = new THREE.CanvasTexture(emCv);
  emissiveMap.colorSpace = THREE.SRGBColorSpace;
  emissiveMap.wrapS = emissiveMap.wrapT = THREE.RepeatWrapping;
  emissiveMap.anisotropy = maxAniso;

  const roughnessMap = new THREE.CanvasTexture(rghCv);
  roughnessMap.wrapS = roughnessMap.wrapT = THREE.RepeatWrapping;
  roughnessMap.anisotropy = maxAniso;

  const bumpMap = new THREE.CanvasTexture(bmpCv);
  bumpMap.wrapS = bumpMap.wrapT = THREE.RepeatWrapping;
  bumpMap.anisotropy = maxAniso;

  return { map, emissiveMap, roughnessMap, bumpMap };
}

// Outer Metropolitan Horizon Ring (radius 30..39):
// Strictly clear of all 7 Civic Buildings, 12 Genesis Plots (#1-#12), and 4 Reserved Plots (#13-#16 at +-13.2, +-23.5).
const DISTRICT_SPECS = {
  finance: {
    coords: [
      [-31.5, -10.5, 2.2, 8.2, 2.2], [-33.0, -17.5, 2.4, 9.6, 2.4], [-29.8, -26.8, 2.5, 10.4, 2.5],
      [-21.5, -31.8, 2.3, 8.8, 2.3], [-12.5, -33.2, 2.1, 7.6, 2.1], [-34.0, -3.8, 2.0, 7.2, 2.0],
    ],
    colors: ["#1e3a5f", "#0f172a", "#fde68a", "#93c5fd", "#9945ff"],
    metalness: 0.45,
    roughness: 0.85,
    geoType: "box",
  },
  energy: {
    coords: [
      [-31.5, 10.5, 2.0, 7.2, 2.0], [-33.0, 17.8, 2.2, 8.4, 2.2], [-29.6, 26.8, 2.3, 8.8, 2.3],
      [-21.5, 31.8, 2.1, 7.5, 2.1], [-12.5, 33.2, 2.0, 6.6, 2.0], [-34.0, 3.8, 1.9, 6.8, 1.9],
    ],
    colors: ["#334155", "#1e293b", "#fdba74", "#fef08a", "#ff6600"],
    metalness: 0.42,
    roughness: 0.88,
    geoType: "hex",
  },
  market: {
    coords: [
      [31.5, -10.5, 2.6, 6.4, 2.3], [33.0, -17.5, 2.7, 7.4, 2.4], [29.8, -26.8, 2.6, 8.0, 2.5],
      [21.5, -31.8, 2.5, 7.0, 2.3], [12.5, -33.2, 2.3, 6.4, 2.2], [34.0, -3.8, 2.4, 6.0, 2.2],
    ],
    colors: ["#164e63", "#0c2d48", "#a7f3d0", "#7dd3fc", "#14f195"],
    metalness: 0.38,
    roughness: 0.82,
    geoType: "box",
  },
  residential: {
    coords: [
      [31.5, 10.5, 2.3, 6.6, 2.2], [33.0, 17.8, 2.4, 7.6, 2.3], [29.6, 26.8, 2.5, 8.2, 2.4],
      [21.5, 31.8, 2.3, 7.2, 2.2], [12.5, 33.2, 2.2, 6.2, 2.1], [34.0, 3.8, 2.1, 6.4, 2.1],
    ],
    colors: ["#475569", "#334155", "#fde68a", "#fed7aa", "#f59e0b"],
    metalness: 0.22,
    roughness: 0.90,
    geoType: "box",
  },
};

export function createDistrictsSkyline(scene, renderer, qualityProfile) {
  const dummy = new THREE.Object3D();
  const districtMeshes = [];
  const districtMats = [];
  const setbackCoords = [];
  const crownCoords = [];
  const podiumCoords = [];
  const spireCoords = [];

  for (const [name, spec] of Object.entries(DISTRICT_SPECS)) {
    const { map, emissiveMap, roughnessMap, bumpMap } = createDistrictPBRMaps(...spec.colors, renderer);
    const mat = new THREE.MeshStandardMaterial({
      color: 0xe2e8f0,
      map,
      emissiveMap,
      roughnessMap,
      bumpMap,
      bumpScale: 0.14,
      emissive: new THREE.Color(0xffffff),
      emissiveIntensity: 0.05,
      metalness: spec.metalness,
      roughness: spec.roughness,
    });
    districtMats.push(mat);

    const geo = spec.geoType === "hex"
      ? new THREE.CylinderGeometry(0.52, 0.62, 1.0, 6)
      : new THREE.BoxGeometry(1.0, 1.0, 1.0);

    const inst = new THREE.InstancedMesh(geo, mat, spec.coords.length);
    inst.castShadow = false;
    inst.receiveShadow = true;
    inst.name = `district_${name}`;

    spec.coords.forEach(([x, z, w, h, d], idx) => {
      const rotY = (idx % 3) * 0.04;
      dummy.position.set(x, h / 2, z);
      dummy.rotation.set(0, rotY, 0);
      dummy.scale.set(w, h, d);
      dummy.updateMatrix();
      inst.setMatrixAt(idx, dummy.matrix);

      // Ground-level architectural podium/plinth + contact grounding
      const ph = 0.85 + (idx % 2) * 0.35;
      podiumCoords.push({ x, y: ph / 2, z, w: w * 1.18, h: ph, d: d * 1.18, rotY });

      // Architectural rooftop setback / mechanical penthouse
      const sh = 0.65 + (idx % 3) * 0.35;
      setbackCoords.push({ x, y: h + sh / 2, z, w: w * 0.62, h: sh, d: d * 0.62, rotY });
      crownCoords.push({ x, y: h + sh + 0.07, z, w: w * 0.58, d: d * 0.58, rotY, hex: spec.colors[4] });

      // Tallest towers get slender architectural communication spires
      if (h >= 7.5) {
        const spH = 1.6 + (idx % 3) * 0.65;
        spireCoords.push({ x, y: h + sh + spH / 2, z, h: spH });
      }
    });
    inst.instanceMatrix.needsUpdate = true;
    inst.computeBoundingSphere();
    scene.add(inst);
    districtMeshes.push({ inst, fullCount: spec.coords.length });
  }

  // Ground-level architectural podiums (1 InstancedMesh draw call)
  const podiumMat = new THREE.MeshStandardMaterial({
    color: 0x1e293b,
    roughness: 0.72,
    metalness: 0.38,
  });
  const podiumInst = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), podiumMat, podiumCoords.length);
  podiumInst.receiveShadow = true;
  podiumCoords.forEach((p, idx) => {
    dummy.position.set(p.x, p.y, p.z);
    dummy.rotation.set(0, p.rotY, 0);
    dummy.scale.set(p.w, p.h, p.d);
    dummy.updateMatrix();
    podiumInst.setMatrixAt(idx, dummy.matrix);
  });
  podiumInst.instanceMatrix.needsUpdate = true;
  podiumInst.computeBoundingSphere();
  scene.add(podiumInst);

  // Soft contact shadow pads under district towers (grounds skyscrapers into terrain)
  const contactCv = document.createElement("canvas");
  contactCv.width = 64; contactCv.height = 64;
  const cCtx = contactCv.getContext("2d");
  const cGrad = cCtx.createRadialGradient(32, 32, 6, 32, 32, 32);
  cGrad.addColorStop(0, "rgba(2, 6, 23, 0.55)");
  cGrad.addColorStop(0.65, "rgba(2, 6, 23, 0.25)");
  cGrad.addColorStop(1, "rgba(2, 6, 23, 0.0)");
  cCtx.fillStyle = cGrad;
  cCtx.fillRect(0, 0, 64, 64);
  const contactTex = new THREE.CanvasTexture(contactCv);
  const contactMat = new THREE.MeshBasicMaterial({
    map: contactTex,
    transparent: true,
    depthWrite: false,
  });
  const contactInst = new THREE.InstancedMesh(new THREE.PlaneGeometry(1, 1), contactMat, podiumCoords.length);
  podiumCoords.forEach((p, idx) => {
    dummy.position.set(p.x, 0.02, p.z);
    dummy.rotation.set(-Math.PI / 2, 0, p.rotY);
    dummy.scale.set(p.w * 1.65, p.d * 1.65, 1);
    dummy.updateMatrix();
    contactInst.setMatrixAt(idx, dummy.matrix);
  });
  contactInst.instanceMatrix.needsUpdate = true;
  contactInst.computeBoundingSphere();
  scene.add(contactInst);

  // Rooftop communication spires & red aviation beacon tips
  const spireMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, metalness: 0.85, roughness: 0.25 });
  const beaconMat = new THREE.MeshBasicMaterial({ color: 0xef4444 });
  const spireInst = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.02, 0.06, 1, 6), spireMat, Math.max(1, spireCoords.length));
  const beaconInst = new THREE.InstancedMesh(new THREE.SphereGeometry(0.09, 6, 6), beaconMat, Math.max(1, spireCoords.length));
  spireCoords.forEach((sp, idx) => {
    dummy.position.set(sp.x, sp.y, sp.z);
    dummy.rotation.set(0, 0, 0);
    dummy.scale.set(1, sp.h, 1);
    dummy.updateMatrix();
    spireInst.setMatrixAt(idx, dummy.matrix);

    dummy.position.set(sp.x, sp.y + sp.h / 2 + 0.06, sp.z);
    dummy.scale.set(1, 1, 1);
    dummy.updateMatrix();
    beaconInst.setMatrixAt(idx, dummy.matrix);
  });
  spireInst.count = spireCoords.length;
  beaconInst.count = spireCoords.length;
  spireInst.instanceMatrix.needsUpdate = true;
  beaconInst.instanceMatrix.needsUpdate = true;
  spireInst.computeBoundingSphere();
  beaconInst.computeBoundingSphere();
  scene.add(spireInst);
  scene.add(beaconInst);

  // Architectural rooftop mechanical penthouses (1 InstancedMesh draw call)
  const setbackGeo = new THREE.BoxGeometry(1, 1, 1);
  const setbackMat = new THREE.MeshStandardMaterial({
    color: 0x334155,
    roughness: 0.65,
    metalness: 0.45,
  });
  const setbackInst = new THREE.InstancedMesh(setbackGeo, setbackMat, setbackCoords.length);
  setbackInst.castShadow = false;
  setbackInst.receiveShadow = true;
  setbackCoords.forEach((s, idx) => {
    dummy.position.set(s.x, s.y, s.z);
    dummy.rotation.set(0, s.rotY, 0);
    dummy.scale.set(s.w, s.h, s.d);
    dummy.updateMatrix();
    setbackInst.setMatrixAt(idx, dummy.matrix);
  });
  setbackInst.instanceMatrix.needsUpdate = true;
  setbackInst.computeBoundingSphere();
  scene.add(setbackInst);

  // Subtle rooftop accent trims (only glow at night)
  const crownGeo = new THREE.BoxGeometry(1, 0.12, 1);
  const crownMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    emissive: new THREE.Color(0xffffff),
    emissiveIntensity: 0.15,
    roughness: 0.3,
    metalness: 0.6,
  });
  const crownInst = new THREE.InstancedMesh(crownGeo, crownMat, crownCoords.length);
  const tmpColor = new THREE.Color();
  crownCoords.forEach((c, idx) => {
    dummy.position.set(c.x, c.y, c.z);
    dummy.rotation.set(0, c.rotY, 0);
    dummy.scale.set(c.w, 1, c.d);
    dummy.updateMatrix();
    crownInst.setMatrixAt(idx, dummy.matrix);
    crownInst.setColorAt(idx, tmpColor.set(c.hex));
  });
  crownInst.instanceMatrix.needsUpdate = true;
  if (crownInst.instanceColor) crownInst.instanceColor.needsUpdate = true;
  crownInst.computeBoundingSphere();
  scene.add(crownInst);

  function setNightFactor(nightFactor) {
    // Windows remain dark by day (0.04) and glow crisply at night (1.25) while walls stay matte/dark
    const winIntensity = 0.04 + nightFactor * 1.25;
    for (const mat of districtMats) {
      mat.emissiveIntensity = winIntensity;
    }
    crownMat.emissiveIntensity = 0.12 + nightFactor * 0.95;
  }

  function applyQuality(low) {
    for (const dm of districtMeshes) {
      dm.inst.count = low ? Math.ceil(dm.fullCount / 2) : dm.fullCount;
      dm.inst.castShadow = false;
    }
    setbackInst.count = low ? Math.ceil(setbackCoords.length / 2) : setbackCoords.length;
    crownInst.count = low ? Math.ceil(crownCoords.length / 2) : crownCoords.length;
    podiumInst.count = low ? Math.ceil(podiumCoords.length / 2) : podiumCoords.length;
    contactInst.visible = !low;
    spireInst.visible = !low;
    beaconInst.visible = !low;
  }

  applyQuality(Boolean(qualityProfile && qualityProfile.lowGraphics));

  return {
    setNightFactor,
    applyQuality,
  };
}
