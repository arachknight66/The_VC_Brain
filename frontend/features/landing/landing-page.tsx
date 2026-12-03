"use client";

import { useState } from "react";
import { ArrowRight, Check, FileText, Lock, Scale, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { SignInPanel } from "../auth/sign-in-panel";
import { BrandMark } from "../workspace/brand-mark";
import styles from "./landing-page.module.css";

type PreviewTab = "ledger" | "lab" | "memo";

const PREVIEW_COMPANIES = [
  { name: "Helios Grid Systems", stage: "Series A · Munich", conviction: 84, evidence: 91, verdict: "Continue diligence" },
  { name: "Vektor Foundry", stage: "Seed · Zurich", conviction: 90, evidence: 68, verdict: "Verify unit economics" },
  { name: "Kestrel Bio", stage: "Series A · Boston", conviction: 72, evidence: 86, verdict: "Partner review" },
];

const PLANS = [
  {
    name: "Free",
    price: "$0",
    cadence: "per month",
    audience: "Solo angels and scouts getting started",
    limits: ["1 seat", "10 evaluations / month", "25 MB deck storage", "$2 monthly AI cap"],
  },
  {
    name: "Pro",
    price: "$29",
    cadence: "per month",
    audience: "Active solo GPs running weekly diligence",
    limits: ["1 seat", "100 evaluations / month", "250 MB deck storage", "Grounded Investor Chat"],
  },
  {
    name: "Team",
    price: "$99",
    cadence: "per month",
    audience: "Boutique funds collaborating on IC memos",
    limits: ["Up to 10 seats", "500 evaluations / month", "1 GB deck storage", "Slack watchlist alerts"],
  },
  {
    name: "Enterprise",
    price: "Custom",
    cadence: "annual",
    audience: "Institutional funds with compliance controls",
    limits: ["Unlimited seats", "Custom AI & storage caps", "SAML / OIDC SSO", "Dedicated worker isolation"],
  },
];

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
  const [tab, setTab] = useState<PreviewTab>("ledger");
  const [convictionWeight, setConvictionWeight] = useState(40);
  const evidenceWeight = 100 - convictionWeight;

  const ranked = [...PREVIEW_COMPANIES]
    .map((company) => ({
      ...company,
      composite: Math.round((company.conviction * convictionWeight + company.evidence * evidenceWeight) / 100),
    }))
    .sort((a, b) => b.composite - a.composite);

  return (
    <div className={`landing-shell ${styles.page}`}>
      <header className={styles.navWrap}>
        <nav className={styles.nav} aria-label="Landing navigation">
          <Link href="/" className={styles.brand} aria-label="The VC Brain">
            <span className={styles.brandMark}>
              <BrandMark size={24} />
            </span>
            <span className={styles.wordmark}>The VC Brain</span>
          </Link>

          <div className={styles.navLinks}>
            <a href="#workflow">How it works</a>
            <a href="#security">Security</a>
            <a href="#plans">Plans</a>
          </div>

          <div className={styles.navActions}>
            <a className={styles.navSignIn} href="#get-started">
              Sign in
            </a>
            <a className={`primary-button ${styles.navCta}`} href="#get-started">
              Start a workspace
            </a>
          </div>
        </nav>
      </header>

      <main>
        <section className={styles.hero} aria-labelledby="landing-title">
          <div className={styles.heroHeader}>
            <h1 id="landing-title" className={styles.headline}>
              Venture diligence where every claim keeps its source
            </h1>
            <p className={styles.subhead}>
              Upload a pitch deck, trace each claim back to primary records, weigh team conviction against evidence, and keep every investment committee decision in one private workspace.
            </p>
            {authError && (
              <p className={styles.authError} role="alert">
                {authError}
              </p>
            )}
            <div className={styles.heroActions}>
              <a className={`primary-button ${styles.heroPrimary}`} href="#get-started">
                <span>Start a workspace</span>
                <ArrowRight size={16} strokeWidth={1.5} />
              </a>
              <a className={`secondary-button ${styles.heroSecondary}`} href="#workflow">
                See how it works
              </a>
            </div>
          </div>

          <div className={styles.previewFrame} aria-label="Interactive workspace preview">
            <div className={styles.previewBar}>
              <div className={styles.previewIdentity}>
                <span className={styles.previewCompany}>Helios Grid Systems</span>
                <span className={styles.previewMeta}>Series A · Munich · Run 02</span>
              </div>
              <div className={styles.previewTabs} role="tablist" aria-label="Dossier views">
                <button
                  type="button"
                  role="tab"
                  aria-selected={tab === "ledger"}
                  className={styles.previewTab}
                  onClick={() => setTab("ledger")}
                >
                  <FileText size={16} strokeWidth={1.5} />
                  <span>Claim ledger</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={tab === "lab"}
                  className={styles.previewTab}
                  onClick={() => setTab("lab")}
                >
                  <Scale size={16} strokeWidth={1.5} />
                  <span>Decision Lab</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={tab === "memo"}
                  className={styles.previewTab}
                  onClick={() => setTab("memo")}
                >
                  <ShieldCheck size={16} strokeWidth={1.5} />
                  <span>IC memo</span>
                </button>
              </div>
              <span className={styles.previewNote}>Illustrative dossier · not live research</span>
            </div>

            {tab === "ledger" && (
              <div className={styles.ledgerGrid}>
                <div className={styles.ledgerMain}>
                  <article className={styles.claimRow}>
                    <div className={styles.claimMeta}>
                      <span className={styles.pageTag}>p. 07</span>
                      <span className={styles.statusSupported}>Supported</span>
                      <span className={styles.monoFigure}>88% confidence</span>
                    </div>
                    <p className={styles.claimText}>
                      42 regional grid operators contracted across Germany and Austria with 18-month minimum terms.
                    </p>
                    <blockquote className={styles.excerpt}>
                      “Helios telemetry nodes deployed across 42 municipal substations in Bavaria, Baden-Württemberg, and Tyrol.”
                      <footer>GridTech Procurement Registry · Oct 2026</footer>
                    </blockquote>
                  </article>

                  <article className={styles.claimRow}>
                    <div className={styles.claimMeta}>
                      <span className={styles.pageTag}>p. 11</span>
                      <span className={styles.statusReview}>Needs review</span>
                      <span className={styles.monoFigure}>54% confidence</span>
                    </div>
                    <p className={styles.claimText}>
                      Hardware payback reaches 14 months including field installation and calibration.
                    </p>
                    <div className={styles.taskInline}>
                      <span>Open task</span>
                      <strong>Request Q3 bill-of-materials breakdown from CFO</strong>
                      <span className={styles.monoFigure}>Assigned · Maya K.</span>
                    </div>
                  </article>
                </div>

                <aside className={styles.ledgerRail}>
                  <div className={styles.railBlock}>
                    <span className={styles.railLabel}>Team conviction</span>
                    <strong className={styles.railFigure}>4.2 / 5</strong>
                    <span className={styles.railMeta}>3 partner ratings logged</span>
                  </div>
                  <div className={styles.railBlock}>
                    <span className={styles.railLabel}>Verified claims</span>
                    <strong className={styles.railFigure}>9 / 12</strong>
                    <span className={styles.railMeta}>3 flagged for partner follow-up</span>
                  </div>
                  <div className={styles.railBlock}>
                    <span className={styles.railLabel}>Partner status</span>
                    <strong className={styles.railValue}>Continue diligence</strong>
                    <span className={styles.railMeta}>Append-only IC log · v3</span>
                  </div>
                </aside>
              </div>
            )}

            {tab === "lab" && (
              <div className={styles.labPreview}>
                <div className={styles.labControls}>
                  <label className={styles.sliderLabel} htmlFor="landing-conviction-slider">
                    <span>Conviction weight</span>
                    <span className={styles.monoFigure}>
                      {convictionWeight}% conviction / {evidenceWeight}% evidence
                    </span>
                  </label>
                  <input
                    id="landing-conviction-slider"
                    type="range"
                    min={0}
                    max={100}
                    step={5}
                    value={convictionWeight}
                    onChange={(event) => setConvictionWeight(Number(event.target.value))}
                    className={styles.slider}
                  />
                  <p className={styles.labCaption}>
                    Shift the weighting to see how active candidates rank when primary evidence outweighs partner enthusiasm.
                  </p>
                </div>

                <div className={styles.labTable}>
                  {ranked.map((item, idx) => (
                    <div key={item.name} className={styles.labRow}>
                      <span className={styles.rankIndex}>0{idx + 1}</span>
                      <div className={styles.labCompany}>
                        <strong>{item.name}</strong>
                        <span>{item.stage}</span>
                      </div>
                      <div className={styles.labStat}>
                        <span>Conviction</span>
                        <strong className={styles.monoFigure}>{item.conviction}</strong>
                      </div>
                      <div className={styles.labStat}>
                        <span>Evidence</span>
                        <strong className={styles.monoFigure}>{item.evidence}</strong>
                      </div>
                      <div className={styles.labScore}>
                        <span>Weighted</span>
                        <strong className={styles.monoFigure}>{item.composite}</strong>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {tab === "memo" && (
              <div className={styles.memoPreview}>
                <div className={styles.memoHead}>
                  <div>
                    <strong>Investment Committee Memo · v3</strong>
                    <span>Edited by Hannah Chen · 2 hours ago · Conflict-safe revisions</span>
                  </div>
                  <span className={styles.pageTag}>Export PDF / MD</span>
                </div>
                <div className={styles.memoBody}>
                  <h4>Why now</h4>
                  <p>
                    Distribution grid operators in DACH face mandatory telemetry upgrades ahead of 2027 balancing rules. Helios ships retrofit sensors that install without substation downtime (deck p. 04, confirmed in municipal tender records).
                  </p>
                  <h4>Open risks before term sheet</h4>
                  <p>
                    Gross margin assumptions on field deployment remain unverified against third-party installer quotes. Two customer references scheduled before final partner vote.
                  </p>
                </div>
              </div>
            )}
          </div>
        </section>

        <section id="workflow" className={styles.section} aria-labelledby="workflow-title">
          <div className={styles.sectionIntro}>
            <h2 id="workflow-title">Three stages from first signal to partner vote</h2>
            <p>
              Built around the actual cadence of a venture partnership: intake without noise, verification with citations, and decisions that remain human.
            </p>
          </div>

          <div className={styles.chapterList}>
            <article className={styles.chapter}>
              <span className={styles.chapterIndex}>01</span>
              <div className={styles.chapterCopy}>
                <h3>Private deck intake and sourcing review</h3>
                <p>
                  Upload PDF, Markdown, or text decks up to 50 pages with page-level OCR, or scan public sources into a human-reviewed sourcing queue before promoting a company into shared diligence.
                </p>
              </div>
              <div className={styles.chapterFact}>
                <span className={styles.monoFigure}>Page-level provenance</span>
                <span>Every extracted claim links back to its exact deck slide and original PDF view</span>
              </div>
            </article>

            <article className={styles.chapter}>
              <span className={styles.chapterIndex}>02</span>
              <div className={styles.chapterCopy}>
                <h3>Claim ledger and grounded Investor Chat</h3>
                <p>
                  Separate supported claims from contradicted or unverified assertions. Ask questions across stored excerpts in Investor Chat with explicit reasoning steps, cited evidence IDs, and no forced verdicts.
                </p>
              </div>
              <div className={styles.chapterFact}>
                <span className={styles.monoFigure}>Zero invented facts</span>
                <span>Missing evidence stays visible so partners know exactly what to verify on founder calls</span>
              </div>
            </article>

            <article className={styles.chapter}>
              <span className={styles.chapterIndex}>03</span>
              <div className={styles.chapterCopy}>
                <h3>Decision Lab, versioned memos, and watchlists</h3>
                <p>
                  Compare deals side by side with saved conviction-vs-evidence scenarios, edit memos with optimistic concurrency protection, record append-only IC votes, and monitor watchlisted companies on a daily cadence.
                </p>
              </div>
              <div className={styles.chapterFact}>
                <span className={styles.monoFigure}>Accountable IC history</span>
                <span>Export complete Markdown or PDF partner packets with full claim and note attribution</span>
              </div>
            </article>
          </div>
        </section>

        <section id="security" className={styles.section} aria-labelledby="security-title">
          <div className={styles.sectionIntro}>
            <h2 id="security-title">Institutional boundaries by default</h2>
            <p>
              Every fund runs inside a tenant-isolated PostgreSQL boundary with strict role controls and explicit consent before any external model call.
            </p>
          </div>

          <div className={styles.securityGrid}>
            <article className={styles.securityItem}>
              <Lock size={16} strokeWidth={1.5} />
              <h3>Row-Level Security</h3>
              <p>Every company, artifact, note, chat thread, and decision is isolated by organization ID at the database layer.</p>
            </article>
            <article className={styles.securityItem}>
              <ShieldCheck size={16} strokeWidth={1.5} />
              <h3>Explicit AI disclosure</h3>
              <p>Decks, semantic queries, and chat prompts require explicit opt-in before reaching external providers.</p>
            </article>
            <article className={styles.securityItem}>
              <FileText size={16} strokeWidth={1.5} />
              <h3>Private deck storage</h3>
              <p>Pitch decks stay in private object buckets and open only through short-lived signed links.</p>
            </article>
            <article className={styles.securityItem}>
              <Scale size={16} strokeWidth={1.5} />
              <h3>Hard provider budgets</h3>
              <p>Daily and monthly AI spend caps start disabled until an administrator sets limits for the fund.</p>
            </article>
          </div>
        </section>

        <section id="plans" className={styles.section} aria-labelledby="plans-title">
          <div className={styles.sectionIntro}>
            <h2 id="plans-title">Transparent workspace tiers</h2>
            <p>
              Start on the Free plan with no credit card required. Paid billing is paused during preview; workspace admins can request tier upgrades anytime inside the app.
            </p>
          </div>

          <div className={styles.planGrid}>
            {PLANS.map((plan) => (
              <article key={plan.name} className={styles.planCard}>
                <div className={styles.planHeader}>
                  <h3>{plan.name}</h3>
                  <div className={styles.planPrice}>
                    <strong className={styles.monoFigure}>{plan.price}</strong>
                    <span>{plan.cadence}</span>
                  </div>
                </div>
                <p className={styles.planAudience}>{plan.audience}</p>
                <ul className={styles.planLimits}>
                  {plan.limits.map((limit) => (
                    <li key={limit}>
                      <Check size={16} strokeWidth={1.5} />
                      <span>{limit}</span>
                    </li>
                  ))}
                </ul>
                <a className={`secondary-button ${styles.planButton}`} href="#get-started">
                  {plan.name === "Free" ? "Start free workspace" : `Preview ${plan.name}`}
                </a>
              </article>
            ))}
          </div>
        </section>

        <section id="get-started" className={styles.authSection} aria-labelledby="auth-section-title">
          <div className={styles.authIntro}>
            <h2 id="auth-section-title">Open your fund workspace</h2>
            <p>
              Sign in with Google{microsoftEnabled ? ", Microsoft," : ""} or email. New accounts walk through a short three-step workspace setup where you name your fund, record your thesis, and optionally invite teammates.
            </p>
            <ol className={styles.onboardingSteps}>
              <li>
                <span className={styles.monoFigure}>01</span>
                <span>Authenticate with your fund email or SSO provider</span>
              </li>
              <li>
                <span className={styles.monoFigure}>02</span>
                <span>Configure workspace type, target stages, and thesis</span>
              </li>
              <li>
                <span className={styles.monoFigure}>03</span>
                <span>Invite partners or upload your first pitch deck</span>
              </li>
            </ol>
          </div>

          <div className={styles.authCard}>
            <SignInPanel
              googleHref={googleHref}
              microsoftHref={microsoftHref}
              microsoftEnabled={microsoftEnabled}
            />
          </div>
        </section>
      </main>

      <footer className={styles.footer}>
        <div className={styles.footerInner}>
          <div className={styles.footerBrand}>
            <span className={styles.brandMark}>
              <BrandMark size={20} />
            </span>
            <span>The VC Brain · Evidence-grounded venture diligence</span>
          </div>
          <div className={styles.footerLinks}>
            <Link href="/legal/terms">Terms</Link>
            <Link href="/legal/privacy">Privacy &amp; GDPR</Link>
            <Link href="/legal/subprocessors">Subprocessors</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
