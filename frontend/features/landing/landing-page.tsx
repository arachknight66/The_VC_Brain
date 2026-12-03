"use client";

import { useState } from "react";
import { Check, FileText, Scale, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { SignInPanel } from "../auth/sign-in-panel";
import { BrandMark } from "../workspace/brand-mark";
import styles from "./landing-page.module.css";

type PreviewTab = "ledger" | "lab" | "memo";
type WorkflowStage = "intake" | "chat" | "ic";

const PREVIEW_COMPANIES = [
  { name: "Helios Grid Systems", context: "Series A, Munich", conviction: 84, evidence: 91 },
  { name: "Vektor Foundry", context: "Seed, Zurich", conviction: 90, evidence: 68 },
  { name: "Kestrel Bio", context: "Series A, Boston", conviction: 72, evidence: 86 },
];

const PLAN_ROWS = [
  {
    name: "Free",
    price: "$0",
    cadence: "per month",
    seats: "1 seat",
    evaluations: "10 / mo",
    storage: "25 MB",
    aiCap: "$2 / mo",
    capabilities: "Deck OCR, claim ledger, lexical search",
  },
  {
    name: "Pro",
    price: "$29",
    cadence: "per month",
    seats: "1 seat",
    evaluations: "100 / mo",
    storage: "250 MB",
    aiCap: "$25 / mo",
    capabilities: "Grounded Investor Chat, NL filter search",
  },
  {
    name: "Team",
    price: "$99",
    cadence: "per month",
    seats: "Up to 10 seats",
    evaluations: "500 / mo",
    storage: "1 GB",
    aiCap: "$150 / mo",
    capabilities: "Shared memos, Decision Lab, Slack alerts",
  },
  {
    name: "Enterprise",
    price: "Custom",
    cadence: "annual",
    seats: "Unlimited",
    evaluations: "Custom",
    storage: "10 GB+",
    aiCap: "Custom",
    capabilities: "SAML / OIDC SSO, dedicated worker isolation",
  },
];

function HeroBlueprint() {
  return (
    <svg
      className={styles.blueprintSvg}
      viewBox="0 0 640 460"
      fill="none"
      aria-hidden="true"
    >
      {/* Subtle architectural coordinate grid */}
      <g stroke="currentColor" strokeOpacity="0.09" strokeWidth="0.75">
        <line x1="60" y1="0" x2="60" y2="460" />
        <line x1="180" y1="0" x2="180" y2="460" />
        <line x1="300" y1="0" x2="300" y2="460" />
        <line x1="420" y1="0" x2="420" y2="460" />
        <line x1="540" y1="0" x2="540" y2="460" />
        <line x1="0" y1="80" x2="640" y2="80" />
        <line x1="0" y1="200" x2="640" y2="200" />
        <line x1="0" y1="320" x2="640" y2="320" />
      </g>

      {/* Outer geometric drafting arcs */}
      <circle cx="380" cy="210" r="176" stroke="currentColor" strokeOpacity="0.16" strokeWidth="0.9" strokeDasharray="3 5" />
      <circle cx="380" cy="210" r="126" stroke="currentColor" strokeOpacity="0.28" strokeWidth="1" />
      <circle cx="380" cy="210" r="64" stroke="currentColor" strokeOpacity="0.45" strokeWidth="1.2" />

      {/* Layered folio dossier planes */}
      <g stroke="currentColor" strokeWidth="1.15">
        <rect x="270" y="250" width="220" height="128" rx="4" fill="#F4F6F9" strokeOpacity="0.3" />
        <rect x="254" y="266" width="220" height="128" rx="4" fill="#F4F6F9" strokeOpacity="0.55" />
        <line x1="278" y1="296" x2="446" y2="296" strokeOpacity="0.35" />
        <line x1="278" y1="316" x2="418" y2="316" strokeOpacity="0.25" />
        <line x1="278" y1="336" x2="438" y2="336" strokeOpacity="0.25" />
        <line x1="278" y1="356" x2="366" y2="356" strokeOpacity="0.2" />
        {/* Brass verification margin line */}
        <line x1="268" y1="290" x2="268" y2="322" stroke="#B47A12" strokeWidth="2.4" />
      </g>

      {/* Precision balance beam & fulcrum */}
      <g stroke="currentColor" strokeWidth="1.35">
        <line x1="380" y1="74" x2="380" y2="246" strokeOpacity="0.85" />
        <polygon points="368,246 392,246 380,228" fill="#F4F6F9" strokeOpacity="0.85" />
        <line x1="234" y1="146" x2="526" y2="114" strokeOpacity="0.9" />
        <circle cx="380" cy="130" r="6" fill="#F4F6F9" />
        <circle cx="380" cy="130" r="2.2" fill="currentColor" />

        {/* Left scale pan (Conviction) */}
        <line x1="234" y1="146" x2="210" y2="206" strokeOpacity="0.55" strokeWidth="1" />
        <line x1="234" y1="146" x2="258" y2="206" strokeOpacity="0.55" strokeWidth="1" />
        <path d="M202 206 C214 220 254 220 266 206 Z" fill="#F4F6F9" strokeOpacity="0.85" />

        {/* Right scale pan (Evidence) */}
        <line x1="526" y1="114" x2="502" y2="174" strokeOpacity="0.55" strokeWidth="1" />
        <line x1="526" y1="114" x2="550" y2="174" strokeOpacity="0.55" strokeWidth="1" />
        <path d="M494 174 C506 188 546 188 558 174 Z" fill="#1546D6" fillOpacity="0.1" strokeOpacity="0.95" />
      </g>

      {/* Calibration crosshairs */}
      <g stroke="currentColor" strokeOpacity="0.45" strokeWidth="1">
        <line x1="176" y1="80" x2="184" y2="80" />
        <line x1="180" y1="76" x2="180" y2="84" />
        <line x1="536" y1="320" x2="544" y2="320" />
        <line x1="540" y1="316" x2="540" y2="324" />
        <circle cx="526" cy="114" r="3" fill="#1546D6" />
        <circle cx="234" cy="146" r="3" fill="#B47A12" />
      </g>
    </svg>
  );
}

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
  const [workflowStage, setWorkflowStage] = useState<WorkflowStage>("intake");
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
            <a href="#workflow">Workflow</a>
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
        {/* Asymmetric Hero with Cobalt Blueprint SVG & Rising Dark-Ink App Window */}
        <section className={styles.heroBand} aria-labelledby="landing-title">
          <div className={styles.heroContainer}>
            <div className={styles.heroGrid}>
              <div className={styles.heroCopy}>
                <h1 id="landing-title" className={styles.headline}>
                  Venture diligence where every claim keeps its source
                </h1>
                <p className={styles.subhead}>
                  Upload a pitch deck, verify claims against primary records, weigh partner conviction against evidence, and record every committee vote in one private ledger.
                </p>
                {authError && (
                  <p className={styles.authError} role="alert">
                    {authError}
                  </p>
                )}
                <div className={styles.heroActions}>
                  <a className={`primary-button ${styles.heroPrimary}`} href="#get-started">
                    Start a workspace
                  </a>
                  <a className={styles.heroLink} href="#workflow">
                    Inspect workflow
                  </a>
                </div>
              </div>

              <div className={styles.heroArt}>
                <HeroBlueprint />
              </div>
            </div>

            {/* Rising Dark-Ink Live Interactive Workbench */}
            <div className={styles.workbenchFrame} aria-label="Interactive workspace preview">
              <div className={styles.workbenchBar}>
                <div className={styles.workbenchTitle}>
                  <strong>Helios Grid Systems</strong>
                  <span>Series A, Munich</span>
                  <span className={styles.monoCode}>Run 02</span>
                </div>

                <div className={styles.workbenchTabs} role="tablist" aria-label="Dossier views">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={tab === "ledger"}
                    className={styles.workbenchTab}
                    onClick={() => setTab("ledger")}
                  >
                    <FileText size={16} strokeWidth={1.5} />
                    <span>Claim ledger</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={tab === "lab"}
                    className={styles.workbenchTab}
                    onClick={() => setTab("lab")}
                  >
                    <Scale size={16} strokeWidth={1.5} />
                    <span>Decision Lab</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={tab === "memo"}
                    className={styles.workbenchTab}
                    onClick={() => setTab("memo")}
                  >
                    <ShieldCheck size={16} strokeWidth={1.5} />
                    <span>IC memo</span>
                  </button>
                </div>

                <span className={styles.workbenchDisclosure}>Illustrative dossier · not live research</span>
              </div>

              {tab === "ledger" && (
                <div className={styles.workbenchLedger}>
                  <div className={styles.workbenchClaims}>
                    <article className={styles.claimBlock}>
                      <div className={styles.claimHeader}>
                        <span className={styles.citationPill}>p. 07</span>
                        <span className={styles.supportedTag}>Supported</span>
                        <span className={styles.monoCode}>88% confidence</span>
                      </div>
                      <p className={styles.claimSentence}>
                        42 regional grid operators contracted across Germany and Austria on 18-month minimum terms.
                      </p>
                      <blockquote className={styles.sourceExcerpt}>
                        “Helios telemetry nodes deployed across 42 municipal substations in Bavaria, Baden-Württemberg, and Tyrol.”
                        <footer>GridTech Procurement Registry, Oct 2026</footer>
                      </blockquote>
                    </article>

                    <article className={styles.claimBlock}>
                      <div className={styles.claimHeader}>
                        <span className={styles.citationPill}>p. 11</span>
                        <span className={styles.reviewTag}>Needs review</span>
                        <span className={styles.monoCode}>54% confidence</span>
                      </div>
                      <p className={styles.claimSentence}>
                        Field hardware payback reaches 14 months including substation installation and calibration.
                      </p>
                      <div className={styles.followUpStrip}>
                        <span className={styles.reviewTag}>Open task</span>
                        <strong>Request Q3 bill-of-materials breakdown from CFO</strong>
                        <span className={styles.monoCode}>Assigned to Maya K.</span>
                      </div>
                    </article>
                  </div>

                  <aside className={styles.workbenchSummary}>
                    <div className={styles.summaryRow}>
                      <span>Team conviction</span>
                      <strong className={styles.summaryFigure}>4.2 / 5</strong>
                      <small>3 partner ratings logged</small>
                    </div>
                    <div className={styles.summaryRow}>
                      <span>Verified claims</span>
                      <strong className={styles.summaryFigure}>9 / 12</strong>
                      <small>3 flagged for founder call</small>
                    </div>
                    <div className={styles.summaryRow}>
                      <span>Committee status</span>
                      <strong className={styles.summaryDecision}>Continue diligence</strong>
                      <small>Append-only IC log, v3</small>
                    </div>
                  </aside>
                </div>
              )}

              {tab === "lab" && (
                <div className={styles.workbenchLab}>
                  <div className={styles.labDial}>
                    <label className={styles.sliderHead} htmlFor="landing-conviction-slider">
                      <span>Conviction weight</span>
                      <span className={styles.monoCode}>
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
                    <p>
                      Adjust how heavily partner conviction counts against primary-source coverage. Saved scenarios stay separate from recorded IC votes.
                    </p>
                  </div>

                  <div className={styles.labList}>
                    {ranked.map((item, idx) => (
                      <div key={item.name} className={styles.labRow}>
                        <span className={styles.monoRank}>0{idx + 1}</span>
                        <div className={styles.labName}>
                          <strong>{item.name}</strong>
                          <span>{item.context}</span>
                        </div>
                        <div className={styles.labMetric}>
                          <span>Conviction</span>
                          <strong>{item.conviction}</strong>
                        </div>
                        <div className={styles.labMetric}>
                          <span>Evidence</span>
                          <strong>{item.evidence}</strong>
                        </div>
                        <div className={styles.labComposite}>
                          <span>Weighted</span>
                          <strong>{item.composite}</strong>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {tab === "memo" && (
                <div className={styles.workbenchMemo}>
                  <div className={styles.memoHeader}>
                    <div>
                      <strong>Investment Committee Memo · v3</strong>
                      <span>Edited by Hannah Chen, 2 hours ago — optimistic concurrency protected</span>
                    </div>
                    <span className={styles.citationPill}>PDF / Markdown export</span>
                  </div>
                  <div className={styles.memoColumns}>
                    <div>
                      <h4>Why now</h4>
                      <p>
                        Distribution grid operators across DACH face mandatory telemetry upgrades ahead of 2027 balancing rules. Helios ships retrofit sensors that install without substation downtime (deck p. 04, corroborated by municipal tender logs).
                      </p>
                    </div>
                    <div>
                      <h4>Open risks before term sheet</h4>
                      <p>
                        Field installation gross margins remain unverified against third-party installer quotes. Two utility engineering references are queued before the final partner vote.
                      </p>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </section>

        {/* Interactive 60/40 Workflow Showcase on Pure Gallery White */}
        <section id="workflow" className={styles.whiteBand} aria-labelledby="workflow-title">
          <div className={styles.bandInner}>
            <div className={styles.sectionHeader}>
              <h2 id="workflow-title">Built for the cadence of an investment committee</h2>
              <p>Select a stage to inspect how raw founder material becomes an accountable partner record.</p>
            </div>

            <div className={styles.workflowSplit}>
              <div className={styles.workflowNav} role="tablist" aria-label="Diligence workflow stages">
                <button
                  type="button"
                  role="tab"
                  aria-selected={workflowStage === "intake"}
                  className={styles.workflowTab}
                  onClick={() => setWorkflowStage("intake")}
                >
                  <strong>Deck intake and page OCR</strong>
                  <span>Upload PDFs up to 50 pages or promote reviewed sourcing signals into a private dossier.</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={workflowStage === "chat"}
                  className={styles.workflowTab}
                  onClick={() => setWorkflowStage("chat")}
                >
                  <strong>Claim ledger and Investor Chat</strong>
                  <span>Ask questions over stored evidence with explicit reasoning trails and zero forced buy/pass verdicts.</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={workflowStage === "ic"}
                  className={styles.workflowTab}
                  onClick={() => setWorkflowStage("ic")}
                >
                  <strong>Decision Lab and IC archive</strong>
                  <span>Weigh conviction against evidence, resolve memo conflicts safely, and export complete partner packets.</span>
                </button>
              </div>

              <div className={styles.workflowSpecimen}>
                {workflowStage === "intake" && (
                  <div className={styles.specimenBody}>
                    <div className={styles.specimenHead}>
                      <strong>Private deck artifact</strong>
                      <span className={styles.monoCode}>helios-series-a.pdf, 24 pages</span>
                    </div>
                    <div className={styles.specimenSplit}>
                      <div className={styles.specimenPane}>
                        <span className={styles.specimenLabel}>Extracted slide text, p. 07</span>
                        <p>
                          “Deployed across 42 municipal substations in Bavaria and Austria with 18-month contracted telemetry terms and zero unplanned grid downtime.”
                        </p>
                      </div>
                      <div className={styles.specimenPane}>
                        <span className={styles.specimenLabel}>Linked claim record</span>
                        <p>
                          Stored with SHA-256 checksum, private short-lived download URL, and direct jump-to-page anchor from every claim row.
                        </p>
                      </div>
                    </div>
                  </div>
                )}

                {workflowStage === "chat" && (
                  <div className={styles.specimenBody}>
                    <div className={styles.specimenHead}>
                      <strong>Grounded Investor Chat</strong>
                      <span className={styles.monoCode}>Cites persisted evidence only</span>
                    </div>
                    <div className={styles.chatSpecimen}>
                      <div className={styles.chatQuestion}>
                        What remains unverified about Helios unit economics?
                      </div>
                      <div className={styles.chatAnswer}>
                        <p>
                          Deck p. 11 states a 14-month hardware payback, but no third-party installer invoice or audited bill of materials is stored in this workspace yet. One diligence task is open with Maya K.
                        </p>
                        <div className={styles.citationRow}>
                          <span className={styles.citationPill}>Evidence 4f9a21c0</span>
                          <span className={styles.citationPill}>Deck p. 11</span>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {workflowStage === "ic" && (
                  <div className={styles.specimenBody}>
                    <div className={styles.specimenHead}>
                      <strong>Append-only committee log</strong>
                      <span className={styles.monoCode}>Human decisions stay separate</span>
                    </div>
                    <div className={styles.icSpecimen}>
                      <div>
                        <strong>Continue diligence</strong>
                        <span>Recorded by Hannah Chen, linked to Evaluation Run 02</span>
                      </div>
                      <p>
                        Strong municipal procurement confirmation on p. 07. Proceed to two utility engineering reference calls and verify field installer margin before term sheet.
                      </p>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* 30/70 Editorial Security Ledger on Cold Alabaster — ZERO cards */}
        <section id="security" className={styles.alabasterBand} aria-labelledby="security-title">
          <div className={styles.bandInner}>
            <div className={styles.securitySplit}>
              <div className={styles.sectionHeader}>
                <h2 id="security-title">Institutional boundaries by default</h2>
                <p>
                  Every fund runs inside a tenant-isolated PostgreSQL boundary with strict role permissions and explicit consent before external model calls.
                </p>
              </div>

              <dl className={styles.securityLedger}>
                <div className={styles.securityRow}>
                  <dt>Row-Level Security</dt>
                  <dd>Every company, pitch artifact, note, chat message, and IC vote is enforced by organization ID at the database layer.</dd>
                </div>
                <div className={styles.securityRow}>
                  <dt>Explicit AI disclosure</dt>
                  <dd>Decks, semantic queries, and Investor Chat prompts require per-request opt-in before reaching external providers.</dd>
                </div>
                <div className={styles.securityRow}>
                  <dt>Private deck storage</dt>
                  <dd>Uploaded PDFs remain in private buckets and open only through short-lived, signed URLs.</dd>
                </div>
                <div className={styles.securityRow}>
                  <dt>Hard provider budgets</dt>
                  <dd>Daily and monthly AI spend caps start disabled at zero until a workspace administrator enables limits.</dd>
                </div>
              </dl>
            </div>
          </div>
        </section>

        {/* Architectural Plan Matrix on Pure Gallery White */}
        <section id="plans" className={styles.whiteBand} aria-labelledby="plans-title">
          <div className={styles.bandInner}>
            <div className={styles.sectionHeader}>
              <h2 id="plans-title">Transparent workspace tiers</h2>
              <p>
                Begin on the Free tier with no card on file. Paid billing stays paused during preview; workspace administrators can submit upgrade requests directly in the app.
              </p>
            </div>

            <div className={styles.planTableWrap}>
              <table className={styles.planTable}>
                <thead>
                  <tr>
                    <th>Tier</th>
                    <th>Preview price</th>
                    <th>Seats</th>
                    <th>Evaluations</th>
                    <th>Deck vault</th>
                    <th>Monthly AI cap</th>
                    <th>Included workflows</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {PLAN_ROWS.map((plan) => (
                    <tr key={plan.name}>
                      <td>
                        <strong>{plan.name}</strong>
                      </td>
                      <td>
                        <span className={styles.planPriceCell}>{plan.price}</span>{" "}
                        <small>{plan.cadence}</small>
                      </td>
                      <td>{plan.seats}</td>
                      <td className={styles.monoCell}>{plan.evaluations}</td>
                      <td className={styles.monoCell}>{plan.storage}</td>
                      <td className={styles.monoCell}>{plan.aiCap}</td>
                      <td>{plan.capabilities}</td>
                      <td className={styles.planActionCell}>
                        <a className="secondary-button" href="#get-started">
                          {plan.name === "Free" ? "Start free" : `Request ${plan.name}`}
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        {/* Deep Prussian Ink Closing Band with Pure White Sign-In Card */}
        <section id="get-started" className={styles.inkBand} aria-labelledby="auth-section-title">
          <div className={styles.bandInner}>
            <div className={styles.authSplit}>
              <div className={styles.authCopy}>
                <h2 id="auth-section-title">Open your fund workspace</h2>
                <p>
                  Sign in with Google{microsoftEnabled ? ", Microsoft," : ""} or work email. First-time accounts walk through a three-step workspace setup where you name your fund, record your thesis, and optionally invite partners.
                </p>
                <ul className={styles.authChecklist}>
                  <li>
                    <Check size={16} strokeWidth={1.75} />
                    <span>Tenant-isolated PostgreSQL workspace provisioned immediately</span>
                  </li>
                  <li>
                    <Check size={16} strokeWidth={1.75} />
                    <span>Zero sample or invented companies injected into live funds</span>
                  </li>
                  <li>
                    <Check size={16} strokeWidth={1.75} />
                    <span>Email-matched invitation links for partners and analysts</span>
                  </li>
                </ul>
              </div>

              <div className={styles.authCardSlot}>
                <SignInPanel
                  googleHref={googleHref}
                  microsoftHref={microsoftHref}
                  microsoftEnabled={microsoftEnabled}
                />
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className={styles.footer}>
        <div className={styles.footerInner}>
          <div className={styles.footerBrand}>
            <span className={styles.footerMark}>
              <BrandMark size={20} />
            </span>
            <span>The VC Brain — Evidence-grounded venture diligence</span>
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
