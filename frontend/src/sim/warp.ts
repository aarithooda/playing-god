// "Advance to a time": how large the next backend step should be on the way to a target. The backend refuses a step that takes too long
// and every finished step is drawn, so the step size follows the measured cost: large steps where the universe is quiet, small ones where
// a spacecraft in a low orbit makes every simulated day expensive. The last step always ends exactly on the target.

/** Wall time one step should take: short enough to look like motion and to stop at once, long enough not to drown in requests. */
export const WARP_STEP_WALL_MS = 250;
/** The least number of steps of a long advance, so that the journey is seen and not skipped. */
export const WARP_MIN_STEPS = 24;
/** Steps are shown no faster than this, also when the backend answers at once. */
export const WARP_MIN_INTERVAL_MS = 60;
/** The first step is small: what a simulated day costs in this universe is not known yet. */
const FIRST_FRACTION = 1 / 200;

/** The remaining time below which the target counts as reached (rounding of the simulated clock). */
export function warpTolerance(targetS: number): number {
  return Math.max(1e-3, 1e-12 * Math.abs(targetS));
}

export function nextWarpStep(remainingS: number, totalS: number, last?: { stepS: number; wallMs: number; refused?: boolean }): number {
  const largest = Math.max(totalS / WARP_MIN_STEPS, 1);
  let step = Math.max(totalS * FIRST_FRACTION, 1);
  if (last?.refused) step = last.stepS / 4;
  else if (last) step = last.stepS * Math.min(3, Math.max(0.25, WARP_STEP_WALL_MS / Math.max(last.wallMs, 1)));
  step = Math.min(step, largest);
  // never leave a sliver behind: a step that would nearly reach the target reaches it
  return remainingS <= step * 1.05 ? remainingS : step;
}
