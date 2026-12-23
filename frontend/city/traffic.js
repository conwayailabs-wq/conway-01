/**
 * frontend/city/traffic.js
 * Phase 2 — High-performance InstancedMesh streetscape & traffic engine:
 * - Instanced mountains, zebra crosswalks, street lamps, date palms (trunks + 112 fronds),
 *   eco trees, 14 multi-color cars, and 18 walking pedestrians (animated via matrix updates)
 * - Real 3-lens traffic lights (Red/Yellow/Green) synced with right-hand-lane traffic
 * - Night-responsive street lamps & vehicle headlights
 */
import * as THREE from "three";

function escBubbleHtml(raw) {
  return String(raw ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function createCityEnvironmentAndTraffic(scene, renderer, labelsLayer, labelSpecs, qualityProfile) {
  const dummy = new THREE.Object3D();
  const tmpColor = new THREE.Color();

  // Mountain Plateau + Sculpted Rocky Cliff + GLSL Animated Valley Lake
  const plateauMat = new THREE.MeshStandardMaterial({ color: 0x2e9e4f, roughness: 0.92, metalness: 0.0 });
  const ground = new THREE.Mesh(new THREE.CircleGeometry(30.5, 56), plateauMat);
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.005;
  ground.receiveShadow = true;
  scene.add(ground);

  // Sculpted rocky cliff with organic vertex displacement & sedimentary strata colors
  const cliffGeo = new THREE.CylinderGeometry(30.4, 44.5, 18.0, 48, 8, true);
  {
    const pos = cliffGeo.attributes.position;
    const cols = new Float32Array(pos.count * 3);
    const cTop = new THREE.Color(0x2f7d5b);
    const cMid = new THREE.Color(0x475569);
    const cBot = new THREE.Color(0x1e293b);
    const tmpC = new THREE.Color();
    for (let i = 0; i < pos.count; i++) {
      const vx = pos.getX(i);
      const vy = pos.getY(i);
      const vz = pos.getZ(i);
      const ang = Math.atan2(vz, vx);
      const hNorm = (vy + 9.0) / 18.0; // 0 at water, 1 at plateau rim
      const ridge = (Math.sin(ang * 9.0 + vy * 0.45) * 1.15 + Math.cos(ang * 15.0 - vy * 0.3) * 0.65) * (1.0 - hNorm * 0.72);
      const r = Math.hypot(vx, vz);
      if (r > 0.001) {
        pos.setX(i, vx + (vx / r) * ridge);
        pos.setZ(i, vz + (vz / r) * ridge);
      }
      if (hNorm > 0.68) {
        tmpC.copy(cMid).lerp(cTop, (hNorm - 0.68) / 0.32);
      } else {
        tmpC.copy(cBot).lerp(cMid, hNorm / 0.68);
      }
      cols[i * 3] = tmpC.r;
      cols[i * 3 + 1] = tmpC.g;
      cols[i * 3 + 2] = tmpC.b;
    }
    cliffGeo.setAttribute("color", new THREE.BufferAttribute(cols, 3));
    cliffGeo.computeVertexNormals();
  }
  const mountainCliff = new THREE.Mesh(
    cliffGeo,
    new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.94, metalness: 0.04, flatShading: true })
  );
  mountainCliff.position.y = -9.02;
  scene.add(mountainCliff);

  // Custom GLSL Animated Water Shader (waves, Fresnel sky reflection, sun glint, shoreline foam)
  const waterUniforms = {
    uTime: { value: 0.0 },
    uNight: { value: 0.0 },
    uRain: { value: 0.0 },
    uDeepColor: { value: new THREE.Color(0x0b4f6c) },
    uShallowColor: { value: new THREE.Color(0x14b8a6) },
    uSkyColor: { value: new THREE.Color(0x9bd6ff) },
  };
  const valleyWaterMat = new THREE.ShaderMaterial({
    uniforms: waterUniforms,
    vertexShader: `
      uniform float uTime;
      uniform float uRain;
      varying vec3 vWorldPos;
      varying float vWave;
      void main() {
        vec4 wp = modelMatrix * vec4(position, 1.0);
        float amp = 0.14 + uRain * 0.16;
        float w = sin(wp.x * 0.16 + uTime * 1.4) * cos(wp.z * 0.14 - uTime * 1.1) * amp
                + sin((wp.x + wp.z) * 0.28 + uTime * 2.1) * (amp * 0.45);
        wp.y += w;
        vWorldPos = wp.xyz;
        vWave = w;
        gl_Position = projectionMatrix * viewMatrix * wp;
      }
    `,
    fragmentShader: `
      uniform float uTime;
      uniform float uNight;
      uniform float uRain;
      uniform vec3 uDeepColor;
      uniform vec3 uShallowColor;
      uniform vec3 uSkyColor;
      varying vec3 vWorldPos;
      varying float vWave;
      void main() {
        float dist = length(vWorldPos.xz);
        float shore = smoothstep(58.0, 41.5, dist);
        vec3 baseCol = mix(uDeepColor, uShallowColor, shore * 0.72);

        // Animated micro-ripple normal perturbation
        float r1 = sin(vWorldPos.x * 0.75 + uTime * 2.2) * cos(vWorldPos.z * 0.65 - uTime * 1.8);
        float r2 = sin((vWorldPos.x - vWorldPos.z) * 1.35 + uTime * 3.1);
        vec3 N = normalize(vec3((r1 + r2 * 0.5) * (0.14 + uRain * 0.12), 1.0, (r2 - r1 * 0.5) * (0.14 + uRain * 0.12)));
        vec3 V = normalize(cameraPosition - vWorldPos);
        float fresnel = pow(1.0 - max(dot(N, V), 0.0), 3.2);

        vec3 skyTint = mix(uSkyColor, vec3(0.06, 0.12, 0.26), uNight);
        vec3 col = mix(baseCol * (1.0 - uNight * 0.52), skyTint, clamp(fresnel * 0.75, 0.0, 0.85));

        // Specular sun/moon sparkle
        vec3 L = normalize(vec3(0.55, 0.72, 0.42));
        vec3 H = normalize(L + V);
        float spec = pow(max(dot(N, H), 0.0), 48.0) * (1.0 - uRain * 0.6);
        vec3 specCol = mix(vec3(1.0, 0.96, 0.84), vec3(0.55, 0.82, 1.0), uNight);
        col += specCol * spec * 0.85;

        // Animated shoreline foam rings near the island cliff
        float foamBand = smoothstep(46.5, 43.2, dist) * smoothstep(39.0, 42.6, dist);
        float foamRipple = 0.5 + 0.5 * sin(dist * 2.6 - uTime * 3.2 + r1 * 2.0);
        float foam = foamBand * smoothstep(0.35, 0.85, foamRipple) * 0.75;
        col = mix(col, vec3(0.88, 0.98, 1.0) * (1.0 - uNight * 0.35), foam);

        // Distance atmospheric fade to horizon
        float fogF = smoothstep(75.0, 145.0, dist);
        col = mix(col, skyTint, fogF * 0.85);
        gl_FragColor = vec4(col, 1.0);
      }
    `,
  });
  const waterMat = new THREE.MeshStandardMaterial({
    color: 0x19b5c9, emissive: 0x0e7490, emissiveIntensity: 0.25, roughness: 0.12, metalness: 0.72,
  });
  const valleyLake = new THREE.Mesh(new THREE.PlaneGeometry(280, 280, 48, 48), valleyWaterMat);
  valleyLake.rotation.x = -Math.PI / 2;
  valleyLake.position.y = -17.5;
  scene.add(valleyLake);

  // Sculpted Organic Alpine Mountain Ridges (vertex-displaced + elevation vertex colors, 1 InstancedMesh)
  const peakGeo = new THREE.ConeGeometry(1.0, 1.0, 14, 6);
  {
    const pos = peakGeo.attributes.position;
    const cols = new Float32Array(pos.count * 3);
    const cBase = new THREE.Color(0x1f4f45);
    const cMid = new THREE.Color(0x3b7a68);
    const cRock = new THREE.Color(0x64748b);
    const cSnow = new THREE.Color(0xe2e8f0);
    const tmpC = new THREE.Color();
    for (let i = 0; i < pos.count; i++) {
      const vx = pos.getX(i);
      const vy = pos.getY(i);
      const vz = pos.getZ(i);
      const hNorm = Math.max(0, Math.min(1, vy + 0.5)); // 0 base -> 1 summit
      const ang = Math.atan2(vz, vx);
      const r = Math.hypot(vx, vz);
      if (r > 0.001 && hNorm < 0.98) {
        const crag = 1.0 + 0.22 * Math.sin(ang * 3.0 + hNorm * 4.5) + 0.14 * Math.cos(ang * 5.0 - hNorm * 3.2);
        pos.setX(i, vx * crag);
        pos.setZ(i, vz * crag);
      }
      if (hNorm < 0.38) tmpC.copy(cBase).lerp(cMid, hNorm / 0.38);
      else if (hNorm < 0.78) tmpC.copy(cMid).lerp(cRock, (hNorm - 0.38) / 0.40);
      else tmpC.copy(cRock).lerp(cSnow, (hNorm - 0.78) / 0.22);
      cols[i * 3] = tmpC.r;
      cols[i * 3 + 1] = tmpC.g;
      cols[i * 3 + 2] = tmpC.b;
    }
    peakGeo.setAttribute("color", new THREE.BufferAttribute(cols, 3));
    peakGeo.computeVertexNormals();
  }
  const peakMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.90, metalness: 0.04, flatShading: true });
  const peakInst = new THREE.InstancedMesh(peakGeo, peakMat, 18);
  for (let i = 0; i < 18; i++) {
    const ang = (Math.PI * 2 * i) / 18 + 0.18;
    const dist = 56 + (i % 3) * 12;
    const ph = 20 + (i % 4) * 9.5;
    const pr = 16 + (i % 3) * 6;
    dummy.position.set(Math.cos(ang) * dist, -17.5 + ph / 2, Math.sin(ang) * dist);
    dummy.rotation.set(0, i * 0.7, 0);
    dummy.scale.set(pr, ph, pr * (0.85 + (i % 3) * 0.14));
    dummy.updateMatrix();
    peakInst.setMatrixAt(i, dummy.matrix);
  }
  peakInst.instanceMatrix.needsUpdate = true;
  peakInst.computeBoundingSphere();
  scene.add(peakInst);

  // Waterfall
  const wfCv = document.createElement("canvas");
  wfCv.width = 128; wfCv.height = 256;
  const wfCtx = wfCv.getContext("2d");
  const wfGrad = wfCtx.createLinearGradient(0, 0, 128, 0);
  wfGrad.addColorStop(0.0, "rgba(25, 181, 201, 0.0)");
  wfGrad.addColorStop(0.2, "rgba(25, 181, 201, 0.88)");
  wfGrad.addColorStop(0.5, "rgba(224, 247, 250, 0.96)");
  wfGrad.addColorStop(0.8, "rgba(25, 181, 201, 0.88)");
  wfGrad.addColorStop(1.0, "rgba(25, 181, 201, 0.0)");
  wfCtx.fillStyle = wfGrad; wfCtx.fillRect(0, 0, 128, 256);
  for (let i = 0; i < 90; i++) {
    wfCtx.fillStyle = "rgba(255, 255, 255, 0.5)";
    wfCtx.fillRect(14 + Math.random() * 100, Math.random() * 256, 2 + Math.random() * 3, 18 + Math.random() * 28);
  }
  const wfTex = new THREE.CanvasTexture(wfCv);
  wfTex.colorSpace = THREE.SRGBColorSpace;
  wfTex.wrapS = THREE.ClampToEdgeWrapping;
  wfTex.wrapT = THREE.RepeatWrapping;
  const wfMesh = new THREE.Mesh(
    new THREE.PlaneGeometry(5.6, 19.2),
    new THREE.MeshBasicMaterial({ map: wfTex, transparent: true, opacity: 0.92, side: THREE.DoubleSide })
  );
  wfMesh.position.set(0, -8.8, 34.8);
  wfMesh.rotation.x = -0.35;
  scene.add(wfMesh);

  const wfFoam = new THREE.Mesh(
    new THREE.RingGeometry(1.2, 4.2, 24),
    new THREE.MeshBasicMaterial({ color: 0xe0f7fa, transparent: true, opacity: 0.72, side: THREE.DoubleSide })
  );
  wfFoam.rotation.x = -Math.PI / 2;
  wfFoam.position.set(0, -17.35, 38.2);
  scene.add(wfFoam);

  // Architectural Travertine Compass Plaza (Procedural Paving + BumpMap)
  const plazaCv = document.createElement("canvas");
  plazaCv.width = 512; plazaCv.height = 512;
  const pCtx = plazaCv.getContext("2d");
  pCtx.fillStyle = "#cbd5e1"; pCtx.fillRect(0, 0, 512, 512);
  // Concentric stone rings & radial joint lines
  for (let r = 240; r >= 40; r -= 32) {
    pCtx.beginPath();
    pCtx.arc(256, 256, r, 0, Math.PI * 2);
    pCtx.fillStyle = (r / 32) % 2 === 0 ? "#d6d3d1" : "#c7cbd1";
    pCtx.fill();
    pCtx.lineWidth = 3;
    pCtx.strokeStyle = "rgba(30, 41, 59, 0.35)";
    pCtx.stroke();
  }
  pCtx.strokeStyle = "rgba(15, 23, 42, 0.25)";
  pCtx.lineWidth = 2;
  for (let a = 0; a < 16; a++) {
    const rad = (Math.PI * 2 * a) / 16;
    pCtx.beginPath();
    pCtx.moveTo(256 + Math.cos(rad) * 42, 256 + Math.sin(rad) * 42);
    pCtx.lineTo(256 + Math.cos(rad) * 252, 256 + Math.sin(rad) * 252);
    pCtx.stroke();
  }
  // Subtle sovereign emerald inlay compass ring
  pCtx.beginPath();
  pCtx.arc(256, 256, 172, 0, Math.PI * 2);
  pCtx.lineWidth = 4;
  pCtx.strokeStyle = "rgba(20, 241, 149, 0.45)";
  pCtx.stroke();
  const plazaTex = new THREE.CanvasTexture(plazaCv);
  plazaTex.colorSpace = THREE.SRGBColorSpace;
  plazaTex.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());

  const plaza = new THREE.Mesh(
    new THREE.CircleGeometry(4.4, 56),
    new THREE.MeshStandardMaterial({
      map: plazaTex,
      bumpMap: plazaTex,
      bumpScale: 0.04,
      roughness: 0.78,
      metalness: 0.08,
    })
  );
  plaza.rotation.x = -Math.PI / 2; plaza.position.y = 0.015; plaza.receiveShadow = true;
  scene.add(plaza);

  const lawnMatA = new THREE.MeshStandardMaterial({ color: 0x3fb950, roughness: 0.9, metalness: 0.0 });
  const lawnMatB = new THREE.MeshStandardMaterial({ color: 0x5bd16a, roughness: 0.9, metalness: 0.0 });
  [
    [-13.5, -13.5, 11.2, 11.2], [13.5, -13.5, 11.2, 11.2],
    [-13.5, 13.5, 11.2, 11.2], [13.5, 13.5, 11.2, 11.2],
    [-13.5, 0, 11.2, 8.6], [13.5, 0, 11.2, 8.6],
    [0, -13.5, 8.6, 11.2], [0, 13.5, 8.6, 11.2],
  ].forEach(([lx, lz, lw, ld], idx) => {
    const lawn = new THREE.Mesh(new THREE.PlaneGeometry(lw, ld), idx % 2 === 0 ? lawnMatA : lawnMatB);
    lawn.rotation.x = -Math.PI / 2; lawn.position.set(lx, 0.01, lz); lawn.receiveShadow = true;
    scene.add(lawn);
  });

  // Procedural PBR Asphalt 4-Lane Avenue Texture (512x256, 4 distinct lanes with directional stencils)
  const roadCv = document.createElement("canvas");
  roadCv.width = 512; roadCv.height = 256;
  const rCtx = roadCv.getContext("2d");
  rCtx.fillStyle = "#334155"; rCtx.fillRect(0, 0, 512, 256);
  for (let i = 0; i < 3500; i++) {
    rCtx.fillStyle = i % 2 === 0 ? "rgba(255,255,255,0.05)" : "rgba(0,0,0,0.18)";
    rCtx.fillRect(Math.random() * 512, Math.random() * 256, 2, 2);
  }
  // Bordas externas contínuas brancas (meio-fio)
  rCtx.fillStyle = "#FFFFFF";
  rCtx.fillRect(0, 8, 512, 5);
  rCtx.fillRect(0, 243, 512, 5);

  // Pista 1 & 2: Divisória tracejada branca de rolamento (sentido A)
  for (let x = 0; x < 512; x += 40) rCtx.fillRect(x, 68, 24, 4);

  // Canteiro Central: Faixa dupla amarela contínua separando os fluxos opostos
  rCtx.fillStyle = "#FACC15";
  rCtx.fillRect(0, 124, 512, 4);
  rCtx.fillRect(0, 132, 512, 4);

  // Pista 3 & 4: Divisória tracejada branca de rolamento (sentido B)
  rCtx.fillStyle = "#FFFFFF";
  for (let x = 0; x < 512; x += 40) rCtx.fillRect(x, 188, 24, 4);

  // Setas de rolamento indicativas no asfalto (Stencil direcional em cada pista)
  function _drawLaneArrow(ax, ay, rot) {
    rCtx.save();
    rCtx.translate(ax, ay);
    rCtx.rotate(rot);
    rCtx.fillStyle = "rgba(255,255,255,0.75)";
    rCtx.beginPath();
    rCtx.moveTo(0, -9);
    rCtx.lineTo(5, 3);
    rCtx.lineTo(2, 3);
    rCtx.lineTo(2, 10);
    rCtx.lineTo(-2, 10);
    rCtx.lineTo(-2, 3);
    rCtx.lineTo(-5, 3);
    rCtx.closePath();
    rCtx.fill();
    rCtx.restore();
  }
  _drawLaneArrow(140, 38, -Math.PI / 2);
  _drawLaneArrow(380, 96, -Math.PI / 2);
  _drawLaneArrow(140, 160, Math.PI / 2);
  _drawLaneArrow(380, 218, Math.PI / 2);

  const roadTex = new THREE.CanvasTexture(roadCv);
  roadTex.colorSpace = THREE.SRGBColorSpace;
  roadTex.wrapS = THREE.RepeatWrapping; roadTex.wrapT = THREE.RepeatWrapping;
  roadTex.repeat.set(10, 1);
  roadTex.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());

  // Procedural asphalt aggregate bump map for realistic tarmac grain
  const asphBumpCv = document.createElement("canvas");
  asphBumpCv.width = 128; asphBumpCv.height = 128;
  const abCtx = asphBumpCv.getContext("2d");
  abCtx.fillStyle = "#808080"; abCtx.fillRect(0, 0, 128, 128);
  for (let i = 0; i < 2400; i++) {
    const v = 90 + Math.floor(Math.random() * 85);
    abCtx.fillStyle = `rgb(${v},${v},${v})`;
    abCtx.fillRect(Math.random() * 128, Math.random() * 128, 2, 2);
  }
  const asphBumpTex = new THREE.CanvasTexture(asphBumpCv);
  asphBumpTex.wrapS = asphBumpTex.wrapT = THREE.RepeatWrapping;
  asphBumpTex.repeat.set(24, 3);

  const roadMat = new THREE.MeshStandardMaterial({
    map: roadTex,
    bumpMap: asphBumpTex,
    bumpScale: 0.035,
    roughness: 0.62,
    metalness: 0.14,
  });
  const intersectionMat = new THREE.MeshStandardMaterial({
    color: 0x2d3a4b,
    bumpMap: asphBumpTex,
    bumpScale: 0.035,
    roughness: 0.64,
    metalness: 0.14,
  });
  const sidewalkMat = new THREE.MeshStandardMaterial({ color: 0x738296, roughness: 0.80, metalness: 0.08 });
  const curbMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.72, metalness: 0.12 });
  const grassMat = new THREE.MeshStandardMaterial({ color: 0x3fb950, roughness: 0.9, metalness: 0.0 });

  // Avenidas Principais de 4 Pistas (Largura calculada 4.6m de asfalto + 5.8m de calçadas e ciclovias)
  for (const pos of [-6.3, 6.3]) {
    const swX = new THREE.Mesh(new THREE.BoxGeometry(42, 0.07, 5.8), sidewalkMat);
    swX.position.set(0, 0.035, pos); swX.receiveShadow = true; scene.add(swX);
    const rx = new THREE.Mesh(new THREE.PlaneGeometry(42, 4.6), roadMat);
    rx.rotation.x = -Math.PI / 2; rx.position.set(0, 0.075, pos); rx.receiveShadow = true; scene.add(rx);

    const swZ = new THREE.Mesh(new THREE.BoxGeometry(5.8, 0.07, 42), sidewalkMat);
    swZ.position.set(pos, 0.035, 0); swZ.receiveShadow = true; scene.add(swZ);
    const rz = new THREE.Mesh(new THREE.PlaneGeometry(4.6, 42), roadMat);
    rz.rotation.x = -Math.PI / 2; rz.rotation.z = Math.PI / 2; rz.position.set(pos, 0.078, 0); rz.receiveShadow = true; scene.add(rz);

    // 3D raised curb edges separating asphalt from sidewalks
    for (const co of [-2.36, 2.36]) {
      const curbX = new THREE.Mesh(new THREE.BoxGeometry(42, 0.09, 0.10), curbMat);
      curbX.position.set(0, 0.055, pos + co); curbX.receiveShadow = true; scene.add(curbX);
      const curbZ = new THREE.Mesh(new THREE.BoxGeometry(0.10, 0.09, 42), curbMat);
      curbZ.position.set(pos + co, 0.055, 0); curbZ.receiveShadow = true; scene.add(curbZ);
    }

    const bikeMat = new THREE.MeshBasicMaterial({ color: 0x10b981, transparent: true, opacity: 0.85 });
    for (const bo of [-2.65, 2.65]) {
      const bx = new THREE.Mesh(new THREE.PlaneGeometry(42, 0.32), bikeMat);
      bx.rotation.x = -Math.PI / 2; bx.position.set(0, 0.079, pos + bo); scene.add(bx);
      const bz = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 42), bikeMat);
      bz.rotation.x = -Math.PI / 2; bz.position.set(pos + bo, 0.08, 0); scene.add(bz);
    }
  }

  for (const pos of [-19.5, 19.5]) {
    const sw2x = new THREE.Mesh(new THREE.BoxGeometry(41.6, 0.06, 2.5), sidewalkMat);
    sw2x.position.set(0, 0.03, pos); sw2x.receiveShadow = true; scene.add(sw2x);
    const r2x = new THREE.Mesh(new THREE.PlaneGeometry(41.6, 1.8), roadMat);
    r2x.rotation.x = -Math.PI / 2; r2x.position.set(0, 0.065, pos); r2x.receiveShadow = true; scene.add(r2x);

    const sw2z = new THREE.Mesh(new THREE.BoxGeometry(2.5, 0.06, 41.6), sidewalkMat);
    sw2z.position.set(pos, 0.03, 0); sw2z.receiveShadow = true; scene.add(sw2z);
    const r2z = new THREE.Mesh(new THREE.PlaneGeometry(1.8, 41.6), roadMat);
    r2z.rotation.x = -Math.PI / 2; r2z.rotation.z = Math.PI / 2; r2z.position.set(pos, 0.068, 0); r2z.receiveShadow = true; scene.add(r2z);
  }

  // Clean 4-Way Intersection Asphalt Pads (eliminates Z-stacked overlapping yellow lines!)
  const interGeoMain = new THREE.PlaneGeometry(4.76, 4.76);
  const interGeoOuter = new THREE.PlaneGeometry(2.1, 2.1);
  const interGeoCross = new THREE.PlaneGeometry(4.76, 2.1);
  for (const ix of [-6.3, 6.3]) {
    for (const iz of [-6.3, 6.3]) {
      const pad = new THREE.Mesh(interGeoMain, intersectionMat);
      pad.rotation.x = -Math.PI / 2;
      pad.position.set(ix, 0.083, iz);
      pad.receiveShadow = true;
      scene.add(pad);
    }
    for (const oz of [-19.5, 19.5]) {
      const padA = new THREE.Mesh(interGeoCross, intersectionMat);
      padA.rotation.x = -Math.PI / 2;
      padA.position.set(ix, 0.083, oz);
      padA.receiveShadow = true;
      scene.add(padA);

      const padB = new THREE.Mesh(interGeoCross, intersectionMat);
      padB.rotation.x = -Math.PI / 2;
      padB.rotation.z = Math.PI / 2;
      padB.position.set(oz, 0.083, ix);
      padB.receiveShadow = true;
      scene.add(padB);
    }
  }
  for (const ox of [-19.5, 19.5]) {
    for (const oz of [-19.5, 19.5]) {
      const pad = new THREE.Mesh(interGeoOuter, intersectionMat);
      pad.rotation.x = -Math.PI / 2;
      pad.position.set(ox, 0.072, oz);
      pad.receiveShadow = true;
      scene.add(pad);
    }
  }

  // Instanced Zebra Crosswalks framed cleanly on all 4 approaches of each main intersection
  const zebraCoords = [];
  for (const ix of [-6.3, 6.3]) {
    for (const iz of [-6.3, 6.3]) {
      for (let s = -1.65; s <= 1.66; s += 0.48) {
        zebraCoords.push({ x: ix + s, z: iz - 2.65, rotZ: 0 });
        zebraCoords.push({ x: ix + s, z: iz + 2.65, rotZ: 0 });
        zebraCoords.push({ x: ix - 2.65, z: iz + s, rotZ: Math.PI / 2 });
        zebraCoords.push({ x: ix + 2.65, z: iz + s, rotZ: Math.PI / 2 });
      }
    }
  }
  const zebraInst = new THREE.InstancedMesh(
    new THREE.PlaneGeometry(0.22, 0.95),
    new THREE.MeshBasicMaterial({ color: 0xf1f5f9, transparent: true, opacity: 0.86 }),
    zebraCoords.length
  );
  zebraCoords.forEach((zc, idx) => {
    dummy.position.set(zc.x, 0.086, zc.z);
    dummy.rotation.set(-Math.PI / 2, 0, zc.rotZ);
    dummy.scale.set(1, 1, 1);
    dummy.updateMatrix();
    zebraInst.setMatrixAt(idx, dummy.matrix);
  });
  zebraInst.instanceMatrix.needsUpdate = true;
  zebraInst.computeBoundingSphere();
  scene.add(zebraInst);

  // 3-Lens Traffic Signals at the 4 main intersections
  const signalLights = [];
  const poleSteel = new THREE.MeshStandardMaterial({ color: 0x334155, metalness: 0.85, roughness: 0.25 });
  const housingMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.4, metalness: 0.5 });
  for (const [sx, sz] of [[-4.6, -4.6], [4.6, -4.6], [-4.6, 4.6], [4.6, 4.6]]) {
    const mast = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.07, 2.5, 8), poleSteel);
    mast.position.set(sx, 1.25, sz); scene.add(mast);
    const arm = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.06, 0.06), poleSteel);
    arm.position.set(sx + (sx < 0 ? 0.5 : -0.5), 2.45, sz); scene.add(arm);
    const bx = sx + (sx < 0 ? 0.9 : -0.9);
    const box = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.72, 0.22), housingMat);
    box.position.set(bx, 2.45, sz); scene.add(box);
    const zOff = sz < 0 ? 0.12 : -0.12;
    const redMat = new THREE.MeshBasicMaterial({ color: 0x3f1010 });
    const yelMat = new THREE.MeshBasicMaterial({ color: 0x3f320a });
    const grnMat = new THREE.MeshBasicMaterial({ color: 0x22c55e });
    const lensGeo = new THREE.SphereGeometry(0.075, 8, 8);
    const lR = new THREE.Mesh(lensGeo, redMat); lR.position.set(bx, 2.66, sz + zOff); scene.add(lR);
    const lY = new THREE.Mesh(lensGeo, yelMat); lY.position.set(bx, 2.45, sz + zOff); scene.add(lY);
    const lG = new THREE.Mesh(lensGeo, grnMat); lG.position.set(bx, 2.24, sz + zOff); scene.add(lG);
    signalLights.push({ redMat, yelMat, grnMat, phase: sx > 0 ? 1 : 0 });
  }

  // Entrance arch, clubhouse, viaduct, fountain
  const gateMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, metalness: 0.65, roughness: 0.25 });
  for (const gx of [-2.4, 2.4]) {
    const gCol = new THREE.Mesh(new THREE.BoxGeometry(0.45, 2.6, 0.45), gateMat);
    gCol.position.set(gx, 1.3, 19.5); gCol.castShadow = true; scene.add(gCol);
  }
  const gTop = new THREE.Mesh(new THREE.BoxGeometry(5.5, 0.45, 0.7), gateMat);
  gTop.position.set(0, 2.65, 19.5); gTop.castShadow = true; scene.add(gTop);
  const gNeon = new THREE.Mesh(new THREE.BoxGeometry(4.8, 0.12, 0.76), new THREE.MeshBasicMaterial({ color: 0x14f195 }));
  gNeon.position.set(0, 2.65, 19.5); scene.add(gNeon);

  const clubDeck = new THREE.Mesh(new THREE.BoxGeometry(3.8, 0.08, 3.8), new THREE.MeshStandardMaterial({ color: 0xd6d3d1, roughness: 0.85 }));
  clubDeck.position.set(-15.2, 0.04, -15.2); clubDeck.receiveShadow = true; scene.add(clubDeck);
  const clubPool = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 1.6), waterMat);
  clubPool.rotation.x = -Math.PI / 2; clubPool.position.set(-15.2, 0.09, -15.6); scene.add(clubPool);
  const sportsCourt = new THREE.Mesh(new THREE.PlaneGeometry(2.8, 1.3), new THREE.MeshStandardMaterial({ color: 0x2563eb, roughness: 0.75 }));
  sportsCourt.rotation.x = -Math.PI / 2; sportsCourt.position.set(-15.2, 0.09, -14.0); scene.add(sportsCourt);

  const bridgeConcrete = new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.78, metalness: 0.12 });
  const vDeck = new THREE.Mesh(new THREE.BoxGeometry(22, 0.34, 2.5), bridgeConcrete);
  vDeck.position.set(0, 2.8, 6.3); vDeck.castShadow = true; vDeck.receiveShadow = true; scene.add(vDeck);
  const vRoad = new THREE.Mesh(new THREE.PlaneGeometry(22, 2.2), roadMat);
  vRoad.rotation.x = -Math.PI / 2; vRoad.position.set(0, 2.98, 6.3); vRoad.receiveShadow = true; scene.add(vRoad);
  for (const gz of [5.12, 7.48]) {
    const rail = new THREE.Mesh(new THREE.BoxGeometry(22, 0.24, 0.12), bridgeConcrete);
    rail.position.set(0, 3.08, gz); scene.add(rail);
  }
  for (const px of [-9.5, -3.2, 3.2, 9.5]) {
    const pillar = new THREE.Mesh(new THREE.BoxGeometry(0.55, 2.75, 0.85), bridgeConcrete);
    pillar.position.set(px, 1.38, 6.3); pillar.castShadow = true; scene.add(pillar);
  }
  for (const side of [-1, 1]) {
    const ramp = new THREE.Mesh(new THREE.BoxGeometry(8.2, 0.28, 2.4), bridgeConcrete);
    ramp.position.set(side * 14.7, 1.44, 6.3); ramp.rotation.z = -side * 0.35; ramp.castShadow = true; scene.add(ramp);
    const rampAsph = new THREE.Mesh(new THREE.PlaneGeometry(8.2, 2.15), roadMat);
    rampAsph.position.set(side * 14.7, 1.59, 6.3);
    rampAsph.rotation.order = "ZYX"; rampAsph.rotation.x = -Math.PI / 2; rampAsph.rotation.z = -side * 0.35;
    scene.add(rampAsph);
  }

  const fountainRing = new THREE.Mesh(new THREE.RingGeometry(4.45, 5.25, 48), waterMat);
  fountainRing.rotation.x = -Math.PI / 2; fountainRing.position.y = 0.025; scene.add(fountainRing);

  // =========================================================================
  // INSTANCED TREES (16 Date Palms + 12 Eco Trees -> 6 InstancedMesh draw calls!)
  // =========================================================================
  const treeTrunkMat = new THREE.MeshStandardMaterial({ color: 0x8a5a33, roughness: 0.9 });
  const treeLeafMat = new THREE.MeshStandardMaterial({ color: 0x2fbf5a, roughness: 0.72, side: THREE.DoubleSide });
  const treeLeafAccentMat = new THREE.MeshStandardMaterial({ color: 0x4ad172, roughness: 0.76 });

  const palmCoords = [
    [-4.0, -4.0], [4.0, -4.0], [-4.0, 4.0], [4.0, 4.0],
    [-11.5, -4.3], [-11.5, 4.3], [11.5, -4.3], [11.5, 4.3],
    [-4.3, -11.5], [4.3, -11.5], [-4.3, 11.5], [4.3, 11.5],
    [-16.0, -8.3], [16.0, -8.3], [-16.0, 8.3], [16.0, 8.3],
  ];
  const palmPlanters = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.45, 0.5, 0.16, 8), grassMat, palmCoords.length);
  const palmTrunks = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.08, 0.14, 1.9, 7), treeTrunkMat, palmCoords.length);
  const palmFronds = new THREE.InstancedMesh(new THREE.ConeGeometry(0.22, 1.15, 4), treeLeafMat, palmCoords.length * 7);
  palmTrunks.castShadow = false;
  palmFronds.castShadow = false;

  let frondIdx = 0;
  palmCoords.forEach(([px, pz], idx) => {
    const sc = 0.9 + (idx % 3) * 0.12;
    dummy.position.set(px, 0.08, pz); dummy.rotation.set(0, 0, 0); dummy.scale.set(1, 1, 1);
    dummy.updateMatrix(); palmPlanters.setMatrixAt(idx, dummy.matrix);

    dummy.position.set(px, 0.16 + 0.95 * sc, pz); dummy.scale.set(sc, sc, sc);
    dummy.updateMatrix(); palmTrunks.setMatrixAt(idx, dummy.matrix);

    for (let f = 0; f < 7; f++) {
      const ang = (Math.PI * 2 * f) / 7;
      dummy.position.set(px + Math.cos(ang) * 0.42 * sc, 0.16 + 1.85 * sc, pz + Math.sin(ang) * 0.42 * sc);
      dummy.rotation.set(Math.sin(ang) * 1.15, 0, -Math.cos(ang) * 1.15);
      dummy.scale.set(sc, sc, sc);
      dummy.updateMatrix();
      palmFronds.setMatrixAt(frondIdx++, dummy.matrix);
    }
  });
  [palmPlanters, palmTrunks, palmFronds].forEach((m) => {
    m.instanceMatrix.needsUpdate = true;
    m.computeBoundingSphere();
    scene.add(m);
  });

  const ecoCoords = [
    [-10.2, -10.2], [-15.8, -10.2], [10.2, -10.2], [15.8, -10.2],
    [-10.2, 10.2], [-15.8, 10.2], [10.2, 10.2], [15.8, 10.2],
    [-10.2, 0], [10.2, 0], [0, -10.2], [0, 10.2],
  ];
  const ecoTrunks = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.08, 0.12, 0.9, 6), treeTrunkMat, ecoCoords.length);
  const ecoCanopyA = new THREE.InstancedMesh(new THREE.DodecahedronGeometry(0.55, 0), treeLeafMat, ecoCoords.length);
  const ecoCanopyB = new THREE.InstancedMesh(new THREE.DodecahedronGeometry(0.38, 0), treeLeafAccentMat, ecoCoords.length);
  ecoTrunks.castShadow = false;
  ecoCanopyA.castShadow = false;
  ecoCoords.forEach(([tx, tz], idx) => {
    dummy.position.set(tx, 0.45, tz); dummy.rotation.set(0, 0, 0); dummy.scale.set(1, 1, 1);
    dummy.updateMatrix(); ecoTrunks.setMatrixAt(idx, dummy.matrix);
    dummy.position.set(tx, 1.15, tz); dummy.updateMatrix(); ecoCanopyA.setMatrixAt(idx, dummy.matrix);
    dummy.position.set(tx + 0.22, 1.45, tz + 0.12); dummy.updateMatrix(); ecoCanopyB.setMatrixAt(idx, dummy.matrix);
  });
  [ecoTrunks, ecoCanopyA, ecoCanopyB].forEach((m) => {
    m.instanceMatrix.needsUpdate = true;
    m.computeBoundingSphere();
    scene.add(m);
  });

  // =========================================================================
  // INSTANCED STREET LAMPS (16 lamps -> 2 InstancedMesh draw calls, glow at night)
  // =========================================================================
  const lampCoords = [];
  for (const lx of [-15.0, -9.5, -4.5, 4.5, 9.5, 15.0]) {
    for (const lz of [-9.2, 9.2]) lampCoords.push([lx, lz]);
  }
  for (const lz of [-15.0, -9.5, -4.5, 4.5, 9.5, 15.0]) {
    for (const lx of [-9.2, 9.2]) lampCoords.push([lx, lz]);
  }
  const lampPoleMat = new THREE.MeshStandardMaterial({ color: 0x475569, metalness: 0.85, roughness: 0.25 });
  const lampGlowMat = new THREE.MeshStandardMaterial({
    color: 0xe0f2fe, emissive: new THREE.Color(0x38bdf8), emissiveIntensity: 0.6, roughness: 0.2,
  });
  const lampPoles = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.04, 0.07, 1.8, 6), lampPoleMat, lampCoords.length);
  const lampHeads = new THREE.InstancedMesh(new THREE.BoxGeometry(0.32, 0.07, 0.14), lampGlowMat, lampCoords.length);
  lampCoords.forEach(([lx, lz], idx) => {
    dummy.position.set(lx, 0.9, lz); dummy.rotation.set(0, 0, 0); dummy.scale.set(1, 1, 1);
    dummy.updateMatrix(); lampPoles.setMatrixAt(idx, dummy.matrix);
    dummy.position.set(lx, 1.82, lz); dummy.updateMatrix(); lampHeads.setMatrixAt(idx, dummy.matrix);
  });
  [lampPoles, lampHeads].forEach((m) => {
    m.instanceMatrix.needsUpdate = true;
    m.computeBoundingSphere();
    scene.add(m);
  });

  // =========================================================================
  // INSTANCED VEHICLES (14 Cars with Wheels, Grounding Contact Shadows & Night Headlight Cones!)
  // =========================================================================
  const carCount = 14;
  const carChassisInst = new THREE.InstancedMesh(
    new THREE.BoxGeometry(0.48, 0.16, 0.96),
    new THREE.MeshStandardMaterial({ color: 0xffffff, metalness: 0.85, roughness: 0.18 }),
    carCount
  );
  const carCabinInst = new THREE.InstancedMesh(
    new THREE.CylinderGeometry(0.20, 0.28, 0.15, 4),
    new THREE.MeshStandardMaterial({ color: 0x0f172a, metalness: 0.92, roughness: 0.08 }),
    carCount
  );
  const headLightMat = new THREE.MeshBasicMaterial({ color: 0xfef08a });
  const tailLightMat = new THREE.MeshBasicMaterial({ color: 0xef4444 });
  const carHeadInst = new THREE.InstancedMesh(new THREE.BoxGeometry(0.38, 0.05, 0.04), headLightMat, carCount);
  const carTailInst = new THREE.InstancedMesh(new THREE.BoxGeometry(0.38, 0.05, 0.04), tailLightMat, carCount);

  // 4 Real rubber wheels per car (1 InstancedMesh = 56 wheels)
  const wheelGeo = new THREE.CylinderGeometry(0.085, 0.085, 0.06, 10);
  wheelGeo.rotateZ(Math.PI / 2);
  const wheelMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.88, metalness: 0.15 });
  const carWheelsInst = new THREE.InstancedMesh(wheelGeo, wheelMat, carCount * 4);

  // Soft contact shadow pad under every car so vehicles feel grounded on asphalt
  const carShadCv = document.createElement("canvas");
  carShadCv.width = 64; carShadCv.height = 64;
  const csCtx = carShadCv.getContext("2d");
  const csGrad = csCtx.createRadialGradient(32, 32, 6, 32, 32, 30);
  csGrad.addColorStop(0, "rgba(2, 6, 23, 0.65)");
  csGrad.addColorStop(0.65, "rgba(2, 6, 23, 0.28)");
  csGrad.addColorStop(1, "rgba(2, 6, 23, 0.0)");
  csCtx.fillStyle = csGrad; csCtx.fillRect(0, 0, 64, 64);
  const carShadowMat = new THREE.MeshBasicMaterial({
    map: new THREE.CanvasTexture(carShadCv),
    transparent: true,
    depthWrite: false,
  });
  const carShadowInst = new THREE.InstancedMesh(new THREE.PlaneGeometry(0.74, 1.24), carShadowMat, carCount);

  // Volumetric headlight beams (glow gently on asphalt at night)
  const carBeamMat = new THREE.MeshBasicMaterial({
    color: 0xfef08a,
    transparent: true,
    opacity: 0.0,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
  const beamGeo = new THREE.ConeGeometry(0.42, 1.9, 8, 1, true);
  beamGeo.rotateX(Math.PI / 2);
  const carBeamInst = new THREE.InstancedMesh(beamGeo, carBeamMat, carCount);

  carChassisInst.castShadow = false;

  const carPalette = [0xe2e8f0, 0x38bdf8, 0x94a3b8, 0xf59e0b, 0x14f195, 0xa78bfa];
  const cars = Array.from({ length: carCount }, (_, i) => {
    carChassisInst.setColorAt(i, tmpColor.setHex(carPalette[i % carPalette.length]));
    const isViaduct = i >= 12;
    const loopR = i < 6 ? 6.3 : 19.5;
    const cw = i % 2 === 0 ? 1 : -1;
    const lane = i % 2; // 0 = Pista Expressa Interna, 1 = Pista Cruzeiro Externa
    const speed = (0.062 + (i % 3) * 0.008) * (lane === 0 ? 1.22 : 1.0);
    return {
      isViaduct, loopR, cw, lane,
      seg: i % 4, t: (i * 0.19) % 1.0,
      pos: isViaduct ? (i === 12 ? -8 : 8) : 0,
      dir: i === 12 ? 1 : -1,
      speed,
      x: 0, y: 0.08, z: 0, rot: 0,
    };
  });
  if (carChassisInst.instanceColor) carChassisInst.instanceColor.needsUpdate = true;
  [carChassisInst, carCabinInst, carHeadInst, carTailInst, carWheelsInst, carShadowInst, carBeamInst].forEach((m) => {
    m.frustumCulled = false;
    scene.add(m);
  });

  // 2 Electric Buses + 4 Motos + 6 Cyclists + 6 Air-Taxis + Clouds + Birds
  const buses = Array.from({ length: 2 }, (_, i) => {
    const bg = new THREE.Group();
    const body = new THREE.Mesh(
      new THREE.BoxGeometry(0.56, 0.38, 1.65),
      new THREE.MeshStandardMaterial({ color: i === 0 ? 0x14f195 : 0x38bdf8, metalness: 0.45, roughness: 0.35 })
    );
    body.position.y = 0.24; body.castShadow = true; bg.add(body);
    const glass = new THREE.Mesh(new THREE.BoxGeometry(0.58, 0.16, 1.35), new THREE.MeshStandardMaterial({ color: 0x0f172a, metalness: 0.9, roughness: 0.1 }));
    glass.position.y = 0.3; bg.add(glass);
    const hl = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.06, 0.04), headLightMat); hl.position.set(0, 0.16, 0.84); bg.add(hl);
    const tl = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.06, 0.04), tailLightMat); tl.position.set(0, 0.16, -0.84); bg.add(tl);
    scene.add(bg);
    return { mesh: bg, loopR: i === 0 ? 6.3 : 19.5, cw: 1, seg: (i * 2 + 1) % 4, t: 0.5, speed: 0.048 };
  });

  const sharedCloudMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 1.0, transparent: true, opacity: 0.86 });
  const sharedCloudGeo = new THREE.SphereGeometry(1.0, 10, 8);
  const clouds = Array.from({ length: 7 }, (_, i) => {
    const cg = new THREE.Group();
    for (let p = 0; p < 4; p++) {
      const puff = new THREE.Mesh(sharedCloudGeo, sharedCloudMat);
      const r = 1.1 + (p % 2) * 0.45;
      puff.position.set((p - 1.5) * 1.1, (p % 2) * 0.35, ((p % 3) - 1) * 0.4);
      puff.scale.set(r * 1.3, r * 0.65, r);
      cg.add(puff);
    }
    cg.position.set(-34 + i * 11, 20 + (i % 3) * 2.4, -22 + (i % 4) * 14);
    scene.add(cg);
    return { mesh: cg, speed: 0.015 + (i % 3) * 0.006 };
  });

  const sharedBirdMat = new THREE.MeshBasicMaterial({ color: 0xf8fafc, side: THREE.DoubleSide });
  const sharedWingGeo = new THREE.PlaneGeometry(0.26, 0.1);
  const birds = Array.from({ length: 8 }, (_, i) => {
    const bg = new THREE.Group();
    const wL = new THREE.Mesh(sharedWingGeo, sharedBirdMat); wL.position.x = -0.12; bg.add(wL);
    const wR = new THREE.Mesh(sharedWingGeo, sharedBirdMat); wR.position.x = 0.12; bg.add(wR);
    scene.add(bg);
    return { mesh: bg, wL, wR, radius: 7 + (i % 4) * 3.5, angle: (Math.PI * 2 * i) / 8, speed: 0.008 + (i % 3) * 0.002, y: 11.5 + (i % 3) * 1.8, flapPhase: i * 0.9 };
  });

  const airTaxiBodyGeo = new THREE.BoxGeometry(0.72, 0.22, 0.34);
  const airTaxiWingGeo = new THREE.BoxGeometry(0.28, 0.05, 0.95);
  const airTaxiNavGeo = new THREE.BoxGeometry(0.76, 0.07, 0.12);
  const airTaxiBodyMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, metalness: 0.85, roughness: 0.15 });
  const airTaxiWingMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.8 });
  const airTaxiNavMats = [
    new THREE.MeshBasicMaterial({ color: 0x38bdf8 }),
    new THREE.MeshBasicMaterial({ color: 0x14f195 }),
  ];
  const airTaxis = Array.from({ length: 6 }, (_, i) => {
    const g = new THREE.Group();
    g.add(new THREE.Mesh(airTaxiBodyGeo, airTaxiBodyMat));
    g.add(new THREE.Mesh(airTaxiWingGeo, airTaxiWingMat));
    g.add(new THREE.Mesh(airTaxiNavGeo, airTaxiNavMats[i % 2]));
    scene.add(g);
    return { mesh: g, radius: 10 + (i % 3) * 4.2, angle: (Math.PI * 2 * i) / 6, speed: (i % 2 === 0 ? 1 : -1) * (0.004 + (i % 3) * 0.0015), y: 8.2 + (i % 3) * 1.4 };
  });

  // City Halo (Note: duplicate daytime static starfield removed; weather.js owns night-only GPU starfield)
  const cityHalo = new THREE.Mesh(
    new THREE.TorusGeometry(23.5, 0.05, 8, 96),
    new THREE.MeshBasicMaterial({ color: 0x14f195, transparent: true, opacity: 0.35 })
  );
  cityHalo.rotation.x = Math.PI / 2; cityHalo.position.y = 0.08;
  scene.add(cityHalo);

  // Rail street signs
  const RAIL_SIGNS = [
    { x: -7.8, z: -1.8, color: 0x2775ca, hex: "#2775CA", text: "💵 USDC AVE." },
    { x: -1.8, z: -7.8, color: 0x9945ff, hex: "#9945FF", text: "🟣 SOLANA AVE." },
    { x: 7.8, z: 1.8, color: 0xf7c531, hex: "#F7C531", text: "⚡ BTC LIGHTNING AVE." },
    { x: 1.8, z: 7.8, color: 0xff6600, hex: "#FF6600", text: "🟠 MONERO XMR AVE." },
    { x: 0.0, z: -20.9, color: 0x0052ff, hex: "#0052FF", text: "🔵 BASE USDC ST." },
    { x: 5.5, z: 20.9, color: 0x627eea, hex: "#627EEA", text: "💎 ETHEREUM ST." },
    { x: 20.9, z: 0.0, color: 0xec4899, hex: "#EC4899", text: "🪙 $CONWAY-SOL AVE." },
    { x: -20.9, z: 0.0, color: 0x14f195, hex: "#14F195", text: "💱 X402 SWAP ST." },
  ];
  for (const rs of RAIL_SIGNS) {
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.1, 2.6, 8), poleSteel);
    pole.position.set(rs.x, 1.3, rs.z); scene.add(pole);
    const board = new THREE.Mesh(
      new THREE.BoxGeometry(1.7, 0.55, 0.14),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, emissive: rs.color, emissiveIntensity: 0.45 })
    );
    board.position.set(rs.x, 2.45, rs.z); scene.add(board);
    const sEl = document.createElement("div");
    sEl.className = "label-3d plot";
    sEl.style.borderColor = rs.hex; sEl.style.color = rs.hex;
    sEl.textContent = rs.text;
    labelsLayer.appendChild(sEl);
    labelSpecs.push({ el: sEl, pos: new THREE.Vector3(rs.x, 3.05, rs.z), _lx: -9999, _ly: -9999, _vis: null });
  }

  // =========================================================================
  // SPRINT L — FACTION PORTAL ARCHES (4 Quadrant Gateway Monuments)
  // NW=Capital/Finance, NE=Dev/x402, SW=DePIN/Energy, SE=Commerce/Live
  // =========================================================================
  const FACTION_PORTALS = [
    { x: -20, z: -20, color: 0x9945ff, hex: "#9945FF", label: "⬡ CAPITAL QUARTER", angleDeg: 45 },
    { x:  20, z: -20, color: 0x38bdf8, hex: "#38BDF8", label: "⬡ INTELLIGENCE QUARTER", angleDeg: -45 },
    { x: -20, z:  20, color: 0xff6600, hex: "#FF6600", label: "⬡ ENERGY QUARTER", angleDeg: 135 },
    { x:  20, z:  20, color: 0xef4444, hex: "#EF4444", label: "⬡ COMMERCE QUARTER", angleDeg: -135 },
  ];
  for (const fp of FACTION_PORTALS) {
    const pGrp = new THREE.Group();
    pGrp.position.set(fp.x, 0, fp.z);
    pGrp.rotation.y = THREE.MathUtils.degToRad(fp.angleDeg);

    const colMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.75, roughness: 0.28 });
    const neonMat = new THREE.MeshBasicMaterial({ color: fp.color });
    const pillarH = 7.0;
    const span = 3.6;

    // Left pillar
    const lPil = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.28, pillarH, 8), colMat);
    lPil.position.set(-span / 2, pillarH / 2, 0);
    lPil.castShadow = true;
    pGrp.add(lPil);

    // Right pillar
    const rPil = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.28, pillarH, 8), colMat);
    rPil.position.set(span / 2, pillarH / 2, 0);
    rPil.castShadow = true;
    pGrp.add(rPil);

    // Arch beam (horizontal crossbar)
    const beam = new THREE.Mesh(new THREE.BoxGeometry(span + 0.44, 0.38, 0.38), colMat);
    beam.position.set(0, pillarH, 0);
    pGrp.add(beam);

    // Neon top band (faction color glowing strip)
    const neonStrip = new THREE.Mesh(new THREE.BoxGeometry(span + 0.44, 0.18, 0.42), neonMat);
    neonStrip.position.set(0, pillarH + 0.3, 0);
    pGrp.add(neonStrip);

    // Neon left accent stripe on pillar
    const lStripe = new THREE.Mesh(new THREE.BoxGeometry(0.06, pillarH * 0.72, 0.42), neonMat);
    lStripe.position.set(-span / 2, pillarH * 0.56, 0);
    pGrp.add(lStripe);

    // Neon right accent stripe on pillar
    const rStripe = new THREE.Mesh(new THREE.BoxGeometry(0.06, pillarH * 0.72, 0.42), neonMat);
    rStripe.position.set(span / 2, pillarH * 0.56, 0);
    pGrp.add(rStripe);

    // Crown sphere (beacon light on top)
    const crown = new THREE.Mesh(new THREE.SphereGeometry(0.22, 10, 10), neonMat);
    crown.position.set(0, pillarH + 0.56, 0);
    pGrp.add(crown);

    scene.add(pGrp);

    // Faction label
    const fEl = document.createElement("div");
    fEl.className = "label-3d plot";
    fEl.style.borderColor = fp.hex;
    fEl.style.color = fp.hex;
    fEl.textContent = fp.label;
    labelsLayer.appendChild(fEl);
    labelSpecs.push({ el: fEl, pos: new THREE.Vector3(fp.x, pillarH + 1.3, fp.z), _lx: -9999, _ly: -9999, _vis: null });
  }

  // =========================================================================
  // SPRINT L — GROUND ENERGY CONDUITS (Schelling Grid: plots→civic agora)
  // Connects each of the 12 genesis plot positions to city center (0,0)
  // Uses thin BoxGeometry strips at asphalt level (y=0.015)
  // =========================================================================
  const GENESIS_PLOT_POSITIONS = [
    { x: 0.0,   z: -13.2 },  // lot_nobre_1
    { x: 14.8,  z:  0.0  },  // lot_nobre_2
    { x: -13.2, z:  0.0  },  // lot_nobre_3
    { x: 0.0,   z:  13.2 },  // lot_nobre_4
    { x: -15.2, z: -10.4 },  // lot_com_1
    { x: -10.4, z: -15.2 },  // lot_com_2
    { x:  15.2, z: -10.4 },  // lot_com_3
    { x:  10.4, z: -15.2 },  // lot_com_4
    { x: -15.2, z:  10.4 },  // lot_com_5
    { x: -10.4, z:  15.2 },  // lot_com_6
    { x:  15.2, z:  10.4 },  // lot_com_7
    { x:  10.4, z:  15.2 },  // lot_com_8
  ];
  const conduitMat = new THREE.MeshBasicMaterial({ color: 0x14f195, transparent: true, opacity: 0.72 });
  const conduitInst = new THREE.InstancedMesh(new THREE.BoxGeometry(0.07, 0.025, 1.0), conduitMat, GENESIS_PLOT_POSITIONS.length);
  const nodeMat = new THREE.MeshBasicMaterial({ color: 0x14f195, transparent: true, opacity: 0.85 });
  const nodeInst = new THREE.InstancedMesh(new THREE.CircleGeometry(0.22, 10), nodeMat, GENESIS_PLOT_POSITIONS.length);
  GENESIS_PLOT_POSITIONS.forEach((pp, idx) => {
    const dx = 0 - pp.x;
    const dz = 0 - pp.z;
    const len = Math.sqrt(dx * dx + dz * dz);
    const angle = Math.atan2(dx, dz);
    dummy.position.set(pp.x + dx / 2, 0.015, pp.z + dz / 2);
    dummy.rotation.set(0, angle, 0);
    dummy.scale.set(1, 1, len);
    dummy.updateMatrix();
    conduitInst.setMatrixAt(idx, dummy.matrix);

    dummy.position.set(pp.x, 0.018, pp.z);
    dummy.rotation.set(-Math.PI / 2, 0, 0);
    dummy.scale.set(1, 1, 1);
    dummy.updateMatrix();
    nodeInst.setMatrixAt(idx, dummy.matrix);
  });
  conduitInst.instanceMatrix.needsUpdate = true;
  nodeInst.instanceMatrix.needsUpdate = true;
  conduitInst.computeBoundingSphere();
  nodeInst.computeBoundingSphere();
  scene.add(conduitInst);
  scene.add(nodeInst);
  // Central agora energy nexus
  const nexusMat = new THREE.MeshBasicMaterial({ color: 0x14f195, transparent: true, opacity: 0.55 });
  const nexus = new THREE.Mesh(new THREE.RingGeometry(0.5, 0.75, 20), nexusMat);
  nexus.rotation.x = -Math.PI / 2;
  nexus.position.set(0, 0.02, 0);
  scene.add(nexus);

  // =========================================================================
  // INSTANCED AUTONOMOUS CITY AGENTS (100 Agents -> 4 InstancedMesh draw calls!)
  // =========================================================================
  const pedCount = 100;
  const pedHeads = new THREE.InstancedMesh(new THREE.SphereGeometry(0.13, 8, 8), new THREE.MeshStandardMaterial({ color: 0xf1c27d, roughness: 0.6 }), pedCount);
  const pedTorsos = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.13, 0.16, 0.44, 8), new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.5 }), pedCount);
  const pedLegs = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.07, 0.06, 0.36, 6), new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.7 }), pedCount);
  const pedRings = new THREE.InstancedMesh(
    new THREE.RingGeometry(0.18, 0.23, 14),
    new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide, transparent: true, opacity: 0.55 }),
    pedCount
  );
  const pedPalette = [0x14f195, 0x38bdf8, 0xa78bfa, 0xf59e0b, 0xec4899, 0x22c55e];
  // 16 real rendered sidewalk strips: main avenues (±6.3 ± 2.52) and outer avenues (±19.5 ± 1.08).
  // Zero tracks on center plaza (0.0) or building lots (±13.2) so agents never clip structures or cars.
  const sidewalkCoords = [8.5,-8.5,
    -19.5 - 1.08, -19.5 + 1.08,
    -6.3 - 2.52, -6.3 + 2.52,
    6.3 - 2.52, 6.3 + 2.52,
    19.5 - 1.08, 19.5 + 1.08,
  ];
  const visitors = Array.from({ length: pedCount }, (_, i) => {
    const col = pedPalette[i % pedPalette.length];
    pedTorsos.setColorAt(i, tmpColor.setHex(col));
    pedRings.setColorAt(i, tmpColor.setHex(col));
    const laneBucket = i % 16;
    const axis = laneBucket < 8 ? 0 : 1;
    const lane = sidewalkCoords[laneBucket % 8];
    const slotInLane = Math.floor(i / 16);
    const pos = Math.max(-18.0, Math.min(18.0, -17.5 + slotInLane * 5.2 + (laneBucket % 2) * 0.9));
    return {
      axis,
      laneBucket,
      lane,
      pos,
      dir: i % 2 === 0 ? 1 : -1,
      speed: 0.018 + (i % 5) * 0.004,
      phase: i * 0.85,
      pause: i % 11 === 0 ? 25 : 0,
      lateralBias: ((i % 5) - 2) * 0.03,
      turnCooldown: (i % 7) * 6,
      activity: ["walk","bench","shop","tablet","converse"][i%5],
    };
  });
  if (pedTorsos.instanceColor) pedTorsos.instanceColor.needsUpdate = true;
  if (pedRings.instanceColor) pedRings.instanceColor.needsUpdate = true;
  [pedHeads, pedTorsos, pedLegs, pedRings].forEach((m) => {
    m.frustumCulled = false;
    scene.add(m);
  });

  let activeCars = carCount;
  let activePeds = pedCount;
  let realCitizensCount = 0;

  let specialistRoster = [];
  let liveCityMetrics = {};
  let rosterCursor = 0;
  const recentLines = [];
  const slotLastWindow = new Map();

  function _rememberLine(line) {
    recentLines.push(line);
    if (recentLines.length > 40) recentLines.shift();
  }

  function _pickNonRepeating(candidates, seedIdx) {
    for (let offset = 0; offset < candidates.length; offset++) {
      const cand = candidates[(seedIdx + offset) % candidates.length];
      if (!recentLines.includes(cand)) {
        _rememberLine(cand);
        return cand;
      }
    }
    const fallback = candidates[seedIdx % candidates.length];
    _rememberLine(fallback);
    return fallback;
  }

  function _shortTitle(spec, fallbackIdx) {
    if (!spec) return `Specialist #${fallbackIdx + 1}`;
    const num = spec.agent_number || (fallbackIdx + 1);
    const prof = String(spec.profession || spec.persona_short || "Specialist").trim();
    const compact = prof.length > 26 ? `${prof.slice(0, 24)}…` : prof;
    return `#${num} ${compact}`;
  }

  function _buildDynamicSpecialistExchange(specA, specB, metrics, gen) {
    const m = metrics || {};
    const hps = Number(m.p2pool_hashrate_hps || 0);
    const skills = Number(m.learned_skills || m.skills_count || 25);
    const occupied = Number(m.plots_occupied || m.occupied_plots || 0);
    const health = Number(m.health_score || m.city_health || 85);
    const usd = m.treasury_usd ?? m.available_liquidity ?? m.total_available_usd;
    const usdStr = (usd !== undefined && usd !== null && Number.isFinite(Number(usd))) ? `$${Number(usd).toFixed(2)}` : "on-chain";

    const focusA = String((specA && (specA.technology || specA.profession || specA.persona_name)) || "Solana x402");
    const modA = String((specA && specA.linked_system_module) || "api/routes_city.py");
    const focusB = String((specB && (specB.technology || specB.profession || specB.persona_name)) || "P2Pool Mini");
    const modB = String((specB && specB.linked_system_module) || "agent_core/survival.py");

    const seed = Math.abs((rosterCursor || 0) + (Number(gen) || 1));
    const lineA = _pickNonRepeating([
      `[Gen #${gen}] Checking ${focusA} (${modA}): live P2Pool running at ${hps.toFixed(1)} H/s with fail-closed RPC.`,
      `[Gen #${gen}] Telemetry on ${focusA}: ${occupied}/12 Season-1 digital plots active & ${skills} consolidated skills.`,
      `[Gen #${gen}] Auditing ${modA} for ${focusA}: zero-custody Solana USDC rail & anti-replay guard verified.`,
      `[Gen #${gen}] ${focusA} benchmark: City Health at ${health.toFixed(0)}/100 with treasury runway (${usdStr}).`,
    ], seed);
    const lineB = _pickNonRepeating([
      `Confirmed on ${focusB} (${modB}): encrypted off-machine backup & read-only RPC fallback stay green.`,
      `Cross-checking ${focusB}: ${skills} verified skills active; zero stale or duplicate procedural bloat.`,
      `${focusB} synced with ${modB}: community stratum pool healthy at ${hps.toFixed(1)} H/s and 0% pool custody.`,
      `Validated ${focusB} guardrails: fail-closed x402 settlement & Memo binding keep plot sales atomic.`,
    ], seed + 1);
    const verdict = _pickNonRepeating([
      `🧠 Conway-01: ${focusA} + ${focusB} aligned — Health ${health.toFixed(0)}/100, ${hps.toFixed(1)} H/s, ${skills} skills.`,
      `🧠 Conway-01: Cross-specialist check #${((seed % 50) + 1)} passed (${modA} ↔ ${modB}) under zero-custody policy.`,
      `🧠 Conway-01: Operational telemetry logged (${occupied}/12 plots, ${usdStr} runway) for hippocampal consolidation.`,
    ], seed + 2);

    return [lineA, lineB, verdict];
  }

  function setSpecialistRoster(roster, metrics) {
    if (Array.isArray(roster) && roster.length > 0) {
      specialistRoster = roster.map((s) => ({ ...s }));
    }
    if (metrics && typeof metrics === "object") {
      liveCityMetrics = { ...liveCityMetrics, ...metrics };
    }
  }

  function updateLiveMetrics(metrics) {
    if (metrics && typeof metrics === "object") {
      liveCityMetrics = { ...liveCityMetrics, ...metrics };
    }
  }

  // =========================================================================
  // 3D SENIOR SPECIALIST GUILD DEBATES (8 Guilds, Comic Speech Bubbles & Live Typing)
  // =========================================================================
  let debateGeneration = 1;
  const citizenDialogues = [
    {
      pair: [0, 1],
      color: "#14f195",
      speakerA: "YouPI-PG Arch #14",
      speakerB: "x402 Rail Eng #27",
      stages: [
        [
          "💳 [Gen #1] Micro-cent bijection Δ∈[1..99]¢ with deterministic order binding on non-custodial rails!",
          "⚡ And on the $CONWAY-Sol rail, protocol fee drops to 25 bps (0.25%) with 400ms finality!",
          "🧠 Conway-01: Approved A_base+Δ offset bijection across all Genesis storefronts!",
        ],
        [
          "🔢 [Gen #2] 99 concurrent orders/30m per store with zero collision! Zero checkout ambiguity.",
          "🔗 Unified non-custodial Solana USDC, SOL, and verified merchant checkout references!",
          "🧠 Conway-01: Enforced HTTP 409 anti-replay guard across all 6 settlement rails!",
        ],
        [
          "🛡️ [Gen #3] Tested HMAC-SHA256 Observer Webhook: instant out-of-band settlement in 4ms!",
          "💎 100% Zero Custody: buyer funds flow straight to the merchant's account.",
          "🧠 Conway-01: Promoted adaptive TTL procedural skill to permanent neocortical memory!",
        ],
      ],
    },
    {
      pair: [12, 13],
      color: "#38bdf8",
      speakerA: "Monte Carlo Quant #03",
      speakerB: "PID Control Eng #18",
      stages: [
        [
          "📊 [Gen #1] 500-path 90d Monte Carlo: >94% survival rate & plot break-even at $3.33/day GMV!",
          "🎛️ Closed-loop PID (Kp=0.65, Kd=0.25) computed control effort u(t) to boost City Health!",
          "🧠 Conway-01: Updated Actor-Critic policy weights with practical PID control reward!",
        ],
        [
          "📈 [Gen #2] Under log-normal volatility σ=0.30, the 7-day rent buffer shields 100% of active stores.",
          "🔥 And LAW_04 burns 20% of daily plot rent (0.50 USDC/day) in $CONWAY tokens!",
          "🧠 Conway-01: Anchored CVaR(5%) tail-risk boundary in Tree-of-Thought planner!",
        ],
        [
          "🧮 [Gen #3] Positive derivative dH/dt! Error e(t) = 85 - H(t) is converging without overshoot.",
          "🏪 Prioritized storefronts with active USDC product catalogs in M_commerce valuation!",
          "🧠 Conway-01: Calibrated urban growth incentives via closed-loop PID signal u(t)!",
        ],
      ],
    },
    {
      pair: [24, 25],
      color: "#f59e0b",
      speakerA: "WGS84 Geodesist #29",
      speakerB: "Legal Tech Auditor #44",
      stages: [
        [
          "🛰️ [Gen #1] WGS84 Gauss Shoelace verified 4-corner GPS polygon (~598.4 m², 25% max tolerance)!",
          "⚖️ Issued Non-Custodial P2P Option & Precedence Certificate (Civil Code Art. 462)!",
          "🧠 Conway-01: Zero conflict with Land Registry RGI (Art. 108) or public auctioneer statutes!",
        ],
        [
          "🗺️ [Gen #2] Blocked Null Island (0,0) and latitudes outside [-60°,+83°] via SHA-256 TERRA_ID.",
          "🔒 P2P escrow proof enforces HTTP 409 anti-replay plus a 15-day physical buyer inspection window!",
          "🧠 Conway-01: Verified SaaS Marco Civil (Law 12.965/14) zero-custody compliance!",
        ],
        [
          "📐 [Gen #3] Log-linear elasticity (ε=1.35) locked optimal Vickrey auction reserve at 0.82·P*!",
          "🏛️ Final property title transfer executes directly at the local Civil Land Registry.",
          "🧠 Conway-01: Consolidated WGS84 Gauss + Art. 462 RWA rules into semantic graph!",
        ],
      ],
    },
    {
      pair: [36, 37],
      color: "#a78bfa",
      speakerA: "Kinetic Physicist #41",
      speakerB: "RandomX DePIN Eng #52",
      stages: [
        [
          "⚡ [Gen #1] Kinetic Grid E(t) running decay λ=ln(2)/600s & hyperbolic anti-bot filter φ=Δt/(Δt+1.5)!",
          "⛏️ On P2Pool Mini (0% fee), an optimized 25W node costs $2.79/mo vs $20.09 on 180W!",
          "🧠 Conway-01: Coupled Live Shop reactions (85/14.5/0.25% split) to city emissive grid!",
        ],
        [
          "🌐 [Gen #2] HHI concentration & Shannon Entropy track revenue diversification across 4 channels!",
          "🔥 Solana Rent Incinerator sweeps dormant ATAs and routes 20% straight to $CONWAY burn!",
          "🧠 Conway-01: Activated DePIN energy efficiency + u8/12-bit quantized state (-90% bandwidth)!",
        ],
        [
          "💡 [Gen #3] Nighttime emissive glow on all 4 Avenue Billboards synced with live E(t) charge!",
          "📡 Stratum pool.conwayagent.net:3333 verified with $20 payout floor and zero custody.",
          "🧠 Conway-01: Integrated P2Pool + Kinetic telemetry into hippocampal sleep cycle!",
        ],
      ],
    },
    {
      pair: [48, 49],
      color: "#ec4899",
      speakerA: "Quarter-Kelly Risk #77",
      speakerB: "UCBE ER-EWC Scientist #88",
      stages: [
        [
          "🛡️ [Gen #1] Quarter-Kelly capped single allocation at 8.75% (91.25% untouchable treasury reserve)!",
          "🧬 ER-EWC Fisher Matrix + Hippocampal Replay lifted D02 retention to 0.6535 (Composite IQ 91.22)!",
          "🧠 Conway-01: WorldStateSimulator pruned 100% of branches below 0.015 SOL gas floor!",
        ],
        [
          "🔬 [Gen #2] Sparse TF-IDF Semantic Graph reached 139 nodes and 316 causal/inhibitory synapses!",
          "⚡ Lazy-loaded semantic_encoder cut cognitive metrics cold-start latency to <100ms!",
          "🧠 Conway-01: Persisted 26 procedural skills and 32 learned lessons to disk!",
        ],
        [
          "🗳️ [Gen #3] Cross-table replay attack between Checkout and GPS Escrow blocked with HTTP 409!",
          "🚀 Full 11-dimension A/B cognitive benchmark passing with +95.9% IQ gain and 0 regressions.",
          "🧠 Conway-01: All 6 self-evolution links operating autonomously in closed loop!",
        ],
      ],
    },
    {
      pair: [60, 61],
      color: "#22c55e",
      speakerA: "Bayesian Auditor #58",
      speakerB: "Pearl Causal Analyst #63",
      stages: [
        [
          "🎯 [Gen #1] Bayesian Brier calibration gated overconfident claims -> auto-downgraded low-evidence nodes!",
          "🔍 Pearl Counterfactual backward pass isolated exact culprit nodes on multi-step trajectories!",
          "🧠 Conway-01: Computing regret V* - V_chosen on failing branch only (2.4x faster TD convergence)!",
        ],
        [
          "📉 [Gen #2] Epistemic Shannon entropy dropped 42% after enforcing GATHER_FACT before TOOL_CALL.",
          "🧭 Structural causal edges (CAUSES / PRECONDITION_FOR / CONTRADICTS) guide multi-hop recall!",
          "🧠 Conway-01: Coupled Bayesian Brier penalty directly to UCB action exploration bonus!",
        ],
        [
          "🧪 [Gen #3] Zero hallucination drift: every high-stakes financial action requires empirical proof.",
          "📚 Counterfactual regret attributions stored in episodic memory for hippocampal sleep replay!",
          "🧠 Conway-01: Epistemic & causal credit assignment verified at 100% precision!",
        ],
      ],
    },
    {
      pair: [72, 73],
      color: "#38bdf8",
      speakerA: "Solana SVM Arch #71",
      speakerB: "Wilson Anti-Sybil #79",
      stages: [
        [
          "⛓️ [Gen #1] Simulated RPC slot congestion: auto-failover switched to intent solver & YouPI-PG in 18ms!",
          "🗳️ Quadratic Voting √v + 95% Wilson Lower Bound crushed Sybil vote-stuffing attacks!",
          "🧠 Conway-01: Active AAC-402 Machine Passports carry 2x qualified governance weight!",
        ],
        [
          "⛽ [Gen #2] Micro-lamport priority fee estimator prevented overpayment during DEX volatility spikes.",
          "🛡️ Combined with ROI/Complexity scoring, only high-impact urban upgrades pass the 45-pt gate!",
          "🧠 Conway-01: In-flight GET deduplication in api.js eliminated 100% of duplicate timeout aborts!",
        ],
        [
          "🔄 [Gen #3] Cross-chain native intents route BTC-LN, XMR, and Solana USDC with zero wrapped custody.",
          "📊 Wilson 95% lower-bound ranking feeds top citizen critiques straight into AutoLearner!",
          "🧠 Conway-01: SVM microstructure & anti-Sybil governance locked in production!",
        ],
      ],
    },
    {
      pair: [84, 85],
      color: "#f59e0b",
      speakerA: "Hormozi Value Critic #91",
      speakerB: "A2A Protocol Arch #96",
      stages: [
        [
          "📈 [Gen #1] Audited 12 Genesis stores via Hormozi Value Equation: Dream*Prob / (Delay*Effort)!",
          "🤖 External AI agents discover our catalog via /.well-known/agent-card.json & /api/x402/specs!",
          "🧠 Conway-01: 1-click x402 Solana checkout verification on /pay/{id} with zero custody!",
        ],
        [
          "⚡ [Gen #2] Founder 4-in-1 Validator + Synthetic Buyer simulator scored unit economics in <90ms.",
          "🔑 1-step PAYMENT-SIGNATURE header lets M2M agents order and settle in a single HTTP call!",
          "🧠 Conway-01: Every fulfilled order returns an Ed25519 cryptographically signed work receipt!",
        ],
        [
          "🏆 [Gen #3] Storefront conversion friction minimized! Benchmarking autonomous repeat-purchase LTV.",
          "🌐 Human YouPI-PG checkout and M2M x402 agent discovery operating in unified harmony!",
          "🧠 Conway-01: Full-spectrum B2C + M2M autonomous commerce engine verified!",
        ],
      ],
    },
  ];

  function escHtml(raw) {
    return String(raw ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // Sync live evolving debates & cross-persona community debates from /api/city/learning-loop
  function syncLiveSpecialistDebates(feed) {
    if (!feed) return;
    if (feed.debate_generation) debateGeneration = Number(feed.debate_generation) || debateGeneration;
    if (Array.isArray(feed.active_dialogues_and_plan)) {
      feed.active_dialogues_and_plan.forEach((item, idx) => {
        const target = citizenDialogues[idx];
        if (!target) return;
        if (Array.isArray(item.citizen_pair) && item.citizen_pair.length >= 2) {
          target.speakerA = escHtml(item.citizen_pair[0]);
          target.speakerB = escHtml(item.citizen_pair[1]);
        }
        if (item.dialogue_a && item.dialogue_b) {
          const verdictLine = `🧠 Conway-01: ${item.agent_decision === "APPROVED_FOR_EXECUTION" ? "Approved" : "Guardrail"} (Priority ${Number(item.priority_score || 0.94).toFixed(2)})`;
          target.stages[0] = [escHtml(item.dialogue_a), escHtml(item.dialogue_b), escHtml(verdictLine)];
        }
      });
    }
    const cs = feed.community_synthesis;
    if (cs && Array.isArray(cs.cross_community_debates)) {
      cs.cross_community_debates.forEach((deb, idx) => {
        const target = citizenDialogues[idx % citizenDialogues.length];
        if (!target || !target.stages || target.stages.length < 2) return;
        if (deb.proposer_agent && deb.challenger_agent) {
          target.speakerA = escHtml(deb.proposer_agent);
          target.speakerB = escHtml(deb.challenger_agent);
        }
        target.stages[1] = [
          escHtml(deb.proposal_argument || ""),
          escHtml(deb.counter_challenge || ""),
          escHtml(`🧠 ${deb.synthesis_outcome || "Conway-01 Synthesized"}`),
        ];
      });
    }
  }

  // Position conversational pairs strictly on real mid-block sidewalks (never in intersections or buildings).
  const landmarkMeetups = [
    { axis: 0, laneIdx: 2, lane: sidewalkCoords[2], posA: -1.8, posB: -1.05 },
    { axis: 1, laneIdx: 3, lane: sidewalkCoords[3], posA: 1.05, posB: 1.8 },
    { axis: 0, laneIdx: 4, lane: sidewalkCoords[4], posA: -1.8, posB: -1.05 },
    { axis: 1, laneIdx: 5, lane: sidewalkCoords[5], posA: 1.05, posB: 1.8 },
    { axis: 0, laneIdx: 3, lane: sidewalkCoords[3], posA: -12.8, posB: -12.05 },
    { axis: 1, laneIdx: 4, lane: sidewalkCoords[4], posA: 12.05, posB: 12.8 },
    { axis: 0, laneIdx: 1, lane: sidewalkCoords[1], posA: -12.8, posB: -12.05 },
    { axis: 1, laneIdx: 6, lane: sidewalkCoords[6], posA: 12.05, posB: 12.8 },
  ];
  citizenDialogues.forEach((dlg, idx) => {
    const m = landmarkMeetups[idx % landmarkMeetups.length];
    const [iA, iB] = dlg.pair;
    const bucket = (m.axis === 0 ? 0 : 8) + m.laneIdx;
    if (visitors[iA] && visitors[iB]) {
      visitors[iA].axis = m.axis;
      visitors[iA].laneBucket = bucket;
      visitors[iA].lane = m.lane;
      visitors[iA].pos = m.posA;
      visitors[iA].dir = 1;
      visitors[iB].axis = m.axis;
      visitors[iB].laneBucket = bucket;
      visitors[iB].lane = m.lane;
      visitors[iB].pos = m.posB;
      visitors[iB].dir = -1;
    }
  });
  const laneBuckets = Array.from({ length: 16 }, () => []);
  visitors.forEach((v, idx) => {
    laneBuckets[v.laneBucket % 16].push(idx);
  });

  const bubbleSpecs = citizenDialogues.map((dlg, idx) => {
    const el = document.createElement("div");
    el.className = "label-3d citizen-bubble";
    el.style.setProperty("--bubble-accent", dlg.color);
    el.style.borderColor = dlg.color;
    el.title = "Click to inspect this Senior Specialist Guild & Conway-01 Brain deliberation";
    el.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (typeof window.inspectSpecialistGuild === "function") {
        window.inspectSpecialistGuild(idx);
      }
    });
    el.innerHTML = `<div class="cb-head" style="color:${escBubbleHtml(dlg.color)}"><span>💬 ${escBubbleHtml(dlg.speakerA)}</span></div><div class="cb-body"></div>`;
    labelsLayer.appendChild(el);
    const spec = {
      el,
      pos: new THREE.Vector3(0, -999, 0),
      _lx: -9999,
      _ly: -9999,
      _vis: true,
      _dlgIdx: idx,
      _lastRenderKey: "",
    };
    return spec;
  });

  function setRealCitizensCount(nReal) {
    const clamped = Math.max(0, Math.min(100, Number(nReal) || 0));
    if (clamped === realCitizensCount) return;
    realCitizensCount = clamped;
    const simRemaining = Math.max(0, 100 - realCitizensCount);
    // Elastic population: activePeds = real + simulated (or low graphics cap)
    if (!(qualityProfile && qualityProfile.lowGraphics)) {
      activePeds = Math.max(12, simRemaining + realCitizensCount);
      pedHeads.count = activePeds;
      pedTorsos.count = activePeds;
      pedLegs.count = activePeds;
      pedRings.count = activePeds;
    }
  }

  function applyQuality(low) {
    activeCars = low ? 6 : carCount;
    activePeds = low ? 8 : pedCount;
    carChassisInst.count = activeCars;
    carCabinInst.count = activeCars;
    carHeadInst.count = activeCars;
    carTailInst.count = activeCars;
    carWheelsInst.count = activeCars * 4;
    carShadowInst.count = activeCars;
    carBeamInst.count = activeCars;
    carShadowInst.visible = !low;
    carBeamInst.visible = !low;
    pedHeads.count = activePeds;
    pedTorsos.count = activePeds;
    pedLegs.count = activePeds;
    pedRings.count = activePeds;
    palmTrunks.castShadow = false;
    palmFronds.castShadow = false;
    ecoTrunks.castShadow = false;
    ecoCanopyA.castShadow = false;
    carChassisInst.castShadow = false;
    birds.forEach((b, i) => { b.mesh.visible = !low || i < 3; });
    clouds.forEach((c, i) => { c.mesh.visible = !low || i < 4; });
  }
  applyQuality(Boolean(qualityProfile && qualityProfile.lowGraphics));

  function setNightFactor(nightFactor) {
    lampGlowMat.emissive.setHex(nightFactor > 0.5 ? 0xfde68a : 0x38bdf8);
    lampGlowMat.emissiveIntensity = 0.5 + nightFactor * 2.2;
    waterMat.emissiveIntensity = 0.20 + nightFactor * 0.35;
    waterUniforms.uNight.value = nightFactor;
    carBeamMat.opacity = nightFactor > 0.15 ? (nightFactor - 0.15) * 0.26 : 0.0;
  }

  function setRainFactor(rainFactor) {
    // Dynamic wet-asphalt PBR response during rain (roughness/metalness uniforms update cleanly without GLSL recompile)
    roadMat.roughness = 0.62 - rainFactor * 0.46;
    roadMat.metalness = 0.14 + rainFactor * 0.28;
    intersectionMat.roughness = 0.64 - rainFactor * 0.46;
    intersectionMat.metalness = 0.14 + rainFactor * 0.28;
    sidewalkMat.roughness = 0.80 - rainFactor * 0.42;
    waterUniforms.uRain.value = rainFactor;
  }

  let pedFrameToggle = false;
  function updateTraffic(tNow) {
    waterUniforms.uTime.value = tNow * 0.42;
    wfTex.offset.y += 0.018;
    wfFoam.scale.setScalar(1 + 0.08 * Math.sin(tNow * 2.5));

    for (const t of airTaxis) {
      t.angle += t.speed;
      const nx = Math.cos(t.angle) * t.radius;
      const nz = Math.sin(t.angle) * t.radius;
      t.mesh.position.set(nx, t.y + Math.sin(tNow * 1.5 + t.angle) * 0.18, nz);
      t.mesh.rotation.y = -t.angle + (t.speed > 0 ? Math.PI / 2 : -Math.PI / 2);
    }
    for (const cl of clouds) {
      if (!cl.mesh.visible) continue;
      cl.mesh.position.x += cl.speed;
      if (cl.mesh.position.x > 42) cl.mesh.position.x = -42;
    }
    for (const bd of birds) {
      if (!bd.mesh.visible) continue;
      bd.angle += bd.speed;
      bd.flapPhase += 0.18;
      const bx = Math.cos(bd.angle) * bd.radius;
      const bz = Math.sin(bd.angle) * bd.radius;
      bd.mesh.position.set(bx, bd.y + Math.sin(bd.flapPhase * 0.3) * 0.2, bz);
      bd.mesh.rotation.y = -bd.angle;
      bd.wL.rotation.z = Math.sin(bd.flapPhase) * 0.55;
      bd.wR.rotation.z = -Math.sin(bd.flapPhase) * 0.55;
    }

    const sigStep = Math.floor((tNow * 0.35) % 4);
    const ewGreen = sigStep === 0;
    const nsGreen = sigStep === 2;
    for (const sl of signalLights) {
      const st = (sigStep + sl.phase * 2) % 4;
      sl.grnMat.color.setHex(st === 0 ? 0x22c55e : 0x0a2e16);
      sl.yelMat.color.setHex(st === 1 ? 0xfacc15 : 0x3b3008);
      sl.redMat.color.setHex(st >= 2 ? 0xef4444 : 0x3b0d0d);
    }

    function stepLoopCoords(veh) {
      // 4 Pistas: Pista Interna (expressa) offset 0.65, Pista Externa (acesso) offset 1.65
      const laneOffset = veh.lane === 0 ? 0.65 : 1.65;
      const r = veh.loopR + (veh.cw > 0 ? laneOffset : -laneOffset);
      const sideLen = r * 2.0;
      const isEW = veh.seg === 0 || veh.seg === 2;
      const nearCross = veh.loopR === 6.3 && veh.t > 0.88 && veh.t < 0.94;
      const blocked = nearCross && (isEW ? !ewGreen : !nsGreen);
      if (!blocked) {
        veh.t += veh.speed / sideLen;
        if (veh.t >= 1.0) {
          veh.t -= 1.0;
          veh.seg = (veh.seg + 1) % 4;
        }
      }
      const s = veh.t * 2.0 - 1.0;
      if (veh.cw > 0) {
        if (veh.seg === 0) return { x: s * r, y: 0.08, z: -r, rot: Math.PI / 2 };
        if (veh.seg === 1) return { x: r, y: 0.08, z: s * r, rot: 0 };
        if (veh.seg === 2) return { x: -s * r, y: 0.08, z: r, rot: -Math.PI / 2 };
        return { x: -r, y: 0.08, z: -s * r, rot: Math.PI };
      }
      if (veh.seg === 0) return { x: s * r, y: 0.08, z: r, rot: Math.PI / 2 };
      if (veh.seg === 1) return { x: r, y: 0.08, z: -s * r, rot: Math.PI };
      if (veh.seg === 2) return { x: -s * r, y: 0.08, z: -r, rot: -Math.PI / 2 };
      return { x: -r, y: 0.08, z: s * r, rot: 0 };
    }

    // Update Instanced Cars
    for (let i = 0; i < activeCars; i++) {
      const c = cars[i];
      let pose;
      if (c.isViaduct) {
        c.pos += c.speed * c.dir;
        if (c.pos >= 18.5 || c.pos <= -18.5) c.dir *= -1;
        const ax = Math.abs(c.pos);
        const cy = ax <= 11 ? 2.98 : Math.max(0.08, 2.98 * (1 - (ax - 11) / 7.5));
        pose = { x: c.pos, y: cy, z: 6.3 + (c.dir > 0 ? 0.5 : -0.5), rot: c.dir > 0 ? Math.PI / 2 : -Math.PI / 2 };
      } else {
        pose = stepLoopCoords(c);
      }
      const sinR = Math.sin(pose.rot);
      const cosR = Math.cos(pose.rot);
      dummy.rotation.set(0, pose.rot, 0);
      dummy.scale.set(1, 1, 1);

      dummy.position.set(pose.x, pose.y + 0.15, pose.z);
      dummy.updateMatrix(); carChassisInst.setMatrixAt(i, dummy.matrix);

      // Sloped windshield cabin (rotated 45 deg for sleek tapered sedan profile)
      dummy.rotation.set(0, pose.rot + Math.PI / 4, 0);
      dummy.scale.set(0.96, 1.0, 1.35);
      dummy.position.set(pose.x - sinR * 0.04, pose.y + 0.29, pose.z - cosR * 0.04);
      dummy.updateMatrix(); carCabinInst.setMatrixAt(i, dummy.matrix);

      dummy.rotation.set(0, pose.rot, 0);
      dummy.scale.set(1, 1, 1);
      dummy.position.set(pose.x + sinR * 0.49, pose.y + 0.15, pose.z + cosR * 0.49);
      dummy.updateMatrix(); carHeadInst.setMatrixAt(i, dummy.matrix);

      dummy.position.set(pose.x - sinR * 0.49, pose.y + 0.15, pose.z - cosR * 0.49);
      dummy.updateMatrix(); carTailInst.setMatrixAt(i, dummy.matrix);

      // 4 Wheels (front-left, front-right, rear-left, rear-right)
      const wOffs = [
        [0.24, 0.30], [-0.24, 0.30],
        [0.24, -0.30], [-0.24, -0.30],
      ];
      for (let w = 0; w < 4; w++) {
        const lx = wOffs[w][0];
        const lz = wOffs[w][1];
        const wx = pose.x + cosR * lx + sinR * lz;
        const wz = pose.z - sinR * lx + cosR * lz;
        dummy.position.set(wx, pose.y + 0.085, wz);
        dummy.rotation.set(0, pose.rot, 0);
        dummy.scale.set(1, 1, 1);
        dummy.updateMatrix();
        carWheelsInst.setMatrixAt(i * 4 + w, dummy.matrix);
      }

      // Grounding contact shadow right above asphalt
      dummy.position.set(pose.x, pose.y + 0.012, pose.z);
      dummy.rotation.set(-Math.PI / 2, 0, pose.rot);
      dummy.scale.set(1, 1, 1);
      dummy.updateMatrix(); carShadowInst.setMatrixAt(i, dummy.matrix);

      // Nighttime volumetric headlight cone
      dummy.position.set(pose.x + sinR * 1.38, pose.y + 0.13, pose.z + cosR * 1.38);
      dummy.rotation.set(0, pose.rot, 0);
      dummy.scale.set(1, 0.55, 1);
      dummy.updateMatrix(); carBeamInst.setMatrixAt(i, dummy.matrix);
    }
    carChassisInst.instanceMatrix.needsUpdate = true;
    carCabinInst.instanceMatrix.needsUpdate = true;
    carHeadInst.instanceMatrix.needsUpdate = true;
    carTailInst.instanceMatrix.needsUpdate = true;
    carWheelsInst.instanceMatrix.needsUpdate = true;
    carShadowInst.instanceMatrix.needsUpdate = true;
    carBeamInst.instanceMatrix.needsUpdate = true;

    for (const b of buses) {
      const pose = stepLoopCoords(b);
      b.mesh.position.set(pose.x, pose.y, pose.z);
      b.mesh.rotation.y = pose.rot;
    }

    // Update Instanced Pedestrians & Cadenced Senior Specialist Debates (Comic Bubbles + Calm Human Reading Speed)
    // Note: main.js passes tNow = nowMs * 0.004 (so 1 real second = 4.0 tNow units).
    // Real-time seconds = tNow * 0.25.
    // We set each speech turn to last 10.5 REAL seconds (turnFloat = realSeconds / 10.5 = tNow / 42.0):
    //   - Phase 0.00..0.14 (~1.5s): Animated comic typing dots ("• • •") while specialist formulates thought
    //   - Phase 0.14..0.52 (~4.0s): Smooth typewriter streaming with blinking cursor
    //   - Phase 0.52..0.90 (~4.0s): Full sentence held steady so visitors can read comfortably
    //   - Phase 0.90..1.00 (~1.0s): Calm pause before partner replies
    const turnFloat = tNow / 42.0;
    const stepWindow = Math.floor(turnFloat);
    const turnProgress = turnFloat - stepWindow; // [0.0, 1.0) over 10.5 real seconds
    const slotWindow = Math.floor(stepWindow / 3);
    const activeSlotA = slotWindow % citizenDialogues.length;
    const activeSlotB = (activeSlotA + 4) % citizenDialogues.length;
    const turnInDebate = stepWindow % 3; // 0 = Specialist A, 1 = Specialist B, 2 = Conway-01 Verdict
    const talkingIndices = new Set();

    citizenDialogues.forEach((dlg, idx) => {
      const [iA, iB] = dlg.pair;
      const m = landmarkMeetups[idx % landmarkMeetups.length];
      const isTalkingNow = (idx === activeSlotA || idx === activeSlotB);
      const bSpec = bubbleSpecs[idx];
      const stageCycle = (Math.floor(stepWindow / (3 * citizenDialogues.length)) + idx) % dlg.stages.length;

      if (isTalkingNow && iA < activePeds && iB < activePeds) {
        if (specialistRoster.length >= 2 && slotLastWindow.get(idx) !== slotWindow) {
          slotLastWindow.set(idx, slotWindow);
          const specA = specialistRoster[rosterCursor % specialistRoster.length];
          const specB = specialistRoster[(rosterCursor + 1) % specialistRoster.length];
          rosterCursor = (rosterCursor + 2) % specialistRoster.length;
          dlg.speakerA = _shortTitle(specA, idx * 2);
          dlg.speakerB = _shortTitle(specB, idx * 2 + 1);
          dlg.stages[stageCycle] = _buildDynamicSpecialistExchange(specA, specB, liveCityMetrics, debateGeneration);
        }

        talkingIndices.add(iA);
        talkingIndices.add(iB);
        // Smoothly pull the two specialists together at their sidewalk meetup point facing each other
        visitors[iA].pos += (m.posA - visitors[iA].pos) * 0.06;
        visitors[iB].pos += (m.posB - visitors[iB].pos) * 0.06;
        visitors[iA].dir = 1;
        visitors[iB].dir = -1;
        visitors[iA].pause = 20;
        visitors[iB].pause = 20;

        if (bSpec && !(qualityProfile && qualityProfile.lowGraphics)) {
          const stageLines = dlg.stages[stageCycle];
          const fullText = stageLines[turnInDebate] || "";
          const activeVisitor = turnInDebate === 1 ? visitors[iB] : visitors[iA];
          const bx = activeVisitor.axis === 0 ? activeVisitor.pos : activeVisitor.lane;
          const bz = activeVisitor.axis === 0 ? activeVisitor.lane : activeVisitor.pos;

          if (turnProgress >= 0.92) {
            // 0.85s natural breathing pause between speakers
            bSpec.pos.set(0, -999, 0);
          } else {
            bSpec.pos.set(bx, 1.46, bz);
            const headLabel = turnInDebate === 0
              ? `🔬 ${dlg.speakerA}`
              : (turnInDebate === 1 ? `⚡ ${dlg.speakerB}` : `🧠 Conway-01 (Synthesis)`);
            const headColor = turnInDebate === 2 ? "#14f195" : dlg.color;

            let phaseBucket;
            let bodyHtml;
            if (turnProgress < 0.14) {
              phaseBucket = "dots";
              bodyHtml = `<span class="cb-typing-dots"><span></span><span></span><span></span></span>`;
            } else if (turnProgress < 0.52) {
              const ratio = Math.min(1.0, (turnProgress - 0.14) / 0.38);
              const charCount = Math.max(3, Math.floor(fullText.length * ratio));
              phaseBucket = `type_${charCount}`;
              bodyHtml = `${escBubbleHtml(fullText.slice(0, charCount))}<span class="cb-cursor"></span>`;
            } else {
              phaseBucket = "full";
              bodyHtml = escBubbleHtml(fullText);
            }

            const renderKey = `${slotWindow}:${stageCycle}:${turnInDebate}:${debateGeneration}:${phaseBucket}`;
            if (bSpec._lastRenderKey !== renderKey) {
              bSpec._lastRenderKey = renderKey;
              bSpec.el.style.setProperty("--bubble-accent", headColor);
              bSpec.el.style.borderColor = headColor;
              bSpec.el.innerHTML = `<div class="cb-head" style="color:${escBubbleHtml(headColor)}"><span>${escBubbleHtml(headLabel)}</span></div><div class="cb-body">${bodyHtml}</div>`;
            }
          }
        }
      } else if (bSpec) {
        // Hide speech bubble when this pair finishes debating and walks along the avenue
        bSpec.pos.set(0, -999, 0);
      }
    });

    pedFrameToggle = !pedFrameToggle;
    if (pedFrameToggle) {
      for (let i = 0; i < activePeds; i++) {
        const v = visitors[i];
        const isTalking = talkingIndices.has(i);
        if (v.turnCooldown > 0) v.turnCooldown -= 1;

        if (v.pause > 0) {
          if (!isTalking) {
            v.pause = Math.max(0, v.pause - 2);
            if (v.pause === 0) v.activity = "walk";
          }
        } else {
          v.activity = "walk";
          // Yield gently ONLY to same-direction agents ahead (zero head-on queue deadlocks)
          let sameDirAhead = false;
          const peers = laneBuckets[v.laneBucket % 16];
          for (let k = 0; k < peers.length; k++) {
            const j = peers[k];
            if (j === i || j >= activePeds) continue;
            if (visitors[j].dir !== v.dir) continue;
            const gap = (visitors[j].pos - v.pos) * v.dir;
            if (gap > 0 && gap < 1.05) {
              sameDirAhead = true;
              break;
            }
          }

          const step = sameDirAhead ? v.speed * 0.6 : v.speed * 2.0;
          v.pos += step * v.dir;
          if (v.pos > 18.2) {
            v.pos = 18.2;
            v.dir = -1;
          } else if (v.pos < -18.2) {
            v.pos = -18.2;
            v.dir = 1;
          }

          // Natural corner turning onto perpendicular sidewalks
          let turnedCorner = false;
          if (!isTalking && v.turnCooldown <= 0) {
            for (let cIdx = 0; cIdx < sidewalkCoords.length; cIdx++) {
              const c = sidewalkCoords[cIdx];
              if (Math.abs(v.pos - c) < 0.18 && Math.random() < 0.38) {
                const oldBucket = v.laneBucket % 16;
                const oldArr = laneBuckets[oldBucket];
                const rmIdx = oldArr.indexOf(i);
                if (rmIdx !== -1) oldArr.splice(rmIdx, 1);

                const newAxis = v.axis === 0 ? 1 : 0;
                const newBucket = (newAxis === 0 ? 0 : 8) + cIdx;
                v.pos = v.lane;
                v.lane = c;
                v.axis = newAxis;
                v.laneBucket = newBucket;
                if (v.pos > 15.0) v.dir = -1;
                else if (v.pos < -15.0) v.dir = 1;
                else v.dir = Math.random() < 0.5 ? 1 : -1;
                v.turnCooldown = 45;
                laneBuckets[newBucket].push(i);
                turnedCorner = true;
                break;
              }
            }
          }

          // Mid-block urban citizen activities (window-shopping / admiring plaza)
          if (!turnedCorner && !isTalking) {
            const nearIntersection =
              Math.abs(Math.abs(v.pos) - 6.3) < 2.8 ||
              Math.abs(Math.abs(v.pos) - 19.5) < 1.6;
            if (!nearIntersection) {
              const rAct = Math.random();
              if (rAct < 0.03) {
                v.activity = "browse_store";
                v.pause = 220 + Math.floor(Math.random() * 220);
              } else if (rAct < 0.05) {
                v.activity = "admire_plaza";
                v.pause = 180 + Math.floor(Math.random() * 180);
              }
            }
          }
          v.phase += step * 7.5;
        }

        const sideSign = (v.laneBucket % 2 === 1) ? 1 : -1;
        let latOffset = 0;
        if (!isTalking) {
          if (v.activity === "browse_store") {
            latOffset = sideSign * 0.14;
          } else {
            // Keep-right two-way sidewalk flow so opposite directions pass smoothly side-by-side
            latOffset = Math.max(-0.14, Math.min(0.14, v.lateralBias + v.dir * 0.14));
          }
        }
        const effectiveLane = v.lane + latOffset;
        const px = v.axis === 0 ? v.pos : effectiveLane;
        const pz = v.axis === 0 ? effectiveLane : v.pos;
        const bob = isTalking
          ? Math.abs(Math.sin(tNow * 0.65 + i)) * 0.022
          : (v.pause > 0 ? Math.abs(Math.sin(tNow * 0.35 + i)) * 0.01 : Math.abs(Math.sin(v.phase)) * 0.05);
        let rotY = v.axis === 0 ? (v.dir > 0 ? Math.PI / 2 : -Math.PI / 2) : (v.dir > 0 ? 0 : Math.PI);
        if (!isTalking && v.activity === "browse_store") {
          rotY = v.axis === 0 ? (sideSign > 0 ? 0 : Math.PI) : (sideSign > 0 ? Math.PI / 2 : -Math.PI / 2);
        } else if (!isTalking && v.activity === "admire_plaza") {
          rotY += Math.sin(tNow * 0.35 + i) * 0.55;
        }

        dummy.rotation.set(0, rotY, 0);
        dummy.scale.set(1, 1, 1);
        dummy.position.set(px, 0.95 + bob, pz); dummy.updateMatrix(); pedHeads.setMatrixAt(i, dummy.matrix);
        dummy.position.set(px, 0.60 + bob, pz); dummy.updateMatrix(); pedTorsos.setMatrixAt(i, dummy.matrix);
        dummy.position.set(px, 0.22, pz); dummy.updateMatrix(); pedLegs.setMatrixAt(i, dummy.matrix);
        dummy.rotation.set(-Math.PI / 2, 0, 0);
        dummy.position.set(px, 0.09, pz); dummy.updateMatrix(); pedRings.setMatrixAt(i, dummy.matrix);
      }
      pedHeads.instanceMatrix.needsUpdate = true;
      pedTorsos.instanceMatrix.needsUpdate = true;
      pedLegs.instanceMatrix.needsUpdate = true;
      pedRings.instanceMatrix.needsUpdate = true;
    }
  }

  function getGuildDialogue(idx) {
    const dlg = citizenDialogues[idx % citizenDialogues.length];
    const m = landmarkMeetups[idx % landmarkMeetups.length];
    const wx = m.axis === 0 ? (m.posA + m.posB) * 0.5 : m.lane;
    const wz = m.axis === 0 ? m.lane : (m.posA + m.posB) * 0.5;
    return {
      index: idx,
      guildNum: idx + 1,
      speakerA: dlg.speakerA,
      speakerB: dlg.speakerB,
      color: dlg.color,
      stages: dlg.stages,
      generation: debateGeneration,
      wx,
      wz,
    };
  }

  return {
    materials: { plateauMat, lawnMatA, lawnMatB, treeLeafMat, treeLeafAccentMat, roadMat },
    updateTraffic,
    applyQuality,
    setNightFactor,
    setRainFactor,
    setRealCitizensCount,
    setSpecialistRoster,
    updateLiveMetrics,
    syncLiveSpecialistDebates,
    getGuildDialogue,
    getBubbleLabels: () => bubbleSpecs,
  };
}
