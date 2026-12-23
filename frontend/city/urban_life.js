/**
 * frontend/city/urban_life.js
 * 1. Real GT Supercar Traffic (/static/city/assets/glb/city_supercar.glb, 4.32m scale) in 3 Clearcoat Colors:
 *      - Cinza Metálico (Titanium Gunmetal Clearcoat)
 *      - Preto Obsidiana (Jet Obsidian Clearcoat)
 *      - Vermelho Desportivo (Rosso Corsa Clearcoat)
 *    Real Automotive Physics ("movimento de carro de verdade"):
 *      - Filleted circular-arc urban street circuits (zero 90° snaps, zero building/plaza collisions)
 *      - Pre-corner braking + apex cornering speed + smooth throttle acceleration out of turns
 *      - Car-ahead spacing radar + courteous pedestrian braking for Conway-01 & Player
 *      - True wheel rolling kinematics (omega = v / R) + Ackermann front-wheel steering (+/- 28 deg)
 *      - Dynamic chassis suspension pitch (braking nose-dive / throttle squat) & centrifugal corner roll
 *      - Xenon LED headlights + asphalt beam pools, flaring LED red brake lights, & 1.7 Hz amber turn signals
 * 2. Street Furniture (14m plaza bollards, benches, boulevard traffic signals).
 * 3. GTA Tactical Mini-Radar (streets, 9 live zones, live supercar blips, Conway-01 dot, player cone).
 */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";

// Exact GT Supercar physical constants (from city_supercar.glb 1:1 meter build)
const WHEELBASE_M = 2.467;   // z_front (+1.214) - z_rear (-1.253)
const WHEEL_RADIUS_M = 0.344;
const Z_FRONT = 1.214;
const Z_REAR = -1.253;
const TRACK_FRONT = 0.892;
const TRACK_REAR = 0.942;

const SUPERCAR_PALETTES = [
  { name: "Cinza",    hex: 0x8a919c, metalness: 0.35, roughness: 0.42, radar: "#cbd5e1" }, // GT3 RS Silver-Grey Metallic
  { name: "Preto",    hex: 0x0a0d12, metalness: 0.35, roughness: 0.42, radar: "#64748b" }, // Jet Obsidian Black
  { name: "Vermelho", hex: 0xd90416, metalness: 0.35, roughness: 0.42, radar: "#ef4444" }, // Rosso Corsa Sport Red
];

/**
 * Compiles a closed polygon of street waypoints into an arc-length parameterized smooth path
 * with true circular corner fillets (radius R) and exact signed curvature kappa(s).
 */
function buildFilletedCircuit(pts2D, defaultRadius = 4.4) {
  const N = pts2D.length;
  const poly = [];

  for (let i = 0; i < N; i++) {
    const prev = pts2D[(i - 1 + N) % N];
    const curr = pts2D[i];
    const next = pts2D[(i + 1) % N];

    const vIn = new THREE.Vector2(curr.x - prev.x, curr.z - prev.z);
    const vOut = new THREE.Vector2(next.x - curr.x, next.z - curr.z);
    const lenIn = vIn.length();
    const lenOut = vOut.length();
    vIn.divideScalar(Math.max(0.001, lenIn));
    vOut.divideScalar(Math.max(0.001, lenOut));

    const dot = Math.max(-0.999, Math.min(0.999, vIn.dot(vOut)));
    const turnAngle = Math.acos(dot); // ~ PI/2 for 90-deg street corners
    const rWanted = curr.r ?? defaultRadius;

    if (turnAngle < 0.08) {
      poly.push({ x: curr.x, z: curr.z, kappa: 0, isCorner: false });
      continue;
    }

    const halfSub = (Math.PI - turnAngle) * 0.5;
    const maxTan = Math.min(lenIn, lenOut) * 0.44;
    const tanDist = Math.min(maxTan, rWanted / Math.max(0.15, Math.tan(halfSub)));
    const radius = tanDist * Math.tan(halfSub);

    const pStart = new THREE.Vector2(curr.x - vIn.x * tanDist, curr.z - vIn.y * tanDist);
    const pEnd = new THREE.Vector2(curr.x + vOut.x * tanDist, curr.z + vOut.y * tanDist);

    // Cross product in XZ plane determines left vs right turn sign
    const cross = vIn.x * vOut.y - vIn.y * vOut.x; // >0 = clockwise in screen (X right, Z down), i.e. right turn
    const turnSign = cross >= 0 ? -1 : 1;
    // Normal pointing toward arc center
    const nIn = cross >= 0 ? new THREE.Vector2(-vIn.y, vIn.x) : new THREE.Vector2(vIn.y, -vIn.x);
    const center = new THREE.Vector2(pStart.x + nIn.x * radius, pStart.y + nIn.y * radius);

    const ang0 = Math.atan2(pStart.y - center.y, pStart.x - center.x);
    let ang1 = Math.atan2(pEnd.y - center.y, pEnd.x - center.x);
    let dAng = ang1 - ang0;
    while (dAng > Math.PI) dAng -= Math.PI * 2;
    while (dAng < -Math.PI) dAng += Math.PI * 2;

    const steps = 14;
    const signedKappa = turnSign / Math.max(1.2, radius);
    for (let s = 0; s <= steps; s++) {
      const a = ang0 + (dAng * s) / steps;
      poly.push({
        x: center.x + Math.cos(a) * radius,
        z: center.y + Math.sin(a) * radius,
        kappa: signedKappa,
        isCorner: true,
        turnDir: cross >= 0 ? 1 : -1, // +1 right blinker, -1 left blinker
      });
    }
  }

  // Build dense uniform ~0.5m arc-length lookup table so sampling at distance s is O(1) & jitter-free!
  const samples = [];
  let totalLen = 0;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i];
    const b = poly[(i + 1) % poly.length];
    const segLen = Math.hypot(b.x - a.x, b.z - a.z);
    if (segLen < 0.01) continue;
    const subCount = Math.max(1, Math.ceil(segLen / 0.5));
    const yaw = Math.atan2(b.x - a.x, b.z - a.z);
    for (let k = 0; k < subCount; k++) {
      const f = k / subCount;
      samples.push({
        s: totalLen + segLen * f,
        x: a.x + (b.x - a.x) * f,
        z: a.z + (b.z - a.z) * f,
        yaw,
        kappa: a.kappa + (b.kappa - a.kappa) * f,
        turnDir: a.isCorner ? a.turnDir : (b.isCorner && f > 0.6 ? b.turnDir : 0),
      });
    }
    totalLen += segLen;
  }

  // Precompute lookahead distance to upcoming corner for realistic pre-corner braking & early turn signals!
  const M = samples.length;
  for (let i = 0; i < M; i++) {
    let distToCorner = 99;
    let upcomingTurnDir = 0;
    for (let look = 0; look < 26; look++) {
      const sp = samples[(i + look) % M];
      if (Math.abs(sp.kappa) > 0.06) {
        distToCorner = look * (totalLen / M);
        upcomingTurnDir = sp.turnDir;
        break;
      }
    }
    samples[i].distToCorner = distToCorner;
    samples[i].upcomingTurnDir = upcomingTurnDir;
  }

  function sampleAt(sRaw) {
    let s = sRaw % totalLen;
    if (s < 0) s += totalLen;
    const approxIdx = Math.min(M - 1, Math.floor((s / totalLen) * M));
    const p0 = samples[approxIdx];
    const p1 = samples[(approxIdx + 1) % M];
    let ds = p1.s - p0.s;
    if (ds <= 0) ds += totalLen;
    const f = ds > 0.0001 ? Math.max(0, Math.min(1, (s - p0.s) / ds)) : 0;

    let dyaw = p1.yaw - p0.yaw;
    while (dyaw > Math.PI) dyaw -= Math.PI * 2;
    while (dyaw < -Math.PI) dyaw += Math.PI * 2;

    return {
      x: p0.x + (p1.x - p0.x) * f,
      z: p0.z + (p1.z - p0.z) * f,
      yaw: p0.yaw + dyaw * f,
      kappa: p0.kappa + (p1.kappa - p0.kappa) * f,
      distToCorner: p0.distToCorner,
      upcomingTurnDir: p0.upcomingTurnDir,
    };
  }

  return { totalLen, sampleAt };
}

/**
 * Builds ONE merged BufferGeometry for the 10-spoke satin-black forged GT wheel (matching reference photo!)
 */
const _mergedRimCache = new Map();
function getMergedRimGeometry(outSign) {
  if (_mergedRimCache.has(outSign)) return _mergedRimCache.get(outSign);
  const parts = [];
  const cap = new THREE.CylinderGeometry(0.062, 0.062, 0.070, 12);
  cap.rotateZ(Math.PI / 2);
  cap.translate(outSign * 0.032, 0, 0);
  parts.push(cap.toNonIndexed());

  const lip = new THREE.TorusGeometry(0.240, 0.018, 6, 22);
  lip.rotateY(Math.PI / 2);
  lip.translate(outSign * 0.044, 0, 0);
  parts.push(lip.toNonIndexed());

  const disc = new THREE.CylinderGeometry(0.185, 0.185, 0.024, 14);
  disc.rotateZ(Math.PI / 2);
  parts.push(disc.toNonIndexed());

  // 10 crisp Y-paired forged motorsport spokes (GT3 RS style)
  for (let k = 0; k < 10; k++) {
    const ang = (k / 10) * Math.PI * 2 + (k % 2 === 0 ? 0.06 : -0.06);
    const spoke = new THREE.BoxGeometry(0.026, 0.225, 0.022);
    spoke.rotateX(-ang);
    spoke.translate(outSign * 0.042, Math.cos(ang) * 0.115, Math.sin(ang) * 0.115);
    parts.push(spoke.toNonIndexed());
  }
  for (const g of parts) g.deleteAttribute("uv");
  const merged = mergeGeometries(parts, false);
  merged.computeVertexNormals();
  _mergedRimCache.set(outSign, merged);
  return merged;
}

function buildForgedWheelHub(rimMat, caliperMat, _darkBarrelMat, isLeft) {
  const steerPivot = new THREE.Group();
  const spinGroup = new THREE.Group();
  steerPivot.add(spinGroup);

  const outSign = isLeft ? 1 : -1;
  const alloyWheel = new THREE.Mesh(getMergedRimGeometry(outSign), rimMat);
  spinGroup.add(alloyWheel);

  // Stationary performance red brake caliper mounted inside rim knuckle
  const caliper = new THREE.Mesh(new THREE.BoxGeometry(0.048, 0.10, 0.065), caliperMat);
  caliper.position.set(outSign * 0.020, 0.04, -0.105);
  steerPivot.add(caliper);

  return { steerPivot, spinGroup };
}

function createSupercarMaterial(p) {
  const mat = new THREE.MeshPhysicalMaterial({
    color: p.hex,
    metalness: p.metalness,
    roughness: p.roughness,
    clearcoat: 0.35, // pintura acetinada
    clearcoatRoughness: 0.3,
    reflectivity: 0.4,
    envMapIntensity: 0.4,
  });
  mat.onBeforeCompile = (shader) => {
    shader.vertexShader =
      `varying vec3 vCarPos;\nvarying vec3 vCarNrm;\n` +
      shader.vertexShader.replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>\n  vCarPos = position;\n  vCarNrm = normalize(normal);`
      );
    shader.fragmentShader =
      `varying vec3 vCarPos;\nvarying vec3 vCarNrm;\n` +
      shader.fragmentShader
        .replace(
          "#include <color_fragment>",
          `#include <color_fragment>
          float ax = abs(vCarPos.x);
          float cy = vCarPos.y;
          float cz = vCarPos.z;
          vec3 n = normalize(vCarNrm);

          // Anti-aliased per-pixel rubber tires, wheel-wells, carbon splitter/intakes/NACA ducts/louvers/side stripe/GT wing
          float dFront = length(vec2(cz - 1.214, cy - 0.344));
          float dRear  = length(vec2(cz + 1.253, cy - 0.349));
          float wheelM = (1.0 - smoothstep(0.39, 0.44, min(dFront, dRear))) * smoothstep(0.50, 0.57, ax);
          float skirtM = 1.0 - smoothstep(0.150, 0.180, cy);
          float wingM  = smoothstep(1.06, 1.12, cy) * (1.0 - smoothstep(-1.74, -1.62, cz));

          // Front bumper 3 lower air intake grilles + carbon front lip
          float frontGrille = smoothstep(1.74, 1.84, cz) * (1.0 - smoothstep(0.39, 0.45, cy)) * (1.0 - smoothstep(0.76, 0.84, ax));
          // Hood NACA brake cooling ducts + front fender louvers
          float nacaDuct = smoothstep(1.16, 1.22, cz) * (1.0 - smoothstep(1.48, 1.54, cz))
                         * smoothstep(0.20, 0.23, ax) * (1.0 - smoothstep(0.35, 0.39, ax)) * smoothstep(0.56, 0.62, cy);
          float fenderLouver = smoothstep(1.00, 1.06, cz) * (1.0 - smoothstep(1.42, 1.48, cz))
                             * smoothstep(0.64, 0.68, ax) * (1.0 - smoothstep(0.82, 0.86, ax)) * smoothstep(0.62, 0.68, cy);
          // Rear quarter side air intake scoop + matte black lower GT door stripe
          float sideScoop = smoothstep(-0.98, -0.90, cz) * (1.0 - smoothstep(-0.52, -0.44, cz))
                          * smoothstep(0.45, 0.50, cy) * (1.0 - smoothstep(0.75, 0.81, cy)) * smoothstep(0.75, 0.82, ax);
          float sideStripe = smoothstep(-0.88, -0.82, cz) * (1.0 - smoothstep(0.68, 0.74, cz))
                           * smoothstep(0.23, 0.26, cy) * (1.0 - smoothstep(0.34, 0.37, cy)) * smoothstep(0.84, 0.88, ax);

          float carbonMask = clamp(max(max(max(wheelM, skirtM), wingM), max(max(frontGrille, nacaDuct), max(fenderLouver, max(sideScoop, sideStripe)))), 0.0, 1.0);

          // Anti-aliased per-pixel tinted automotive glass (windshield + curved coupe side glass + rear fastback)
          float ws = smoothstep(0.14, 0.22, cz) * (1.0 - smoothstep(0.90, 0.98, cz))
                   * smoothstep(0.87, 0.92, cy) * (1.0 - smoothstep(1.22, 1.27, cy))
                   * (1.0 - smoothstep(0.56, 0.63, ax)) * smoothstep(0.32, 0.44, n.y) * smoothstep(0.20, 0.32, n.z);
          float sg = smoothstep(-0.80, -0.70, cz) * (1.0 - smoothstep(0.34, 0.44, cz))
                   * smoothstep(0.90, 0.94, cy) * (1.0 - smoothstep(1.18, 1.23, cy))
                   * smoothstep(0.54, 0.60, ax) * (1.0 - smoothstep(0.75, 0.80, ax)) * smoothstep(0.50, 0.64, abs(n.x));
          float rg = smoothstep(-1.35, -1.25, cz) * (1.0 - smoothstep(-0.48, -0.38, cz))
                   * smoothstep(0.96, 1.01, cy) * (1.0 - smoothstep(1.22, 1.27, cy))
                   * (1.0 - smoothstep(0.46, 0.54, ax)) * smoothstep(0.40, 0.52, n.y) * smoothstep(0.14, 0.26, -n.z);
          float glassMask = clamp(max(max(ws, sg), rg), 0.0, 1.0) * (1.0 - carbonMask);

          diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.015, 0.025, 0.045), glassMask);
          diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.032, 0.035, 0.042), carbonMask);
          `
        )
        .replace(
          "#include <roughnessmap_fragment>",
          `#include <roughnessmap_fragment>
          roughnessFactor = mix(roughnessFactor, 0.05, glassMask);
          roughnessFactor = mix(roughnessFactor, 0.84, carbonMask);
          `
        )
        .replace(
          "#include <metalnessmap_fragment>",
          `#include <metalnessmap_fragment>
          metalnessFactor = mix(metalnessFactor, 0.14, glassMask);
          metalnessFactor = mix(metalnessFactor, 0.10, carbonMask);
          `
        );
  };
  return mat;
}

export function buildUrbanLife(scene, externalGltfLoader = null) {
  const group = new THREE.Group();
  group.name = "UrbanLife";
  scene.add(group);

  // ── 1. Street Furniture: Steel Plaza Bollards, Modern Benches & Boulevard Traffic Signals ──
  const steelMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.88, roughness: 0.22 });
  const ledCyan = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
  const woodDark = new THREE.MeshStandardMaterial({ color: 0x26201c, roughness: 0.78 });

  const bollardAngles = [
    0.35, 0.78, 1.22,
    Math.PI / 2 + 0.35, Math.PI / 2 + 0.78, Math.PI / 2 + 1.22,
    Math.PI + 0.35, Math.PI + 0.78, Math.PI + 1.22,
    Math.PI * 1.5 + 0.35, Math.PI * 1.5 + 0.78, Math.PI * 1.5 + 1.22,
  ];
  for (const ang of bollardAngles) {
    const bx = Math.cos(ang) * 13.7;
    const bz = Math.sin(ang) * 13.7;
    const post = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.10, 0.85, 8), steelMat);
    post.position.set(bx, 0.42, bz);
    post.castShadow = true;
    const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.085, 0.085, 0.08, 8), ledCyan);
    cap.position.set(bx, 0.84, bz);
    group.add(post, cap);
  }

  for (const [bx, bz, rot] of []) {
    const bench = new THREE.Group();
    bench.position.set(bx, 0.05, bz);
    bench.rotation.y = rot;
    const seat = new THREE.Mesh(new THREE.BoxGeometry(2.1, 0.12, 0.58), woodDark);
    seat.position.y = 0.45;
    seat.castShadow = true;
    const legL = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.45, 0.52), steelMat);
    legL.position.set(-0.85, 0.22, 0);
    const legR = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.45, 0.52), steelMat);
    legR.position.set(0.85, 0.22, 0);
    bench.add(seat, legL, legR);
    group.add(bench);
  }

  const redSigMat = new THREE.MeshBasicMaterial({ color: 0xef4444 });
  const greenSigMat = new THREE.MeshBasicMaterial({ color: 0x14f195 });
  for (const [tx, tz] of [[-23.9, 23.9], [23.9, 23.9], [-23.9, -23.9], [23.9, -23.9]]) {
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.11, 5.4, 8), steelMat);
    pole.position.set(tx, 2.7, tz);
    const arm = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.12, 0.12), steelMat);
    arm.position.set(tx + (tx > 0 ? -1.1 : 1.1), 5.2, tz);
    const box = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.85, 0.26), steelMat);
    box.position.set(tx + (tx > 0 ? -2.1 : 2.1), 4.9, tz);
    const lightDot = new THREE.Mesh(new THREE.SphereGeometry(0.10, 8, 8), tx * tz > 0 ? greenSigMat : redSigMat);
    lightDot.position.set(tx + (tx > 0 ? -2.1 : 2.1), 4.75, tz + 0.14);
    group.add(pole, arm, box, lightDot);
  }

  // ── 2. Real GT Supercar Circuits (Collision-Free Filleted Urban Avenues) ──
  // Circuit A: Inner Boulevard + South Grand Avenue Plaza Showcase Turnaround (3 cars: Vermelho, Cinza, Preto)
  const circuitA = buildFilletedCircuit([{x:27.8,z:2.2,r:4.5},{x:18,z:2.2,r:4.5},{x:12.7,z:12.7,r:4.5},{x:2.2,z:18,r:4.5},{x:-12.7,z:12.7,r:4.5},{x:-18,z:-2.2,r:4.5},{x:-12.7,z:-12.7,r:4.5},{x:-2.2,z:-18,r:4.5},{x:12.7,z:-12.7,r:4.5},{x:27.8,z:-2.2,r:4.5},{x:27.8,z:25.8,r:4.5},{x:-27.8,z:25.8,r:4.5},{x:-27.8,z:-25.8,r:4.5},{x:27.8,z:-25.8,r:4.5}],4.4);






  // Circuit B: Outer Opposing Boulevard Lane (3 cars: Preto, Vermelho, Cinza)
  const circuitB = buildFilletedCircuit([
    { x: -32.2, z: -34.2, r: 5.0 },
    { x:  31.4, z: -34.2, r: 5.0 },
    { x:  31.4, z:  29.6, r: 5.0 },
    { x: -32.2, z:  29.6, r: 5.0 },
  ], 5.0);

  // Shared PBR automotive materials (with per-pixel GPU glass/carbon masking)
  const paintMats = SUPERCAR_PALETTES.map((p) => createSupercarMaterial(p));
  // Gloss-black 10-spoke forged motorsport rims + Yellow/Gold PCCB brake calipers (matching GT3 RS photo!)
  const rimMat = new THREE.MeshStandardMaterial({
    color: 0x161a22,
    metalness: 0.78,
    roughness: 0.22,
  });
  const darkBarrelMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.7, roughness: 0.4 });
  const caliperMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, metalness: 0.45, roughness: 0.26 });
  const headlightMat = new THREE.MeshBasicMaterial({ color: 0xf0f9ff });
  const amberOnMat = new THREE.MeshBasicMaterial({ color: 0xfbbf24 });
  const amberOffMat = new THREE.MeshBasicMaterial({ color: 0x291d06 });

  // Wet-asphalt projected headlight beam texture (feathers smoothly to 0 well inside edges — zero rectangle seam!)
  const beamCanvas = document.createElement("canvas");
  beamCanvas.width = 256;
  beamCanvas.height = 256;
  const bctx = beamCanvas.getContext("2d");
  const grad = bctx.createRadialGradient(128, 128, 8, 128, 128, 120);
  grad.addColorStop(0.0, "rgba(224, 242, 254, 0.28)");
  grad.addColorStop(0.45, "rgba(186, 230, 253, 0.10)");
  grad.addColorStop(1.0, "rgba(56, 189, 248, 0.0)");
  bctx.fillStyle = grad;
  bctx.fillRect(0, 0, 256, 256);
  const beamTex = new THREE.CanvasTexture(beamCanvas);
  const beamMat = new THREE.MeshBasicMaterial({
    map: beamTex,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });

  const cars = [];
  const specs = [
    // Circuit A (3 cars: Red, Grey, Black)
    { circuit: circuitA, paletteIdx: 0, sFrac: 0.18, cruiseSpeed: 9.2 }, // Vermelho right near South Grand Avenue!
    { circuit: circuitA, paletteIdx: 1, sFrac: 0.52, cruiseSpeed: 8.8 }, // Cinza
    { circuit: circuitA, paletteIdx: 2, sFrac: 0.84, cruiseSpeed: 9.0 }, // Preto
    // Circuit B (3 cars: Black, Red, Grey)
    { circuit: circuitB, paletteIdx: 2, sFrac: 0.12, cruiseSpeed: 10.2 }, // Preto
    { circuit: circuitB, paletteIdx: 0, sFrac: 0.45, cruiseSpeed: 10.5 }, // Vermelho
    { circuit: circuitB, paletteIdx: 1, sFrac: 0.78, cruiseSpeed: 9.8 },  // Cinza
  ];

  specs.filter((_, i) => [0, 1, 3, 4].includes(i)).forEach((sp, idx) => { /*CAR4_QUATRO 2+2*/
    const root = new THREE.Group();
    root.name = `Supercar_${SUPERCAR_PALETTES[sp.paletteIdx].name}_${idx}`;

    // Contact shadow under car
    const shadow = new THREE.Mesh(
      new THREE.PlaneGeometry(2.25, 4.55),
      new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.62, depthWrite: false })
    );
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.018;
    root.add(shadow);

    // Projected wet-asphalt headlight beam ahead of front bumper (+Z)
    const beam = new THREE.Mesh(new THREE.PlaneGeometry(3.4, 6.8), beamMat);
    beam.rotation.x = -Math.PI / 2;
    beam.position.set(0, 0.024, 5.1);
    root.add(beam);

    // Chassis suspension group (pitches on braking/throttle, rolls on cornering G-force!)
    const chassis = new THREE.Group();
    root.add(chassis);
    // CEL7_PROXY: far car is a cheap proxy; both GLB LODs measured 88486 tri
    const proxy = new THREE.Group(); proxy.name = 'CEL7_PROXY';
    const proxyMat = new THREE.MeshStandardMaterial({ color: SUPERCAR_PALETTES[sp.paletteIdx].hex, roughness: 0.42, metalness: 0.35 });
    const proxyBody = new THREE.Mesh(new THREE.BoxGeometry(1.9, 0.45, 4.4), proxyMat); proxyBody.position.y = 0.45;
    const proxyCabin = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.4, 2.0), proxyMat); proxyCabin.position.set(0, 0.85, -0.2);
proxyCabin.material = new THREE.MeshStandardMaterial({ color: 0x0b1626, roughness: 0.15, metalness: 0.6 });
    const wheelGeo = new THREE.CylinderGeometry(0.34, 0.34, 0.24, 14);
    const wheelMat = new THREE.MeshStandardMaterial({ color: 0x0a0a0c, roughness: 0.9 });
    for (const [wx, wz] of [[-0.85, 1.45], [0.85, 1.45], [-0.85, -1.45], [0.85, -1.45]]) { const w = new THREE.Mesh(wheelGeo, wheelMat); w.rotation.z = Math.PI / 2; w.position.set(wx, 0.34, wz); proxy.add(w); }
    proxy.add(proxyBody, proxyCabin); proxy.visible = true; root.add(proxy); /*BUG4_CARRO rodas+vidro*/

    // Sculpted Oval Xenon Projector Headlights + 4-dot GT DRL halo tucked into front fenders (+Z front)
    for (const hx of [-0.63, 0.63]) {
      const housing = new THREE.Mesh(
        new THREE.SphereGeometry(0.14, 14, 10),
        new THREE.MeshPhysicalMaterial({ color: 0x18202c, metalness: 0.6, roughness: 0.15, clearcoat: 1.0 })
      );
      housing.scale.set(0.95, 0.55, 1.35);
      housing.position.set(hx, 0.60, 1.66);
      housing.rotation.x = 0.28;
      chassis.add(housing);

      const projector = new THREE.Mesh(new THREE.SphereGeometry(0.072, 12, 10), headlightMat);
      projector.scale.set(1.0, 0.85, 0.7);
      projector.position.set(hx, 0.60, 1.74);
      chassis.add(projector);
    }

    // Dual Recessed GT LED Taillight / Dynamic Brake Light Strips tucked flush into rear bumper (-Z rear)
    const brakeMat = new THREE.MeshBasicMaterial({ color: 0x99111e });
    for (const tx of [-0.56, 0.56]) {
      const tl = new THREE.Mesh(new THREE.BoxGeometry(0.38, 0.055, 0.06), brakeMat);
      tl.position.set(tx, 0.64, -1.96);
      chassis.add(tl);
    }

    // Rear red brake glow light on wet asphalt
    const brakeLight = new THREE.PointLight(0xff1e38, 0.4, 4.5);
    brakeLight.position.set(0, 0.58, -2.25);
    //chassis.add(brakeLight);

    // Front Xenon road illumination light (keep lightweight: 1 PointLight on Circuit A showcase cars)
    if (sp.circuit === circuitA) {
      const headPoint = new THREE.PointLight(0xdbeafe, 1.8, 11.0);
      headPoint.position.set(0, 0.75, 2.5);
      //chassis.add(headPoint);
    }

    // Front & Rear Amber LED Turn-Signal Blinkers tucked into corners
    const blinkL_F = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.045, 0.06), amberOffMat);
    blinkL_F.position.set(0.76, 0.46, 1.84);
    const blinkL_R = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.05, 0.06), amberOffMat);
    blinkL_R.position.set(0.78, 0.64, -1.94);

    const blinkR_F = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.045, 0.06), amberOffMat);
    blinkR_F.position.set(-0.76, 0.46, 1.84);
    const blinkR_R = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.05, 0.06), amberOffMat);
    blinkR_R.position.set(-0.78, 0.64, -1.94);
    chassis.add(blinkL_F, blinkL_R, blinkR_F, blinkR_R);

    // 4 Spinning Forged Alloy Wheel Hubs + Ackermann Front Steering Pivots!
    const wFL = buildForgedWheelHub(rimMat, caliperMat, darkBarrelMat, true);
    wFL.steerPivot.position.set(TRACK_FRONT, WHEEL_RADIUS_M, Z_FRONT);
    const wFR = buildForgedWheelHub(rimMat, caliperMat, darkBarrelMat, false);
    wFR.steerPivot.position.set(-TRACK_FRONT, WHEEL_RADIUS_M, Z_FRONT);
    const wRL = buildForgedWheelHub(rimMat, caliperMat, darkBarrelMat, true);
    wRL.steerPivot.position.set(TRACK_REAR, WHEEL_RADIUS_M, Z_REAR);
    const wRR = buildForgedWheelHub(rimMat, caliperMat, darkBarrelMat, false);
    wRR.steerPivot.position.set(-TRACK_REAR, WHEEL_RADIUS_M, Z_REAR);
    root.add(wFL.steerPivot, wFR.steerPivot, wRL.steerPivot, wRR.steerPivot);

    group.add(root);

    const s0 = sp.sFrac * sp.circuit.totalLen;
    const initSample = sp.circuit.sampleAt(s0);
    root.position.set(initSample.x, 0, initSample.z);
    root.rotation.y = initSample.yaw;

    cars.push({
      root,
      chassis,
      proxy,
      circuit: sp.circuit,
      palette: SUPERCAR_PALETTES[sp.paletteIdx],
      paintMat: paintMats[sp.paletteIdx],
      s: s0,
      speed: sp.cruiseSpeed * 0.7,
      cruiseSpeed: sp.cruiseSpeed,
      wheelAngle: 0,
      steerAngle: 0,
      pitch: 0,
      roll: 0,
      braking: false,
      brakeMat,
      brakeLight,
      blinkL: [blinkL_F, blinkL_R],
      blinkR: [blinkR_F, blinkR_R],
      wheels: { wFL, wFR, wRL, wRR },
    });
  });

  // Progressive 2-LOD Streaming for GT Supercars:
  // Step A: Load lightweight LOD1 (~280 KB wire) immediately so traffic starts moving fast
  // Step B: Stream crisp HQ LOD0 (~44k verts) when idle and attach to THREE.LOD(0-22m HQ, 22m+ LOD1)
  const loader = externalGltfLoader || new GLTFLoader();
  let supercarLoaded = false;
  const carLods = cars.map((car) => {
    const lod = new THREE.LOD();
    car.lod = lod;
    car.chassis.add(lod);
    return lod;
  });

  loader.load(
    "/static/city/assets/glb/city_supercar_lod1.glb?v=20261218082300",
    (gltf1) => {
      const proto1 = gltf1.scene;
      cars.forEach((car, idx) => {
        const clone1 = proto1.clone(true);
        clone1.traverse((c) => {
          if (c.isMesh) {
            c.castShadow = car.circuit === circuitA;
            c.receiveShadow = true;
            if (c.material && c.material.isMeshStandardMaterial) { c.material = c.material.clone(); c.material.envMapIntensity = 0.35; const col = c.material.color; const mn = c.material.name || ""; if (mn === "BodyPaint") { c.material = car.paintMat; } if (mn === "paintC") { c.material.color.setHex(car.palette.hex); c.material.metalness = car.palette.metalness; c.material.roughness = car.palette.roughness; } if (mn === "glass") { c.material.color.setHex(0x05080d); c.material.transparent = false; c.material.opacity = 1; c.material.roughness = 0.35; c.material.metalness = 0.2; c.material.envMapIntensity = 0.15; } if (mn === "lightWhite") { c.material.emissive = new THREE.Color(0xdbeafe); c.material.emissiveIntensity = 1.2; } if (mn === "lightRed") { c.material.emissive = new THREE.Color(0xff1e38); c.material.emissiveIntensity = 0.9; } }
          }
        });
        carLods[idx].addLevel(clone1, 0);
        car._lod1Node = clone1;
      });
      supercarLoaded = true;

      // Progressive background stream of crisp HQ close-up geometry (LOD0)
      setTimeout(() => {
        loader.load(
          "/static/city/assets/glb/city_supercar_lod0.glb?v=20261218082300",
          (gltf0) => {
            const proto0 = gltf0.scene;
            cars.forEach((car, idx) => {
              const clone0 = proto0.clone(true);
              clone0.traverse((c) => {
                if (c.isMesh) {
                  c.castShadow = car.circuit === circuitA;
                  c.receiveShadow = true;
                  if (c.material && c.material.isMeshStandardMaterial) { c.material = c.material.clone(); c.material.envMapIntensity = 0.35; const col = c.material.color; const mn = c.material.name || ""; if (mn === "BodyPaint") { c.material = car.paintMat; } if (mn === "paintC") { c.material.color.setHex(car.palette.hex); c.material.metalness = car.palette.metalness; c.material.roughness = car.palette.roughness; } if (mn === "glass") { c.material.color.setHex(0x05080d); c.material.transparent = false; c.material.opacity = 1; c.material.roughness = 0.35; c.material.metalness = 0.2; c.material.envMapIntensity = 0.15; } if (mn === "lightWhite") { c.material.emissive = new THREE.Color(0xdbeafe); c.material.emissiveIntensity = 1.2; } if (mn === "lightRed") { c.material.emissive = new THREE.Color(0xff1e38); c.material.emissiveIntensity = 0.9; } }
                }
              });
              const lod = carLods[idx];
              lod.levels.length = 0;
              lod.clear();
              lod.addLevel(clone0, 0);
              if (car._lod1Node) lod.addLevel(car._lod1Node, 22);
            });
          },
          undefined,
          () => {}
        );
      }, 320);
    },
    undefined,
    () => {}
  );

  let simClock = 0;

  function update(dt, playerPos = null, agentPos = null) {
    simClock += dt;
    const blinkPulse = Math.sin(simClock * Math.PI * 2 * 1.7) > 0; // Realistic 1.7 Hz automotive relay flash

    for (let i = 0; i < cars.length; i++) {
      const car = cars[i];
      const sample = car.circuit.sampleAt(car.s);

      // 1. Determine Target Speed from Corner Curvature, Lookahead Corner Braking, Car Ahead & Pedestrians!
      let targetSpeed = car.cruiseSpeed; const fase=Math.floor(Date.now()/4000)%3; if(fase===0)targetSpeed=0; if(fase===1)targetSpeed=Math.min(targetSpeed,2);

      // Cornering & pre-corner braking speed limit
      const absKappa = Math.abs(sample.kappa);
      if (absKappa > 0.06) {
        // Inside corner: realistic lateral G limit -> ~4.2 m/s (15 km/h) on tight turns
        targetSpeed = Math.min(targetSpeed, Math.max(3.6, Math.sqrt(4.2 / absKappa)));
      } else if (sample.distToCorner < 11.5) {
        // Approaching intersection: smooth progressive braking zone
        const f = sample.distToCorner / 11.5;
        targetSpeed = Math.min(targetSpeed, 4.3 + (car.cruiseSpeed - 4.3) * f);
      }

      // Car-ahead spacing radar on the same circuit
      for (let j = 0; j < cars.length; j++) {
        if (i === j || cars[j].circuit !== car.circuit) continue;
        let gap = cars[j].s - car.s;
        if (gap < 0) gap += car.circuit.totalLen;
        if (gap < 11.0) {
          const safeV = gap < 5.6 ? 0.0 : cars[j].speed * ((gap - 5.6) / 5.4);
          targetSpeed = Math.min(targetSpeed, safeV);
        }
      }

      // Courteous Pedestrian Radar (brakes smoothly if Conway-01 or Player stands in the lane ahead!)
      const fwdX = Math.sin(sample.yaw);
      const fwdZ = Math.cos(sample.yaw);
      for (const ped of [playerPos, agentPos]) {
        if (!ped) continue;
        const dx = ped.x - sample.x;
        const dz = ped.z - sample.z;
        const fwdDist = dx * fwdX + dz * fwdZ;
        const latDist = Math.abs(dx * fwdZ - dz * fwdX);
        if (fwdDist > 1.2 && fwdDist < 8.0 && latDist < 2.3) {
          targetSpeed = Math.min(targetSpeed, fwdDist < 4.2 ? 0.0 : 2.2);
        }
      }

      // 2. Longitudinal Acceleration / Braking Dynamics
      const prevSpeed = car.speed;
      if (targetSpeed < car.speed) {
        // Smooth realistic hydraulic braking (up to 7.2 m/s^2)
        car.speed = Math.max(targetSpeed, car.speed - 7.2 * dt);
      } else {
        // Smooth GT throttle acceleration (3.8 m/s^2)
        car.speed = Math.min(targetSpeed, car.speed + 3.8 * dt);
      }
      const accelLong = (car.speed - prevSpeed) / Math.max(0.001, dt);

      // Advance along filleted circuit
      car.s = (car.s + car.speed * dt) % car.circuit.totalLen;
      const pose = car.circuit.sampleAt(car.s);
      car.root.position.set(pose.x, 0, pose.z);
      car.root.rotation.y = pose.yaw;
      const cel7Dist = playerPos ? Math.hypot(playerPos.x - pose.x, playerPos.z - pose.z) : 999;
      const cel7Proxy = !supercarLoaded || cel7Dist > 90; /* always show real sculpted GLB (LOD0 <22m, LOD1 22-90m) */
      car._proxyOn = cel7Proxy;
      if (car.proxy) car.proxy.visible = cel7Proxy;
      if (car.lod) car.lod.visible = !cel7Proxy;
      // CEL9_DETAIL: far proxy keeps shadow/beam only; hide hubs/lights/blinkers
      if (car._detailFar !== cel7Proxy) { car._detailFar = cel7Proxy; car.root.traverse((o) => { if (o.isMesh && o.parent !== car.root && o.parent !== car.proxy) o.visible = !cel7Proxy; }); }

      // 3. True Wheel Rolling (omega = v / R) & Ackermann Front-Wheel Steering!
      // Facing +Z: rolling forward rotates wheel +X around local X axis!
      car.wheelAngle += (car.speed * dt) / WHEEL_RADIUS_M;
      const idealSteer = Math.max(-0.48, Math.min(0.48, Math.atan(WHEELBASE_M * pose.kappa)));
      car.steerAngle += (idealSteer - car.steerAngle) * (1 - Math.exp(-10 * dt));

      car.wheels.wFL.steerPivot.rotation.y = car.steerAngle;
      car.wheels.wFR.steerPivot.rotation.y = car.steerAngle;
      car.wheels.wFL.spinGroup.rotation.x = car.wheelAngle;
      car.wheels.wFR.spinGroup.rotation.x = car.wheelAngle;
      car.wheels.wRL.spinGroup.rotation.x = car.wheelAngle;
      car.wheels.wRR.spinGroup.rotation.x = car.wheelAngle;

      // 4. Chassis Suspension Pitch (brake dive / throttle squat) & Cornering Body Roll!
      // Facing +Z: positive rotation.x pitches nose DOWN (brake dive when accelLong < 0)!
      const goalPitch = Math.max(-0.025, Math.min(0.036, -accelLong * 0.0048));
      const latAccel = car.speed * car.speed * pose.kappa;
      const goalRoll = Math.max(-0.046, Math.min(0.046, latAccel * 0.0062));
      car.pitch += (goalPitch - car.pitch) * (1 - Math.exp(-9 * dt));
      car.roll += (goalRoll - car.roll) * (1 - Math.exp(-8 * dt));
      // Subtle high-frequency engine/asphalt micro-hum when moving
      const roadVib = car.speed > 0.5 ? Math.sin(simClock * 34 + i) * 0.0016 : 0;
      car.chassis.position.y = roadVib;
      car.chassis.rotation.set(car.pitch, 0, car.roll);

      // 5. Dynamic LED Brake Lights & 1.7 Hz Amber Turn-Signal Blinkers!
      const isBraking = accelLong < -0.55 || car.speed < 0.35;
      car.braking = isBraking;
      car.brakeMat.color.setHex(isBraking ? 0xff1e38 : 0x88111b);
      car.brakeLight.intensity = isBraking ? 2.4 : 0.35;

      const activeTurn = Math.abs(pose.kappa) > 0.06 ? (pose.kappa > 0 ? -1 : 1) : (pose.distToCorner < 9.5 ? pose.upcomingTurnDir : 0);
      const leftOn = activeTurn === -1 && blinkPulse;
      const rightOn = activeTurn === 1 && blinkPulse;
      for (const m of car.blinkL) m.material = leftOn ? amberOnMat : amberOffMat;
      for (const m of car.blinkR) m.material = rightOn ? amberOnMat : amberOffMat;
    }
  }

  function getCarTelemetry() {
    return {
      supercarLoaded,
      count: cars.length,
      colors: cars.map((c) => c.palette.name),
      cars: cars.map((c) => ({
        color: c.palette.name,
        radarColor: c.palette.radar,
        x: Number(c.root.position.x.toFixed(2)),
        z: Number(c.root.position.z.toFixed(2)),
        speedMps: Number(c.speed.toFixed(2)),
        steerDeg: Number(((c.steerAngle * 180) / Math.PI).toFixed(1)),
        braking: c.braking,
      })),
    };
  }

  return { group, update, getCarTelemetry, cars };
}

export function createMiniRadar(canvasEl, onClickRadar) {
  if (!canvasEl) return { update: () => {} };
  const ctx = canvasEl.getContext("2d");
  if (!ctx) return { update: () => {} };
  if (onClickRadar) canvasEl.addEventListener("click", onClickRadar);

  const W = canvasEl.width;
  const H = canvasEl.height;
  const RANGE = 46;
  const toPx = (wx, wz) => [W / 2 + (wx / RANGE) * (W * 0.44), H / 2 + (wz / RANGE) * (H * 0.44)];

  const POIS = [
    { x: 0, z: 0, color: "#14f195", r: 4.5 },     // Notary Vault (0,0,0)
    { x: 14, z: 4, color: "#38bdf8", r: 3.8 },    // Mint Verdict (+14,0,+4)
    { x: 18, z: 16, color: "#14f195", r: 3.4 },   // Plot #1 (+18,0,+16)
    { x: -28, z: -4, color: "#a855f7", r: 3.2 },  // Digital Notary (-28,0,-4)
    { x: 30, z: -8, color: "#fbbf24", r: 3.4 },   // Lightning Bridge (+30,0,-8)
    { x: -28, z: -30, color: "#f97316", r: 3.2 }, // Mining (-28,0,-30)
    { x: 0, z: -28, color: "#c084fc", r: 3.2 },   // Conway-01 Home (0,0,-28)
    { x: -14, z: 14, color: "#38bdf8", r: 3.0 },  // Ledger Wall (-14,0,+14)
    { x: 22, z: -30, color: "#7dd3fc", r: 3.4 },  // Watchtower (+22,0,-30)
  ];

  function update(playerPos, camAzimuth, agentPos, liveCars = null) {
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "rgba(5, 10, 22, 0.90)";
    ctx.fillRect(0, 0, W, H);

    // 3x3 Streets (-28, 0, +28)
    ctx.strokeStyle = "rgba(148, 163, 184, 0.26)";
    ctx.lineWidth = 4;
    for (const r of [-28, 0, 28]) {
      const [x0, y0] = toPx(-42, r);
      const [x1, y1] = toPx(42, r);
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      const [vx0, vy0] = toPx(r, -42);
      const [vx1, vy1] = toPx(r, 42);
      ctx.beginPath(); ctx.moveTo(vx0, vy0); ctx.lineTo(vx1, vy1); ctx.stroke();
    }

    // 14m Plaza ring
    const [cx, cy] = toPx(0, 0);
    ctx.strokeStyle = "rgba(20, 241, 149, 0.55)";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(cx, cy, (14.0 / RANGE) * (W * 0.44), 0, Math.PI * 2);
    ctx.stroke();

    // 9 Zone dots
    for (const p of POIS) {
      const [px, py] = toPx(p.x, p.z);
      ctx.fillStyle = p.color;
      ctx.beginPath(); ctx.arc(px, py, p.r, 0, Math.PI * 2); ctx.fill();
    }

    // Moving GT Supercar dots on tactical radar!
    if (liveCars) {
      for (const c of liveCars) {
        const [vx, vy] = toPx(c.root.position.x, c.root.position.z);
        ctx.fillStyle = c.palette.radar;
        ctx.fillRect(vx - 1.8, vy - 1.8, 3.6, 3.6);
      }
    }

    // Conway-01 live dot
    if (agentPos) {
      const [ax, ay] = toPx(agentPos.x, agentPos.z);
      ctx.fillStyle = "#c084fc";
      ctx.beginPath(); ctx.arc(ax, ay, 4.2, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.2;
      ctx.stroke();
    }

    // Player view cone
    if (playerPos) {
      const [px, py] = toPx(playerPos.x, playerPos.z);
      const lookAng = -camAzimuth - Math.PI / 2;
      ctx.fillStyle = "rgba(56, 189, 248, 0.28)";
      ctx.beginPath();
      ctx.moveTo(px, py);
      ctx.arc(px, py, 14, lookAng - 0.45, lookAng + 0.45);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "#38bdf8";
      ctx.beginPath(); ctx.arc(px, py, 3.0, 0, Math.PI * 2); ctx.fill();
    }

    ctx.fillStyle = "rgba(248, 250, 252, 0.78)";
    ctx.font = "700 9px monospace";
    ctx.textAlign = "center";
    ctx.fillText("N", W / 2, 11);
  }

  return { update };
}


