import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  timeout: 45_000,
  expect: { timeout: 10_000 },
  workers: 1, // one database, and airplane mode is easier to follow alone
  reporter: "list",
  use: { baseURL: "http://localhost:8090", channel: "chrome", locale: "ar", trace: "retain-on-failure" },
  projects: [{ name: "phone", use: { ...devices["Pixel 7"], viewport: { width: 360, height: 740 }, channel: "chrome" } }],
  webServer: { command: "./e2e/stack.sh", url: "http://localhost:8090/api/v1/health", timeout: 60_000,
               reuseExistingServer: false, gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 } },
});
