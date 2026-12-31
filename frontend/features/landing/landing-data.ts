export type SpecimenClaim = {
  id: string;
  claim: string;
  page: number;
  pageTitle: string;
  /** The deck page, split so the passage the claim rests on can be marked. */
  passage: { before: string; marked: string; after: string };
  figure: { label: string; value: string }[];
  checked: string;
  finding: string;
  tone: "good" | "caution";
  next: string;
};

/** An invented company. Everything that shows it is labelled as illustrative. */
export const SPECIMEN_CLAIMS: SpecimenClaim[] = [
  {
    id: "contracts",
    claim: "42 municipal substations are under contract, on 18-month minimum terms.",
    page: 7,
    pageTitle: "Contracted municipal substations",
    passage: {
      before: "Our telemetry nodes are ",
      marked: "deployed across 42 municipal substations in Bavaria, Baden-Württemberg and Tyrol, with 18-month contracted terms",
      after: ", and no unplanned grid downtime to date.",
    },
    figure: [{ label: "Bavaria", value: "19" }, { label: "Baden-Württemberg", value: "14" }, { label: "Tyrol", value: "9" }],
    checked: "GridTech Procurement Registry, October 2026",
    finding: "Supported",
    tone: "good",
    next: "The registry lists the same 42 sites.",
  },
  {
    id: "payback",
    claim: "Field hardware pays for itself in 14 months.",
    page: 11,
    pageTitle: "Hardware unit economics",
    passage: {
      before: "Including current transformers, enclosure and calibration labour, ",
      marked: "estimated field hardware payback reaches 14 months",
      after: " at current installation volumes.",
    },
    figure: [{ label: "Hardware", value: "€3,100" }, { label: "Installation", value: "€1,450" }, { label: "Saving a month", value: "€325" }],
    checked: "This deck only. No invoice or bill of materials on file.",
    finding: "Not verified",
    tone: "caution",
    next: "Ask the CFO for the Q3 bill of materials.",
  },
];

export type PricingTier = {
  id: "free" | "pro" | "team" | "enterprise";
  name: string;
  tagline: string;
  price: string;
  priceNote: string;
  seats: string;
  evaluations: string;
  storage: string;
  aiCap: string;
  ctaLabel: string;
};

export const PRICING_TIERS: PricingTier[] = [
  { id: "free", name: "Free", tagline: "Try it on a live deck", price: "$0", priceNote: "No card needed", seats: "1", evaluations: "10", storage: "25 MB", aiCap: "$2", ctaLabel: "Start free" },
  { id: "pro", name: "Pro", tagline: "One investor, weekly diligence", price: "$29", priceNote: "a month, or $24 billed yearly", seats: "1", evaluations: "100", storage: "250 MB", aiCap: "$25", ctaLabel: "Request Pro" },
  { id: "team", name: "Team", tagline: "Partners sharing one record", price: "$99", priceNote: "a month, or $79 billed yearly", seats: "Up to 10", evaluations: "500", storage: "1 GB", aiCap: "$150", ctaLabel: "Request Team" },
  { id: "enterprise", name: "Enterprise", tagline: "Single sign-on and your own limits", price: "Custom", priceNote: "yearly agreement", seats: "Unlimited", evaluations: "Custom", storage: "10 GB or more", aiCap: "Custom", ctaLabel: "Request Enterprise" },
];

export const FAQ_ITEMS = [
  {
    q: "Does it tell us whether to invest?",
    a: "No. It shows what a founder claimed, what the sources say and what is still open. Your partners record the decision themselves, and that record can’t be edited afterwards.",
  },
  {
    q: "Who sees our decks?",
    a: "Your workspace. Decks sit in private storage and open through links that expire. If you turn on AI, deck text is sent to the AI provider for that evaluation, and you are asked to acknowledge this first.",
  },
  {
    q: "What can we upload?",
    a: "PDF, plain text or Markdown, up to 10 MB and 50 PDF pages. Scanned slides can be read too.",
  },
  {
    q: "What happens to AI spending?",
    a: "AI is off in a new workspace. An administrator sets a daily and a monthly limit, and evaluations stop when a limit is reached.",
  },
  {
    q: "Can we take our data out?",
    a: "Yes. An administrator can export the whole workspace as a ZIP file at any time, and can delete it. Deletion can be undone for seven days.",
  },
  {
    q: "Will there be sample companies in our workspace?",
    a: "No. A new workspace is empty. The company on this page is invented to show how a record reads.",
  },
];
