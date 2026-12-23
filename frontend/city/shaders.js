/**
 * frontend/city/shaders.js
 * Refined GTA-Night Shaders (Zero blowout, true dark night contrast, purple/cyan reflections):
 *  1. Interior Mapping (Parallax Room Boxes) — dark architectural glass & mullions + deep 3D rooms
 *  2. Wet Asphalt Puddles — ambientCG Asphalt012 PBR + dark glossy puddles reflecting neon night sky
 *  3. Procedural Night Sky Dome — deep midnight indigo/purple/cyan horizon with subtle stars
 */
import * as THREE from "three";

export function createNightSkyDome() {
  return new THREE.Mesh(
    new THREE.SphereGeometry(160, 32, 20),
    new THREE.ShaderMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      uniforms: {},
      vertexShader: `
        varying vec3 vDir;
        void main() {
          vDir = normalize(position);
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: `
        varying vec3 vDir;
        float hash(vec2 p) {
          return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
        }
        void main() {
          float h = clamp(vDir.y, 0.0, 1.0);
          vec3 horizon = vec3(0.055, 0.075, 0.165); // subtle midnight blue-purple city glow
          vec3 midSky  = vec3(0.020, 0.030, 0.085);
          vec3 zenith  = vec3(0.008, 0.012, 0.035);
          vec3 col = mix(horizon, midSky, smoothstep(0.0, 0.25, h));
          col = mix(col, zenith, smoothstep(0.25, 0.85, h));

          // Subtle cyan/purple metropolitan horizon band
          float band = exp(-abs(vDir.y - 0.04) * 14.0);
          float az = sin(atan(vDir.z, vDir.x) * 2.0) * 0.5 + 0.5;
          col += mix(vec3(0.08, 0.03, 0.16), vec3(0.02, 0.10, 0.16), az) * band * 0.55;

          // Crisp sparse stars near zenith
          if (h > 0.18) {
            vec2 starUv = floor(vDir.xz / (h + 0.1) * 180.0);
            float s = hash(starUv);
            if (s > 0.9965) {
              col += vec3(0.75, 0.85, 1.0) * smoothstep(0.18, 0.55, h) * 0.7;
            }
          }
          gl_FragColor = vec4(col, 1.0);
        }
      `,
    })
  );
}

export function createInteriorMappingMaterial(accentColorHex = 0x38bdf8) {
  return new THREE.ShaderMaterial({
    uniforms: {
      uAccent: { value: new THREE.Color(accentColorHex) },
      uFogColor: { value: new THREE.Color(0x070b18) },
      uFogDensity: { value: 0.012 },
    },
    vertexShader: `
      varying vec3 vWorldPos;
      varying vec3 vWorldNormal;
      void main() {
        vec4 wp = modelMatrix * vec4(position, 1.0);
        vWorldPos = wp.xyz;
        vWorldNormal = normalize(mat3(modelMatrix) * normal);
        gl_Position = projectionMatrix * viewMatrix * wp;
      }
    `,
    fragmentShader: `
      uniform vec3 uAccent;
      uniform vec3 uFogColor;
      uniform float uFogDensity;
      varying vec3 vWorldPos;
      varying vec3 vWorldNormal;

      float hash21(vec2 p) {
        p = fract(p * vec2(123.34, 456.21));
        p += dot(p, p + 45.32);
        return fract(p.x * p.y);
      }

      void main() {
        vec3 N = normalize(vWorldNormal);
        vec3 V = normalize(cameraPosition - vWorldPos);
        float dist = length(cameraPosition - vWorldPos);
        float fogFactor = clamp(1.0 - exp(-uFogDensity * uFogDensity * dist * dist), 0.0, 1.0);

        // Dark architectural roofs & ledges
        if (abs(N.y) > 0.65) {
          float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0);
          vec3 roofCol = vec3(0.03, 0.04, 0.07) + uAccent * rim * 0.14;
          gl_FragColor = vec4(mix(roofCol, uFogColor, fogFactor), 1.0);
          return;
        }

        // World-space architectural curtain-wall grid (crisp high-rise bay proportions)
        float horiz = abs(N.x) > 0.5 ? vWorldPos.z : vWorldPos.x;
        vec2 facadeCoord = vec2(horiz * 0.56, vWorldPos.y * 0.42);
        vec2 cellId = floor(facadeCoord);
        vec2 cellUv = fract(facadeCoord);

        // Architectural directional moonlight + concrete/steel pier shading
        vec3 moonDir = normalize(vec3(0.45, 0.72, 0.50));
        float ndotl = max(dot(N, moonDir), 0.0) * 0.45 + 0.25;
        float concreteGrain = hash21(floor(vWorldPos.xz * 2.5 + vWorldPos.y * 1.5)) * 0.04;

        // Dark graphite-steel mullions, corner piers & floor spandrel bands
        float frameX = step(cellUv.x, 0.09) + step(0.91, cellUv.x);
        float frameY = step(cellUv.y, 0.14) + step(0.89, cellUv.y);
        float isFrame = clamp(frameX + frameY, 0.0, 1.0);

        // True tangent-space parallax ray-box intersection
        vec3 up = vec3(0.0, 1.0, 0.0);
        vec3 right = normalize(cross(up, N));
        vec3 ray = normalize(vec3(dot(-V, right), dot(-V, up), dot(-V, N)));

        vec2 wUv = (cellUv - vec2(0.09, 0.14)) / vec2(0.82, 0.75);
        vec3 ro = vec3(wUv * 2.0 - 1.0, 0.0);
        float roomDepth = 1.5;
        vec3 invRay = 1.0 / (ray + vec3(1e-5));
        vec3 tMax = (sign(ray) * vec3(1.0, 1.0, 0.0) - ro) * invRay;
        float tBack = (roomDepth - ro.z) * invRay.z;
        float tHit = min(min(tMax.x, tMax.y), max(tBack, 0.01));
        vec3 hit = ro + ray * tHit;

        float rnd = hash21(cellId + floor(vWorldPos.xz * 0.07));
        float lit = step(0.68, rnd); float blind = step(0.5, fract(hit.y * 3.0 + rnd * 7.0)) * step(0.7, rnd); // realistic metropolitan lit-room ratio
        float isLobby = 1.0 - smoothstep(2.6, 3.8, vWorldPos.y);
        lit = max(lit, isLobby * 0.65);
        vec3 warmOffice = vec3(0.72, 0.55, 0.36);
        vec3 coolTrading = mix(vec3(0.32, 0.76, 1.0), uAccent, 0.45);
        vec3 roomTint = rnd > 0.78 ? coolTrading : warmOffice;

        float isCeil = step(0.92, hit.y);
        float isFloor = step(hit.y, -0.92);
        float isBack = step(roomDepth - 0.06, hit.z);
        float wallShade = 0.34;
        if (isCeil > 0.5) wallShade = 0.92;
        else if (isFloor > 0.5) wallShade = 0.16;
        else if (isBack > 0.5) wallShade = 0.52 * (smoothstep(0.35, 0.45, hit.y) * 0.35 + 0.65);

        float depthAO = clamp(1.0 - tHit * 0.24, 0.30, 1.0);
        vec3 interiorCol = roomTint * wallShade * depthAO * (0.05 + 0.72 * lit) * (1.0 - blind * 0.45);

        // Dark tinted skyscraper glass Fresnel reflection (midnight blue/purple)
        float fresnel = pow(1.0 - max(dot(N, V), 0.0), 3.4);
        vec3 nightReflect = mix(vec3(0.03, 0.06, 0.14), uAccent * 0.45, 0.30);
        vec3 glassCol = mix(interiorCol, nightReflect, clamp(0.38 + fresnel * 0.55, 0.0, 0.90));

        vec3 frameCol = vec3(0.045, 0.055, 0.085) * (0.75 + ndotl) + vec3(concreteGrain) + vec3(0.025) * fresnel;
        vec3 finalCol = mix(glassCol, frameCol, isFrame);

        // Dark architectural stone/steel lobby base trim at street level
        float groundTrim = 1.0 - smoothstep(0.0, 0.75, vWorldPos.y);
        finalCol = mix(finalCol, vec3(0.03, 0.04, 0.065) * (0.8 + ndotl), groundTrim * 0.82);

        gl_FragColor = vec4(mix(finalCol, uFogColor, fogFactor), 1.0);
      }
    `,
  });
}

export function createWetAsphaltMaterial(asphaltPBR) {
  const mat = new THREE.MeshStandardMaterial({
    map: asphaltPBR.map,
    normalMap: asphaltPBR.normalMap,
    roughnessMap: asphaltPBR.roughnessMap,
    color: new THREE.Color(0x2a3444),
    roughness: 0.9,
    metalness: 0.0,
    envMapIntensity: 0.15,
  });

  mat.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vAsphaltWorldPos;")
      .replace(
        "#include <worldpos_vertex>",
        "#include <worldpos_vertex>\nvAsphaltWorldPos = (modelMatrix * vec4(transformed, 1.0)).xyz;"
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
        varying vec3 vAsphaltWorldPos;
        float puddleMask(vec2 p) {
          float n1 = sin(p.x * 0.17) * cos(p.y * 0.19);
          float n2 = sin(p.x * 0.39 + p.y * 0.31) * 0.5;
          float n3 = cos(p.x * 0.77 - p.y * 0.59) * 0.25;
          return smoothstep(0.28, 0.68, n1 + n2 + n3);
        }`
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
        float pWet = puddleMask(vAsphaltWorldPos.xz);
        roughnessFactor = mix(roughnessFactor, 0.08, pWet * 0.85);
        diffuseColor.rgb *= mix(1.0, 0.52, pWet * 0.80);`
      );
  };
  return mat;
}

