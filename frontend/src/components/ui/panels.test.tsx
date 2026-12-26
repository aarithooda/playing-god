import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { earth, mergerEvent, sun } from "../../test/fixtures";
import { toBodyView, toEventView } from "../../sim/viewModel";
import { BodyInspector } from "./BodyInspector";
import { CreateBodyPanel } from "./CreateBodyPanel";
import { SimulationBar } from "./SimulationBar";
import { calendarFor } from "../../sim/calendar";
import type { ViewControlContract } from "../../sim/viewControlContract";
import { EventTimeline } from "./EventTimeline";

afterEach(cleanup);

const ok = async (..._args: unknown[]) => ({ ok: true }) as const;

describe("BodyInspector", () => {
  it("renders nothing without a selection", () => {
    const { container } = render(<BodyInspector body={null} onSave={ok} onDelete={ok} onFocus={() => {}} />);
    expect(container.innerHTML).toBe("");
  });

  it("labels radius in metres and shows the confirmed SI values", () => {
    render(<BodyInspector body={toBodyView(earth)} onSave={ok} onDelete={ok} onFocus={() => {}} />);
    expect((screen.getByLabelText("Physical radius (m)") as HTMLInputElement).value).toBe("6.371e6");
    expect(screen.queryByText(/km/)).toBeNull();
    expect(screen.getByTestId("inspect-visual-radius").textContent).toMatch(/Rendered visual radius: .* scene units/);
    expect((screen.getByLabelText("Mass (kg)") as HTMLInputElement).value).toBe("5.972e24");
  });

  it("PATCHes only the edited field and clears the draft on success", async () => {
    const onSave = vi.fn(ok);
    render(<BodyInspector body={toBodyView(earth)} onSave={onSave} onDelete={ok} onFocus={() => {}} />);
    const mass = screen.getByLabelText("Mass (kg)") as HTMLInputElement;
    fireEvent.change(mass, { target: { value: "7.3e22" } });
    fireEvent.click(screen.getByText("Apply"));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(earth.id, { massKg: 7.3e22 }));
    await waitFor(() => expect(mass.value).toBe("5.972e24")); // back to confirmed state
  });

  it("validates locally and does not call the API for invalid input", () => {
    const onSave = vi.fn(ok);
    render(<BodyInspector body={toBodyView(earth)} onSave={onSave} onDelete={ok} onFocus={() => {}} />);
    fireEvent.change(screen.getByLabelText("Physical radius (m)"), { target: { value: "-3" } });
    fireEvent.click(screen.getByText("Apply"));
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByText(/Must be > 0/)).toBeTruthy();
    expect((screen.getByLabelText("Physical radius (m)") as HTMLInputElement).getAttribute("aria-invalid")).toBe("true");
    expect((screen.getByLabelText("Physical radius (m)") as HTMLInputElement).getAttribute("aria-describedby")).toBe("inspect-radius-error");
  });

  it("keeps the draft and shows the server error when the backend rejects the edit", async () => {
    const onSave = vi.fn(async (..._args: unknown[]) => ({ ok: false, error: "massKg: too large" }) as const);
    render(<BodyInspector body={toBodyView(earth)} onSave={onSave} onDelete={ok} onFocus={() => {}} />);
    const mass = screen.getByLabelText("Mass (kg)") as HTMLInputElement;
    fireEvent.change(mass, { target: { value: "1e30" } });
    fireEvent.click(screen.getByText("Apply"));
    await screen.findByText("massKg: too large");
    expect(mass.value).toBe("1e30");
  });

  it("untouched fields follow live backend updates while a draft field is preserved", () => {
    const { rerender } = render(<BodyInspector body={toBodyView(earth)} onSave={ok} onDelete={ok} onFocus={() => {}} />);
    fireEvent.change(screen.getByLabelText("Mass (kg)"), { target: { value: "123" } });
    const moved = { ...toBodyView(earth), positionM: { x: 1e11, y: 2e10, z: 0 } };
    rerender(<BodyInspector body={moved} onSave={ok} onDelete={ok} onFocus={() => {}} />);
    expect((screen.getByLabelText("Mass (kg)") as HTMLInputElement).value).toBe("123");
    expect((screen.getByLabelText("Position (m) X") as HTMLInputElement).value).toBe("1e11");
    expect((screen.getByLabelText("Position (m) Y") as HTMLInputElement).value).toBe("2e10");
  });

  it("requires explicit confirmation before deleting a body", async () => {
    const onDelete = vi.fn(ok);
    render(<BodyInspector body={toBodyView(sun)} onSave={ok} onDelete={onDelete} onFocus={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText("Delete Sun?")).toBeTruthy();
    expect(onDelete).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Keep body" }));
    expect(onDelete).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete body" }));
    await waitFor(() => expect(onDelete).toHaveBeenCalledWith(sun.id));
  });
});

const viewControls: ViewControlContract = {
  state: { axesVisible: false, gridEnabled: false, gridShownForPlacement: false, canFitView: true, canFocusSelected: false },
  actions: { setAxesVisible: () => {}, setGridVisible: () => {}, fitView: () => {}, focusSelected: () => {} },
};

describe("SimulationBar", () => {
  const bar = {
    playing: false,
    stepping: false,
    canRun: true,
    disabled: false,
    simulationTimeS: 3600,
    speedExp: 5,
    stepSeconds: 1e5,
    onSpeedChange: () => {},
    onPlay: () => {},
    onPause: () => {},
    onStep: () => {},
    onReset: () => {},
    viewControls,
  };

  it("wires Play / Pause / Step / Reset to handlers", () => {
    const h = { onPlay: vi.fn(), onPause: vi.fn(), onStep: vi.fn(), onReset: vi.fn() };
    const { rerender } = render(<SimulationBar {...bar} {...h} />);
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    fireEvent.click(screen.getByRole("button", { name: "Step Forward" }));
    fireEvent.click(screen.getByRole("button", { name: "Reset Universe" }));
    expect(h.onReset).not.toHaveBeenCalled(); // reset discards the state: it asks for a second press
    fireEvent.click(screen.getByRole("button", { name: /Confirm reset/ }));
    expect([h.onPlay, h.onStep, h.onReset].map((f) => f.mock.calls.length)).toEqual([1, 1, 1]);
    rerender(<SimulationBar {...bar} {...h} playing />);
    expect(screen.queryByRole("button", { name: "Play" })).toBeNull(); // one control: it shows the action that applies now
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(h.onPause).toHaveBeenCalledTimes(1);
  });

  it("advances to an upcoming event, a duration from now or a date, and never into the past", () => {
    const onRunTo = vi.fn();
    render(<SimulationBar {...bar} onRunTo={onRunTo} calendar={calendarFor("J2000.0")}
      timeTargets={[{ key: "a", label: "the departure burn of Explorer 1", timeS: 7200 }, { key: "b", label: "what has passed", timeS: 60 }]} />);
    const open = () => fireEvent.click(screen.getByRole("button", { name: "Advance to a time" }));
    open();
    const events = within(screen.getByRole("list", { name: "Upcoming events" })).getAllByRole("button");
    expect(events.map((b) => b.textContent)).toEqual(["The departure burn of Explorer 1in 1 h 0 min"]);
    fireEvent.click(events[0]!);
    expect(onRunTo).toHaveBeenLastCalledWith(7200, "the departure burn of Explorer 1");
    expect(screen.queryByRole("dialog")).toBeNull();
    open();
    fireEvent.change(screen.getByLabelText("Time from now"), { target: { value: "2" } });
    fireEvent.submit(screen.getByRole("form", { name: "Advance by a duration" }));
    expect(onRunTo).toHaveBeenLastCalledWith(3600 + 2 * 86400, "2 days on");
    open();
    const date = screen.getByRole("form", { name: "Advance to a date" });
    fireEvent.change(screen.getByLabelText("Date"), { target: { value: "1999-12-31" } });
    fireEvent.submit(date);
    expect(onRunTo).toHaveBeenCalledTimes(2);
    expect(screen.getByText(/has passed/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Date"), { target: { value: "2000-01-11" } });
    fireEvent.submit(date);
    expect(onRunTo).toHaveBeenLastCalledWith(10 * 86400, "11 Jan 2000");
  });

  it("Escape closes the advance dialog and returns to its button", () => {
    render(<SimulationBar {...bar} onRunTo={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Advance to a time" }));
    expect(screen.queryByLabelText("Date")).toBeNull(); // no calendar without an epoch
    fireEvent.keyDown(screen.getByLabelText("Time from now"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Advance to a time" }));
  });

  it("shows the date at the clock, and the progress of an advance with Pause to stop it", () => {
    const { rerender } = render(<SimulationBar {...bar} calendar={calendarFor("J2000.0")} simulationTimeS={0} />);
    expect(screen.getByTestId("sim-date").textContent).toBe("1 Jan 2000");
    rerender(<SimulationBar {...bar} playing simulationTimeS={250} warp={{ startS: 0, targetS: 1000, label: "the departure burn" }} />);
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("25");
    expect(screen.getByTestId("sim-state").textContent).toBe("Advancing to the departure burn");
    expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
  });

  it("BUG 2: Pause acts when the button is PRESSED, not when it is released (the picture kept moving while the mouse button was down)", () => {
    // Measured in a browser: with a human-length press (50-170 ms between mouse down and up) the planet kept moving until the release in
    // 20 of 20 Pause presses, up to a third of a revolution at high speed, because Pause ran on `click`, which fires on release.
    const h = { onPlay: vi.fn(), onPause: vi.fn() };
    const { rerender } = render(<SimulationBar {...bar} {...h} playing />);
    const pause = screen.getByRole("button", { name: "Pause" });
    fireEvent.pointerDown(pause, { button: 0, pointerType: "mouse" });
    expect(h.onPause).toHaveBeenCalledTimes(1); // at the press
    rerender(<SimulationBar {...bar} {...h} playing={false} />); // the control now shows Play, in the same place
    const play = screen.getByRole("button", { name: "Play" });
    // the release and its click land on the Play control that replaced Pause: that must not start playback again
    fireEvent.pointerUp(play, { button: 0, pointerType: "mouse" });
    fireEvent.click(play, { detail: 1 });
    expect(h.onPlay).not.toHaveBeenCalled();
    expect(h.onPause).toHaveBeenCalledTimes(1);
  });

  it("after a press-pause released elsewhere (no click follows), the next real Play click plays", async () => {
    // (jsdom drops PointerEvent's `button`, so the primary-button check cannot be exercised here; it is covered in the browser run)
    const h = { onPlay: vi.fn(), onPause: vi.fn() };
    const { rerender } = render(<SimulationBar {...bar} {...h} playing />);
    fireEvent.pointerDown(screen.getByRole("button", { name: "Pause" }), { button: 0, pointerType: "touch" });
    expect(h.onPause).toHaveBeenCalledTimes(1);
    rerender(<SimulationBar {...bar} {...h} playing={false} />);
    fireEvent.pointerUp(window, { button: 0, pointerType: "touch" }); // released somewhere else: no click follows
    await new Promise((r) => setTimeout(r, 0));
    fireEvent.pointerDown(screen.getByRole("button", { name: "Play" }), { button: 0, pointerType: "mouse" });
    fireEvent.click(screen.getByRole("button", { name: "Play" }), { detail: 1 });
    expect(h.onPlay).toHaveBeenCalledTimes(1); // a fresh press-and-click plays
  });

  it("keyboard activation of Pause (Enter / Space make a click without a pointer press) still pauses, once", () => {
    const h = { onPause: vi.fn() };
    render(<SimulationBar {...bar} {...h} playing />);
    fireEvent.click(screen.getByRole("button", { name: "Pause" }), { detail: 0 });
    expect(h.onPause).toHaveBeenCalledTimes(1);
  });

  it("Pause reports WHEN the button went down (the event's timestamp), so it can freeze what was on screen then", () => {
    // The browser dispatches the press after the frame it was computing; that frame was not yet on screen when the button went down.
    const h = { onPause: vi.fn() };
    const stamps: number[] = [];
    const note = (e: Event) => stamps.push(e.timeStamp);
    window.addEventListener("pointerdown", note, true);
    window.addEventListener("click", note, true);
    const { rerender } = render(<SimulationBar {...bar} {...h} playing />);
    fireEvent.pointerDown(screen.getByRole("button", { name: "Pause" }), { button: 0, pointerType: "mouse" });
    rerender(<SimulationBar {...bar} {...h} playing />);
    fireEvent.click(screen.getByRole("button", { name: "Pause" }), { detail: 0 }); // a later keyboard activation (after the press was released)
    window.removeEventListener("pointerdown", note, true);
    window.removeEventListener("click", note, true);
    expect(h.onPause.mock.calls[0]).toEqual([stamps[0]]);
    expect(typeof stamps[0]).toBe("number");
  });

  it("disables Play and Step when there is nothing to simulate", () => {
    render(<SimulationBar {...bar} canRun={false} />);
    expect((screen.getByRole("button", { name: "Play" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Step Forward" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the confirmed simulated time, the step size and the run state", () => {
    const { rerender } = render(<SimulationBar {...bar} simulationTimeS={100000} />);
    expect(screen.getByText(/Sim time: 1.16 d/)).toBeTruthy();
    expect(screen.getByTestId("sim-time").textContent).toBe("1.16 d");
    expect(screen.getByLabelText(/Sim Speed: 1.16 d per step/)).toBeTruthy();
    expect(screen.getByTestId("sim-state").textContent).toBe("Paused");
    rerender(<SimulationBar {...bar} playing />);
    expect(screen.getByTestId("sim-state").textContent).toBe("Running");
    rerender(<SimulationBar {...bar} historyView onReturnToLive={() => {}} />);
    expect(screen.getByTestId("sim-state").textContent).toBe("Showing history");
    expect((screen.getByRole("button", { name: "Step Forward" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Reset Universe" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("never invents a time before the backend reports one, and makes no rate claim while paused", () => {
    render(<SimulationBar {...bar} simulationTimeS={null} disabled />);
    expect(screen.getByTestId("sim-time").textContent).toBe("—");
    expect(screen.getByTestId("sim-rate").textContent).toBe("");
    expect(screen.getByTestId("sim-state").textContent).toBe("Waiting for the simulation");
  });

  it("offers ambient sound only as an explicit, unpressed toggle", () => {
    const toggle = vi.fn();
    render(<SimulationBar {...bar} sound={{ on: false, available: true, toggle }} />);
    const button = screen.getByRole("button", { name: "Ambient sound" });
    expect(button.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(button);
    expect(toggle).toHaveBeenCalledTimes(1);
  });
});

describe("CreateBodyPanel", () => {
  const base = { disabled: false, onCreate: ok };

  it("creates a body from validated SI inputs", async () => {
    const onCreate = vi.fn(ok);
    render(<CreateBodyPanel {...base} onCreate={onCreate} />);
    fireEvent.click(screen.getByText("Add body…"));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Moon" } });
    fireEvent.change(screen.getByLabelText("Mass (kg)"), { target: { value: "7.342e22" } });
    fireEvent.submit(screen.getByRole("form", { name: "Create body" }));
    await waitFor(() => expect(onCreate).toHaveBeenCalledTimes(1));
    expect(onCreate.mock.calls[0][0]).toMatchObject({
      name: "Moon",
      massKg: 7.342e22,
      radiusM: 6.371e6,
      positionM: { x: 1.496e11, y: 0, z: 0 },
      velocityMPerS: { x: 0, y: 29780, z: 0 },
    });
  });

  it("does not call the API for an invalid new body and shows backend rejections", async () => {
    const onCreate = vi.fn(async (..._args: unknown[]) => ({ ok: false, error: "name: too long" }) as const);
    render(<CreateBodyPanel {...base} onCreate={onCreate} />);
    fireEvent.click(screen.getByText("Add body…"));
    fireEvent.change(screen.getByLabelText("Mass (kg)"), { target: { value: "0" } });
    fireEvent.submit(screen.getByRole("form", { name: "Create body" }));
    expect(onCreate).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Mass (kg)"), { target: { value: "1e20" } });
    fireEvent.submit(screen.getByRole("form", { name: "Create body" }));
    await screen.findByText("name: too long");
  });

  it("starts and cancels 3D placement from the position fields", () => {
    const onPlacementModeChange = vi.fn();
    const { rerender } = render(<CreateBodyPanel {...base} onPlacementModeChange={onPlacementModeChange} />);
    fireEvent.click(screen.getByText("Add body…"));
    fireEvent.click(screen.getByText("Choose position in 3D"));
    expect(onPlacementModeChange).toHaveBeenLastCalledWith(true);

    rerender(<CreateBodyPanel {...base} placementMode onPlacementModeChange={onPlacementModeChange} />);
    fireEvent.click(screen.getByText("Cancel 3D placement"));
    expect(onPlacementModeChange).toHaveBeenLastCalledWith(false);
  });

  it("creates a body immediately at the picked 3D position", async () => {
    const onCreate = vi.fn(ok);
    const { rerender } = render(<CreateBodyPanel {...base} onCreate={onCreate} />);
    fireEvent.click(screen.getByText("Add body…"));
    rerender(<CreateBodyPanel {...base} onCreate={onCreate} pickedPosition={{ position: { x: 1.2e11, y: -3e10, z: 7e9 }, nonce: 1 }} />);
    await waitFor(() => {
      expect(onCreate).toHaveBeenCalledWith(expect.objectContaining({
        positionM: { x: 1.2e11, y: -3e10, z: 7e9 },
      }));
    });
  });
});

describe("EventTimeline", () => {
  it("shows an empty state with no fabricated events", () => {
    render(<EventTimeline events={[]} bodyName={(id) => id} />);
    expect(screen.getByText("No events yet.")).toBeTruthy();
    expect(screen.queryAllByTestId("event-item")).toHaveLength(0);
  });

  it("renders real merger events with names, simulation time, and result mass", () => {
    const names: Record<string, string> = { [sun.id]: "Sun", [earth.id]: "Earth" };
    render(<EventTimeline events={[toEventView(mergerEvent)]} bodyName={(id) => names[id] ?? id} />);
    const item = screen.getByTestId("event-item");
    expect(item.textContent).toContain("MERGER");
    expect(item.textContent).toContain("Earth merged into Sun");
    expect(item.textContent).toContain("t = 2 h");
    expect(item.textContent).toContain("1.989e+30 kg");
    expect(item.textContent).toContain("relative speed at detection");
    expect(item.textContent).toContain("detected at t = 2 h");
    expect(item.textContent).toContain("estimated contact t = 1.94 h");
    expect(item.textContent).not.toMatch(/relative speed at (estimated )?contact/);
    expect(item.textContent).toContain("straight-line estimate, not exact; detection time is at integrator-step granularity");
    expect(item.textContent).toContain("spin booked (0, 0, 1.000e40) kg·m²/s");
    expect(item.textContent).toContain("no rotation dynamics");
  });

  it("lets an event highlight its still-active surviving body", () => {
    const onSelectBody = vi.fn();
    render(
      <EventTimeline
        events={[toEventView(mergerEvent)]}
        bodyName={(id) => id === sun.id ? "Sun" : id}
        activeBodyIds={new Set([mergerEvent.resultBodyId])}
        onSelectBody={onSelectBody}
      />,
    );

    const highlight = screen.getByRole("button", { name: "Highlight surviving body Sun" });
    expect(highlight.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(highlight);
    expect(onSelectBody).toHaveBeenCalledWith(mergerEvent.resultBodyId);
  });

  it("does not offer selection for a merger result absent from the current backend state", () => {
    render(
      <EventTimeline
        events={[toEventView(mergerEvent)]}
        bodyName={(id) => id}
        activeBodyIds={new Set()}
        onSelectBody={() => {}}
      />,
    );
    expect(screen.queryByRole("button", { name: /Highlight surviving body/ })).toBeNull();
  });

  it("labels an unavailable contact estimate without inventing a timestamp", () => {
    render(<EventTimeline events={[toEventView({ ...mergerEvent, estimatedContactTimeS: null })]} bodyName={(id) => id} />);
    expect(screen.getByTestId("event-item").textContent).toContain("estimated contact unavailable");
  });
});
