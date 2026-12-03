"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { ArrowUpRight, Database, Search, ShieldCheck } from "lucide-react";

type SemanticResult = {
  entity_type: "company" | "evaluation";
  entity_id: string;
  company_id: string;
  company_name: string;
  summary: string;
  score: number;
};

type SearchResponse = {
  results: SemanticResult[];
  mode: "vector" | "lexical";
  embedding_status: string;
};

type IndexJob = {
  job_id: string;
  status: string;
  failure?: { code?: string; detail?: string } | null;
};

async function readResponse(response: Response) {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof payload.detail === "string" ? payload.detail : "The request could not be completed.";
    throw new Error(detail);
  }
  return payload;
}

function fallbackDescription(status: string) {
  switch (status) {
    case "no_indexed_rows":
      return "No summaries have been indexed for semantic ranking yet. These results use text matching. Open a company dossier to add a summary to the private index.";
    case "budget_exhausted":
      return "The workspace or platform spend cap blocked the embedding request. No embedding call was made; these results use text matching.";
    case "uncertain":
      return "The provider may have processed this request, so its estimated cost remains reserved. Results use text matching. A new semantic search is a separate request.";
    case "disabled":
      return "Vector ranking is not enabled or fully configured for this workspace. These results use text matching.";
    case "provider_unavailable":
      return "The embedding provider is unavailable. These results use text matching.";
    default:
      return "Vector ranking was unavailable, so these results use text matching.";
  }
}

export function SemanticSearchPanel({
  organizationId,
  onOpenCompany,
}: {
  organizationId: string;
  onOpenCompany: (companyId: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [response, setResponse] = useState<SearchResponse | null>(null);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!query.trim() || !acknowledged || busy) return;
    setBusy(true);
    setError("");
    setResponse(null);
    setAcknowledged(false);
    try {
      const params = new URLSearchParams({
        organizationId,
        q: query.trim(),
        limit: "20",
        use_embeddings: "true",
        external_processing_acknowledged: "true",
      });
      const result = await readResponse(await fetch(`/api/vc/api/v1/companies/semantic-search?${params}`, { cache: "no-store" }));
      setResponse(result as SearchResponse);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Semantic search is unavailable. Your query is still here.");
    } finally {
      setBusy(false);
    }
  };

  return <section className="semantic-search-panel" aria-labelledby="semantic-search-title">
    <div className="semantic-search-heading">
      <span className="semantic-search-mark"><Search size={15} /></span>
      <div>
        <span className="section-kicker">Optional · private index</span>
        <h3 id="semantic-search-title">Search by meaning</h3>
        <p>Find related company and diligence summaries even when they use different words.</p>
      </div>
    </div>
    <form className="semantic-search-form" onSubmit={(event) => void submit(event)}>
      <label className="sr-only" htmlFor="semantic-search-query">Semantic search query</label>
      <input id="semantic-search-query" value={query} onChange={(event) => setQuery(event.target.value)} maxLength={500} placeholder="e.g. grid-scale storage for remote communities" />
      <button type="submit" className="secondary-button" disabled={busy || !query.trim() || !acknowledged}>
        {busy ? "Searching…" : <><Search size={14} /> Search meaning</>}
      </button>
      <aside className="provider-disclosure semantic-provider-disclosure">
        <ShieldCheck size={16} />
        <div>
          <strong>External provider processing</strong>
          <p>The query and summaries already selected for this private index may be sent to the configured OpenAI embedding provider. Processing may happen outside this workspace’s storage region. Each search can use the organization and platform spend caps.</p>
          <label><input type="checkbox" required checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} /> I understand this query may be sent for semantic ranking.</label>
        </div>
      </aside>
    </form>
    {error && <p className="semantic-search-error" role="alert">{error} Your query is still here.</p>}
    {response && <div className={`semantic-search-response ${response.mode === "vector" ? "is-vector" : "is-lexical"}`} aria-live="polite">
      {response.mode === "vector"
        ? <p className="semantic-search-mode" role="status"><Database size={14} /> Vector ranking is active. Similarity is a retrieval signal, not an investment score.</p>
        : <p className="semantic-search-fallback" role="status">{fallbackDescription(response.embedding_status)}</p>}
      {response.results.length > 0 ? <ul className="semantic-result-list">{response.results.map((result) => <li key={`${result.entity_type}:${result.entity_id}`}>
        <div className="semantic-result-copy">
          <span>{result.entity_type === "evaluation" ? "Diligence summary" : "Company summary"}{response.mode === "vector" ? ` · similarity ${Math.round(result.score * 100)}%` : ""}</span>
          <strong>{result.company_name}</strong>
          <p>{result.summary}</p>
        </div>
        <button type="button" className="text-button" onClick={() => onOpenCompany(result.company_id)} aria-label={`Open ${result.company_name} dossier`}>
          Open dossier <ArrowUpRight size={13} />
        </button>
      </li>)}</ul> : <p className="semantic-search-empty">No matching summaries were found. You can broaden the query or add selected summaries from a company dossier.</p>}
    </div>}
  </section>;
}

export function SemanticIndexAction({
  organizationId,
  companyId,
  entityType,
  evaluationId,
  label,
}: {
  organizationId: string;
  companyId: string;
  entityType: "company" | "evaluation";
  evaluationId?: string;
  label: string;
}) {
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [job, setJob] = useState<IndexJob | null>(null);
  const idempotencyKey = useRef("");

  const refreshJob = async () => {
    if (!job?.job_id) return;
    const params = new URLSearchParams({ organizationId });
    try {
      const current = await readResponse(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(job.job_id)}?${params}`, { cache: "no-store" }));
      setJob(current as IndexJob);
      setError("");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Indexing status is unavailable. The saved job is still safe.");
    }
  };

  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return;
    let cancelled = false;
    let timer: number | undefined;
    const poll = async () => {
      const params = new URLSearchParams({ organizationId });
      try {
        const current = await readResponse(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(job.job_id)}?${params}`, { cache: "no-store" }));
        if (!cancelled) {
          setJob(current as IndexJob);
          setError("");
        }
      } catch (requestError) {
        if (!cancelled) setError(requestError instanceof Error ? requestError.message : "Indexing status is unavailable. The saved job is still safe.");
      } finally {
        if (!cancelled) timer = window.setTimeout(() => void poll(), 2500);
      }
    };
    timer = window.setTimeout(() => void poll(), 1200);
    return () => { cancelled = true; if (timer) window.clearTimeout(timer); };
  }, [job, organizationId]);

  const enqueue = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!acknowledged || busy) return;
    setBusy(true);
    setError("");
    setAcknowledged(false);
    if (!idempotencyKey.current) idempotencyKey.current = crypto.randomUUID();
    try {
      const params = new URLSearchParams({ organizationId });
      const response = await readResponse(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/semantic-index?${params}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey.current },
        body: JSON.stringify({
          entity_type: entityType,
          ...(entityType === "evaluation" && evaluationId ? { evaluation_id: evaluationId } : {}),
          external_processing_acknowledged: true,
        }),
      }));
      idempotencyKey.current = "";
      setJob({ job_id: response.job_id, status: response.status, failure: null });
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The indexing request could not be confirmed. Retry safely with the same request key.");
    } finally {
      setBusy(false);
    }
  };

  const statusCopy = job?.status === "succeeded"
    ? "This summary is available to semantic search."
    : job?.status === "awaiting_review"
      ? job.failure?.detail || "The provider or storage outcome needs review before another paid attempt."
      : job?.status === "failed"
        ? job.failure?.detail || "Indexing could not complete. Review the job before submitting another request."
        : job?.status === "running"
          ? "The worker is processing this selected summary. Progress is saved if the service restarts."
          : job?.status === "queued"
            ? "Saved to the durable queue; it will run when a worker is available."
            : "";

  return <details className="semantic-index-action">
    <summary>{label}</summary>
    <form onSubmit={(event) => void enqueue(event)}>
      <p>This sends only the selected {entityType === "company" ? "company profile summary" : "evaluation summary"} to the configured OpenAI embedding provider. It may be processed outside this workspace’s storage region and counts against spend caps. No automatic indexing or retries occur.</p>
      {!job || ["failed", "awaiting_review"].includes(job.status) ? <>
        <label><input type="checkbox" required checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} /> I understand this selected summary may be sent for indexing.</label>
        <button className="text-button" type="submit" disabled={busy || !acknowledged}>{busy ? "Queueing…" : job ? "Submit a new indexing request" : "Index this summary"}</button>
      </> : <p className="semantic-index-status" role="status">{statusCopy}{job.status === "running" || job.status === "queued" ? ` Job ${job.job_id.slice(0, 8)}.` : ""}</p>}
      {job && ["queued", "running"].includes(job.status) && <button className="text-button" type="button" onClick={() => void refreshJob()}>Refresh indexing status</button>}
      {error && <p className="semantic-search-error" role="alert">{error} {job && <button type="button" className="text-button" onClick={() => void refreshJob()}>Retry status</button>}</p>}
    </form>
  </details>;
}
