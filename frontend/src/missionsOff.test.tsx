// Missions are switched off for now (D-083): visible but faded, and no way in. VITE_MISSIONS=on brings them back, for work on them.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PresetPicker } from "./components/ui/PresetPicker";
import { SpacecraftInspector } from "./components/ui/SpacecraftInspector";
import { ToolRail, TOOLS } from "./components/ui/ToolRail";
import { toBodyView } from "./sim/viewModel";
import { craft } from "./test/flightFixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const preset = (id: string, name: string) => ({ id, name, description: "What it is.", available: true, unavailableReason: null, epochLabel: "J2000.0", bodyCount: 2 });
const presets = [preset("solar-system-j2000", "Solar System"), preset("earth-moon-j2000", "Earth and Moon: mission design")];
const spacecraft = (onOpenMissions?: () => void) =>
  render(<SpacecraftInspector craft={toBodyView(craft())} onUpdate={vi.fn()} onDelete={vi.fn()} onFocus={vi.fn()} onOpenMissions={onOpenMissions} />);

describe("missions, switched off", () => {
  it("stay on the rail but cannot be pressed, and say why; every other tool can", () => {
    const onSelect = vi.fn();
    render(<ToolRail activeTool="missions" drawerOpen onSelect={onSelect} badges={{ missions: 2 }} />);
    expect(button("Missions").disabled).toBe(true); // no count either: there is nothing to look at
    expect(button("Missions").title).toBe("Missions are switched off for now.");
    expect(button("Missions").getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(button("Missions"));
    expect(onSelect).not.toHaveBeenCalled();
    expect(TOOLS.filter((t) => button(t.label).disabled).map((t) => t.id)).toEqual(["missions"]);
  });

  it("take the mission-design universe with them, and no other", () => {
    const onLoad = vi.fn();
    render(<PresetPicker presets={presets} disabled={false} onLoad={onLoad} />);
    expect(button("Load Earth and Moon: mission design as new universe").disabled).toBe(true);
    expect(screen.getByText("Not available: missions are switched off for now")).toBeTruthy();
    fireEvent.click(button("Load Earth and Moon: mission design as new universe"));
    fireEvent.click(button("Load Solar System as new universe"));
    expect(onLoad.mock.calls).toEqual([["solar-system-j2000"]]);
  });

  it("cannot be reached from a spacecraft of a saved universe, which can still be looked at and deleted", () => {
    spacecraft();
    expect(button("Plan a manoeuvre").disabled).toBe(true);
    expect([button("Focus").disabled, button("Delete").disabled]).toEqual([false, false]);
  });
});

describe("missions, switched on for work on them", () => {
  it("are there as before", () => {
    vi.stubEnv("VITE_MISSIONS", "on");
    const onSelect = vi.fn(), onLoad = vi.fn(), onOpen = vi.fn();
    render(<ToolRail activeTool="create" drawerOpen onSelect={onSelect} badges={{ missions: 2 }} />);
    fireEvent.click(button("Missions (2)"));
    expect(onSelect).toHaveBeenCalledWith("missions");
    render(<PresetPicker presets={presets} disabled={false} onLoad={onLoad} />);
    fireEvent.click(button("Load Earth and Moon: mission design as new universe"));
    expect(onLoad).toHaveBeenCalledWith("earth-moon-j2000");
    spacecraft(onOpen);
    fireEvent.click(button("Plan a manoeuvre"));
    expect(onOpen).toHaveBeenCalledTimes(1);
  });
});
