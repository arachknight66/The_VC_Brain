import type { NextConfig } from "next";

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "X-DNS-Prefetch-Control", value: "on" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const nextConfig: NextConfig = {
  devIndicators: false,
  poweredByHeader: false,
  // Host-mapped Compose and Playwright browsers use loopback hostnames for HMR.
  allowedDevOrigins: ["127.0.0.1"],
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: securityHeaders,
      },
    ];
  },
  // Keep browser tests isolated from a developer's live preview server.
  ...((process.env.PLAYWRIGHT_DIST_DIR || process.env.VC_BRAIN_BUILD_DIST_DIR)
    ? { distDir: process.env.PLAYWRIGHT_DIST_DIR || process.env.VC_BRAIN_BUILD_DIST_DIR }
    : {}),
};

export default nextConfig;
