// The launch-window explorer over a real survey recorded from the backend: what it asks for, what can be chosen, and the three steps that turn
// a chosen window into a mission.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FlybyRouteRequestDto, FlybyRoutesDto, TransferWindowRequestDto } from "../../api/types";
import { parseFlybyRoutes, parseMission, parseTransferWindows } from "../../api/parse";
import { calendarFor } from "../../sim/calendar";
import { leadTime } from "../../sim/spaceflight/porkchop";
import type { SpaceflightApi } from "../../sim/spaceflight/useSpaceflight";
import { useWindowExplorer } from "../../sim/spaceflight/useWindowExplorer";
import { toBodyView, type BodyView } from "../../sim/viewModel";
import { earth, sun } from "../../test/fixtures";
import { craft, leoOrbit, spacecraftBlock } from "../../test/flightFixtures";
import wire from "../../test/flightWire.json";
import { WindowExplorer } from "./WindowExplorer";

// jsdom has no canvas; the painting itself is tested in porkchop.test.ts
beforeEach(() => { vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const survey = parseTransferWindows(wire.windows);
const best = survey.opportunities[0]!;
const calendar = calendarFor("J2000.0")!;
const planet = (id: string, name: string, x: number): BodyView => ({ ...toBodyView(earth), id, name, kind: "planet", primaryId: "body-sun", positionM: { x, y: 0, z: 0 } });
const bodies = [
  { ...toBodyView(sun), id: "body-sun", kind: "star" as const, primaryId: undefined },
  planet("body-earth", "Earth", 1.5e11), planet("body-mars", "Mars", 2.28e11), planet("body-jupiter", "Jupiter", 7.8e11),
];
const ship = toBodyView(craft({ spacecraft: spacecraftBlock({ orbit: { ...leoOrbit, referenceBodyId: "body-earth" } }) }));

function show(o: { nowS?: number; api?: Partial<SpaceflightApi>; bodies?: BodyView[] } = {}) {
  const surveyWindows = vi.fn(async (_: TransferWindowRequestDto) => ({ ok: true as const, value: survey }));
  const mission = parseMission(wire.mission);
  const api = {
    spacecraft: [], missions: [], maneuvers: [], surveyWindows,
    createMission: vi.fn(async () => ({ ok: true as const, value: { ...mission, plan: null } })),
    planMission: vi.fn(async () => ({ ok: true as const, value: mission })),
    ...o.api,
  } as unknown as SpaceflightApi;
  const onRunTo = vi.fn(), onNewCraft = vi.fn(), onPlanned = vi.fn();
  const Harness = () => {
    const state = useWindowExplorer(api);
    return <WindowExplorer state={state} api={api} bodies={o.bodies ?? bodies} nowS={o.nowS ?? 0} calendar={calendar} bodyName={(id) => (o.bodies ?? bodies).find((b) => b.id === id)?.name ?? id}
      disabled={false} halted={false} moving={false} onRunTo={onRunTo} onNewCraft={onNewCraft} onPlanned={onPlanned} />;
  };
  render(<Harness />);
  return { api, surveyWindows, onRunTo, onNewCraft, onPlanned, mission };
}
const settle = () => act(async () => {});
const press = (name: string | RegExp) => act(async () => { fireEvent.click(screen.getByRole("button", { name })); });

describe("the launch-window explorer", () => {
  it("surveys Earth to Mars by itself, in SI units, and chooses the best window", async () => {
    const { surveyWindows } = show();
    await settle();
    expect(surveyWindows.mock.calls).toEqual([[{ originBodyId: "body-earth", destinationBodyId: "body-mars", parkingAltitudeM: 300_000, periapsisAltitudeM: 400_000, capture: "circular" }]]);
    const rows = within(screen.getByRole("table", { name: "Best windows" })).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(survey.opportunities.length);
    expect(rows[0]!.getAttribute("data-chosen")).toBe("true");
    expect(screen.getByTestId("chosen-departure").textContent).toBe(calendar.date(best.departureS));
  });

  it("a chosen period is counted from now, and an impossible one cannot be searched", async () => {
    const { surveyWindows } = show({ nowS: 1000 });
    await settle();
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "custom" } });
    fireEvent.change(screen.getByLabelText(/Leave after/), { target: { value: "10" } });
    await press("Find windows");
    expect(surveyWindows.mock.lastCall![0]).toMatchObject({ earliestDepartureS: 1000 + 10 * 86400, departureSpanS: 800 * 86400, minFlightS: 100 * 86400, maxFlightS: 400 * 86400 });
    fireEvent.change(screen.getByLabelText(/Flight up to/), { target: { value: "50" } });
    expect((screen.getByRole("button", { name: "Find windows" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("a window is chosen in the list or on the chart, and the arrow keys move it by one cell without moving the camera", async () => {
    show();
    await settle();
    await press("Choose window 2");
    expect(screen.getByTestId("chosen-departure").textContent).toBe(calendar.date(survey.opportunities[1]!.departureS));
    fireEvent.click(screen.getByRole("button", { name: /^Window 1: leave/ }));
    expect(screen.getByTestId("chosen-departure").textContent).toBe(calendar.date(best.departureS));
    const camera = vi.fn();
    window.addEventListener("keydown", camera);
    fireEvent.keyDown(screen.getByTestId("porkchop"), { key: "ArrowRight" });
    window.removeEventListener("keydown", camera);
    expect(camera).not.toHaveBeenCalled();
    const nearest = survey.departuresS.reduce((a, t, k) => (Math.abs(t - best.departureS) < Math.abs(survey.departuresS[a]! - best.departureS) ? k : a), 0);
    expect(screen.getByTestId("chosen-departure").textContent).toBe(calendar.date(survey.departuresS[nearest + 1]!));
  });

  it("far from the window: advances to shortly before it, and offers a spacecraft in the plane the departure needs", async () => {
    const { onRunTo, onNewCraft } = show();
    await settle();
    await press("Advance to the window");
    expect(onRunTo).toHaveBeenCalledWith(best.departureS - leadTime(best.arrivalS - best.departureS), "the window to Mars");
    await press("New spacecraft in this plane…");
    const prefill = onNewCraft.mock.calls[0]![0];
    expect(prefill).toMatchObject({ centralBodyId: "body-earth", requiredDeltaVMPerS: best.totalDeltaVMPerS });
    expect(Number(prefill.inclinationDeg)).toBeCloseTo(best.parkingPlane.inclinationDeg, 3);
    expect(Number(prefill.raanDeg)).toBeCloseTo(best.parkingPlane.raanDeg, 3);
    expect((screen.getByRole("button", { name: "Design transfer" }) as HTMLButtonElement).disabled).toBe(true); // nothing to fly it with
  });

  it("at the window with a spacecraft: creates the mission and designs the transfer for exactly this window", async () => {
    const { api, onPlanned, mission } = show({ nowS: best.departureS - 3600, api: { spacecraft: [ship] } });
    await settle();
    expect(screen.getByTestId("journey-step-1").getAttribute("data-done")).toBe("true");
    await press("Design transfer");
    expect(api.createMission).toHaveBeenCalledWith(expect.objectContaining({ spacecraftId: ship.id, destinationBodyId: "body-mars", objective: expect.objectContaining({ type: "orbit" }) }));
    expect(api.planMission).toHaveBeenCalledWith(mission.id, { departureS: best.departureS, arrivalS: best.arrivalS });
    expect(onPlanned).toHaveBeenCalledWith(mission.id);
  });

  it("says why no transfer was found, and that a window has passed", async () => {
    const failed = { ...parseMission(wire.mission), plan: null, reasons: ["the spacecraft has 1.2 km/s and needs 6.2 km/s"] };
    const { onPlanned } = show({ nowS: best.departureS - 3600, api: { spacecraft: [ship], planMission: vi.fn(async () => ({ ok: true as const, value: failed })) } });
    await settle();
    await press("Design transfer");
    expect(screen.getByRole("alert").textContent).toContain("has 1.2 km/s and needs 6.2 km/s");
    expect(onPlanned).not.toHaveBeenCalled();
    cleanup();
    show({ nowS: best.departureS + 3600, api: { spacecraft: [ship] } });
    await settle();
    expect(screen.getByTestId("journey-step-1").textContent).toContain("This window has passed");
    expect((screen.getByRole("button", { name: "Design transfer" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("a universe without two bodies about the same body says so and asks for nothing", async () => {
    const { surveyWindows } = show({ bodies: [bodies[0]!, bodies[1]!] });
    await settle();
    expect(screen.getByText(/no launch windows/)).toBeTruthy();
    expect(surveyWindows).not.toHaveBeenCalled();
  });
});

describe("routes past another body", () => {
  const routes = parseFlybyRoutes(wire.assist.routes);
  const inner = [...bodies, planet("body-venus", "Venus", 1.08e11), planet("body-mercury", "Mercury", 5.8e10)];
  const withRoutes = (value: FlybyRoutesDto = routes) => {
    const surveyRoutes = vi.fn(async (_: FlybyRouteRequestDto) => ({ ok: true as const, value }));
    return { ...show({ bodies: inner, api: { surveyRoutes } as Partial<SpaceflightApi> }), surveyRoutes };
  };
  const toMercury = async () => {
    await settle();
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "body-mercury" } });
    fireEvent.change(screen.getByLabelText("Route"), { target: { value: "flyby" } });
  };
  const ways = () => within(screen.getByRole("table", { name: "Ways there" })).getAllByRole("row").slice(1);

  it("asks for them past any body or a chosen one, never past the two ends", async () => {
    const { surveyRoutes } = withRoutes();
    await toMercury();
    expect([...(screen.getByLabelText("Past") as HTMLSelectElement).options].map((o) => o.textContent)).toEqual(["Any that helps", "Mars", "Jupiter", "Venus"]);
    await press("Find routes");
    expect(surveyRoutes.mock.lastCall![0]).toEqual({ originBodyId: "body-earth", destinationBodyId: "body-mercury", parkingAltitudeM: 300_000, periapsisAltitudeM: 400_000, capture: "circular" });
    fireEvent.change(screen.getByLabelText("Past"), { target: { value: "body-venus" } });
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "custom" } });
    expect(screen.queryByLabelText(/Flight from/)).toBeNull(); // the flyby leaves only the longest flight to choose
    await press("Find routes");
    expect(surveyRoutes.mock.lastCall![0]).toMatchObject({ viaBodyId: "body-venus", longestFlightS: 400 * 86400 });
  });

  it("chooses the cheapest, compares each with the direct way, and shows the way it takes", async () => {
    withRoutes();
    await toMercury();
    await press("Find routes");
    expect(ways()).toHaveLength(routes.routes.length + 1);
    expect(ways()[0]!.getAttribute("data-chosen")).toBe("true");
    expect(screen.getByTestId("chosen-saves").textContent).toContain("1.811 km/s");
    expect(screen.getByRole("img", { name: /^From Earth on .* past Venus on .* to Mercury on / })).toBeTruthy();
    await press("Choose the direct way");
    expect([...ways()].reverse()[0]!.getAttribute("data-chosen")).toBe("true");
    expect(screen.queryByTestId("chosen-flyby")).toBeNull();
    expect(screen.getByRole("img", { name: /^Directly from Earth/ })).toBeTruthy();
  });

  it("says so when no flyby is worth it, and leaves the direct way chosen", async () => {
    withRoutes({ ...routes, routes: [] });
    await toMercury();
    await press("Find routes");
    expect(screen.getByText(/the direct way is the best one/)).toBeTruthy();
    expect(ways()).toHaveLength(1);
    expect(ways()[0]!.getAttribute("data-chosen")).toBe("true");
  });

  it("can be looked for from the direct windows, and gives way to them again", async () => {
    const { surveyRoutes, surveyWindows } = withRoutes();
    await settle();
    await press("Look for a flyby on the way");
    expect(surveyRoutes).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("table", { name: "Best windows" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Route"), { target: { value: "direct" } });
    await press("Find windows");
    expect(surveyWindows).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("table", { name: "Ways there" })).toBeNull();
  });

  it("designs the mission on the chosen route, with its three dates", async () => {
    const surveyRoutes = vi.fn(async (_: FlybyRouteRequestDto) => ({ ok: true as const, value: routes }));
    const first = routes.routes[0]!;
    const { api, onPlanned } = show({ bodies: inner, nowS: first.departureS - 2 * 86400, api: { surveyRoutes, spacecraft: [ship] } as Partial<SpaceflightApi> });
    await toMercury();
    await press("Find routes");
    await press(/^Design/);
    expect(api.planMission).toHaveBeenCalledWith(expect.any(String), { departureS: first.departureS, arrivalS: first.arrivalS, viaBodyId: first.viaBodyId, flybyS: first.flybyS });
    expect(onPlanned).toHaveBeenCalled();
  });
});
