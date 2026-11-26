import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 45_000,
  use: { baseURL: process.env["E2E_URL"], browserName: "chromium", trace: "retain-on-failure" },
});
