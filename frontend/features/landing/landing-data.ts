export type TourModuleId = "sourcing" | "ledger" | "chat" | "lab" | "ic";

export type DemoSignal = {
  id: string;
  source: "arXiv" | "GitHub" | "Accelerator" | "Public Tender";
  title: string;
  company: string;
  region: string;
  stage: string;
  score: number;
  summary: string;
  observed: string;
};

export type DemoSlide = {
  page: number;
  title: string;
  subtitle: string;
  ocrExcerpt: string;
  checksum: string;
  kind: "traction_chart" | "unit_economics";
};

export type DemoClaim = {
  id: string;
  page: number;
  status: "supported" | "needs_review";
  confidence: number;
  text: string;
  sourceName: string;
  sourceExcerpt: string;
  followUpTask?: { title: string; assignee: string };
};

export type DemoChatPrompt = {
  id: string;
  label: string;
  question: string;
  answer: string;
  reasoning: Array<{ step: string; detail: string }>;
  citations: Array<{ id: string; label: string }>;
};

export type DemoDecisionCompany = {
  id: string;
  name: string;
  context: string;
  sector: string;
  conviction: number;
  evidence: number;
  stage: string;
};

export type PersonaId = "solo" | "fund" | "cvc";

export type PersonaSpec = {
  id: PersonaId;
  label: string;
  badge: string;
  headline: string;
  summary: string;
  bullets: string[];
  recommendedTier: string;
  workspaceCard: {
    orgName: string;
    seats: string;
    modules: string[];
    guardrails: Array<{ label: string; value: string }>;
  };
};

export type PricingTier = {
  id: "free" | "pro" | "team" | "enterprise";
  name: string;
  tagline: string;
  monthlyPrice: string;
  annualPrice: string;
  cadence: string;
  popular?: boolean;
  ctaLabel: string;
  limits: Array<{ label: string; value: string }>;
  features: string[];
};

export const SIGNALS_DEMO: DemoSignal[] = [
  {
    id: "sig-helios",
    source: "Public Tender",
    title: "Municipal substation retrofit telemetry contract award (42 nodes)",
    company: "Helios Grid Systems",
    region: "Munich, DE",
    stage: "Series A",
    score: 94,
    summary: "Published in GridTech Procurement Registry across Bavaria and Tyrol utilities.",
    observed: "2h ago",
  },
  {
    id: "sig-vektor",
    source: "arXiv",
    title: "Deterministic sparse-tiling compiler achieves 3.1x p99 edge NPU speedup",
    company: "Vektor Foundry",
    region: "Zurich, CH",
    stage: "Seed",
    score: 91,
    summary: "ETH Zurich systems authors released open benchmark suite on Orin NX.",
    observed: "5h ago",
  },
  {
    id: "sig-arcturus",
    source: "GitHub",
    title: "silicon-photonic-sim crosses 1,400 stars with wafer-scale modulation benchmarks",
    company: "Arcturus Photonics",
    region: "Lausanne, CH",
    stage: "Seed",
    score: 88,
    summary: "EPFL spinout commit velocity up 3.4x over trailing 30 days.",
    observed: "1d ago",
  },
  {
    id: "sig-kestrel",
    source: "Accelerator",
    title: "Cell-free enzymatic synthesis for >120nt therapeutic oligonucleotides",
    company: "Kestrel Bio",
    region: "Boston, US",
    stage: "Series A",
    score: 84,
    summary: "Demo-day dossier matched biotech thesis filter with GMP scale-up timeline.",
    observed: "2d ago",
  },
];

export const DECK_SLIDES_DEMO: Record<number, DemoSlide> = {
  7: {
    page: 7,
    title: "Contracted Municipal Substations",
    subtitle: "DACH utility rollout · 18-month minimum terms",
    ocrExcerpt:
      "Deployed across 42 municipal substations in Bavaria, Baden-Württemberg, and Tyrol with 18-month contracted telemetry terms and zero unplanned grid downtime.",
    checksum: "Verified original · Private vault",
    kind: "traction_chart",
  },
  11: {
    page: 11,
    title: "Field Hardware Unit Economics",
    subtitle: "Per-substation BOM & installation payback model",
    ocrExcerpt:
      "Estimated field hardware payback reaches 14 months including clamp-on current transformers, telemetry enclosure, and substation calibration labor.",
    checksum: "Verified original · Private vault",
    kind: "unit_economics",
  },
};

export const CLAIMS_DEMO: DemoClaim[] = [
  {
    id: "cl-01",
    page: 7,
    status: "supported",
    confidence: 88,
    text: "42 regional grid operators contracted across Germany and Austria on 18-month minimum terms.",
    sourceName: "GridTech Procurement Registry, Oct 2026",
    sourceExcerpt:
      "Helios telemetry nodes deployed across 42 municipal substations in Bavaria, Baden-Württemberg, and Tyrol.",
  },
  {
    id: "cl-02",
    page: 11,
    status: "needs_review",
    confidence: 54,
    text: "Field hardware payback reaches 14 months including substation installation and calibration.",
    sourceName: "Pitch Deck OCR · Unverified against third-party invoices",
    sourceExcerpt:
      "No third-party installer invoice or audited Q3 bill of materials is stored in this workspace yet.",
    followUpTask: {
      title: "Request Q3 bill-of-materials breakdown from CFO",
      assignee: "Maya K.",
    },
  },
];

export const CHAT_PROMPTS_DEMO: DemoChatPrompt[] = [
  {
    id: "unit-econ",
    label: "Unverified unit economics",
    question: "What remains unverified about Helios Grid Systems unit economics?",
    answer:
      "Deck p. 11 claims a 14-month field hardware payback including calibration, but zero third-party installer quotes or audited Q3 bill-of-materials records exist in this workspace. By contrast, the 42-substation municipal contract count on p. 07 is corroborated by the GridTech Procurement Registry.",
    reasoning: [
      { step: "Evidence scan", detail: "Inspected 14 persisted evidence records and 24 OCR deck pages for Helios Grid Systems." },
      { step: "Verification check", detail: "Separated corroborated traction (ev-4f9a21c0) from unverified founder margin assumptions (deck p. 11)." },
    ],
    citations: [
      { id: "ev-4f9a21c0", label: "GridTech Registry" },
      { id: "deck-p11", label: "Deck p. 11" },
      { id: "task-cfo", label: "Open CFO task" },
    ],
  },
  {
    id: "contract-risk",
    label: "Utility contract terms",
    question: "Summarize the contracted utility term structure and regulatory tailwind.",
    answer:
      "Helios operates on 18-month minimum terms across 42 municipal substations in Bavaria, Baden-Württemberg, and Tyrol. The BNetzA 2027 digital substation telemetry mandate adds regulatory urgency for medium-voltage feeders above 25 MW.",
    reasoning: [
      { step: "Registry match", detail: "Cross-checked deck p. 07 terms against municipal tender records and watchlist alerts." },
      { step: "Mandate linkage", detail: "Linked recent BNetzA watchlist observation (observed Dec 2) to DACH expansion pipeline." },
    ],
    citations: [
      { id: "ev-4f9a21c0", label: "Deck p. 07" },
      { id: "wl-bnetza", label: "Watchlist · BNetzA" },
    ],
  },
  {
    id: "ic-readiness",
    label: "Pre-IC blockers",
    question: "What must close before the final Investment Committee vote?",
    answer:
      "Two items remain open before term sheet: (1) verified Q3 bill-of-materials and installer labor hours assigned to Maya K., and (2) two Bavarian utility engineering reference calls logged in IC Memo v3.",
    reasoning: [
      { step: "Governance ledger", detail: "Reviewed open diligence tasks and append-only IC Memo v3 risk register." },
      { step: "No forced verdict", detail: "Presented unresolved blockers without emitting an automated invest/pass score." },
    ],
    citations: [
      { id: "memo-v3", label: "IC Memo · v3" },
      { id: "task-cfo", label: "Task · Maya K." },
    ],
  },
];

export const DECISION_COMPANIES_DEMO: DemoDecisionCompany[] = [
  { id: "helios", name: "Helios Grid Systems", context: "Series A · Munich", sector: "Climate & Grid", conviction: 84, evidence: 91, stage: "Diligence" },
  { id: "vektor", name: "Vektor Foundry", context: "Seed · Zurich", sector: "AI & Infra", conviction: 92, evidence: 74, stage: "IC Ready" },
  { id: "kestrel", name: "Kestrel Bio", context: "Series A · Boston", sector: "Biotech", conviction: 72, evidence: 86, stage: "Sourced" },
  { id: "arcturus", name: "Arcturus Photonics", context: "Seed · Lausanne", sector: "Deep Tech", conviction: 79, evidence: 68, stage: "Diligence" },
];

export const BEFORE_AFTER_ROWS = [
  {
    dimension: "Deck & claim review",
    before: "PDFs buried in Drive folders with unverified bullet summaries pasted into docs.",
    after: "50-page deck reading + visual chart analysis with every claim pinned to its exact slide and verified original.",
  },
  {
    dimension: "AI research & Q&A",
    before: "Generic chat threads that hallucinate TAM numbers, leak sensitive decks, and emit fake buy/pass scores.",
    after: "Per-request AI opt-in, persisted evidence citations only, reasoning trails, and zero forced investment verdicts.",
  },
  {
    dimension: "Partner IC memos",
    before: "Overwritten Word/Notion drafts where conflicting partner edits silently vanish before Monday IC.",
    after: "Versioned partner memos with conflict-safe editing and one-click PDF/Markdown/ZIP committee packets.",
  },
  {
    dimension: "Committee decisions",
    before: "Votes scattered across Slack messages and meeting notes with no link back to the underlying diligence run.",
    after: "Append-only IC decision ledger tied to exact evaluation runs, separate from Decision Lab weighting scenarios.",
  },
  {
    dimension: "Post-meeting tracking",
    before: "Manual Google Alerts and forgotten KPI follow-ups until the next quarterly board update.",
    after: "Daily watchlists with source diffs, tracked KPI threshold alerts, and encrypted Slack delivery.",
  },
];

export const NL_QUERY_EXAMPLES = [
  {
    query: "Berlin AI seed startups in diligence",
    filters: [
      { key: "geography", value: "Berlin" },
      { key: "sector", value: "AI & Infra" },
      { key: "stage", value: "Seed" },
      { key: "pipeline", value: "diligence" },
    ],
    matches: 6,
  },
  {
    query: "DACH climate Series A ready for IC",
    filters: [
      { key: "geography", value: "DACH" },
      { key: "sector", value: "Climate & Grid" },
      { key: "stage", value: "Series A" },
      { key: "pipeline", value: "ic_ready" },
    ],
    matches: 3,
  },
  {
    query: "Boston biotech with verified registry claims",
    filters: [
      { key: "geography", value: "Boston" },
      { key: "sector", value: "Biotech" },
      { key: "evidence", value: "registry_verified" },
    ],
    matches: 4,
  },
];

export const PERSONA_SPECS: PersonaSpec[] = [
  {
    id: "solo",
    label: "Solo Angels & Scouts",
    badge: "1 seat · Instant setup",
    headline: "Institutional rigor without an analyst team",
    summary:
      "Turn inbound founder decks and arXiv/GitHub signals into structured, source-cited conviction memos in minutes — with strict $2–$20 monthly AI caps so spend never surprises you.",
    bullets: [
      "Upload 50-page PDFs and verify claims against public records automatically",
      "Ask Investor Chat to surface unverified assumptions before your founder call",
      "Track promising passes on automated daily watchlists for future rounds",
    ],
    recommendedTier: "Free or Pro",
    workspaceCard: {
      orgName: "Aurora Seed Desk",
      seats: "1 partner seat",
      modules: ["Deck OCR + Claim Ledger", "Investor Chat", "NL & Semantic Search", "Daily Watchlists"],
      guardrails: [
        { label: "AI Spend Cap", value: "$20 / mo hard limit" },
        { label: "Deck Vault", value: "250 MB private vault" },
        { label: "Privacy", value: "Isolated fund workspace" },
      ],
    },
  },
  {
    id: "fund",
    label: "Multi-Partner VC Funds",
    badge: "Up to 10 seats · Shared IC ledger",
    headline: "One source of truth for Monday partner meetings",
    summary:
      "Align partners, principals, and associates around a shared claim ledger, conflict-safe versioned memos, Decision Lab weighting scenarios, and an append-only IC vote archive.",
    bullets: [
      "Assign diligence tasks (CFO BOM checks, customer calls) directly from flagged claims",
      "Weigh partner conviction vs. evidence coverage in shared Decision Lab scenarios",
      "Export complete PDF/Markdown/ZIP IC packets and push KPI alerts to Slack",
    ],
    recommendedTier: "Team",
    workspaceCard: {
      orgName: "Helvetia Deep Tech Fund II",
      seats: "8 active seats (Admin / Member / Viewer)",
      modules: ["Shared Claim Ledger", "Versioned IC Memos", "Decision Lab", "Encrypted Slack Alerts"],
      guardrails: [
        { label: "Memo Safety", value: "Conflict-safe version recovery" },
        { label: "IC Governance", value: "Append-only committee log" },
        { label: "AI Spend Cap", value: "$150 / mo hard limit" },
      ],
    },
  },
  {
    id: "cvc",
    label: "Corporate VC & Institutional",
    badge: "Unlimited seats · Enterprise SSO",
    headline: "Compliance-grade isolation for strategic capital",
    summary:
      "Run venture diligence under strict corporate confidentiality standards: firm-isolated workspaces, explicit per-request AI approval, private deck storage, and full data portability.",
    bullets: [
      "Enforce corporate Single Sign-On (SSO) with granular Admin, Member, and Viewer roles",
      "Require explicit AI approval before any founder deck leaves your private vault",
      "Run dedicated processing capacity, full fund archive exports, and 7-day deletion recovery",
    ],
    recommendedTier: "Enterprise",
    workspaceCard: {
      orgName: "Meridian Strategic Ventures",
      seats: "24 seats · Enterprise SSO",
      modules: ["Private Fund Isolation", "Locked Deck Vault", "Dedicated Processing", "Full Archive Export"],
      guardrails: [
        { label: "Access Control", value: "Enterprise SSO + role matrix" },
        { label: "AI Governance", value: "Opt-in consent + spend caps" },
        { label: "Auditability", value: "Tamper-evident files + IC log" },
      ],
    },
  },
];

export const PRICING_TIERS: PricingTier[] = [
  {
    id: "free",
    name: "Free",
    tagline: "For solo angels testing source-grounded diligence on live decks.",
    monthlyPrice: "$0",
    annualPrice: "$0",
    cadence: "forever",
    ctaLabel: "Start free workspace",
    limits: [
      { label: "Seats", value: "1 seat" },
      { label: "Evaluations", value: "10 / mo" },
      { label: "Deck vault", value: "25 MB" },
      { label: "AI cap", value: "$2 / mo" },
    ],
    features: [
      "50-page pitch deck OCR & claim ledger",
      "Fast keyword company & dossier search",
      "Private, isolated fund workspace",
      "Markdown & PDF IC memo export",
    ],
  },
  {
    id: "pro",
    name: "Pro",
    tagline: "For active solo investors and scouts running weekly diligence.",
    monthlyPrice: "$29",
    annualPrice: "$24",
    cadence: "per month",
    ctaLabel: "Request Pro preview",
    limits: [
      { label: "Seats", value: "1 seat" },
      { label: "Evaluations", value: "100 / mo" },
      { label: "Deck vault", value: "250 MB" },
      { label: "AI cap", value: "$25 / mo" },
    ],
    features: [
      "Everything in Free, plus:",
      "Grounded Investor Chat with citations",
      "Natural-language + smart semantic search",
      "5-page visual chart & table analysis",
      "Automated daily company watchlists",
    ],
  },
  {
    id: "team",
    name: "Team",
    tagline: "For multi-partner venture funds running weekly IC workflows.",
    monthlyPrice: "$99",
    annualPrice: "$79",
    cadence: "per month",
    popular: true,
    ctaLabel: "Request Team preview",
    limits: [
      { label: "Seats", value: "Up to 10 seats" },
      { label: "Evaluations", value: "500 / mo" },
      { label: "Deck vault", value: "1 GB" },
      { label: "AI cap", value: "$150 / mo" },
    ],
    features: [
      "Everything in Pro, plus:",
      "Admin, Member & Viewer role controls",
      "Conflict-safe versioned IC memos & tasks",
      "Shared Decision Lab scenarios & ratings",
      "Tracked KPIs & encrypted Slack alerts",
    ],
  },
  {
    id: "enterprise",
    name: "Enterprise",
    tagline: "For institutional funds & corporate VCs needing custom governance.",
    monthlyPrice: "Custom",
    annualPrice: "Custom",
    cadence: "annual",
    ctaLabel: "Request Enterprise",
    limits: [
      { label: "Seats", value: "Unlimited" },
      { label: "Evaluations", value: "Custom" },
      { label: "Deck vault", value: "10 GB+" },
      { label: "AI cap", value: "Custom" },
    ],
    features: [
      "Everything in Team, plus:",
      "Enterprise Single Sign-On (SSO)",
      "Dedicated processing isolation",
      "Custom retention, encrypted backups & SLA",
      "Direct onboarding & security review",
    ],
  },
];

export const PRICING_MATRIX_ROWS = [
  { category: "Intake & OCR", feature: "Pitch deck reading & OCR (up to 50 pages / 10 MB)", free: "Included", pro: "Included", team: "Included", enterprise: "Custom limits" },
  { category: "Intake & OCR", feature: "Visual slide & chart extraction", free: "—", pro: "Included", team: "Included", enterprise: "Included" },
  { category: "Intake & OCR", feature: "Signal scanners (arXiv, GitHub, Accelerators, Web)", free: "Basic", pro: "Included", team: "Included", enterprise: "Custom sources" },
  { category: "AI & Search", feature: "Source-grounded claim & contradiction verification", free: "Included", pro: "Included", team: "Included", enterprise: "Included" },
  { category: "AI & Search", feature: "Grounded Investor Chat (persisted citations only)", free: "—", pro: "Included", team: "Included", enterprise: "Included" },
  { category: "AI & Search", feature: "Natural-language filter & smart semantic search", free: "Keyword only", pro: "Included", team: "Included", enterprise: "Included" },
  { category: "IC & Collaboration", feature: "Versioned memos with conflict-safe recovery", free: "Single user", pro: "Single user", team: "Multi-partner", enterprise: "Multi-partner" },
  { category: "IC & Collaboration", feature: "Shared Decision Lab scenarios & conviction ratings", free: "Local only", pro: "Personal", team: "Team-shared", enterprise: "Team-shared" },
  { category: "IC & Collaboration", feature: "Append-only IC vote archive & ZIP/PDF/MD export", free: "Included", pro: "Included", team: "Included", enterprise: "Included" },
  { category: "Monitoring", feature: "Daily watchlists, tracked KPIs & Slack alerts", free: "—", pro: "Watchlists", team: "Full + Slack", enterprise: "Full + Slack" },
  { category: "Security & Privacy", feature: "Strict private fund isolation & locked deck vault", free: "Included", pro: "Included", team: "Included", enterprise: "Included" },
  { category: "Security & Privacy", feature: "Hard daily/monthly AI spend caps & opt-in consent", free: "Included", pro: "Included", team: "Included", enterprise: "Included" },
  { category: "Security & Privacy", feature: "Enterprise SSO & dedicated processing isolation", free: "—", pro: "—", team: "—", enterprise: "Included" },
];

export const FAQ_ITEMS = [
  {
    q: "Are our pitch decks or memos ever used to train third-party AI models?",
    a: "No. Pitch decks stay in private, locked storage accessible only via expiring access links. Any AI workflow (deck analysis, Investor Chat, or semantic search) requires explicit opt-in approval and respects your fund's daily and monthly spend caps.",
  },
  {
    q: "Does The VC Brain automatically output buy or pass investment verdicts?",
    a: "Never. The VC Brain separates evidence extraction from partner judgment. It pins every extracted claim to an exact deck page or public registry source, flags unverified claims for human follow-up, lets partners test conviction weights in Decision Lab, and records human committee votes in an append-only IC ledger.",
  },
  {
    q: "How do you keep each venture fund's deal flow completely private?",
    a: "Every fund runs inside a strictly isolated workspace boundary enforced across every company, pitch deck, note, chat thread, and committee vote. Another firm can never view, query, or cross-contaminate your research.",
  },
  {
    q: "What file limits apply to pitch deck uploads and reading?",
    a: "You can upload pitch decks up to 10 MB and 50 pages, including scanned slides and key visual charts. Every uploaded file receives a tamper-evident fingerprint so partners can always verify claims against the exact original deck.",
  },
  {
    q: "Do I need a credit card to start, and how does billing work during preview?",
    a: "No card is required. Every new fund starts on the Free tier immediately. Paid billing is currently paused during public preview — workspace administrators can submit upgrade requests for Pro, Team, or Enterprise directly inside the app.",
  },
  {
    q: "Can we export all of our fund's data or delete our workspace later?",
    a: "Yes. Administrators can export individual IC packets (Markdown, PDF, or ZIP) or trigger a complete organization archive export at any time. Scheduled workspace deletion includes an exact-name confirmation and a seven-day recovery window before permanent purge.",
  },
  {
    q: "Does a new workspace get polluted with fake sample companies?",
    a: "No. Live workspaces start completely clean with zero invented companies. Everything shown on this homepage is explicitly marked as an illustrative specimen so you can inspect the workflow before creating your private fund.",
  },
];
