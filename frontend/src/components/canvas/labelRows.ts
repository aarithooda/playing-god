// Name tags of spacecraft that are close together on screen (a rendezvous is that by definition) would be printed over one another.
/** Height of one row of tags, and how near (CSS px) two markers must be for their tags to touch. */
export const LABEL_ROW_PX = 13;
const NEAR_X_PX = 60;
const NEAR_Y_PX = 11;

export interface ScreenPoint { x: number; y: number }

/** How many rows down a tag goes: one for each marker before it whose tag is already in its place. null: behind the camera. */
export function labelRow(own: ScreenPoint | null, before: readonly (ScreenPoint | null)[]): number {
  if (own === null) return 0;
  return before.filter((p) => p !== null && Math.abs(p.x - own.x) < NEAR_X_PX && Math.abs(p.y - own.y) < NEAR_Y_PX).length;
}
