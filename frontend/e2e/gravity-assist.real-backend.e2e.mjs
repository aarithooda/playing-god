// Real-backend journey past a third body (NOT stubbed). Not part of vitest; run with:
//     cd frontend && npm run e2e:gravity-assist
// Starts its own backend (default :8019) and Vite (default :5191) and flies Earth to Mercury past Venus through the real UI:
//   look for a route -> compare it with the direct way -> advance to it -> put a spacecraft in its departure plane -> design and commit ->
//   depart -> pass Venus -> the trim -> enter orbit about Mercury.
// What Venus did, the trim and the final orbit are recomputed here from raw state vectors, not taken from the interface.
// Screenshots go to test-results/gravity-assist/; with PG_UPDATE_EVIDENCE=1 also to docs/evidence/space-mission-design/.
import assert from "node:assert/strict";
import { journey, log, norm, step, sub, until } from "./realBackend.mjs";

const G = 6.6743e-11;
const AU = 1.495978707e11;
const cross = (a, b) => ({ x: a.y * b.z - a.z * b.y, y: a.z * b.x - a.x * b.z, z: a.x * b.y - a.y * b.x });

await journey({ title: "Gravity-assist real-backend journey", folder: "gravity-assist", presetId: "solar-system-j2000", backendPort: 8019, vitePort: 5191 },
  async ({ app, page, card, state, mission, advance, advanceDays, shot }) => {
  const named = (s, start) => s.bodies.find((b) => b.kind !== "spacecraft" && b.name.startsWith(start));
  const ship = (s) => s.bodies.find((b) => b.kind === "spacecraft");
  /** The spacecraft's two-body orbit about a body, from the state vectors alone (an ellipse or a hyperbola). */
  const orbit = (s, name) => {
    const b = named(s, name), c = ship(s), mu = G * (b.massKg + c.massKg);
    const r = sub(c.positionM, b.positionM), v = sub(c.velocityMPerS, b.velocityMPerS);
    const a = 1 / (2 / norm(r) - norm(v) ** 2 / mu), e = Math.sqrt(Math.max(0, 1 - norm(cross(r, v)) ** 2 / (mu * a)));
    return { e, perihelion: a * (1 - e), periapsis: a * (1 - e) - b.radiusM, apoapsis: a * (1 + e) - b.radiusM };
  };
  let plan;

  await step("1. the explorer finds a way past Venus that costs less than the direct one", async () => {
    await page.goto(app);
    await page.getByRole("button", { name: /^Missions/ }).click();
    await page.getByRole("button", { name: "Find launch windows…" }).click();
    await page.locator("#win-to").selectOption("body-mercury");
    await page.locator("#win-route").selectOption("flyby");
    await page.getByRole("button", { name: "Find routes" }).click();
    const table = page.getByRole("table", { name: "Ways there" });
    await table.waitFor({ timeout: 90000 });
    assert.match(await table.getByRole("row").nth(1).innerText(), /Venus/);
    assert.match(await table.getByRole("row").last().innerText(), /direct/);
    const saves = (await page.getByTestId("chosen-saves").innerText()).trim();
    log(`the cheapest route saves ${saves}`);
    assert.match(saves, /^1\.\d+ km\/s$/);
    await shot("25-routes-past-venus");
  });

  await step("2. the direct way is there to compare with", async () => {
    await page.getByRole("button", { name: "Choose the direct way" }).click();
    await page.getByRole("img", { name: /^Directly from Earth/ }).waitFor();
    assert.equal(await page.getByTestId("chosen-flyby").count(), 0);
    await page.getByRole("button", { name: "Choose route 1", exact: true }).click();
    await page.getByRole("img", { name: /past Venus on/ }).waitFor();
  });

  await step("3. the simulation advances to the departure, and a spacecraft is placed in the plane it needs", async () => {
    await page.getByRole("button", { name: "Advance to the window" }).click();
    await page.getByText("At the window").waitFor({ timeout: 90000 });
    await until(() => page.getByRole("button", { name: "Play" }).isVisible(), "the simulation to stand still");
    await page.getByRole("button", { name: "New spacecraft in this plane…" }).click();
    await page.getByRole("button", { name: "Fill the tanks for it" }).click(); // 11 km/s are more than the usual tank holds
    await page.getByRole("button", { name: "Create spacecraft" }).click();
    await until(async () => ship(await state()), "the spacecraft in the backend state");
  });

  await step("4. the route is designed with every body's gravity, and committed", async () => {
    await page.getByRole("button", { name: "Design transfer" }).click();
    await page.getByTestId("mission-plan").waitFor({ timeout: 90000 });
    plan = (await mission()).plan;
    assert.equal(plan.kind, "assist");
    log(`planned: past Venus at ${(plan.flyby.altitudeM / 1e3).toFixed(0)} km, turned by ${plan.flyby.turnAngleDeg.toFixed(1)} degrees, ${(plan.totals.deltaVMPerS / 1e3).toFixed(3)} km/s in all`);
    await shot("26-plan-past-venus");
    await page.getByRole("button", { name: "Commit plan" }).click();
    await until(async () => (await state()).spaceflight.maneuvers.length === 4, "departure, flyby, trim and insertion to be scheduled");
  });

  let before;
  await step("5. it departs and is on course for the point beside Venus", async () => {
    await advance("Advance to the departure burn", plan.departure.ignitionS - 60);
    await advanceDays(10);
    before = orbit(await state(), "Sun");
    await card.getByRole("button", { name: "Check the course" }).click();
    await page.getByTestId("mission-course").getByText("from its aim point beside Venus. It is on course", { exact: false }).waitFor({ timeout: 60000 });
  });

  await step("6. Venus turns the flight, without fuel, and the spacecraft trims its course behind it", async () => {
    await advance("Advance to the flyby of Venus", plan.flyby.epochS - 3600);
    const s = await state(), o = orbit(s, "Venus"), tanks = ship(s).massKg;
    log(`at Venus: periapsis ${(o.periapsis / 1e3).toFixed(1)} km, eccentricity ${o.e.toFixed(3)}; planned ${(plan.flyby.altitudeM / 1e3).toFixed(1)} km`);
    assert.ok(o.e > 1 && Math.abs(o.periapsis - plan.flyby.altitudeM) < 50e3, "the closest approach of the plan");
    await shot("27-at-venus");
    await advance("Advance to the trim after the flyby", plan.flyby.epochS + 86400);
    const t = await state(), after = orbit(t, "Sun"), trim = t.spaceflight.maneuvers.find((n) => n.role === "trim");
    const missed = t.spaceflight.missions[0].agreement.find((a) => a.role === "departure").positionDifferenceM;
    log(`perihelion ${(before.perihelion / AU).toFixed(3)} AU before Venus, ${(after.perihelion / AU).toFixed(3)} AU behind it; trim ${trim.deliveredDeltaVMPerS.toFixed(4)} m/s for ${(missed * 1e3).toFixed(1)} mm at the departure`);
    assert.ok(after.perihelion < before.perihelion - 0.1 * AU, "Venus takes the flight further in");
    assert.equal(trim.status, "executed");
    // How the page steps decides the round-off: up to 12 mm at the departure in 160 flights, and 12.6 m/s of trim per metre, within 0.01 m/s (SPACE_MISSION_DESIGN.md 5.17).
    assert.ok(missed < 0.03, "it leaves where the plan has it, but for round-off");
    assert.ok(trim.failure === null && trim.deliveredDeltaVMPerS < 20 * missed + 0.01, "the trim takes back what the flyby made of that, and no more");
    assert.ok(tanks - ship(t).massKg < 2, "next to no propellant");
  });

  await step("7. it enters the orbit about Mercury, recomputed from the state vectors", async () => {
    await advance("Advance to the insertion burn", plan.insertion.ignitionS - 60);
    await advance(/^Advance to the outcome/, plan.trajectoryEndS);
    await until(async () => (await mission()).status === "completed", "the mission to be completed");
    const o = orbit(await state(), "Mercury");
    log(`about Mercury: ${(o.periapsis / 1e3).toFixed(1)} x ${(o.apoapsis / 1e3).toFixed(1)} km`);
    assert.ok(Math.abs(o.periapsis - 400e3) < 50e3 && Math.abs(o.apoapsis - 400e3) < 50e3);
    await page.getByTestId("mission-agreement").scrollIntoViewIfNeeded();
    await shot("28-in-orbit-about-mercury");
  });
});
