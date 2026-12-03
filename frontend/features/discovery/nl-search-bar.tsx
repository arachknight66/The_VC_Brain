"use client";

import { type FormEvent, useState } from "react";
import { SlidersHorizontal } from "lucide-react";
import { responseData } from "../workspace/types";
import styles from "./nl-search-bar.module.css";

type ParsedFilters = {
  sector: string | null;
  geography: string | null;
  stage: string | null;
  pipeline_stage: string | null;
  keywords: string[];
};

type NlResult = {
  company_id: string;
  name: string;
  sector: string | null;
  stage: string | null;
  geography: string | null;
};

export function NlSearchBar({
  organizationId,
  onOpenCompany,
}: {
  organizationId: string;
  onOpenCompany: (companyId: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [useAi, setUseAi] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [filters, setFilters] = useState<ParsedFilters | null>(null);
  const [results, setResults] = useState<NlResult[] | null>(null);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    setError("");
    try {
      const params = new URLSearchParams({
        organizationId,
        q: query.trim(),
        use_ai_filters: String(useAi),
        external_processing_acknowledged: String(useAi && acknowledged),
      });
      const data = (await responseData(
        await fetch(`/api/vc/api/v1/companies/nl-search?${params.toString()}`, { cache: "no-store" }),
      )) as { status: string; parsed_filters: ParsedFilters; results: NlResult[] };
      setStatus(data.status);
      setFilters(data.parsed_filters);
      setResults(data.results);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Natural-language search failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className={styles.panel}>
      <summary className={styles.summary}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <SlidersHorizontal size={16} strokeWidth={1.5} />
          Natural-language filter search
        </span>
        <small>Compound queries</small>
      </summary>
      <div className={styles.body}>
        <form className={styles.row} onSubmit={(event) => void submit(event)}>
          <input
            value={query}
            maxLength={400}
            onChange={(event) => setQuery(event.target.value)}
            aria-label="Natural-language company query"
            placeholder="e.g. Berlin AI seed startups in diligence"
          />
          <button
            type="submit"
            className="secondary-button"
            disabled={busy || !query.trim() || (useAi && !acknowledged)}
          >
            {busy ? "Searching…" : "Run query"}
          </button>
        </form>

        <label className={styles.disclosure}>
          <input
            type="checkbox"
            checked={useAi}
            onChange={(event) => {
              setUseAi(event.target.checked);
              if (!event.target.checked) setAcknowledged(false);
            }}
          />
          <span>Use AI to extract structured filters (otherwise uses lexical keyword search)</span>
        </label>

        {useAi && (
          <label className={styles.disclosure}>
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(event) => setAcknowledged(event.target.checked)}
            />
            <span>I understand this query text may be sent to the configured AI provider for filter parsing.</span>
          </label>
        )}

        {error && <p className="company-note-error" role="alert">{error}</p>}

        {filters && (
          <div className={styles.chips} aria-label="Extracted search filters">
            <span className={styles.chip}>
              Mode: {status === "ai_parsed" ? "AI filters" : status === "lexical_fallback" ? "Lexical fallback" : "Lexical"}
            </span>
            {filters.sector && <span className={styles.chip}>Sector: {filters.sector}</span>}
            {filters.stage && <span className={styles.chip}>Stage: {filters.stage}</span>}
            {filters.geography && <span className={styles.chip}>Geo: {filters.geography}</span>}
            {filters.pipeline_stage && <span className={styles.chip}>Pipeline: {filters.pipeline_stage}</span>}
            {filters.keywords.map((kw) => (
              <span key={kw} className={styles.chip}>Keyword: {kw}</span>
            ))}
          </div>
        )}

        {results && (
          results.length === 0 ? (
            <p className="saved-search-empty">No tenant companies matched those filters.</p>
          ) : (
            <ul className={styles.resultList}>
              {results.map((item) => (
                <li key={item.company_id} className={styles.resultItem}>
                  <span>
                    <strong>{item.name}</strong>
                    <small style={{ display: "block" }}>
                      {[item.sector, item.stage, item.geography].filter(Boolean).join(" · ") || "Company profile"}
                    </small>
                  </span>
                  <button type="button" className="text-button" onClick={() => onOpenCompany(item.company_id)}>
                    Open dossier
                  </button>
                </li>
              ))}
            </ul>
          )
        )}
      </div>
    </details>
  );
}
