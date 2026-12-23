import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { parseCollisionDetail, parseVisualEvent } from "../../api/parse";
import { toEventView } from "../viewModel";
import { describeRecord } from "./describe";
import { anchorOf, MAX_EFFECTS, useCollisionEffects, SURFACE_MARK_DISPLAY_RAD } from "./useCollisionEffects";
import { fakeClient } from "../../test/fixtures";
import type { CollisionEventDto } from "../../api/types";

const visual = parseVisualEvent({
  eventId: "col-1", outcome: "partial_accretion", timeS: 1000,
  impactSite: { bodyId: "t", centerLocal: { x: 0, y: 0, z: -1 }, centerWorldAtContactM: { x: 5, y: 6, z: 7 }, normalWorld: { x: 0, y: 0, z: -1 } },
  phases: [
    { name: "contact", startS: 1000, endS: 1001, basis: "simulation-time" },
    { name: "flash", startS: 1000, endS: null, basis: "visual-wall-clock", durationWallS: 0.3 },
    { name: "ejecta", startS: 1000, endS: null, basis: "simulation-time" },
    { name: "aftermath", startS: 1001, endS: null, basis: "simulation-time" },
  ],
  ejectaSources: [], fragmentBodyIds: [], debrisParcelIds: ["p0"], cloud: null,
  visualOnly: [{ kind: "flash", intensity: 0.6, lifetimeWallS: 0.3 }], materialAppearance: { t: "ice" }, fidelityNotes: [],
});

const event = {
  id: "col-1", type: "collision", schemaVersion: 1, outcome: "partial_accretion", simulationTimeS: 1001, estimatedContactTimeS: 1000,
  bodyIds: ["t", "p"], survivingBodyIds: ["t"], createdBodyIds: ["p0"], removedBodyIds: ["p"], parentEventId: null, rootEventId: "col-1", generation: 0,
  modelId: "ls12", modelVersion: "1", impactSpeedMPerS: 1, impactAngleDeg: 1, specificImpactEnergyJPerKg: 1, largestRemnantMassKg: 1, debrisMassKg: 1,
  massResidualRel: 0, momentumResidualRel: 0, warnings: [], fidelitySummary: {}, hasVisual: true,
} as CollisionEventDto;

const bodies = [
  { id: "t", positionM: { x: 0, y: 0, z: 0 }, radiusM: 1e6 },
  { id: "p0", positionM: { x: 1e7, y: 0, z: 0 }, radiusM: 1e5 },
];

function setup(events = [event], enabled = true, getCollisionVisual = vi.fn().mockResolvedValue(visual)) {
  const client = fakeClient({ getCollisionVisual } as never).scoped({ universeId: "uni-1", activationEpoch: 1 });
  const hook = renderHook((p: { displayTimeS: number; events: CollisionEventDto[] }) => useCollisionEffects({ client, bodies, enabled, displayTimeS: p.displayTimeS, events: p.events.map((e) => toEventView(e)) }), { initialProps: { displayTimeS: 1500, events } });
  return { hook, getCollisionVisual };
}

describe("useCollisionEffects", () => {
  it("fetches the description once and gives the burst its contact time, the body it rides on and a surface mark", async () => {
    const { hook, getCollisionVisual } = setup();
    await waitFor(() => expect(hook.result.current.effects).toHaveLength(1));
    const [e] = hook.result.current.effects;
    expect(e).toMatchObject({ key: "uni-1:col-1", eventId: "col-1", contactTimeS: 1000, anchorBodyId: "t", anchorRadiusM: 1e6, normal: { x: 0, y: 0, z: -1 }, allAround: false, colorHex: "#d9eefc" });
    expect(e!.label).toMatch(/visual/);
    expect(JSON.stringify(e)).not.toMatch(/mass/i);
    expect(hook.result.current.marks).toEqual([
      { key: "uni-1:col-1:site", bodyId: "t", centerLocal: { x: 0, y: 0, z: -1 }, angularRadiusRad: SURFACE_MARK_DISPLAY_RAD, colorHex: "#d9eefc" },
    ]);
    hook.rerender({ displayTimeS: 1600, events: [event] });
    expect(getCollisionVisual).toHaveBeenCalledTimes(1);
  });

  it("tells an impact seen live from one that was already past when the view opened", async () => {
    const { hook } = setup([event]);
    await waitFor(() => expect(hook.result.current.effects).toHaveLength(1));
    hook.rerender({ displayTimeS: 1600, events: [event, { ...event, id: "col-2" }] });
    await waitFor(() => expect(hook.result.current.effects).toHaveLength(2));
    expect(hook.result.current.effects.map((e) => e.live)).toEqual([false, true]);
  });

  it("rides on the largest thing left when the struck body is gone, and draws no mark before the contact", async () => {
    expect(anchorOf({ survivingBodyIds: ["t"], createdBodyIds: ["f0"] }, "t")).toBe("t");
    expect(anchorOf({ survivingBodyIds: [], createdBodyIds: ["f0", "f1"] }, "t")).toBe("f0");
    expect(anchorOf({ survivingBodyIds: [], createdBodyIds: [] }, "t")).toBeNull();
    const { hook } = setup();
    await waitFor(() => expect(hook.result.current.effects).toHaveLength(1));
    hook.rerender({ displayTimeS: 500, events: [event] });
    expect(hook.result.current.marks).toEqual([]);
  });

  it("draws only the newest impacts of a cascade", async () => {
    const many = Array.from({ length: MAX_EFFECTS + 5 }, (_, i) => ({ ...event, id: `col-${i}` }));
    const { hook, getCollisionVisual } = setup(many);
    await waitFor(() => expect(hook.result.current.effects).toHaveLength(MAX_EFFECTS));
    expect(hook.result.current.effects[0]!.eventId).toBe("col-5");
    expect(getCollisionVisual).toHaveBeenCalledTimes(MAX_EFFECTS);
  });

  it("does nothing when disabled", () => {
    const { hook, getCollisionVisual } = setup([event], false);
    expect(hook.result.current).toEqual({ effects: [], marks: [] });
    expect(getCollisionVisual).not.toHaveBeenCalled();
  });

  it("treats a missing description (a plain merge or a dropped record) as nothing to draw", async () => {
    const { hook, getCollisionVisual } = setup([event], true, vi.fn().mockRejectedValue(new Error("404")));
    await waitFor(() => expect(getCollisionVisual).toHaveBeenCalledOnce());
    expect(hook.result.current.effects).toEqual([]);
  });
});

describe("the inspector's numbers do not depend on the effects", () => {
  const detail = parseCollisionDetail({
    childEventIds: [], products: [], escapedLedger: null, note: "n",
    record: {
      eventId: "col-1", legacyEventId: null, parentEventId: null, rootEventId: "col-1", generation: 0, selectionReasons: ["r"], warnings: [], fidelity: { outcome: "model" },
      inputDigest: "a".repeat(64), resultDigest: "b".repeat(64),
      input: { impact: { detectionTimeS: 1, target: { id: "t", massKg: 2e22, materialProfile: null }, projectile: { id: "p", massKg: 1e21, materialProfile: null },
        impactSpeedMPerS: 1, impactAngleDeg: 1, specificImpactEnergyJPerKg: 1, contactPointM: { x: 0, y: 0, z: 0 } } },
      outcomeSpec: null,
      result: { removedBodyIds: [], transformed: [{ id: "t" }], created: [], debrisParcels: [{ id: "p0" }],
        massLedger: { consumedBodiesKg: 2.1e22, remnantsKg: 2e22, fragmentsKg: 0, parcelsKg: 1e21, escapedKg: 0, returnedToRemnantKg: 0 },
        conservation: { massResidualRel: 0, momentumResidualRel: 0, angularMomentumResidualRel: 0, angularMomentumUnmodelled: null, energy: { dissipatedJ: 1, dissipatedNonNegative: true }, withinTolerance: true } },
    },
  });

  it("are described from the record alone", () => {
    expect(describeRecord.length).toBe(2); // it takes the record and a name function: there is no way to hand it an effect
    expect(detail.record.result?.massLedger.parcelsKg).toBe(1e21);
  });
});
