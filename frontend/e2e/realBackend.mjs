// What every journey against a REAL backend needs: its own servers (never the developer's :8000), a browser, and small helpers.
// Browser: E2E_CHROMIUM=<path>, else Playwright's own, else an installed Chrome/Edge. Python: E2E_PYTHON, else ../.venv, else `python`.
import { spawn } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

export const frontend = resolve(dirname(fileURLToPath(import.meta.url)), "..");
export const root = resolve(frontend, "..");

/** Software rendering by default, the same on every machine; E2E_GPU=1 uses the graphics card and is several times faster. */
const GPU = process.env.E2E_GPU === "1" ? ["--use-gl=angle", "--ignore-gpu-blocklist"] : ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"];

export const procs = [];
export const log = (m) => console.log(`  ${m}`);
export const step = async (name, fn) => {
  const t0 = Date.now();
  await fn();
  console.log(`PASS ${name} (${Date.now() - t0} ms)`);
};
export async function until(fn, what, timeoutMs = 30000, everyMs = 100) {
  const end = Date.now() + timeoutMs;
  let last;
  for (;;) {
    try {
      const v = await fn();
      if (v) return v;
      last = v;
    } catch (e) {
      if (e && e.fatal) throw e;
      last = e;
    }
    if (Date.now() > end) throw new Error(`timed out waiting for ${what} (last: ${last})`);
    await new Promise((r) => setTimeout(r, everyMs));
  }
}
export const norm = (v) => Math.hypot(v.x, v.y, v.z);
export const sub = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });

function pythonPath() {
  if (process.env.E2E_PYTHON) return process.env.E2E_PYTHON;
  for (const p of [join(root, ".venv", "Scripts", "python.exe"), join(root, ".venv", "bin", "python")]) if (existsSync(p)) return p;
  return "python";
}
function spawnServer(cmd, args, opts) {
  const p = spawn(cmd, args, { stdio: ["ignore", "pipe", "pipe"], ...opts });
  let out = "";
  p.stdout.on("data", (d) => (out += d));
  p.stderr.on("data", (d) => (out += d));
  p.output = () => out;
  p.on("error", (e) => (p.failure = e));
  p.on("exit", (code) => (p.exited = code));
  procs.push(p);
  return p;
}
function browserCandidates() {
  const out = [];
  if (process.env.E2E_CHROMIUM) out.push({ executablePath: process.env.E2E_CHROMIUM });
  try {
    const p = chromium.executablePath();
    if (p && existsSync(p)) out.push({ executablePath: p });
  } catch {
    /* no bundled browser */
  }
  const cache = process.env.PLAYWRIGHT_BROWSERS_PATH ?? join(process.env.LOCALAPPDATA ?? join(process.env.HOME ?? "", ".cache"), "ms-playwright");
  if (existsSync(cache)) {
    for (const d of readdirSync(cache).filter((x) => /^chromium-\d+$/.test(x)).sort().reverse()) {
      for (const rel of ["chrome-win64/chrome.exe", "chrome-win/chrome.exe", "chrome-linux64/chrome", "chrome-linux/chrome", "chrome-mac/Chromium.app/Contents/MacOS/Chromium"]) {
        if (existsSync(join(cache, d, rel))) out.push({ executablePath: join(cache, d, rel) });
      }
    }
  }
  out.push({ channel: "chrome" }, { channel: "msedge" });
  return out;
}
export async function launchBrowser() {
  const errors = [];
  for (const candidate of browserCandidates()) {
    try {
      const b = await chromium.launch({ ...candidate, headless: true, args: GPU });
      log(`browser: ${candidate.executablePath ?? candidate.channel} (${b.version()})`);
      return b;
    } catch (e) {
      errors.push(`${candidate.executablePath ?? candidate.channel}: ${String(e.message).split(/\r?\n/)[0]}`);
    }
  }
  throw new Error(`no launchable Chromium/Chrome/Edge found; set E2E_CHROMIUM. Tried: ${errors.join(" | ")}`);
}

/** Starts a backend that keeps nothing on disk and Vite in front of it, and waits until both answer. */
export async function startServers(backendPort, vitePort) {
  if (backendPort === 8000) throw new Error("refusing to use port 8000 (the developer's own backend)");
  const api = `http://127.0.0.1:${backendPort}`;
  const app = `http://localhost:${vitePort}`;
  spawnServer(pythonPath(), ["-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", String(backendPort), "--log-level", "warning"], { cwd: root, env: { ...process.env, PG_DATA_DIR: "off" } });
  spawnServer(process.execPath, [join(frontend, "node_modules", "vite", "bin", "vite.js"), "--port", String(vitePort), "--strictPort"], {
    cwd: frontend,
    env: { ...process.env, BACKEND_URL: api },
  });
  const alive = () => {
    for (const p of procs) {
      if (p.failure) throw Object.assign(new Error(`a server could not be started: ${p.failure.message}`), { fatal: true });
      if (p.exited !== undefined) throw Object.assign(new Error(`a server exited early (code ${p.exited}): ${p.output().slice(-800)}`), { fatal: true });
    }
  };
  await until(async () => (alive(), (await fetch(`${api}/healthz`)).ok), "backend health", 60000);
  await until(async () => (alive(), (await fetch(`${app}/healthz`)).ok), "vite proxy to the backend", 60000);
  return { api, app };
}

/** One journey in a universe of its own: servers, universe `presetId`, browser and page; `run` gets the tools. Ends the process with its result.
 *  Screenshots go to test-results/<folder>/; with PG_UPDATE_EVIDENCE=1 also to docs/evidence/space-mission-design/. */
export async function journey({ title, folder, presetId, backendPort, vitePort }, run) {
  const shots = join(frontend, "test-results", folder), evidence = join(root, "docs", "evidence", "space-mission-design");
  let browser, page, failed = false;
  try {
    console.log(title);
    mkdirSync(shots, { recursive: true });
    const { api, app } = await startServers(Number(process.env.E2E_BACKEND_PORT ?? backendPort), Number(process.env.E2E_VITE_PORT ?? vitePort));
    const call = async (path, method = "GET", body) => {
      const r = await fetch(`${api}/api/v1${path}`, { method, ...(body ? { headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {}) });
      const text = await r.text();
      if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${text.slice(0, 300)}`);
      return text ? JSON.parse(text) : null;
    };
    await call("/universes", "POST", { source: { kind: "preset", presetId }, activate: true });
    const list = await call("/universes");
    const uid = list.universes.find((u) => u.active).id, epoch = list.activationEpoch;
    const state = () => call(`/universes/${uid}/state`);
    const change = (path, body) => call(`/universes/${uid}${path}?activationEpoch=${epoch}`, "POST", body);
    browser = await launchBrowser();
    page = await browser.newPage({ viewport: { width: 1500, height: 900 }, deviceScaleFactor: 1 });
    const problems = [];
    page.on("console", (m) => { if (m.type() === "error") problems.push(m.text().slice(0, 600)); });
    page.on("pageerror", (e) => problems.push(`PAGEERROR ${e.message}`));
    // the application brings everything it needs (typefaces and pictures included): nothing may be asked of another machine
    page.on("request", (r) => { const u = new URL(r.url()); if (/^(http|ws)s?:$/.test(u.protocol) && !["localhost", "127.0.0.1"].includes(u.hostname)) problems.push(`request to ${u.hostname}`); });
    page.on("response", (r) => { if (r.status() >= 400 && r.url().includes("/api/")) problems.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`); });
    const shot = async (name) => {
      await page.waitForTimeout(800);
      await page.screenshot({ path: join(shots, `${name}.png`) });
      if (process.env.PG_UPDATE_EVIDENCE === "1") { mkdirSync(evidence, { recursive: true }); copyFileSync(join(shots, `${name}.png`), join(evidence, `${name}.png`)); }
    };
    const card = page.getByTestId("mission-card");
    const mission = async () => (await state()).spaceflight.missions[0];
    /** Press one of the card's "Advance to ..." buttons and wait until the simulation stands still there. */
    const advance = async (name, targetS) => {
      await card.getByRole("button", { name }).click();
      await until(async () => (await state()).simulationTimeS >= targetS - 1 && (await page.getByRole("button", { name: "Play" }).isVisible()), `the simulation to reach ${targetS}`, 90000, 200);
    };
    /** Advance by a span typed into the dialog of the bottom bar. */
    const advanceDays = async (days) => {
      const before = (await state()).simulationTimeS;
      await page.getByRole("button", { name: "Advance to a time" }).click();
      await page.getByLabel("Time from now").fill(String(days));
      await page.getByRole("dialog", { name: "Advance to a time" }).getByRole("button", { name: "Advance" }).first().click();
      await until(async () => (await state()).simulationTimeS >= before + days * 86400 - 1 && (await page.getByRole("button", { name: "Play" }).isVisible()), `the simulation to advance by ${days} days`, 90000, 200);
    };
    await run({ app, page, card, state, change, mission, advance, advanceDays, shot });
    if (problems.length > 0) throw new Error(`browser errors: ${problems.join(" | ")}`);
    console.log("ALL PASSED");
  } catch (e) {
    failed = true;
    console.error("FAILED:", e && e.stack ? e.stack : e);
    if (page) {
      await page.screenshot({ path: join(shots, "failure.png") }).catch(() => {});
      console.error("page text:", (await page.locator("body").innerText().catch(() => "")).slice(0, 1500));
    }
    for (const p of procs) if (p.exited !== undefined) console.error("server output:", p.output().slice(-1500));
  } finally {
    if (browser) await browser.close().catch(() => {});
    for (const p of procs) p.kill();
    process.exit(failed ? 1 : 0);
  }
}
