import { describe, expect, it } from "vitest";
import { nextWarpStep, WARP_MIN_STEPS, WARP_STEP_WALL_MS } from "./warp";

/** Runs an advance against a backend whose cost is `msPerS` per simulated second; returns the steps. */
function fly(total: number, msPerS: number): { steps: number[]; wall: number[] } {
  const steps: number[] = [], wall: number[] = [];
  let left = total;
  let last: { stepS: number; wallMs: number } | undefined;
  while (left > 0 && steps.length < 10_000) {
    const stepS = nextWarpStep(left, total, last);
    last = { stepS, wallMs: stepS * msPerS };
    steps.push(stepS);
    wall.push(last.wallMs);
    left = stepS === left ? 0 : left - stepS;
  }
  return { steps, wall };
}

describe("step size on the way to a time", () => {
  it("lands exactly on the target, in at least the least number of steps", () => {
    const { steps } = fly(4e7, 0);
    expect(steps.reduce((a, b) => a + b, 0)).toBeCloseTo(4e7, 3);
    expect(steps.length).toBeGreaterThanOrEqual(WARP_MIN_STEPS);
    expect(steps.length).toBeLessThan(2 * WARP_MIN_STEPS);
  });

  it("settles on steps of the wanted wall time when the universe is expensive", () => {
    const { wall } = fly(4e7, 5e-4); // 20 s of computation in all
    const settled = wall.slice(5, -1);
    for (const w of settled) expect(w).toBeCloseTo(WARP_STEP_WALL_MS, 6);
    expect(Math.max(...wall)).toBeLessThanOrEqual(WARP_STEP_WALL_MS * 1.06);
  });

  it("shrinks a step the backend refused as too long, and never leaves a sliver before the target", () => {
    expect(nextWarpStep(1e6, 1e7, { stepS: 4e5, wallMs: 10_000, refused: true })).toBe(1e5);
    expect(nextWarpStep(1.04e5, 1e7, { stepS: 1e5, wallMs: WARP_STEP_WALL_MS })).toBe(1.04e5);
  });
});
