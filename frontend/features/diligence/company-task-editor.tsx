"use client";

import { type FormEvent, useState } from "react";
import {
  dateTimeLocalValue,
  labelizeJob,
  responseData,
  type CompanyTask,
  type OrganizationMember,
} from "../workspace/types";

export function CompanyTaskEditor({ task, organizationId, members, role, isOrganizationActive, onUpdated, onAccessRevoked }: {
  task: CompanyTask;
  organizationId: string;
  members: OrganizationMember[];
  role: "admin" | "member" | "viewer" | "";
  isOrganizationActive: () => boolean;
  onUpdated: (task: CompanyTask) => void;
  onAccessRevoked: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState({ title: task.title, description: task.description, assigned_to: task.assigned_to || "", due_at: dateTimeLocalValue(task.due_at) });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [expectedVersionOverride, setExpectedVersionOverride] = useState<number | null>(null);
  const [conflictTask, setConflictTask] = useState<CompanyTask | null>(null);

  const beginEdit = () => {
    setDraft({ title: task.title, description: task.description, assigned_to: task.assigned_to || "", due_at: dateTimeLocalValue(task.due_at) });
    setExpectedVersionOverride(null);
    setConflictTask(null);
    setError("");
    setEditing(true);
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!draft.title.trim() || role === "viewer") return;
    const dueDate = draft.due_at ? new Date(draft.due_at) : null;
    if (dueDate && Number.isNaN(dueDate.getTime())) {
      setError("Choose a valid due date, or clear the date field.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(task.company_id)}/tasks/${encodeURIComponent(task.task_id)}?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_version: expectedVersionOverride ?? task.version,
          title: draft.title.trim(),
          description: draft.description.trim(),
          assigned_to: draft.assigned_to || null,
          due_at: dueDate?.toISOString() ?? null,
        }),
      }));
      if (!isOrganizationActive()) return;
      onUpdated(data.task as CompanyTask);
      setEditing(false);
      setExpectedVersionOverride(null);
      setConflictTask(null);
    } catch (requestError) {
      if (!isOrganizationActive()) return;
      const typed = requestError as Error & { status?: number; detail?: unknown; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") {
        onAccessRevoked();
        return;
      }
      if (typed.status === 409) {
        const detail = typed.detail as { current_version?: number; current_task?: CompanyTask } | undefined;
        if (typeof detail?.current_version === "number") setExpectedVersionOverride(detail.current_version);
        if (detail?.current_task) setConflictTask(detail.current_task);
        setError(`${requestError instanceof Error ? requestError.message : "This task changed in another session."} Your edits are still here. Review them and save again to apply the latest version.`);
      } else {
        setError(requestError instanceof Error ? requestError.message : "The task could not be updated. Your edits are still here.");
      }
    } finally {
      if (isOrganizationActive()) setBusy(false);
    }
  };

  const useLatestTask = () => {
    if (!conflictTask) return;
    setDraft({
      title: conflictTask.title,
      description: conflictTask.description,
      assigned_to: conflictTask.assigned_to || "",
      due_at: dateTimeLocalValue(conflictTask.due_at),
    });
    onUpdated(conflictTask);
    setEditing(false);
    setExpectedVersionOverride(null);
    setConflictTask(null);
    setError("");
  };

  return <div className="company-task-editor">{role !== "viewer" && <button type="button" className="text-button" onClick={editing ? () => setEditing(false) : beginEdit}>{editing ? "Cancel edit" : "Edit task"}</button>}{editing && <form className="company-task-edit-form" onSubmit={(event) => void save(event)}><label>Task title<input required maxLength={200} value={draft.title} onChange={(event) => setDraft((current) => ({ ...current, title: event.target.value }))} /></label><label>Owner · optional<select value={draft.assigned_to} onChange={(event) => setDraft((current) => ({ ...current, assigned_to: event.target.value }))}><option value="">Unassigned</option>{members.map((member) => <option key={member.user_id} value={member.user_id}>{member.display_name} · {member.role}</option>)}</select></label><label>Due date<input type="datetime-local" value={draft.due_at} onChange={(event) => setDraft((current) => ({ ...current, due_at: event.target.value }))} /></label><label>Context<textarea rows={2} maxLength={4000} value={draft.description} onChange={(event) => setDraft((current) => ({ ...current, description: event.target.value }))} /></label>{conflictTask && <section className="memo-conflict" role="group" aria-label="Resolve task edit conflict"><strong>Latest saved task · version {conflictTask.version}</strong><p>Your draft is preserved. Compare both versions, then choose which version to keep.</p><div className="memo-conflict-comparison" aria-label="Compare your task draft with the latest saved task"><article><h5>Your draft</h5><p><strong>{draft.title || "(untitled task)"}</strong></p><pre>{draft.description || "(no context)"}</pre></article><article><h5>Latest saved version</h5><p><strong>{conflictTask.title}</strong></p><pre>{conflictTask.description || "(no context)"}</pre></article></div><button type="button" className="text-button" onClick={useLatestTask}>Use latest task</button></section>}<div><button className="secondary-button" disabled={busy || !draft.title.trim()}>{busy ? "Saving changes…" : expectedVersionOverride !== null ? "Apply my edits to latest version" : "Save task changes"}</button>{error && <p className="company-note-error" role="alert">{error}</p>}</div></form>}</div>;
}

export function CompanyStageEditor({ companyId, organizationId, pipelineStage, version, role, isOrganizationActive, onSaved, onAccessRevoked }: {
  companyId: string;
  organizationId: string;
  pipelineStage: string | null;
  version: number;
  role: "admin" | "member" | "viewer" | "";
  isOrganizationActive: () => boolean;
  onSaved: (company: { pipeline_stage: string | null; version: number }) => void;
  onAccessRevoked: () => void;
}) {
  const [value, setValue] = useState(pipelineStage || "");
  const [expectedVersionOverride, setExpectedVersionOverride] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const stages = [
    ["sourcing", "Sourcing"], ["initial_review", "Initial review"], ["diligence", "Diligence"],
    ["ic_ready", "IC ready"], ["portfolio", "Portfolio"], ["on_hold", "On hold"], ["passed", "Passed"],
  ];

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (role === "viewer") return;
    setBusy(true);
    setError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/pipeline-stage?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_version: expectedVersionOverride ?? version, pipeline_stage: value || null }),
      }));
      if (!isOrganizationActive()) return;
      onSaved(data.company);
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
        setError(`${requestError instanceof Error ? requestError.message : "The pipeline stage changed in another session."} Review your choice and save again to apply it to the latest version.`);
      } else {
        setError(requestError instanceof Error ? requestError.message : "The pipeline stage could not be saved.");
      }
    } finally {
      if (isOrganizationActive()) setBusy(false);
    }
  };

  return <section className="company-stage-panel" aria-label="Investment pipeline stage"><header><div><span className="section-kicker">Workflow</span><h4>Investment stage</h4></div><small>Funding round stays separate</small></header>{role !== "viewer" ? <form onSubmit={(event) => void save(event)}><label htmlFor={`pipeline-stage-${companyId}`}>Move this company through your review pipeline</label><select id={`pipeline-stage-${companyId}`} value={value} onChange={(event) => setValue(event.target.value)}><option value="">Not set</option>{pipelineStage && !stages.some(([key]) => key === pipelineStage) && <option value={pipelineStage}>{labelizeJob(pipelineStage)}</option>}{stages.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><button className="secondary-button" disabled={busy}>{busy ? "Saving stage…" : expectedVersionOverride !== null ? "Apply stage to latest version" : "Save stage"}</button>{error && <p className="company-note-error" role="alert">{error}</p>}</form> : <p className="company-notes-empty">{pipelineStage ? labelizeJob(pipelineStage) : "No pipeline stage set"} · viewer access is read-only.</p>}</section>;
}

