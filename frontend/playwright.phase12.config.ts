import { defineConfig, devices } from "@playwright/test";

if (process.env.WORKSPHERE_E2E !== "1") {
  throw new Error("Set WORKSPHERE_E2E=1 only against a local synthetic test environment.");
}

export default defineConfig({
  testDir: "./e2e",
  testMatch: "phase12-release.spec.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 420_000,
  expect: { timeout: 20_000 },
  reporter: "list",
  outputDir: process.env.TEMP ? `${process.env.TEMP}/worksphere-phase12-playwright` : "/tmp/worksphere-phase12-playwright",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://localhost:3000",
    trace: "off",
    screenshot: "off",
    video: "off",
  },
});
