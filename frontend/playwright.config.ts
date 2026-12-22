// frontend/playwright.config.ts
import { defineConfig } from "@playwright/test";

// Hermetic e2e: the scripted fake backend and its dedicated vite dev server
// run on spare ports, so a locally running demo stack (real LIVE_MCP backend
// on :8000, dev server on :5173) is never reused or disturbed. The real
// backend also answers /info, which is exactly why reuse must not rely on it.
const BACKEND_PORT = 8002;
const FRONTEND_PORT = 5174;

export default defineConfig({
  testDir: "./e2e",
  testIgnore: ["presentation.spec.ts", "workbench.spec.ts"], // Separate real-graph servers.
  timeout: 30_000,
  use: { baseURL: `http://localhost:${FRONTEND_PORT}` },
  webServer: [
    {
      command: `uv run --frozen --extra dev uvicorn scripts.serve_fake:app --port ${BACKEND_PORT}`,
      url: `http://127.0.0.1:${BACKEND_PORT}/info`,
      reuseExistingServer: false,
      cwd: "..",
      env: {
        WATTWEAVE_AGENT_E2E: "1",
        WATTWEAVE_AGENT_MONTHLY_REQUESTS: "1",
        BACKEND_PORT: String(BACKEND_PORT),
      },
    },
    {
      command: `pnpm dev --port ${FRONTEND_PORT} --strictPort`,
      url: `http://localhost:${FRONTEND_PORT}`,
      reuseExistingServer: false,
      env: { VITE_AGENT_DEBUG: "true", VITE_DEV_TOKEN: "dev-token", BACKEND_PORT: String(BACKEND_PORT) },
    },
  ],
});
