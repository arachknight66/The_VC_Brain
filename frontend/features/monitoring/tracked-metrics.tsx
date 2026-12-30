"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";

export type MetricEvidence = {
  evidence_id: string;
  source_name: string;
  source_url: string | null;
  excerpt: string;
  provenance: string;
  observed_at: string;
};

type MetricObservation = {
  observation_id: string;
  value: number | string;
  observed_on: string;
  evidence_id: string;
  supporting_excerpt: string;
  submitted_by: string;
  submitter_name: string;
  review_status: "pending" | "accepted" | "rejected";
  reviewed_by: string | null;
  reviewer_name: string;
  reviewed_at: string | null;
  review_note: string;
  threshold_crossed: boolean;
  previous_value: number | string | null;
  source_name: string;
  source_url: string | null;
  provenance: string;
};

type TrackedMetric = {
  metric_id: string;
  name: string;
  unit: string;
  threshold_direction: "above" | "below";
  threshold_value: number | string;
  active: boolean;
  version: number;
  observations: MetricObservation[];
};

async function responseData(response: Response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    throw Object.assign(new Error(typeof detail === "string" ? detail : detail?.message || data.error || `Request failed (${response.status})`), {
      status: response.status, detail, code: data.error || detail?.code,
    });
  }
  return data;
}

function plainNumber(value: number | string | null) {
  const text = String(value ?? "");
  return text.includes(".") ? text.replace(/\.?0+$/, "") : text;
}

function dateLabel(value: string) {
  const date = new Date(`${value.slice(0, 10)}T12:00:00`);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

function provenanceLabel(value: string) {
  return value.replaceAll("_", " ");
}

function accessFailure(error: unknown, onAccessRevoked: () => void) {
  const typed = error as Error & { status?: number };
  if (typed.status === 401 || typed.status === 403) {
    onAccessRevoked();
    return true;
  }
  return false;
}

export function TrackedMetrics({ companyId, organizationId, role, evidence, isOrganizationActive, onAccessRevoked }: {
  companyId: string;
  organizationId: string;
  role: "admin" | "member" | "viewer" | "";
  evidence: MetricEvidence[];
  isOrganizationActive: () => boolean;
  onAccessRevoked: () => void;
}) {
  const [metrics, setMetrics] = useState<TrackedMetric[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [metricName, setMetricName] = useState("");
  const [unit, setUnit] = useState("");
  const [direction, setDirection] = useState<"above" | "below">("above");
  const [threshold, setThreshold] = useState("");
  const [selectedMetric, setSelectedMetric] = useState("");
  const [value, setValue] = useState("");
  const [observedOn, setObservedOn] = useState(() => new Date().toISOString().slice(0, 10));
  const [evidenceId, setEvidenceId] = useState("");
  const [excerpt, setExcerpt] = useState("");
  const [observationRequestKey, setObservationRequestKey] = useState("");
  const [reviewNotes, setReviewNotes] = useState<Record<string, string>>({});
  const selectedEvidence = useMemo(() => evidence.find((item) => item.evidence_id === evidenceId), [evidence, evidenceId]);

  const endpoint = `/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/tracked-metrics?organizationId=${encodeURIComponent(organizationId)}`;
  const fetchMetrics = useCallback(async () => {
    try {
      const data = await responseData(await fetch(endpoint));
      if (isOrganizationActive()) { setMetrics(data.tracked_metrics || []); setError(""); }
    } catch (requestError) {
      if (!isOrganizationActive()) return;
      if (accessFailure(requestError, onAccessRevoked)) return;
      setError(requestError instanceof Error ? requestError.message : "Tracked metrics could not be loaded.");
    } finally {
      if (isOrganizationActive()) setLoading(false);
    }
  }, [endpoint, isOrganizationActive, onAccessRevoked]);

  const reload = useCallback(async () => {
    setLoading(true);
    setError("");
    await fetchMetrics();
  }, [fetchMetrics]);

  useEffect(() => {
    const timer = window.setTimeout(() => { void fetchMetrics(); }, 0);
    return () => window.clearTimeout(timer);
  }, [fetchMetrics]);

  const createMetric = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (role === "viewer" || !metricName.trim() || !unit.trim() || !threshold) return;
    setBusy(true); setError(""); setMessage("");
    try {
      await responseData(await fetch(endpoint, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: metricName.trim(), unit: unit.trim(), threshold_direction: direction, threshold_value: threshold }),
      }));
      if (!isOrganizationActive()) return;
      setMetricName(""); setUnit(""); setThreshold("");
      setMessage("Metric added. Its first accepted observation will establish the baseline; alerts need a later threshold crossing.");
      await reload();
    } catch (requestError) {
      if (!isOrganizationActive()) return;
      if (accessFailure(requestError, onAccessRevoked)) return;
      setError(requestError instanceof Error ? requestError.message : "Metric could not be saved. Your draft is still here.");
    } finally { if (isOrganizationActive()) setBusy(false); }
  };

  const submitObservation = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (role === "viewer" || !selectedMetric || !evidenceId || !value || !excerpt.trim()) return;
    setBusy(true); setError(""); setMessage("");
    const idempotencyKey = observationRequestKey || crypto.randomUUID();
    if (!observationRequestKey) setObservationRequestKey(idempotencyKey);
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/tracked-metrics/${encodeURIComponent(selectedMetric)}/observations?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
        body: JSON.stringify({ value, observed_on: observedOn, evidence_id: evidenceId, supporting_excerpt: excerpt.trim() }),
      }));
      if (!isOrganizationActive()) return;
      setValue(""); setExcerpt("");
      setObservationRequestKey("");
      setMessage(data.replayed ? "That observation was already saved." : "Observation saved for human review. It is not counted toward alerts until accepted.");
      await reload();
    } catch (requestError) {
      if (!isOrganizationActive()) return;
      if (accessFailure(requestError, onAccessRevoked)) return;
      setError(requestError instanceof Error ? requestError.message : "Observation could not be saved. Your draft is still here.");
    } finally { if (isOrganizationActive()) setBusy(false); }
  };

  const reviewObservation = async (metric: TrackedMetric, observation: MetricObservation, status: "accepted" | "rejected") => {
    setBusy(true); setError(""); setMessage("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/tracked-metrics/${encodeURIComponent(metric.metric_id)}/observations/${encodeURIComponent(observation.observation_id)}/review?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, note: reviewNotes[observation.observation_id] || "" }),
      }));
      if (!isOrganizationActive()) return;
      setReviewNotes((current) => {
        const next = { ...current };
        delete next[observation.observation_id];
        return next;
      });
      setMessage(data.threshold_crossed ? "Accepted observation crossed the configured threshold. Review the before/after evidence below." : `Observation ${status}.`);
      await reload();
    } catch (requestError) {
      if (!isOrganizationActive()) return;
      if (accessFailure(requestError, onAccessRevoked)) return;
      setError(requestError instanceof Error ? requestError.message : "Review did not save. Reload before retrying.");
    } finally { if (isOrganizationActive()) setBusy(false); }
  };

  return <section className="tracked-metrics" aria-label="Tracked company metrics">
    <header><div><h3>Tracked metrics <span>{metrics.length}</span></h3></div><small>Threshold crossings prompt review; they do not prove momentum.</small></header>
    {error && <p className="company-note-error" role="alert">{error} Drafts stay in place.</p>}
    {message && <p className="company-note-message" role="status">{message}</p>}
    {loading ? <p className="company-notes-empty" role="status">Loading metric history…</p> : !metrics.length ? <p className="company-notes-empty">No metrics tracked yet. Add a threshold for a figure your team wants to revisit.</p> : metrics.map((metric) => {
      const latestAccepted = metric.observations.find((item) => item.review_status === "accepted");
      return <article className="tracked-metric-card" key={metric.metric_id}>
        <div className="tracked-metric-heading"><div><strong>{metric.name}</strong><small>{metric.threshold_direction === "above" ? "Alert when rising above" : "Alert when falling below"} {plainNumber(metric.threshold_value)} {metric.unit}</small></div><b>{latestAccepted ? `${plainNumber(latestAccepted.value)} ${metric.unit}` : "No accepted value"}</b></div>
        {metric.observations.map((observation) => <div className={`metric-observation ${observation.review_status}`} key={observation.observation_id}>
          <div><strong>{plainNumber(observation.value)} {metric.unit}</strong><span>{dateLabel(observation.observed_on)} · {provenanceLabel(observation.provenance)} · {observation.review_status}</span></div>
          {observation.threshold_crossed && <p className="metric-crossing">Threshold crossed · {plainNumber(observation.previous_value)} → {plainNumber(observation.value)} {metric.unit} · review the evidence trail</p>}
          <blockquote>{observation.supporting_excerpt}</blockquote>
          <small>{observation.review_status === "pending" ? `Submitted by ${observation.submitter_name}` : observation.review_status === "accepted" ? `Reviewed by ${observation.reviewer_name} · ${dateLabel(observation.reviewed_at || observation.observed_on)}` : `Rejected by ${observation.reviewer_name}`}{observation.review_note ? ` · ${observation.review_note}` : ""}</small>
          {observation.source_url && <a href={observation.source_url} target="_blank" rel="noreferrer">{observation.source_name}</a>}
          {role !== "viewer" && observation.review_status === "pending" && <div className="metric-review-actions"><label>Review note (optional)<textarea rows={2} maxLength={1000} value={reviewNotes[observation.observation_id] || ""} onChange={(event) => setReviewNotes((current) => ({ ...current, [observation.observation_id]: event.target.value }))} /></label><div><button className="secondary-button" type="button" disabled={busy} onClick={() => void reviewObservation(metric, observation, "accepted")}>Accept observation</button><button className="text-button" type="button" disabled={busy} onClick={() => void reviewObservation(metric, observation, "rejected")}>Reject</button></div></div>}
        </div>)}
      </article>;
    })}
    {role !== "viewer" && <div className="tracked-metric-forms">
      <form className="company-task-form" onSubmit={(event) => void createMetric(event)}>
        <strong>Add a threshold to monitor</strong>
        <label>Metric name<input required maxLength={120} value={metricName} onChange={(event) => setMetricName(event.target.value)} placeholder="Monthly recurring revenue" /></label>
        <div className="tracked-metric-form-row"><label>Unit<input required maxLength={32} value={unit} onChange={(event) => setUnit(event.target.value)} placeholder="USD / month" /></label><label>Direction<select value={direction} onChange={(event) => setDirection(event.target.value as "above" | "below")}><option value="above">Rising above</option><option value="below">Falling below</option></select></label><label>Threshold<input required type="number" step="any" value={threshold} onChange={(event) => setThreshold(event.target.value)} /></label></div>
        <button className="secondary-button" disabled={busy || !metricName.trim() || !unit.trim() || !threshold}>{busy ? "Saving…" : "Add tracked metric"}</button>
      </form>
      <form className="company-task-form" onSubmit={(event) => void submitObservation(event)}>
        <strong>Record an evidence-linked value</strong>
        {!metrics.length && <p className="company-notes-empty">Add a metric before recording its first value.</p>}
        <label>Metric<select required value={selectedMetric} onChange={(event) => setSelectedMetric(event.target.value)}><option value="">Choose a tracked metric</option>{metrics.filter((metric) => metric.active).map((metric) => <option key={metric.metric_id} value={metric.metric_id}>{metric.name} · {metric.unit}</option>)}</select></label>
        <div className="tracked-metric-form-row"><label>Value<input required type="number" step="any" value={value} onChange={(event) => { setValue(event.target.value); setObservationRequestKey(""); }} /></label><label>Observed on<input required type="date" value={observedOn} onChange={(event) => { setObservedOn(event.target.value); setObservationRequestKey(""); }} /></label></div>
        <label>Stored evidence<select required value={evidenceId} onChange={(event) => { const next = evidence.find((item) => item.evidence_id === event.target.value); setEvidenceId(event.target.value); setExcerpt(next?.excerpt || ""); setObservationRequestKey(""); }}><option value="">Choose company evidence</option>{evidence.map((item) => <option key={item.evidence_id} value={item.evidence_id}>{item.source_name} · {provenanceLabel(item.provenance)}</option>)}</select></label>
        {selectedEvidence && <label>Exact supporting excerpt<textarea required rows={3} maxLength={4000} value={excerpt} onChange={(event) => { setExcerpt(event.target.value); setObservationRequestKey(""); }} /><small>{provenanceLabel(selectedEvidence.provenance)} · must contain the recorded value</small></label>}
        {!evidence.length && <p className="company-notes-empty">Add company evidence before recording a metric. Founder assertions remain labeled as assertions.</p>}
        <button className="secondary-button" disabled={busy || !metrics.length || !evidence.length || !selectedMetric || !value || !evidenceId || !excerpt.trim()}>{busy ? "Saving…" : "Submit for review"}</button>
      </form>
    </div>}
    {role === "viewer" && <p className="company-notes-empty">Viewer access is read-only. Metric history and evidence remain visible.</p>}
  </section>;
}
