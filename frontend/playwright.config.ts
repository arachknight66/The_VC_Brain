import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.PLAYWRIGHT_PORT || 3187);
const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    baseURL,
    trace: "retain-on-failure",
    // Reference images only match when every machine draws text the same way. Headless Chromium hints
    // glyphs fully unless told otherwise, whatever fontconfig says; e2e/fonts.conf covers the smoothing.
    launchOptions: {
      args: ["--font-render-hinting=none"],
      env: { ...process.env, FONTCONFIG_FILE: path.resolve("e2e/fonts.conf") } as Record<string, string>,
    },
  },
  webServer: {
    command: `npm run dev -- --hostname 127.0.0.1 --port ${port}`,
    url: baseURL,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: {
      NODE_ENV: "development",
      VC_BRAIN_ALLOW_GUEST: "true",
      VC_BRAIN_PRODUCT_PREVIEW: "true",
      PORT: String(port),
      HOSTNAME: "127.0.0.1",
      PLAYWRIGHT_DIST_DIR: ".next-playwright",
    },
  },
});
