/**
 * frontend/city/renderer.js
 * Phase 2 — Three.js PBR renderer with procedural PMREM RoomEnvironment reflections,
 * selective UnrealBloomPass post-processing (auto-bypassed on mobile/low graphics),
 * ResizeObserver cached viewport dimensions, orbit camera rig, and throttled
 * transform-based 3D label projection.
 */
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

export function detectQualityProfile() {
  const coarsePointer = typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
  const touchDevice = (navigator.maxTouchPoints || 0) > 0 || coarsePointer;
  const smallViewport = window.innerWidth < 768;
  const lowCores = typeof navigator.hardwareConcurrency === "number" && navigator.hardwareConcurrency <= 4;
  // Telegram WebApp always runs in a constrained iframe — treat as low-graphics regardless of cores
  const isTelegram = Boolean(
    typeof window !== "undefined" &&
    window.Telegram &&
    window.Telegram.WebApp &&
    window.Telegram.WebApp.platform &&
    window.Telegram.WebApp.platform !== "unknown"
  );
  const isMobile = touchDevice || smallViewport || isTelegram;
  let savedLow = null;
  try {
    const rawPref = typeof localStorage !== "undefined" ? localStorage.getItem("conway_low_graphics") : null;
    if (rawPref === "true") savedLow = true;
    else if (rawPref === "false") savedLow = false;
  } catch (_e) {}
  return {
    isMobile,
    isTelegram,
    lowGraphics: savedLow !== null ? savedLow : Boolean(smallViewport || isTelegram || (isMobile && lowCores)),
  };
}

export function createCityRenderer({ canvas, stage }) {
  const qualityProfile = detectQualityProfile();
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: !qualityProfile.lowGraphics,
    alpha: false,
    powerPreference: "high-performance",
  });

  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.06;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setClearColor(0x9bd6ff, 1);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x9bd6ff);
  scene.fog = new THREE.FogExp2(0xbfe6ff, 0.0042);

  // Static single-shot PBR environment (computed once at startup for HD, zero periodic main-thread stalls)
  let envRT = null;
  if (!qualityProfile.lowGraphics) {
    let pmremGen = null;
    try {
      pmremGen = new THREE.PMREMGenerator(renderer);
      pmremGen.compileEquirectangularShader();
      envRT = pmremGen.fromScene(new RoomEnvironment(), 0.04);
      scene.environment = envRT.texture;
      if ("environmentIntensity" in scene) {
        scene.environmentIntensity = 0.45;
      }
    } catch (err) {
      console.warn("[city-renderer] PMREM RoomEnvironment skipped:", err.message || err);
    } finally {
      if (pmremGen) pmremGen.dispose();
    }
  }

  function refreshSkyEnvironment(_skyMesh) {
    // Intentional no-op: dynamic per-weather PMREM baking stalled low-end GPUs.
  }

  function clampViewportSize(w, h) {
    const maxW = Math.max(640, (typeof window !== "undefined" && window.innerWidth) || 1920);
    const maxH = Math.max(480, (typeof window !== "undefined" && window.innerHeight) || 1080);
    return {
      width: Math.max(320, Math.min(Math.round(w || 640), maxW)),
      height: Math.max(320, Math.min(Math.round(h || 520), maxH)),
    };
  }

  const initSize = clampViewportSize(stage.clientWidth, stage.clientHeight);
  let stageWidth = initSize.width;
  let stageHeight = initSize.height;

  const camera = new THREE.PerspectiveCamera(44, stageWidth / stageHeight, 0.1, 220);
  const camTarget = new THREE.Vector3(0, 0, 0);
  const camCurrent = new THREE.Vector3(0, 0, 0);
  const state = {
    angle: Math.PI * 0.25,
    pitch: 0.62,
    radius: 38,
    labelsDirty: true,
    useBloom: false, // Direct single-pass WebGL render by default for crisp visuals & high FPS
    mode: "orbit", // "orbit" | "walk" | "tour"
    walkPos: new THREE.Vector3(0, 1.65, 11.2),
    walkYaw: Math.PI, // facing north toward Central Notary & skyline
    walkPitch: 0.06,
    tourAngle: Math.PI * 0.25,
  };
  let onModeChangeCb = null;
  function notifyModeChange() {
    if (onModeChangeCb) onModeChangeCb(state.mode);
  }

  // Optional Bloom Post-Processing (lazily initialized only if explicitly enabled; never stalls default boot)
  let composer = null;
  let bloomPass = null;
  function ensureBloomComposer() {
    if (composer) return true;
    try {
      composer = new EffectComposer(renderer);
      composer.addPass(new RenderPass(scene, camera));
      bloomPass = new UnrealBloomPass(
        new THREE.Vector2(stageWidth, stageHeight),
        0.10,
        0.38,
        0.96
      );
      composer.addPass(bloomPass);
      composer.addPass(new OutputPass());
      composer.setSize(stageWidth, stageHeight);
      composer.setPixelRatio(renderer.getPixelRatio());
      return true;
    } catch (err) {
      console.warn("[city-renderer] Post-processing disabled (fallback to direct render):", err.message || err);
      composer = null;
      bloomPass = null;
      return false;
    }
  }

  function applyRendererQuality(low) {
    qualityProfile.lowGraphics = Boolean(low);
    const maxDpr = (qualityProfile.isMobile || qualityProfile.lowGraphics) ? 1.0 : 1.5;
    const dpr = Math.min(window.devicePixelRatio || 1, maxDpr);
    renderer.setPixelRatio(dpr);
    if (composer) composer.setPixelRatio(dpr);
    renderer.shadowMap.enabled = !qualityProfile.lowGraphics;
    if (renderer.shadowMap.enabled) {
      renderer.shadowMap.type = THREE.PCFShadowMap;
      renderer.shadowMap.needsUpdate = true;
    }
    scene.environment = qualityProfile.lowGraphics ? null : (envRT ? envRT.texture : null);
    if (qualityProfile.lowGraphics) {
      state.useBloom = false;
    }
  }

  applyRendererQuality(qualityProfile.lowGraphics);

  let onResizeCallback = null;
  function updateViewportSize(w, h) {
    const clamped = clampViewportSize(w, h);
    stageWidth = clamped.width;
    stageHeight = clamped.height;
    renderer.setSize(stageWidth, stageHeight, false);
    if (composer) composer.setSize(stageWidth, stageHeight);
    if (bloomPass) bloomPass.resolution.set(stageWidth, stageHeight);
    camera.aspect = stageWidth / stageHeight;
    camera.updateProjectionMatrix();
    state.labelsDirty = true;
    if (onResizeCallback) onResizeCallback(stageWidth, stageHeight);
  }

  let resizeObserver = null;
  if (typeof ResizeObserver === "function") {
    resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect) {
          updateViewportSize(entry.contentRect.width, entry.contentRect.height);
        }
      }
    });
    resizeObserver.observe(stage);
  } else {
    window.addEventListener("resize", () => updateViewportSize(stage.clientWidth, stage.clientHeight));
  }
  updateViewportSize(stageWidth, stageHeight);

  // WebGL context loss & restoration recovery
  let contextLost = false;
  function setRecoveryOverlay(visible) {
    const ov = typeof document !== "undefined" ? document.getElementById("webglStatusOverlay") : null;
    if (!ov) return;
    ov.classList.toggle("hidden", !visible);
    ov.style.display = visible ? "flex" : "none";
  }
  canvas.addEventListener("webglcontextlost", (e) => {
    e.preventDefault();
    contextLost = true;
    state.useBloom = false;
    setRecoveryOverlay(true);
    console.warn("[city-renderer] WebGL context lost — awaiting restore");
  });
  canvas.addEventListener("webglcontextrestored", () => {
    contextLost = false;
    setRecoveryOverlay(false);
    applyRendererQuality(qualityProfile.lowGraphics);
    updateViewportSize(stage.clientWidth, stage.clientHeight);
    console.info("[city-renderer] WebGL context restored");
  });

  // Lighting
  const hemiLight = new THREE.HemisphereLight(0x87cefa, 0x2e9e4f, 1.1);
  scene.add(hemiLight);
  const dirLight = new THREE.DirectionalLight(0xfff6d6, 1.75);
  dirLight.position.set(22, 34, 18);
  dirLight.castShadow = true;
  const shadowRes = 1024;
  dirLight.shadow.mapSize.set(shadowRes, shadowRes);
  dirLight.shadow.camera.left = -36;
  dirLight.shadow.camera.right = 36;
  dirLight.shadow.camera.top = 36;
  dirLight.shadow.camera.bottom = -36;
  dirLight.shadow.bias = -0.0004;
  dirLight.shadow.normalBias = 0.03;
  scene.add(dirLight);

  const rimLight = new THREE.DirectionalLight(0xbfe6ff, 0.45);
  rimLight.position.set(-24, 18, -20);
  scene.add(rimLight);
  const coreGlow = new THREE.PointLight(0x14f195, 1.2, 26);
  coreGlow.position.set(0, 8, 0);
  scene.add(coreGlow);

  // Throttled GPU-transform label projection (zero per-frame DOM reflow)
  const _projVec = new THREE.Vector3();
  function projectLabelSpec(spec) {
    _projVec.copy(spec.pos).project(camera);
    const inFront = _projVec.z <= 1.0 && _projVec.z >= -1.0;
    const x = (_projVec.x * 0.5 + 0.5) * stageWidth;
    const y = (-_projVec.y * 0.5 + 0.5) * stageHeight;
    const inBounds = inFront && x > -80 && x < stageWidth + 80 && y > -40 && y < stageHeight + 40;

    if (!inBounds) {
      if (spec._vis !== false) {
        spec.el.style.display = "none";
        spec._vis = false;
      }
      return;
    }
    if (spec._vis !== true) {
      spec.el.style.display = "block";
      spec._vis = true;
    }
    const rx = Math.round(x * 2) / 2;
    const ry = Math.round(y * 2) / 2;
    if (Math.abs(rx - spec._lx) >= 0.5 || Math.abs(ry - spec._ly) >= 0.5) {
      spec._lx = rx;
      spec._ly = ry;
      spec.el.style.transform = `translate3d(${rx}px, ${ry}px, 0) translate(-50%, -100%)`;
    }
  }

  let lastCamHash = "";
  let frameCounter = 0;
  let flyAnimation = null;
  let lastFrameTs = performance.now();
  let smoothedFrameMs = 16.67;
  let onAutoDowngradeCb = null;
  let slowFrameStreakMs = 0;
  let autoDowngraded = false;
  const bootTs = performance.now();

  function resetFrameClock() {
    lastFrameTs = performance.now();
  }

  function flyTo(tx, tz, targetRadius = 24, targetPitch = 0.58) {
    if (state.mode !== "orbit") {
      state.mode = "orbit";
      notifyModeChange();
    }
    flyAnimation = {
      startX: camTarget.x,
      startZ: camTarget.z,
      targetX: tx,
      targetZ: tz,
      startRadius: state.radius,
      targetRadius: Math.max(16, Math.min(64, targetRadius)),
      startPitch: state.pitch,
      targetPitch: Math.max(0.32, Math.min(1.15, targetPitch)),
      startTime: performance.now(),
      duration: 1100,
    };
    state.labelsDirty = true;
  }

  function moveCameraByKeys(keys, dtSec) {
    const fwd = (keys.KeyW || keys.ArrowUp ? 1 : 0) - (keys.KeyS || keys.ArrowDown ? 1 : 0);
    const strafe = (keys.KeyD || keys.ArrowRight ? 1 : 0) - (keys.KeyA || keys.ArrowLeft ? 1 : 0);
    if (fwd === 0 && strafe === 0) return;

    if (state.mode === "tour") {
      state.mode = "orbit";
      notifyModeChange();
    }

    const sprint = keys.ShiftLeft || keys.ShiftRight ? 2.0 : 1.0;
    if (state.mode === "walk") {
      const speed = 7.5 * sprint * dtSec;
      const sinY = Math.sin(state.walkYaw);
      const cosY = Math.cos(state.walkYaw);
      // Forward vector along (-sinY, -cosY), right vector along (cosY, -sinY)
      const dx = (-sinY * fwd + cosY * strafe) * speed;
      const dz = (-cosY * fwd - sinY * strafe) * speed;
      state.walkPos.x += dx;
      state.walkPos.z += dz;
      const dist = Math.hypot(state.walkPos.x, state.walkPos.z);
      if (dist > 27.5) {
        state.walkPos.x = (state.walkPos.x / dist) * 27.5;
        state.walkPos.z = (state.walkPos.z / dist) * 27.5;
      }
      camTarget.set(state.walkPos.x, 0, state.walkPos.z);
      state.labelsDirty = true;
    } else {
      flyAnimation = null;
      const speed = 14.0 * sprint * dtSec;
      const sinA = Math.sin(state.angle);
      const cosA = Math.cos(state.angle);
      // Screen-relative pan in orbit mode
      camTarget.x += (-sinA * fwd + cosA * strafe) * speed;
      camTarget.z += (-cosA * fwd - sinA * strafe) * speed;
      const dist = Math.hypot(camTarget.x, camTarget.z);
      if (dist > 28.0) {
        camTarget.x = (camTarget.x / dist) * 28.0;
        camTarget.z = (camTarget.z / dist) * 28.0;
      }
      state.labelsDirty = true;
    }
  }

  function updateCameraAndLabels(labelGroups, activeKeys, dynamicLabelGroups = []) {
    if (contextLost) return;
    const nowTs = performance.now();
    const dtMs = Math.max(0.5, Math.min(250, nowTs - lastFrameTs));
    lastFrameTs = nowTs;
    smoothedFrameMs = smoothedFrameMs * 0.9 + dtMs * 0.1;
    const dtSec = Math.min(0.1, dtMs / 1000);

    // Automatic FPS watchdog: if HD averages <19 FPS for 3s after 4s warmup, downgrade to Eco automatically
    if (nowTs - bootTs > 4000 && !qualityProfile.lowGraphics && !autoDowngraded && dtMs < 200) {
      if (smoothedFrameMs > 52) {
        slowFrameStreakMs += dtMs;
        if (slowFrameStreakMs >= 3000) {
          autoDowngraded = true;
          applyRendererQuality(true);
          if (onAutoDowngradeCb) onAutoDowngradeCb(true);
          console.info("[city-renderer] Auto-switched to Eco mode (avg frameMs:", smoothedFrameMs.toFixed(1), ")");
        }
      } else {
        slowFrameStreakMs = Math.max(0, slowFrameStreakMs - dtMs);
      }
    }

    if (activeKeys) {
      moveCameraByKeys(activeKeys, dtSec);
    }

    if (state.mode === "walk") {
      camera.position.lerp(state.walkPos, 0.22);
      const lookX = camera.position.x - Math.sin(state.walkYaw) * Math.cos(state.walkPitch) * 10;
      const lookY = camera.position.y + Math.sin(state.walkPitch) * 10;
      const lookZ = camera.position.z - Math.cos(state.walkYaw) * Math.cos(state.walkPitch) * 10;
      camera.lookAt(lookX, lookY, lookZ);
    } else {
      if (state.mode === "tour") {
        state.tourAngle += dtSec * 0.18;
        state.angle = state.tourAngle;
        state.pitch = 0.42 + Math.sin(state.tourAngle * 1.4) * 0.16;
        state.radius = 29 + Math.cos(state.tourAngle * 0.9) * 6.5;
        camTarget.set(Math.sin(state.tourAngle * 0.5) * 4.5, 0, Math.cos(state.tourAngle * 0.5) * 4.5);
        state.labelsDirty = true;
      } else if (flyAnimation) {
        const elapsed = nowTs - flyAnimation.startTime;
        const progress = Math.min(1.0, elapsed / flyAnimation.duration);
        const ease = 1 - Math.pow(1 - progress, 3);
        camTarget.x = flyAnimation.startX + (flyAnimation.targetX - flyAnimation.startX) * ease;
        camTarget.z = flyAnimation.startZ + (flyAnimation.targetZ - flyAnimation.startZ) * ease;
        state.radius = flyAnimation.startRadius + (flyAnimation.targetRadius - flyAnimation.startRadius) * ease;
        state.pitch = flyAnimation.startPitch + (flyAnimation.targetPitch - flyAnimation.startPitch) * ease;
        state.labelsDirty = true;
        if (progress >= 1.0) {
          flyAnimation = null;
        }
      }

      camCurrent.lerp(camTarget, 0.08);
      camera.position.set(
        camCurrent.x + Math.sin(state.angle) * Math.cos(state.pitch) * state.radius,
        Math.sin(state.pitch) * state.radius,
        camCurrent.z + Math.cos(state.angle) * Math.cos(state.pitch) * state.radius
      );
      camera.lookAt(camCurrent.x, 1.5, camCurrent.z);
    }

    if (state.useBloom && composer) {
      try {
        composer.render();
      } catch (err) {
        console.warn("[city-renderer] Composer render failed, switching to direct render:", err.message || err);
        state.useBloom = false;
        renderer.render(scene, camera);
      }
    } else {
      renderer.render(scene, camera);
    }

    frameCounter += 1;
    const stride = qualityProfile.lowGraphics ? 3 : 2;
    const camHash = `${camera.position.x.toFixed(2)},${camera.position.y.toFixed(2)},${camera.position.z.toFixed(2)},${camCurrent.x.toFixed(2)},${camCurrent.z.toFixed(2)}`;
    const cameraMoved = camHash !== lastCamHash;
    const projectStatic = state.labelsDirty || (cameraMoved && frameCounter % stride === 0);
    const dynamicStride = qualityProfile.lowGraphics ? 6 : 3;
    const projectDynamic = state.labelsDirty || cameraMoved || frameCounter % dynamicStride === 0;
    if (projectStatic) {
      lastCamHash = camHash;
      state.labelsDirty = false;
      for (const group of labelGroups) {
        for (const spec of group) {
          projectLabelSpec(spec);
        }
      }
    }
    if (projectDynamic && Array.isArray(dynamicLabelGroups)) {
      for (const group of dynamicLabelGroups) {
        for (const spec of group) {
          if (spec.pos.y > -100 || spec._vis !== false) {
            projectLabelSpec(spec);
          }
        }
      }
    }
  }

  return {
    renderer,
    scene,
    camera,
    camTarget,
    lights: { hemiLight, dirLight, rimLight, coreGlow },
    qualityProfile,
    setLowGraphics(enabled) {
      applyRendererQuality(enabled);
      state.labelsDirty = true;
    },
    setBloomEnabled(enabled) {
      if (enabled && !qualityProfile.lowGraphics && ensureBloomComposer()) {
        state.useBloom = true;
      } else {
        state.useBloom = false;
      }
    },
    onAutoDowngrade: (cb) => { onAutoDowngradeCb = cb; },
    resetFrameClock,
    setNightFactor(nightFactor) {
      if (bloomPass) {
        bloomPass.strength = 0.08 + nightFactor * 0.36;
        bloomPass.threshold = 0.96 - nightFactor * 0.22;
      }
      if ("environmentIntensity" in scene) {
        scene.environmentIntensity = 0.46 - nightFactor * 0.24;
      }
      coreGlow.intensity = 0.85 + nightFactor * 1.45;
    },
    refreshSkyEnvironment,
    getRenderStats() {
      return {
        fps: Math.round(1000 / Math.max(1, smoothedFrameMs)),
        frameTimeMs: Number(smoothedFrameMs.toFixed(2)),
        drawCalls: renderer.info.render.calls,
        triangles: renderer.info.render.triangles,
        geometries: renderer.info.memory.geometries,
        textures: renderer.info.memory.textures,
        bloomActive: state.useBloom,
        lowGraphics: qualityProfile.lowGraphics,
      };
    },
    markLabelsDirty() {
      state.labelsDirty = true;
    },
    getStageSize: () => ({ width: stageWidth, height: stageHeight }),
    onResize: (cb) => { onResizeCallback = cb; },
    camZoom(f) {
      if (state.mode === "walk") {
        // Forward/back nudge in walk mode
        const step = f < 1 ? 1.8 : -1.8;
        state.walkPos.x -= Math.sin(state.walkYaw) * step;
        state.walkPos.z -= Math.cos(state.walkYaw) * step;
        const dist = Math.hypot(state.walkPos.x, state.walkPos.z);
        if (dist > 27.5) {
          state.walkPos.x = (state.walkPos.x / dist) * 27.5;
          state.walkPos.z = (state.walkPos.z / dist) * 27.5;
        }
        camTarget.set(state.walkPos.x, 0, state.walkPos.z);
      } else {
        state.radius = Math.max(12, Math.min(68, state.radius * f));
      }
      state.labelsDirty = true;
    },
    camRotate(da) {
      if (state.mode === "walk") {
        state.walkYaw += da;
      } else {
        if (state.mode === "tour") {
          state.mode = "orbit";
          notifyModeChange();
        }
        state.angle += da;
      }
      state.labelsDirty = true;
    },
    camReset() {
      flyAnimation = null;
      state.mode = "orbit";
      state.angle = Math.PI * 0.25;
      state.pitch = 0.62;
      state.radius = 38;
      camTarget.set(0, 0, 0);
      state.labelsDirty = true;
      notifyModeChange();
    },
    toggleWalkMode() {
      flyAnimation = null;
      if (state.mode === "walk") {
        state.mode = "orbit";
        state.radius = 34;
        state.pitch = 0.56;
      } else {
        state.mode = "walk";
        // Drop smoothly near the Grand Avenue facing the Central Plaza
        const cx = Math.max(-22, Math.min(22, camTarget.x));
        const cz = Math.max(-22, Math.min(22, camTarget.z));
        const nearOrigin = Math.hypot(cx, cz) < 5.5;
        state.walkPos.set(nearOrigin ? 0 : cx, 1.65, nearOrigin ? 10.8 : cz);
        state.walkYaw = Math.atan2(state.walkPos.x, state.walkPos.z);
        state.walkPitch = 0.08;
      }
      state.labelsDirty = true;
      notifyModeChange();
      return state.mode;
    },
    toggleCinematicTour() {
      flyAnimation = null;
      if (state.mode === "tour") {
        state.mode = "orbit";
      } else {
        state.tourAngle = state.angle;
        state.mode = "tour";
      }
      state.labelsDirty = true;
      notifyModeChange();
      return state.mode;
    },
    getCameraMode: () => state.mode,
    onModeChange: (cb) => { onModeChangeCb = cb; },
    flyTo,
    getCameraAngles: () => ({ angle: state.mode === "walk" ? state.walkYaw : state.angle, pitch: state.pitch, radius: state.radius }),
    getCamCurrent: () => camCurrent,
    adjustOrbit(dx, dy) {
      if (state.mode === "walk") {
        state.walkYaw -= dx * 0.0055;
        state.walkPitch = Math.max(-0.42, Math.min(0.68, state.walkPitch - dy * 0.0045));
      } else {
        if (state.mode === "tour") {
          state.mode = "orbit";
          notifyModeChange();
        }
        state.angle -= dx * 0.007;
        state.pitch = Math.max(0.22, Math.min(1.25, state.pitch + dy * 0.005));
      }
      state.labelsDirty = true;
    },
    updateCameraAndLabels,
    dispose() {
      if (resizeObserver) resizeObserver.disconnect();
      if (envRT) envRT.dispose();
      renderer.dispose();
    },
  };
}
