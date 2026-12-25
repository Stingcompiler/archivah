import { defineConfig, devices } from "@playwright/test";

// Each slot has its own ports and database, so two browsers can be tested at the same time:
//   npm run e2e:chrome & npm run e2e:safari
const slot = Number(process.env.E2E_SLOT ?? 0);
const address = `http://localhost:${8090 + slot * 10}`;

export default defineConfig({
  testDir: "e2e",
  outputDir: `test-results/slot-${slot}`,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  workers: 1, // one database, and airplane mode is easier to follow alone
  reporter: "list",
  use: { baseURL: address, locale: "ar", trace: "retain-on-failure" },
  projects: [
    { name: "phone", use: { ...devices["Pixel 7"], viewport: { width: 360, height: 740 }, channel: "chrome",
                               launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] } } },
    // Safari's engine at iPhone size. It is not an iPhone: storage limits and installing still need a real one.
    { name: "iphone", use: { ...devices["iPhone 15"] } },
  ],
  webServer: { command: "./e2e/stack.sh", url: `${address}/api/v1/health`, timeout: 60_000, env: { E2E_SLOT: String(slot) },
               reuseExistingServer: false, gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 } },
});
