import { defineConfig, devices } from "@playwright/test";

if (process.env.WORKSPHERE_E2E !== "1") {
  throw new Error(
    "Set WORKSPHERE_E2E=1 only against a local synthetic test environment.",
  );
}

for (const endpoint of [process.env.WS_TEST_API, process.env.WS_TEST_ORIGIN]) {
  if (endpoint !== undefined) {
    const url = new URL(endpoint);
    if (
      url.protocol !== "http:" ||
      !["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
    ) {
      throw new Error("Browser tests require a local HTTP server.");
    }
  }
}

export default defineConfig({
  testDir: "./e2e",
  testMatch: ["release.spec.ts", "product.spec.ts"],
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 420_000,
  expect: { timeout: 20_000 },
  reporter: "list",
  outputDir: process.env.TEMP
    ? `${process.env.TEMP}/worksphere-phase12-playwright`
    : "/tmp/worksphere-phase12-playwright",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.WS_TEST_ORIGIN ?? "http://localhost:3000",
    trace: "off",
    screenshot: "off",
    video: "off",
  },
});
