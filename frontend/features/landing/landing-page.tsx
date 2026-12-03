"use client";

import { useState } from "react";
import { ArrowRight, Check, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { AuthModal } from "../auth/auth-modal";
import type { AuthMode } from "../auth/sign-in-panel";
import { BrandMark } from "../workspace/brand-mark";
import {
  BentoSection,
  ComparisonSection,
  FaqSection,
  PersonaSection,
  PricingSection,
  SecurityArchitectureSection,
} from "./landing-sections";
import { ProductTour } from "./product-tour";
import styles from "./landing-page.module.css";

export function LandingPage({
  googleHref,
  microsoftHref,
  microsoftEnabled,
  authError,
}: {
  googleHref: string;
  microsoftHref: string;
  microsoftEnabled: boolean;
  authError?: string;
}) {
  const [authModalOpen, setAuthModalOpen] = useState(Boolean(authError));
  const [authMode, setAuthMode] = useState<AuthMode>(authError ? "signin" : "magic");
  const [selectedPlan, setSelectedPlan] = useState<string | null>(null);

  const openAuth = (mode: AuthMode, plan: string | null = null) => {
    setAuthMode(mode);
    setSelectedPlan(plan);
    setAuthModalOpen(true);
  };

  return (
    <div className={`landing-shell ${styles.page}`}>
      {/* Sticky Crisp White Product Header */}
      <header className={styles.topbar}>
        <div className={styles.topbarInner}>
          <a className={styles.brand} href="#top">
            <span className={styles.brandBadge}>
              <BrandMark size={28} />
            </span>
            <span>The VC Brain</span>
          </a>

          <nav className={styles.nav} aria-label="Primary navigation">
            <a href="#product-tour">Interactive Tour</a>
            <a href="#product">Capabilities</a>
            <a href="#use-cases">Use Cases</a>
            <a href="#security">Security</a>
            <a href="#plans">Pricing</a>
            <a href="#faq">FAQ</a>
          </nav>

          <div className={styles.navActions}>
            <button
              type="button"
              className={styles.navSignIn}
              onClick={() => openAuth("signin")}
            >
              Sign in
            </button>
            <button
              type="button"
              className={`primary-button ${styles.navCta}`}
              onClick={() => openAuth("signup")}
            >
              Start a workspace
            </button>
          </div>
        </div>
      </header>

      <main id="top">
        {/* Light-First Crisp Fintech Hero + Full-Application Interactive Tour */}
        <section className={styles.heroBand}>
          <div className={styles.container}>
            <div className={styles.heroHeader}>
              <div className={styles.heroKicker}>
                <ShieldCheck size={14} strokeWidth={2} />
                <span>Evidence-grounded venture diligence · Built for confidential deal flow</span>
              </div>

              <h1 className={styles.heroHeadline}>
                Venture diligence where every claim keeps its source
              </h1>

              <p className={styles.heroSubhead}>
                Turn raw sourcing signals and 50-page pitch decks into verified claim ledgers, cited Investor Chat, conflict-safe IC memos, and an append-only committee archive — in one private fund workspace.
              </p>

              <div className={styles.heroActions}>
                <button
                  type="button"
                  className={`primary-button ${styles.heroPrimary}`}
                  onClick={() => openAuth("signup")}
                >
                  <span>Start a workspace</span>
                  <ArrowRight size={16} strokeWidth={2} />
                </button>
                <a className={`secondary-button ${styles.heroSecondary}`} href="#product-tour">
                  Explore interactive tour
                </a>
              </div>

              <ul className={styles.proofStrip} aria-label="Platform guarantees">
                <li>
                  <Check size={14} strokeWidth={2.4} />
                  <span>Free tier · No card required</span>
                </li>
                <li>
                  <Check size={14} strokeWidth={2.4} />
                  <span>50-page isolated PDF OCR</span>
                </li>
                <li>
                  <Check size={14} strokeWidth={2.4} />
                  <span>Zero forced AI buy/pass verdicts</span>
                </li>
                <li>
                  <Check size={14} strokeWidth={2.4} />
                  <span>Hard daily &amp; monthly AI USD caps</span>
                </li>
              </ul>
            </div>

            {/* Full-Application Interactive Desktop Product Tour */}
            <ProductTour />
          </div>
        </section>

        {/* Before vs. After Deal Stack Contrast */}
        <ComparisonSection />

        {/* 6-Tile Capability Bento (Light + Dark Obsidian Highlights) */}
        <BentoSection />

        {/* Interactive Role / Persona Switcher */}
        <PersonaSection onStart={(plan) => openAuth("signup", plan ?? null)} />

        {/* Full-Bleed Dark Obsidian Security & FinOps Architecture */}
        <SecurityArchitectureSection />

        {/* Interactive 4-Tier SaaS Pricing + Comparison Matrix */}
        <PricingSection
          onSelectTier={(tierName) =>
            openAuth("signup", tierName === "Free" ? null : tierName)
          }
        />

        {/* Investor-Grade FAQ Accordion */}
        <FaqSection />

        {/* High-Contrast Closing CTA Band */}
        <section className={styles.closingBand} aria-labelledby="closing-cta-title">
          <div className={styles.container}>
            <div className={styles.closingCard}>
              <div className={styles.closingCopy}>
                <span className={styles.eyebrowDark}>Ready for Monday IC</span>
                <h2 id="closing-cta-title">
                  Turn every pitch deck into an auditable investment record
                </h2>
                <p>
                  Provision a tenant-isolated workspace in under a minute. Start free with zero invented sample companies, invite partners with email-matched links, and export full IC packets whenever you need them.
                </p>
              </div>
              <div className={styles.closingActions}>
                <button
                  type="button"
                  className={`primary-button ${styles.closingPrimary}`}
                  onClick={() => openAuth("signup")}
                >
                  <span>Start a workspace</span>
                  <ArrowRight size={16} strokeWidth={2} />
                </button>
                <Link href="/login" className={styles.closingSecondary}>
                  Sign in to existing fund
                </Link>
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* Full Multi-Column Product Footer */}
      <footer className={styles.footer}>
        <div className={styles.container}>
          <div className={styles.footerGrid}>
            <div className={styles.footerBrandCol}>
              <a className={styles.footerBrand} href="#top">
                <span className={styles.footerBrandBadge}>
                  <BrandMark size={26} />
                </span>
                <span>The VC Brain</span>
              </a>
              <p>
                Evidence-grounded venture sourcing, pitch-deck diligence, Investor Chat, and IC governance for solo angels, funds, and corporate venture desks.
              </p>
              <span className={styles.footerStatus}>
                <span className={styles.footerStatusDot} />
                Private Fund Isolation · Public Preview
              </span>
            </div>

            <div className={styles.footerCol}>
              <h4>Product</h4>
              <a href="#product-tour">Interactive Tour</a>
              <a href="#product">NL &amp; Semantic Search</a>
              <a href="#product">Deck OCR &amp; Claim Ledger</a>
              <a href="#product">Grounded Investor Chat</a>
              <a href="#product">Watchlists &amp; Slack Alerts</a>
            </div>

            <div className={styles.footerCol}>
              <h4>Solutions</h4>
              <a href="#use-cases">Solo Angels &amp; Scouts</a>
              <a href="#use-cases">Multi-Partner VC Funds</a>
              <a href="#use-cases">Corporate VC &amp; Institutional</a>
              <a href="#workflow">Before vs. After IC Stack</a>
            </div>

            <div className={styles.footerCol}>
              <h4>Resources &amp; Legal</h4>
              <a href="#security">Security &amp; Confidentiality</a>
              <a href="#plans">Pricing &amp; Tier Limits</a>
              <a href="#faq">FAQ</a>
              <Link href="/login">Sign in</Link>
              <Link href="/legal/terms">Terms of Service</Link>
              <Link href="/legal/privacy">Privacy &amp; GDPR</Link>
              <Link href="/legal/subprocessors">Subprocessors</Link>
            </div>
          </div>

          <div className={styles.footerBottom}>
            <span>© {new Date().getFullYear()} The VC Brain. Built for verifiable venture diligence.</span>
            <div className={styles.footerLegalInline}>
              <Link href="/legal/terms">Terms</Link>
              <Link href="/legal/privacy">Privacy</Link>
              <Link href="/legal/subprocessors">Subprocessors</Link>
            </div>
          </div>
        </div>
      </footer>

      {/* Accessible Sign-In / Create Account Modal */}
      <AuthModal
        open={authModalOpen}
        onClose={() => setAuthModalOpen(false)}
        googleHref={googleHref}
        microsoftHref={microsoftHref}
        microsoftEnabled={microsoftEnabled}
        initialMode={authMode}
        selectedPlan={selectedPlan}
        authError={authError}
      />
    </div>
  );
}
