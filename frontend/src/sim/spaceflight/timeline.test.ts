import { describe, expect, it } from "vitest";
import { maneuver, mission, plan } from "../../test/flightFixtures";
import { parseMission } from "../../api/parse";
import wire from "../../test/flightWire.json";
import { BEFORE_BURN_S, canCorrect, milestones, missionStops } from "./timeline";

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
  });

  it("leaves out what has passed, what was flown, and missions that are only proposed", () => {
    expect(milestones([mission({ status: "planned", plan })], [maneuver({ status: "executed" }), maneuver({ startS: 500 })], name, 1000)).toEqual([]);
  });

  it("a flyby has a closest approach instead of an insertion", () => {
    const flyby = { ...flying, objective: { ...flying.objective, type: "flyby" as const } };
    expect(milestones([flyby], [], name, 0)[0]).toMatchObject({ label: "the closest approach to Moon", timeS: plan.arrival.epochS });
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

  it("a course can be corrected only while coasting between planets", () => {
    const mid = (p.departure.epochS + p.arrival.epochS) / 2;
    expect(canCorrect(underway, mid)).toBe(true);
    expect(canCorrect(underway, p.departure.ignitionS - 1)).toBe(false);
    expect(canCorrect(underway, p.insertion!.ignitionS + 1)).toBe(false);
    expect(canCorrect({ ...underway, status: "failed" }, mid)).toBe(false);
    expect(canCorrect(mission({ committed: true, status: "in_progress", plan }), 100000)).toBe(false); // to the Moon: no corrections are offered
  });
});
