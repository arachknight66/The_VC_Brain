import type { MetadataRoute } from "next";

function siteOrigin(): string {
  const explicit = process.env.VC_BRAIN_WEB_BASE_URL?.trim();
  if (explicit && /^https?:\/\//i.test(explicit)) return explicit.replace(/\/$/, "");
  const vercelProd = process.env.VERCEL_PROJECT_PRODUCTION_URL?.trim();
  if (vercelProd) return (vercelProd.startsWith("http") ? vercelProd : `https://${vercelProd}`).replace(/\/$/, "");
  return "http://localhost:3000";
}

export default function robots(): MetadataRoute.Robots {
  const origin = siteOrigin();
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/login", "/legal/"],
        disallow: ["/api/", "/accept-invitation", "/onboarding"],
      },
    ],
    sitemap: `${origin}/sitemap.xml`,
  };
}
