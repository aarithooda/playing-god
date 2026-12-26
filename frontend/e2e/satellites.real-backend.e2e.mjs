// Real-backend journey of flattened planets and air (NOT stubbed). Not part of vitest; run with:
//     cd frontend && npm run e2e:satellites
// Starts its own backend (default :8020) and Vite (default :5192) and goes through the real UI:
//   switch both forces on -> a sun-synchronous satellite, its plane given on the Earth's equator -> a low one -> five days ->
//   the plane has turned as fast as the Earth goes round the Sun, the low one has sunk -> a large sail brings it down.
// What the panels say is compared with the raw state vectors and with first-order theory, both worked out here.
// Screenshots go to test-results/satellites/; with PG_UPDATE_EVIDENCE=1 also to docs/evidence/space-mission-design/.
import assert from "node:assert/strict";
import { journey, log, norm, step, sub, until } from "./realBackend.mjs";

const G = 6.6743e-11, DAY = 86400, AIR_220KM = 1.433e-10, TILT = (23.4392911 * Math.PI) / 180;
const cross = (a, b) => ({ x: a.y * b.z - a.z * b.y, y: a.z * b.x - a.x * b.z, z: a.x * b.y - a.y * b.x });

await journey({ title: "Satellites real-backend journey", folder: "satellites", presetId: "earth-moon-j2000", backendPort: 8020, vitePort: 5192 },
  async ({ app, page, state, advanceDays, shot }) => {
  const named = (s, name) => s.bodies.find((b) => b.name === name);
  /** Size, and inclination and node (degrees) on the Earth's equator, from the state vectors alone. */
  const orbit = (s, name) => {
    const earth = named(s, "Earth"), craft = named(s, name), mu = G * (earth.massKg + craft.massKg);
    const r = sub(craft.positionM, earth.positionM), v = sub(craft.velocityMPerS, earth.velocityMPerS), h = cross(r, v);
    // from the ecliptic to the equator: turned about the vernal equinox (x) by the tilt of the axis
    const q = { x: h.x, y: h.y * Math.cos(TILT) - h.z * Math.sin(TILT), z: h.y * Math.sin(TILT) + h.z * Math.cos(TILT) };
    // The size that belongs to the energy with the bulge's share: the plain semi-major axis swings by some kilometres within each revolution.
    const up = (r.y * Math.sin(TILT) + r.z * Math.cos(TILT)) / norm(r), bulge = 1.08263e-3 * (6378137 / norm(r)) ** 2 * 0.5 * (3 * up * up - 1);
    return { a: 1 / ((2 / norm(r)) * (1 - bulge) - norm(v) ** 2 / mu), inclination: (Math.acos(q.z / norm(q)) * 180) / Math.PI, node: (Math.atan2(q.x, -q.y) * 180) / Math.PI };
  };
  const turned = (after, before) => ((after - before + 540) % 360) - 180;
  const create = async (name, altitude, inclination, more = async () => {}) => {
    await page.getByRole("button", { name: "New spacecraft…" }).click();
    await page.locator("#craft-name").fill(name);
    await page.locator("#craft-central").selectOption("body-earth");
    await page.locator("#craft-altitude").fill(altitude);
    await page.locator("#craft-plane").selectOption({ label: "From inclination and node on Earth's equator" });
    await page.locator("#craft-inc").fill(inclination);
    await more();
    await page.getByRole("button", { name: "Create spacecraft" }).click();
    await until(async () => named(await state(), name), `${name} in the backend state`);
  };

  await step("1. both forces are off at first and are switched on in the Missions panel", async () => {
    await page.goto(app);
    await page.getByRole("button", { name: /^Missions/ }).click();
    assert.equal(await page.getByTestId("forces-summary").innerText(), "none");
    await page.getByTestId("forces-summary").click();
    for (const name of ["Flattened planets", "Air resistance"]) {
      const box = page.getByRole("checkbox", { name });
      await box.click();
      await until(() => box.isChecked(), `${name} to be on in the backend's answer`);
    }
    await until(async () => (await page.getByTestId("forces-summary").innerText()) === "flattened planets, air resistance", "the summary");
    const forces = (await state()).spaceflight.forces;
    assert.deepEqual([forces.oblateness, forces.drag, forces.flattenedBodyIds, forces.airBodyIds], [true, true, ["body-earth"], ["body-earth"]]);
    await shot("29-finer-forces");
    await page.getByTestId("forces-summary").click();
  });

  await step("2. a satellite like Landsat: the preview says its plane keeps pace with the Sun", async () => {
    await create("Landsat", "712.13", "98.2", async () => { // 705 km above the equator is 712 km above the mean radius
      await until(async () => (await page.getByTestId("preview-node-drift").innerText()).startsWith("+0.98"), "the turning of the plane in the preview");
      log(`preview: the bulge turns the plane by ${await page.getByTestId("preview-node-drift").innerText()}; the Sun moves by ${(360 / 365.2422).toFixed(3)}`);
      await page.getByTestId("orbit-preview").scrollIntoViewIfNeeded();
      await shot("30-sun-synchronous-orbit");
    });
    await create("Low flier", "220", "51.64");
  });

  await step("3. five days later the plane has turned with the Sun and the low flier has sunk", async () => {
    const before = await state(), first = { sun: orbit(before, "Landsat"), low: orbit(before, "Low flier") };
    assert.ok(Math.abs(first.sun.inclination - 98.2) < 1e-6 && Math.abs(first.low.inclination - 51.64) < 1e-6, "inclinations on the equator");
    await advanceDays(5);
    const after = await state(), days = (after.simulationTimeS - before.simulationTimeS) / DAY, now = { sun: orbit(after, "Landsat"), low: orbit(after, "Low flier") };
    const rate = turned(now.sun.node, first.sun.node) / days, west = turned(now.low.node, first.low.node) / days, sunk = first.low.a - now.low.a;
    log(`Landsat's plane turned ${rate.toFixed(4)} degrees a day, the low flier's ${west.toFixed(3)}; the low flier sank by ${(sunk / 1e3).toFixed(1)} km, Landsat by ${(first.sun.a - now.sun.a).toFixed(0)} m`);
    assert.ok(Math.abs(rate - 360 / 365.2422) < 0.02, "with the Sun");
    assert.ok(west < -5 && west > -6.5, "a lower and less steep orbit turns west, faster");
    // 2 pi (area x coefficient / mass) density a^2 a revolution, with the density of the standard atmosphere at 220 km (sinking, it meets more)
    const a0 = first.low.a, period = 2 * Math.PI * Math.sqrt(a0 ** 3 / (G * named(before, "Earth").massKg));
    const least = ((2 * Math.PI * 22 * AIR_220KM * a0 * a0) / named(before, "Low flier").massKg) * ((days * DAY) / period);
    log(`at the density of the start it would be ${(least / 1e3).toFixed(1)} km`);
    assert.ok(sunk > 0.8 * least && sunk < 1.6 * least, "the air takes height away, as much as theory says");
    assert.ok(first.sun.a - now.sun.a < 100, "at 700 km there is next to none");
    await page.getByTestId("spacecraft-row").filter({ hasText: "Low flier" }).click();
    await page.getByRole("button", { name: "Focus selected body" }).click();
    await page.getByText("Orbital elements and local speeds").click();
    assert.match(await page.getByTestId("element-node-drift").innerText(), /^−5\.\d+° a day$/);
    assert.match(await page.getByTestId("air-loss").innerText(), / m$| km$/);
    await page.waitForTimeout(1500);
    await shot("31-a-low-orbit-sinks");
  });

  await step("4. with a large sail it comes down: the simulation stops at the ground, reached at falling speed and not at orbital speed", async () => {
    await page.getByRole("button", { name: "Edit propulsion" }).click();
    await page.locator("#sc-drag-area").fill("4000");
    await page.getByRole("button", { name: "Apply" }).click();
    await until(async () => named(await state(), "Low flier").spacecraft.dragAreaM2 === 4000, "the new area");
    await page.getByRole("button", { name: "Advance to a time" }).click();
    await page.getByLabel("Time from now").fill("5");
    await page.getByRole("dialog", { name: "Advance to a time" }).getByRole("button", { name: "Advance" }).first().click();
    const halt = await until(async () => (await state()).halt, "the simulation to stop at the ground", 60000, 200);
    log(`down after ${(halt.simulationTimeS / DAY - 5).toFixed(2)} days, at ${halt.relativeSpeedMPerS.toFixed(0)} m/s`);
    assert.ok(halt.bodyIds.includes(named(await state(), "Low flier").id) && halt.relativeSpeedMPerS < 700);
    await page.getByText(/The simulation is stopped at the contact/).first().waitFor();
    await shot("32-down-again");
  });
});
