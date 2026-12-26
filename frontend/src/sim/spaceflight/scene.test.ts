import { describe, expect, it } from "vitest";
import type { MissionTrajectoryDto, TransferPlanDto } from "../../api/types";
import { craft, leoOrbit, mission, plan, spacecraftBlock } from "../../test/flightFixtures";
import { earth } from "../../test/fixtures";
import type { PlannedTrajectoryInput } from "../../render/contract";
import type { HistoryCache } from "../history/historyModel";
import { toBodyView } from "../viewModel";
import { parseMission, parseMissionTrajectory } from "../../api/parse";
import wire from "../../test/flightWire.json";
import { buildSpaceflightScene } from "./useSpaceflight";

const moon = { ...earth, id: "body-moon", name: "Moon", massKg: 7.35e22, radiusM: 1.7374e6, positionM: { x: earth.positionM.x + 3.844e8, y: 0, z: 0 } };
const views = (...bodies: Parameters<typeof toBodyView>[0][]) => bodies.map(toBodyView);

/** The first piece of a planned path about a body, and the marked place of one kind. */
const leg = (p: PlannedTrajectoryInput, frame: string) => p.legs.find((x) => x.frameBodyId === frame)?.points ?? [];
const place = (p: PlannedTrajectoryInput, when: string) => p.places.find((x) => x.when === when) ?? null;

const trajectory: MissionTrajectoryDto = {
  missionId: "msn-1", planRevision: 1, primaryM: null, viaM: null,
  timesS: [0, 100000, 200000, 348980, 360000],
  originM: [[0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]],
  destinationM: [[3.8e8, 0, 0], [3.7e8, 9e7, 0], [3.4e8, 1.7e8, 0], [2.7e8, 2.7e8, 0], [2.6e8, 2.8e8, 0]],
  spacecraftM: [[6.7e6, 0, 0], [1.2e8, 9e7, 0], [2.2e8, 1.9e8, 0], [2.7e8, 2.718e8, 0], [2.6e8, 2.818e8, 0]],
};

function history(): HistoryCache {
  // twelve samples of a 400 km orbit about Earth, 20 degrees apart
  const samples = Array.from({ length: 12 }, (_, k) => {
    const a = (k * 20 * Math.PI) / 180;
    return { index: k, simulationTimeS: k * 300, segment: 0,
      positionsM: { [earth.id]: [earth.positionM.x, 0, 0] as [number, number, number], "craft-111111111111": [earth.positionM.x + 6.771e6 * Math.cos(a), 6.771e6 * Math.sin(a), 0] as [number, number, number] } };
  });
  return { universeId: "u", generation: 1, mode: "grid", sampleIntervalS: 300, samples, bodies: {}, nextIndex: 12, droppedBefore: 0, truncated: false, gaps: [], clientTrimmed: false };
}

describe("buildSpaceflightScene: what the canvas is given for spacecraft", () => {
  it("is nothing for a universe without spacecraft or plans", () => {
    expect(buildSpaceflightScene(views(earth), [], {}, null, true, 0)).toBeUndefined();
  });

  it("gives every spacecraft its osculating orbit and its flown path about the body it orbits", () => {
    const scene = buildSpaceflightScene(views(earth, craft()), [], {}, history(), true, 3300)!;
    expect(scene.plans).toEqual([]);
    const [c] = scene.craft;
    expect(c!.frameBodyId).toBe(earth.id);
    expect(c!.orbit).toHaveLength(181);
    expect(Math.hypot(...c!.orbit[0]!)).toBeCloseTo(6.771e6, 0);
    expect(c!.recorded).toHaveLength(1);
    expect(c!.recorded[0]!.frameBodyId).toBe(earth.id);
    expect(c!.recorded[0]!.points).toHaveLength(12);
  });

  it("draws no flown path when paths are switched off, and still the orbit", () => {
    const scene = buildSpaceflightScene(views(earth, craft()), [], {}, history(), false, 0)!;
    expect(scene.craft[0]!.recorded).toEqual([]);
    expect(scene.craft[0]!.orbit.length).toBeGreaterThan(0);
  });

  it("inside another body's sphere of influence the earlier leg stays drawn about the body it was flown around", () => {
    const atMoon = { ...leoOrbit, referenceBodyId: moon.id, referenceBodyName: "Moon", sphereOfInfluenceM: 6.6e7 };
    const lunar = craft({ spacecraft: spacecraftBlock({ orbit: atMoon, homeBodyId: earth.id }) });
    const h = history();
    for (const s of h.samples) s.positionsM[moon.id] = [earth.positionM.x + 3.844e8, 0, 0]; // the Moon is far from every recorded sample
    const scene = buildSpaceflightScene(views(earth, moon, lunar), [], {}, h, true, 0)!;
    expect(scene.craft[0]!.frameBodyId).toBe(moon.id);
    expect(scene.craft[0]!.recorded.map((p) => p.frameBodyId)).toEqual([earth.id]); // nothing was flown inside the Moon's sphere yet
  });

  it("a mission's planned trajectory is drawn only while it is a current plan, and only its part still ahead once committed", () => {
    const bodies = views(earth, moon, craft());
    const proposed = mission({ status: "planned", plan: { ...plan, originBodyId: earth.id, destinationBodyId: moon.id }, planRevision: 1 });
    const key = { "msn-1:1": trajectory };
    const scene = buildSpaceflightScene(bodies, [proposed], key, null, true, 0)!;
    expect(scene.plans).toHaveLength(1);
    const p = scene.plans[0]!;
    expect(p.committed).toBe(false);
    expect(leg(p, earth.id)).toHaveLength(4); // up to the arrival
    expect(p.places).toEqual([{ when: "arrival", label: "Moon at arrival", frameBodyId: earth.id, position: [2.7e8, 2.7e8, 0] }]);
    expect(p.nodes.map((n) => [n.label, n.frameBodyId])).toEqual([["Departure burn", earth.id], ["Insertion burn", moon.id]]);
    expect(leg(p, moon.id).length).toBeGreaterThan(0);

    const flying = { ...proposed, committed: true, status: "in_progress" as const };
    const later = buildSpaceflightScene(bodies, [flying], key, null, true, 150000)!.plans[0]!;
    expect(leg(later, earth.id)).toHaveLength(2); // t = 200000 and the arrival
    expect(later.nodes.map((n) => n.label)).toEqual(["Insertion burn"]); // the departure is behind

    for (const status of ["draft", "completed", "failed", "unsupported"] as const) {
      expect(buildSpaceflightScene(bodies, [{ ...proposed, status }], key, null, true, 0)!.plans).toEqual([]);
    }
    expect(buildSpaceflightScene(bodies, [proposed], {}, null, true, 0)!.plans).toEqual([]); // its samples have not arrived yet
  });

  it("the way home is a path about Earth from the departure on, and one about the Moon only near the Moon", () => {
    const real = parseMission(wire.homeward.planned), p = real.plan!;
    const moonView = { ...earth, id: "body-moon", name: "Moon", radiusM: 1.7374e6 };
    const bodies = views({ ...earth, id: "body-earth" }, moonView, craft({ id: "craft-eagle", name: "Eagle" }));
    const path = wire.homeward.trajectory as unknown as MissionTrajectoryDto;
    const one = buildSpaceflightScene(bodies, [real], { [`${real.id}:${real.planRevision}`]: path }, null, true, 0)!.plans[0]!;
    const far = (points: readonly (readonly number[])[]) => points.map((q) => Math.hypot(...q));
    const down = leg(one, "body-earth");
    expect(down).toHaveLength(path.timesS.filter((t) => t >= p.departure.epochS).length);
    expect(far(down)[0]! / 1e6).toBeGreaterThan(350); // it begins at the Moon's distance ...
    expect(Math.min(...far(down)) / 1e6).toBeCloseTo(6.771, 2); // ... and ends 400 km above Earth
    expect(Math.max(...far(leg(one, "body-moon")))).toBeLessThanOrEqual(0.5 * p.departure.sphereOfInfluenceM!);
    expect(place(one, "arrival")).toBeNull(); // Earth is where it is
    // the Moon will be somewhere else when it leaves: that place is marked until then
    const gone = place(one, "departure")!;
    expect([gone.label, gone.frameBodyId]).toEqual(["Moon at departure", "body-earth"]);
    expect(Math.hypot(...gone.position) / 1e6).toBeGreaterThan(350);
    expect(Math.hypot(...gone.position.map((x, k) => x - down[0]![k]!)) / 1e3).toBeLessThan(1850); // the spacecraft is in orbit about it there
    const left = buildSpaceflightScene(bodies, [{ ...real, committed: true, status: "in_progress" }], { [`${real.id}:${real.planRevision}`]: path }, null, true, p.departure.epochS + 1)!.plans[0]!;
    expect(place(left, "departure")).toBeNull();
    expect(one.nodes.map((n) => [n.label, n.frameBodyId])).toEqual([["Departure burn", "body-moon"], ["Insertion burn", "body-earth"]]);
  });

  // The recorded flight from Earth past Venus to Mercury.
  const assist = () => {
    const real = parseMission(wire.assist.planned), p = real.plan! as TransferPlanDto;
    const body = (id: string, name: string) => ({ ...earth, id, name });
    const bodies = views(body("body-sun", "Sun"), body("body-earth", "Earth"), body("body-venus", "Venus"), body("body-mercury", "Mercury"), craft({ id: "craft-mariner", name: "Mariner" }));
    const path = parseMissionTrajectory(wire.assist.trajectory);
    const drawn = (nowS: number, committed = false) => buildSpaceflightScene(bodies, [{ ...real, committed }], { [`${real.id}:${real.planRevision}`]: path }, null, true, nowS)!.plans[0]!;
    return { p, path, drawn };
  };
  const AU = 1.495978707e11;

  it("a flight past Venus is an arc about the Sun, with a piece about each planet it comes near", () => {
    const { p, drawn } = assist();
    const one = drawn(0);
    expect([...new Set(one.legs.map((l) => l.frameBodyId))]).toEqual(["body-earth", "body-sun", "body-venus", "body-mercury"]);
    const arcs = one.legs.filter((l) => l.frameBodyId === "body-sun").map((l) => l.points.map((q) => Math.hypot(...q) / AU));
    expect(arcs).toHaveLength(2); // to Venus, and on from there
    expect(arcs[0]![0]).toBeCloseTo(1, 1); // Earth's distance from the Sun ...
    expect(arcs[0]![arcs[0]!.length - 1]).toBeCloseTo(0.72, 1); // ... Venus's ...
    expect(arcs[1]![0]).toBeCloseTo(0.72, 1);
    expect(arcs[1]![arcs[1]!.length - 1]).toBeGreaterThan(0.3); // ... and Mercury's, between 0.307 and 0.467
    expect(arcs[1]![arcs[1]!.length - 1]).toBeLessThan(0.47);
    expect(Math.max(...leg(one, "body-venus").map((q) => Math.hypot(...q)))).toBeLessThanOrEqual(0.5 * p.flyby!.sphereOfInfluenceM);
    expect(Math.min(...leg(one, "body-venus").map((q) => Math.hypot(...q)))).toBeCloseTo(p.flyby!.periapsisRadiusM, -4.5);
  });

  it("marks where Venus will be at the flyby and Mercury at the arrival, and the closest approach beside Venus", () => {
    const { p, drawn } = assist();
    const one = drawn(0);
    expect(one.places.map((x) => [x.when, x.label, x.frameBodyId])).toEqual([["flyby", "Venus at the flyby", "body-sun"], ["arrival", "Mercury at arrival", "body-sun"]]);
    expect(one.nodes.map((n) => [n.label, n.frameBodyId])).toEqual([["Departure burn", "body-earth"], ["Closest approach", "body-venus"], ["Insertion burn", "body-mercury"]]);
    expect(Math.hypot(...one.nodes[1]!.position)).toBeCloseTo(p.flyby!.periapsisRadiusM, -4.5);
    // behind Venus only the way on to Mercury is still a plan
    const later = drawn(p.flyby!.epochS + 86400, true);
    expect(later.places.map((x) => x.when)).toEqual(["arrival"]);
    expect(later.nodes.map((n) => n.label)).toEqual(["Insertion burn"]);
    expect(later.legs.filter((l) => l.frameBodyId === "body-sun")).toHaveLength(1);
    expect(leg(later, "body-earth")).toEqual([]);
  });

  it("a plan recorded without the primary's path is still drawn about its origin", () => {
    const real = parseMission(wire.assist.planned);
    const bodies = views({ ...earth, id: "body-sun" }, { ...earth, id: "body-earth" }, { ...earth, id: "body-mercury", name: "Mercury" }, craft({ id: "craft-mariner" }));
    const old = { ...parseMissionTrajectory(wire.assist.trajectory), primaryM: null, viaM: null };
    const one = buildSpaceflightScene(bodies, [real], { [`${real.id}:${real.planRevision}`]: old }, null, true, 0)!.plans[0]!;
    expect(one.legs[0]!.frameBodyId).toBe("body-earth");
    expect(place(one, "arrival")!.frameBodyId).toBe("body-earth");
  });

  it("a rendezvous is drawn about the body both spacecraft orbit, from the departure to the arrival and at most one revolution of it", () => {
    const real = parseMission(wire.rendezvous.planned), p = real.plan!;
    const chaser = craft({ id: "craft-chaser", name: "Chaser" }), station = craft({ id: "craft-station", name: "Station" });
    const bodies = views({ ...earth, id: "body-earth" }, chaser, station);
    const path = wire.rendezvous.trajectory as unknown as MissionTrajectoryDto;
    const drawn = (plan: typeof p, now = 0) => buildSpaceflightScene(bodies, [{ ...real, plan }], { [`${real.id}:${real.planRevision}`]: path }, null, true, now)!.plans[0]!;
    const inFlight = path.timesS.filter((t) => t >= p.departure.epochS && t <= p.arrival.epochS).length;
    const one = drawn(p);
    expect(leg(one, "body-earth")).toHaveLength(inFlight);
    expect(one.legs).toHaveLength(1);
    expect(one.places).toEqual([]); // the arrival burn is marked there already
    expect(one.nodes.map((n) => [n.label, n.frameBodyId])).toEqual([["Departure burn", "body-earth"], ["Arrival burn at Station", "body-earth"]]);
    // many revolutions on a phasing orbit lie on top of one another: only the last one before the arrival is drawn
    const long = drawn({ ...p, departure: { ...p.departure, epochS: 0, ignitionS: 0, cutoffS: 0 } });
    expect(leg(long, "body-earth").length).toBeGreaterThan(inFlight);
    expect(leg(long, "body-earth").length).toBeLessThan(path.timesS.filter((t) => t <= p.arrival.epochS).length);
  });
});
