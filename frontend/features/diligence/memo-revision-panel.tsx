"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  dateLabel,
  initialMemoMarkdown,
  responseData,
  type Evaluation,
  type MemoRevision,
} from "../workspace/types";

export function MemoRevisionPanel({ evaluation, organizationId, role, onAccessRevoked }: { evaluation: Evaluation; organizationId: string; role: "admin" | "member" | "viewer" | ""; onAccessRevoked: () => void }) {
  const seededMarkdown = useMemo(() => initialMemoMarkdown(evaluation), [evaluation]);
  const [draft, setDraft] = useState(seededMarkdown);
  const [revisions, setRevisions] = useState<MemoRevision[]>([]);
  const [latestVersion, setLatestVersion] = useState(0);
  const [baseVersion, setBaseVersion] = useState(0);
  const [conflictVersion, setConflictVersion] = useState<number | null>(null);
  const [conflictReady, setConflictReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const canWrite = role === "admin" || role === "member";
  const edited = useRef(false);
  const draftValue = useRef(draft);
  const active = useRef(true);
  const accessRevoked = useRef(onAccessRevoked);
  const endpoint = `/api/vc/api/v1/evaluations/${encodeURIComponent(evaluation.evaluation_id)}/memo-revisions?organizationId=${encodeURIComponent(organizationId)}`;

  useEffect(() => { accessRevoked.current = onAccessRevoked; }, [onAccessRevoked]);

  const loadHistory = useCallback(async () => {
    const data = await responseData(await fetch(endpoint, { cache: "no-store" }));
    if (!active.current) return data;
    const history = (data.revisions ?? []) as MemoRevision[];
    const version = Number(data.latest_version ?? 0);
    setRevisions(history);
    setLatestVersion(version);
    if (!edited.current && history[0]?.content?.markdown) {
      draftValue.current = history[0].content.markdown;
      setDraft(history[0].content.markdown);
    }
    return { ...data, revisions: history, latest_version: version };
  }, [endpoint]);

  useEffect(() => {
    active.current = true;
    void loadHistory().then((data) => {
      if (!active.current) return;
      const version = Number(data.latest_version ?? 0);
      setBaseVersion(version);
    }).catch((reason) => {
      if (!active.current) return;
      const typed = reason as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") accessRevoked.current();
      setError(reason instanceof Error ? reason.message : "Memo revisions could not be loaded.");
    }).finally(() => { if (active.current) setLoading(false); });
    return () => { active.current = false; };
  }, [loadHistory]);

  const refreshHistory = async () => {
    setLoading(true); setError(""); setMessage("");
    try {
      const data = await loadHistory();
      const version = Number(data.latest_version ?? 0);
      if (version > baseVersion) { setConflictVersion(version); setConflictReady(true); }
    } catch (reason) {
      const typed = reason as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") accessRevoked.current();
      setError(reason instanceof Error ? reason.message : "Memo history could not be refreshed. Your draft is still here.");
    } finally { if (active.current) setLoading(false); }
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!canWrite || !draft.trim() || !active.current) return;
    const submitted = draft;
    edited.current = true;
    setBusy(true); setError(""); setMessage("");
    try {
      const saved = await responseData(await fetch(endpoint, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_version: baseVersion, content: { markdown: submitted } }),
      }));
      if (!active.current) return;
      setLatestVersion(saved.version);
      setBaseVersion(saved.version);
      setConflictVersion(null);
      if (draftValue.current === submitted) edited.current = false;
      setMessage(`Saved as version ${saved.version}.`);
      if (draftValue.current === submitted) {
        const savedMarkdown = saved.content?.markdown ?? submitted;
        draftValue.current = savedMarkdown;
        setDraft(savedMarkdown);
      }
      try {
        const history = await loadHistory();
        const version = Number(history.latest_version ?? saved.version);
        setLatestVersion(version); setBaseVersion(version);
      } catch (reason) {
        // The write succeeded; a failed follow-up read must not be reported as a failed save.
        const typed = reason as Error & { status?: number; code?: string };
        if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") accessRevoked.current();
        setError("The revision was saved, but its history could not be refreshed. Your draft is still here.");
      }
    } catch (reason) {
      if (!active.current) return;
      const typed = reason as Error & { status?: number; code?: string; detail?: { current_version?: number } };
      if (typed.status === 409) {
        const currentVersion = Number(typed.detail?.current_version ?? latestVersion);
        setConflictVersion(currentVersion);
        setConflictReady(false);
        setError("A teammate saved a newer version. Your draft is still here; choose how to continue.");
        try {
          const history = await loadHistory();
          const historyVersion = Number(history.latest_version ?? currentVersion);
          setConflictVersion(historyVersion);
          setConflictReady(historyVersion >= currentVersion);
        } catch {
          // Keep the original conflict and draft visible; the user can retry loading history.
        }
      } else {
        if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") accessRevoked.current();
        setError(`${reason instanceof Error ? reason.message : "The memo could not be saved."} Your draft is still here.`);
      }
    } finally { if (active.current) setBusy(false); }
  };

  const newestRevision = revisions[0];
  const chooseNewest = () => {
    if (!newestRevision) return;
    draftValue.current = newestRevision.content.markdown;
    setDraft(newestRevision.content.markdown);
    edited.current = false;
    setBaseVersion(latestVersion);
    setConflictVersion(null); setConflictReady(false); setError(""); setMessage("Using the newest saved memo revision.");
  };
  const keepDraftOnLatest = () => {
    setBaseVersion(latestVersion);
    setConflictVersion(null); setConflictReady(false); setError("");
    setMessage(`Draft kept. Saving will create version ${latestVersion + 1}.`);
  };

  return <section className="memo-revision-panel" aria-label="Versioned investment memo">
    <header><div><span className="section-kicker">Partner memo</span><h4>Memo revisions <span>v{latestVersion}</span></h4></div><button type="button" className="text-button" disabled={loading} onClick={() => void refreshHistory()}>{loading ? "Loading…" : "Refresh history"}</button></header>
    <p className="memo-revision-hint">A versioned, attributed memo for this evaluation. Saving creates a new revision for the current organization.</p>
    {!canWrite && <p className="memo-read-only">{role === "viewer" ? "Viewer access · read only" : "Checking workspace access…"}</p>}
    {canWrite ? <form className="memo-revision-form" onSubmit={(event) => void save(event)}>
      <label htmlFor={`memo-draft-${evaluation.evaluation_id}`}>Markdown draft</label>
      <textarea id={`memo-draft-${evaluation.evaluation_id}`} rows={9} maxLength={30000} value={draft} onChange={(event) => { edited.current = true; draftValue.current = event.target.value; setDraft(event.target.value); setMessage(""); }} placeholder="Write the investment memo in Markdown…" />
      <div className="memo-revision-controls"><small>{draft.length.toLocaleString()}/30,000 characters · based on v{baseVersion}</small><button className="secondary-button" disabled={busy || !draft.trim()}>{busy ? "Saving revision…" : "Save new revision"}</button></div>
    </form> : (newestRevision?.content.markdown || seededMarkdown) && <article className="memo-revision-preview"><pre>{newestRevision?.content.markdown || seededMarkdown}</pre></article>}
    {error && <p className="company-note-error" role="alert">{error} {conflictVersion === null && error.includes("still here") && <span>Your draft is preserved.</span>}</p>}
    {conflictVersion !== null && <div className="memo-conflict" role="group" aria-label="Resolve memo revision conflict"><strong>Latest revision is v{conflictVersion}</strong><p>Compare both versions before choosing. Your draft remains editable until you make a choice.</p>{conflictReady && <div className="memo-conflict-comparison" aria-label="Compare your memo draft with the latest saved revision"><article><h5>Your draft</h5><pre>{draft || "(empty draft)"}</pre></article><article><h5>Latest saved version v{latestVersion}</h5><pre>{newestRevision?.content.markdown || "No saved memo content is available."}</pre></article></div>}{!conflictReady && <small>Load the latest revision history before resolving this conflict.</small>}<div><button type="button" className="secondary-button" disabled={!conflictReady || !newestRevision} onClick={chooseNewest}>Use newest revision</button><button type="button" className="primary-button" disabled={!conflictReady} onClick={keepDraftOnLatest}>Keep my draft on latest</button><button type="button" className="text-button" disabled={loading} onClick={() => void refreshHistory()}>Refresh latest</button></div></div>}
    {message && <p className="company-note-message" role="status">{message}</p>}
    <div className="memo-revision-history" aria-label="Revision history"><h5>Revision history <span>{revisions.length}</span></h5>{loading && revisions.length === 0 ? <p role="status">Loading memo history…</p> : revisions.length ? revisions.map((revision) => <article key={revision.version}><div><strong>Version {revision.version}</strong><small>{revision.author_id.replace(/^user:/, "") || "Team member"} · {dateLabel(revision.created_at)}</small></div>{revision.version === latestVersion && <span className="memo-latest-badge">Latest</span>}</article>) : <p>No saved revisions yet. The evaluation memo is loaded as your starting draft.</p>}</div>
  </section>;
}
