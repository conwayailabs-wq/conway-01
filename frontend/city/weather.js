/**
 * frontend/city/weather.js
 * Physically based Rayleigh/Mie Sky shader (three/addons/objects/Sky.js),
 * GPU twinkling starfield + moon disc at night, GPU vertex-shader precipitation,
 * and dynamic day / night / rain / 4-season lighting & sun-angle controller.
 */
import * as THREE from "three";
import { Sky } from "three/addons/objects/Sky.js";

const PRECIP_MAX_COUNT = 520;
const STAR_COUNT = 420;

const PRECIP_VERTEX_SHADER = `
  uniform float uTime;
  uniform float uSpeed;
  uniform float uSway;
  uniform float uSize;
  uniform float uScale;
  attribute float aPhase;

  void main() {
    float y = mod(position.y - uTime * uSpeed, 24.0);
    float x = position.x + sin(uTime * 1.4 + aPhase) * uSway;
    float z = position.z + cos(uTime * 1.1 + aPhase * 0.7) * (uSway * 0.65);
    vec4 mvPosition = modelViewMatrix * vec4(x, y, z, 1.0);
    gl_PointSize = clamp(uSize * (uScale / max(1.0, -mvPosition.z)), 1.5, 16.0);
    gl_Position = projectionMatrix * mvPosition;
  }
`;

const PRECIP_FRAGMENT_SHADER = `
  uniform vec3 uColor;
  uniform float uOpacity;
  uniform float uIsRain;

  void main() {
    vec2 uv = gl_PointCoord - vec2(0.5);
    float dist = length(vec2(uv.x * (1.0 + uIsRain * 1.6), uv.y * (1.0 - uIsRain * 0.25)));
    if (dist > 0.5) discard;
    float alpha = smoothstep(0.5, 0.1, dist) * uOpacity;
    gl_FragColor = vec4(uColor, alpha);
  }
`;

const STAR_VERTEX_SHADER = `
  uniform float uTime;
  uniform float uOpacity;
  attribute float aPhase;
  attribute float aSize;
  varying float vAlpha;

  void main() {
    float twinkle = 0.55 + 0.45 * sin(uTime * 1.8 + aPhase);
    vAlpha = twinkle * uOpacity;
    vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
    gl_PointSize = aSize;
    gl_Position = projectionMatrix * mvPosition;
  }
`;

const STAR_FRAGMENT_SHADER = `
  varying float vAlpha;
  void main() {
    vec2 uv = gl_PointCoord - vec2(0.5);
    float d = length(uv);
    if (d > 0.5) discard;
    float glow = smoothstep(0.5, 0.05, d);
    gl_FragColor = vec4(0.88, 0.94, 1.0, glow * vAlpha);
  }
`;

export function createWeatherSystem(
  scene,
  renderer,
  { hemiLight, dirLight, plateauMat, lawnMatA, lawnMatB, treeLeafMat, treeLeafAccentMat, getStageHeight, onNightFactorChange, onAtmosphereChange }
) {
  // 1. Physically based Rayleigh/Mie Sky shader (used for sunny/spring/autumn/winter)
  let physSky = null;
  const sunVec = new THREE.Vector3();
  try {
    physSky = new Sky();
    physSky.scale.setScalar(180);
    const u = physSky.material.uniforms;
    u.turbidity.value = 4.5;
    u.rayleigh.value = 1.8;
    u.mieCoefficient.value = 0.004;
    u.mieDirectionalG.value = 0.78;
    scene.add(physSky);
  } catch (err) {
    console.warn("[city-weather] Sky shader unavailable, using gradient dome:", err.message || err);
    physSky = null;
  }

  function setSunAngles(elevationDeg, azimuthDeg, turbidity, rayleigh, mieCoeff) {
    const phi = THREE.MathUtils.degToRad(90 - elevationDeg);
    const theta = THREE.MathUtils.degToRad(azimuthDeg);
    sunVec.setFromSphericalCoords(1, phi, theta);
    if (physSky) {
      const u = physSky.material.uniforms;
      u.sunPosition.value.copy(sunVec);
      u.turbidity.value = turbidity;
      u.rayleigh.value = rayleigh;
      u.mieCoefficient.value = mieCoeff;
    }
    dirLight.position.set(sunVec.x * 42, Math.max(12, sunVec.y * 42), sunVec.z * 42);
  }

  // 2. Gradient Sky Dome (used cleanly for Night & Overcast Rain)
  const skyCv = document.createElement("canvas");
  skyCv.width = 16;
  skyCv.height = 256;
  const skyCtx = skyCv.getContext("2d");
  const skyTex = new THREE.CanvasTexture(skyCv);
  skyTex.colorSpace = THREE.SRGBColorSpace;

  function paintSky(topHex, midHex, botHex) {
    const g = skyCtx.createLinearGradient(0, 0, 0, 256);
    g.addColorStop(0.0, topHex);
    g.addColorStop(0.55, midHex);
    g.addColorStop(1.0, botHex);
    skyCtx.fillStyle = g;
    skyCtx.fillRect(0, 0, 16, 256);
    skyTex.needsUpdate = true;
  }

  paintSky("#020617", "#0c1932", "#1e3a5f");
  const skyDome = new THREE.Mesh(
    new THREE.SphereGeometry(115, 24, 16),
    new THREE.MeshBasicMaterial({ map: skyTex, side: THREE.BackSide, fog: false })
  );
  skyDome.visible = !physSky;
  scene.add(skyDome);

  // 3. GPU Procedural Twinkling Starfield + Moon Disc (Night mode)
  const starPos = new Float32Array(STAR_COUNT * 3);
  const starPhase = new Float32Array(STAR_COUNT);
  const starSize = new Float32Array(STAR_COUNT);
  for (let i = 0; i < STAR_COUNT; i++) {
    const theta = Math.random() * Math.PI * 2;
    const phi = Math.random() * Math.PI * 0.44;
    const r = 98;
    starPos[i * 3] = r * Math.sin(phi) * Math.cos(theta);
    starPos[i * 3 + 1] = r * Math.cos(phi) + 4;
    starPos[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
    starPhase[i] = Math.random() * Math.PI * 2;
    starSize[i] = 1.6 + Math.random() * 2.4;
  }
  const starGeo = new THREE.BufferGeometry();
  starGeo.setAttribute("position", new THREE.BufferAttribute(starPos, 3));
  starGeo.setAttribute("aPhase", new THREE.BufferAttribute(starPhase, 1));
  starGeo.setAttribute("aSize", new THREE.BufferAttribute(starSize, 1));
  const starUniforms = {
    uTime: { value: 0 },
    uOpacity: { value: 0.0 },
  };
  const starMat = new THREE.ShaderMaterial({
    uniforms: starUniforms,
    vertexShader: STAR_VERTEX_SHADER,
    fragmentShader: STAR_FRAGMENT_SHADER,
    transparent: true,
    depthWrite: false,
    fog: false,
  });
  const starField = new THREE.Points(starGeo, starMat);
  starField.visible = false;
  scene.add(starField);

  const moonMesh = new THREE.Mesh(
    new THREE.SphereGeometry(2.6, 16, 12),
    new THREE.MeshBasicMaterial({ color: 0xe2e8f0, fog: false })
  );
  moonMesh.position.set(-48, 52, -46);
  moonMesh.visible = false;
  scene.add(moonMesh);

  // 4. GPU-driven precipitation buffer (static vertex buffer, animated purely on GPU)
  const positions = new Float32Array(PRECIP_MAX_COUNT * 3);
  const phases = new Float32Array(PRECIP_MAX_COUNT);
  for (let i = 0; i < PRECIP_MAX_COUNT; i++) {
    positions[i * 3] = (Math.random() - 0.5) * 48;
    positions[i * 3 + 1] = Math.random() * 24;
    positions[i * 3 + 2] = (Math.random() - 0.5) * 48;
    phases[i] = Math.random() * Math.PI * 2;
  }

  const precipGeo = new THREE.BufferGeometry();
  precipGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  precipGeo.setAttribute("aPhase", new THREE.BufferAttribute(phases, 1));
  precipGeo.setDrawRange(0, PRECIP_MAX_COUNT);

  const uniforms = {
    uTime: { value: 0 },
    uSpeed: { value: 13.0 },
    uSway: { value: 0.14 },
    uSize: { value: 6.0 },
    uScale: { value: Math.max(480, getStageHeight ? getStageHeight() : 600) * 0.55 },
    uColor: { value: new THREE.Color(0xbae6fd) },
    uOpacity: { value: 0.85 },
    uIsRain: { value: 1.0 },
  };

  const precipMat = new THREE.ShaderMaterial({
    uniforms,
    vertexShader: PRECIP_VERTEX_SHADER,
    fragmentShader: PRECIP_FRAGMENT_SHADER,
    transparent: true,
    depthWrite: false,
  });

  const precipPoints = new THREE.Points(precipGeo, precipMat);
  precipPoints.frustumCulled = false;
  precipPoints.visible = false;
  scene.add(precipPoints);

  const seasons = ["spring", "summer", "autumn", "winter"];
  let seasonIdx = 1;
  const autoModes = ["sun", "autumn", "night", "rain", "winter", "spring"];
  let autoIdx = 0;
  let autoAtmosphere = false;
  let currentMode = "night";
  let isLowGraphics = false;

  function setCityAtmosphere(mode, manual = false) {
    currentMode = mode;
    if (manual) {
      autoAtmosphere = false;
      const ab = document.getElementById("wx-auto");
      if (ab) ab.style.opacity = "0.5";
    }
    precipPoints.visible = false;
    starField.visible = false;
    starUniforms.uOpacity.value = 0.0;
    moonMesh.visible = false;
    const usePhysSky = Boolean(physSky && !isLowGraphics);

    if (mode === "sun" || mode === "summer") {
      if (usePhysSky) {
        physSky.visible = true;
        skyDome.visible = false;
        setSunAngles(38, 138, 4.2, 1.6, 0.004);
      } else {
        if (physSky) physSky.visible = false;
        paintSky("#2E9BEA", "#79C7F8", "#BFE6FF");
        skyDome.visible = true;
      }
      scene.background = new THREE.Color(0x9bd6ff);
      scene.fog.color.setHex(0xbfe6ff);
      scene.fog.density = 0.0042;
      hemiLight.color.setHex(0x87cefa);
      hemiLight.groundColor.setHex(0x2e9e4f);
      hemiLight.intensity = 1.05;
      dirLight.color.setHex(0xfff6d6);
      dirLight.intensity = 1.75;
      plateauMat?.color.setHex(0x2e9e4f);
      lawnMatA?.color.setHex(0x3fb950);
      lawnMatB?.color.setHex(0x5bd16a);
      treeLeafMat?.color.setHex(0x2fbf5a);
      treeLeafAccentMat?.color.setHex(0x4ad172);
      renderer.toneMappingExposure = 1.06;
    } else if (mode === "night") {
      if (physSky) physSky.visible = false;
      paintSky("#020617", "#0b152a", "#172b4d");
      skyDome.visible = true;
      starField.visible = true;
      starUniforms.uOpacity.value = 0.92;
      moonMesh.visible = true;
      dirLight.position.set(-28, 32, -24);
      scene.background = new THREE.Color(0x060a16); /*LUZ1*/
      scene.fog.color.setHex(0x060a16); /*LUZ1*/
      scene.fog.density = 0.0058; /*LUZ1*/
      hemiLight.color.setHex(0x60a5fa);
      hemiLight.groundColor.setHex(0x0b1324);
      hemiLight.intensity = 0.70; /*BUG7_NOITE*/
      dirLight.color.setHex(0x93c5fd);
      dirLight.intensity = 0.95; /*BUG7_NOITE*/
      plateauMat?.color.setHex(0x14532d);
      lawnMatA?.color.setHex(0x166534);
      lawnMatB?.color.setHex(0x15803d);
      treeLeafMat?.color.setHex(0x16a34a);
      treeLeafAccentMat?.color.setHex(0x22c55e);
      renderer.toneMappingExposure = 1.25; /*BUG7_NOITE*/
    } else if (mode === "rain") {
      if (physSky) physSky.visible = false;
      paintSky("#1e293b", "#475569", "#7c8ea3");
      skyDome.visible = true;
      dirLight.position.set(16, 30, 14);
      scene.background = new THREE.Color(0x64748b);
      scene.fog.color.setHex(0x7c8ea3);
      scene.fog.density = 0.011;
      hemiLight.color.setHex(0xcbd5e1);
      hemiLight.groundColor.setHex(0x1e4620);
      hemiLight.intensity = 0.80;
      dirLight.color.setHex(0xe2e8f0);
      dirLight.intensity = 0.82;
      uniforms.uColor.value.setHex(0xbae6fd);
      uniforms.uSpeed.value = 13.5;
      uniforms.uSway.value = 0.14;
      uniforms.uSize.value = 6.2;
      uniforms.uOpacity.value = 0.85;
      uniforms.uIsRain.value = 1.0;
      precipPoints.visible = true;
      renderer.toneMappingExposure = 0.98;
    } else if (mode === "spring") {
      if (usePhysSky) {
        physSky.visible = true;
        skyDome.visible = false;
        setSunAngles(32, 125, 3.2, 2.0, 0.005);
      } else {
        if (physSky) physSky.visible = false;
        paintSky("#38BDF8", "#93C5FD", "#FCE7F3");
        skyDome.visible = true;
      }
      scene.background = new THREE.Color(0xbce0fd);
      scene.fog.color.setHex(0xdbeafe);
      scene.fog.density = 0.0042;
      hemiLight.color.setHex(0xe0f2fe);
      hemiLight.groundColor.setHex(0x4ade80);
      hemiLight.intensity = 1.05;
      dirLight.color.setHex(0xfffbeb);
      dirLight.intensity = 1.65;
      plateauMat?.color.setHex(0x3fb950);
      lawnMatA?.color.setHex(0x5bd16a);
      lawnMatB?.color.setHex(0x4ade80);
      treeLeafMat?.color.setHex(0xf472b6);
      treeLeafAccentMat?.color.setHex(0x2fbf5a);
      renderer.toneMappingExposure = 1.05;
    } else if (mode === "autumn") {
      // Dramatic Golden-Hour Sunset angle
      if (usePhysSky) {
        physSky.visible = true;
        skyDome.visible = false;
        setSunAngles(7.5, 225, 8.5, 3.2, 0.008);
      } else {
        if (physSky) physSky.visible = false;
        paintSky("#EA580C", "#FB923C", "#FDE68A");
        skyDome.visible = true;
      }
      scene.background = new THREE.Color(0xfdba74);
      scene.fog.color.setHex(0xfed7aa);
      scene.fog.density = 0.0052;
      hemiLight.color.setHex(0xffedd5);
      hemiLight.groundColor.setHex(0x9a3412);
      hemiLight.intensity = 0.95;
      dirLight.color.setHex(0xfdba74);
      dirLight.intensity = 1.65;
      plateauMat?.color.setHex(0x65a30d);
      lawnMatA?.color.setHex(0xca8a04);
      lawnMatB?.color.setHex(0x84cc16);
      treeLeafMat?.color.setHex(0xf97316);
      treeLeafAccentMat?.color.setHex(0xeab308);
      uniforms.uColor.value.setHex(0xfb923c);
      uniforms.uSpeed.value = 2.0;
      uniforms.uSway.value = 1.1;
      uniforms.uSize.value = 8.0;
      uniforms.uOpacity.value = 0.78;
      uniforms.uIsRain.value = 0.0;
      precipPoints.visible = true;
      renderer.toneMappingExposure = 1.02;
    } else if (mode === "winter") {
      if (usePhysSky) {
        physSky.visible = true;
        skyDome.visible = false;
        setSunAngles(22, 160, 2.4, 1.2, 0.003);
      } else {
        if (physSky) physSky.visible = false;
        paintSky("#64748B", "#CBD5E1", "#F1F5F9");
        skyDome.visible = true;
      }
      scene.background = new THREE.Color(0xcbd5e1);
      scene.fog.color.setHex(0xe2e8f0);
      scene.fog.density = 0.0068;
      hemiLight.color.setHex(0xf8fafc);
      hemiLight.groundColor.setHex(0xcbd5e1);
      hemiLight.intensity = 1.0;
      dirLight.color.setHex(0xe0f2fe);
      dirLight.intensity = 1.30;
      plateauMat?.color.setHex(0xe2e8f0);
      lawnMatA?.color.setHex(0xf1f5f9);
      lawnMatB?.color.setHex(0xcbd5e1);
      treeLeafMat?.color.setHex(0x94a3b8);
      treeLeafAccentMat?.color.setHex(0xe2e8f0);
      uniforms.uColor.value.setHex(0xffffff);
      uniforms.uSpeed.value = 2.4;
      uniforms.uSway.value = 0.75;
      uniforms.uSize.value = 8.5;
      uniforms.uOpacity.value = 0.88;
      uniforms.uIsRain.value = 0.0;
      precipPoints.visible = true;
      renderer.toneMappingExposure = 1.00;
    }
    if (typeof onNightFactorChange === "function") {
      const nf = mode === "night" ? 1.0 : (mode === "rain" ? 0.45 : (mode === "autumn" ? 0.35 : 0.0));
      onNightFactorChange(nf);
    }
    if (typeof onAtmosphereChange === "function") {
      const activeSky = (physSky && physSky.visible) ? physSky : skyDome;
      const rainFactor = mode === "rain" ? 1.0 : 0.0;
      onAtmosphereChange({ mode, rainFactor, skyMesh: activeSky });
    }
  }

  // Initialize crisp midday sun angles immediately
  setSunAngles(38, 138, 4.2, 1.6, 0.004);

  function toggleAutoAtmosphere() {
    autoAtmosphere = !autoAtmosphere;
    const ab = document.getElementById("wx-auto");
    if (ab) ab.style.opacity = autoAtmosphere ? "1.0" : "0.5";
  }

  function cycleSeason() {
    seasonIdx = (seasonIdx + 1) % seasons.length;
    const s = seasons[seasonIdx];
    const icons = { spring: "🌸", summer: "☀️", autumn: "🍂", winter: "❄️" };
    const btn = document.getElementById("wx-season");
    if (btn) btn.textContent = icons[s];
    setCityAtmosphere(s, true);
  }

  const cycleTimer = setInterval(() => {
    if (!autoAtmosphere || (typeof document !== "undefined" && document.hidden)) return;
    autoIdx = (autoIdx + 1) % autoModes.length;
    setCityAtmosphere(autoModes[autoIdx], false);
  }, 24000);

  return {
    setCityAtmosphere,
    toggleAutoAtmosphere,
    cycleSeason,
    updateWeather(elapsedSeconds) {
      if (precipPoints.visible) {
        uniforms.uTime.value = elapsedSeconds;
      }
      if (starField.visible) {
        starUniforms.uTime.value = elapsedSeconds;
      }
    },
    setStageHeight(h) {
      uniforms.uScale.value = Math.max(480, h) * 0.55;
    },
    setLowGraphics(low) {
      isLowGraphics = Boolean(low);
      precipGeo.setDrawRange(0, isLowGraphics ? 180 : PRECIP_MAX_COUNT);
      starGeo.setDrawRange(0, isLowGraphics ? 160 : STAR_COUNT);
      setCityAtmosphere(currentMode, false);
    },
    dispose() {
      clearInterval(cycleTimer);
      precipGeo.dispose();
      precipMat.dispose();
      starGeo.dispose();
      starMat.dispose();
      moonMesh.geometry.dispose();
      moonMesh.material.dispose();
      skyDome.geometry.dispose();
      skyDome.material.dispose();
      skyTex.dispose();
      if (physSky) {
        physSky.geometry.dispose();
        physSky.material.dispose();
      }
    },
  };
}
