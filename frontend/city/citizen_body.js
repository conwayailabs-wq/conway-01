/**
 * frontend/city/citizen_avatar.js
 * Single-GLB Citizen / Visitor Hologram / x402 Ghost Avatar Engine.
 *
 * Loads /static/city/assets/glb/conway_citizen_bot.glb ONCE and clones via SkeletonUtils:
 *  - "solid"    : Verified x402 Citizen with Digital Passport + Chest Star-Laurel Emblem.
 *  - "hologram" : Real online visitor session (animated cyan scanline + Fresnel hologram shader).
 *  - "ghost"    : Unverified x402 wallet agent without Passport (translucent spectral cyan-violet).
 */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js"; /*GLB5*/
import * as SkeletonUtils from "three/addons/utils/SkeletonUtils.js";

const CITIZEN_GLB_URL = "/static/city/assets/glb/UAL1_Standard.glb?v=2";
let _sharedGltfPromise = null;

function loadSharedCitizenGLTF() {
  if (!_sharedGltfPromise) {
    _sharedGltfPromise = new Promise((resolve) => {
      new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).load(
        CITIZEN_GLB_URL,
        (gltf) => resolve(gltf),
        undefined,
        () => resolve(null)
      );
    });
  }
  return _sharedGltfPromise;
}

function makeHologramMaterial(uniformsRef, form) {
  const isGhost = form === "ghost";
  const mat = new THREE.MeshBasicMaterial({
    color: isGhost ? 0xdbeafe : 0x38bdf8,
    
    transparent: true,
    opacity: isGhost ? 0.34 : 0.48,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uHoloTime = uniformsRef.uHoloTime;
    shader.uniforms.uIsGhost = { value: isGhost ? 1.0 : 0.0 };
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        "#include <common>\nvarying vec3 vHoloWorldPos;\nvarying vec3 vHoloWorldNormal;"
      )
      .replace(
        "#include <worldpos_vertex>",
        "#include <worldpos_vertex>\nvec4 holoWp = modelMatrix * vec4(transformed, 1.0);\nvHoloWorldPos = holoWp.xyz;\nvHoloWorldNormal = normalize(mat3(modelMatrix) * objectNormal);"
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        "#include <common>\nuniform float uHoloTime;\nuniform float uIsGhost;\nvarying vec3 vHoloWorldPos;\nvarying vec3 vHoloWorldNormal;"
      )
      .replace(
        "#include <dithering_fragment>",
        `
        vec3 holoView = normalize(cameraPosition - vHoloWorldPos);
        float fresnel = pow(1.0 - abs(dot(normalize(vHoloWorldNormal), holoView)), 2.1);
        float scan = 0.65 + 0.35 * sin(vHoloWorldPos.y * 44.0 - uHoloTime * 5.0);
        float shimmer = 0.90 + 0.10 * sin(uHoloTime * 3.1 + vHoloWorldPos.y * 8.0);
        if (uIsGhost < 0.5) {
          gl_FragColor.rgb += vec3(0.10, 0.72, 0.98) * (fresnel * 0.75 + 0.14) * scan;
          gl_FragColor.a = clamp((0.32 + fresnel * 0.52) * scan * shimmer, 0.20, 0.86);
        } else {
          gl_FragColor.rgb += vec3(0.45, 0.55, 1.0) * (fresnel * 0.65 + 0.12);
          gl_FragColor.a = clamp((0.20 + fresnel * 0.45) * shimmer, 0.14, 0.72);
        }
        #include <dithering_fragment>
        `
      );
  };
  return mat;
}

export function buildCitizenBotAvatar({ form = "hologram", scale = 1.62 } = {}) {
  const root = new THREE.Group();
  root.name = "CitizenBotAvatar";

  let currentForm = form;
  const uniformsRef = { uHoloTime: { value: 0 } };
  const holoMat = makeHologramMaterial(uniformsRef, "hologram");
  const ghostMat = makeHologramMaterial(uniformsRef, "ghost");

  const ringMat = new THREE.MeshBasicMaterial({
    color: form === "solid" ? 0x14f195 : form === "ghost" ? 0xa855f7 : 0x38bdf8,
    side: THREE.DoubleSide,
    transparent: true,
    opacity: form === "solid" ? 0.55 : 0.72,
  });
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.32, 0.40, 32), ringMat);
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = 0.02;
  root.add(ring);

  const shadowBlob = new THREE.Mesh(
    new THREE.CircleGeometry(0.36, 20),
    new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: form === "solid" ? 0.48 : 0.22, depthWrite: false })
  );
  shadowBlob.rotation.x = -Math.PI / 2;
  shadowBlob.position.y = 0.014;
  root.add(shadowBlob);

  const solidMaterials = new Map();
  const emblemMeshes = [];
  const allMeshes = [];
  const bones = {};
  const bindPos = {}; const bindRot = {};
  let modelRoot = null; let mixer = null; const acoes = {};
  let glbReady = false;

  function applyFormMaterials(targetForm) {
    currentForm = targetForm;
    ringMat.color.setHex(targetForm === "solid" ? 0x14f195 : targetForm === "ghost" ? 0xa855f7 : 0x38bdf8);
    ringMat.opacity = targetForm === "solid" ? 0.55 : 0.72;
    shadowBlob.material.opacity = targetForm === "solid" ? 0.48 : 0.22;

    for (const m of allMeshes) {
      const isEmblem = emblemMeshes.includes(m);
      if (isEmblem) {
        // Chest Star-Laurel emblem belongs strictly to Passport-verified solid citizens!
        m.visible = targetForm === "solid";
      }
      if (targetForm === "solid") {
        m.material = solidMaterials.get(m) || m.material;
        m.castShadow = true;
        m.receiveShadow = true;
      } else if (targetForm === "ghost") {
        m.material = (solidMaterials.get(m) || m.material).clone(); m.material.transparent = true; m.material.opacity = 0.42; if (m.material.emissive) { m.material.emissive.setHex(0x7c3aed); m.material.emissiveIntensity = 0.45; }
        m.castShadow = false;
        m.receiveShadow = false;
      } else {
        m.material = (solidMaterials.get(m) || m.material).clone(); m.material.transparent = true; m.material.opacity = 0.62; if (m.material.emissive) { m.material.emissive.setHex(0x0ea5e9); m.material.emissiveIntensity = 0.55; }
        m.castShadow = false;
        m.receiveShadow = false;
      }
    }
  }

  loadSharedCitizenGLTF().then((gltf) => {
    if (!gltf || !gltf.scene) return;
    const cloned = SkeletonUtils.clone(gltf.scene);
    const box = new THREE.Box3().setFromObject(cloned);
    const rawH = Math.max(0.1, box.max.y - box.min.y);
    const normScale = scale / rawH;
    cloned.scale.setScalar(normScale);
    cloned.position.set(0, -box.min.y * normScale + 0.01, 0);

    cloned.traverse((obj) => {
      if (obj.isMesh || obj.isSkinnedMesh) {
        obj.frustumCulled = false;
        const origMat = Array.isArray(obj.material) ? obj.material[0].clone() : obj.material.clone();
        origMat.roughness = 0.34;
        origMat.metalness = 0.42;
        solidMaterials.set(obj, origMat);
        allMeshes.push(obj);
        if ((obj.name || "").toLowerCase().includes("emblem")) {
          emblemMeshes.push(obj);
        }
      }
      if (obj.isBone) {
        bones[obj.name] = obj;
        bindPos[obj.name] = obj.position.clone(); bindRot[obj.name] = obj.rotation.clone();
      }
    });

    modelRoot = cloned;
    // manequim UAL
    mixer = new THREE.AnimationMixer(cloned);
    for (const [chave, nome] of [["parado","Idle_Loop"],["andar","Walk_Loop"],["trote","Jog_Fwd_Loop"],["correr","Sprint_Loop"]]) {
      const clip = THREE.AnimationClip.findByName(gltf.animations, nome);
      if (!clip) continue;
      const c = clip.clone();
      c.tracks = c.tracks.filter((t) => t.name !== "root.position");
      const a = mixer.clipAction(c);
      a.play();
      a.setEffectiveWeight(chave === "parado" ? 1 : 0);
      if (chave !== "parado") a.timeScale = 0;
      acoes[chave] = a;
    }
    root.add(cloned);
    applyFormMaterials(currentForm);
    glbReady = true;
  });

  let speed = 0;
  let passo = 0;
  function updateAnimation(v, dt) {
    ring.rotation.z += dt * (currentForm === "solid" ? 0.3 : 1.1);
    if (!glbReady || !mixer) return;
    speed += (v - speed) * (1 - Math.exp(-8 * dt));
    const entre = (a, b) => Math.min(1, Math.max(0, (speed - a) / (b - a)));
    const move = entre(0.05, 0.9), trote = entre(1.8, 3.2), corrida = entre(4.2, 6.0);
    const pesos = { parado: 1 - move, andar: move * (1 - trote), trote: move * trote * (1 - corrida), correr: move * trote * corrida };
    const metros = 1.35 + 1.1 * trote + 1.0 * corrida;
    if (move > 0) passo = (passo + (dt * speed) / metros) % 1;
    for (const [chave, a] of Object.entries(acoes)) {
      a.setEffectiveWeight(pesos[chave]);
      if (chave !== "parado") a.time = passo * a.getClip().duration;
    }
    mixer.update(dt);
  }

  return {
    group: root,
    updateAnimation,
    setForm: applyFormMaterials,
    getForm: () => currentForm,
    isReady: () => glbReady,
  };
}

