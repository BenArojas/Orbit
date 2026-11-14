import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./src/orbit/foundation",
  testMatch: "**/*.browser.spec.ts",
  workers: 1,
  retries: 0,
  timeout: 120_000,
  outputDir: "/private/tmp/orbit-phase3-browser",
  use: { channel: "chrome", headless: true, viewport: { width: 1440, height: 1000 } },
});
