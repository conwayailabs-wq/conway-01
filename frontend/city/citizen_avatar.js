// conwayPele: veste o corpo atual (citizen_body.js?v=20261216222332) sem mexer na animacao
import * as THREE from "three";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import { buildCitizenBotAvatar as buildBody } from "/city/js/citizen_body.js?v=20261218163600";

const PI = Math.PI;

function glass(color, opacity, glow = 0.18) {
  const m = new THREE.MeshStandardMaterial({
    color, emissive: color, emissiveIntensity: glow, roughness: 0.48, metalness: 0.12,
    transparent: opacity < 1, opacity,
  });
  m.onBeforeCompile = (s) => {
    s.fragmentShader = s.fragmentShader.replace(
      "#include <emissivemap_fragment>",
      `#include <emissivemap_fragment>
      float rim = pow(1.0 - abs(dot(normal, normalize(vViewPosition))), 2.0);
      totalEmissiveRadiance += vec3(0.35, 0.85, 1.0) * rim * 0.45;`
    );
  };
  return m;
}
const light = (c) => new THREE.MeshBasicMaterial({ color: c, toneMapped: false });

function look(shell, joint, visor, eye, opacity) {
  return {
    body: glass(0x3d5066, opacity, 0.06), shell: glass(shell, opacity),
    joint: glass(joint, Math.min(1, opacity + 0.15), 0.3), visor: glass(visor, 0.95, 0.35), eye: light(eye),
  };
}
const LOOKS = {
  hologram: look(0xa9c4d1, 0x6a4fc4, 0x0d2c3a, 0x4fe8ff, 0.95),
  ghost: look(0xc4b5fd, 0x7c3aed, 0x24104a, 0xf0e4ff, 0.45),
  solid: look(0x9fd8ee, 0x6d3fe0, 0x0b2038, 0x8ff0ff, 1),
};
const lookOf = (f) => (f === "hologram" || f === "ghost" ? f : "solid");

const ball = new THREE.SphereGeometry(1, 14, 10) /*CEL8*/; function placa(taper) { const g = new THREE.SphereGeometry(1, 16, 12), p = g.attributes.position, f = (v) => Math.sign(v) * Math.pow(Math.abs(v), 0.55); for (let i = 0; i < p.count; i++) { const y = f(p.getY(i)), k = 1 + taper * y; p.setXYZ(i, f(p.getX(i)) * k, y, f(p.getZ(i)) * k); } g.computeVertexNormals(); return g; } const armor = placa(0.22);
const capsule = placa(0.18).scale(1, 2, 1); // altura total 4, raio 1
const ring = new THREE.TorusGeometry(1, 0.16, 8, 20);
const visorGeo = new THREE.SphereGeometry(1.015, 18, 12, PI / 2 - 1.05, 2.1, PI / 2 - 0.3, 0.85);

const NAMES = {
  head: ["head", "defhead"],
  pelvis: ["pelvis", "hips", "defhips"],
  chest: ["spine03", "spine2", "defspine003", "chest"],
};
for (const [k, list] of Object.entries({
  arm: ["upperarm", "defupperarm"], fore: ["lowerarm", "defforearm"], hand: ["hand", "defhand"],
  thigh: ["thigh", "defthigh"], calf: ["calf", "shin", "defshin"], foot: ["foot", "deffoot"],
})) for (const s of ["l", "r"]) NAMES[k + s] = list.map((n) => n + s);

function dress(mesh) {
  const { bones, boneInverses } = mesh.skeleton;
  const clean = bones.map((b) => b.name.toLowerCase().replace(/mixamorig|[^a-z0-9]/g, ""));
  const J = {};
  for (const [key, list] of Object.entries(NAMES)) {
    const i = clean.findIndex((n) => list.includes(n));
    if (i < 0) return console.warn("conwayPele: osso nao encontrado:", key, clean.join(" ")), null;
    const p = new THREE.Vector3().setFromMatrixPosition(boneInverses[i].clone().invert());
    J[key] = { bone: bones[i], inv: boneInverses[i], p };
  }
  // eixos do corpo na pose de base (independe da animacao)
  const up = J.head.p.clone().sub(J.pelvis.p).normalize();
  const left = J.arml.p.clone().sub(J.armr.p).projectOnPlane(up).normalize();
  const front = left.clone().cross(up).normalize();
  const H = J.head.p.clone().sub(J.footl.p).dot(up) / 0.82;
  const at = (p, x = 0, y = 0, z = 0) =>
    p.clone().addScaledVector(left, x * H).addScaledVector(up, y * H).addScaledVector(front, z * H);
  const parts = [];

  function add(joint, role, geo, pos, size, dir = up, turn) {
    const y = dir.clone().normalize();
    const z = front.clone().projectOnPlane(y).normalize();
    const x = y.clone().cross(z);
    const q = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(x, y, z));
    if (turn) q.multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(...turn)));
    if (role === "shell" && geo === ball && size[0] < 0.1) geo = armor; const m = new THREE.Mesh(geo, LOOKS.solid[role]);
    m.userData.role = role;
    m.matrixAutoUpdate = false;
    m.matrix.compose(pos, q, new THREE.Vector3(...size).multiplyScalar(H)).premultiply(joint.inv);
    m.frustumCulled = false;
    joint.bone.add(m);
    parts.push(m);
    return m;
  }
  // peca ao longo de um membro, entre duas juntas (de t0 a t1)
  function limb(a, b, t0, t1, r) {
    const d = J[b].p.clone().sub(J[a].p);
    const mid = J[a].p.clone().addScaledVector(d, (t0 + t1) / 2);
    add(J[a], "shell", capsule, mid, [r, (d.length() * (t1 - t0)) / H / 4, r], d.negate()); const len = (d.length() * (t1 - t0)) / H; add(J[a], "joint", armor, at(mid, 0, 0, r * 0.92), [r * 0.45, len * 0.24, r * 0.22], d); add(J[a], "eye", armor, at(mid, 0, 0, r * 1.14), [r * 0.09, len * 0.15, r * 0.06], d);
  }

  // cabeca: capacete, viseira, olhos, fones
  const c = at(J.head.p, 0, 0.07, 0.008);
  add(J.head, "shell", ball, c, [0.108, 0.1, 0.1]);
  add(J.head, "visor", visorGeo, c, [0.108, 0.1, 0.1]);
  add(J.head, "joint", ball, at(c, 0, 0.093, 0.008), [0.035, 0.012, 0.045]);
  for (const s of [-1, 1]) {
    add(J.head, "eye", ball, at(c, s * 0.04, -0.008, 0.099), [0.022, 0.016, 0.006]);
    add(J.head, "joint", ball, at(c, s * 0.108, -0.008, 0), [0.022, 0.048, 0.048]);
    add(J.head, "shell", ring, at(c, s * 0.126, -0.008, 0), [0.033, 0.033, 0.033], up, [0, PI / 2, 0]);
    add(J.head, "joint", capsule, at(c, s * 0.108, 0.058, 0), [0.011, 0.012, 0.018]);
  }

  // tronco e quadril
  add(J.chest, "shell", ball, at(J.chest.p, 0, 0.005, 0.02), [0.098, 0.105, 0.078]);
  for (const s of [-1, 1]) add(J.chest, "joint", ball, at(J.chest.p, s * 0.072, -0.035, 0.065), [0.018, 0.038, 0.016]);
  add(J.pelvis, "shell", ball, at(J.pelvis.p, 0, -0.012, 0.01), [0.09, 0.05, 0.072]);
  add(J.pelvis, "shell", ball, at(J.pelvis.p, 0, 0.045, 0.012), [0.075, 0.055, 0.062]);
  add(J.pelvis, "joint", ring, at(J.pelvis.p, 0, 0.022, 0), [0.075, 0.062, 0.06], up, [PI / 2, 0, 0]);

  for (const [s, k] of [[1, "l"], [-1, "r"]]) {
    add(J["arm" + k], "shell", ball, at(J["arm" + k].p, s * 0.022, 0.012, 0), [0.052, 0.046, 0.055]);
    for (const j of ["arm", "fore", "hand", "thigh", "calf", "foot"])
      add(J[j + k], "joint", ball, J[j + k].p, Array(3).fill(j === "thigh" || j === "calf" ? 0.027 : 0.02));
    limb("arm" + k, "fore" + k, 0.25, 0.82, 0.034);
    limb("fore" + k, "hand" + k, 0.16, 0.9, 0.037);
    limb("thigh" + k, "calf" + k, 0.14, 0.86, 0.052);
    limb("calf" + k, "foot" + k, 0.16, 0.92, 0.046);
    add(J["foot" + k], "shell", ball, at(J["foot" + k].p, 0, -0.02, 0.028), [0.042, 0.032, 0.075]);
    add(J["hand" + k], "shell", ball, at(J["hand" + k].p, 0, -0.025, 0.01), [0.032, 0.042, 0.032]);
  }
  // CEL12_MERGE: one mesh per bone+role, same look/body/gait
  const groups = new Map();
  for (const m of parts) {
    const key = m.parent.uuid + "|" + m.userData.role;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(m);
  }
  const mergedParts = [];
  for (const list of groups.values()) {
    if (list.length === 1) { mergedParts.push(list[0]); continue; }
    const geos = list.map((m) => { const g = m.geometry.clone(); g.applyMatrix4(m.matrix); return g; });
    const geo = mergeGeometries(geos, false);
    if (!geo) { mergedParts.push(...list); continue; }
    const bone = list[0].parent;
    const mm = new THREE.Mesh(geo, list[0].material);
    mm.userData.role = list[0].userData.role;
    mm.matrixAutoUpdate = false;
    mm.frustumCulled = false;
    for (const m of list) bone.remove(m);
    bone.add(mm);
    mergedParts.push(mm);
  }
  return mergedParts;
}

export function buildCitizenBotAvatar(opts = {}) {
  const base = buildBody(opts);
  let form = opts.form || "hologram", parts = null, skins = [];

  function paint() {
    if (!parts) return;
    const L = opts.color ? look(opts.color, opts.color, 0x111827, opts.color, 0.95) : LOOKS[lookOf(form)]; /*SIM3 cor robo*/
    for (const m of skins) m.material = L.body;
    for (const m of parts) m.material = L[m.userData.role];
  }
  return {
    ...base,
    group: base.group,
    setForm(next) { form = next; base.setForm(next); paint(); },
    setDetail(far) { if (!parts) return; for (const m of parts) m.visible = !far || m.userData.role === 'shell'; }, // CEL19_DETAIL
    getForm: () => form,
    isReady: () => base.isReady?.() ?? true,
    updateAnimation(...args) {
      base.updateAnimation(...args);
      if (parts) return;
      const found = [];
      base.group.traverse((o) => { if (o.isSkinnedMesh) found.push(o); });
      if (!found.length) return; // o modelo ainda esta carregando
      skins = found;
      parts = dress(found[0]) || []; if (form === "ghost") for (const m of skins) m.visible = false;
      if (parts.length) paint();
    },
  };
}
