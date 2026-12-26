// "Advance to a time": how large the next backend step should be on the way to a target. The backend refuses a step that takes too long
// and every finished step is drawn, so the step size follows the measured cost: large steps where the universe is quiet, small ones where
// a spacecraft in a low orbit makes every simulated day expensive. The last step always ends exactly on the target.
//
// What is measured is the time from asking to having the answer, and part of it has nothing to do with the step: the network, and a page
// that is busy drawing. That part does not shrink with the step, so it is told apart by comparing steps of different sizes; taking it for
// the cost of the step would make the steps ever smaller without making them any faster.

/** Wall time one step should compute: short enough to look like motion and to stop at once, long enough not to drown in requests. */
export const WARP_STEP_WALL_MS = 250;
/** The least number of steps of a long advance, so that the journey is seen and not skipped. */
export const WARP_MIN_STEPS = 24;
/** Never more steps than this, unless the backend refuses longer ones: a busy page must not turn an advance into a crawl. */
export const WARP_MAX_STEPS = 200;
/** Steps are shown no faster than this, also when the backend answers at once. */
export const WARP_MIN_INTERVAL_MS = 60;
/** The first step is a small one: what a simulated day costs in this universe is not known yet. */
const FIRST_FRACTION = 1 / WARP_MAX_STEPS;
const PROBE_EVERY = 10;

/** The remaining time below which the target counts as reached (rounding of the simulated clock). */
export function warpTolerance(targetS: number): number {
  return Math.max(1e-3, 1e-12 * Math.abs(targetS));
}

export class WarpPace {
  private stepS: number;
  private readonly largest: number;
  private readonly smallest: number;
  /** No step above this for now: the backend refused a longer one. */
  private ceilingS = Infinity;
  private last: { stepS: number; wallMs: number } | null = null;
  /** The part of a step's wall time that does not depend on its size. */
  private overheadMs = 0;
  /** Steps since the last comparison of two sizes while the pace is pinned at its smallest. */
  private pinned = PROBE_EVERY;

  constructor(totalS: number) {
    this.largest = Math.max(totalS / WARP_MIN_STEPS, 1);
    this.smallest = Math.min(this.largest, Math.max(totalS / WARP_MAX_STEPS, 1));
    this.stepS = Math.min(this.largest, Math.max(totalS * FIRST_FRACTION, 1));
  }

  /** The next step; the whole remainder when little more than a step is left (never a sliver before the target). */
  next(remainingS: number): number {
    const step = Math.min(this.stepS, this.ceilingS);
    return remainingS <= step * 1.05 ? remainingS : step;
  }

  /** A step was answered after `wallMs`. */
  done(stepS: number, wallMs: number): void {
    const before = this.last;
    this.last = { stepS, wallMs };
    if (before && Math.max(before.stepS, stepS) > 1.25 * Math.min(before.stepS, stepS)) {
      const perSecond = Math.max(0, (wallMs - before.wallMs) / (stepS - before.stepS));
      this.overheadMs = Math.max(0, wallMs - perSecond * stepS);
    }
    const workMs = Math.max(wallMs - this.overheadMs, 0.05 * wallMs, 1);
    // where the overhead is larger than a step should take, let the step grow with it: at most half the time is lost
    const wantedMs = Math.max(WARP_STEP_WALL_MS, Math.min(this.overheadMs, 4 * WARP_STEP_WALL_MS));
    this.stepS = Math.min(this.largest, Math.max(this.smallest, stepS * Math.min(3, Math.max(0.25, wantedMs / workMs))));
    // Pinned at the smallest step, nothing more would be learned about the overhead: try a step of twice the size, at first and now and then.
    if (this.stepS > this.smallest) this.pinned = 0;
    else if (++this.pinned > PROBE_EVERY) {
      this.pinned = 0;
      this.stepS = Math.min(this.largest, 2 * this.smallest);
    }
    this.ceilingS *= 1.02; // the expensive stretch may be over
  }

  /** The backend refused a step as too long (it was rolled back). */
  refused(stepS: number): void {
    this.ceilingS = stepS / 4;
    this.last = null;
  }
}
