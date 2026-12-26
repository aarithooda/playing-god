// Changing an orbit by goal: what is asked of the backend, that a proposal is never taken for something scheduled, and when it is dropped.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { parseOrbitChange } from "../../api/parse";
import { buildSpaceflightScene } from "../../sim/spaceflight/useSpaceflight";
import { toBodyView } from "../../sim/viewModel";
import { craft } from "../../test/flightFixtures";
import { earth } from "../../test/fixtures";
import wire from "../../test/flightWire.json";
import { OrbitChangeForm } from "./OrbitChangeForm";

afterEach(cleanup);
const real = parseOrbitChange(wire.orbitChange); // a transfer and an arrival burn, 114.0 m/s
const now = real.burns[0]!.startS - 600;
const moon = { ...earth, id: "body-moon", name: "Moon", bodyType: "moon" as const, primaryId: earth.id };
const bodies = [toBodyView(earth), toBodyView(moon), toBodyView(craft())];

function setup(result: unknown = { ok: true, value: real }) {
  const changeOrbit = vi.fn(async () => result as never);
  const onProposal = vi.fn();
  const view = (o: { nowS?: number; mass?: number } = {}) => (
    <OrbitChangeForm api={{ changeOrbit }} craft={toBodyView(craft(o.mass ? { massKg: o.mass } : {}))} bodies={bodies} nowS={o.nowS ?? now} disabled={false} halted={false} onProposal={onProposal} />
  );
  const { rerender } = render(view());
  return { changeOrbit, onProposal, again: (o: { nowS?: number; mass?: number }) => rerender(view(o)) };
}
const press = async (name: string) => { await act(async () => { fireEvent.click(screen.getByRole("button", { name })); }); };
const pick = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("OrbitChangeForm", () => {
  it("asks for each goal with exactly the fields the backend accepts for it", async () => {
    const { changeOrbit } = setup({ ok: false, error: "not now" });
    const asked = async () => { await press("Work out the burns"); return (changeOrbit.mock.lastCall as unknown as unknown[])[1]; };
    expect(await asked()).toEqual({ goal: "circularize", at: "best", mode: "impulsive", execute: false });
    pick("Change the orbit", "apoapsis"); pick(/^Altitude/, "1500");
    expect(await asked()).toEqual({ goal: "apoapsis", altitudeM: 1_500_000, mode: "impulsive", execute: false });
    pick("Change the orbit", "orbit"); pick(/Highest altitude/, "35786"); pick("Engine", "finite");
    expect(await asked()).toEqual({ goal: "orbit", altitudeM: 1_500_000, apoapsisAltitudeM: 35_786_000, mode: "finite", execute: false });
    pick("Change the orbit", "inclination"); pick(/New inclination/, "51.6");
    expect(await asked()).toEqual({ goal: "inclination", inclinationDeg: 51.6, mode: "finite", execute: false });
    pick("Change the orbit", "plane");
    expect(await asked()).toEqual({ goal: "plane", planeOfBodyId: "body-moon", mode: "finite", execute: false });
    pick("Change the orbit", "escape"); pick(/Speed left/, "3");
    expect(await asked()).toEqual({ goal: "escape", excessSpeedMPerS: 3000, mode: "finite", execute: false });
    expect(screen.getByRole("alert").textContent).toBe("not now");
  });

  it("does not ask with values that make no sense", () => {
    setup();
    pick("Change the orbit", "orbit"); pick(/Lowest altitude/, "500"); pick(/Highest altitude/, "400");
    expect((screen.getByRole("button", { name: "Work out the burns" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the burns as a proposal, hands it to the scene, and schedules only when told to", async () => {
    const { changeOrbit, onProposal } = setup();
    await press("Work out the burns");
    const burns = screen.getAllByTestId("orbit-change-burn");
    expect(burns).toHaveLength(2);
    expect(burns[0]!.textContent).toContain("Transfer burn57.22 m/s · T − 10 min 0 s");
    expect(screen.getByTestId("orbit-change-total").textContent).toBe("114 m/s of 8.989 km/s");
    expect(screen.getByText(/Nothing is scheduled yet/)).toBeTruthy();
    expect(onProposal).toHaveBeenLastCalledWith(real);
    expect(changeOrbit).toHaveBeenCalledTimes(1);
    await press("Schedule these burns");
    expect(changeOrbit).toHaveBeenLastCalledWith("craft-111111111111", { goal: "circularize", at: "best", mode: "impulsive", execute: true });
    expect(screen.queryByTestId("orbit-change")).toBeNull();
    expect(onProposal).toHaveBeenLastCalledWith(null);
  });

  it("drops a proposal when the question changes, its first burn has gone by, or the spacecraft burned", async () => {
    const { again } = setup();
    await press("Work out the burns");
    pick("Engine", "finite");
    expect(screen.queryByTestId("orbit-change")).toBeNull();
    await press("Work out the burns");
    again({ nowS: now + 599 });
    expect(screen.getByTestId("orbit-change")).toBeTruthy();
    again({ nowS: now + 601 });
    expect(screen.queryByTestId("orbit-change")).toBeNull();
    again({});
    await press("Work out the burns");
    again({ mass: 14_000 });
    expect(screen.queryByTestId("orbit-change")).toBeNull();
  });

  it("does not offer to schedule what the tanks cannot give, and says when nothing is needed", async () => {
    setup({ ok: true, value: { ...real, feasible: false } });
    await press("Work out the burns");
    expect(screen.getByText("Not enough propellant for all of it.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Schedule these burns" }) as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    setup({ ok: true, value: { ...real, burns: [], totalDeltaVMPerS: 0 } });
    await press("Work out the burns");
    expect(screen.getByText(/already like that/)).toBeTruthy();
  });
});

describe("a proposed orbit change in the scene", () => {
  it("is drawn as planned lines about the body, the final orbit clearly and the way there faintly", () => {
    const scene = buildSpaceflightScene(bodies, [], {}, null, false, now, { ...real, referenceBodyId: earth.id, burns: real.burns.map((b) => ({ ...b, after: { ...b.after, referenceBodyId: earth.id } })) })!;
    expect(scene.plans.map((p) => [p.legs.map((l) => l.frameBodyId), p.committed, p.places.length])).toEqual([[[earth.id], false, 0], [[earth.id], true, 0]]);
    const radii = scene.plans[1]!.legs[0]!.points.map((p) => Math.hypot(...p));
    expect(Math.min(...radii)).toBeCloseTo(real.after.periapsisRadiusM!, -1);
    expect(Math.max(...radii)).toBeCloseTo(real.after.apoapsisRadiusM!, -1);
    expect(buildSpaceflightScene(bodies, [], {}, null, false, now, null)!.plans).toEqual([]);
  });
});
