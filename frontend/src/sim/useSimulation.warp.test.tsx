// "Advance to a time": bounded steps through the same queue, ending exactly on the target, stopped by Pause, a halt or a failure.
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiClient } from "../api/client";
import { ApiError } from "../api/errors";
import { diagnostics, earth, fakeClient, state, stepResponse, sun } from "../test/fixtures";
import { halt } from "../test/flightFixtures";
import { useSimulation } from "./useSimulation";

const opts = { tickMs: 100, healthPollMs: 1_000_000 };

/** A backend with a clock. `cost(dt)`: how many ms a step takes; it may throw instead. */
function backend(startS = 0, cost: (dt: number, n: number) => number = () => 5) {
  let t = startS, n = 0;
  const steps: number[] = [];
  const client = fakeClient({
    getState: async () => ({ ...state([sun, earth]), simulationTimeS: t }),
    step: async (dt: number) => {
      const ms = cost(dt, n++);
      await new Promise((r) => setTimeout(r, ms));
      t += dt;
      steps.push(dt);
      return { ...stepResponse([sun, earth], t), diagnostics };
    },
  } as Partial<ApiClient>);
  return { client, steps, now: () => t };
}

async function advance(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("useSimulation: advance to a time", () => {
  it("arrives exactly on the target, says that it is under way, and is paused afterwards", async () => {
    const b = backend(500);
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    let outcome: string | undefined;
    act(() => { void result.current.runTo(1_000_500, "the departure").then((r) => { outcome = r; }); });
    await advance(200);
    expect(result.current.warp).toEqual({ targetS: 1_000_500, startS: 500, label: "the departure" });
    expect(result.current.playing).toBe(true); // everything that must not happen while the simulation moves stays off
    await advance(10_000);
    expect(outcome).toBe("arrived");
    expect(b.now()).toBeCloseTo(1_000_500, 6);
    expect(result.current.sim!.simulationTimeS).toBeCloseTo(1_000_500, 6);
    expect(result.current.warp).toBeNull();
    expect(result.current.playing).toBe(false);
  });

  it("the picture arrives too: it is not frozen a step short of the moment that was asked for", async () => {
    const b = backend(500);
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    act(() => { void result.current.runTo(1_000_500, "the departure"); });
    await advance(10_000);
    const motion = result.current.motion;
    expect(motion.displayTime(performance.now() + 60_000)).toBeCloseTo(1_000_500, 6); // (the picture's clock is not a fake timer)
    expect(motion.heldFrameWallMs).toBeNull();
  });

  it("a target that has passed is reached already: no step is asked for", async () => {
    const b = backend(500);
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    let outcome: string | undefined;
    await act(async () => { outcome = await result.current.runTo(400, "x"); });
    expect(outcome).toBe("arrived");
    expect(b.steps).toEqual([]);
  });

  it("Pause stops it: the step in flight finishes, no other is asked for", async () => {
    const b = backend(0, () => 100);
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    let outcome: string | undefined;
    act(() => { void result.current.runTo(1e7, "x").then((r) => { outcome = r; }); });
    await advance(350);
    act(() => result.current.pause());
    const asked = b.steps.length;
    await advance(5_000);
    expect(outcome).toBe("stopped");
    expect(b.steps.length).toBeLessThanOrEqual(asked + 1);
    expect(result.current.playing).toBe(false);
    expect(result.current.sim!.simulationTimeS).toBe(b.now()); // what is shown is where the backend is
  });

  it("stops at a collision", async () => {
    const b = backend(0);
    const step = b.client.step;
    let n = 0;
    b.client.step = async (dt: number) => ({ ...(await step(dt)), ...(++n === 3 ? { halt } : {}) });
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    let outcome: string | undefined;
    act(() => { void result.current.runTo(1e7, "x").then((r) => { outcome = r; }); });
    await advance(20_000);
    expect(outcome).toBe("stopped");
    expect(n).toBe(3);
    expect(result.current.sim!.halt).toBeTruthy();
  });

  it("tries again with a smaller step when the backend refuses one as too long, without reporting an error", async () => {
    const refused: number[] = [];
    const b = backend(0, (dt) => {
      if (dt > 1e5) { refused.push(dt); throw new ApiError("http", "step exceeded its 10 s wall-clock budget", 503, "step_timeout"); }
      return 5;
    });
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    let outcome: string | undefined;
    act(() => { void result.current.runTo(3e6, "x").then((r) => { outcome = r; }); });
    await advance(60_000);
    expect(refused.length).toBeGreaterThan(0);
    expect(outcome).toBe("arrived");
    expect(result.current.actionError).toBeNull();
  });

  it("a failure ends it and is shown", async () => {
    const b = backend(0, (_dt, n) => { if (n === 2) throw new ApiError("http", "the simulation failed", 500); return 5; });
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    let outcome: string | undefined;
    act(() => { void result.current.runTo(3e6, "x").then((r) => { outcome = r; }); });
    await advance(10_000);
    expect(outcome).toBe("failed");
    expect(result.current.actionError).toMatch(/the simulation failed/);
    expect(result.current.playing).toBe(false);
  });

  it("Play takes over from it, and it takes over from Play", async () => {
    const b = backend(0, () => 20);
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    act(() => result.current.play());
    await advance(500);
    let outcome: string | undefined;
    act(() => { void result.current.runTo(b.now() + 5e6, "x").then((r) => { outcome = r; }); });
    await advance(300);
    expect(result.current.warp).not.toBeNull();
    act(() => result.current.play());
    await advance(300);
    expect(outcome).toBe("stopped");
    expect(result.current.warp).toBeNull();
    expect(result.current.playing).toBe(true);
    act(() => result.current.pause());
  });

  it("asked for during Play, it still ends exactly on the target (Play is ahead of the screen)", async () => {
    const b = backend(0, () => 20);
    const { result } = renderHook(() => useSimulation(b.client, opts));
    await advance(0);
    act(() => result.current.play());
    await advance(1_050);
    expect(b.now()).toBeGreaterThan(result.current.sim!.simulationTimeS); // the look-ahead
    const target = b.now() + 1234.5;
    act(() => { void result.current.runTo(target, "x"); });
    await advance(20_000);
    expect(b.now()).toBeCloseTo(target, 6);
    expect(result.current.sim!.simulationTimeS).toBeCloseTo(target, 6);
  });
});
