import { describe, expect, it } from "vitest";
import { parseFlybyRoutes } from "../../api/parse";
import type { FlybyRoutesDto } from "../../api/types";
import wire from "../../test/flightWire.json";
import { choiceOf, drawRoute, view } from "./routes";

const survey = parseFlybyRoutes(wire.assist.routes);
const numbers = (path: string) => [...path.matchAll(/-?\d+(\.\d+)?/g)].map((m) => Number(m[0]));

describe("the picture of a route", () => {
  it("is seen from the side from which the origin circles anticlockwise, whatever the plane", () => {
    const tilt = 1.1, ring = Array.from({ length: 40 }, (_, k): [number, number, number] => {
      const a = (2 * Math.PI * k) / 40;
      return [Math.cos(a), Math.sin(a) * Math.cos(tilt), Math.sin(a) * Math.sin(tilt)];
    });
    for (const orbit of [ring, [...ring].reverse()]) {
      const flat = orbit.map(view(orbit));
      for (const p of flat) expect(Math.hypot(...p)).toBeCloseTo(1, 12); // a circle stays one: seen square on
      const turn = flat[0]![0] * flat[1]![1] - flat[0]![1] * flat[1]![0];
      expect(turn).toBeCloseTo(Math.sin((2 * Math.PI) / 40), 12); // anticlockwise
    }
  });

  it("fits the panel, joins the two arcs at the flyby, and marks where the bodies will be", () => {
    const route = survey.routes[0]!, d = drawRoute(survey, route, 480, 300);
    for (const path of [...d.orbits.map((o) => o.path), ...d.arcs.map((a) => a.path)]) {
      numbers(path).forEach((x, k) => {
        expect(x).toBeGreaterThanOrEqual(15.9);
        expect(x).toBeLessThanOrEqual((k % 2 ? 300 : 480) - 15.9);
      });
    }
    expect(d.orbits.map((o) => o.bodyId)).toEqual(["body-earth", route.viaBodyId, "body-mercury"]);
    expect(d.marks.map((m) => m.kind)).toEqual(["origin", "via", "destination"]);
    const [out, on] = d.arcs.map((a) => numbers(a.path));
    expect(out!.slice(-2)).toEqual(on!.slice(0, 2));
    d.marks[1]!.at.forEach((x, k) => expect(out!.slice(-2)[k]).toBeCloseTo(x, 1));
  });

  it("draws the direct way as one arc between two bodies", () => {
    const d = drawRoute(survey, survey.direct!, 480, 300);
    expect(d.arcs).toHaveLength(1);
    expect(d.marks.map((m) => m.kind)).toEqual(["origin", "destination"]);
    expect(d.orbits.map((o) => o.bodyId)).toEqual(["body-earth", "body-mercury"]);
  });

  it("writes a label inwards where the picture has no room outside", () => {
    const wide = drawRoute(survey, survey.routes[0]!, 900, 300), narrow = drawRoute(survey, survey.routes[0]!, 290, 300);
    for (const d of [wide, narrow]) {
      for (const m of d.marks) {
        const far = m.label.x + (m.label.anchor === "start" ? 131 : -131);
        expect(far).toBeGreaterThanOrEqual(0);
        expect(far).toBeLessThanOrEqual(d === wide ? 900 : 290);
      }
    }
  });

  it("keeps labels on the same side a line apart", () => {
    const at = (y: number): [number, number, number] => [1, y, 0];
    const crowded: FlybyRoutesDto = {
      ...survey, orbitsM: Object.fromEntries(Object.keys(survey.orbitsM).map((id) => [id, [[1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0]]])),
    };
    const d = drawRoute(crowded, { ...survey.routes[0]!, pathM: [[at(0), at(0.01)], [at(0.01), at(0.02)]] }, 400, 300);
    const heights = d.marks.map((m) => m.label.y).sort((a, b) => a - b);
    expect(heights[1]! - heights[0]!).toBeGreaterThanOrEqual(13);
    expect(heights[2]! - heights[1]!).toBeGreaterThanOrEqual(13);
  });
});

describe("the choice of a way there", () => {
  it("carries the flyby of a route, none for the direct way, and nothing where there is none", () => {
    const route = survey.routes[1]!;
    expect(choiceOf(survey, 1)).toMatchObject({ departureS: route.departureS, arrivalS: route.arrivalS, opportunity: 1, via: { bodyId: route.viaBodyId, flybyS: route.flybyS } });
    expect(choiceOf(survey, -1)).toMatchObject({ departureS: survey.direct!.departureS, opportunity: -1, via: null });
    expect(choiceOf({ ...survey, direct: null }, -1)).toBeNull();
    expect(choiceOf(survey, 99)).toBeNull();
  });
});
