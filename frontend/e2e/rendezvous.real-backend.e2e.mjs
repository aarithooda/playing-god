// Real-backend journey to another spacecraft (NOT stubbed). Not part of vitest; run with:
//     cd frontend && npm run e2e:rendezvous
// Starts its own backend (default :8016) and Vite (default :5188) and flies one spacecraft to another through the real UI:
//   create the chaser -> ask for a rendezvous -> design and commit it -> depart -> push the chaser off course -> check the course and
//   correct it -> arrive -> stay for a revolution.
// The cost is compared with Hohmann's closed form, and both distances are recomputed here from raw state vectors.
// Screenshots go to test-results/rendezvous/; with PG_UPDATE_EVIDENCE=1 also to docs/evidence/space-mission-design/.
import assert from "node:assert/strict";
import { copyFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { frontend, launchBrowser, log, norm, procs, root, startServers, step, sub, until } from "./realBackend.mjs";

const SHOTS = join(frontend, "test-results", "rendezvous");
const EVIDENCE = join(root, "docs", "evidence", "space-mission-design");
const G = 6.6743e-11;

let browser;
let page;
let failed = false;
try {
  console.log("Rendezvous real-backend journey");
  mkdirSync(SHOTS, { recursive: true });
  const { api, app } = await startServers(Number(process.env.E2E_BACKEND_PORT ?? 8016), Number(process.env.E2E_VITE_PORT ?? 5188));
  const call = async (path, method = "GET", body) => {
    const r = await fetch(`${api}/api/v1${path}`, { method, ...(body ? { headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {}) });
    const text = await r.text();
    if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${text.slice(0, 300)}`);
    return text ? JSON.parse(text) : null;
  };
  await call("/universes", "POST", { source: { kind: "preset", presetId: "earth-moon-j2000" }, activate: true });
  const list = await call("/universes");
  const uid = list.universes.find((u) => u.active).id, epoch = list.activationEpoch;
  const state = () => call(`/universes/${uid}/state`);
  const named = (s, name) => s.bodies.find((b) => b.name === name);
  const apart = (s) => norm(sub(named(s, "Chaser").positionM, named(s, "Station").positionM));
  await call(`/universes/${uid}/spacecraft?activationEpoch=${epoch}`, "POST", { name: "Station", dryMassKg: 100000, propellantKg: 0, thrustN: 0, ispS: 0, colorHex: "#ffd28f",
    orbit: { centralBodyId: "body-earth", periapsisAltitudeM: 420e3, inclinationDeg: 51.6, trueAnomalyDeg: 40 } });

  browser = await launchBrowser();
  page = await browser.newPage({ viewport: { width: 1500, height: 900 }, deviceScaleFactor: 1 });
  const problems = [];
  page.on("console", (m) => { if (m.type() === "error") problems.push(m.text().slice(0, 600)); });
  page.on("pageerror", (e) => problems.push(`PAGEERROR ${e.message}`));
  page.on("response", (r) => { if (r.status() >= 400 && r.url().includes("/api/")) problems.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`); });
  const shot = async (name) => {
    await page.waitForTimeout(800);
    await page.screenshot({ path: join(SHOTS, `${name}.png`) });
    if (process.env.PG_UPDATE_EVIDENCE === "1") { mkdirSync(EVIDENCE, { recursive: true }); copyFileSync(join(SHOTS, `${name}.png`), join(EVIDENCE, `${name}.png`)); }
  };
  const card = page.getByTestId("mission-card");
  const mission = async () => (await state()).spaceflight.missions[0];
  const advance = async (name, targetS) => {
    await card.getByRole("button", { name }).click();
    await until(async () => (await state()).simulationTimeS >= targetS - 1 && (await page.getByRole("button", { name: "Play" }).isVisible()), `the simulation to reach ${targetS}`, 90000, 200);
  };
  let plan;

  await step("1. a chaser is put on a lower orbit in the plane of the station", async () => {
    await page.goto(app);
    await page.getByRole("button", { name: /^Missions/ }).click();
    await page.getByRole("button", { name: "New spacecraft…" }).click();
    await page.locator("#craft-name").fill("Chaser");
    await page.locator("#craft-central").selectOption("body-earth");
    await page.locator("#craft-altitude").fill("300");
    await page.locator("#craft-inc").fill("51.6");
    await page.getByRole("button", { name: "Create spacecraft" }).click();
    const s = await until(async () => { const x = await state(); return named(x, "Chaser") && x; }, "the chaser in the backend state");
    log(`${(apart(s) / 1e3).toFixed(0)} km apart`);
  });

  await step("2. the rendezvous is designed for the price of a Hohmann transfer: it waits for the phase", async () => {
    await page.getByRole("button", { name: "New mission…" }).click();
    await page.getByLabel("Objective").selectOption("rendezvous");
    assert.equal(await page.locator("#msn-destination").evaluate((x) => x.selectedOptions[0].textContent), "Station");
    await page.getByRole("button", { name: "Create mission" }).click();
    await card.getByRole("button", { name: "Design rendezvous" }).click();
    await page.getByTestId("mission-plan").waitFor({ timeout: 90000 });
    const s = await state();
    plan = s.spaceflight.missions[0].plan;
    assert.equal(s.spaceflight.maneuvers.length, 0, "a proposal schedules nothing");
    const mu = G * named(s, "Earth").massKg, r1 = named(s, "Earth").radiusM + 300e3, r2 = r1 + 120e3, a = (r1 + r2) / 2;
    const hohmann = Math.sqrt(mu * (2 / r1 - 1 / a)) - Math.sqrt(mu / r1) + Math.sqrt(mu / r2) - Math.sqrt(mu * (2 / r2 - 1 / a));
    log(`${plan.totals.deltaVMPerS.toFixed(2)} m/s, Hohmann ${hohmann.toFixed(2)} m/s; leaves after ${(plan.departure.epochS / 3600).toFixed(1)} h`);
    assert.ok(Math.abs(plan.totals.deltaVMPerS - hohmann) < 0.005 * hohmann);
    await page.getByTestId("spacecraft-row").filter({ hasText: "Chaser" }).click();
    await page.getByRole("button", { name: "Focus selected body" }).click();
    await page.waitForTimeout(1500);
    await card.scrollIntoViewIfNeeded();
    // the target has the name tag every spacecraft has, and not a second one for being a destination
    assert.equal(await page.locator('[data-testid^="spacecraft-label-"]').count(), 2);
    assert.equal(await page.locator(`[data-testid="body-label-${named(s, "Station").id}"]`).count(), 0);
    await shot("15-rendezvous-plan");
    await card.getByRole("button", { name: "Commit plan" }).click();
    await until(async () => (await state()).spaceflight.maneuvers.filter((m) => m.deltaVMagnitudeMPerS > 0).length === 2, "both burns to be scheduled");
  });

  await step("3. pushed off course after the departure, it is checked and corrected", async () => {
    await advance("Advance to the departure burn", plan.departure.ignitionS - 60);
    await call(`/universes/${uid}/spacecraft/${named(await state(), "Chaser").id}/maneuvers?activationEpoch=${epoch}`, "POST", { at: "now", delayS: 240, normalMPerS: 1, progradeMPerS: 1, label: "A push off course" });
    await page.getByRole("button", { name: "Advance to a time" }).click();
    await page.getByLabel("Time from now").fill("0.004"); // days: 346 s
    await page.getByRole("dialog", { name: "Advance to a time" }).getByRole("button", { name: "Advance" }).first().click();
    await until(async () => (await state()).spaceflight.maneuvers.some((m) => m.label === "A push off course" && m.status === "executed"), "the push");
    await until(() => page.getByRole("button", { name: "Play" }).isVisible(), "the simulation to stand still");
    await card.getByRole("button", { name: /^Check/ }).click();
    await card.getByRole("button", { name: "Schedule the correction" }).waitFor({ timeout: 30000 });
    log((await page.getByTestId("mission-course").innerText()).split("\n")[0]);
    await card.getByRole("button", { name: "Schedule the correction" }).click();
    const c = await until(async () => (await mission()).plan.corrections?.[0], "the correction in the plan");
    assert.ok(c.deltaVMPerS > 0.5 && c.deltaVMPerS < 3, `a push of 1.4 m/s takes a correction of that order: ${c.deltaVMPerS}`);
  });

  await step("4. it arrives beside the station", async () => {
    plan = (await mission()).plan;
    await advance("Advance to the arrival burn", plan.insertion.ignitionS - 60);
    assert.match((await mission()).phase, /^on the way to Station, [\d,.]+ k?m away$/);
    await advance("Advance to the outcome", plan.trajectoryEndS);
    const done = await until(async () => { const m = await mission(); return m.status === "completed" && m; }, "the mission to be completed");
    const s = await state();
    log(`from the state vectors ${apart(s).toFixed(1)} m; observed ${done.outcome.distanceM.toFixed(1)} m at the arrival, ${done.outcome.distanceAfterRevolutionM.toFixed(1)} m a revolution later`);
    assert.ok(Math.abs(apart(s) - 1000) < 20 && Math.abs(done.outcome.distanceM - 1000) < 5);
    // side by side on screen, and still both readable
    const [one, two] = await page.locator('[data-testid^="spacecraft-label-"]').evaluateAll((x) => x.map((d) => { const r = d.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, left: r.left }; }));
    assert.ok(Math.abs(one.left - two.left) < 60 && (one.bottom <= two.top + 3 || two.bottom <= one.top + 3), `the two name tags overlap: ${JSON.stringify([one, two])}`);
    await page.getByTestId("mission-outcome").scrollIntoViewIfNeeded();
    await shot("16-beside-the-station");
  });

  assert.deepEqual(problems, [], `browser errors: ${problems.join(" | ")}`);
  console.log("ALL PASSED");
} catch (e) {
  failed = true;
  console.error("FAILED:", e && e.stack ? e.stack : e);
  if (page) {
    await page.screenshot({ path: join(SHOTS, "failure.png") }).catch(() => {});
    console.error("page text:", (await page.locator("body").innerText().catch(() => "")).slice(0, 1500));
  }
  for (const p of procs) if (p.exited !== undefined) console.error("server output:", p.output().slice(-1500));
} finally {
  if (browser) await browser.close().catch(() => {});
  for (const p of procs) p.kill();
  process.exit(failed ? 1 : 0);
}
