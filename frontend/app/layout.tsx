import type { Metadata } from "next";
import { Libre_Franklin, Source_Serif_4 } from "next/font/google";
import { Analytics } from "@vercel/analytics/react";
import { SpeedInsights } from "@vercel/speed-insights/next";
import "./globals.css";

/** The product speaks in one sans. */
const sans = Libre_Franklin({
  variable: "--font-sans",
  subsets: ["latin", "latin-ext"],
  display: "swap",
});

/** The serif is reserved for quoted source material. */
const source = Source_Serif_4({
  variable: "--font-source",
  subsets: ["latin", "latin-ext"],
  display: "swap",
});

function resolveMetadataBase(): URL {
  const explicit = process.env.VC_BRAIN_WEB_BASE_URL?.trim();
  if (explicit && /^https?:\/\//i.test(explicit)) {
    return new URL(explicit);
  }
  const vercelProd = process.env.VERCEL_PROJECT_PRODUCTION_URL?.trim();
  if (vercelProd) {
    return new URL(vercelProd.startsWith("http") ? vercelProd : `https://${vercelProd}`);
  }
  const vercelPreview = process.env.VERCEL_URL?.trim();
  if (vercelPreview) {
    return new URL(vercelPreview.startsWith("http") ? vercelPreview : `https://${vercelPreview}`);
  }
  return new URL("http://localhost:3000");
}

export const metadata: Metadata = {
  metadataBase: resolveMetadataBase(),
  title: { default: "The VC Brain: venture diligence with sources", template: "%s · The VC Brain" },
  description:
    "Read pitch decks, check claims against their sources, and record partner decisions in one private workspace.",
  referrer: "no-referrer",
  icons: { icon: "/favicon.svg", shortcut: "/favicon.svg" },
  openGraph: {
    title: "The VC Brain",
    description: "Venture diligence where every claim keeps its source.",
    images: [{ url: "/og-priority-1.png", width: 1680, height: 920, alt: "The VC Brain evidence ledger" }],
  },
  twitter: {
    card: "summary_large_image",
    title: "The VC Brain",
    description: "Venture diligence where every claim keeps its source.",
    images: ["/og-priority-1.png"],
  },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-theme="light" className={`${sans.variable} ${source.variable}`}>
      <body>
        {children}
        <Analytics />
        <SpeedInsights />
      </body>
    </html>
  );
}
