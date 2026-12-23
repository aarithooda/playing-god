import { describe, expect, it } from "vitest";
import { parseVisualEvent } from "../../api/parse";
import type { VisualEventDto } from "../../api/types";
import { BURST_LIFE_S, burstStrength, burstVisible, newBurstClock, sprayDirections, stepBurst, type BurstClock } from "./burst";
import { appearanceStyle, DEFAULT_APPEARANCE } from "./materialAppearance";
import { isUnitQuaternion, localToMesh, rotate, sceneQuaternion } from "./orientation";

const raw = {
  eventId: "col-1", outcome: "catastrophic_disruption", timeS: 1000,
  impactSite: { bodyId: "t", centerLocal: { x: 0, y: 0, z: -1 }, centerWorldAtContactM: { x: 5, y: 6, z: 7 }, normalWorld: { x: 0, y: 0, z: -1 } },
  phases: [
    { name: "contact", startS: 1000, endS: 1001, basis: "simulation-time" },
    { name: "flash", startS: 1000, endS: null, basis: "visual-wall-clock", durationWallS: 0.8 },
    { name: "ejecta", startS: 1000, endS: null, basis: "simulation-time" },
    { name: "separation", startS: 1000, endS: null, basis: "simulation-time" },
    { name: "cloud-expansion", startS: 1000, endS: null, basis: "simulation-time" },
    { name: "aftermath", startS: 1001, endS: null, basis: "simulation-time" },
  ],
  ejectaSources: [{}], fragmentBodyIds: ["f0"], debrisParcelIds: ["p0", "p1"],
  cloud: { initialRadiusM: 1e6, expansionSpeedMPerS: 100, materialAppearance: "rock" },
  visualOnly: [{ kind: "flash", intensity: 0.7, lifetimeWallS: 0.8 }], materialAppearance: { t: "rock" },
  fidelityNotes: ["The flash is a visual-only effect with no physical meaning"],
};
const visual: VisualEventDto = parseVisualEvent(raw);

describe("the visual description", () => {
  it("parses and has no mass anywhere on the visual-only effect", () => {
    expect(visual.visualOnly[0]).toEqual({ kind: "flash", intensity: 0.7, lifetimeWallS: 0.8 });
    expect("massKg" in visual.visualOnly[0]!).toBe(false);
    expect(() => parseVisualEvent({ ...raw, visualOnly: [{ ...raw.visualOnly[0], massKg: 5 }] })).toThrow(/no mass/);
    expect(() => parseVisualEvent({ ...raw, phases: [{ name: "explosion", startS: 0, endS: null, basis: "simulation-time" }] })).toThrow(/phases\[0\]\.name/);
    expect(() => parseVisualEvent({ ...raw, phases: [{ name: "contact", startS: 0, endS: null, basis: "clock" }] })).toThrow(/basis/);
  });
});

describe("the burst clock", () => {
  const at = (displayTimeS: number, over: Partial<{ deltaS: number; frozen: boolean }> = {}) => ({ displayTimeS, contactTimeS: 1000, deltaS: 0.1, frozen: false, ...over });
  const run = (c: BurstClock, ...steps: ReturnType<typeof at>[]) => steps.reduce(stepBurst, c);

  it("starts only when the DISPLAYED time reaches the contact, not when the newest state is past it", () => {
    let c = run(newBurstClock(true), at(900), at(999.9));
    expect(burstVisible(c)).toBe(false);
    c = run(c, at(1000));
    expect(c.ageS).toBe(0);
    expect(burstVisible(c)).toBe(true);
  });

  it("plays in wall-clock time and ends", () => {
    const c = run(newBurstClock(true), at(1000), at(1001), at(1002));
    expect(c.ageS).toBeCloseTo(0.2, 12);
    const end = run(c, ...Array.from({ length: 40 }, (_, i) => at(1003 + i)));
    expect(end.ageS).toBe(BURST_LIFE_S);
    expect(burstVisible(end)).toBe(false);
  });

  it("is frozen by a pause of any length", () => {
    const c = run(newBurstClock(true), at(1000), at(1001));
    for (const deltaS of [0.01, 1, 3600]) expect(stepBurst(c, at(1001, { deltaS, frozen: true })).ageS).toBe(c.ageS);
  });

  it("plays again after a seek back over the contact", () => {
    const spent = run(newBurstClock(true), at(1000), ...Array.from({ length: 40 }, (_, i) => at(1001 + i)));
    const back = run(spent, at(500));
    expect(burstVisible(back)).toBe(false);
    expect(run(back, at(1000)).ageS).toBe(0);
  });

  it("does not replay an impact that was already past when the view opened", () => {
    expect(burstVisible(run(newBurstClock(false), at(5000), at(5001)))).toBe(false);
  });
});

describe("the burst's look", () => {
  it("is the same for the same event and differs between events", () => {
    expect(sprayDirections("col-1", 50, false)).toEqual(sprayDirections("col-1", 50, false));
    expect(sprayDirections("col-2", 50, false)).not.toEqual(sprayDirections("col-1", 50, false));
  });

  it("sprays away from the surface, or in every direction when the body was destroyed", () => {
    const ys = (all: boolean) => Array.from({ length: 200 }, (_, i) => sprayDirections("e", 200, all)[4 * i + 1]!);
    expect(Math.min(...ys(false))).toBeGreaterThan(0);
    expect(Math.min(...ys(true))).toBeLessThan(-0.5);
    const d = sprayDirections("e", 200, true);
    for (let i = 0; i < 200; i += 1) expect(Math.hypot(d[4 * i]!, d[4 * i + 1]!, d[4 * i + 2]!)).toBeCloseTo(1, 5);
  });

  it("grows with the specific impact energy, within bounds", () => {
    const s = [0, 1e3, 1e5, 1e7, 1e12].map(burstStrength);
    expect(s).toEqual([...s].sort((x, y) => x - y));
    expect(s[0]).toBeGreaterThan(0);
    expect(s[4]).toBeLessThanOrEqual(1.3);
  });
});

describe("appearance and orientation", () => {
  it("maps appearances and falls back for an unknown one", () => {
    expect(appearanceStyle("ice").colorHex).toBe("#d9eefc");
    expect(appearanceStyle("plasma")).toBe(DEFAULT_APPEARANCE);
    expect(appearanceStyle(undefined)).toBe(DEFAULT_APPEARANCE);
  });

  it("validates a unit quaternion before it is applied", () => {
    expect(isUnitQuaternion([1, 0, 0, 0])).toBe(true);
    expect(isUnitQuaternion([2, 0, 0, 0])).toBe(false);
    expect(isUnitQuaternion([1, 0, 0])).toBe(false);
    expect(isUnitQuaternion([Number.NaN, 0, 0, 0])).toBe(false);
    expect(isUnitQuaternion(undefined)).toBe(false);
  });

  it("an identity orientation leaves a mark where the mapping of the frames puts it", () => {
    const q = sceneQuaternion([1, 0, 0, 0]);
    expect(q.slice(0, 3).map((c) => Math.abs(c))).toEqual([0, 0, 0]);
    expect(q[3]).toBeCloseTo(1, 12);
    const mark = localToMesh([0, 0, -1]); // the south pole of the body (local -z) is mesh -y ... (x, z, -y) of the scene
    expect(mark).toEqual([0, -1, -0]);
  });

  it("a rotation about the spin axis carries a body-local mark to the world direction the simulation frame says (1e-12)", () => {
    // body-local direction l, simulation orientation = rotation by angle a about sim z: world_sim = Rz(a) l
    const a = 0.7;
    const q: [number, number, number, number] = [Math.cos(a / 2), 0, 0, Math.sin(a / 2)];
    const l: [number, number, number] = [1, 0.2, 0.3];
    const worldSim: [number, number, number] = [Math.cos(a) * l[0] - Math.sin(a) * l[1], Math.sin(a) * l[0] + Math.cos(a) * l[1], l[2]];
    const expected = localToMesh(worldSim); // simulation direction in scene axes
    const drawn = rotate(sceneQuaternion(q), localToMesh(l));
    for (let i = 0; i < 3; i += 1) expect(drawn[i]).toBeCloseTo(expected[i]!, 12);
  });
});
