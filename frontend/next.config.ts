import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  devIndicators: false,
  // Host-mapped Compose and Playwright browsers use loopback hostnames for HMR.
  allowedDevOrigins: ["127.0.0.1"],
  // Keep browser tests isolated from a developer's live preview server.
  ...((process.env.PLAYWRIGHT_DIST_DIR || process.env.VC_BRAIN_BUILD_DIST_DIR)
    ? { distDir: process.env.PLAYWRIGHT_DIST_DIR || process.env.VC_BRAIN_BUILD_DIST_DIR }
    : {}),
};

export default nextConfig;
