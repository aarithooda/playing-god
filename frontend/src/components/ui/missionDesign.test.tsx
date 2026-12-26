// The mission-design panels and the spacecraft inspector, rendered against a fake of the spaceflight hook: what they ask the backend
// for, and that a plan, a flight and an outcome can never be mistaken for one another.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { parseBodyDto, parseEventDto, parseManeuver, parseMission, parseMissionCorrection, parseOrbitPreview, parseVehicles } from "../../api/parse";
import type { MissionDto, OrbitPreviewDto, SeparationEventDto, TransferPlanDto } from "../../api/types";
import { calendarFor } from "../../sim/calendar";
import type { SpaceflightApi } from "../../sim/spaceflight/useSpaceflight";
import { toBodyView } from "../../sim/viewModel";
import { craft, leoOrbit, maneuver, mission, plan, spacecraftBlock } from "../../test/flightFixtures";
import { earth } from "../../test/fixtures";
import wire from "../../test/flightWire.json";
import { describeEvent } from "./EventTimeline";
import { ManeuverPanel } from "./ManeuverPanel";
import { MissionPanel } from "./MissionPanel";
import { SpacecraftInspector } from "./SpacecraftInspector";
import { SpacecraftPanel, orbitSummary } from "./SpacecraftPanel";
import { stageRequest } from "./StageFields";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const moon = { ...earth, id: "body-moon", name: "Moon", bodyType: "moon" as const, primaryId: earth.id };
/** 4.5 km/s short of what is asked for below; the numbers are the backend's (closed form: 450 * 9.80665 * ln 5 = 7102.4 m/s). */
const orbitPreview: OrbitPreviewDto = {
  orbit: leoOrbit, warnings: [], relativePositionM: { x: 0, y: 6_771_000, z: 0 }, relativeVelocityMPerS: { x: -7672.6, y: 0, z: 0 },
  performance: { deltaVMPerS: 7102.4, massFlowKgPerS: 11.33, burnTimeS: 1059.1, accelerationMPerS2: 3.333, thrustToWeight: 0.3835, propellantForRequiredKg: 15_384.2, stageDeltaVMPerS: [7102.4] },
};
const ok = async () => ({ ok: true as const, value: undefined as never });

function fakeApi(o: Partial<SpaceflightApi> = {}): SpaceflightApi {
  return {
    spacecraft: [], maneuvers: [], missions: [], trajectories: {}, planning: false, forcesOn: null, readForces: vi.fn(async () => ({ ok: false as const, error: "" })), changeForces: vi.fn(ok),
    createSpacecraft: vi.fn(async () => ({ ok: true as const, value: { body: craft(), warnings: [] } })),
    updateSpacecraft: vi.fn(ok), addManeuver: vi.fn(ok), deleteManeuver: vi.fn(ok), createMission: vi.fn(ok), planMission: vi.fn(ok),
    commitMission: vi.fn(ok), abortMission: vi.fn(ok), deleteMission: vi.fn(ok),
    previewOrbit: vi.fn(async () => ({ ok: true as const, value: orbitPreview })),
    previewManeuver: vi.fn(async () => ({ ok: true as const, value: {
      epochS: 0, basis: "present state", deltaVMagnitudeMPerS: 100, propellantKg: 336, burnDurationS: 0, feasible: true, before: leoOrbit,
      after: { ...leoOrbit, apoapsisAltitudeM: 756_700, eccentricity: 0.026 },
    } })),
    ...o,
  } as SpaceflightApi;
}
const vehicles = parseVehicles(wire.vehicles);
const name = (id: string) => ({ [earth.id]: "Earth", "body-moon": "Moon", "craft-111111111111": "Explorer 1" })[id] ?? id;
const settle = async (ms = 350) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };

describe("SpacecraftPanel", () => {
  it("lists spacecraft with where they are and what they can still do", () => {
    const api = fakeApi({ spacecraft: [toBodyView(craft())] });
    const onSelect = vi.fn();
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth), toBodyView(craft())]} onSelect={onSelect} onCreated={() => {}} disabled={false} />);
    const row = screen.getByTestId("spacecraft-row");
    expect(row.textContent).toContain("Explorer 1");
    expect(row.textContent).toContain("Earth · 400 km × 400 km");
    expect(row.textContent).toContain("Δv 7.102 km/s");
    fireEvent.click(row);
    expect(onSelect).toHaveBeenCalledWith("craft-111111111111");
  });

  it("summarises an escape and an impact trajectory in words", () => {
    expect(orbitSummary({ ...leoOrbit, regime: "escape" })).toBe("escaping Earth");
    expect(orbitSummary({ ...leoOrbit, regime: "suborbital" })).toBe("Earth · impact trajectory");
    expect(orbitSummary(null)).toBe("no body to orbit");
  });

  it("previews the orbit through the backend and creates the spacecraft from the form in SI units", async () => {
    vi.useFakeTimers();
    const api = fakeApi();
    const onCreated = vi.fn();
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth), toBodyView(moon)]} onSelect={() => {}} onCreated={onCreated} disabled={false} />);
    fireEvent.click(screen.getByRole("button", { name: "New spacecraft…" }));
    fireEvent.change(screen.getByLabelText(/Periapsis altitude/), { target: { value: "400" } });
    fireEvent.change(screen.getByLabelText("Orbit plane"), { target: { value: moon.id } });
    expect((screen.getByLabelText(/Inclination/) as HTMLInputElement).disabled).toBe(true); // the plane comes from the Moon's orbit
    await settle();
    expect(api.previewOrbit).toHaveBeenLastCalledWith({
      orbit: { centralBodyId: earth.id, periapsisAltitudeM: 400_000, eccentricity: 0, argPeriapsisDeg: 0, trueAnomalyDeg: 0, matchPlaneOfBodyId: moon.id },
      propulsion: { dryMassKg: 3000, propellantKg: 12000, thrustN: 50000, ispS: 450 },
    });
    expect(screen.getByTestId("preview-period").textContent).toBe("1 h 32 min");
    expect(screen.getByTestId("preview-speed").textContent).toBe("7.673 km/s");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create spacecraft" })); });
    expect(api.createSpacecraft).toHaveBeenCalledWith({
      name: "Explorer 1", dryMassKg: 3000, propellantKg: 12000, thrustN: 50000, ispS: 450,
      orbit: { centralBodyId: earth.id, periapsisAltitudeM: 400_000, eccentricity: 0, argPeriapsisDeg: 0, trueAnomalyDeg: 0, matchPlaneOfBodyId: moon.id },
    });
    expect(onCreated).toHaveBeenCalledWith("craft-111111111111");
  });

  it("starts from a real vehicle, with its sources, and says when its figures were changed", async () => {
    vi.useFakeTimers();
    const api = fakeApi();
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth)]} onSelect={() => {}} onCreated={() => {}} disabled={false} vehicles={vehicles} />);
    fireEvent.click(screen.getByRole("button", { name: "New spacecraft…" }));
    fireEvent.change(screen.getByLabelText("Vehicle"), { target: { value: "centaur-iii" } });
    await settle();
    expect(api.previewOrbit).toHaveBeenLastCalledWith(expect.objectContaining({ propulsion: { dryMassKg: 2247, propellantKg: 20830, thrustN: 99200, ispS: 450.5 } }));
    expect(screen.getByRole("link", { name: /Centaur/ }).getAttribute("href")).toBe("https://en.wikipedia.org/wiki/Centaur_(rocket_stage)");
    expect(screen.queryByText(/You changed its published figures/)).toBeNull();
    fireEvent.change(screen.getByLabelText(/Dry mass/), { target: { value: "4247" } }); // two tonnes of payload
    expect(screen.getByText(/You changed its published figures/)).toBeTruthy();
    await settle();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create spacecraft" })); });
    expect(api.createSpacecraft).toHaveBeenCalledWith(expect.objectContaining({ dryMassKg: 4247, propellantKg: 20830, thrustN: 99200, ispS: 450.5 }));
  });

  it("compares the tanks with what a chosen transfer needs and fills them on request", async () => {
    vi.useFakeTimers();
    const api = fakeApi();
    const prefill = { centralBodyId: earth.id, altitudeKm: "300", inclinationDeg: "33.5", raanDeg: "336", requiredDeltaVMPerS: 7500, nonce: 1 };
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth)]} onSelect={() => {}} onCreated={() => {}} disabled={false} prefill={prefill} />);
    await settle();
    expect(api.previewOrbit).toHaveBeenLastCalledWith(expect.objectContaining({ requiredDeltaVMPerS: 7875 })); // 5 % to spare
    const box = screen.getByTestId("performance");
    expect(box.textContent).toContain("Delta-v7.102 km/s");
    expect(box.textContent).toContain("This transfer needs7.500 km/s");
    expect(box.textContent).toContain("Longest burn17 min 39 s");
    fireEvent.click(within(box).getByRole("button", { name: "Fill the tanks for it" }));
    expect((screen.getByLabelText(/Propellant/) as HTMLInputElement).value).toBe("15385");
  });

  it("places by position and velocity, starting from the same place as the orbit", async () => {
    vi.useFakeTimers();
    const api = fakeApi({ previewOrbit: vi.fn(async () => ({ ok: true as const, value: { ...orbitPreview, orbit: { ...leoOrbit, referenceBodyId: earth.id } } })) });
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth)]} onSelect={() => {}} onCreated={() => {}} disabled={false} />);
    fireEvent.click(screen.getByRole("button", { name: "New spacecraft…" }));
    await settle();
    fireEvent.change(screen.getByLabelText("Place by"), { target: { value: "state" } });
    expect((screen.getByLabelText(/^y/) as HTMLInputElement).value).toBe("6771");
    expect((screen.getByLabelText(/^vx/) as HTMLInputElement).value).toBe("-7.6726");
    fireEvent.change(screen.getByLabelText(/^vz/), { target: { value: "1.5" } });
    fireEvent.change(screen.getByLabelText(/Collision radius/), { target: { value: "12" } });
    await settle();
    const state = { positionM: { x: 0, y: 6_771_000, z: 0 }, velocityMPerS: { x: -7672.6, y: 0, z: 1500 }, relativeToBodyId: earth.id };
    expect(api.previewOrbit).toHaveBeenLastCalledWith(expect.objectContaining({ state }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create spacecraft" })); });
    expect(api.createSpacecraft).toHaveBeenCalledWith({ name: "Explorer 1", dryMassKg: 3000, propellantKg: 12000, thrustN: 50000, ispS: 450, state, radiusM: 12 });
  });

  it("shows the backend's refusal of an unphysical orbit and does not create it", async () => {
    vi.useFakeTimers();
    const api = fakeApi({ previewOrbit: vi.fn(async () => ({ ok: false as const, error: "a parabolic orbit (eccentricity exactly 1) is not supported" })) });
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth)]} onSelect={() => {}} onCreated={() => {}} disabled={false} />);
    fireEvent.click(screen.getByRole("button", { name: "New spacecraft…" }));
    fireEvent.change(screen.getByLabelText(/Eccentricity/), { target: { value: "1" } });
    await settle();
    expect(screen.getByTestId("orbit-preview-error").textContent).toContain("parabolic");
    expect((screen.getByRole("button", { name: "Create spacecraft" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("says why spacecraft cannot be added instead of offering the form", () => {
    render(<SpacecraftPanel api={fakeApi()} bodies={[toBodyView(earth)]} onSelect={() => {}} onCreated={() => {}} disabled blockedReason="Return to the live state to add a spacecraft." />);
    expect(screen.queryByRole("button", { name: "New spacecraft…" })).toBeNull();
    expect(screen.getByRole("status").textContent).toContain("Return to the live state");
  });
});

describe("ManeuverPanel", () => {
  it("asks for a spacecraft when none is selected", () => {
    render(<ManeuverPanel api={fakeApi()} craft={null} nowS={0} bodyName={name} disabled={false} halted={false} />);
    expect(screen.getByText("Select a spacecraft to plan a burn.")).toBeTruthy();
  });

  it("previews a burn through the backend and executes it as an impulsive node now", async () => {
    vi.useFakeTimers();
    const api = fakeApi();
    render(<ManeuverPanel api={api} craft={toBodyView(craft())} nowS={0} bodyName={name} disabled={false} halted={false} />);
    expect((screen.getByRole("button", { name: "Burn now" }) as HTMLButtonElement).disabled).toBe(true); // nothing to burn yet
    fireEvent.change(screen.getByLabelText(/Prograde/), { target: { value: "100" } });
    await settle();
    expect(api.previewManeuver).toHaveBeenLastCalledWith("craft-111111111111", { at: "now", mode: "impulsive", progradeMPerS: 100, normalMPerS: 0, radialMPerS: 0 });
    expect(screen.getByTestId("preview-apoapsis").textContent).toBe("400 km → 756.7 km");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Burn now" })); });
    expect(api.addManeuver).toHaveBeenCalledWith("craft-111111111111", { at: "now", mode: "impulsive", progradeMPerS: 100, normalMPerS: 0, radialMPerS: 0, label: "Manual burn" });
  });

  it("schedules a finite retrograde burn at the next apoapsis as a node", async () => {
    vi.useFakeTimers();
    const api = fakeApi();
    render(<ManeuverPanel api={api} craft={toBodyView(craft())} nowS={0} bodyName={name} disabled={false} halted={false} />);
    fireEvent.change(screen.getByLabelText("When"), { target: { value: "apoapsis" } });
    fireEvent.change(screen.getByLabelText("Burn"), { target: { value: "finite" } });
    fireEvent.change(screen.getByLabelText(/Prograde/), { target: { value: "-50" } });
    await settle();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Add manoeuvre node" })); });
    expect(api.addManeuver).toHaveBeenCalledWith("craft-111111111111", { at: "apoapsis", mode: "finite", progradeMPerS: -50, normalMPerS: 0, radialMPerS: 0, label: "Manual node" });
  });

  it("lists nodes with their real status and offers no burns without an engine or while halted", () => {
    const api = fakeApi({ maneuvers: [
      maneuver({ id: "mnv-1", status: "planned", startS: 5000, endS: 5120, mode: "finite", label: "Raise" }),
      maneuver({ id: "mnv-2", status: "executed", deliveredDeltaVMPerS: 100, propellantUsedKg: 336, progradeMPerS: -100, label: "Lower" }),
      maneuver({ id: "mnv-3", status: "failed", failure: "no propellant on board", label: "Late" }),
      maneuver({ id: "mnv-9", spacecraftId: "craft-other" }),
      maneuver({ id: "mnv-4", status: "planned", startS: 9000, endS: 9000, deltaVMagnitudeMPerS: 714.1, progradeMPerS: 714.1, normalMPerS: -1.355e-20, radialMPerS: 3e-14, label: "Dust" }),
    ] });
    const { rerender } = render(<ManeuverPanel api={api} craft={toBodyView(craft())} nowS={1400} bodyName={name} disabled={false} halted />);
    const nodes = screen.getAllByTestId("maneuver-node");
    expect(nodes.map((n) => n.getAttribute("data-status"))).toEqual(["planned", "failed", "executed", "planned"]); // newest first, other craft's node absent
    expect(nodes.shift()!.textContent).toMatch(/prograde 714\.1 m\/s · about/); // rounding is not a direction
    expect(nodes[2]!.textContent).toContain("T − 1 h 0 min");
    expect(nodes[2]!.textContent).toContain("burn 2 min 0 s");
    expect(nodes[1]!.textContent).toContain("retrograde 100 m/s");
    expect(nodes[1]!.textContent).toContain("delivered 100 m/s");
    expect(nodes[0]!.textContent).toContain("no propellant on board");
    expect(screen.getByText(/stopped at a collision/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Burn now" }) as HTMLButtonElement).disabled).toBe(true);
    rerender(<ManeuverPanel api={api} craft={toBodyView(craft({ spacecraft: spacecraftBlock({ ispS: 0, thrustN: 0 }) }))} nowS={0} bodyName={name} disabled={false} halted={false} />);
    expect(screen.getByText(/no engine/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Burn now" })).toBeNull();
  });
});

describe("MissionPanel", () => {
  const bodies = [toBodyView(earth), toBodyView(moon), toBodyView(craft())];
  const panel = (missions: MissionDto[], api = fakeApi({ spacecraft: [toBodyView(craft())], missions })) => {
    render(<MissionPanel api={api} bodies={bodies} nowS={1000} bodyName={name} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} />);
    return api;
  };

  describe("between planets", () => {
    const real = parseMission(wire.mission);
    const p = real.plan as TransferPlanDto;
    const mid = Math.round((p.departure.epochS + p.arrival.epochS) / 2);
    const show = (m: MissionDto, nowS: number, o: Partial<SpaceflightApi> = {}) => {
      const api = fakeApi({ missions: [m], correctMission: vi.fn(async () => ({ ok: true as const, value: parseMissionCorrection(wire.correction) })), ...o });
      const onRunTo = vi.fn();
      render(<MissionPanel api={api} bodies={bodies} nowS={nowS} bodyName={name} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} calendar={calendarFor("J2000.0")} onRunTo={onRunTo} />);
      return { api, onRunTo };
    };

    it("shows the course in dates, the launch energy and both burns of the two-body estimate", () => {
      show(real, real.plan!.designedAtS);
      const rows = within(screen.getByTestId("mission-timeline")).getAllByRole("listitem");
      expect(rows.map((r) => r.getAttribute("data-state"))).toEqual(["next", "ahead", "ahead"]);
      expect(rows[0]!.textContent).toMatch(/^Departure burn\d+ \w{3} 2001 · T − /);
      expect(screen.getByTestId("plan-c3").textContent).toBe(`${(p.departure.c3M2PerS2! / 1e6).toFixed(2)} km²/s²`);
      expect(screen.getByTestId("plan-estimate").textContent).toMatch(/^\d\.\d{3} km\/s \+ \d\.\d{3} km\/s$/);
    });

    it("designing again keeps the launch window it was designed for", async () => {
      const { api } = show(real, real.plan!.designedAtS);
      fireEvent.change(screen.getByLabelText("Burns"), { target: { value: "finite" } });
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Design again" })); });
      expect(api.planMission).toHaveBeenLastCalledWith(real.id, { burnMode: "finite", departureS: p.window!.departureS, arrivalS: p.window!.arrivalS });
      fireEvent.change(screen.getByLabelText("Transfer"), { target: { value: "minimum" } });
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Design again" })); });
      expect(api.planMission).toHaveBeenLastCalledWith(real.id, { burnMode: "finite" });
    });

    it("checks the course on the way, and schedules a correction only when one is needed and asked for", async () => {
      const onCourse = parseMissionCorrection(wire.correction);
      const off = { ...onCourse, needed: true, deltaVMPerS: 4.2, missDistanceM: 2.5e8, propellantKg: 14 };
      const correctMission = vi.fn(async (_id: string, execute: boolean) => ({ ok: true as const, value: { ...off, scheduled: execute } }));
      show({ ...real, committed: true, status: "in_progress" }, mid, { correctMission });
      expect(screen.queryByRole("button", { name: "Schedule the correction" })).toBeNull();
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Check the course" })); });
      expect(correctMission).toHaveBeenLastCalledWith(real.id, false);
      expect(screen.getByTestId("mission-course").textContent).toContain("passes 250,000 km from its aim point. 4.2 m/s would correct that, with 14 kg of propellant.");
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Schedule the correction" })); });
      expect(correctMission).toHaveBeenLastCalledWith(real.id, true);
      expect(screen.getByTestId("mission-course").textContent).toContain("A correction of 4.2 m/s is scheduled for");
      cleanup();
      show({ ...real, committed: true, status: "in_progress" }, mid);
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Check the course" })); });
      expect(screen.getByTestId("mission-course").textContent).toContain("47.6 m from its aim point. It is on course and needs no correction.");
      expect(screen.queryByRole("button", { name: "Schedule the correction" })).toBeNull();
    });

    it("offers to advance to what comes next", () => {
      const { onRunTo } = show({ ...real, committed: true, status: "in_progress" }, mid, { maneuvers: [maneuver({ id: "ins", role: "insertion", missionId: real.id, spacecraftId: real.spacecraftId, status: "planned", startS: p.insertion!.ignitionS, endS: p.insertion!.ignitionS })] });
      fireEvent.click(screen.getByRole("button", { name: "Advance to the insertion burn" }));
      expect(onRunTo).toHaveBeenCalledWith(p.insertion!.ignitionS - 60, expect.stringContaining("the insertion burn"));
    });
  });

  describe("back from the Moon", () => {
    const eagle = toBodyView(craft({ id: "craft-eagle", name: "Eagle", spacecraft: spacecraftBlock({ orbit: { ...leoOrbit, referenceBodyId: "body-moon", referenceBodyName: "Moon" } }) }));
    const mars = toBodyView({ ...earth, id: "body-mars", name: "Mars" });
    const home = { ...toBodyView(moon), primaryId: earth.id };

    it("Earth is the natural destination, at an altitude that suits it; for a spacecraft at Earth it is still the Moon", async () => {
      const api = fakeApi({ spacecraft: [eagle], missions: [] });
      const bodies = [mars, toBodyView(earth), home, eagle];
      const { unmount } = render(<MissionPanel api={api} bodies={bodies} nowS={0} selectedBodyId="craft-eagle" bodyName={name} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} />);
      fireEvent.click(screen.getByRole("button", { name: "New mission…" }));
      expect((screen.getByLabelText("Destination") as HTMLSelectElement).value).toBe(earth.id);
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create mission" })); });
      expect(api.createMission).toHaveBeenCalledWith({ name: "Eagle to Earth", spacecraftId: "craft-eagle", destinationBodyId: earth.id,
        objective: { type: "orbit", periapsisAltitudeM: 400e3, direction: "prograde", toleranceM: 50e3 } });
      unmount();
      const probe = toBodyView(craft());
      render(<MissionPanel api={fakeApi({ spacecraft: [probe], missions: [] })} bodies={[mars, toBodyView(earth), home, probe]} nowS={0} bodyName={name} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} />);
      fireEvent.click(screen.getByRole("button", { name: "New mission…" }));
      expect((screen.getByLabelText("Destination") as HTMLSelectElement).value).toBe("body-moon");
      expect((screen.getByLabelText(/Periapsis altitude/) as HTMLInputElement).value).toBe("100");
    });
  });

  it("says why the way home waits, while it waits", () => {
    const planned = parseMission(wire.homeward.planned), q = planned.plan!;
    const card = (days: number, nowS = 0) => {
      const departure = { ...q.departure, epochS: q.designedAtS + days * 86400, ignitionS: q.designedAtS + days * 86400 };
      const { unmount } = render(<MissionPanel api={fakeApi({ missions: [{ ...planned, plan: { ...q, departure } }] })} bodies={[toBodyView(earth), toBodyView(moon)]} nowS={nowS} bodyName={name} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} />);
      const [said, note] = [screen.queryByTestId("plan-wait")?.textContent ?? null, screen.getByTestId("mission-plan").textContent!];
      unmount();
      return { said, note };
    };
    expect(card(3.4).said).toContain("waits until leaving costs least");
    expect(card(0.1).said).toBeNull();
    expect(card(3.4, 4 * 86400).said).toBeNull();
    expect(card(0.1).note).toContain("periapsis found to less than 1 mm");
    expect(card(0.1).note).toContain("an ellipse down");
  });

  describe("to another spacecraft", () => {
    const planned = parseMission(wire.rendezvous.planned), flown = parseMission(wire.rendezvous.flown);
    const chaser = toBodyView(craft({ id: "craft-chaser", name: "Chaser" }));
    const station = toBodyView(craft({ id: "craft-station", name: "Station" }));
    const away = toBodyView(craft({ id: "craft-away", name: "Away", spacecraft: spacecraftBlock({ orbit: { ...leoOrbit, referenceBodyId: "body-moon", referenceBodyName: "Moon" } }) }));
    const label = (id: string) => ({ "craft-chaser": "Chaser", "craft-station": "Station" })[id] ?? name(id);
    const show = (missions: MissionDto[], spacecraft = [chaser, station], nowS = 0) => {
      const api = fakeApi({ spacecraft, missions });
      render(<MissionPanel api={api} bodies={[toBodyView(earth), toBodyView(moon), ...spacecraft]} nowS={nowS} selectedBodyId="craft-chaser" bodyName={label} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} />);
      return api;
    };

    it("asks for the target and the distance to keep, and for nothing that belongs to a planet", async () => {
      const api = show([], [chaser, away, station]);
      fireEvent.click(screen.getByRole("button", { name: "New mission…" }));
      fireEvent.change(screen.getByLabelText("Objective"), { target: { value: "rendezvous" } });
      const target = screen.getByLabelText("Meet") as HTMLSelectElement;
      expect([...target.options].map((o) => o.textContent)).toEqual(["Away", "Station"]);
      expect(target.value).toBe("craft-station"); // the one about the same body
      for (const gone of ["Direction", "Destination", /Periapsis altitude/, /Apoapsis altitude/]) expect(screen.queryByLabelText(gone)).toBeNull();
      fireEvent.change(screen.getByLabelText(/Distance to keep/), { target: { value: "500" } });
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create mission" })); });
      expect(api.createMission).toHaveBeenCalledWith({ name: "Chaser to Station", spacecraftId: "craft-chaser", destinationBodyId: "craft-station", objective: { type: "rendezvous", distanceM: 500 } });
    });

    it("is not offered while there is no other spacecraft", () => {
      show([], [chaser]);
      fireEvent.click(screen.getByRole("button", { name: "New mission…" }));
      expect([...(screen.getByLabelText("Objective") as HTMLSelectElement).options].map((o) => o.value)).toEqual(["orbit", "flyby"]);
    });

    it("is designed within a time, which may be left to the planner", async () => {
      const api = show([{ ...planned, status: "draft", plan: null }]);
      expect(screen.queryByLabelText("Transfer")).toBeNull();
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Design rendezvous" })); });
      expect(api.planMission).toHaveBeenLastCalledWith(planned.id, { burnMode: "impulsive" });
      fireEvent.change(screen.getByLabelText(/Arrive within/), { target: { value: "12" } });
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Design rendezvous" })); });
      expect(api.planMission).toHaveBeenLastCalledWith(planned.id, { burnMode: "impulsive", withinS: 43200 });
      fireEvent.change(screen.getByLabelText(/Arrive within/), { target: { value: "-1" } });
      expect((screen.getByRole("button", { name: "Design rendezvous" }) as HTMLButtonElement).disabled).toBe(true);
    });

    it("shows where it will stay and both burns, and nothing about a periapsis", () => {
      show([planned]);
      const card = screen.getByTestId("mission-card");
      expect(card.textContent).toContain("Chaser → Station · keep 1 km away");
      expect(screen.getByTestId("plan-stay").textContent).toBe("1 km ahead of it");
      expect(screen.getByTestId("plan-insertion").textContent).toBe("27.97 m/s");
      expect(screen.getByTestId("plan-total").textContent).toMatch(/^56\.06 m\/s of /);
      expect(screen.getByTestId("plan-lowest").textContent).toBe("400 km");
      expect(card.textContent).not.toContain("eriapsis");
    });

    it("tells the time of day of each stop, because they are hours apart", () => {
      render(<MissionPanel api={fakeApi({ spacecraft: [chaser, station], missions: [planned] })} bodies={[toBodyView(earth), chaser, station]} nowS={0} bodyName={label} disabled={false} halted={false}
        onPlay={() => {}} playing={false} onOpenWindows={() => {}} calendar={calendarFor("J2000.0")} />);
      // departure 16299.5 s and arrival 19120.6 s after 1 January 2000, 12:00
      expect(within(screen.getByTestId("mission-timeline")).getAllByRole("listitem").map((r) => r.textContent)).toEqual([
        "Departure burn1 Jan 2000, 16:31T − 4 h 32 min", "Arrival burn1 Jan 2000, 17:18", "Outcome checked1 Jan 2000, 18:53"]);
    });

    it("lists the course corrections beside the two burns", () => {
      show([{ ...planned, plan: { ...planned.plan!, corrections: [{ epochS: 17000, deltaVMPerS: 1.169, missDistanceM: 7920, propellantKg: 3.9 }, { epochS: 18000, deltaVMPerS: 0.02, missDistanceM: 60, propellantKg: 0.1 }] } }]);
      expect(screen.getByTestId("plan-corrections").textContent).toBe("1.169 m/s + 0.02 m/s");
    });

    it("a completed one shows both distances measured in the simulation", () => {
      show([flown], undefined, 1e6);
      expect(screen.getByTestId("mission-status").textContent).toBe("Completed");
      expect(screen.getByTestId("mission-checks").textContent).toContain("Distance one revolution later");
    });
  });

  it("creates a mission to the natural destination (a satellite of the body the spacecraft orbits) in SI units", async () => {
    const api = panel([]);
    fireEvent.click(screen.getByRole("button", { name: "New mission…" }));
    expect((screen.getByLabelText("Destination") as HTMLSelectElement).value).toBe("body-moon");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create mission" })); });
    expect(api.createMission).toHaveBeenCalledWith({
      name: "Explorer 1 to Moon", spacecraftId: "craft-111111111111", destinationBodyId: "body-moon",
      objective: { type: "orbit", periapsisAltitudeM: 100_000, direction: "prograde", toleranceM: 50_000 },
    });
  });

  it("a draft offers only to design the transfer, with the chosen options", async () => {
    const api = panel([mission()]);
    expect(screen.getByTestId("mission-status").textContent).toBe("Draft");
    expect(screen.queryByRole("button", { name: "Commit plan" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Transfer"), { target: { value: "fixed" } });
    fireEvent.change(screen.getByLabelText(/Flight time/), { target: { value: "3" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Design transfer" })); });
    expect(api.planMission).toHaveBeenCalledWith("msn-1", { burnMode: "impulsive", transferTimeS: 259200 });
  });

  it("a proposed plan is labelled a proposal, shows the planner's numbers, and can be committed", async () => {
    const api = panel([mission({ status: "planned", phase: "proposed (not committed)", plan, planRevision: 1 })]);
    expect(screen.getByTestId("mission-status").textContent).toBe("Planned · proposal");
    const facts = screen.getByTestId("mission-plan");
    expect(facts.textContent).toContain("Proposed plan (a prediction; nothing is scheduled yet)");
    expect(screen.getByTestId("plan-departure").textContent).toBe("3.115 km/s · T − 1 h 2 min");
    expect(screen.getByTestId("plan-insertion").textContent).toBe("815.6 m/s");
    expect(screen.getByTestId("plan-flight-time").textContent).toBe("4 d 0 h");
    expect(screen.getByTestId("plan-orbit").textContent).toBe("99.99 km to 100.1 km");
    expect(facts.textContent).toContain("Two-body estimate");
    expect(facts.textContent).toMatch(/gravitating bodies, impulsive burns\)/);
    expect(screen.queryByRole("button", { name: "Run the simulation" })).toBeNull();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Commit plan" })); });
    expect(api.commitMission).toHaveBeenCalledWith("msn-1");
  });

  it("a committed plan is scheduled, not completed: it offers to run or abort, never to commit again", () => {
    panel([mission({ status: "planned", phase: "awaiting departure", plan, committed: true, maneuverIds: ["mnv-1", "mnv-2"] })]);
    expect(screen.getByTestId("mission-status").textContent).toBe("Planned · scheduled");
    expect(screen.queryByRole("button", { name: "Commit plan" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Design/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Run the simulation" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Abort mission" })).toBeTruthy();
    expect(screen.queryByTestId("mission-outcome")).toBeNull();
  });

  it("a completed mission shows the checked conditions of the actual state and the plan-versus-simulation agreement", () => {
    panel([mission({
      status: "completed", phase: "orbit verified", plan, committed: true,
      checks: [{ id: "bound", label: "Bound orbit about the destination (eccentricity < 1)", ok: true, actual: 0.00004, target: "< 1", tolerance: null, unit: "" },
        { id: "periapsis", label: "Periapsis altitude within tolerance", ok: true, actual: 99_950, target: 100_000, tolerance: 50_000, unit: "m" }],
      agreement: [{ maneuverId: "mnv-2", role: "insertion", positionDifferenceM: 0.00003, velocityDifferenceMPerS: 1.8e-8, positionToleranceM: 1000, velocityToleranceMPerS: 1, ok: true }],
    })]);
    expect(screen.getByTestId("mission-status").textContent).toBe("Completed");
    const checks = within(screen.getByTestId("mission-checks")).getAllByRole("listitem");
    expect(checks.map((c) => c.getAttribute("data-ok"))).toEqual(["true", "true"]);
    expect(checks[1]!.textContent).toContain("actual 99.95 km, target 100 km ± 50 km");
    expect(screen.getByTestId("mission-agreement").textContent).toContain("Before the insertion");
    expect(screen.getByTestId("mission-agreement").textContent).toContain("Tolerance 1 km and 1 m/s");
    expect(screen.getByTestId("mission-outcome").textContent).toContain("hold in the simulated state, not only in the plan");
    expect(screen.queryByRole("button", { name: "Abort mission" })).toBeNull();
  });

  it("an unsuccessful mission says so and why, with the conditions that were not met", () => {
    panel([mission({
      status: "failed", phase: "failed", plan, committed: true, reasons: ["the spacecraft reached the destination but was not captured into orbit: bound orbit not met"],
      checks: [{ id: "bound", label: "Bound orbit about the destination (eccentricity < 1)", ok: false, actual: 1.31, target: "< 1", tolerance: null, unit: "" }],
    })]);
    expect(screen.getByTestId("mission-status").textContent).toBe("Unsuccessful");
    expect(screen.getByTestId("mission-reasons").textContent).toContain("was not captured into orbit");
    expect(within(screen.getByTestId("mission-checks")).getByRole("listitem").getAttribute("data-ok")).toBe("false");
    expect(screen.queryByTestId("mission-outcome")).toBeNull();
  });

  it("an unsupported mission is reported as unsupported with the planner's reason, and can be redesigned or deleted", () => {
    panel([mission({ status: "unsupported", phase: "not supported", reasons: ["Interplanetary transfers (escape, heliocentric cruise, arrival) are not implemented."] })]);
    expect(screen.getByTestId("mission-status").textContent).toBe("Unsupported");
    expect(screen.getByTestId("mission-reasons").textContent).toContain("not implemented");
    expect(screen.queryByTestId("mission-plan")).toBeNull();
    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();
  });

  it("a spacecraft with an open mission cannot be given a second one", () => {
    panel([mission({ status: "in_progress", committed: true, plan, phase: "coasting to Moon" })]);
    expect((screen.getByRole("button", { name: "New mission…" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId("mission-status").textContent).toBe("In progress");
    expect(screen.getByTestId("mission-phase").textContent).toBe("coasting to Moon");
  });
});

describe("a mission past a third body", () => {
  const planned = parseMission(wire.assist.planned), route = planned.plan!.kind === "assist" ? planned.plan!.route! : null!;
  const called = (id: string) => ({ "body-earth": "Earth", "body-venus": "Venus", "body-mercury": "Mercury", "body-sun": "Sun", "craft-mariner": "Mariner" })[id] ?? id;
  const panel = (m: MissionDto, api: SpaceflightApi, nowS: number) =>
    render(<MissionPanel api={api} bodies={[]} nowS={nowS} bodyName={called} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} />);

  it("shows the flyby of the plan and what it gives without fuel", () => {
    panel(planned, fakeApi({ missions: [planned] }), planned.createdAtS);
    expect(screen.getByTestId("mission-card").textContent).toContain("Mariner → Mercury, past Venus");
    expect(screen.getByTestId("plan-flyby").textContent).toContain("1,598.3 km up at 18.632 km/s");
    expect(screen.getByTestId("plan-free").textContent).toContain("4.514 km/s");
    expect(screen.getByTestId("plan-c3")).toBeTruthy();
    expect(screen.getByTestId("plan-trim").textContent).toContain("trims its course by itself");
    expect(screen.getByTestId("mission-plan").textContent).toContain("Flyby of Venus");
  });

  it("designs the same route again, another one past the same body, or the direct way", async () => {
    const api = fakeApi({ missions: [planned] });
    panel(planned, api, planned.createdAtS);
    const again = () => act(async () => { fireEvent.click(screen.getByRole("button", { name: "Design again" })); });
    await again();
    expect(api.planMission).toHaveBeenLastCalledWith("msn-1", { burnMode: "impulsive", viaBodyId: "body-venus", departureS: route.departureS, flybyS: route.flybyS, arrivalS: route.arrivalS });
    fireEvent.change(screen.getByLabelText("Transfer"), { target: { value: "nextRoute" } });
    await again();
    expect(api.planMission).toHaveBeenLastCalledWith("msn-1", { burnMode: "impulsive", viaBodyId: "body-venus" });
    fireEvent.change(screen.getByLabelText("Transfer"), { target: { value: "minimum" } });
    await again();
    expect(api.planMission).toHaveBeenLastCalledWith("msn-1", { burnMode: "impulsive" });
  });

  it("offers this route no longer once its departure has passed", () => {
    panel(planned, fakeApi({ missions: [planned] }), route.departureS + 1);
    const options = [...(screen.getByLabelText("Transfer") as HTMLSelectElement).options].map((o) => o.textContent);
    expect(options).toEqual(["The cheapest route past Venus", "Direct, the cheapest window", "Direct, fixed flight time"]);
  });

  it("compares plan and flight at the flyby and before the trim, with the tolerance of each", () => {
    const flown = parseMission(wire.assist.flown);
    panel(flown, fakeApi({ missions: [flown] }), flown.updatedAtS);
    const text = screen.getByTestId("mission-agreement").textContent!;
    for (const part of ["Before the departure", "At the flyby", "Before the trim", "Before the insertion", "after the flyby 50 km"]) expect(text).toContain(part);
  });

  it("describes the flyby and the trim as nodes: no burn, and one that is worked out on the way", () => {
    const nodes = wire.assist.nodes.map(parseManeuver), trim = nodes.find((n) => n.role === "trim")!;
    const ship = toBodyView(craft({ id: "craft-mariner", spacecraft: spacecraftBlock({ orbit: leoOrbit }) }));
    const show = (maneuvers: typeof nodes) => {
      cleanup();
      render(<ManeuverPanel api={fakeApi({ spacecraft: [ship], maneuvers })} craft={ship} nowS={planned.createdAtS} bodyName={called} disabled={false} halted={false} />);
      return screen.getAllByTestId("maneuver-node").map((n) => n.textContent!);
    };
    const texts = show(nodes);
    expect(texts.find((t) => t.startsWith("Flyby of Venus"))).toContain("no burn: its gravity turns the flight");
    expect(texts.find((t) => t.startsWith("Trim after Venus"))).toContain("a small burn, worked out when it is due");
    expect(show([{ ...trim, status: "executed", deltaVMagnitudeMPerS: 0.0035, frame: "inertial", deliveredDeltaVMPerS: 0.0035, propellantUsedKg: 0.02 }])[0]).toContain("(inertial)");
    expect(show([{ ...trim, status: "executed", deliveredDeltaVMPerS: 0, propellantUsedKg: 0 }])[0]).toContain("none was needed");
    const refused = show([{ ...trim, status: "executed", deliveredDeltaVMPerS: 0, propellantUsedKg: 0, failure: "too far from its planned course" }])[0]!;
    expect(refused).toContain("not made");
    expect(refused).toContain("too far from its planned course");
  });
});

describe("SpacecraftInspector", () => {
  const props = { onUpdate: vi.fn(async () => ({ ok: true as const })), onDelete: vi.fn(async () => ({ ok: true as const })), onSeparate: vi.fn(async () => ({ ok: true as const })), onFocus: vi.fn(), onOpenMissions: vi.fn() };

  it("shows the orbit and propulsion the backend reported, and that this is a spacecraft", () => {
    render(<SpacecraftInspector craft={toBodyView(craft())} {...props} />);
    expect(screen.getByTestId("spacecraft-kind").textContent).toBe("Spacecraft · orbiting Earth");
    expect(screen.getByTestId("readout-altitude").textContent).toBe("400 km");
    expect(screen.getByTestId("readout-orbital-speed").textContent).toBe("7.673 km/s");
    expect(screen.getByTestId("readout-period").textContent).toBe("1 h 32 min");
    expect(screen.getByTestId("readout-eccentricity").textContent).toBe("0.00000");
    expect(screen.getByTestId("readout-delta-v").textContent).toBe("7.102 km/s");
    expect(screen.getByTestId("readout-propellant").textContent).toBe("12,000 kg of 12,000 kg");
    expect(screen.getByTestId("element-inclination").textContent).toBe("51.6°");
    expect(screen.getByRole("meter", { name: "Propellant" }).getAttribute("aria-valuenow")).toBe("12000");
    expect(screen.queryByTestId("regime-note")).toBeNull();
  });

  it("warns about an escape or an impact trajectory in words", () => {
    const escaping = { ...leoOrbit, regime: "escape" as const, apoapsisAltitudeM: null, apoapsisRadiusM: null, periodS: null };
    const { rerender } = render(<SpacecraftInspector craft={toBodyView(craft({ spacecraft: spacecraftBlock({ orbit: escaping }) }))} {...props} />);
    expect(screen.getByTestId("spacecraft-kind").textContent).toBe("Spacecraft · leaving Earth");
    expect(screen.getByTestId("readout-apoapsis").textContent).toBe("none (escape)");
    expect(screen.getByTestId("regime-note").textContent).toContain("escape trajectory");
    rerender(<SpacecraftInspector craft={toBodyView(craft({ spacecraft: spacecraftBlock({ orbit: { ...leoOrbit, regime: "suborbital" } }) }))} {...props} />);
    expect(screen.getByTestId("regime-note").textContent).toContain("it will impact");
  });

  it("edits propulsion through the spacecraft route and asks before deleting", async () => {
    render(<SpacecraftInspector craft={toBodyView(craft())} {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit propulsion" }));
    fireEvent.change(screen.getByLabelText(/Propellant/, { selector: "input" }), { target: { value: "9000" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Apply" })); });
    expect(props.onUpdate).toHaveBeenCalledWith("craft-111111111111", { dryMassKg: 3000, propellantKg: 9000, thrustN: 50000, ispS: 450 });
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(props.onDelete).not.toHaveBeenCalled();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Delete spacecraft" })); });
    expect(props.onDelete).toHaveBeenCalledWith("craft-111111111111");
  });

  it("blocks edits while playing and shows the mission the spacecraft is flying", () => {
    render(<SpacecraftInspector craft={toBodyView(craft())} mission={mission({ status: "in_progress", committed: true, phase: "coasting to Moon" })}
      editBlockedReason="Pause to edit: changes are applied between steps." {...props} />);
    expect((screen.getByRole("button", { name: "Edit propulsion" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId("mission-status").textContent).toBe("In progress");
    expect(screen.getByText("coasting to Moon")).toBeTruthy();
  });
});

describe("a vehicle in stages", () => {
  const recorded = wire.stages;
  const apollo = toBodyView(parseBodyDto(recorded.created.body));
  const bodies = [toBodyView(earth), toBodyView(moon), apollo];
  const label = (id: string) => (id === "craft-apollo" ? "Apollo" : name(id));

  it("is put together on the form from the spacecraft down, and asked for in the order it burns", async () => {
    vi.useFakeTimers();
    const api = fakeApi({ previewOrbit: vi.fn(async () => ({ ok: true as const, value: parseOrbitPreview(recorded.preview) })) });
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth), toBodyView(moon)]} onSelect={() => {}} onCreated={() => {}} disabled={false} vehicles={vehicles} />);
    fireEvent.click(screen.getByRole("button", { name: "New spacecraft…" }));
    fireEvent.change(screen.getByLabelText("Vehicle"), { target: { value: "apollo-csm" } });
    fireEvent.click(screen.getByRole("button", { name: "Add a stage" }));
    fireEvent.change(screen.getByLabelText("Stage from"), { target: { value: "s-ivb" } });
    await settle();
    const own = { dryMassKg: 11929, propellantKg: 18411, thrustN: 91190, ispS: 314.5 };
    const sivb = { name: "S-IVB", dryMassKg: 13472, propellantKg: 109452, thrustN: 1033099, ispS: 421 };
    expect(api.previewOrbit).toHaveBeenLastCalledWith(expect.objectContaining({ propulsion: { ...own, stages: [sivb] } }));
    expect(screen.getByTestId("stage-share").textContent).toBe("adds 5.170 km/s"); // the backend's share of this stage
    expect(screen.getByTestId("performance-delta-v").textContent).toBe("8.049 km/s");

    fireEvent.click(screen.getByRole("button", { name: "Add another stage below" }));
    const lower = screen.getAllByTestId("stage-field")[1]!;
    fireEvent.change(within(lower).getByLabelText("Stage from"), { target: { value: "" } });
    fireEvent.change(within(lower).getByLabelText("Stage name"), { target: { value: "Booster" } });
    expect(screen.getAllByTestId("stage-field").map((f) => f.firstElementChild!.firstElementChild!.textContent)).toEqual(["S-IVB, burns last of these", "Booster, burns first"]);
    await settle();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create spacecraft" })); });
    expect(api.createSpacecraft).toHaveBeenCalledWith(expect.objectContaining({ ...own, stages: [{ name: "Booster", dryMassKg: 2000, propellantKg: 20000, thrustN: 100000, ispS: 450 }, sivb] }));
  });

  it("cannot be created while a stage is incomplete, and is a single vehicle again when the stage is removed", async () => {
    vi.useFakeTimers();
    const api = fakeApi();
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth)]} onSelect={() => {}} onCreated={() => {}} disabled={false} />);
    fireEvent.click(screen.getByRole("button", { name: "New spacecraft…" }));
    fireEvent.click(screen.getByRole("button", { name: "Add a stage" }));
    fireEvent.change(screen.getByLabelText(/Stage thrust/), { target: { value: "0" } });
    expect(screen.getByText("Every figure of a stage must be more than zero")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Create spacecraft" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Remove Stage 1" }));
    await settle();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create spacecraft" })); });
    expect("stages" in (api.createSpacecraft as ReturnType<typeof vi.fn>).mock.calls[0]![0]).toBe(false);
  });

  it("offers no more stages than the backend takes", () => {
    render(<SpacecraftPanel api={fakeApi()} bodies={[toBodyView(earth)]} onSelect={() => {}} onCreated={() => {}} disabled={false} />);
    fireEvent.click(screen.getByRole("button", { name: "New spacecraft…" }));
    for (let i = 0; i < 4; i++) fireEvent.click(screen.getByRole("button", { name: /^Add a/ }));
    expect(screen.getAllByTestId("stage-field")).toHaveLength(4);
    expect(screen.queryByRole("button", { name: /^Add a/ })).toBeNull();
    expect(stageRequest([])).toEqual([]);
  });

  it("suggests a stage, not a tank, when no tank is large enough, and says what to change when there already is one", async () => {
    vi.useFakeTimers();
    const short = { ...orbitPreview.performance!, propellantForRequiredKg: null };
    const api = fakeApi({ previewOrbit: vi.fn(async () => ({ ok: true as const, value: { ...orbitPreview, performance: short } })) });
    const prefill = { centralBodyId: earth.id, altitudeKm: "300", inclinationDeg: "33.5", raanDeg: "336", requiredDeltaVMPerS: 90_000, nonce: 1 };
    render(<SpacecraftPanel api={api} bodies={[toBodyView(earth)]} onSelect={() => {}} onCreated={() => {}} disabled={false} prefill={prefill} />);
    await settle();
    expect(screen.getByTestId("performance").textContent).toContain("choose a higher specific impulse, or add a stage");
    fireEvent.click(screen.getByRole("button", { name: "Add a stage" }));
    await settle();
    expect(screen.getByTestId("performance").textContent).toContain("Give a stage more propellant, or add another stage.");
    expect(screen.queryByRole("button", { name: "Fill the tanks for it" })).toBeNull();
  });

  const inspect = (o: Partial<Parameters<typeof SpacecraftInspector>[0]> = {}) => {
    const onSeparate = vi.fn(async () => ({ ok: true as const }));
    render(<SpacecraftInspector craft={apollo} onUpdate={vi.fn()} onDelete={vi.fn()} onSeparate={onSeparate} onFocus={() => {}} onOpenMissions={() => {}} {...o} />);
    return onSeparate;
  };

  it("stands in the inspector as it is built: the spacecraft on top, the stage that burns next at the bottom", () => {
    inspect();
    const parts = within(screen.getByTestId("stage-stack")).getAllByRole("listitem");
    expect(parts.map((p) => p.textContent)).toEqual([
      "Apollo, the spacecraft itself18,411 kg of 18,411 kg", "S-IVB, adds 5.170 km/s109,452 kg of 109,452 kg",
    ]);
    expect(screen.getByTestId("readout-delta-v").textContent).toBe("8.049 km/s"); // of the whole vehicle
    expect(screen.getByTestId("stage-next").textContent).toBe("S-IVB");
    expect(screen.getByRole("meter", { name: "Propellant of S-IVB" }).getAttribute("aria-valuenow")).toBe("109452");
  });

  it("separates a stage only after saying what goes with it", async () => {
    const onSeparate = inspect();
    fireEvent.click(screen.getByRole("button", { name: "Separate S-IVB…" }));
    const question = screen.getByRole("group", { name: "Separate S-IVB?" });
    expect(question.textContent).toContain("leaves with 109,452 kg of propellant and cannot be attached again");
    expect(onSeparate).not.toHaveBeenCalled();
    fireEvent.click(within(question).getByRole("button", { name: "Keep it" }));
    fireEvent.click(screen.getByRole("button", { name: "Separate S-IVB…" }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Separate S-IVB" })); });
    expect(onSeparate).toHaveBeenCalledWith("craft-apollo");
    cleanup();
    inspect({ craft: toBodyView(parseBodyDto(recorded.separated)) });
    expect(screen.queryByTestId("stage-stack")).toBeNull();
    expect(screen.getByTestId("readout-propellant").textContent).toBe("18,411 kg of 18,411 kg");
  });

  it("does not come apart while it burns or while editing is blocked, and shows a refusal", async () => {
    inspect({ craft: { ...apollo, spacecraft: { ...apollo.spacecraft!, thrusting: true } } });
    expect((screen.getByRole("button", { name: "Separate S-IVB…" }) as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    inspect({ editBlockedReason: "Pause to edit" });
    expect((screen.getByRole("button", { name: "Separate S-IVB…" }) as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    inspect({ onSeparate: vi.fn(async () => ({ ok: false as const, error: "the spacecraft is burning" })) });
    fireEvent.click(screen.getByRole("button", { name: "Separate S-IVB…" }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Separate S-IVB" })); });
    expect(screen.getByRole("alert").textContent).toBe("the spacecraft is burning");
  });

  it("burns by hand on its stage even when the spacecraft itself has no engine, and drops the stage only when asked to", async () => {
    vi.useFakeTimers();
    const api = fakeApi();
    const probe = { ...apollo, spacecraft: { ...apollo.spacecraft!, ispS: 0, thrustN: 0, propellantKg: 0 } };
    render(<ManeuverPanel api={api} craft={probe} nowS={0} bodyName={label} disabled={false} halted={false} />);
    fireEvent.change(screen.getByLabelText(/Prograde/), { target: { value: "100" } });
    await settle();
    expect(api.previewManeuver).toHaveBeenLastCalledWith("craft-apollo", { at: "now", mode: "impulsive", progradeMPerS: 100, normalMPerS: 0, radialMPerS: 0 });
    fireEvent.click(screen.getByLabelText(/Drop S-IVB after this burn/));
    await settle();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Burn now" })); });
    expect(api.addManeuver).toHaveBeenCalledWith("craft-apollo", expect.objectContaining({ separateAfter: true }));
  });

  it("a node says that it ends with the separation, until it has", () => {
    const node = parseManeuver(recorded.node);
    const list = (status: "planned" | "executed") => {
      const { unmount } = render(<ManeuverPanel api={fakeApi({ maneuvers: [{ ...node, status }] })} craft={apollo} nowS={0} bodyName={label} disabled={false} halted={false} />);
      const text = screen.getByTestId("maneuver-node").textContent;
      unmount();
      return text;
    };
    expect(list("planned")).toContain("finite, then the stage is dropped");
    expect(list("executed")).not.toContain("dropped");
  });

  it("a mission can drop the stage after its departure, and the plan says what is dropped where", async () => {
    const planned = parseMission(recorded.planned);
    const api = fakeApi({ spacecraft: [apollo], missions: [planned] });
    render(<MissionPanel api={api} bodies={bodies} nowS={0} bodyName={label} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} />);
    expect(screen.getAllByTestId("plan-drops").map((d) => d.parentElement!.textContent)).toEqual(["Drops S-IVBafter the departure burn, 27,579 kg unused"]);
    fireEvent.click(screen.getByLabelText(/Drop S-IVB after the departure burn/));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Design again" })); });
    expect(api.planMission).toHaveBeenLastCalledWith("msn-1", { burnMode: "impulsive", separateAfterDeparture: true });
    cleanup();
    const inBurn = { ...planned, plan: { ...planned.plan!, departure: { ...planned.plan!.departure, stagesDropped: [{ name: "S-IVB", propellantLeftKg: 0 }] } } as TransferPlanDto };
    render(<MissionPanel api={fakeApi({ spacecraft: [toBodyView(craft({ id: "craft-apollo" }))], missions: [inBurn] })} bodies={bodies} nowS={0} bodyName={label} disabled={false} halted={false} onPlay={() => {}} playing={false} onOpenWindows={() => {}} />);
    expect(screen.getByTestId("plan-drops").textContent).toBe("in the departure burn, once empty");
    expect(screen.queryByLabelText(/Drop S-IVB/)).toBeNull(); // nothing below it any more
  });
});

describe("event descriptions", () => {
  it("a separation says whether the stage was empty or asked to go", () => {
    const asked = parseEventDto(wire.stages.event) as SeparationEventDto;
    const label = (id: string) => (id === "craft-apollo" ? "Apollo" : id);
    expect(describeEvent(asked, label)).toBe("Apollo separated from S-IVB, which had 109,452 kg of propellant left");
    expect(describeEvent({ ...asked, reason: "empty", propellantLeftKg: 0 }, label)).toBe("Apollo used up S-IVB and dropped it");
  });

  it("a burn and a contact are described from the backend's fields", () => {
    const burn = { id: "burn-1", type: "maneuver" as const, simulationTimeS: 10, bodyIds: ["craft-111111111111"], maneuverId: "mnv-1", phase: "impulse" as const, mode: "impulsive" as const,
      referenceBodyId: earth.id, commandedDeltaVMPerS: 150, deliveredDeltaVMPerS: 150, propellantUsedKg: 501, missionId: null, label: "raise" };
    expect(describeEvent(burn, name)).toBe("Explorer 1: impulsive burn, 150.0 m/s delivered of 150.0 m/s commanded (frame of Earth)");
    expect(describeEvent({ ...burn, phase: "ignition" }, name)).toContain("ignited its engine for a 150.0 m/s burn");
    const contact = { id: "halt-2", type: "contact" as const, simulationTimeS: 99, estimatedContactTimeS: 99, bodyIds: ["craft-111111111111", earth.id], relativeSpeedMPerS: 7933, refined: true, involvesSpacecraft: true };
    expect(describeEvent(contact, name)).toContain("Explorer 1 and Earth came into contact at 7.93e+3 m/s");
    expect(describeEvent(contact, name)).toContain("nothing was merged or broken");
  });
});
