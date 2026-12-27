import { expect, test } from "@playwright/test";
import { legacyPath, universeLayer } from "./universeLayer";
import { openTool } from "./tools";

// Missions are switched off for now (D-083, src/missionsEnabled.ts): users see the button, faded, and no click opens anything.
const earth = {
  id: "body-earth", name: "Earth", massKg: 5.9722e24, radiusM: 6.371e6, positionM: { x: 0, y: 0, z: 0 }, velocityMPerS: { x: 0, y: 0, z: 0 },
  colorHex: "#3b82f6", kind: "planet", catalogueEntryId: null, bodyType: "rocky-planet", assetKey: "earth",
};
const preset = (id: string, name: string) => ({ id, name, description: "What it is.", available: true, unavailableReason: null, bodyCount: 2, epochLabel: "J2000.0" });

test("missions are visible but faded, and nothing opens them", async ({ page }) => {
  const loaded: string[] = [];
  await page.route("**/healthz", (route) => route.fulfill({ json: { status: "ok" } }));
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url()), method = route.request().method();
    if (method === "POST") loaded.push(url.pathname);
    if (url.pathname === "/api/v1/presets") return route.fulfill({ json: { presets: [preset("earth-moon-j2000", "Earth and Moon: mission design"), preset("solar-system-j2000", "Solar System")] } });
    const layer = universeLayer(url.pathname, method, 1);
    if (layer !== undefined) return route.fulfill({ json: layer });
    const path = legacyPath(url.pathname);
    if (path === "/api/v1/simulation/state") return route.fulfill({ json: { status: "paused", simulationTimeS: 0, bodies: [earth] } });
    if (path === "/api/v1/events") return route.fulfill({ json: { events: [] } });
    return route.fulfill({ status: 404, json: { detail: `Unhandled test route: ${url.pathname}` } });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.getByTestId("backend-status")).toContainText("connected");

  const missions = page.getByRole("button", { name: "Missions", exact: true }), events = page.getByRole("button", { name: "Events", exact: true });
  await expect(missions).toBeVisible();
  await expect(missions).toBeDisabled();
  await expect(missions).toHaveAttribute("title", "Missions are switched off for now.");
  const opacity = (b: typeof missions) => b.evaluate((e) => Number(getComputedStyle(e).opacity));
  expect([await opacity(missions), await opacity(events)]).toEqual([0.42, 1]); // faded, and only this one
  await openTool(page, "Universes");
  await missions.click({ force: true }); // a real press at that place, whatever the button says
  await expect(page.getByTestId("drawer-universes")).toBeVisible();
  await expect(page.getByTestId("drawer-missions")).toBeHidden();
  await expect(page.getByRole("button", { name: "New spacecraft…" })).toHaveCount(0);

  const load = page.getByRole("button", { name: "Load Earth and Moon: mission design as new universe" });
  await expect(load).toBeDisabled();
  await load.click({ force: true });
  await expect(page.getByRole("button", { name: "Load Solar System as new universe" })).toBeEnabled();
  expect(loaded).toEqual([]);
  await page.screenshot({ path: test.info().outputPath("missions-off.png") });
});
