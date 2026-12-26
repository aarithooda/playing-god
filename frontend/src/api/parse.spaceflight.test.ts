// Strict parsing of the Space Mission Design payloads: what the backend sends is accepted exactly, anything malformed is refused.
import { describe, expect, it } from "vitest";
import { craft, halt, leoOrbit, maneuver, mission, plan } from "../test/flightFixtures";
import { diagnostics, earth, universe } from "../test/fixtures";
import real from "../test/flightWire.json";
import { ApiError } from "./errors";
import type { TransferPlanDto } from "./types";
import { parseBodyDto, parseEventDto, parseFlybyRoutes, parseManeuver, parseManeuverPreview, parseMission, parseMissionCorrection, parseMissionTrajectory, parseOrbitChange,
  parseOrbitPreview, parseSpacecraftCreated, parseVehicles, parseStateDto, parseStepResponse, parseTransferWindows, parseUniverseSummary } from "./parse";

const wire = (bodies: unknown[], extra: object = {}) => ({ status: "paused", simulationTimeS: 10, bodies, diagnostics, ...extra });

describe("spacecraft bodies", () => {
  it("a spacecraft keeps its kind and its propulsion and orbit block", () => {
    const parsed = parseBodyDto(craft());
    expect(parsed.kind).toBe("spacecraft");
    expect(parsed.bodyType).toBe("spacecraft");
    expect(parsed.spacecraft?.deltaVRemainingMPerS).toBe(7102.4);
    expect(parsed.spacecraft?.orbit).toEqual(leoOrbit);
  });

  it("an escape orbit has null apoapsis and period, and a spacecraft with no body to orbit has a null orbit", () => {
    const escaping = { ...leoOrbit, regime: "escape", apoapsisRadiusM: null, apoapsisAltitudeM: null, periodS: null, timeToApoapsisS: null };
    const parsed = parseBodyDto(craft({ spacecraft: { ...craft().spacecraft!, orbit: escaping as never } }));
    expect(parsed.spacecraft?.orbit?.periodS).toBeNull();
    expect(parseBodyDto({ ...craft(), spacecraft: { ...craft().spacecraft, orbit: null } }).spacecraft?.orbit).toBeNull();
  });

  it("a spacecraft without its block, or with a malformed one, is refused (it could not be shown as what it is)", () => {
    const { spacecraft: _omit, ...bare } = craft();
    expect(() => parseBodyDto(bare)).toThrow(ApiError);
    expect(() => parseBodyDto({ ...craft(), spacecraft: { ...craft().spacecraft, propellantKg: "lots" } })).toThrow(/propellantKg/);
    expect(() => parseBodyDto({ ...craft(), spacecraft: { ...craft().spacecraft, orbit: { ...leoOrbit, regime: "wobbly" } } })).toThrow(/regime/);
  });

  it("an ordinary body is unchanged: no spacecraft key appears on it", () => {
    expect("spacecraft" in parseBodyDto(earth)).toBe(false);
    expect("spacecraft" in parseBodyDto({ ...earth, spacecraft: craft().spacecraft })).toBe(false); // the block only belongs to the kind
  });

  it("the create answer carries the body and the backend's warnings", () => {
    expect(parseSpacecraftCreated({ body: craft(), warnings: ["escape_trajectory"] })).toMatchObject({ warnings: ["escape_trajectory"], body: { kind: "spacecraft" } });
    expect(() => parseSpacecraftCreated({ body: craft() })).toThrow(ApiError);
  });
});

describe("a vehicle in stages", () => {
  it("carries its stages, the propellant of all of them and what each still adds", () => {
    const s = parseSpacecraftCreated(real.stages.created).body.spacecraft!;
    expect(s.stages).toEqual(real.stages.created.body.spacecraft.stages);
    expect(s.totalPropellantKg).toBe(18_411 + 109_452);
    expect(parseOrbitPreview(real.stages.preview).performance!.stageDeltaVMPerS).toEqual(real.stages.preview.performance.stageDeltaVMPerS);
    expect(parseManeuver(real.stages.node).separateAfter).toBe(true);
    expect(parseMission(real.stages.planned).plan!.departure.stagesDropped).toEqual([{ name: "S-IVB", propellantLeftKg: real.stages.planned.plan.departure.stagesDropped[0]!.propellantLeftKg }]);
  });

  it("a separation is an event of its own; a malformed one or a malformed stage is refused", () => {
    expect(parseEventDto(real.stages.event)).toEqual(real.stages.event);
    expect(() => parseEventDto({ ...real.stages.event, reason: "bored" })).toThrow(/reason/);
    const body = real.stages.created.body;
    expect(() => parseBodyDto({ ...body, spacecraft: { ...body.spacecraft, stages: [{ name: "S-IVB" }] } })).toThrow(/stages/);
    expect(() => parseBodyDto({ ...body, spacecraft: { ...body.spacecraft, stages: "two" } })).toThrow(/stages/);
  });
});

describe("state: manoeuvre nodes, missions and the collision halt", () => {
  it("a state without them parses as before, with no extra keys", () => {
    const parsed = parseStateDto(wire([earth]));
    expect("spaceflight" in parsed).toBe(false);
    expect("halt" in parsed).toBe(false);
  });

  it("nodes, missions and a halt are carried through", () => {
    const parsed = parseStepResponse(wire([earth, craft()], {
      advancedS: 4.2, events: [], warnings: ["collision_stopped"], halt,
      spaceflight: { maneuvers: [maneuver()], missions: [mission({ status: "planned", plan, planRevision: 1 })] },
    }));
    expect(parsed.halt?.bodyIds).toEqual(halt.bodyIds);
    expect(parsed.warnings).toEqual(["collision_stopped"]);
    expect(parsed.spaceflight?.maneuvers[0]).toEqual(maneuver());
    expect(parsed.spaceflight?.missions[0]?.plan?.departure.deltaVMPerS).toBe(3115);
    expect(parsed.spaceflight?.missions[0]?.plan?.insertion?.deltaVMPerS).toBe(815.6);
  });

  it("refuses unknown statuses and malformed plans instead of showing them", () => {
    expect(() => parseManeuver({ ...maneuver(), status: "pondering" })).toThrow(/status/);
    expect(() => parseMission({ ...mission(), status: "done" })).toThrow(/status/);
    expect(() => parseMission({ ...mission(), plan: { ...plan, departure: { ...plan.departure, deltaVMPerS: null } } })).toThrow(/deltaVMPerS/);
    expect(() => parseMission({ ...mission(), checks: "none" })).toThrow(/checks/);
  });

  it("a flyby plan has no insertion and no predicted orbit; checks and agreement keep their numbers", () => {
    const parsed = parseMission({
      ...mission({ status: "completed", committed: true }), plan: { ...plan, insertion: null, predictedOrbit: null },
      checks: [{ id: "bound", label: "Bound", ok: true, actual: 0.00004, target: "< 1", unit: "" },
        { id: "periapsis", label: "Periapsis", ok: true, actual: 99950, target: 100000, tolerance: 50000, unit: "m" }],
      agreement: [{ maneuverId: "mnv-1", role: "departure", epochS: 4745, positionDifferenceM: 3e-9, velocityDifferenceMPerS: 4e-12, positionToleranceM: 1000, velocityToleranceMPerS: 1, ok: true }],
      outcome: { bound: true, eccentricity: 0.00004, periodS: 7067, apoapsisAltitudeM: null },
    });
    expect(parsed.plan?.insertion).toBeNull();
    expect(parsed.checks.map((c) => [c.target, c.tolerance])).toEqual([["< 1", null], [100000, 50000]]);
    expect(parsed.agreement[0]?.positionDifferenceM).toBe(3e-9);
    expect(parsed.outcome).toEqual({ bound: true, eccentricity: 0.00004, periodS: 7067, apoapsisAltitudeM: null });
  });
});

describe("events", () => {
  const burn = { id: "burn-4", type: "maneuver", simulationTimeS: 4745, bodyIds: ["craft-1"], maneuverId: "mnv-2", phase: "impulse", mode: "impulsive",
    referenceBodyId: "body-earth", commandedDeltaVMPerS: 3115, deliveredDeltaVMPerS: 3115, propellantUsedKg: 7595, missionId: "msn-1", label: "Departure burn to Moon" };
  const contact = { id: "halt-9", type: "contact", simulationTimeS: 1265, estimatedContactTimeS: 1265, bodyIds: ["craft-1", "body-earth"], relativeSpeedMPerS: 7933, refined: true, involvesSpacecraft: true };

  it("a burn and a contact are events of their own type", () => {
    expect(parseEventDto(burn)).toEqual(burn);
    expect(parseEventDto(contact)).toEqual(contact);
    expect(parseEventDto({ ...contact, estimatedContactTimeS: null }).type).toBe("contact");
  });

  it("malformed or unknown events are still refused", () => {
    expect(() => parseEventDto({ ...burn, phase: "sputter" })).toThrow(/phase/);
    expect(() => parseEventDto({ ...contact, relativeSpeedMPerS: "fast" })).toThrow(/relativeSpeedMPerS/);
    expect(() => parseEventDto({ ...burn, type: "teleport" })).toThrow(/event.type/);
  });
});

describe("previews, trajectories and universe summaries", () => {
  it("orbit and manoeuvre previews", () => {
    expect(parseOrbitPreview({ relativePositionM: { x: 1, y: 2, z: 3 }, relativeVelocityMPerS: { x: 4, y: 5, z: 6 }, orbit: leoOrbit, warnings: [], positionM: {}, velocityMPerS: {} }).orbit.periodS).toBe(5544.9);
    const preview = parseManeuverPreview({ epochS: 0, basis: "present state", deltaVMagnitudeMPerS: 100, propellantKg: 336, burnDurationS: 0, feasible: true, before: leoOrbit, after: { ...leoOrbit, apoapsisAltitudeM: 656728 } });
    expect(preview.after.apoapsisAltitudeM).toBe(656728);
    expect(() => parseManeuverPreview({ epochS: 0, basis: "x", before: leoOrbit, after: leoOrbit })).toThrow(ApiError);
  });

  it("a planned trajectory must have one position of each body per time", () => {
    const ok = { missionId: "msn-1", planRevision: 2, frame: "inertial", timesS: [0, 10], spacecraftM: [[1, 2, 3], [4, 5, 6]], originM: [[0, 0, 0], [0, 0, 0]], destinationM: [[9, 9, 9], [8, 8, 8]] };
    expect(parseMissionTrajectory(ok).spacecraftM[1]).toEqual([4, 5, 6]);
    expect(() => parseMissionTrajectory({ ...ok, originM: [[0, 0, 0]] })).toThrow(/originM/);
    expect(() => parseMissionTrajectory({ ...ok, spacecraftM: [[1, 2, 3], [4, 5]] })).toThrow(/spacecraftM/);
    expect(() => parseMissionTrajectory({ ...ok, timesS: [0, "later"] })).toThrow(/timesS/);
  });

  it("a universe summary reports its collision mode when the backend sends a known one", () => {
    expect(parseUniverseSummary({ ...universe(), collisionMode: "stop-on-contact" }).collisionMode).toBe("stop-on-contact");
    expect("collisionMode" in parseUniverseSummary(universe())).toBe(false);
    expect("collisionMode" in parseUniverseSummary({ ...universe(), collisionMode: "explode" })).toBe(false);
  });
});

// Real responses of the backend for an Earth-to-Mars transfer (src/test/flightWire.json).
describe("placing a spacecraft", () => {
  it("reads a real preview: the orbit, the same place as a state vector, and what the engine can do", () => {
    const p = parseOrbitPreview(real.orbitPreview);
    expect(Math.hypot(p.relativePositionM.x, p.relativePositionM.y, p.relativePositionM.z)).toBeCloseTo(p.orbit.radiusM, 3);
    expect(p.performance!.deltaVMPerS).toBeCloseTo(450 * 9.80665 * Math.log(5), 6);
    expect(p.performance!.propellantForRequiredKg).toBeCloseTo(3000 * (Math.exp(8000 / (450 * 9.80665)) - 1), 3);
    expect(parseOrbitPreview({ ...real.orbitPreview, performance: null }).performance).toBeNull();
    expect(() => parseOrbitPreview({ ...real.orbitPreview, relativePositionM: null })).toThrow();
  });

  it("reads the real list of vehicles and rejects a figure without a number", () => {
    const list = parseVehicles(real.vehicles);
    expect(list.entries.length).toBeGreaterThanOrEqual(4);
    expect(list.entries.every((v) => v.properties.ispS.sources[0]!.url.startsWith("https://"))).toBe(true);
    const broken = structuredClone(real.vehicles) as { entries: { properties: { thrustN: { value: unknown } } }[] };
    broken.entries[0]!.properties.thrustN.value = "91 kN";
    expect(() => parseVehicles(broken)).toThrow();
  });
});

describe("transfers between planets", () => {
  it("reads a mission with an interplanetary plan (no Hohmann burn; a launch window instead)", () => {
    const m = parseMission(real.mission);
    expect(m.status).toBe("planned");
    if (m.plan!.kind === "rendezvous") throw new Error("not a transfer");
    expect(m.plan!.kind).toBe("interplanetary");
    expect(m.plan!.primaryBodyId).toBe("body-sun");
    expect(m.plan!.patchedConic.hohmannDepartureDeltaVMPerS).toBeNull();
    expect(m.plan!.patchedConic.insertionDeltaVMPerS).toBeCloseTo(2761.92, 1);
    expect(m.plan!.window!.arcType).toBe("II");
    expect(m.plan!.departure.c3M2PerS2! / 1e6).toBeCloseTo(13.34, 2);
    expect(m.plan!.corrections).toEqual([]);
  });

  it("reads a rendezvous: a distance instead of an altitude, and a plan without a periapsis", () => {
    const m = parseMission(real.rendezvous.planned);
    expect(m.objective).toEqual({ type: "rendezvous", distanceM: 1000, toleranceM: 200 });
    const p = m.plan!;
    if (p.kind !== "rendezvous") throw new Error("not read as a rendezvous");
    expect(p.arrival).toEqual({ epochS: real.rendezvous.planned.plan.arrival.epochS, transferTimeS: real.rendezvous.planned.plan.arrival.transferTimeS });
    expect(p.rendezvous.side).toBe("ahead");
    expect(p.rendezvous.holdMaxM).toBeCloseTo(1000, 1);
    expect(p.insertion.deltaVMPerS + p.departure.deltaVMPerS).toBeCloseTo(p.totals.deltaVMPerS, 6);
    expect(parseMission(real.rendezvous.flown).checks.map((c) => [c.id, c.ok])).toEqual([["distance", true], ["stays", true]]);
    expect(() => parseMission({ ...real.rendezvous.planned, objective: { type: "rendezvous", toleranceM: 200 } })).toThrow();
    expect(() => parseMission({ ...real.rendezvous.planned, plan: { ...real.rendezvous.planned.plan, insertion: null } })).toThrow();
  });

  it("reads the way home from a satellite: Earth has no sphere of influence where nothing is above it", () => {
    const p = parseMission(real.homeward.planned).plan!;
    if (p.kind !== "return") throw new Error("not read as a return");
    expect([p.originBodyId, p.destinationBodyId]).toEqual(["body-moon", "body-earth"]);
    expect(p.arrival.sphereOfInfluenceM).toBeNull();
    expect(p.departure.sphereOfInfluenceM! / 1e6).toBeCloseTo(69.3, 0); // the Moon's, at its distance on 1 January 2000
    expect(p.window).toBeNull();
    expect(p.insertion!.deltaVMPerS + p.departure.deltaVMPerS).toBeCloseTo(p.totals.deltaVMPerS, 6);
  });

  it("still reads a plan made before those fields existed as one to a satellite", () => {
    const { kind: _k, primaryBodyId: _p, window: _w, corrections: _c, ...old } = plan;
    const read = parseMission({ ...mission(), plan: old }).plan!;
    if (read.kind === "rendezvous") throw new Error("not a transfer");
    expect(read.kind).toBe("satellite");
    expect(read.window).toBeNull();
    expect(read.corrections).toEqual([]);
  });

  it("reads a launch-window survey: rows by flight time, columns by departure, null where there is no transfer", () => {
    const w = parseTransferWindows({ ...real.windows, c3M2PerS2: real.windows.c3M2PerS2.map((r, j) => (j ? r : r.map(() => null))) });
    expect(w.departuresS).toHaveLength(12);
    expect(w.flightTimesS).toHaveLength(8);
    expect(w.totalDeltaVMPerS).toHaveLength(8);
    expect(w.totalDeltaVMPerS[0]).toHaveLength(12);
    expect(w.c3M2PerS2[0]!.every((x) => x === null)).toBe(true);
    expect(w.opportunities[0]!.parkingPlane.inclinationDeg).toBeGreaterThan(0);
  });

  it("reads the routes past another planet next to the direct one, and a plan that takes one", () => {
    const r = parseFlybyRoutes(real.assist.routes);
    expect(r.searchedBodyIds).toContain("body-venus");
    expect(r.routes[0]!.viaBodyId).toBe("body-venus");
    expect(r.routes[0]!.savesMPerS).toBeCloseTo(r.direct!.totalDeltaVMPerS - r.routes[0]!.totalDeltaVMPerS, 3);
    expect(r.routes[0]!.pathM.map((leg) => leg.length)).toEqual([49, 49]);
    expect(r.direct!.pathM.map((leg) => leg.length)).toEqual([49]);
    expect(Object.keys(r.orbitsM).sort()).toEqual(["body-earth", "body-mercury", "body-venus"]);
    expect(parseFlybyRoutes({ ...real.assist.routes, direct: null, routes: [{ ...real.assist.routes.routes[0], savesMPerS: null }] }).direct).toBeNull();
    const p = parseMission(real.assist.planned).plan! as TransferPlanDto;
    expect([p.kind, p.flyby!.bodyId, p.route!.viaBodyId]).toEqual(["assist", "body-venus", "body-venus"]);
    expect(p.flyby!.epochS).toBeGreaterThan(p.departure.epochS);
    expect(p.flyby!.epochS).toBeLessThan(p.arrival.epochS);
    const t = parseMissionTrajectory(real.assist.trajectory);
    expect([t.primaryM!.length, t.viaM!.length]).toEqual([t.timesS.length, t.timesS.length]);
  });

  it("refuses routes without both arcs, and a flyby plan without its flyby", () => {
    const route = real.assist.routes.routes[0]!;
    expect(() => parseFlybyRoutes({ ...real.assist.routes, routes: [{ ...route, pathM: [route.pathM[0]] }] })).toThrow(/pathM/);
    expect(() => parseFlybyRoutes({ ...real.assist.routes, routes: [{ ...route, flyby: undefined }] })).toThrow(/flyby/);
    expect(() => parseMission({ ...real.assist.planned, plan: { ...real.assist.planned.plan, flyby: null } })).toThrow(/flyby/);
  });

  it("refuses a survey whose tables do not fit its axes, or whose axis does not increase", () => {
    expect(() => parseTransferWindows({ ...real.windows, totalDeltaVMPerS: real.windows.totalDeltaVMPerS.slice(1) })).toThrow(/totalDeltaVMPerS/);
    expect(() => parseTransferWindows({ ...real.windows, departuresS: [...real.windows.departuresS].reverse() })).toThrow(/not increasing/);
    expect(() => parseTransferWindows({ ...real.windows, capture: "aerobrake" })).toThrow(/capture/);
  });

  it("reads an orbit change with the orbit after every burn, and a course check", () => {
    const change = parseOrbitChange(real.orbitChange);
    expect(change.burns).toHaveLength(2);
    expect(change.burns[0]!.after.apoapsisAltitudeM! / 1000).toBeCloseTo(500, 0);
    expect(change.after.periapsisAltitudeM! / 1000).toBeCloseTo(500, 0);
    expect(change.scheduled).toBe(false);
    expect(() => parseOrbitChange({ ...real.orbitChange, burns: [{ ...real.orbitChange.burns[0], after: null }] })).toThrow(/after/);
    const check = parseMissionCorrection(real.correction);
    expect(check.needed).toBe(false);
    expect(check.mission.id).toBe(real.mission.id);
  });
});
