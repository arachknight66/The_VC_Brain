"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Download, ShieldCheck } from "lucide-react";
import {
  closeOtherHeaderPopovers,
  responseData,
  type Organization,
  type OrganizationDeletion,
  type OrganizationExportJob,
} from "../workspace/types";

export function ProductOrganizationLifecycle({ organization, onPendingChange }: { organization: Organization; onPendingChange: (organizationId: string, lifecycle: Pick<Organization, "deletion_status" | "purge_after">) => void }) {
  const [state, setState] = useState<OrganizationDeletion | null>(null);
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const query = `?organizationId=${encodeURIComponent(organization.id)}`;

  const refresh = useCallback(async () => {
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/organization${query}`, { cache: "no-store" }));
      const lifecycle: OrganizationDeletion = { deleted_at: data.deleted_at ?? null, purge_after: data.purge_after ?? null, deletion_status: data.deletion_status ?? "active", purge_job: data.purge_job ?? null };
      setState(lifecycle);
      onPendingChange(organization.id, lifecycle);
      setError("");
    } catch (requestError) {
      const typed = requestError as Error & { status?: number; code?: string };
      if (typed.status === 423 || typed.code === "organization_deletion_pending") {
        const lifecycle: OrganizationDeletion = { deleted_at: new Date().toISOString(), purge_after: organization.purge_after ?? null, deletion_status: "pending" };
        setState(lifecycle);
        onPendingChange(organization.id, lifecycle);
      }
      setError(requestError instanceof Error ? requestError.message : "Organization lifecycle status is unavailable. Retry to continue.");
    }
  }, [query, organization.id, organization.purge_after, onPendingChange]);

  useEffect(() => {
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  const requestDeletion = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (confirmation.trim() !== organization.name) return;
    setBusy(true); setError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/organization${query}`, {
        method: "DELETE", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation: organization.name }),
      }));
      const lifecycle: OrganizationDeletion = { deleted_at: data.deleted_at ?? new Date().toISOString(), purge_after: data.purge_after ?? null, deletion_status: data.deletion_status ?? "pending", purge_job: data.purge_job ?? null };
      setState(lifecycle);
      onPendingChange(organization.id, lifecycle);
      setConfirmation("");
    } catch (requestError) {
      const typed = requestError as Error & { status?: number; code?: string };
      if (typed.status === 423 || typed.code === "organization_deletion_pending") {
        const lifecycle: OrganizationDeletion = { deleted_at: new Date().toISOString(), purge_after: organization.purge_after ?? null, deletion_status: "pending" };
        setState(lifecycle);
        onPendingChange(organization.id, lifecycle);
      }
      setError(requestError instanceof Error ? requestError.message : "Deletion could not be scheduled. Your organization is unchanged; retry when ready.");
    } finally { setBusy(false); }
  };

  const restore = async () => {
    setBusy(true); setError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/organization/restore${query}`, { method: "POST" }));
      const lifecycle: OrganizationDeletion = { deleted_at: data.deleted_at ?? null, purge_after: data.purge_after ?? null, deletion_status: data.deletion_status ?? "active", purge_job: null };
      setState(lifecycle);
      onPendingChange(organization.id, lifecycle);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Restore could not be completed. Your data remains protected; retry or contact support.");
    } finally { setBusy(false); }
  };

  const purgeDate = state?.purge_after ? new Date(state.purge_after) : null;
  const purgeAvailableDate = state?.purge_job?.available_at ? new Date(state.purge_job.available_at) : null;
  const purgeJob = state?.purge_job;
  const pending = state?.deletion_status === "pending" || Boolean(state?.deleted_at);
  return <details open={pending} className="product-invite product-organization-lifecycle">
    <summary><ShieldCheck size={15} /> Organization lifecycle</summary>
    <section aria-label="Organization deletion and recovery">
      <strong>{pending ? "Deletion is scheduled" : "Delete organization"}</strong>
      {pending ? <>
        <p role="status">This workspace is read-only while deletion is pending. Its private data and attached files are scheduled for permanent removal{purgeDate ? <> on <time dateTime={purgeDate.toISOString()}>{purgeDate.toLocaleString()}</time></> : " after the seven-day recovery window"}.</p>
        {purgeJob && <div className={`organization-purge-status${purgeJob.failure_detail ? " has-error" : ""}`} role={purgeJob.failure_detail ? "alert" : "status"} aria-live={purgeJob.failure_detail ? "assertive" : "polite"}>
          <strong>{purgeJob.failure_detail ? "Last cleanup attempt needs a retry" : purgeJob.status === "running" ? "Private data cleanup is running" : purgeJob.status === "queued" ? "Private data cleanup is queued" : `Cleanup status · ${purgeJob.status}`}</strong>
          {purgeJob.failure_code && <small>Issue: {purgeJob.failure_code.replaceAll("_", " ")}{purgeJob.attempt_count != null ? ` · attempt ${purgeJob.attempt_count}` : ""}</small>}
          {purgeJob.failure_detail && <p>{purgeJob.failure_detail}</p>}
          {!purgeJob.failure_detail && purgeJob.attempt_count != null && <small>Attempt {purgeJob.attempt_count}{purgeJob.status === "queued" ? " · waiting for an available worker" : ""}</small>}
          {purgeAvailableDate && <small>Next worker attempt: <time dateTime={purgeAvailableDate.toISOString()}>{purgeAvailableDate.toLocaleString()}</time></small>}
          {purgeJob.failure_detail && <small>Automatic retry is scheduled when capacity is available. You may also restore this organization before the recovery deadline.</small>}
        </div>}
        <small>Restore before the deadline to keep this workspace and cancel its deletion request.</small>
        <button className="secondary-button" type="button" disabled={busy} onClick={() => void restore()}>{busy ? "Restoring…" : "Restore organization"}</button>
      </> : <>
        <small>Deletion immediately disables workspace activity. The organization remains recoverable for seven days, then its private data and files are permanently removed.</small>
        <form onSubmit={(event) => void requestDeletion(event)}>
          <label>Type <b>{organization.name}</b> to schedule deletion<input autoComplete="off" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} /></label>
          <button className="organization-delete-button" type="submit" disabled={busy || confirmation.trim() !== organization.name}>{busy ? "Scheduling…" : "Schedule deletion"}</button>
        </form>
      </>}
      {error && <p role="alert" className="invite-popover-error">{error} <button type="button" className="text-button" onClick={() => void refresh()}>Retry status</button></p>}
    </section>
  </details>;
}

export function ProductOrganizationExport({ organizationId }: { organizationId: string }) {
  const [job, setJob] = useState<OrganizationExportJob | null>(null);
  const [downloadUrl, setDownloadUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [restoring, setRestoring] = useState(true);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [error, setError] = useState("");
  const recoveryKey = `vc-brain:organization-export:${organizationId}`;

  useEffect(() => {
    let active = true;
    const restore = async () => {
      const jobId = window.sessionStorage.getItem(recoveryKey);
      if (!jobId) {
        setRestoring(false);
        return;
      }
      setJob({ job_id: jobId, status: "queued" });
      try {
        const data = await responseData(await fetch(`/api/vc/api/v1/organization-exports/${encodeURIComponent(jobId)}?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" }));
        if (!active) return;
        const next = (data.job || data) as OrganizationExportJob;
        setJob(next);
        if (next.status === "succeeded" && typeof (data.download_url || next.download_url) === "string") {
          setDownloadUrl(data.download_url || next.download_url);
        } else if (["failed", "cancelled"].includes(next.status)) {
          window.sessionStorage.removeItem(recoveryKey);
        }
        setError("");
      } catch (requestError) {
        if (active) setError(requestError instanceof Error ? requestError.message : "Saved export progress could not be restored.");
      } finally {
        if (active) setRestoring(false);
      }
    };
    void restore();
    return () => { active = false; };
  }, [organizationId, recoveryKey]);

  const createExport = async () => {
    setBusy(true);
    setError("");
    setDownloadUrl("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/organization-exports?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "POST",
        headers: { "Idempotency-Key": crypto.randomUUID() },
      }));
      setJob({ job_id: data.job_id, status: data.status || "queued" });
      window.sessionStorage.setItem(recoveryKey, data.job_id);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The organization export could not be started.");
    } finally {
      setBusy(false);
    }
  };

  const cancelExport = async () => {
    if (!job?.job_id) return;
    setCancelBusy(true);
    setError("");
    try {
      await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(job.job_id)}?organizationId=${encodeURIComponent(organizationId)}`, { method: "DELETE" }));
      setJob((current) => current ? { ...current, status: "cancelled", failure: null } : current);
      setDownloadUrl("");
      window.sessionStorage.removeItem(recoveryKey);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The organization export could not be cancelled.");
    } finally {
      setCancelBusy(false);
    }
  };

  const refreshDownloadLink = async () => {
    if (!job?.job_id) return;
    setError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/organization-exports/${encodeURIComponent(job.job_id)}?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" }));
      const next = (data.job || data) as OrganizationExportJob;
      const url = data.download_url || next.download_url;
      if (next.status !== "succeeded" || typeof url !== "string") throw new Error("A fresh download link is not available yet.");
      setJob(next);
      setDownloadUrl(url);
      setError("");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "A fresh download link could not be issued.");
    }
  };

  useEffect(() => {
    if (restoring || !job || ["succeeded", "failed", "cancelled"].includes(job.status)) return;
    const polledJob = job;
    let active = true;
    const poll = async () => {
      try {
        const data = await responseData(await fetch(`/api/vc/api/v1/organization-exports/${encodeURIComponent(polledJob.job_id)}?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" }));
        if (!active) return;
        const next = (data.job || data) as OrganizationExportJob;
        setJob((current) => JSON.stringify(current) === JSON.stringify(next) ? current : next);
        if (["failed", "cancelled"].includes(next.status)) window.sessionStorage.removeItem(recoveryKey);
        if (next.status === "succeeded" && typeof (data.download_url || next.download_url) === "string") {
          setDownloadUrl(data.download_url || next.download_url);
        }
        setError("");
      } catch (requestError) {
        if (active) setError(requestError instanceof Error ? requestError.message : "Export progress is temporarily unavailable.");
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 1200);
    return () => { active = false; window.clearInterval(timer); };
  }, [job, organizationId, recoveryKey, restoring]);

  const failure = job?.failure?.detail || error;
  const progress = Math.max(0, Math.min(100, Math.round((job?.progress || 0) * 100)));
  return <details className="product-invite product-organization-export" onToggle={closeOtherHeaderPopovers}>
    <summary><Download size={15} /> Organization export</summary>
    <section>
      <strong>Export this organization</strong>
      <small>Creates a private archive of organization data and attached files.</small>
      <button className="secondary-button" type="button" disabled={busy || restoring || Boolean(job && !["succeeded", "failed", "cancelled"].includes(job.status))} onClick={() => void createExport()}>
        {restoring ? "Restoring export…" : busy ? "Starting export…" : error || job?.status === "failed" || job?.status === "cancelled" ? "Retry export" : "Export organization data"}
      </button>
      {job && !["failed", "cancelled"].includes(job.status) && <div className="organization-export-progress" role="status" aria-live="polite">
        <span>{job.status === "succeeded" ? "Export ready" : `${job.status === "queued" ? "Queued" : "Exporting"}${job.current_stage ? ` · ${job.current_stage}` : ""}`}</span>
        {job.status !== "succeeded" && <progress aria-label="Organization export progress" max={100} value={progress} />}
        {["queued", "running"].includes(job.status) && <button type="button" className="secondary-button" disabled={cancelBusy} onClick={() => void cancelExport()}>{cancelBusy ? "Cancelling…" : "Cancel export"}</button>}
      </div>}
      {job?.status === "cancelled" && <p className="organization-export-cancelled" role="status">Cancelled. No download is available.</p>}
      {failure && <p className="invite-popover-error" role="alert">{failure}</p>}
      {job?.status === "succeeded" && downloadUrl && <>
        <a className="secondary-button" href={downloadUrl} download rel="noreferrer" referrerPolicy="no-referrer">Download organization export</a>
        <button type="button" className="secondary-button" onClick={() => void refreshDownloadLink()}>Refresh download link</button>
      </>}
    </section>
  </details>;
}
