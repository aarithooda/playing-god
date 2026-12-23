import { describe, expect, it } from "vitest";
import { earth, mergerEvent, stepResponse, sun } from "../../test/fixtures";
import { toSimulationView } from "../viewModel";
import type { ContactFrameDto, SimulationEventDto } from "../../api/types";
import { contactSamples, cutIdsOf, toMotionSample } from "./feed";
import { MotionBuffer } from "./MotionBuffer";

describe("feeding the motion buffer", () => {
  it("carries time, mass, position, velocity and the named primary of every body, in SI", () => {
    const view = toSimulationView(stepResponse([sun, { ...earth, primaryId: sun.id }], 123));
    const sample = toMotionSample(view);
    expect(sample.t).toBe(123);
    expect(sample.cut).toBeUndefined();
    expect(sample.bodies.map((b) => b.id)).toEqual([sun.id, earth.id]);
    expect(sample.bodies[1]).toEqual({ id: earth.id, massKg: earth.massKg, p: [1.496e11, 0, 0], v: [0, 29780, 0], primaryId: sun.id });
  });

  it("marks every body a step's events name (survivor, absorbed, result) as discontinuous", () => {
    expect([...cutIdsOf([mergerEvent])].sort()).toEqual([earth.id, sun.id].sort());
    const view = toSimulationView(stepResponse([sun], 5));
    expect([...toMotionSample(view, [mergerEvent]).cut!].sort()).toEqual([earth.id, sun.id].sort());
    expect(cutIdsOf([])).toEqual(new Set());
  });
});

describe("a step that resolved an impact is drawn as approach, touch, aftermath (D-072)", () => {
  // the impactor (b) flies at 10 m/s along x into the planet (a), which itself moves at 5 m/s along y; touch at t = 60 of a 100 s step
  const point = (id: string, x: number, y: number, vx: number, vy: number) => ({ id, massKg: id === "a" ? 1000 : 1, positionM: { x, y, z: 0 }, velocityMPerS: { x: vx, y: vy, z: 0 } });
  const frame: ContactFrameDto = {
    eventIds: ["col-1"], contactTimeS: 60, before: [point("a", 0, 300, 0, 5), point("b", 100, 300, -10, 5)],
    resolvedTimeS: 60.5, after: [point("a", 0, 302.5, 0, 5), point("f", 110, 302.5, 20, 5)],
  };
  const collision = { ...mergerEvent, id: "col-1", type: "collision", bodyIds: ["a", "b"], survivingBodyIds: ["a"], createdBodyIds: ["f"], removedBodyIds: ["b"] } as unknown as SimulationEventDto;
  const dto = (id: string, x: number, y: number, vx: number, vy: number) => ({ ...earth, ...point(id, x, y, vx, vy) });
  const start = toSimulationView(stepResponse([dto("a", 0, 0, 0, 5), dto("b", 700, 0, -10, 5)], 0));
  const end = toSimulationView(stepResponse([dto("a", 0, 500, 0, 5), dto("f", 900, 500, 20, 5)], 100));

  function buffer() {
    const { via, covered } = contactSamples(end, [collision], [frame], 0);
    expect(via.map((s) => s.t)).toEqual([60, 60.5]);
    expect([...covered]).toEqual(["col-1"]);
    const buf = new MotionBuffer();
    buf.push(toMotionSample(start), { wallMs: 0, flush: true });
    buf.push(toMotionSample(end, []), { wallMs: 0, playing: true, intervalS: 1, via });
    return buf;
  }

  it("the impactor flies to the touch, then is gone; its debris exists only from the touch on; the planet never jumps", () => {
    const buf = buffer();
    let last = -Infinity;
    for (let ms = 0; ms <= 1100; ms += 5) {
      const { timeS, positions } = buf.sample(ms)!;
      expect(timeS).toBeGreaterThanOrEqual(last);
      last = timeS;
      const planet = positions.get("a")!;
      expect(Math.abs(planet[1] - 5 * timeS)).toBeLessThan(3); // half a second of its own motion at most: the resolution of the impact
      if (timeS <= 60) {
        expect(positions.get("b")![0]).toBeCloseTo(700 - 10 * timeS, 3);
        expect(positions.has("f")).toBe(false);
      } else if (timeS >= 60.5) {
        expect(positions.has("b")).toBe(false);
        expect(positions.get("f")![0]).toBeCloseTo(110 + 20 * (timeS - 60.5), 3);
      }
    }
    expect(last).toBe(100);
  });

  it("takes as long to show as any other step", () => {
    const buf = buffer();
    expect(buf.sample(500)!.timeS).toBeGreaterThan(40);
    expect(buf.sample(500)!.timeS).toBeLessThan(60);
  });

  it("keeps the ids of removed bodies known while they can still be on screen", () => {
    expect(buffer().bufferedIds()).toEqual(new Set(["a", "b", "f"]));
  });

  it("ignores a frame outside the step, and then the event's bodies are discontinuous as before", () => {
    expect(contactSamples(end, [collision], [{ ...frame, contactTimeS: 0 }], 0)).toEqual({ via: [], covered: new Set() });
    expect(contactSamples(end, [collision], undefined, 0).via).toEqual([]);
  });
});
