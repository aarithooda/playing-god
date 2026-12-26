// Real-backend journey home from the Moon (NOT stubbed). Not part of vitest; run with:
//     cd frontend && npm run e2e:homeward
// Starts its own backend (default :8017) and Vite (default :5189) and flies a spacecraft from a polar lunar orbit into an orbit about Earth
// through the real UI:
//   create it at the Moon -> New mission (Earth is offered by itself) -> design: it waits until the way home lies in its plane -> commit ->
//   depart -> push it off course -> check and correct the course -> arrive -> one revolution in the orbit asked for.
// The cost is compared with two-body theory, and the final orbit is recomputed here from raw state vectors.
// Screenshots go to test-results/homeward/; with PG_UPDATE_EVIDENCE=1 also to docs/evidence/space-mission-design/.
import assert from "node:assert/strict";
import { journey, log, norm, step, sub, until } from "./realBackend.mjs";

const G = 6.6743e-11;
const cross = (a, b) => ({ x: a.y * b.z - a.z * b.y, y: a.z * b.x - a.x * b.z, z: a.x * b.y - a.y * b.x });

await journey({ title: "Homeward real-backend journey", folder: "homeward", presetId: "earth-moon-j2000", backendPort: 8017, vitePort: 5189 },
  async ({ app, page, card, state, change, mission, advance, advanceDays, shot }) => {
  const named = (s, name) => s.bodies.find((b) => b.name === name);
  /** Altitudes of the present orbit about Earth, from the state vectors alone. */
  const orbit = (s) => {
    const earth = named(s, "Earth"), craft = named(s, "Eagle"), mu = G * earth.massKg;
    const r = sub(craft.positionM, earth.positionM), v = sub(craft.velocityMPerS, earth.velocityMPerS);
    const a = 1 / (2 / norm(r) - norm(v) ** 2 / mu), e = Math.sqrt(Math.max(0, 1 - norm(cross(r, v)) ** 2 / (mu * a)));
    return { periapsis: a * (1 - e) - earth.radiusM, apoapsis: a * (1 + e) - earth.radiusM };
  };
  let plan;

  await step("1. a spacecraft is put into a polar orbit about the Moon", async () => {
    await page.goto(app);
    await page.getByRole("button", { name: /^Missions/ }).click();
    await page.getByRole("button", { name: "New spacecraft…" }).click();
    await page.locator("#craft-name").fill("Eagle");
    await page.locator("#craft-central").selectOption("body-moon");
    await page.locator("#craft-altitude").fill("100");
    await page.locator("#craft-inc").fill("90");
    await page.getByRole("button", { name: "Create spacecraft" }).click();
    await until(async () => named(await state(), "Eagle"), "the spacecraft in the backend state");
  });

  await step("2. the way home is designed: Earth is the natural destination, and it waits until the way lies in the plane of the orbit", async () => {
    await page.getByRole("button", { name: "New mission…" }).click();
    assert.equal(await page.locator("#msn-destination").evaluate((x) => x.selectedOptions[0].textContent), "Earth");
    assert.equal(await page.locator("#msn-periapsis").inputValue(), "400");
    await page.locator("#msn-apoapsis").fill("35786");
    await page.getByRole("button", { name: "Create mission" }).click();
    await card.getByRole("button", { name: "Design transfer" }).click();
    await page.getByTestId("mission-plan").waitFor({ timeout: 90000 });
    const s = await state();
    plan = s.spaceflight.missions[0].plan;
    assert.equal(plan.kind, "return");
    // Two-body theory: from the Moon's distance and speed at the departure (between perigee and apogee) down to 400 km, out of a 100 km lunar orbit.
    const muE = G * named(s, "Earth").massKg, muM = G * named(s, "Moon").massKg, r0 = named(s, "Moon").radiusM + 100e3, rp = named(s, "Earth").radiusM + 400e3;
    const cost = (d) => {
      const excess = Math.sqrt((muE + muM) * (2 / d - 1 / 3.844e8)) - Math.sqrt(muE * (2 / d - 2 / (d + rp)));
      return Math.sqrt(excess ** 2 + 2 * muM / r0) - Math.sqrt(muM / r0);
    };
    log(`departure ${plan.departure.deltaVMPerS.toFixed(1)} m/s after ${(plan.departure.epochS / 86400).toFixed(1)} days; theory ${cost(4.055e8).toFixed(0)} (apogee) to ${cost(3.633e8).toFixed(0)} (perigee) m/s; flight ${(plan.arrival.transferTimeS / 86400).toFixed(2)} days`);
    assert.ok(plan.departure.deltaVMPerS > 0.96 * cost(4.055e8) && plan.departure.deltaVMPerS < 1.05 * cost(3.633e8));
    assert.ok(plan.departure.epochS > 86400, "a polar orbit has to wait for its plane");
    await page.getByRole("button", { name: /Fit view/ }).click();
    await page.waitForTimeout(1500);
    await shot("17-way-home-designed");
    await card.getByRole("button", { name: "Commit plan" }).click();
    await until(async () => (await mission()).committed, "the plan to be committed");
  });

  await step("3. a day after the departure it is pushed off course, checked and corrected", async () => {
    await advance("Advance to the departure burn", plan.departure.ignitionS - 60);
    await advanceDays(1);
    await change(`/spacecraft/${named(await state(), "Eagle").id}/maneuvers`, { at: "now", delayS: 60, progradeMPerS: 2, normalMPerS: 1, label: "A push off course" });
    await advanceDays(0.01);
    await page.getByRole("button", { name: /Fit view/ }).click();
    await card.getByRole("button", { name: /^Check/ }).click();
    await card.getByRole("button", { name: "Schedule the correction" }).waitFor({ timeout: 60000 });
    log((await page.getByTestId("mission-course").innerText()).split("\n")[0]);
    await shot("18-on-the-way-home");
    await card.getByRole("button", { name: "Schedule the correction" }).click();
    const c = await until(async () => (await mission()).plan.corrections?.[0], "the correction in the plan");
    assert.ok(c.deltaVMPerS > 1 && c.deltaVMPerS < 4, `a push of 2.2 m/s takes a correction of that order: ${c.deltaVMPerS}`);
  });

  await step("4. it arrives in the orbit asked for, recomputed from the state vectors", async () => {
    plan = (await mission()).plan;
    await advance("Advance to the insertion burn", plan.insertion.ignitionS - 60);
    await advance("Advance to the outcome", plan.trajectoryEndS);
    await until(async () => (await mission()).status === "completed", "the mission to be completed");
    const o = orbit(await state());
    log(`orbit about Earth ${(o.periapsis / 1e3).toFixed(1)} x ${(o.apoapsis / 1e3).toFixed(1)} km`);
    assert.ok(Math.abs(o.periapsis - 400e3) < 20e3 && Math.abs(o.apoapsis - 35786e3) < 50e3);
    await page.getByTestId("mission-outcome").scrollIntoViewIfNeeded();
    await page.getByTestId("spacecraft-row").filter({ hasText: "Eagle" }).click();
    await page.getByRole("button", { name: "Focus selected body" }).click();
    await page.waitForTimeout(1500);
    await page.getByTestId("mission-outcome").scrollIntoViewIfNeeded();
    await shot("19-back-at-earth");
  });
});
