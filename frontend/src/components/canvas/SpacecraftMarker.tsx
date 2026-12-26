import React, { useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import { Html } from '@react-three/drei';
import { Vector3, type Camera, type Group, type Mesh, type PerspectiveCamera } from 'three';
import type { DisplayPositions } from '../../sim/motion/displayPositions';
import { LABEL_ROW_PX, labelRow, type ScreenPoint } from './labelRows';

/** On-screen half-size (CSS px) of a spacecraft marker; it never depends on the craft's few metres of real size. */
export const SPACECRAFT_MARKER_PX = 5;
const SELECTED_MARKER_PX = 6.5;
/** The invisible pick target is this many times the marker, so a 10 px glyph is not a pixel hunt. */
const PICK_SCALE = 2.4;

const scratch = new Vector3();
/** Where a scene position is on screen (CSS px), or null behind the camera. */
function onScreen(p: readonly [number, number, number], camera: Camera, size: { width: number; height: number }): ScreenPoint | null {
  scratch.set(p[0], p[1], p[2]).project(camera);
  return scratch.z > 1 ? null : { x: (0.5 + 0.5 * scratch.x) * size.width, y: (0.5 - 0.5 * scratch.y) * size.height };
}

interface SpacecraftMarkerProps {
  bodyId: string;
  name: string;
  color: string;
  position: [number, number, number];
  displayPositions?: DisplayPositions;
  /** The spacecraft listed before this one: where their name tags are, this one makes room. */
  before?: readonly { id: string; position: [number, number, number] }[];
  isSelected?: boolean;
  /** The engine is burning right now (reported state). */
  thrusting?: boolean;
  onClick?: () => void;
  onDoubleClick?: () => void;
}

/**
 * A spacecraft in the scene. It is deliberately NOT a sphere: a faceted diamond inside a thin ring, drawn unlit at a constant
 * size on screen, with its name beside it, so it reads as an artificial object at any zoom and can never be mistaken for a small
 * moon. Display only: the position is the simulated one (the same per-frame displayed positions as every body).
 */
export const SpacecraftMarker: React.FC<SpacecraftMarkerProps> = ({ bodyId, name, color, position, displayPositions, before = [], isSelected = false, thrusting = false, onClick, onDoubleClick }) => {
  const root = useRef<Group>(null);
  const glyph = useRef<Group>(null);
  const ring = useRef<Mesh>(null);
  const plume = useRef<Mesh>(null);
  const label = useRef<HTMLDivElement>(null);

  useFrame(({ camera, size, clock }) => {
    const node = root.current;
    if (!node) return;
    const live = displayPositions?.get(bodyId) ?? position;
    node.position.set(live[0], live[1], live[2]);
    if (!glyph.current || !(camera as PerspectiveCamera).isPerspectiveCamera) return;
    const distance = Math.hypot(camera.position.x - live[0], camera.position.y - live[1], camera.position.z - live[2]);
    const halfFov = ((camera as PerspectiveCamera).fov * Math.PI) / 360;
    // scene units per CSS pixel at this distance
    const unitsPerPx = (2 * distance * Math.tan(halfFov)) / Math.max(1, size.height);
    glyph.current.scale.setScalar((isSelected ? SELECTED_MARKER_PX : SPACECRAFT_MARKER_PX) * unitsPerPx);
    ring.current?.quaternion.copy(camera.quaternion); // the ring always faces the viewer
    if (label.current) {
      const row = before.length === 0 ? 0 : labelRow(onScreen(live, camera, size), before.map((b) => onScreen(displayPositions?.get(b.id) ?? b.position, camera, size)));
      label.current.style.marginTop = `${row * LABEL_ROW_PX}px`;
    }
    if (plume.current) plume.current.scale.setScalar(1.6 + 0.35 * Math.sin(clock.elapsedTime * 14));
  }, -40); // after the motion driver (-100) and before the camera follows (-10)

  return (
    <group
      ref={root}
      position={position}
      onClick={(e) => { e.stopPropagation(); onClick?.(); }}
      onDoubleClick={(e) => { e.stopPropagation(); onDoubleClick?.(); }}
    >
      {/* Drawn over everything (no depth test): a spacecraft is a few metres across and spends half of every orbit behind its
          planet, where a depth-tested marker would simply vanish. The marker says where it is; the orbit line shows what hides it. */}
      <group ref={glyph}>
        <mesh renderOrder={30}>
          <octahedronGeometry args={[1, 0]} />
          <meshBasicMaterial color={isSelected ? '#f2f7ff' : color} depthTest={false} depthWrite={false} transparent />
        </mesh>
        <mesh scale={1.06} renderOrder={31}>
          <octahedronGeometry args={[1, 0]} />
          <meshBasicMaterial color="#05070c" wireframe transparent opacity={0.55} depthTest={false} depthWrite={false} />
        </mesh>
        <mesh ref={ring} raycast={() => undefined} renderOrder={31}>
          <ringGeometry args={[1.75, 1.95, 40]} />
          <meshBasicMaterial color={isSelected ? '#f0bd70' : color} transparent opacity={isSelected ? 0.95 : 0.6} depthTest={false} depthWrite={false} />
        </mesh>
        {thrusting && (
          <mesh ref={plume} raycast={() => undefined} renderOrder={29}>
            <sphereGeometry args={[1, 16, 12]} />
            <meshBasicMaterial color="#ffb347" transparent opacity={0.35} depthTest={false} depthWrite={false} />
          </mesh>
        )}
        {/* Invisible, larger pick target (ray-cast like any mesh, never drawn). */}
        <mesh scale={PICK_SCALE}>
          <sphereGeometry args={[1, 10, 8]} />
          <meshBasicMaterial transparent opacity={0} depthWrite={false} />
        </mesh>
      </group>
      <Html position={[0, 0, 0]} zIndexRange={[20, 0]} style={{ pointerEvents: 'none' }}>
        <div
          ref={label}
          data-testid={`spacecraft-label-${bodyId}`}
          style={{
            transform: 'translate(11px, -7px)', color: isSelected ? '#f6dcae' : '#cfe8ff', fontSize: 11, letterSpacing: 0.2, whiteSpace: 'nowrap',
            textShadow: '0 0 3px #000, 0 0 3px #000, 0 0 6px #000', fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
          }}
        >
          {name}{thrusting ? ' · burning' : ''}
        </div>
      </Html>
    </group>
  );
};
