// The positions the scene draws THIS frame, shared by everything that has to agree with what the eye sees (the meshes, the
// camera that follows one, the name tags). Written once per frame by the motion driver inside the canvas; read by id.
// Absent id = nothing buffered for it: the reader falls back to the committed state it was given.
import type { ScenePosition } from "../renderTransform";

export class DisplayPositions {
  private positions = new Map<string, ScenePosition>();
  private readonly radii = new Map<string, number>();
  /** The displayed simulation time of this frame, or null when no buffer drives the scene (history view). */
  timeS: number | null = null;
  /** The picture is frozen by a pause: effects freeze with it. */
  frozen = false;

  /** The buffer drives the scene: a body without a position does not exist at the displayed time and is not drawn. */
  get active(): boolean {
    return this.positions.size > 0;
  }

  /** The radius (scene units) a body is drawn with this frame, enlargement included. Written by the body itself. */
  setRadius(id: string, radius: number): void {
    this.radii.set(id, radius);
  }

  radiusOf(id: string): number | undefined {
    return this.radii.get(id);
  }

  get(id: string): ScenePosition | undefined {
    return this.positions.get(id);
  }

  replace(next: Map<string, ScenePosition>, timeS: number | null = null, frozen = false): void {
    this.positions = next;
    this.timeS = timeS;
    this.frozen = frozen;
  }

  clear(): void {
    if (this.positions.size) this.positions = new Map();
    this.timeS = null;
    this.frozen = false;
  }
}
