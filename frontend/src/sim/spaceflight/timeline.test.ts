import { describe, expect, it } from "vitest";
import { maneuver, mission, plan } from "../../test/flightFixtures";
import { parseManeuver, parseMission } from "../../api/parse";
import wire from "../../test/flightWire.json";
import type { TransferPlanDto } from "../../api/types";
import { AFTER_TRIM_S, BEFORE_BURN_S, canCorrect, milestones, missionStops } from "./timeline";

const name = (id: string) => ({ "craft-111111111111": "Explorer 1", "body-moon": "Moon" })[id] ?? id;
const flying = mission({ committed: true, status: "in_progress", plan, planRevision: 1 });

describe("milestones", () => {
  it("lists planned burns shortly before they start and the outcome of a committed mission, soonest first", () => {
    const insertion = maneuver({ id: "b", role: "insertion", missionId: "msn-1", startS: 348980, endS: 348980 });
    const departure = maneuver({ id: "a", role: "departure", missionId: "msn-1", startS: 4745, endS: 4745 });
    const list = milestones([flying], [insertion, departure], name, 0);
    expect(list.map((m) => [m.label, m.timeS])).toEqual([
      ["the departure burn of Explorer 1", 4745 - BEFORE_BURN_S],
      ["the insertion burn of Explorer 1", 348980 - BEFORE_BURN_S],
      ["the outcome of Explorer 1 to Moon", plan.trajectoryEndS],
    ]);
    expect(list.map((m) => m.shortLabel)).toEqual(["the departure burn", "the insertion burn", "the outcome"]);
  });

  it("leaves out what has passed, what was flown, and missions that are only proposed", () => {
    expect(milestones([mission({ status: "planned", plan })], [maneuver({ status: "executed" }), maneuver({ startS: 500 })], name, 1000)).toEqual([]);
  });

  it("an observation is no burn: the arrival it belongs to is announced by its mission", () => {
    const seen = maneuver({ id: "o", role: "observation", missionId: "msn-1", startS: 348980, endS: 348980, deltaVMagnitudeMPerS: 0, label: "Closest approach to Moon" });
    expect(milestones([flying], [seen], name, 0).map((m) => m.label)).toEqual(["the outcome of Explorer 1 to Moon"]);
  });

  it("a flyby has a closest approach instead of an insertion, and is judged there", () => {
    const flyby = { ...flying, objective: { type: "flyby" as const, periapsisAltitudeM: 100e3, apoapsisAltitudeM: null, direction: "prograde" as const, toleranceM: 50e3 } };
    expect(milestones([flyby], [], name, 0)).toEqual([expect.objectContaining({ label: "the closest approach to Moon", timeS: plan.arrival.epochS })]);
    expect(missionStops({ ...flyby, plan: { ...plan, insertion: null } }, plan.arrival.epochS + 1).map((s) => `${s.label}: ${s.state}`)).toEqual(["Departure burn: done", "Closest approach: done"]);
  });
});

describe("the stops of a mission", () => {
  const real = parseMission(wire.mission); // Earth to Mars, as the backend sent it
  const p = real.plan!;
  const underway = { ...real, committed: true, status: "in_progress" as const };

  it("runs from the departure over the corrections to the outcome, and marks what has happened and what is next", () => {
    const corrected = { ...underway, plan: { ...p, corrections: [{ epochS: p.departure.epochS + 1e6, deltaVMPerS: 2, missDistanceM: 1e6, propellantKg: 1 }] } };
    const at = (t: number) => missionStops(corrected, t).map((s) => `${s.label}: ${s.state}`);
    expect(at(p.departure.epochS - 10)).toEqual(["Departure burn: next", "Course correction: ahead", "Insertion burn: ahead", "Outcome checked: ahead"]);
    expect(at(p.departure.epochS + 10)).toEqual(["Departure burn: done", "Course correction: next", "Insertion burn: ahead", "Outcome checked: ahead"]);
    expect(at(p.trajectoryEndS + 1).every((x) => x.endsWith("done"))).toBe(true);
  });

  it("claims nothing was done in a proposal, however late it is", () => {
    expect(missionStops(real, p.departure.epochS + 10).map((s) => s.state)).toEqual(["ahead", "next", "ahead"]);
    expect(missionStops({ ...real, plan: null }, 0)).toEqual([]);
  });

  it("a flight past Venus stops there, long enough before to watch it swing round, and after the trim to read its result", () => {
    const planned = parseMission(wire.assist.planned), q = planned.plan! as TransferPlanDto, nodes = wire.assist.nodes.map(parseManeuver);
    const flyingThere = { ...planned, committed: true, status: "in_progress" as const };
    const called = (id: string) => ({ "body-venus": "Venus", "body-mercury": "Mercury", "craft-mariner": "Mariner" })[id] ?? id;
    const after = q.departure.epochS + 86400, ahead = milestones([flyingThere], nodes, called, after);
    expect(ahead.map((m) => m.label)).toEqual(["the flyby of Venus", "the trim after the flyby", "the insertion burn of Mariner", "the outcome of Mariner to Mercury"]);
    const before = q.flyby!.epochS - ahead[0]!.timeS;
    expect(before).toBeGreaterThan(600); // 7,650 km from the centre at 18.6 km/s: fourteen minutes
    expect(before).toBeLessThan(1200);
    const trim = nodes.find((n) => n.role === "trim")!;
    expect(ahead[1]!.timeS).toBe(trim.epochS + AFTER_TRIM_S);
    expect(missionStops(flyingThere, after, called).map((s) => `${s.label}: ${s.state}`)).toEqual(["Departure burn: done", "Flyby of Venus: next", "Insertion burn: ahead", "Outcome checked: ahead"]);
  });

  it("a rendezvous arrives with a burn, and its course can be corrected on the way", () => {
    const planned = parseMission(wire.rendezvous.planned), q = planned.plan!;
    const flyingThere = { ...planned, committed: true, status: "in_progress" as const };
    const mid = (q.departure.epochS + q.arrival.epochS) / 2;
    expect(missionStops(flyingThere, mid).map((s) => `${s.label}: ${s.state}`)).toEqual(["Departure burn: done", "Arrival burn: next", "Outcome checked: ahead"]);
    expect(canCorrect(flyingThere, mid)).toBe(true);
    expect(canCorrect(flyingThere, q.arrival.epochS + 60)).toBe(false); // beside the target, waiting for the verdict
    const burn = maneuver({ id: "c", role: "arrival", missionId: planned.id, startS: q.arrival.epochS, endS: q.arrival.epochS });
    expect(milestones([flyingThere], [burn], name, mid).map((m) => m.label)).toEqual(["the arrival burn of Explorer 1", "the outcome of Chaser to Station"]);
  });

  it("a course can be corrected only while coasting: between planets, and to a moon as well", () => {
    const mid = (p.departure.epochS + p.arrival.epochS) / 2;
    expect(canCorrect(underway, mid)).toBe(true);
    expect(canCorrect(underway, p.departure.ignitionS - 1)).toBe(false);
    expect(canCorrect(underway, p.insertion!.ignitionS + 1)).toBe(false);
    expect(canCorrect({ ...underway, status: "failed" }, mid)).toBe(false);
    expect(canCorrect(mission({ committed: true, status: "in_progress", plan }), 100000)).toBe(true); // to the Moon
    expect(canCorrect(mission({ committed: true, status: "in_progress", plan }), plan.arrival.epochS + 60)).toBe(false);
  });
});
