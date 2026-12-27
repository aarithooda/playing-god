import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://127.0.0.1:5178",
    trace: "retain-on-failure",
    // PW_CHROMIUM_PATH: use an already installed Chromium when the one this Playwright version expects is not installed.
    launchOptions: {
      args: ["--disable-gpu", "--disable-dev-shm-usage"],
      ...(process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {}),
    },
  },
  // The page as users get it, and once more with missions switched on for the tests of missions (src/missionsEnabled.ts).
  webServer: [{ port: 5178, missions: "" }, { port: 5179, missions: "on" }].map(({ port, missions }) => ({
    command: `npm run dev -- --host 127.0.0.1 --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}`,
    env: { VITE_MISSIONS: missions },
    reuseExistingServer: !process.env.CI,
    timeout: 30_000,
  })),
});
