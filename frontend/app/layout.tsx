import type { Metadata } from "next";
import { IBM_Plex_Mono, IBM_Plex_Sans, Instrument_Serif, Plus_Jakarta_Sans } from "next/font/google";
import { Analytics } from "@vercel/analytics/react";
import { SpeedInsights } from "@vercel/speed-insights/next";
import "./globals.css";

const plusJakarta = Plus_Jakarta_Sans({
  variable: "--font-display",
  subsets: ["latin"],
  weight: ["500", "600", "700", "800"],
  display: "swap",
});

const plexSans = IBM_Plex_Sans({
  variable: "--font-plex-sans",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  display: "swap",
});

const plexMono = IBM_Plex_Mono({
  variable: "--font-plex-mono",
  subsets: ["latin"],
  weight: ["400", "500"],
  display: "swap",
});

const instrumentSerif = Instrument_Serif({
  variable: "--font-instrument-serif",
  subsets: ["latin"],
  weight: ["400"],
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
      <body className={`${plusJakarta.variable} ${plexSans.variable} ${plexMono.variable} ${instrumentSerif.variable}`}>
        {children}
        <Analytics />
        <SpeedInsights />
      </body>
    </html>
  );
}
