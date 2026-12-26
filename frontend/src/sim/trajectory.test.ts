import { describe, expect, it } from "vitest";
import type { PositionSample } from "../render/contract";
import { toScenePosition } from "./renderTransform";
import { buildPolylines, buildTimedPolylines, clipSamplesTo, decimate, latestPoints, simplifyByTurn, smoothPath, SMOOTH_TURN_RAD, smoothTimedPolyline, spatialTrailProgress, toSceneSamples } from "./trajectory";

const sample = (i: number, segment = 0, x = i): PositionSample => ({ simulationTimeS: i * 100, positionM: { x: x * 1e9, y: 2e9, z: 3e9 }, segment });
const run = (n: number, segmentAt: number[] = []): PositionSample[] =>
  Array.from({ length: n }, (_, i) => sample(i, segmentAt.filter((s) => i >= s).length));

describe("trajectory.ts", () => {
  it("trajectory.ts converts SI samples with toScenePosition", () => {
    const t = { metersPerUnit: 1e9 };
    const samples = [sample(0), sample(1)];
    expect(toSceneSamples(samples, t)).toEqual(samples.map((s) => toScenePosition(s.positionM, t)));
    // the physics x-y plane is the ground plane: y -> -z, z -> up
    expect(toSceneSamples([sample(0)], t)[0]).toEqual([0, 3, -2]);
  });

  it("decimate keeps segment boundaries, first and last points and at most maxPoints", () => {
    const samples = run(10_000, [3000, 7000]);
    const out = decimate(samples, 500);
    expect(out.length).toBeLessThanOrEqual(500);
    const times = new Set(out.map((s) => s.simulationTimeS));
    for (const i of [0, 2999, 3000, 6999, 7000, 9999]) expect(times.has(i * 100)).toBe(true);
    expect(out.map((s) => s.simulationTimeS)).toEqual([...out.map((s) => s.simulationTimeS)].sort((a, b) => a - b));
    expect(out.map((s) => s.segment)).toEqual([...out.map((s) => s.segment)].sort((a, b) => a - b));
  });

  it("decimate never invents points and leaves short input alone", () => {
    const samples = run(40);
    expect(decimate(samples, 5000)).toEqual(samples);
    expect(decimate(samples, 5000)).not.toBe(samples);
    const out = decimate(run(1000), 100);
    const original = new Set(run(1000).map((s) => s.simulationTimeS));
    expect(out.every((s) => original.has(s.simulationTimeS))).toBe(true);
  });

  it("decimate copes with more segment boundaries than the budget", () => {
    const many = run(2000, Array.from({ length: 999 }, (_, i) => (i + 1) * 2));
    const out = decimate(many, 50);
    expect(out.length).toBeLessThanOrEqual(50);
    expect(out[0]).toBe(many[0]);
    expect(out[out.length - 1]).toBe(many[1999]);
  });

  it("TrajectoryLayer splits polylines at segment changes", () => {
    const lines = buildPolylines(run(10, [4, 7]), { metersPerUnit: 1e9 });
    expect(lines.map((l) => l.length)).toEqual([4, 3, 3]);
    // nothing connects the last point of one piece to the first of the next
    expect(lines[0]![3]).toEqual(toScenePosition({ x: 3e9, y: 2e9, z: 3e9 }, { metersPerUnit: 1e9 }));
    expect(lines[1]![0]).toEqual(toScenePosition({ x: 4e9, y: 2e9, z: 3e9 }, { metersPerUnit: 1e9 }));
  });

  it("retains backend sample times without changing recorded geometry", () => {
    const lines = buildTimedPolylines(run(6, [3]), { metersPerUnit: 1e9 });
    expect(lines.map((line) => line.simulationTimesS)).toEqual([[0, 100, 200], [300, 400, 500]]);
    expect(lines.map((line) => line.points)).toEqual(buildPolylines(run(6, [3]), { metersPerUnit: 1e9 }));
  });

  it("fades by cumulative space along the curve, ending bright at its current endpoint", () => {
    const progress = spatialTrailProgress([[0, 0, 0], [1, 0, 0], [1, 3, 0]]);
    expect(progress).toEqual([0, 0.25, 1]);
    expect(spatialTrailProgress([[4, 2, 1]])).toEqual([1]);
  });

  it("smooths the displayed path between recorded samples while preserving endpoints and time order", () => {
    const recorded = buildTimedPolylines(run(5), { metersPerUnit: 1e9 })[0]!;
    const smooth = smoothTimedPolyline(recorded);
    expect(smooth.points.length).toBeGreaterThan(recorded.points.length);
    expect(smooth.points[0]).toEqual(recorded.points[0]);
    expect(smooth.points[smooth.points.length - 1]).toEqual(recorded.points[recorded.points.length - 1]);
    expect(smooth.simulationTimesS[0]).toBe(recorded.simulationTimesS[0]);
    expect(smooth.simulationTimesS[smooth.simulationTimesS.length - 1]).toBe(recorded.simulationTimesS[recorded.simulationTimesS.length - 1]);
    expect(smooth.simulationTimesS).toEqual([...smooth.simulationTimesS].sort((a, b) => a - b));
    expect(smooth.points.some((point, i) => i > 0 && i < smooth.points.length - 1
      && !recorded.points.some((original) => original.every((value, axis) => value === point[axis])))).toBe(true);
  });

  it("keeps rendered curve density bounded for long recorded histories", () => {
    const recorded = buildTimedPolylines(run(5000), { metersPerUnit: 1e9 })[0]!;
    const smooth = smoothTimedPolyline(recorded);
    expect(smooth.points.length).toBeLessThanOrEqual(10_000);
    expect(smooth.points[0]).toEqual(recorded.points[0]);
    expect(smooth.points[smooth.points.length - 1]).toEqual(recorded.points[recorded.points.length - 1]);
  });

  it("draws a trail with points where it turns, not where it was sampled, and the drawn curve does not move", () => {
    // 4,000 samples of an orbit of radius 1 (a trail is capped at that many), and of a stretch of 2 degrees of a much larger one
    const arc = (radius: number, angle: number, n: number) => ({
      points: Array.from({ length: n }, (_, i): [number, number, number] => [radius * Math.cos((angle * i) / (n - 1)), radius * Math.sin((angle * i) / (n - 1)), 0]),
      simulationTimesS: Array.from({ length: n }, (_, i) => i),
    });
    const orbit = simplifyByTurn(arc(1, 1.9 * Math.PI, 4000));
    expect(orbit.points.length).toBeLessThan(150);
    const drawn = smoothTimedPolyline(orbit, SMOOTH_TURN_RAD);
    expect(drawn.points.length).toBeLessThan(700);
    // Nothing may be seen to move: an orbit drawn 500 px in radius stays within a tenth of a pixel of the circle (1/5,000 of the radius),
    // its two ends included, where the spline has no neighbour to lean on and is at its worst.
    const tenthOfAPixel = 0.1 / 500;
    for (let i = 1; i < drawn.points.length; i++) {
      const [a, b] = [drawn.points[i - 1]!, drawn.points[i]!];
      expect(Math.abs(Math.hypot(...a) - 1)).toBeLessThan(tenthOfAPixel);
      expect(Math.abs(Math.hypot((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) - 1)).toBeLessThan(tenthOfAPixel);
    }
    expect(simplifyByTurn(arc(30, Math.PI / 90, 4000)).points.length).toBeLessThanOrEqual(3);
  });

  it("simplifying keeps both ends exactly, the times of the kept points, and every sharp corner", () => {
    const line = { points: [[0, 0, 0], [1, 0, 0], [2, 0, 0], [2, 0, 0], [2, 1, 0], [2, 2, 0]] as [number, number, number][], simulationTimesS: [0, 1, 2, 3, 4, 5] };
    const s = simplifyByTurn(line);
    expect(s.points[0]).toEqual([0, 0, 0]);
    expect(s.points[s.points.length - 1]).toEqual([2, 2, 0]);
    expect(s.points.some((p) => p[0] === 2 && p[1] === 0)).toBe(true);
    expect(s.simulationTimesS[0]).toBe(0);
    expect(s.simulationTimesS[s.simulationTimesS.length - 1]).toBe(5);
    expect(s.simulationTimesS).toHaveLength(s.points.length);
    expect(simplifyByTurn({ points: [[0, 0, 0], [1, 1, 1]], simulationTimesS: [0, 1] }).points).toHaveLength(2);
  });

  it("a low orbit recorded every 33 degrees is drawn round, not as chords through the planet, and passes through every recorded point", () => {
    const recorded = Array.from({ length: 12 }, (_, i): [number, number, number] => [Math.cos((i * 33 * Math.PI) / 180), Math.sin((i * 33 * Math.PI) / 180), 0]);
    const lowest = (line: [number, number, number][]) => Math.min(...line.slice(1).map((b, i) => Math.hypot((line[i]![0] + b[0]) / 2, (line[i]![1] + b[1]) / 2)));
    const surface = 6371 / (6371 + 185); // seen from the centre, for an orbit at 185 km
    expect(lowest(recorded)).toBeLessThan(surface);
    const drawn = smoothPath(recorded);
    expect(lowest(drawn.slice(8, -8))).toBeGreaterThan(0.5 * (1 + surface)); // the two end stretches have a neighbour on one side only
    expect(lowest(drawn)).toBeGreaterThan(surface);
    for (const p of recorded) expect(Math.min(...drawn.map((q) => Math.hypot(q[0] - p[0], q[1] - p[1])))).toBeLessThan(1e-12);
  });

  it("a long live trail keeps its newest part", () => {
    const line = { points: Array.from({ length: 10 }, (_, i): [number, number, number] => [i, 0, 0]), simulationTimesS: Array.from({ length: 10 }, (_, i) => i) };
    expect(latestPoints(line, 3).simulationTimesS).toEqual([7, 8, 9]);
    expect(latestPoints(line, 20)).toBe(line);
  });

  it("keeps an unevenly sampled curved path finite and smooth", () => {
    const smooth = smoothTimedPolyline({
      points: [[0, 0, 0], [0.1, 4, 0], [5, 4, 0], [5.2, 0, 0]],
      simulationTimesS: [0, 1, 2, 3],
    });
    expect(smooth.points.every((point) => point.every(Number.isFinite))).toBe(true);
    expect(smooth.points[0]).toEqual([0, 0, 0]);
    expect(smooth.points[smooth.points.length - 1]).toEqual([5.2, 0, 0]);
  });

  it("an empty or single-sample trajectory yields no drawable line", () => {
    expect(buildPolylines([], { metersPerUnit: 1 })).toEqual([]);
    expect(buildPolylines([sample(0)], { metersPerUnit: 1 }).filter((l) => l.length >= 2)).toEqual([]);
  });
});

describe("clipSamplesTo (the live trail never shows committed history the screen has not reached)", () => {
  it("keeps samples at or before the cut, in order, and drops later ones", () => {
    const samples = [0, 1, 2, 3, 4].map((i) => sample(i));
    expect(clipSamplesTo(samples, 250).map((s) => s.simulationTimeS)).toEqual([0, 100, 200]);
    expect(clipSamplesTo(samples, 300).map((s) => s.simulationTimeS)).toEqual([0, 100, 200, 300]);
    expect(clipSamplesTo(samples, -1)).toEqual([]);
  });
  it("does not change the recorded path itself: the kept samples are the same objects (history is preserved)", () => {
    const samples = [0, 1, 2].map((i) => sample(i));
    const kept = clipSamplesTo(samples, 100);
    expect(kept[0]).toBe(samples[0]);
    expect(kept[1]).toBe(samples[1]);
    expect(samples).toHaveLength(3);
  });
});
