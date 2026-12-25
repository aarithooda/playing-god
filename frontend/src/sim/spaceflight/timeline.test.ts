import { describe, expect, it } from "vitest";
import { maneuver, mission, plan } from "../../test/flightFixtures";
import { BEFORE_BURN_S, milestones } from "./timeline";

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
