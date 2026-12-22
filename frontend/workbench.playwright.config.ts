import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e", testMatch: "workbench.spec.ts", workers: 1, timeout: 30_000,
  use: { baseURL: "http://127.0.0.1:8012", headless: false },
  webServer: {
    command: ".venv/bin/python scripts/serve_workbench_e2e.py",
    cwd: "..",
    url: "http://127.0.0.1:8012/workbench-api/session",
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
