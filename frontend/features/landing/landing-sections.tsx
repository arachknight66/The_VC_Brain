"use client";

import { useState } from "react";
import {
  AlertCircle,
  Bell,
  Check,
  ChevronDown,
  Database,
  Download,
  FileSearch,
  GitBranch,
  Lock,
  Search,
  Server,
  Shield,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import {
  BEFORE_AFTER_ROWS,
  FAQ_ITEMS,
  NL_QUERY_EXAMPLES,
  PERSONA_SPECS,
  PRICING_MATRIX_ROWS,
  PRICING_TIERS,
  type PersonaId,
} from "./landing-data";
import styles from "./landing-page.module.css";

export function ComparisonSection() {
  return (
    <section id="workflow" className={styles.slateBand} aria-labelledby="compare-title">
      <div className={styles.container}>
        <div className={styles.sectionHeader}>
          <span className={styles.eyebrow}>Why funds switch</span>
          <h2 id="compare-title">Stop running IC out of spreadsheets, Notion, and ungrounded chat</h2>
          <p>
            Generic collaboration tools lose source provenance the moment someone copies a number out of a pitch deck. The VC Brain keeps every slide, claim, memo revision, and committee vote linked end-to-end.
          </p>
        </div>

        <div className={styles.compareGrid}>
          <div className={styles.compareCardOld}>
            <div className={styles.compareCardHead}>
              <span className={styles.compareBadgeOld}>Before</span>
              <h3>Fragmented Deal Stack</h3>
              <p>Drive PDFs + Notion docs + generic chat + Slack votes</p>
            </div>
            <ul className={styles.compareList}>
              {BEFORE_AFTER_ROWS.map((row) => (
                <li key={row.dimension}>
                  <span className={styles.iconCross} aria-hidden="true">
                    <X size={14} strokeWidth={2.2} />
                  </span>
                  <div>
                    <strong>{row.dimension}</strong>
                    <p>{row.before}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>

          <div className={styles.compareCardNew}>
            <div className={styles.compareCardHead}>
              <span className={styles.compareBadgeNew}>With The VC Brain</span>
              <h3>Auditable Venture Ledger</h3>
              <p>One private multi-tenant workspace from sourcing signal to IC vote</p>
            </div>
            <ul className={styles.compareList}>
              {BEFORE_AFTER_ROWS.map((row) => (
                <li key={row.dimension}>
                  <span className={styles.iconCheck} aria-hidden="true">
                    <Check size={14} strokeWidth={2.4} />
                  </span>
                  <div>
                    <strong>{row.dimension}</strong>
                    <p>{row.after}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}

export function BentoSection() {
  const [nlIndex, setNlIndex] = useState(0);
  const activeNl = NL_QUERY_EXAMPLES[nlIndex];

  return (
    <section id="product" className={styles.whiteBand} aria-labelledby="bento-title">
      <div className={styles.container}>
        <div className={styles.sectionHeader}>
          <span className={styles.eyebrow}>Platform capabilities</span>
          <h2 id="bento-title">Every diligence primitive, built to institutional standards</h2>
          <p>
            Six core systems working over one private, isolated fund ledger — no brittle glue scripts, no hallucinated verdicts.
          </p>
        </div>

        <div className={styles.bentoGrid}>
          {/* Tile 1: Wide Light — Interactive NL & Semantic Search */}
          <article className={`${styles.bentoCard} ${styles.bentoWide}`}>
            <div className={styles.bentoMeta}>
              <span className={styles.bentoIcon}>
                <Search size={17} strokeWidth={1.8} />
              </span>
              <span className={styles.bentoTag}>Smart + keyword search</span>
            </div>
            <h3>Natural-language &amp; semantic discovery</h3>
            <p>
              Query your entire pipeline in plain English. Compound queries turn into instant filters and combine with concept-level similarity search when enabled.
            </p>

            <div className={styles.bentoSpecimenLight}>
              <div className={styles.nlChipRow} role="group" aria-label="Sample natural-language queries">
                {NL_QUERY_EXAMPLES.map((item, idx) => (
                  <button
                    key={item.query}
                    type="button"
                    className={idx === nlIndex ? styles.nlChipActive : styles.nlChip}
                    onClick={() => setNlIndex(idx)}
                  >
                    “{item.query}”
                  </button>
                ))}
              </div>
              <div className={styles.nlOutput}>
                <div className={styles.nlFilters}>
                  {activeNl.filters.map((f) => (
                    <span key={f.key} className={styles.nlFilterPill}>
                      <em>{f.key}:</em> {f.value}
                    </span>
                  ))}
                </div>
                <span className={styles.nlMatchCount}>{activeNl.matches} dossiers matched</span>
              </div>
            </div>
          </article>

          {/* Tile 2: Dark Obsidian — 50-Page PDF OCR & Visual Analysis */}
          <article className={`${styles.bentoCardDark}`}>
            <div className={styles.bentoMeta}>
              <span className={styles.bentoIconDark}>
                <FileSearch size={17} strokeWidth={1.8} />
              </span>
              <span className={styles.bentoTagDark}>50 pages · 10 MB</span>
            </div>
            <h3>Deck intake, OCR &amp; visual slide analysis</h3>
            <p>
              Upload pitch decks up to 50 pages. Reads slide text, scanned graphics, and key financial charts with exact jump-to-page links and tamper-evident file verification.
            </p>
            <div className={styles.bentoSpecimenDark}>
              <div className={styles.darkSpecimenRow}>
                <span>Slide 07 · Bar Chart</span>
                <strong className={styles.emeraldText}>Verified · 42 sites</strong>
              </div>
              <div className={styles.darkSpecimenRow}>
                <span>Slide 11 · BOM Table</span>
                <strong className={styles.amberText}>Needs review</strong>
              </div>
              <div className={styles.darkSpecimenHash}>Verified original · Private deck vault</div>
            </div>
          </article>

          {/* Tile 3: Light — Multi-Agent Claim & Contradiction Verification */}
          <article className={styles.bentoCard}>
            <div className={styles.bentoMeta}>
              <span className={styles.bentoIcon}>
                <AlertCircle size={17} strokeWidth={1.8} />
              </span>
              <span className={styles.bentoTag}>Zero forced verdicts</span>
            </div>
            <h3>Claim &amp; contradiction checks</h3>
            <p>
              Every extracted number is checked against primary registries and source excerpts — flagging conflicts instead of issuing fake invest/pass scores.
            </p>
            <div className={styles.bentoSpecimenLight}>
              <div className={styles.verifyLine}>
                <span className={styles.dotGreen} />
                <span>42 utility contracts matched procurement log</span>
              </div>
              <div className={styles.verifyLine}>
                <span className={styles.dotAmber} />
                <span>14-mo payback lacks third-party invoice</span>
              </div>
            </div>
          </article>

          {/* Tile 4: Light — Conflict-Safe Versioned Memos & RBAC */}
          <article className={styles.bentoCard}>
            <div className={styles.bentoMeta}>
              <span className={styles.bentoIcon}>
                <GitBranch size={17} strokeWidth={1.8} />
              </span>
              <span className={styles.bentoTag}>Conflict-safe editing</span>
            </div>
            <h3>Conflict-safe memos &amp; team permissions</h3>
            <p>
              Co-author IC memos with side-by-side version comparison if a teammate edits concurrently, protected by Admin, Member, and Viewer permissions.
            </p>
            <div className={styles.bentoSpecimenLight}>
              <div className={styles.roleStrip}>
                <span className={styles.rolePillAdmin}>Admin</span>
                <span className={styles.rolePillMember}>Member</span>
                <span className={styles.rolePillViewer}>Viewer (read-only)</span>
              </div>
              <div className={styles.memoDiffMini}>
                <code>v3 saved</code> · Zero overwritten partner drafts
              </div>
            </div>
          </article>

          {/* Tile 5: Dark Obsidian — Watchlists, KPIs & Encrypted Slack */}
          <article className={styles.bentoCardDark}>
            <div className={styles.bentoMeta}>
              <span className={styles.bentoIconDark}>
                <Bell size={17} strokeWidth={1.8} />
              </span>
              <span className={styles.bentoTagDark}>Encrypted Slack</span>
            </div>
            <h3>Watchlists, KPI alerts &amp; Slack</h3>
            <p>
              Monitor passed or portfolio companies daily for new market developments and KPI threshold alerts, delivered over encrypted Slack integrations.
            </p>
            <div className={styles.bentoSpecimenDark}>
              <div className={styles.darkSpecimenRow}>
                <span>#ic-alerts · Slack</span>
                <strong className={styles.emeraldText}>Delivered</strong>
              </div>
              <div className={styles.darkSpecimenRow}>
                <span>KPI · Substations</span>
                <strong className={styles.blueText}>42 / 50 (84%)</strong>
              </div>
            </div>
          </article>

          {/* Tile 6: Full-Width Light — IC Packet Exports & Tenant Portability */}
          <article className={`${styles.bentoCard} ${styles.bentoFull}`}>
            <div className={styles.bentoFullCopy}>
              <div className={styles.bentoMeta}>
                <span className={styles.bentoIcon}>
                  <Download size={17} strokeWidth={1.8} />
                </span>
                <span className={styles.bentoTag}>Zero lock-in</span>
              </div>
              <h3>One-click IC packets &amp; full data portability</h3>
              <p>
                Export complete company diligence packets in Markdown, PDF, or ZIP for LP updates and committee binders — or run a full organization archive export with a 7-day deletion recovery window.
              </p>
            </div>
            <div className={styles.exportChipRow}>
              <span className={styles.exportChip}>IC Memo · PDF</span>
              <span className={styles.exportChip}>Claim Ledger · Markdown</span>
              <span className={styles.exportChip}>Full Evidence Bundle · ZIP</span>
              <span className={styles.exportChip}>Org Archive Export</span>
            </div>
          </article>
        </div>
      </div>
    </section>
  );
}

export function PersonaSection({ onStart }: { onStart: (plan?: string) => void }) {
  const [selectedId, setSelectedId] = useState<PersonaId>("fund");
  const active = PERSONA_SPECS.find((p) => p.id === selectedId) ?? PERSONA_SPECS[1];

  return (
    <section id="use-cases" className={styles.slateBand} aria-labelledby="persona-title">
      <div className={styles.container}>
        <div className={styles.sectionHeader}>
          <span className={styles.eyebrow}>Built for every venture desk</span>
          <h2 id="persona-title">Scales from a solo angel check to an institutional committee</h2>
          <p>
            Switch views to inspect how solo investors, multi-partner funds, and corporate venture teams configure The VC Brain.
          </p>
        </div>

        <div className={styles.personaTabs} role="tablist" aria-label="Investor personas">
          {PERSONA_SPECS.map((persona) => (
            <button
              key={persona.id}
              type="button"
              role="tab"
              aria-selected={persona.id === selectedId}
              className={styles.personaTab}
              onClick={() => setSelectedId(persona.id)}
            >
              <strong>{persona.label}</strong>
              <span>{persona.badge}</span>
            </button>
          ))}
        </div>

        <div className={styles.personaPanel}>
          <div className={styles.personaCopy}>
            <span className={styles.personaTierPill}>Recommended: {active.recommendedTier}</span>
            <h3>{active.headline}</h3>
            <p>{active.summary}</p>
            <ul className={styles.personaBullets}>
              {active.bullets.map((bullet) => (
                <li key={bullet}>
                  <Check size={16} strokeWidth={2.2} />
                  <span>{bullet}</span>
                </li>
              ))}
            </ul>
            <button
              type="button"
              className="primary-button"
              onClick={() => onStart(active.recommendedTier)}
            >
              Configure this workspace
            </button>
          </div>

          <div className={styles.personaPreviewCard}>
            <div className={styles.personaCardTop}>
              <div>
                <span className={styles.monoSmall}>LIVE WORKSPACE PROFILE</span>
                <h4>{active.workspaceCard.orgName}</h4>
              </div>
              <span className={styles.seatBadge}>
                <Users size={13} strokeWidth={1.8} />
                {active.workspaceCard.seats}
              </span>
            </div>

            <div className={styles.personaModuleList}>
              <span className={styles.monoSmall}>ENABLED WORKFLOWS</span>
              <div className={styles.personaModuleGrid}>
                {active.workspaceCard.modules.map((mod) => (
                  <span key={mod} className={styles.modulePill}>
                    <Check size={13} strokeWidth={2.2} />
                    {mod}
                  </span>
                ))}
              </div>
            </div>

            <div className={styles.personaGuardrails}>
              {active.workspaceCard.guardrails.map((g) => (
                <div key={g.label} className={styles.guardrailRow}>
                  <span>{g.label}</span>
                  <strong>{g.value}</strong>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function SecurityArchitectureSection() {
  return (
    <section id="security" className={styles.obsidianBand} aria-labelledby="security-title">
      <div className={styles.container}>
        <div className={styles.securityGrid}>
          <div className={styles.securityLeft}>
            <span className={styles.eyebrowDark}>Security &amp; Confidentiality</span>
            <h2 id="security-title">Built for confidential deal flow from day one</h2>
            <p className={styles.securityLead}>
              Founder pitch decks, cap tables, and partner IC debates are among the most sensitive records a fund holds. The VC Brain treats fund privacy and governance as first-class product features — never an afterthought.
            </p>

            <dl className={styles.securityList}>
              <div>
                <dt>
                  <Database size={16} strokeWidth={1.8} />
                  Private fund isolation
                </dt>
                <dd>
                  Every fund operates inside a strictly isolated workspace. Your companies, pitch decks, notes, chat threads, and committee votes can never be seen or searched by another firm.
                </dd>
              </div>
              <div>
                <dt>
                  <ShieldCheck size={16} strokeWidth={1.8} />
                  Zero AI training &amp; explicit opt-in
                </dt>
                <dd>
                  Your decks and memos are never used to train external AI models. Every AI action requests clear approval before sensitive material is analyzed.
                </dd>
              </div>
              <div>
                <dt>
                  <Lock size={16} strokeWidth={1.8} />
                  Locked private deck vault
                </dt>
                <dd>
                  Uploaded founder decks stay in private storage and open only through expiring, single-session access links — never exposed on public URLs.
                </dd>
              </div>
              <div>
                <dt>
                  <Shield size={16} strokeWidth={1.8} />
                  Role permissions &amp; hard spend caps
                </dt>
                <dd>
                  Control who can edit, vote, or view with Admin, Member, and Viewer roles — and cap daily and monthly AI usage so firm spend stays predictable.
                </dd>
              </div>
            </dl>
          </div>

          {/* Buyer-Facing Fund Privacy & Protection Feature Showcase */}
          <div className={styles.archDiagram} aria-label="Fund privacy and governance controls">
            <div className={styles.archHead}>
              <Server size={15} strokeWidth={1.8} />
              <strong>FUND PRIVACY CONTROLS</strong>
              <span>Included on every tier</span>
            </div>

            <div className={styles.archStack}>
              <div className={styles.archNode}>
                <div className={styles.archNodeTop}>
                  <strong>1. Verified Team Access &amp; Roles</strong>
                  <code>Admin · Member · Viewer</code>
                </div>
                <p>Invite partners, analysts, or observers via email-matched links, enforce Enterprise SSO, and revoke access immediately whenever a teammate leaves.</p>
              </div>

              <div className={styles.archConnector} aria-hidden="true">
                <span>Explicit AI approval &amp; spend guardrails</span>
              </div>

              <div className={styles.archNode}>
                <div className={styles.archNodeTop}>
                  <strong>2. Per-Request AI Safeguards</strong>
                  <code>Zero model training</code>
                </div>
                <p>Nothing leaves your workspace without clear consent. Workspace admins set hard daily and monthly AI budgets that pause automatically before overages occur.</p>
              </div>

              <div className={styles.archConnector} aria-hidden="true">
                <span>Strict firm-by-firm workspace isolation</span>
              </div>

              <div className={styles.archNodeHighlight}>
                <div className={styles.archNodeTop}>
                  <strong>3. Isolated Vault &amp; Immutable IC Record</strong>
                  <code>Private by default</code>
                </div>
                <p>Your deal pipeline, pitch decks, memo versions, and IC votes remain completely private to your firm — with full archive export and a 7-day deletion recovery window.</p>
              </div>

              <div className={styles.archDualFoot}>
                <div>
                  <strong>Expiring Deck Links</strong>
                  <span>Private vault · Never public</span>
                </div>
                <div>
                  <strong>Full Data Ownership</strong>
                  <span>Encrypted backups · One-click export</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function PricingSection({ onSelectTier }: { onSelectTier: (tierName: string) => void }) {
  const [annual, setAnnual] = useState(true);
  const [showMatrix, setShowMatrix] = useState(false);

  return (
    <section id="plans" className={styles.whiteBand} aria-labelledby="plans-title">
      <div className={styles.container}>
        <div className={styles.pricingHeaderRow}>
          <div className={styles.sectionHeaderLeft}>
            <span className={styles.eyebrow}>Pricing</span>
            <h2 id="plans-title">Transparent workspace tiers</h2>
            <p>
              Start on the Free tier with zero credit card on file. Paid billing stays paused during public preview — admins can request Pro, Team, or Enterprise upgrades directly in-app.
            </p>
          </div>

          <div className={styles.billingToggle} role="group" aria-label="Billing cadence preview">
            <button
              type="button"
              className={!annual ? styles.toggleBtnActive : styles.toggleBtn}
              aria-pressed={!annual}
              onClick={() => setAnnual(false)}
            >
              Monthly preview
            </button>
            <button
              type="button"
              className={annual ? styles.toggleBtnActive : styles.toggleBtn}
              aria-pressed={annual}
              onClick={() => setAnnual(true)}
            >
              Annual preview <span className={styles.saveBadge}>Save 20%</span>
            </button>
          </div>
        </div>

        <div className={styles.pricingGrid}>
          {PRICING_TIERS.map((tier) => {
            const displayPrice = annual ? tier.annualPrice : tier.monthlyPrice;
            return (
              <article
                key={tier.id}
                className={tier.popular ? styles.priceCardPopular : styles.priceCard}
              >
                <div className={styles.priceCardHead}>
                  <div className={styles.priceTitleRow}>
                    <h3>{tier.name}</h3>
                    {tier.popular && <span className={styles.popularBadge}>Most popular</span>}
                  </div>
                  <p>{tier.tagline}</p>
                </div>

                <div className={styles.priceFigureRow}>
                  <strong className={styles.priceFigure}>{displayPrice}</strong>
                  <span>
                    {tier.id === "free"
                      ? "forever"
                      : tier.id === "enterprise"
                        ? "annual contract"
                        : annual
                          ? "/ mo (billed annually)"
                          : "/ month"}
                  </span>
                </div>

                <dl className={styles.tierQuotas}>
                  {tier.limits.map((lim) => (
                    <div key={lim.label}>
                      <dt>{lim.label}</dt>
                      <dd>{lim.value}</dd>
                    </div>
                  ))}
                </dl>

                <ul className={styles.tierFeatures}>
                  {tier.features.map((feat) => (
                    <li key={feat}>
                      <Check size={14} strokeWidth={2.3} />
                      <span>{feat}</span>
                    </li>
                  ))}
                </ul>

                <button
                  type="button"
                  className={tier.popular ? `primary-button ${styles.tierCta}` : `secondary-button ${styles.tierCta}`}
                  onClick={() => onSelectTier(tier.name)}
                >
                  {tier.ctaLabel}
                </button>
              </article>
            );
          })}
        </div>

        <div className={styles.matrixToggleWrap}>
          <button
            type="button"
            className={styles.matrixToggleBtn}
            aria-expanded={showMatrix}
            onClick={() => setShowMatrix((prev) => !prev)}
          >
            <span>{showMatrix ? "Hide full feature comparison" : "Compare all 13 capabilities across tiers"}</span>
            <ChevronDown size={16} strokeWidth={2} className={showMatrix ? styles.chevronOpen : undefined} />
          </button>
        </div>

        {showMatrix && (
          <div className={styles.matrixTableWrap}>
            <table className={styles.matrixTable}>
              <thead>
                <tr>
                  <th>Capability</th>
                  <th>Free</th>
                  <th>Pro</th>
                  <th>Team</th>
                  <th>Enterprise</th>
                </tr>
              </thead>
              <tbody>
                {PRICING_MATRIX_ROWS.map((row) => (
                  <tr key={row.feature}>
                    <td>
                      <span className={styles.matrixCat}>{row.category}</span>
                      <strong>{row.feature}</strong>
                    </td>
                    <td>{row.free}</td>
                    <td>{row.pro}</td>
                    <td className={styles.matrixHighlight}>{row.team}</td>
                    <td>{row.enterprise}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

export function FaqSection() {
  const [openIdx, setOpenIdx] = useState<number | null>(0);

  return (
    <section id="faq" className={styles.slateBand} aria-labelledby="faq-title">
      <div className={styles.container}>
        <div className={styles.faqSplit}>
          <div className={styles.sectionHeaderLeft}>
            <span className={styles.eyebrow}>FAQ</span>
            <h2 id="faq-title">Common diligence &amp; security questions</h2>
            <p>
              Straight answers on data isolation, AI consent, claim verification, and how preview pricing works.
            </p>
          </div>

          <div className={styles.faqList}>
            {FAQ_ITEMS.map((item, idx) => {
              const isOpen = openIdx === idx;
              return (
                <div key={item.q} className={styles.faqItem}>
                  <button
                    type="button"
                    className={styles.faqTrigger}
                    aria-expanded={isOpen}
                    onClick={() => setOpenIdx(isOpen ? null : idx)}
                  >
                    <span>{item.q}</span>
                    <ChevronDown
                      size={18}
                      strokeWidth={1.8}
                      className={isOpen ? styles.chevronOpen : undefined}
                    />
                  </button>
                  {isOpen && <p className={styles.faqAnswer}>{item.a}</p>}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
