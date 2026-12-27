import React, { useEffect, useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import { Html } from '@react-three/drei';
import { AdditiveBlending, BufferAttribute, BufferGeometry, CanvasTexture, Color, DoubleSide, Group, Mesh, MeshBasicMaterial, ShaderMaterial, Sprite, SpriteMaterial, Vector3 } from 'three';
import type { CollisionEffectInput } from '../../render/contract';
import { BURST_LIFE_S, burstVisible, newBurstClock, sprayDirections, stepBurst, type BurstClock } from '../../sim/collision/burst';
import type { DisplayPositions } from '../../sim/motion/displayPositions';
import { toScenePosition, type RenderTransform } from '../../sim/renderTransform';

interface CollisionEffectsLayerProps {
  effects: readonly CollisionEffectInput[];
  transform: RenderTransform;
  displayPositions: DisplayPositions;
}

const SPRAY_COUNT = 420;
/** A destroyed body is drawn on what is left of it, which is much smaller than what blew up. */
const DESTROYED_SCALE = 3.5;
const UP = new Vector3(0, 1, 0);
const FORWARD = new Vector3(0, 0, 1);

const vertexShader = /* glsl */ `
  attribute vec4 aSpray; // unit direction, speed factor
  uniform float uAge; // 0..1
  uniform float uReach;
  uniform float uPx;
  varying float vHeat;
  void main() {
    float travel = 1.0 - pow(1.0 - uAge, 2.2);
    vec3 p = aSpray.xyz * (0.15 + uReach * aSpray.w * travel);
    vHeat = clamp(1.0 - uAge * (0.75 + 0.5 * (1.0 - aSpray.w)), 0.0, 1.0);
    gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
    gl_PointSize = uPx * (1.0 + 2.2 * vHeat * aSpray.w);
  }
`;
const fragmentShader = /* glsl */ `
  uniform vec3 uColor;
  varying float vHeat;
  void main() {
    float d = length(gl_PointCoord - 0.5) * 2.0;
    if (d > 1.0) discard;
    vec3 hot = mix(vec3(1.0, 0.38, 0.08), vec3(1.0, 0.95, 0.78), smoothstep(0.55, 1.0, vHeat));
    gl_FragColor = vec4(mix(uColor * 0.5, hot, smoothstep(0.05, 0.5, vHeat)), (1.0 - d) * smoothstep(0.0, 0.35, vHeat));
  }
`;

let glow: CanvasTexture | null = null;
/** A soft round glow, drawn once. */
function glowTexture(): CanvasTexture | null {
  if (glow) return glow;
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  if (!g) return null;
  const r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  r.addColorStop(0, 'rgba(255,255,255,1)');
  r.addColorStop(0.2, 'rgba(255,236,190,0.85)');
  r.addColorStop(0.5, 'rgba(255,150,60,0.28)');
  r.addColorStop(1, 'rgba(255,90,20,0)');
  g.fillStyle = r;
  g.fillRect(0, 0, 128, 128);
  glow = new CanvasTexture(c);
  return glow;
}

/** One impact: a flash, a shock ring and a spray of sparks, riding on the struck body at the size that body is drawn. */
const Burst: React.FC<{ effect: CollisionEffectInput; transform: RenderTransform; displayPositions: DisplayPositions }> = ({ effect, transform, displayPositions }) => {
  const root = useRef<Group>(null);
  const oriented = useRef<Group>(null);
  const ring = useRef<Mesh>(null);
  const flash = useRef<Sprite>(null);
  const label = useRef<HTMLSpanElement>(null);
  const clock = useRef<BurstClock>(newBurstClock(effect.live));
  const geometry = useMemo(() => {
    const g = new BufferGeometry();
    g.setAttribute('position', new BufferAttribute(new Float32Array(SPRAY_COUNT * 3), 3)); // three.js needs one; the shader does not read it
    g.setAttribute('aSpray', new BufferAttribute(sprayDirections(effect.key, SPRAY_COUNT, effect.allAround), 4));
    return g;
  }, [effect.key, effect.allAround]);
  const spray = useMemo(() => new ShaderMaterial({
    vertexShader, fragmentShader, transparent: true, depthWrite: false, blending: AdditiveBlending,
    uniforms: { uAge: { value: 0 }, uReach: { value: 1 }, uPx: { value: 1.5 }, uColor: { value: new Color(effect.colorHex) } },
  }), [effect.colorHex]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  useEffect(() => () => spray.dispose(), [spray]);

  // After the motion driver (-100): it uses the time and the positions of THIS frame.
  useFrame(({ gl }, delta) => {
    const node = root.current;
    if (!node) return;
    clock.current = stepBurst(clock.current, {
      displayTimeS: displayPositions.timeS ?? effect.displayTimeS, contactTimeS: effect.contactTimeS, deltaS: Math.min(delta, 0.1), frozen: displayPositions.frozen,
    });
    const on = burstVisible(clock.current);
    node.visible = on;
    const ageS = clock.current.ageS;
    if (label.current) {
      label.current.style.display = on ? '' : 'none';
      label.current.dataset.state = ageS === null ? 'waiting' : on ? 'playing' : 'over';
      label.current.dataset.ageS = ageS === null ? '' : ageS.toFixed(3);
    }
    if (!on || ageS === null) return;
    const age = ageS / BURST_LIFE_S;
    const n = effect.normal;
    const dir = new Vector3(n.x, n.z, -n.y).normalize(); // the simulation's axes as the scene draws them (toScenePosition)
    const anchor = (effect.anchorBodyId ? displayPositions.get(effect.anchorBodyId) : undefined) ?? toScenePosition(effect.anchorM, transform);
    const size = (effect.anchorBodyId ? displayPositions.radiusOf(effect.anchorBodyId) : undefined) ?? effect.anchorRadiusM / transform.metersPerUnit;
    const lift = effect.allAround ? 0 : size;
    node.position.set(anchor[0] + dir.x * lift, anchor[1] + dir.y * lift, anchor[2] + dir.z * lift);
    node.scale.setScalar(effect.allAround ? size * DESTROYED_SCALE : size);
    oriented.current?.quaternion.setFromUnitVectors(UP, dir);
    spray.uniforms.uAge!.value = age;
    spray.uniforms.uReach!.value = 3.2 * effect.strength;
    spray.uniforms.uPx!.value = 1.6 * gl.getPixelRatio();
    if (ring.current) {
      const t = Math.min(1, age * 1.7);
      ring.current.quaternion.setFromUnitVectors(FORWARD, dir);
      ring.current.scale.setScalar(0.2 + 2.6 * effect.strength * (1 - (1 - t) ** 3));
      (ring.current.material as MeshBasicMaterial).opacity = 0.35 * (1 - t) ** 2;
    }
    if (flash.current) {
      const t = Math.min(1, ageS / 0.9);
      flash.current.scale.setScalar(effect.strength * (1.4 + 4.2 * Math.sqrt(t)));
      (flash.current.material as SpriteMaterial).opacity = (1 - t) ** 1.6;
    }
  }, -40);

  return (
    <group ref={root} visible={false}>
      <group ref={oriented}>
        <points geometry={geometry} material={spray} raycast={() => undefined} frustumCulled={false} />
      </group>
      <mesh ref={ring} raycast={() => undefined}>
        <ringGeometry args={[0.965, 1, 96]} />
        <meshBasicMaterial color="#ffd9a0" transparent opacity={0} side={DoubleSide} depthWrite={false} blending={AdditiveBlending} />
      </mesh>
      <sprite ref={flash} raycast={() => undefined}>
        <spriteMaterial map={glowTexture()} transparent opacity={0} depthWrite={false} depthTest={false} blending={AdditiveBlending} />
      </sprite>
      <Html center pointerEvents="none" style={{ pointerEvents: 'none', fontSize: '10px', color: '#c8d1dc', whiteSpace: 'nowrap', transform: 'translateY(-64px)' }}>
        {/* data-* mirror what is drawn so a browser test can read it */}
        <span ref={label} data-testid="collision-effect-label" data-event-id={effect.eventId} data-anchor={effect.anchorBodyId ?? ''} data-state="waiting" style={{ display: 'none' }}>
          {effect.label}
        </span>
      </Html>
    </group>
  );
};

/** Impact bursts (UI-0; D-072). Display only: they pick nothing, move nothing and have no mass. */
export const CollisionEffectsLayer: React.FC<CollisionEffectsLayerProps> = ({ effects, transform, displayPositions }) => (
  <group name="collision-effects">
    {effects.map((e) => <Burst key={e.key} effect={e} transform={transform} displayPositions={displayPositions} />)}
  </group>
);
