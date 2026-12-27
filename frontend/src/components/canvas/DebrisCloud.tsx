import React, { useEffect, useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import { BufferAttribute, BufferGeometry, Group } from 'three';
import { sprayDirections } from '../../sim/collision/burst';
import type { DisplayPositions } from '../../sim/motion/displayPositions';
import type { SceneBody } from '../../sim/viewModel';

const POINTS = 70;
/** The cloud is drawn this many times wider than the solid sphere that would hold its mass. A display choice. */
const SPREAD = 3;
const MIN_PX = 5;

/**
 * A debris parcel: one simulated body that stands for a swarm of small pieces (statistical). Drawn as a loose cloud of points that follows
 * the parcel's simulated position; the points themselves are visual and have no mass.
 */
export const DebrisCloud: React.FC<{ body: SceneBody; displayPositions: DisplayPositions; onClick?: () => void; onDoubleClick?: () => void }> = ({ body, displayPositions, onClick, onDoubleClick }) => {
  const root = useRef<Group>(null);
  const cloud = useRef<Group>(null);
  const geometry = useMemo(() => {
    const dirs = sprayDirections(body.id, POINTS, true);
    const p = new Float32Array(POINTS * 3);
    for (let i = 0; i < POINTS; i += 1) for (let k = 0; k < 3; k += 1) p[3 * i + k] = dirs[4 * i + k]! * dirs[4 * i + 3]!;
    const g = new BufferGeometry();
    g.setAttribute('position', new BufferAttribute(p, 3));
    return g;
  }, [body.id]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  useFrame(({ camera, size }) => {
    const node = root.current;
    if (!node) return;
    const live = displayPositions.get(body.id);
    node.visible = live !== undefined || !displayPositions.active;
    const p = live ?? body.position;
    node.position.set(p[0], p[1], p[2]);
    const fov = 'fov' in camera ? (camera.fov as number) : 50;
    const unitsPerPx = (2 * camera.position.distanceTo(node.position) * Math.tan((fov * Math.PI) / 360)) / size.height;
    cloud.current?.scale.setScalar(Math.max(body.radius * SPREAD, MIN_PX * unitsPerPx));
  });
  return (
    <group ref={root}>
      <group ref={cloud}>
        <points geometry={geometry} raycast={() => undefined}>
          <pointsMaterial color={body.color} size={1.5} sizeAttenuation={false} transparent opacity={0.75} depthWrite={false} />
        </points>
        <mesh onClick={(e) => { e.stopPropagation(); onClick?.(); }} onDoubleClick={(e) => { e.stopPropagation(); onDoubleClick?.(); }}>
          <sphereGeometry args={[0.7, 8, 8]} />
          <meshBasicMaterial transparent opacity={0} depthWrite={false} />
        </mesh>
      </group>
    </group>
  );
};
