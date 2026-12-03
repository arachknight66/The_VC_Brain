import type { MetadataRoute } from "next";

function siteOrigin(): string {
  const explicit = process.env.VC_BRAIN_WEB_BASE_URL?.trim();
  if (explicit && /^https?:\/\//i.test(explicit)) return explicit.replace(/\/$/, "");
  const vercelProd = process.env.VERCEL_PROJECT_PRODUCTION_URL?.trim();
  if (vercelProd) return (vercelProd.startsWith("http") ? vercelProd : `https://${vercelProd}`).replace(/\/$/, "");
  return "http://localhost:3000";
}

export default function sitemap(): MetadataRoute.Sitemap {
  const origin = siteOrigin();
  const now = new Date();
  return [
    { url: `${origin}/`, lastModified: now, changeFrequency: "weekly", priority: 1 },
    { url: `${origin}/login`, lastModified: now, changeFrequency: "monthly", priority: 0.7 },
    { url: `${origin}/legal/terms`, lastModified: now, changeFrequency: "monthly", priority: 0.3 },
    { url: `${origin}/legal/privacy`, lastModified: now, changeFrequency: "monthly", priority: 0.3 },
    { url: `${origin}/legal/subprocessors`, lastModified: now, changeFrequency: "monthly", priority: 0.3 },
  ];
}
