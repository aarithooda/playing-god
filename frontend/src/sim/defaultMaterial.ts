import type { BodyKind, BodyType } from '../api/types';

/**
 * Selectable collision-engine material profiles (ids are the backend registry's, GET /api/v1/materials). The user picks one explicitly;
 * without a choice nothing is sent, and the simulation assumes one from the body type when the body hits something (D-072). The form says which.
 */
export const MATERIAL_OPTIONS: readonly { id: string; label: string }[] = [
  { id: 'silicate-rock', label: 'Silicate rock' },
  { id: 'iron', label: 'Iron' },
  { id: 'water-ice', label: 'Water ice' },
  { id: 'rubble-silicate', label: 'Rubble (loose silicate)' },
  { id: 'gas-envelope-hhe', label: 'Gas (hydrogen-helium)' },
];

/** What the simulation assumes for a body without a chosen material: the same rule as `assumed_material` in backend/impact/materials.py. */
export function assumedMaterialLabel(kind: BodyKind, bodyType?: BodyType): string {
  const gas = bodyType ? ['star', 'gas-giant', 'ice-giant'].includes(bodyType) : kind === 'star';
  return MATERIAL_OPTIONS.find((m) => m.id === (gas ? 'gas-envelope-hhe' : 'silicate-rock'))!.label;
}
