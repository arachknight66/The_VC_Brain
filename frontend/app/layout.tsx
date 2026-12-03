import type { Metadata } from "next";
import { Geist, Geist_Mono, Newsreader } from "next/font/google";
import { Analytics } from "@vercel/analytics/react";
import { SpeedInsights } from "@vercel/speed-insights/next";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });
const newsreader = Newsreader({
  variable: "--font-newsreader",
  subsets: ["latin"],
  weight: ["400", "500"],
  display: "swap",
});

export const metadata: Metadata = {
  title: "The VC Brain — Venture Diligence & Investment Ledger",
  description:
    "Evidence-grounded sourcing, pitch-deck diligence, investment memos, IC decisions, and portfolio monitoring in one private workspace.",
  referrer: "no-referrer",
  icons: { icon: "/favicon.svg", shortcut: "/favicon.svg" },
  openGraph: {
    title: "The VC Brain",
    description: "Move from sourcing signal to investment decision with primary evidence, provenance, and partner workflows.",
    images: [{ url: "/og-priority-1.png", width: 1680, height: 920, alt: "The VC Brain evidence ledger" }],
  },
  twitter: {
    card: "summary_large_image",
    title: "The VC Brain",
    description: "Move from sourcing signal to investment decision with primary evidence, provenance, and partner workflows.",
    images: ["/og-priority-1.png"],
  },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`${geistSans.variable} ${geistMono.variable} ${newsreader.variable}`}>
        {children}
        <Analytics />
        <SpeedInsights />
      </body>
    </html>
  );
}
