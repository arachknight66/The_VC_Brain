"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { CircleHelp, Search, X } from "lucide-react";
import styles from "./field-guide.module.css";

type GuideEntry = {
  id: string;
  category: string;
  title: string;
  summary: string;
  detail: string[];
  keywords: string;
};

const GUIDE: GuideEntry[] = [
  {
    id: "add-company", category: "Sourcing", title: "Start a company record",
    summary: "Turn a name, deck, or research note into a private diligence trail.",
    detail: [
      "Choose Add a company and enter the name plus any context you already have. You can add a PDF, text, or Markdown file, or paste deck text.",
      "If the name resembles an existing company, compare the suggestions before deciding whether to attach the material or create a separate record.",
      "The intake starts a versioned evaluation. Your source material remains attached to this organization.",
    ],
    keywords: "intake upload pitch deck founder create record duplicate alias",
  },
  {
    id: "search", category: "Sourcing", title: "Find companies and save a search",
    summary: "Use name, sector, and stage filters; save repeatable discovery queries.",
    detail: [
      "Search by company name, then narrow the list with sector and stage. The map is optional and uses the same search results.",
      "Name a useful query and save it under Reusable signal filters. Applying it restores its query and filters.",
      "A search returning no matches is different from a source outage. Outages are shown with retry guidance and do not erase the last saved research.",
    ],
    keywords: "filter list map search results saved reusable",
  },
  {
    id: "evidence", category: "Diligence", title: "Read a finding’s evidence",
    summary: "Follow claims to the observation, source date, and confidence behind them.",
    detail: [
      "A founder statement is an assertion. A retrieved source is an observation. An inferred association is a hypothesis until a reviewer checks it.",
      "Verified findings link to stored evidence and an excerpt. Open the source trail to review its date and context; stale or conflicting evidence needs a human decision.",
      "Model confidence describes the model’s certainty. It is separate from evidence quality and from the team’s investment conviction.",
    ],
    keywords: "claims sources verified observed asserted inferred confidence citations",
  },
  {
    id: "partial-results", category: "Recovery", title: "Recover from a source outage",
    summary: "Keep completed work and retry only the stages that need attention.",
    detail: [
      "A partial result keeps successful stages and shows which sources were unavailable. An empty search means the available sources returned no matches.",
      "Open the job status to see the failed stage and available recovery actions. Retry only after reviewing any uncertain provider-spend notice.",
      "If the browser disconnects or the service sleeps, the job remains in the organization. Reopen the workspace to restore its status.",
    ],
    keywords: "outage offline disconnected retry partial job failure recovery budget spend",
  },
  {
    id: "decision-lab", category: "Decision", title: "Use the Decision Lab",
    summary: "Explore a ranking by adjusting assumptions without changing the IC record.",
    detail: [
      "The lab ranks the selected companies using visible conviction and evidence weights. Open a result’s explanation to see how the assumptions affect it.",
      "An insufficient-data state means there is not enough comparable information to rank responsibly. Add evidence or adjust the cohort.",
      "A scenario is an exploration. Record a partner decision separately in the company dossier when the team reaches an IC outcome.",
    ],
    keywords: "ranking scenario assumptions partner decision investment committee IC",
  },
  {
    id: "team-review", category: "Team", title: "Work with your investment team",
    summary: "Use notes, tasks, ratings, and pipeline stages to make review visible.",
    detail: [
      "Notes preserve authorship. Tasks have an owner, due date, status, and version. Ratings capture each teammate’s current conviction.",
      "Members can collaborate on diligence. Viewers can read shared research but cannot change it. Organization admins manage membership and settings.",
      "When an edit conflicts with a newer version, your draft stays available. Review the latest version before applying the change again.",
    ],
    keywords: "notes tasks ratings member viewer admin roles conflict draft",
  },
  {
    id: "privacy", category: "Privacy", title: "Understand external processing",
    summary: "Know what may leave this workspace before sending information to a provider.",
    detail: [
      "Live search, evaluation, and optional semantic ranking may send selected company details, source excerpts, or summaries to configured providers.",
      "The product asks for acknowledgment before provider-backed work and labels semantic indexing separately. Provider processing may occur outside the workspace storage region.",
      "Decks and private records are organization-scoped. Only admins can change invitations, budgets, integrations, or deletion settings.",
    ],
    keywords: "privacy external providers AI processing region data budget disclosure",
  },
];

function canType(target: EventTarget | null) {
  return target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
}

export function FieldGuide() {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState(GUIDE[0].id);

  const matches = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    if (!normalized) return GUIDE;
    return GUIDE.filter((entry) => `${entry.category} ${entry.title} ${entry.summary} ${entry.detail.join(" ")} ${entry.keywords}`.toLocaleLowerCase().includes(normalized));
  }, [query]);
  const selected = matches.find((entry) => entry.id === selectedId) ?? matches[0] ?? null;

  const open = () => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    setQuery("");
    if (!dialog.open) dialog.showModal();
    window.requestAnimationFrame(() => searchRef.current?.focus());
  };
  const close = () => dialogRef.current?.close();

  useEffect(() => {
    const onShortcut = (event: KeyboardEvent) => {
      if (canType(event.target)) return;
      if ((event.key === "/" && (event.metaKey || event.ctrlKey)) || event.key === "?") {
        event.preventDefault();
        if (!dialogRef.current?.open) triggerRef.current?.click();
      }
    };
    window.addEventListener("keydown", onShortcut);
    return () => window.removeEventListener("keydown", onShortcut);
  }, []);

  return <>
    <button ref={triggerRef} className={`sidebar-nav-button ${styles.trigger}`} type="button" onClick={open} aria-haspopup="dialog" aria-controls="vc-field-guide">
      <CircleHelp size={16} strokeWidth={1.5} /> <span>Field guide</span>
    </button>
    <dialog
      ref={dialogRef}
      id="vc-field-guide"
      className={styles.dialog}
      aria-labelledby="vc-field-guide-title"
      onClose={() => triggerRef.current?.focus({ preventScroll: true })}
      onClick={(event) => { if (event.target === event.currentTarget) close(); }}
    >
      <header className={styles.header}>
        <div className={styles.brandMark} aria-hidden="true"><Search size={16} strokeWidth={1.5} /></div>
        <div className={styles.heading}>
          <h2 id="vc-field-guide-title">Field guide</h2>
          <p>Find your next step in the research trail</p>
        </div>
        <button className={styles.close} type="button" onClick={close} aria-label="Close field guide"><X size={16} strokeWidth={1.5} /></button>
      </header>
      <div className={styles.searchRow}>
        <Search size={16} strokeWidth={1.5} aria-hidden="true" />
        <input ref={searchRef} type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search sourcing, evidence, recovery" aria-label="Search the field guide" />
        <kbd>Ctrl / ⌘ /</kbd>
      </div>
      <div className={styles.body}>
        <nav className={styles.results} aria-label="Field guide topics">
          <p className={styles.resultCount}>{matches.length} {matches.length === 1 ? "topic" : "topics"}</p>
          {matches.map((entry) => <button key={entry.id} className={`${styles.result}${selected?.id === entry.id ? ` ${styles.selected}` : ""}`} type="button" aria-current={selected?.id === entry.id ? "true" : undefined} onClick={() => setSelectedId(entry.id)}>
            <span className={styles.category}>{entry.category}</span>
            <strong>{entry.title}</strong>
            <small>{entry.summary}</small>
          </button>)}
          {matches.length === 0 && <p className={styles.noResults}>No guide topics match that search. Try “evidence,” “team,” or “recovery.”</p>}
        </nav>
        <article className={styles.article} aria-live="polite">
          {selected ? <>
            <span className={styles.articleCategory}>{selected.category}</span>
            <h3>{selected.title}</h3>
            <p className={styles.lede}>{selected.summary}</p>
            <div className={styles.steps}>{selected.detail.map((paragraph, index) => <p key={`${selected.id}:${index}`}>{paragraph}</p>)}</div>
          </> : <div className={styles.emptyGuide}><Search size={21} /><h3>No matches yet</h3><p>Try another phrase or browse all guide topics.</p><button type="button" onClick={() => setQuery("")}>Show all topics</button></div>}
        </article>
      </div>
      <footer className={styles.footer}>
        <span>Built for the whole investment team.</span>
        <span className={styles.shortcut}><kbd>Esc</kbd> close · <kbd>?</kbd> open</span>
      </footer>
    </dialog>
  </>;
}
