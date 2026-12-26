// Flattened planets and air in the interface: switched on through the backend, said to act where they are known, and shown on the spacecraft.
// Against real answers of the backend (src/test/flightWire.json, `forces`).
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { parseBodyDto, parseOrbitPreview, parseSpacecraftForces } from "../../api/parse";
import type { SpaceflightApi } from "../../sim/spaceflight/useSpaceflight";
import { formatDrift, splitSmall } from "../../sim/spaceflight/format";
import { toBodyView } from "../../sim/viewModel";
import { craft } from "../../test/flightFixtures";
import { earth } from "../../test/fixtures";
import wire from "../../test/flightWire.json";
import { SpacecraftForces } from "./SpacecraftForces";
import { SpacecraftInspector } from "./SpacecraftInspector";
import { SpacecraftPanel } from "./SpacecraftPanel";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const off = parseSpacecraftForces(wire.forces.read);
const on = parseSpacecraftForces(wire.forces.changed);
const station = toBodyView(parseBodyDto(wire.forces.probe));
const planet = { ...toBodyView(earth), id: "body-earth" };
const moon = { ...planet, id: "body-moon", name: "Moon" };
const names = (id: string) => id.replace("body-", "").replace(/^./, (x) => x.toUpperCase());
const box = (name: string) => screen.getByRole("checkbox", { name, hidden: true }) as HTMLInputElement;

describe("the switches", () => {
  it("are off at first, say where each force is known, and ask the backend for the one that was clicked", async () => {
    const onChange = vi.fn(async () => ({ ok: true as const, value: on }));
    render(<SpacecraftForces forces={off} bodyName={names} onChange={onChange} disabled={false} />);
    expect(screen.getByTestId("forces-summary").textContent).toBe("none");
    expect([box("Flattened planets").checked, box("Air resistance").checked]).toEqual([false, false]);
    expect(screen.getByText(/Here: Mercury, Venus, Earth, Mars, Jupiter, Saturn, Uranus and Neptune\./)).toBeTruthy();
    expect(screen.getByText(/Here: Earth\./)).toBeTruthy();
    await act(async () => { fireEvent.click(box("Air resistance")); });
    expect(onChange.mock.calls).toEqual([[{ drag: true }]]);
  });

  it("show the backend's state, not the click: a refusal leaves the switch as it was and says why", async () => {
    const refuse = vi.fn(async () => ({ ok: false as const, error: "Pause the simulation first." }));
    const { rerender } = render(<SpacecraftForces forces={off} bodyName={names} onChange={refuse} disabled={false} />);
    await act(async () => { fireEvent.click(box("Flattened planets")); });
    expect(box("Flattened planets").checked).toBe(false);
    expect(screen.getByRole("alert").textContent).toBe("Pause the simulation first.");
    rerender(<SpacecraftForces forces={on} bodyName={names} onChange={refuse} disabled={false} />);
    expect(screen.getByTestId("forces-summary").textContent).toBe("flattened planets, air resistance");
  });

  it("cannot be switched on where nothing is known, but can still be switched off", () => {
    const nowhere = { oblateness: false, drag: true, flattenedBodyIds: [], airBodyIds: [] };
    render(<SpacecraftForces forces={nowhere} bodyName={names} onChange={vi.fn()} disabled={false} />);
    expect([box("Flattened planets").disabled, box("Air resistance").disabled]).toEqual([true, false]);
    expect(screen.getByText(/It is known for Earth only, and Earth is not here/)).toBeTruthy();
  });
});

describe("a new spacecraft", () => {
  const open = async (o: Partial<SpaceflightApi> = {}, bodies = [planet, moon]) => {
    vi.useFakeTimers();
    const api = {
      spacecraft: [], maneuvers: [], missions: [], trajectories: {}, planning: false, forcesOn: on,
      createSpacecraft: vi.fn(async () => ({ ok: true as const, value: { body: craft(), warnings: [] } })),
      previewOrbit: vi.fn(async () => ({ ok: true as const, value: parseOrbitPreview(wire.forces.preview) })),
      readForces: vi.fn(async () => ({ ok: true as const, value: on })), changeForces: vi.fn(), ...o,
    } as unknown as SpaceflightApi;
    const view = render(<SpacecraftPanel api={api} bodies={bodies} onSelect={() => {}} onCreated={() => {}} disabled={false} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    fireEvent.click(screen.getByRole("button", { name: "New spacecraft…" }));
    return { api, ...view };
  };

  it("is introduced as what it is: the air counts only where it is switched on", async () => {
    await open();
    expect(screen.getByText(/^No spacecraft yet/).textContent).toMatch(/moves only by gravity, its own burns and the resistance of air\.$/);
    cleanup();
    await open({ forcesOn: off });
    expect(screen.getByText(/^No spacecraft yet/).textContent).toMatch(/moves only by gravity and its own burns\.$/);
  });

  it("can have its plane given on the planet's equator, and shows how fast the bulge will turn it", async () => {
    const { api } = await open();
    fireEvent.change(screen.getByLabelText("Orbit plane"), { target: { value: ":equator" } });
    fireEvent.change(screen.getByLabelText(/^Inclination/), { target: { value: "51.64" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(350); });
    expect(api.previewOrbit).toHaveBeenLastCalledWith(expect.objectContaining({ orbit: {
      centralBodyId: "body-earth", periapsisAltitudeM: 300_000, eccentricity: 0, argPeriapsisDeg: 0, trueAnomalyDeg: 0, inclinationDeg: 51.64, raanDeg: 0, anglesFrom: "equator",
    } }));
    expect(screen.getByTestId("preview-node-drift").textContent).toBe("−4.965° a day"); // the ISS: about five degrees west a day
    expect(screen.getByText(/Angles are measured from Earth's equator/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Orbit about"), { target: { value: "body-moon" } }); // the Moon's equator is not known
    expect((screen.getByLabelText("Orbit plane") as HTMLSelectElement).value).toBe("");
    expect(screen.queryByText(/equator$/)).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(350); });
    expect(JSON.stringify(vi.mocked(api.previewOrbit).mock.lastCall)).not.toContain("anglesFrom");
  });

  it("carries the area and coefficient that were typed, and none when they were left alone", async () => {
    const { api } = await open();
    fireEvent.change(screen.getByLabelText(/Area facing the air/), { target: { value: "25" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(350); });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create spacecraft" })); });
    expect(api.createSpacecraft).toHaveBeenCalledWith(expect.objectContaining({ dragAreaM2: 25 }));
    expect(vi.mocked(api.createSpacecraft).mock.calls[0]![0]).not.toHaveProperty("dragCoefficient");
  });

  it("asks again what is known when a body changes, and still works when that question fails", async () => {
    const readForces = vi.fn(async () => ({ ok: false as const, error: "offline" }));
    const { api, rerender } = await open({ readForces });
    expect(readForces).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("forces-summary")).toBeNull();
    rerender(<SpacecraftPanel api={api} bodies={[{ ...planet, massKg: 1e25 }, moon]} onSelect={() => {}} onCreated={() => {}} disabled={false} />);
    expect(readForces).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("button", { name: "Create spacecraft" })).toBeTruthy();
  });
});

describe("the inspector", () => {
  const props = { onUpdate: vi.fn(async () => ({ ok: true as const })), onDelete: vi.fn(), onSeparate: vi.fn(), onFocus: vi.fn(), onOpenMissions: vi.fn() };

  it("shows the equator's angles, how the plane turns and what the air takes", () => {
    render(<SpacecraftInspector craft={station} {...props} />);
    expect(screen.getByTestId("element-equator-inclination").textContent).toBe("51.64°");
    expect(screen.getByTestId("element-node-drift").textContent).toBe("−4.965° a day");
    expect(screen.getByTestId("air-loss").textContent).toBe("0.779 m");
    expect(screen.getByText("10 m², 2.2")).toBeTruthy();
    expect([screen.getByTestId("air-density").textContent, screen.getByTestId("air-drag").textContent]).toEqual(["2.0 × 10−12 kg/m³", "7.9 × 10−8 m/s²"]); // the power is raised
    expect(screen.getByText(/Other bodies and the bulge of Earth perturb it/)).toBeTruthy();
  });

  it("says nothing about either where they do not act", () => {
    render(<SpacecraftInspector craft={toBodyView(craft())} {...props} />);
    expect(screen.queryByTestId("air-loss")).toBeNull();
    expect(screen.queryByTestId("element-node-drift")).toBeNull();
    expect(screen.queryByTestId("element-equator-inclination")).toBeNull();
  });

  it("changes the area through the spacecraft route", async () => {
    render(<SpacecraftInspector craft={station} {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit propulsion" }));
    fireEvent.change(screen.getByLabelText(/Area facing the air/), { target: { value: "40" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Apply" })); });
    expect(props.onUpdate).toHaveBeenCalledWith("craft-station", { dryMassKg: 3000, propellantKg: 12000, thrustN: 50000, ispS: 450, dragAreaM2: 40 });
  });
});

it("writes very small quantities with a power of ten and others plainly", () => {
  expect([1.225, 9.8067, 0.0312, 0].map(splitSmall)).toEqual(["1.2", "9.8", "0.031", "0"].map((digits) => ({ digits, power: null })));
  expect([0.00312, 2.24e-10].map(splitSmall)).toEqual([{ digits: "3.1", power: -3 }, { digits: "2.2", power: -10 }]);
});

it("writes a turning rate with its sign", () => {
  expect([0.9856, -7.4, -15.25, 1e-5, 0, null].map(formatDrift)).toEqual(["+0.986° a day", "−7.400° a day", "−15.3° a day", "less than 0.001° a day", "0° a day", "—"]);
});
