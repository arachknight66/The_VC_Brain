"use client";

import { type FormEvent, useState } from "react";

export type CompanyRating = { rating_id: string; rater_user_id: string; rater_name: string; rater_email: string; score: number; rationale: string; version: number; updated_at: string };

async function responseData(response: Response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const message = typeof detail === "string" ? detail : detail?.message || data.error || `Request failed (${response.status})`;
    if ((data.error === "organization_deletion_pending" || detail?.code === "organization_deletion_pending") && typeof window !== "undefined") {
      const requestUrl = new URL(response.url || window.location.href, window.location.href);
      const organizationId = requestUrl.searchParams.get("organizationId");
      if (organizationId) window.dispatchEvent(new CustomEvent("vc-brain:organization-deletion-pending", { detail: { organizationId } }));
    }
    throw Object.assign(new Error(message), { status: response.status, detail, code: data.error || detail?.code });
  }
  return data;
}

function dateLabel(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

export default function CompanyRatingPanel({ companyId, organizationId, currentUserEmail, role, ratings, isOrganizationActive, onSaved, onAccessRevoked }: {
  companyId: string;
  organizationId: string;
  currentUserEmail: string;
  role: "admin" | "member" | "viewer" | "";
  ratings: CompanyRating[];
  isOrganizationActive: () => boolean;
  onSaved: (rating: CompanyRating) => void;
  onAccessRevoked: () => void;
}) {
  const ownRating = ratings.find((rating) => rating.rater_email.toLowerCase() === currentUserEmail.toLowerCase());
  const [score, setScore] = useState(ownRating ? String(ownRating.score) : "");
  const [rationale, setRationale] = useState(ownRating?.rationale || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [expectedVersionOverride, setExpectedVersionOverride] = useState<number | null>(null);
  const average = ratings.length ? ratings.reduce((sum, rating) => sum + rating.score, 0) / ratings.length : null;

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (role === "viewer" || !score) return;
    setBusy(true);
    setError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/rating?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_version: expectedVersionOverride ?? ownRating?.version ?? 0, score: Number(score), rationale }),
      }));
      if (!isOrganizationActive()) return;
      onSaved(data.rating as CompanyRating);
      setExpectedVersionOverride(null);
    } catch (requestError) {
      if (!isOrganizationActive()) return;
      const typed = requestError as Error & { status?: number; detail?: unknown };
      if (typed.status === 401 || typed.status === 403) {
        onAccessRevoked();
        return;
      }
      if (typed.status === 409) {
        const detail = typed.detail as { current_version?: number } | undefined;
        if (typeof detail?.current_version === "number") setExpectedVersionOverride(detail.current_version);
        setError(`${requestError instanceof Error ? requestError.message : "Your rating changed in another session."} Review your draft and save again to apply it to the latest version.`);
        return;
      }
      setError(requestError instanceof Error ? requestError.message : "Your rating could not be saved. The draft is still here.");
    } finally {
      if (isOrganizationActive()) setBusy(false);
    }
  };

  return <section className="company-rating-panel" aria-label="Team conviction ratings">
    <header><div><span className="section-kicker">Human signal</span><h4>Team conviction <span>{ratings.length ? `${ratings.length} rating${ratings.length === 1 ? "" : "s"}` : "No ratings"}</span></h4></div><strong>{average === null ? "—" : `${average.toFixed(1)} / 5`}</strong></header>
    {ratings.map((rating) => <article className="company-rating-row" key={rating.rating_id}><div><strong>{rating.rater_name}</strong><small>{rating.score}/5 · {dateLabel(rating.updated_at)} · v{rating.version}</small></div>{rating.rationale && <p>{rating.rationale}</p>}</article>)}
    {role !== "viewer" ? <form className="company-rating-form" onSubmit={(event) => void save(event)}><label>My rating<select required value={score} onChange={(event) => setScore(event.target.value)}><option value="">Choose conviction</option><option value="1">1 — Low conviction</option><option value="2">2 — Cautious</option><option value="3">3 — Mixed</option><option value="4">4 — Strong</option><option value="5">5 — Highest conviction</option></select></label><label><span className="label-inline">Rationale <small>optional</small></span><textarea rows={2} maxLength={3000} value={rationale} onChange={(event) => setRationale(event.target.value)} placeholder="What is driving this view?" /></label><button className="secondary-button" disabled={busy || !score}>{busy ? "Saving rating…" : expectedVersionOverride !== null ? "Apply my draft to latest version" : ownRating ? "Update my rating" : "Add my rating"}</button>{error && <p className="company-note-error" role="alert">{error}</p>}</form> : <p className="company-notes-empty">Viewer access is read-only. Team ratings remain visible.</p>}
  </section>;
}
