import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./scripts",
  testMatch: "phase9-latency.mjs",
  timeout: 300_000,
  workers: 1,
  retries: 0,
  use: { channel: "chrome", headless: process.env.ORBIT_PHASE9_MANUAL !== "1", trace: "off",
    launchOptions: { args: ["--host-resolver-rules=MAP localhost [::1]"] } },
});
