import { describe, expect, it } from "vitest";
import { WARP_MIN_STEPS, WARP_STEP_WALL_MS, WarpPace } from "./warp";

/** Runs an advance where a step costs `overhead(n)` ms whatever its size plus `msPerS` per simulated second; `limitMs`: longer ones are refused. */
function fly(total: number, msPerS: number, overhead: (n: number) => number = () => 0, limitMs = Infinity) {
  const pace = new WarpPace(total);
  const steps: number[] = [], wall: number[] = [];
  let left = total, refused = 0;
  while (left > 0 && steps.length + refused < 5_000) {
    const stepS = pace.next(left);
    const cost = stepS * msPerS + overhead(steps.length);
    if (cost > limitMs) {
      refused += 1;
      pace.refused(stepS);
      continue;
    }
    pace.done(stepS, cost);
    steps.push(stepS);
    wall.push(cost);
    left = stepS === left ? 0 : left - stepS;
  }
  return { steps, wall, refused, seconds: wall.reduce((a, b) => a + b, 0) / 1000 };
}

describe("step size on the way to a time", () => {
  it("lands exactly on the target, in at least the least number of steps", () => {
    const { steps } = fly(4e7, 0);
    expect(steps.reduce((a, b) => a + b, 0)).toBeCloseTo(4e7, 3);
    expect(steps.length).toBeGreaterThanOrEqual(WARP_MIN_STEPS);
    expect(steps.length).toBeLessThan(2 * WARP_MIN_STEPS);
  });

  it("settles on steps of the wanted wall time when the universe is expensive", () => {
    const { wall } = fly(4e7, 1e-3); // 40 s of computation in all
    const settled = wall.slice(5, -1);
    for (const w of settled) expect(w).toBeCloseTo(WARP_STEP_WALL_MS, 6);
  });

  it("does not shrink towards nothing when the time goes into a slow screen or network rather than into the step", () => {
    // Seen in a browser that drew less than one frame per second: 2 days per step became 0.000 days and the advance never arrived.
    for (const cost of [400, 1500, 4000]) {
      const { steps, seconds } = fly(3.6e7, 0, () => cost);
      expect(steps.length).toBeLessThan(2 * WARP_MIN_STEPS);
      expect(seconds).toBeLessThan((2 * WARP_MIN_STEPS * cost) / 1000);
    }
    // the same with a jittery delay on top of real work (30 s of it): at worst a few times the work
    const jitter = (n: number) => [100, 900, 300, 1500, 200, 700][n % 6]!;
    expect(fly(3.6e7, 8.3e-4, jitter).seconds).toBeLessThan(180);
  });

  it("asks for less after a step was refused as too long, does not run into the limit again and again, and still arrives", () => {
    const { steps, refused } = fly(1e7, 2, () => 0, 10_000); // no step above 5,000 s is accepted
    expect(steps.reduce((a, b) => a + b, 0)).toBeCloseTo(1e7, 2);
    expect(refused).toBeLessThan(steps.length / 20 + 5);
  });

  it("never leaves a sliver before the target", () => {
    const pace = new WarpPace(1e7);
    const step = pace.next(1e7);
    expect(pace.next(step * 1.04)).toBe(step * 1.04);
  });
});
