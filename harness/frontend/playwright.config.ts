// Playwright E2E configuration. The tests and the web server wiring ship
// with WP5/WP8 (the full stack runs via `make up`); the config exists from
// WP1 so the frontend project carries its E2E tooling from the start.

import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  retries: 0,
  use: {
    baseURL: "https://chat.localhost",
  },
});
