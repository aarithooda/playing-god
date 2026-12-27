/// <reference types="vitest" />
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// The backend serves /api/v1/* and /healthz itself, so the dev proxy forwards paths unchanged
// (no prefix rewrite). Set BACKEND_URL (shell or .env) if the backend is not on 127.0.0.1:8000.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  const target = env.BACKEND_URL || "http://127.0.0.1:8000";
  return {
    cacheDir: env.VITE_MISSIONS === "on" ? "node_modules/.vite-missions" : "node_modules/.vite", // the browser tests run both at once (playwright.config.ts)
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        "/api": { target },
        "/healthz": { target },
      },
    },
    test: {
      environment: "jsdom",
      include: ["src/**/*.test.{ts,tsx}"],
      // Node has a localStorage of its own, which is undefined without a file to keep it in and hides the one of jsdom, the page's
      poolOptions: { forks: { execArgv: ["--no-experimental-webstorage"] } },
    },
  };
});
