/**
 * frontend/city/conway_character.js
 * Conway-01 Living 3D Character Engine — 18-Bone SkinnedMesh + Human Biomechanics + Facial Expressions.
 *
 * Drives /static/city/assets/glb/conway_c01_rigged.glb (18-bone geodesic-weighted glTF 2.0 SkinnedMesh):
 *  - Bones: Pelvis, Spine, Chest, Neck, Head, BrowR, BrowL, Tail,
 *           ThighR, ShinR, FootR, ThighL, ShinL, FootL, ArmR, ForeArmR, ArmL, ForeArmL.
 *  - True asymmetric human gait: heel-strike dorsiflexion, swing-phase knee flexion, stance cushion,
 *    pelvic lateral weight shift & list, spinal counter-twist, relaxed counter-phase arm/elbow swing.
 *  - Living facial expressions: sculpted 3D BrowR/BrowL emotion states (curious, friendly greeting,
 *    focused inspection), 3D contoured purple/cyan blinking eyelids with human saccadic blinks
 *    (blinks on head turns + periodic single/double blinks), eye catchlights, and player eye-contact!
 */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

export function buildConwayCharacter(_texLoader) {
  const root = new THREE.Group();
  root.name = "Conway01Character";

  // Subtle ground presence locator ring
  const haloMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    side: THREE.DoubleSide,
    transparent: true,
    opacity: 0.42,
  });
  const halo = new THREE.Mesh(new THREE.RingGeometry(0.40, 0.48, 36), haloMat);
  halo.rotation.x = -Math.PI / 2;
  halo.position.y = 0.022;
  root.add(halo);

  // Soft dynamic contact shadow under feet
  const shadowBlob = new THREE.Mesh(
    new THREE.CircleGeometry(0.45, 24),
    new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.56, depthWrite: false })
  );
  shadowBlob.rotation.x = -Math.PI / 2;
  shadowBlob.position.y = 0.016;
  root.add(shadowBlob);

  // Warm/cool night key + rim lights so 3D feathers, eyes, and Solana/Monero/x402 logos pop cleanly
  const charLight = new THREE.PointLight(0xfff1dd, 1.05, 5.5);
  charLight.position.set(0.35, 1.75, 1.4);
  root.add(charLight);
  const rimLight = new THREE.PointLight(0x22d3ee, 0.55, 4.4);
  rimLight.position.set(-0.85, 1.6, -1.1);
  //root.add(rimLight);

  const bones = {};
  const bindPos = {};
  let glbReady = false;

  new GLTFLoader().load(
    "/static/city/assets/glb/conway_c01_rigged.glb?v=20c",
    (gltf) => {
      const model = gltf.scene;
      // Native mesh Y spans [-0.4992, +0.5004] (height = 1.00). Scale to 1.84m human height:
      const scale = 1.84;
      model.scale.setScalar(scale);
      model.position.set(0, 0.4992 * scale + 0.01, 0);

      model.traverse((obj) => {
        if (obj.isMesh || obj.isSkinnedMesh) {
          obj.castShadow = true;
          obj.receiveShadow = true;
          obj.frustumCulled = false;
          if (obj.material) {
            obj.material.roughness = 0.46; obj.material.envMapIntensity = 1.25; if(obj.material.map){obj.material.map.anisotropy=16;obj.material.map.colorSpace=THREE.SRGBColorSpace;}
            obj.material.metalness = 0.12;
          }
        }
        if (obj.isBone) {
          bones[obj.name] = obj;
          bindPos[obj.name] = obj.position.clone();
        }
      });

      root.add(model);
      glbReady = true;
    },
    undefined,
    () => {}
  );

  // Biomechanical & Emotional State Variables
  let walkPhase = 0;
  let breathTime = 0;
  let gaitBlend = 0;
  let runBlend = 0;

  // Natural Blink & Saccadic Gaze Scheduler
  let blinkTimer = 1.8;
  let blinkProgress = -1; // -1 = not blinking, 0..1 = active blink curve
  let queuedSecondBlink = false;
  let smoothedHeadYaw = 0;
  let smoothedHeadPitch = 0;
  let smoothedHeadRoll = 0;
  let lastTargetYaw = 0;

  // Expressive emotion blend (0 = calm/confident, +1 = friendly/curious lift, -1 = focused analysis)
  let browLiftL = 0;
  let browLiftR = 0;
  let browTiltL = 0;
  let browTiltR = 0;

  function damp(cur, target, lambda, dt) {
    return cur + (target - cur) * (1 - Math.exp(-lambda * dt));
  }

  function triggerBlink(allowDouble = true) {
    if (blinkProgress < 0) {
      blinkProgress = 0;
      queuedSecondBlink = allowDouble && Math.random() < 0.24;
    }
  }

  /**
   * Updates Conway-01's 18-bone human locomotion and facial expressions.
   * @param {number} speedMetersPerSec - current smoothed ground speed (m/s)
   * @param {number} dt - frame delta seconds
   * @param {string} stateName - "WALK" | "RUN" | "WORK" | "IDLE" | "REST"
   * @param {object} ctx - optional social/steering context { turnDelta, playerAngle, playerDist }
   */
  function updateAnimation(speedMetersPerSec, dt, stateName = "WALK", ctx = {}) {
    breathTime += dt;
    if (!glbReady || !bones.Pelvis) return;

    const turnDelta = Math.max(-0.8, Math.min(0.8, ctx.turnDelta || 0));
    const playerDist = ctx.playerDist ?? 99;
    const playerAngle = ctx.playerAngle ?? 0;

    // 1. Smooth velocity envelopes (zero robotic snapping on start/stop!)
    const targetGait = Math.min(1.0, Math.max(0.0, (speedMetersPerSec - 0.05) / 2.2));
    const targetRun = Math.min(1.0, Math.max(0.0, (speedMetersPerSec - 4.2) / 2.5));
    gaitBlend = damp(gaitBlend, targetGait, 7.5, dt);
    runBlend = damp(runBlend, targetRun, 6.0, dt);

    // Advance stride cycle smoothly proportional to real speed (natural human cadence ~1.85 steps/sec at walk)
    if (gaitBlend > 0.01) {
      const cadence = 3.2 + speedMetersPerSec * 1.15;
      walkPhase += dt * cadence;
    }

    const g = gaitBlend;
    const amp = 1.0 + runBlend * 0.28;
    const phiR = walkPhase;
    const phiL = walkPhase + Math.PI;

    const sinR = Math.sin(phiR);
    const cosR = Math.cos(phiR);
    const sinL = Math.sin(phiL);
    const cosL = Math.cos(phiL);

    // Organic breathing wave (always alive!)
    const breath = Math.sin(breathTime * 2.1);
    const slowShift = Math.sin(breathTime * 0.65);

    // ── 2. PELVIS & TORSO (Human Weight Transfer, Contrapposto & Counter-Twist) ──
    // Double-support dip (lowest when both feet touch, gently rises over single-leg mid-stance)
    const walkBob = -Math.cos(walkPhase * 2.0) * 0.016 * g * amp;
    const idleBreathBob = breath * 0.004 * (1 - g * 0.5);
    // Subtle lateral hip shift over the current stance leg + idle contrapposto shift
    const hipShiftX = sinR * 0.011 * g + slowShift * 0.006 * (1 - g);

    bones.Pelvis.position.set(
      bindPos.Pelvis.x + hipShiftX,
      bindPos.Pelvis.y + walkBob + idleBreathBob,
      bindPos.Pelvis.z
    );
    // Pelvic list (tilt), pelvic stride rotation, and subtle curve banking
    bones.Pelvis.rotation.set(
      (0.025 + runBlend * 0.06) * g,
      -sinR * 0.085 * g,
      -sinR * 0.042 * g - turnDelta * 0.08 * g + slowShift * 0.02 * (1 - g)
    );

    // Spine & Chest counter-rotate opposite to Pelvis so shoulders stay balanced & human
    if (bones.Spine) {
      bones.Spine.rotation.set(
        0.02 * g + breath * 0.014,
        sinR * 0.052 * g + turnDelta * 0.07,
        sinR * 0.022 * g
      );
    }
    if (bones.Chest) {
      bones.Chest.rotation.set(
        0.025 * g + breath * 0.018,
        sinR * 0.068 * g + turnDelta * 0.09,
        -turnDelta * 0.04 * g
      );
    }

    // ── 3. ASYMMETRIC HUMAN LEG KINEMATICS (Thigh + Knee Flexion + Heel/Toe Roll) ──
    // Remember right-hand rule (+Z forward): rotation.x < 0 swings limb FORWARD, Shin.rotation.x > 0 bends knee BACKWARD!
    function solveLeg(sinP, cosP, thigh, shin, foot, sideSign) {
      if (!thigh || !shin || !foot) return;
      // Forward swing slightly steeper than backward extension, just like real human hip flexion
      const forwardPhase = Math.max(0, sinP);
      const backPhase = Math.max(0, -sinP);
      const hipPitch = (-forwardPhase * 0.46 + backPhase * 0.36) * g * amp;

      // Knee bends smoothly during swing phase (cosP > 0) to clear pavement + subtle stance cushion after heel-strike
      const swingKnee = Math.max(0, cosP) * (0.56 + runBlend * 0.25);
      const stanceCushion = Math.max(0, -cosP) * Math.max(0, sinP) * 0.14;
      const kneeBend = (swingKnee + stanceCushion) * g;

      // Foot dorsiflexes (toes up < 0) right before heel-strike and plantarflexes (toe push-off > 0) at end of stance
      const heelStrike = Math.max(0, sinP) * -0.15;
      const toeOff = Math.max(0, -sinP) * 0.20;
      const anklePitch = (heelStrike + toeOff) * g;

      thigh.rotation.set(hipPitch, 0, sideSign * 0.02 * (1 - g));
      shin.rotation.set(kneeBend, 0, 0);
      foot.rotation.set(anklePitch, 0, 0);
    }

    solveLeg(sinR, cosR, bones.ThighR, bones.ShinR, bones.FootR, -1);
    solveLeg(sinL, cosL, bones.ThighL, bones.ShinL, bones.FootL, +1);

    // ── 4. RELAXED HUMAN ARM & ELBOW SWING + WORK GESTURES ──
    // Right arm swings opposite to Right leg (uses sinL); Left arm swings opposite to Left leg (uses sinR)!
    if (bones.ArmR && bones.ForeArmR && bones.ArmL && bones.ForeArmL) {
      if (g < 0.15 && stateName === "WORK") {
        // Expressive inspection gesture at Vault / Mint Verdict: raises one arm smoothly & gestures
        const gest = Math.sin(breathTime * 2.4);
        bones.ArmR.rotation.set(
          damp(bones.ArmR.rotation.x, -0.42 + gest * 0.08, 6, dt),
          damp(bones.ArmR.rotation.y, -0.12, 6, dt),
          damp(bones.ArmR.rotation.z, -0.10, 6, dt)
        );
        bones.ForeArmR.rotation.set(
          damp(bones.ForeArmR.rotation.x, -0.46 + gest * 0.10, 7, dt),
          0,
          0
        );
        bones.ArmL.rotation.set(
          damp(bones.ArmL.rotation.x, -0.10 + breath * 0.04, 6, dt),
          0,
          damp(bones.ArmL.rotation.z, 0.05, 6, dt)
        );
        bones.ForeArmL.rotation.set(damp(bones.ForeArmL.rotation.x, -0.18, 6, dt), 0, 0);
      } else {
        // Natural human arm pendulum + secondary forearm lag & elbow flexion on forward swing
        const swingR = (-Math.max(0, sinL) * 0.40 + Math.max(0, -sinL) * 0.30) * g * amp + breath * 0.03 * (1 - g);
        const swingL = (-Math.max(0, sinR) * 0.40 + Math.max(0, -sinR) * 0.30) * g * amp - breath * 0.03 * (1 - g);

        const elbowR = -0.12 - Math.max(0, sinL) * 0.24 * g * amp - 0.04 * (1 - g);
        const elbowL = -0.12 - Math.max(0, sinR) * 0.24 * g * amp - 0.04 * (1 - g);

        bones.ArmR.rotation.set(swingR, 0, -0.04 - Math.abs(sinL) * 0.03 * g);
        bones.ForeArmR.rotation.set(elbowR, 0, 0);

        bones.ArmL.rotation.set(swingL, 0, 0.04 + Math.abs(sinR) * 0.03 * g);
        bones.ForeArmL.rotation.set(elbowL, 0, 0);
      }
    }

    // ── 5. FEATHERED TAIL ORGANIC FOLLOW-THROUGH ──
    if (bones.Tail) {
      bones.Tail.rotation.set(
        0.05 * g + Math.sin(walkPhase * 2.0 - 0.8) * 0.05 * g + breath * 0.025,
        Math.sin(walkPhase - 0.6) * 0.09 * g + slowShift * 0.05 * (1 - g),
        0
      );
    }

    // ── 6. HEAD GAZE ANTICIPATION, PLAYER EYE CONTACT & FACIAL EXPRESSIONS ──
    let targetYaw = 0;
    let targetPitch = 0;
    let targetRoll = 0;

    // Social awareness: if player camera/avatar is within 7.5m and roughly in front (+/- 75°), look at the player!
    const playerInFront = playerDist < 7.5 && Math.abs(playerAngle) < 1.32;
    if (playerInFront) {
      targetYaw = Math.max(-0.52, Math.min(0.52, playerAngle * 0.72));
      targetPitch = -0.06; // looks slightly up toward camera eye level
      targetRoll = targetYaw * 0.12; // friendly curious head tilt!
    } else if (g > 0.2) {
      // Gaze anticipation: humans look into a turn BEFORE the torso finishes turning, plus subtle street scan
      targetYaw = Math.max(-0.48, Math.min(0.48, turnDelta * 0.65 + Math.sin(breathTime * 0.55) * 0.10));
      targetPitch = -0.02;
      targetRoll = turnDelta * 0.08;
    } else if (stateName === "WORK") {
      // Attentive terminal inspection scan + subtle nods
      targetYaw = Math.sin(breathTime * 0.85) * 0.18;
      targetPitch = 0.06 + Math.sin(breathTime * 2.1) * 0.04;
      targetRoll = Math.sin(breathTime * 0.6) * 0.05;
    } else {
      // Curious idle plaza look-around
      targetYaw = Math.sin(breathTime * 0.48) * 0.28;
      targetPitch = Math.sin(breathTime * 0.7) * 0.04;
      targetRoll = Math.sin(breathTime * 0.48) * 0.05;
    }

    // Trigger a natural human saccadic blink whenever gaze shifts significantly!
    if (Math.abs(targetYaw - lastTargetYaw) > 0.24) {
      triggerBlink(false);
      lastTargetYaw = targetYaw;
    }

    smoothedHeadYaw = damp(smoothedHeadYaw, targetYaw, 6.2, dt);
    smoothedHeadPitch = damp(smoothedHeadPitch, targetPitch, 6.2, dt);
    smoothedHeadRoll = damp(smoothedHeadRoll, targetRoll, 5.5, dt);

    if (bones.Neck && bones.Head) {
      // Split head turn naturally 35% Neck / 65% Head + counter-stabilize against Chest stride twist
      const counterTwist = -sinR * 0.055 * g;
      bones.Neck.rotation.set(smoothedHeadPitch * 0.35, smoothedHeadYaw * 0.35 + counterTwist * 0.4, smoothedHeadRoll * 0.3);
      bones.Head.rotation.set(smoothedHeadPitch * 0.65, smoothedHeadYaw * 0.65 + counterTwist * 0.6, smoothedHeadRoll * 0.7);
    }

    // ── 7. SCULPTED 3D BROW EMOTIONS & NATURAL EYELID BLINKING ──
    let goalLiftL = 0, goalLiftR = 0, goalTiltL = 0, goalTiltR = 0;
    let restingLidOpen = -1.15; // fully open

    if (playerInFront) {
      // Friendly welcoming expression: raised brows!
      goalLiftL = 0.013;
      goalLiftR = 0.013;
      goalTiltL = -0.06;
      goalTiltR = 0.06;
      restingLidOpen = -1.18; // bright wide attentive eyes
    } else if (stateName === "WORK" && g < 0.2) {
      // Analytical / inquisitive expression: one brow raised, one focused!
      goalLiftL = 0.012;
      goalLiftR = -0.004;
      goalTiltL = -0.08;
      goalTiltR = -0.10;
      restingLidOpen = -0.96; // subtle focused squint
    } else if (g > 0.25) {
      // Purposeful confident stride expression + occasional curious lift
      const curiousWave = Math.max(0, Math.sin(breathTime * 0.42));
      goalLiftL = 0.004 + curiousWave * 0.008;
      goalLiftR = 0.004 + curiousWave * 0.008;
      goalTiltL = 0.07 * (1 - curiousWave);
      goalTiltR = -0.07 * (1 - curiousWave);
      restingLidOpen = -1.10;
    } else {
      // Calm relaxed street observation
      goalLiftL = Math.sin(breathTime * 0.5) * 0.005;
      goalLiftR = goalLiftL;
    }

    browLiftL = damp(browLiftL, goalLiftL, 7.0, dt);
    browLiftR = damp(browLiftR, goalLiftR, 7.0, dt);
    browTiltL = damp(browTiltL, goalTiltL, 7.0, dt);
    browTiltR = damp(browTiltR, goalTiltR, 7.0, dt);

    if (bones.BrowL && bindPos.BrowL) {
      bones.BrowL.position.y = bindPos.BrowL.y + browLiftL;
      bones.BrowL.rotation.z = browTiltL;
    }
    if (bones.BrowR && bindPos.BrowR) {
      bones.BrowR.position.y = bindPos.BrowR.y + browLiftR;
      bones.BrowR.rotation.z = browTiltR;
    }

    // Periodic organic blink timer (every 2.6 - 5.2 seconds)
    blinkTimer -= dt;
    if (blinkTimer <= 0) {
      triggerBlink(true);
      blinkTimer = 2.6 + Math.random() * 2.6;
    }

    let blinkAmount = 0;
    if (blinkProgress >= 0) {
      blinkProgress += dt / 0.145; // crisp 145ms human blink duration
      if (blinkProgress >= 1.0) {
        if (queuedSecondBlink) {
          queuedSecondBlink = false;
          blinkProgress = 0;
        } else {
          blinkProgress = -1;
        }
      } else {
        // Fast close, smooth ease-out open
        blinkAmount = Math.sin(blinkProgress * Math.PI);
      }
    }

    // Drive native welded upper-eyelid feather bones (LidR, LidL) directly on the 3D eagle's own plush plumage!
    const squintOffset = restingLidOpen > -1.05 ? -0.006 : 0.0;
    const lidDrop = squintOffset - blinkAmount * 0.036;
    if (bones.LidR && bindPos.LidR) {
      bones.LidR.position.y = bindPos.LidR.y + lidDrop;
      bones.LidR.position.z = bindPos.LidR.z + blinkAmount * 0.008;
      bones.LidR.rotation.x = blinkAmount * 0.35;
    }
    if (bones.LidL && bindPos.LidL) {
      bones.LidL.position.y = bindPos.LidL.y + lidDrop;
      bones.LidL.position.z = bindPos.LidL.z + blinkAmount * 0.008;
      bones.LidL.rotation.x = blinkAmount * 0.35;
    }

    // Ground halo & dynamic shadow feedback
    haloMat.color.setHex(runBlend > 0.3 ? 0xa855f7 : stateName === "WORK" && g < 0.2 ? 0x14f195 : 0x38bdf8);
    halo.scale.setScalar(1.0 + Math.abs(sinR) * 0.04 * g + breath * 0.02 * (1 - g));
    shadowBlob.scale.setScalar(1.0 - Math.abs(walkBob) * 1.4);
  }

  return {
    group: root,
    updateAnimation,
    halo,
    triggerBlink,
    isSkinnedReady: () => glbReady && Boolean(bones.Pelvis),
  };
}
