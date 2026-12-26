// Real-backend journey between planets (NOT stubbed). Not part of vitest; run with:
//     cd frontend && npm run e2e:interplanetary
// Starts its own backend (default :8015) and Vite (default :5187) and flies Earth to Mars through the real UI:
//   find the launch window -> advance to it -> put a spacecraft in its departure plane -> design and commit the transfer -> depart ->
//   push the spacecraft off course -> check the course and correct it -> arrive -> then change the orbit about Mars by goal.
// The launch energy, the miss and both final orbits are recomputed here from raw state vectors, not taken from the interface.
// Screenshots go to test-results/interplanetary/; with PG_UPDATE_EVIDENCE=1 also to docs/evidence/space-mission-design/.
import assert from "node:assert/strict";
import { copyFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { frontend, launchBrowser, log, norm, procs, root, startServers, step, sub, until } from "./realBackend.mjs";

const SHOTS = join(frontend, "test-results", "interplanetary");
const EVIDENCE = join(root, "docs", "evidence", "space-mission-design");
const G = 6.6743e-11;
const DAY = 86400;

/** Two-body orbit of `a` about `b` from their raw states (vis-viva and the angular momentum). */
function orbitAbout(a, b) {
  const r = sub(a.positionM, b.positionM), v = sub(a.velocityMPerS, b.velocityMPerS), mu = G * (a.massKg + b.massKg);
  const energy = norm(v) ** 2 / 2 - mu / norm(r);
  const h = Math.hypot(r.y * v.z - r.z * v.y, r.z * v.x - r.x * v.z, r.x * v.y - r.y * v.x);
  const e = Math.sqrt(Math.max(0, 1 + (2 * energy * h * h) / (mu * mu)));
  const sma = -mu / (2 * energy);
  return { e, c3: 2 * energy, periapsisAltitudeM: sma * (1 - e) - b.radiusM, apoapsisAltitudeM: sma * (1 + e) - b.radiusM };
}

let browser;
let page;
let failed = false;
try {
  console.log("Interplanetary real-backend journey");
  mkdirSync(SHOTS, { recursive: true });
  const { api, app } = await startServers(Number(process.env.E2E_BACKEND_PORT ?? 8015), Number(process.env.E2E_VITE_PORT ?? 5187));
  const call = async (path, method = "GET", body) => {
    const r = await fetch(`${api}/api/v1${path}`, { method, ...(body ? { headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {}) });
    const text = await r.text();
    if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${text.slice(0, 300)}`);
    return text ? JSON.parse(text) : null;
  };
  await call("/universes", "POST", { source: { kind: "preset", presetId: "solar-system-j2000" }, activate: true });
  const scope = async () => { const l = await call("/universes"); return { id: l.universes.find((u) => u.active).id, epoch: l.activationEpoch }; };
  const { id: uid, epoch } = await scope();
  const state = () => call(`/universes/${uid}/state`);
  const named = (s, start) => s.bodies.find((b) => b.kind !== "spacecraft" && b.name.startsWith(start));
  const ship = (s) => s.bodies.find((b) => b.kind === "spacecraft");

  browser = await launchBrowser();
  page = await browser.newPage({ viewport: { width: 1500, height: 900 }, deviceScaleFactor: 1 });
  const problems = [];
  page.on("console", (m) => { if (m.type() === "error") problems.push(m.text().slice(0, 600)); });
  page.on("pageerror", (e) => problems.push(`PAGEERROR ${e.message}`));
  page.on("response", (r) => { if (r.status() >= 400 && r.url().includes("/api/")) problems.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`); });
  const shot = async (name) => {
    await page.waitForTimeout(500);
    await page.screenshot({ path: join(SHOTS, `${name}.png`) });
    if (process.env.PG_UPDATE_EVIDENCE === "1") { mkdirSync(EVIDENCE, { recursive: true }); copyFileSync(join(SHOTS, `${name}.png`), join(EVIDENCE, `${name}.png`)); }
  };
  const card = page.getByTestId("mission-card");
  /** Presses a button that runs the simulation to a time, and waits until the simulation stands still at or past it. */
  const advance = async (button, targetS) => {
    await button.click();
    await until(async () => (await state()).simulationTimeS >= targetS - 1 && (await page.getByRole("button", { name: "Play" }).isVisible()), `the simulation to reach ${targetS}`, 90000, 200);
  };
  const advanceBy = async (days) => {
    const target = (await state()).simulationTimeS + days * DAY;
    await page.getByRole("button", { name: "Advance to a time" }).click();
    await page.getByLabel("Time from now").fill(String(days));
    await advance(page.getByRole("dialog", { name: "Advance to a time" }).getByRole("button", { name: "Advance" }).first(), target);
  };
  let plan;

  await step("1. the explorer finds the 2001 opportunity by itself", async () => {
    await page.goto(app);
    await page.getByRole("button", { name: /^Missions/ }).click();
    await page.getByRole("button", { name: "Find launch windows…" }).click();
    await page.getByTestId("chosen-window").waitFor({ timeout: 30000 });
    assert.match(await page.getByTestId("chosen-departure").innerText(), /(Mar|Apr|May) 2001/); // JPL 82-43 lists the 2001 opportunity in these months
    await shot("10-launch-windows");
  });

  await step("2. the simulation advances to the window and stops there", async () => {
    await page.getByRole("button", { name: "Advance to the window" }).click();
    await page.getByText("At the window").waitFor({ timeout: 90000 });
    await until(() => page.getByRole("button", { name: "Play" }).isVisible(), "the simulation to stand still");
  });

  await step("3. a spacecraft is placed in the plane the departure needs", async () => {
    await page.getByRole("button", { name: "New spacecraft in this plane…" }).click();
    await page.getByRole("button", { name: "Create spacecraft" }).click();
    const s = await until(async () => { const x = await state(); return ship(x) && x; }, "the spacecraft in the backend state");
    const o = orbitAbout(ship(s), named(s, "Earth"));
    assert.ok(Math.abs(o.periapsisAltitudeM - 300e3) < 1e3 && o.e < 1e-3, `a 300 km circular orbit: ${JSON.stringify(o)}`);
  });

  await step("4. the transfer is designed with every body's gravity: a proposal, then committed", async () => {
    await page.getByRole("button", { name: "Design transfer" }).click();
    await page.getByTestId("mission-plan").waitFor({ timeout: 90000 });
    const s = await state();
    plan = s.spaceflight.missions[0].plan;
    assert.equal(s.spaceflight.missions[0].committed, false);
    assert.equal(s.spaceflight.maneuvers.length, 0, "a proposal schedules nothing");
    await shot("11-mars-transfer-plan");
    await page.getByRole("button", { name: "Commit plan" }).click();
    await until(async () => (await state()).spaceflight.maneuvers.length === 2, "both burns to be scheduled");
  });

  await step("5. the departure burn gives the launch energy the plan promised", async () => {
    await advance(card.getByRole("button", { name: "Advance to the departure burn" }), plan.departure.ignitionS - 60);
    await advanceBy(0.02);
    const s = await state();
    const c3 = orbitAbout(ship(s), named(s, "Earth")).c3;
    log(`C3 from the state vectors ${(c3 / 1e6).toFixed(3)} km²/s², planned ${(plan.departure.c3M2PerS2 / 1e6).toFixed(3)}`);
    assert.ok(Math.abs(c3 - plan.departure.c3M2PerS2) < 0.01 * plan.departure.c3M2PerS2);
  });

  await step("6. pushed off course, the flight is checked and corrected", async () => {
    await advanceBy(20);
    await card.getByRole("button", { name: "Check the course" }).click();
    await page.getByText("It is on course and needs no correction.", { exact: false }).waitFor({ timeout: 30000 });
    await call(`/universes/${uid}/spacecraft/${ship(await state()).id}/maneuvers?activationEpoch=${epoch}`, "POST", { at: "now", delayS: 60, normalMPerS: 3, progradeMPerS: 2, label: "A push off course" });
    await advanceBy(0.5);
    await card.getByRole("button", { name: /^Check/ }).click();
    await card.getByRole("button", { name: "Schedule the correction" }).waitFor({ timeout: 30000 });
    const said = await page.getByTestId("mission-course").innerText();
    log(said.split("\n")[0]);
    await page.getByTestId("mission-course").scrollIntoViewIfNeeded();
    await shot("12-course-correction");
    await card.getByRole("button", { name: "Schedule the correction" }).click();
    const s = await until(async () => { const x = await state(); return x.spaceflight.missions[0].plan.corrections.length === 1 && x; }, "the correction in the plan");
    const c = s.spaceflight.missions[0].plan.corrections[0];
    assert.ok(c.deltaVMPerS > 1 && c.deltaVMPerS < 10, `a push of 3.6 m/s takes a correction of that order: ${c.deltaVMPerS}`);
    await card.getByTestId("mission-timeline").getByText("Course correction").waitFor();
  });

  await step("7. it arrives in the orbit asked for, recomputed from the state vectors", async () => {
    await advanceBy(1);
    plan = (await state()).spaceflight.missions[0].plan;
    await advance(card.getByRole("button", { name: "Advance to the insertion burn" }), plan.insertion.ignitionS - 60);
    await advance(card.getByRole("button", { name: /^Advance to the outcome/ }), plan.trajectoryEndS);
    await until(async () => (await state()).spaceflight.missions[0].status === "completed", "the mission to be completed");
    const s = await state();
    const o = orbitAbout(ship(s), named(s, "Mars"));
    log(`about Mars: ${(o.periapsisAltitudeM / 1e3).toFixed(1)} x ${(o.apoapsisAltitudeM / 1e3).toFixed(1)} km, e = ${o.e.toFixed(5)}`);
    assert.ok(Math.abs(o.periapsisAltitudeM - 400e3) < 50e3 && Math.abs(o.apoapsisAltitudeM - 400e3) < 50e3);
    await shot("13-in-orbit-about-mars");
  });

  await step("8. the orbit about Mars is changed by saying what it should become", async () => {
    await page.getByLabel("Change the orbit").selectOption("orbit");
    await page.getByLabel(/Lowest altitude/).fill("1000");
    await page.getByLabel(/Highest altitude/).fill("1000");
    await page.getByRole("button", { name: "Work out the burns" }).click();
    await page.getByTestId("orbit-change").waitFor({ timeout: 30000 });
    assert.equal((await state()).spaceflight.maneuvers.filter((m) => m.status === "planned").length, 0, "a proposal schedules nothing");
    await page.getByTestId("orbit-change").scrollIntoViewIfNeeded();
    await shot("14-orbit-change");
    await page.getByRole("button", { name: "Schedule these burns" }).click();
    await until(async () => (await state()).spaceflight.maneuvers.filter((m) => m.status === "planned").length === 2, "two burns to be scheduled");
    await advanceBy(0.25);
    const s = await state();
    const o = orbitAbout(ship(s), named(s, "Mars"));
    log(`about Mars: ${(o.periapsisAltitudeM / 1e3).toFixed(1)} x ${(o.apoapsisAltitudeM / 1e3).toFixed(1)} km`);
    assert.ok(Math.abs(o.periapsisAltitudeM - 1000e3) < 10e3 && Math.abs(o.apoapsisAltitudeM - 1000e3) < 10e3);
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
