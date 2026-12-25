import { defineConfig } from "@playwright/test";

// Runs against the built client (`npm run build`) behind the service's own policy headers. Uses a Chromium that is
// already on the machine; `npx playwright install chromium` gets one if there is none.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  timeout: 45_000,
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:8102", viewport: { width: 1280, height: 800 } },
  webServer: { command: "node mock/server.mjs 8102", url: "http://127.0.0.1:8102/api/healthz", reuseExistingServer: false },
});
