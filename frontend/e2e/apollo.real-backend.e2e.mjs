// Real-backend journey of a vehicle in stages (NOT stubbed). Not part of vitest; run with:
//     cd frontend && npm run e2e:apollo
// Starts its own backend (default :8018) and Vite (default :5190) and flies the Apollo spacecraft on an S-IVB to the Moon and back
// through the real UI:
//   put the vehicle together from the published figures -> mission to the Moon with finite burns, the stage dropped after the departure ->
//   the stage leaves with its propellant -> lunar orbit on the spacecraft's own engine -> home, past Earth at 120 km.
// Masses, burn times and delta-v are compared with the rocket equation, evaluated here from the published figures.
// Screenshots go to test-results/apollo/; with PG_UPDATE_EVIDENCE=1 also to docs/evidence/space-mission-design/.
import assert from "node:assert/strict";
import { journey, log, norm, step, sub, until } from "./realBackend.mjs";

const G0 = 9.80665;
// NASA's figures as the form fills them in (whole kilograms and newtons), see backend/spaceflight/vehicles_data.json.
const CSM = { dry: 11929, propellant: 18411, thrust: 91190, isp: 314.5 }, SIVB = { dry: 13472, propellant: 109452, thrust: 1033099, isp: 421 };
const FULL = CSM.dry + CSM.propellant + SIVB.dry + SIVB.propellant;
const near = (actual, expected, relative, what) => assert.ok(Math.abs(actual / expected - 1) < relative, `${what}: ${actual} against ${expected}`);
/** Propellant for `dv` from the mass `m0`. */
const burned = (m0, dv, isp) => m0 * (1 - Math.exp(-dv / (isp * G0)));

await journey({ title: "Apollo real-backend journey", folder: "apollo", presetId: "earth-moon-j2000", backendPort: 8018, vitePort: 5190 },
  async ({ app, page, card, state, advance, shot }) => {
  const craft = async () => (await state()).bodies.find((b) => b.name === "Apollo");
  const mission = async () => (await state()).spaceflight.missions.at(-1);
  let plan, afterDeparture;

  await step("1. the vehicle is put together: the Apollo spacecraft with an S-IVB below it", async () => {
    await page.goto(app);
    await page.getByRole("button", { name: /^Missions/ }).click();
    await page.getByRole("button", { name: "New spacecraft…" }).click();
    await page.locator("#craft-name").fill("Apollo");
    await page.locator("#craft-altitude").fill("185");
    await page.locator("#craft-plane").selectOption("body-moon");
    await page.getByLabel("Vehicle", { exact: true }).selectOption("apollo-csm");
    await page.getByRole("button", { name: "Add a stage" }).click();
    await page.getByLabel("Stage from").selectOption("s-ivb");
    const share = page.getByTestId("stage-share");
    await until(async () => /km\/s/.test(await share.innerText()), "the backend's share of the stage");
    const first = SIVB.isp * G0 * Math.log(FULL / (FULL - SIVB.propellant)), own = CSM.isp * G0 * Math.log((CSM.dry + CSM.propellant) / CSM.dry);
    assert.equal(await share.innerText(), `adds ${(first / 1000).toFixed(3)} km/s`);
    assert.equal(await page.getByTestId("performance-delta-v").innerText(), `${((first + own) / 1000).toFixed(3)} km/s`);
    log(`S-IVB ${first.toFixed(0)} m/s + spacecraft ${own.toFixed(0)} m/s`);
    await page.getByTestId("performance").scrollIntoViewIfNeeded();
    await shot("20-vehicle-in-stages");
    await page.getByRole("button", { name: "Create spacecraft" }).click();
    const c = await until(craft, "the spacecraft in the backend state");
    assert.equal(c.massKg, FULL);
    assert.deepEqual(c.spacecraft.stages.map((s) => s.name), ["S-IVB"]);
  });

  await step("2. the way to the Moon is designed: the S-IVB departs and is dropped, the spacecraft brakes by itself", async () => {
    await page.getByRole("button", { name: "New mission…" }).click();
    assert.equal(await page.locator("#msn-destination").evaluate((x) => x.selectedOptions[0].textContent), "Moon");
    await page.locator("#msn-periapsis").fill("110");
    await page.getByRole("button", { name: "Create mission" }).click();
    await card.getByLabel("Burns").selectOption("finite");
    await card.getByLabel(/Drop S-IVB after the departure burn/).check();
    await card.getByRole("button", { name: "Design transfer" }).click();
    await page.getByTestId("mission-plan").waitFor({ timeout: 90000 });
    plan = (await mission()).plan;
    const { departure: d, insertion: i } = plan;
    near(d.propellantKg, burned(FULL, d.deltaVMPerS, SIVB.isp), 1e-6, "propellant of the departure");
    near(d.cutoffS - d.ignitionS, (d.propellantKg * SIVB.isp * G0) / SIVB.thrust, 1e-6, "duration of the departure burn");
    near(i.propellantKg, burned(CSM.dry + CSM.propellant, i.deltaVMPerS, CSM.isp), 1e-6, "propellant of the insertion");
    near(i.cutoffS - i.ignitionS, (i.propellantKg * CSM.isp * G0) / CSM.thrust, 1e-6, "duration of the insertion burn");
    assert.match(await page.getByTestId("plan-drops").innerText(), /^after the departure burn, [\d,]+ kg unused$/);
    log(`departure ${d.deltaVMPerS.toFixed(0)} m/s in ${(d.cutoffS - d.ignitionS).toFixed(0)} s; insertion ${i.deltaVMPerS.toFixed(0)} m/s in ${(i.cutoffS - i.ignitionS).toFixed(0)} s`);
    await page.getByRole("button", { name: /Fit view/ }).click();
    await page.getByTestId("mission-plan").scrollIntoViewIfNeeded();
    await page.waitForTimeout(1500);
    await shot("21-stages-to-the-moon");
    await card.getByRole("button", { name: "Commit plan" }).click();
    await until(async () => (await mission()).committed, "the plan to be committed");
  });

  await step("3. the stage leaves with the propellant it did not need, and the inspector shows the spacecraft alone", async () => {
    await page.getByTestId("spacecraft-row").filter({ hasText: "Apollo" }).click();
    await page.getByTestId("stage-stack").waitFor();
    await advance("Advance to the departure burn", plan.departure.ignitionS - 60);
    await page.getByRole("button", { name: "Focus selected body" }).click();
    await page.waitForTimeout(1500);
    await page.getByTestId("stage-stack").scrollIntoViewIfNeeded();
    await shot("22-before-the-departure-burn");
    await advance("Advance to the insertion burn", plan.insertion.ignitionS - 60);
    const c = await craft();
    afterDeparture = c.massKg;
    assert.equal(c.massKg, CSM.dry + CSM.propellant, "the spacecraft alone, its own tanks untouched");
    assert.equal(c.spacecraft.stages.length, 0);
    assert.equal(await page.getByTestId("stage-stack").count(), 0);
    await page.getByRole("button", { name: /^Events/ }).click();
    const text = page.getByText(/Apollo separated from S-IVB, which had [\d,]+ kg of propellant left/);
    near(Number((await text.innerText()).match(/had ([\d,]+) kg/)[1].replaceAll(",", "")), SIVB.propellant - plan.departure.propellantKg, 1e-4, "propellant that left with the stage");
    await shot("23-stage-separated");
    await page.getByRole("button", { name: /^Missions/ }).click();
  });

  await step("4. it brakes into lunar orbit on its own engine", async () => {
    await advance("Advance to the outcome", plan.trajectoryEndS);
    await until(async () => (await mission()).status === "completed", "the mission to be completed");
    const c = await craft(), s = await state(), moon = s.bodies.find((b) => b.name === "Moon");
    near(afterDeparture - c.massKg, burned(afterDeparture, plan.insertion.deltaVMPerS, CSM.isp), 1e-6, "propellant of the insertion as flown");
    const altitude = norm(sub(c.positionM, moon.positionM)) - moon.radiusM;
    log(`${(altitude / 1e3).toFixed(1)} km above the Moon with ${c.spacecraft.propellantKg.toFixed(0)} kg of propellant and ${c.spacecraft.deltaVRemainingMPerS.toFixed(0)} m/s left`);
    assert.ok(Math.abs(altitude - 110e3) < 20e3);
  });

  await step("5. and has enough left to come home: past Earth at 120 km, the height at which a capsule meets the air", async () => {
    await card.getByRole("button", { name: "Delete" }).click();
    await until(async () => ((await state()).spaceflight?.missions ?? []).length === 0, "the finished mission to be deleted");
    await page.getByRole("button", { name: "New mission…" }).click();
    await page.locator("#msn-type").selectOption("flyby");
    await page.locator("#msn-periapsis").fill("120");
    await page.getByRole("button", { name: "Create mission" }).click();
    await card.getByLabel("Burns").selectOption("finite");
    assert.equal(await card.getByLabel(/Drop /).count(), 0, "there is nothing left to drop");
    await card.getByRole("button", { name: "Design transfer" }).click();
    await page.getByTestId("mission-plan").waitFor({ timeout: 90000 });
    plan = (await mission()).plan;
    assert.equal(plan.kind, "return");
    assert.equal(plan.totals.feasible, true);
    log(`home for ${plan.totals.deltaVMPerS.toFixed(0)} of ${plan.totals.deltaVAvailableMPerS.toFixed(0)} m/s`);
    await card.getByRole("button", { name: "Commit plan" }).click();
    await until(async () => (await mission()).committed, "the plan to be committed");
    await advance("Advance to the departure burn", plan.departure.ignitionS - 60);
    await advance("Advance to the closest approach", plan.arrival.epochS);
    const s = await state(), earth = s.bodies.find((b) => b.name === "Earth"), c = await craft();
    const altitude = norm(sub(c.positionM, earth.positionM)) - earth.radiusM, speed = norm(sub(c.velocityMPerS, earth.velocityMPerS));
    log(`${(altitude / 1e3).toFixed(1)} km above Earth at ${(speed / 1e3).toFixed(2)} km/s, ${((plan.arrival.epochS - plan.departure.epochS) / 86400).toFixed(2)} days after leaving the Moon`);
    assert.ok(Math.abs(altitude - 120e3) < 5e3);
    assert.ok(speed > 10.9e3 && speed < 11.2e3, "a return from the Moon meets the air at 11 km/s"); // the escape speed at 120 km is 11.08 km/s
    await until(async () => (await mission()).status === "completed", "the mission to be completed"); // a flyby is over at its closest approach
    await page.getByTestId("mission-outcome").scrollIntoViewIfNeeded();
    await shot("24-home-again");
  });
});
