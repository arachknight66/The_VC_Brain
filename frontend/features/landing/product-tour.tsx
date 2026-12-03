"use client";

import { useMemo, useState } from "react";
import {
  Activity,
  Check,
  CheckCircle2,
  Clock,
  FileSearch,
  FileText,
  Lock,
  MessageSquareText,
  Radar,
  Scale,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  CHAT_PROMPTS_DEMO,
  CLAIMS_DEMO,
  DECISION_COMPANIES_DEMO,
  DECK_SLIDES_DEMO,
  SIGNALS_DEMO,
  type TourModuleId,
} from "./landing-data";
import styles from "./product-tour.module.css";

const TOUR_NAV: Array<{
  id: TourModuleId;
  label: string;
  shortLabel: string;
  badge?: string;
  icon: typeof Radar;
}> = [
  { id: "ledger", label: "Claim ledger", shortLabel: "Deck & Claims", badge: "p. 07", icon: FileText },
  { id: "sourcing", label: "Signal sourcing", shortLabel: "Sourcing", badge: "4 new", icon: Radar },
  { id: "chat", label: "Investor Chat", shortLabel: "Chat", badge: "Cited", icon: MessageSquareText },
  { id: "lab", label: "Decision Lab", shortLabel: "Decision Lab", icon: Scale },
  { id: "ic", label: "IC memo", shortLabel: "Watchlist & IC", badge: "v3", icon: ShieldCheck },
];

export function ProductTour() {
  const [activeModule, setActiveModule] = useState<TourModuleId>("ledger");
  const [activePage, setActivePage] = useState<number>(7);
  const [signalFilter, setSignalFilter] = useState<string>("All");
  const [promotedIds, setPromotedIds] = useState<Record<string, boolean>>({ "sig-helios": true });
  const [chatPromptId, setChatPromptId] = useState<string>(CHAT_PROMPTS_DEMO[0].id);
  const [convictionWeight, setConvictionWeight] = useState<number>(45);

  const evidenceWeight = 100 - convictionWeight;

  const filteredSignals = useMemo(() => {
    if (signalFilter === "All") return SIGNALS_DEMO;
    return SIGNALS_DEMO.filter((item) => item.source === signalFilter);
  }, [signalFilter]);

  const activeSlide = DECK_SLIDES_DEMO[activePage] ?? DECK_SLIDES_DEMO[7];
  const activePrompt = CHAT_PROMPTS_DEMO.find((item) => item.id === chatPromptId) ?? CHAT_PROMPTS_DEMO[0];

  const rankedCompanies = useMemo(
    () =>
      [...DECISION_COMPANIES_DEMO]
        .map((item) => ({
          ...item,
          composite: Math.round((item.conviction * convictionWeight + item.evidence * evidenceWeight) / 100),
        }))
        .sort((a, b) => b.composite - a.composite),
    [convictionWeight, evidenceWeight],
  );

  return (
    <div id="product-tour" className={styles.tourOuter} aria-label="Interactive product showcase">
      <div className={styles.browserFrame}>
        {/* Crisp Desktop Application Chrome Bar */}
        <div className={styles.chromeBar}>
          <div className={styles.trafficDots} aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
          <div className={styles.addressPill}>
            <Lock size={12} strokeWidth={2} />
            <span>app.vcbrain.io / helvetia-deep-tech / helios-grid-systems</span>
          </div>
          <span className={styles.disclosureBadge}>Illustrative dossier · not live research</span>
        </div>

        {/* Full-Application Desktop Shell */}
        <div className={styles.appShell}>
          {/* Left Dark Obsidian Workspace Rail */}
          <aside className={styles.appRail} aria-label="Workspace modules">
            <div className={styles.railOrg}>
              <span className={styles.railOrgMark}>HD</span>
              <div>
                <strong>Helvetia Deep Tech</strong>
                <span>Fund II · 8 members</span>
              </div>
            </div>

            <div className={styles.railSectionLabel}>Research Desk</div>
            <div className={styles.railTabs} role="tablist" aria-label="Dossier views">
              {TOUR_NAV.map((item) => {
                const Icon = item.icon;
                const selected = activeModule === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    className={styles.railTab}
                    onClick={() => setActiveModule(item.id)}
                  >
                    <span className={styles.railTabLeft}>
                      <Icon size={15} strokeWidth={1.75} />
                      <span>{item.label}</span>
                    </span>
                    {item.badge && <span className={styles.railTabBadge}>{item.badge}</span>}
                  </button>
                );
              })}
            </div>

            <div className={styles.railFoot}>
              <div className={styles.railStatusRow}>
                <span className={styles.statusDot} />
                <span>Private Fund Vault</span>
              </div>
              <div className={styles.railCapBar}>
                <div className={styles.railCapHead}>
                  <span>Monthly AI Cap</span>
                  <strong>$6.40 / $150</strong>
                </div>
                <div className={styles.railCapTrack}>
                  <span style={{ width: "14%" }} />
                </div>
              </div>
            </div>
          </aside>

          {/* Main Live Interactive Stage */}
          <div className={styles.stageWrap}>
            <div className={styles.stageTopbar}>
              <div className={styles.stageTitle}>
                <strong>Helios Grid Systems</strong>
                <span className={styles.stageMetaPill}>Series A · Munich</span>
                <span className={styles.stageMetaMono}>Eval Run 02</span>
              </div>
              <div className={styles.stageMetricsInline}>
                <span>
                  Conviction <strong>4.2 / 5</strong>
                </span>
                <span>
                  Verified <strong>9 / 12 claims</strong>
                </span>
                <span className={styles.stageStatusPill}>Diligence</span>
              </div>
            </div>

            {/* MODULE 1: DECK OCR & CLAIM LEDGER */}
            {activeModule === "ledger" && (
              <div className={styles.ledgerGrid}>
                {/* Left: Interactive Deck Slide Viewer */}
                <div className={styles.slidePane}>
                  <div className={styles.paneHead}>
                    <div className={styles.paneHeadLeft}>
                      <FileSearch size={14} strokeWidth={1.75} />
                      <strong>helios-series-a.pdf</strong>
                      <span className={styles.monoChip}>{activeSlide.checksum}</span>
                    </div>
                    <div className={styles.pageSwitcher}>
                      {[7, 11].map((p) => (
                        <button
                          key={p}
                          type="button"
                          className={activePage === p ? styles.pageBtnActive : styles.pageBtn}
                          onClick={() => setActivePage(p)}
                        >
                          p. {p < 10 ? `0${p}` : p}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className={styles.slideCanvas}>
                    <div className={styles.slideCardHead}>
                      <span className={styles.slideNum}>SLIDE {activeSlide.page < 10 ? `0${activeSlide.page}` : activeSlide.page} / 24</span>
                      <h4>{activeSlide.title}</h4>
                      <p>{activeSlide.subtitle}</p>
                    </div>

                    {activeSlide.kind === "traction_chart" ? (
                      <div className={styles.slideVisual}>
                        <svg viewBox="0 0 360 112" className={styles.slideChartSvg} role="img" aria-label="Contracted municipal substations growth chart">
                          <line x1="24" y1="92" x2="344" y2="92" stroke="#e2e8f0" strokeWidth="1" />
                          <line x1="24" y1="60" x2="344" y2="60" stroke="#f1f5f9" strokeWidth="1" strokeDasharray="3 3" />
                          <line x1="24" y1="28" x2="344" y2="28" stroke="#f1f5f9" strokeWidth="1" strokeDasharray="3 3" />
                          {[
                            { q: "Q1 '25", val: 8, h: 14 },
                            { q: "Q2 '25", val: 14, h: 25 },
                            { q: "Q3 '25", val: 21, h: 38 },
                            { q: "Q4 '25", val: 29, h: 52 },
                            { q: "Q1 '26", val: 35, h: 63 },
                            { q: "Q2 '26", val: 42, h: 74 },
                          ].map((bar, idx) => {
                            const x = 36 + idx * 51;
                            const y = 92 - bar.h;
                            const isLast = idx === 5;
                            return (
                              <g key={bar.q}>
                                <rect
                                  x={x}
                                  y={y}
                                  width="30"
                                  height={bar.h}
                                  rx="4"
                                  fill={isLast ? "#1546d6" : "#cbd5e1"}
                                />
                                <text
                                  x={x + 15}
                                  y={y - 5}
                                  textAnchor="middle"
                                  fontSize="9.5"
                                  fontWeight={isLast ? "700" : "500"}
                                  fill={isLast ? "#1546d6" : "#64748b"}
                                >
                                  {bar.val}
                                </text>
                                <text
                                  x={x + 15}
                                  y="105"
                                  textAnchor="middle"
                                  fontSize="8.5"
                                  fill="#64748b"
                                >
                                  {bar.q}
                                </text>
                              </g>
                            );
                          })}
                        </svg>
                      </div>
                    ) : (
                      <div className={styles.unitTable}>
                        <div className={styles.unitRow}>
                          <span>Telemetry sensor + enclosure BOM</span>
                          <strong>€4,200</strong>
                        </div>
                        <div className={styles.unitRow}>
                          <span>Substation field calibration (est.)</span>
                          <strong>€1,950</strong>
                        </div>
                        <div className={styles.unitRowHighlight}>
                          <span>Claimed hardware payback</span>
                          <strong>14 months · Unverified</strong>
                        </div>
                      </div>
                    )}

                    <div className={styles.ocrQuote}>
                      <span>OCR EXTRACT · PAGE {activeSlide.page < 10 ? `0${activeSlide.page}` : activeSlide.page}</span>
                      <p>“{activeSlide.ocrExcerpt}”</p>
                    </div>
                  </div>
                </div>

                {/* Right: Claim Ledger Cards */}
                <div className={styles.claimsPane}>
                  <div className={styles.paneHead}>
                    <strong>Extracted claim ledger</strong>
                    <span className={styles.paneSub}>Click any claim to jump to slide</span>
                  </div>

                  <div className={styles.claimStack}>
                    {CLAIMS_DEMO.map((claim) => {
                      const focused = activePage === claim.page;
                      return (
                        <div
                          key={claim.id}
                          role="button"
                          tabIndex={0}
                          className={focused ? styles.claimCardActive : styles.claimCard}
                          onClick={() => setActivePage(claim.page)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              setActivePage(claim.page);
                            }
                          }}
                        >
                          <div className={styles.claimTop}>
                            <span className={styles.pageTag}>p. {claim.page < 10 ? `0${claim.page}` : claim.page}</span>
                            <span className={claim.status === "supported" ? styles.supportedBadge : styles.reviewBadge}>
                              {claim.status === "supported" ? "Supported" : "Needs review"}
                            </span>
                            <span className={styles.confText}>{claim.confidence}% confidence</span>
                          </div>
                          <p className={styles.claimText}>{claim.text}</p>
                          <div className={styles.claimEvidence}>
                            <strong>{claim.sourceName}</strong>
                            <span>“{claim.sourceExcerpt}”</span>
                          </div>
                          {claim.followUpTask && (
                            <div className={styles.taskInline}>
                              <span className={styles.taskDot} />
                              <strong>Open task:</strong> {claim.followUpTask.title}
                              <span className={styles.taskAssignee}>{claim.followUpTask.assignee}</span>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}

            {/* MODULE 2: SIGNAL SOURCING */}
            {activeModule === "sourcing" && (
              <div className={styles.sourcingView}>
                <div className={styles.sourcingBar}>
                  <div className={styles.filterPills} role="group" aria-label="Filter sourcing signals">
                    {["All", "Public Tender", "arXiv", "GitHub", "Accelerator"].map((src) => (
                      <button
                        key={src}
                        type="button"
                        className={signalFilter === src ? styles.filterPillActive : styles.filterPill}
                        onClick={() => setSignalFilter(src)}
                      >
                        {src}
                      </button>
                    ))}
                  </div>
                  <span className={styles.monoChip}>4 automated scanners · live triage</span>
                </div>

                <div className={styles.signalList}>
                  {filteredSignals.map((sig) => {
                    const promoted = Boolean(promotedIds[sig.id]);
                    return (
                      <div key={sig.id} className={styles.signalRow}>
                        <div className={styles.signalMain}>
                          <div className={styles.signalMetaRow}>
                            <span className={styles.sourceChip}>{sig.source}</span>
                            <strong>{sig.company}</strong>
                            <span className={styles.signalLoc}>{sig.stage} · {sig.region}</span>
                            <span className={styles.signalTime}>
                              <Clock size={12} strokeWidth={1.75} />
                              {sig.observed}
                            </span>
                          </div>
                          <div className={styles.signalTitle}>{sig.title}</div>
                          <p className={styles.signalSummary}>{sig.summary}</p>
                        </div>

                        <div className={styles.signalRight}>
                          <div className={styles.matchScore}>
                            <span>Match</span>
                            <strong>{sig.score}</strong>
                          </div>
                          <button
                            type="button"
                            className={promoted ? styles.promotedBtn : styles.promoteBtn}
                            onClick={() =>
                              setPromotedIds((prev) => ({ ...prev, [sig.id]: !prev[sig.id] }))
                            }
                          >
                            {promoted ? (
                              <>
                                <Check size={13} strokeWidth={2.2} />
                                <span>In dossiers</span>
                              </>
                            ) : (
                              <span>Promote to dossier</span>
                            )}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* MODULE 3: GROUNDED INVESTOR CHAT */}
            {activeModule === "chat" && (
              <div className={styles.chatView}>
                <div className={styles.chatSidebar}>
                  <span className={styles.paneSub}>Select a diligence question</span>
                  {CHAT_PROMPTS_DEMO.map((prompt) => (
                    <button
                      key={prompt.id}
                      type="button"
                      className={prompt.id === activePrompt.id ? styles.promptBtnActive : styles.promptBtn}
                      onClick={() => setChatPromptId(prompt.id)}
                    >
                      <strong>{prompt.label}</strong>
                      <span>{prompt.question}</span>
                    </button>
                  ))}
                  <div className={styles.consentNotice}>
                    <Sparkles size={14} strokeWidth={1.75} />
                    <span>Per-request AI disclosure consent verified · cites persisted evidence IDs only.</span>
                  </div>
                </div>

                <div className={styles.chatThread}>
                  <div className={styles.chatBubbleUser}>
                    <span className={styles.chatAuthor}>Maya Keller · Partner</span>
                    <p>{activePrompt.question}</p>
                  </div>

                  <div className={styles.chatBubbleAssistant}>
                    <div className={styles.chatAsstHead}>
                      <strong>Grounded Investor Chat</strong>
                      <span className={styles.supportedBadge}>Zero forced verdict</span>
                    </div>
                    <p className={styles.chatAnswerText}>{activePrompt.answer}</p>

                    <div className={styles.reasoningBox}>
                      <span className={styles.reasoningLabel}>REASONING TRAIL</span>
                      {activePrompt.reasoning.map((r) => (
                        <div key={r.step} className={styles.reasoningRow}>
                          <strong>{r.step}:</strong> <span>{r.detail}</span>
                        </div>
                      ))}
                    </div>

                    <div className={styles.citationStrip}>
                      {activePrompt.citations.map((c) => (
                        <span key={c.id} className={styles.citationChip}>
                          <code>{c.id}</code> · {c.label}
                        </span>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* MODULE 4: DECISION LAB + 2D SCATTER PLOT */}
            {activeModule === "lab" && (
              <div className={styles.labView}>
                <div className={styles.labLeft}>
                  <div className={styles.sliderCard}>
                    <label className={styles.sliderLabelRow} htmlFor="landing-conviction-slider">
                      <span>Conviction weight</span>
                      <span className={styles.monoStrong}>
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
                      onChange={(e) => setConvictionWeight(Number(e.target.value))}
                      className={styles.rangeSlider}
                    />
                    <p>
                      Drag to re-rank pipeline deals by partner conviction versus primary-source evidence coverage. Saved scenarios never alter recorded IC votes.
                    </p>
                  </div>

                  <div className={styles.rankTable}>
                    {rankedCompanies.map((item, idx) => (
                      <div key={item.id} className={styles.rankRow}>
                        <span className={styles.rankIndex}>0{idx + 1}</span>
                        <div className={styles.rankInfo}>
                          <strong>{item.name}</strong>
                          <span>{item.context}</span>
                        </div>
                        <div className={styles.rankBarWrap}>
                          <div className={styles.rankBarMeta}>
                            <span>C {item.conviction}</span>
                            <span>E {item.evidence}</span>
                          </div>
                          <div className={styles.rankBarTrack}>
                            <span style={{ width: `${item.composite}%` }} />
                          </div>
                        </div>
                        <div className={styles.rankComposite}>
                          <strong>{item.composite}</strong>
                          <span>score</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Live 2D Conviction vs Evidence Quadrant Plot */}
                <div className={styles.scatterCard}>
                  <div className={styles.paneHead}>
                    <strong>Conviction × Evidence Map</strong>
                    <span className={styles.monoChip}>Shared IC Scenario</span>
                  </div>
                  <svg viewBox="0 0 320 230" className={styles.scatterSvg} role="img" aria-label="Conviction versus evidence quadrant chart">
                    <rect x="40" y="16" width="260" height="176" rx="6" fill="#f8fafc" stroke="#e2e8f0" />
                    {/* Quadrant highlight top-right */}
                    <rect x="170" y="16" width="130" height="88" fill="rgba(21, 70, 214, 0.05)" />
                    <line x1="170" y1="16" x2="170" y2="192" stroke="#cbd5e1" strokeDasharray="4 4" />
                    <line x1="40" y1="104" x2="300" y2="104" stroke="#cbd5e1" strokeDasharray="4 4" />
                    <text x="292" y="30" textAnchor="end" fontSize="9" fontWeight="600" fill="#1546d6">
                      HIGH CONVICTION · HIGH EVIDENCE
                    </text>
                    <text x="170" y="216" textAnchor="middle" fontSize="10" fill="#64748b">
                      Evidence Coverage (60 → 100)
                    </text>
                    <text x="14" y="106" textAnchor="middle" fontSize="10" fill="#64748b" transform="rotate(-90 14 106)">
                      Partner Conviction
                    </text>
                    {rankedCompanies.map((item, idx) => {
                      const cx = 40 + ((item.evidence - 60) / 40) * 245;
                      const cy = 192 - ((item.conviction - 60) / 40) * 165;
                      const isTop = idx === 0;
                      return (
                        <g key={item.id}>
                          <circle
                            cx={cx}
                            cy={cy}
                            r={isTop ? 8 : 6}
                            fill={isTop ? "#1546d6" : "#0f172a"}
                            fillOpacity={isTop ? 0.95 : 0.72}
                            stroke="#ffffff"
                            strokeWidth="2"
                          />
                          <text
                            x={cx}
                            y={cy - 11}
                            textAnchor="middle"
                            fontSize="9.5"
                            fontWeight={isTop ? "700" : "500"}
                            fill={isTop ? "#1546d6" : "#334155"}
                          >
                            {item.name.split(" ")[0]} ({item.composite})
                          </text>
                        </g>
                      );
                    })}
                  </svg>
                </div>
              </div>
            )}

            {/* MODULE 5: WATCHLISTS, TRACKED KPI & IC MEMO */}
            {activeModule === "ic" && (
              <div className={styles.icGrid}>
                <div className={styles.icMemoCard}>
                  <div className={styles.paneHead}>
                    <div>
                      <strong>Investment Committee Memo · v3</strong>
                      <span className={styles.paneSub}>Edited by Hannah Chen · version-protected</span>
                    </div>
                    <span className={styles.monoChip}>PDF / MD / ZIP</span>
                  </div>
                  <div className={styles.memoBody}>
                    <div>
                      <h5>Why now</h5>
                      <p>
                        Distribution grid operators across DACH face mandatory telemetry upgrades ahead of 2027 balancing rules. Helios ships retrofit sensors installing without substation downtime (deck p. 04, corroborated by municipal tenders).
                      </p>
                    </div>
                    <div>
                      <h5>Open risks before term sheet</h5>
                      <p>
                        Field hardware installation gross margins remain unverified against third-party installer quotes. Two utility engineering references are queued before final partner vote.
                      </p>
                    </div>
                  </div>
                  <div className={styles.icVoteStrip}>
                    <CheckCircle2 size={15} strokeWidth={2} />
                    <strong>Append-only IC Log:</strong> Continue diligence · Logged by Hannah Chen (Eval Run 02)
                  </div>
                </div>

                <div className={styles.watchlistCard}>
                  <div className={styles.paneHead}>
                    <strong>Daily Watchlist &amp; KPI Alerts</strong>
                    <span className={styles.supportedBadge}>Slack encrypted</span>
                  </div>

                  <div className={styles.alertBox}>
                    <div className={styles.alertHead}>
                      <Activity size={14} strokeWidth={2} />
                      <span>New regulatory signal · 6h ago</span>
                    </div>
                    <strong>BNetzA announces 2027 digital substation telemetry mandate</strong>
                    <p>Medium-voltage feeders above 25 MW must deploy continuous telemetry by Q4 2027.</p>
                  </div>

                  <div className={styles.kpiBox}>
                    <div className={styles.kpiTop}>
                      <span>Tracked KPI · Contracted Substations</span>
                      <strong>42 / 50 target</strong>
                    </div>
                    <div className={styles.kpiTrack}>
                      <span style={{ width: "84%" }} />
                    </div>
                    <small>Verified against GridTech Q4 filing · threshold alert fires at ≥ 50 sites.</small>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
