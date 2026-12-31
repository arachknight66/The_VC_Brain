import type { FormEvent } from "react";
import type { CompanyRating } from "../diligence/company-rating-panel";
import type { WatchlistChangeData } from "../monitoring/watchlist-change";

export type Organization = { id: string; name: string; deletion_status?: "active" | "pending"; purge_after?: string | null };
export type Company = { company_id: string; name: string; website_url: string | null; sector: string | null; stage: string | null; pipeline_stage: string | null; geography: string | null; updated_at: string };
export type Evidence = { evidence_id: string; source_category: string; source_name: string; source_url: string | null; excerpt: string; observed_at: string; provenance: string; evidence_confidence: number | null };
export type Claim = { claim_id: string; claim_text: string; source_kind: string; status: string; model_confidence: number | null; source_artifact_id?: string | null; source_page_number?: number | null; evidence_references: Array<{ evidence_id: string; supporting_excerpt: string }> };
export type Artifact = { artifact_id: string; artifact_type: string; filename: string; content_type: string; byte_size: number; sha256: string; page_count: number };
export type Evaluation = { evaluation_id: string; run_number: number; status: string; result: Record<string, unknown> | null; created_at: string; completed_at: string | null; evidence: Evidence[]; claims: Claim[]; artifacts: Artifact[] };
export type VisualAnalysis = { status: string; artifact_id?: string; notice?: string; observations: Array<{ artifact_id?: string; page_number: number; observation: string; verification_status: string }> };
export type MemoRevision = { version: number; content: { markdown: string }; author_id: string; created_at: string };

export type CompanyNote = { note_id: string; body: string; author_id: string; created_at: string };
export type IcDecision = { decision_id: string; evaluation_id: string | null; outcome: string; rationale: string; decided_by: string; decided_at: string };
export type CompanyTask = { task_id: string; company_id: string; title: string; description: string; status: "open" | "in_progress" | "blocked" | "done"; assigned_to: string | null; assignee_name: string | null; assignee_email: string | null; due_at: string | null; version: number; created_by: string; updated_by: string; created_at: string; updated_at: string; completed_at: string | null };
export type OrganizationMember = { user_id: string; display_name: string; email: string; role: string };
export type OrganizationInvitation = { invitation_id: string; email: string; role: string; status: string; expires_at: string };
export type Dossier = { company: Company & { profile: Record<string, unknown>; version: number }; evaluations: Evaluation[]; notes: CompanyNote[]; decisions: IcDecision[]; tasks: CompanyTask[]; ratings: CompanyRating[] };
export type WatchlistEntry = { watchlist_id: string; company_id: string; company_name: string; last_success_at: string | null; next_refresh_at: string | null; last_error: string | null; latest_status: "available" | "empty" | "unavailable" | null; latest_observed_at: string | null; latest_results: Array<{ title: string; url: string; excerpt: string; score: number }>; latest_error_code: string | null; latest_change: WatchlistChangeData; last_success_observed_at: string | null; last_success_results: Array<{ title: string; url: string; excerpt: string; score: number }> };
export type SavedSearch = { saved_search_id: string; name: string; query: string; filters: Record<string, string | number | boolean> };
export type CompanyMatchCandidate = { company_id: string; name: string; match_type?: "exact_name" | "similar_name" | "confirmed_alias"; similarity?: number };
export type IntakeIdentityDecision = { confirmed_distinct_company?: boolean; confirm_company_alias?: boolean };
export type JobStatus = { job_id: string; job_type?: string; status: string; current_stage: string | null; failure: { code: string; detail: string } | null; created_at: string; started_at: string | null; completed_at: string | null; stages: Array<{ stage: string; status: string; failure_code: string | null }>; progress?: number; recovery_actions?: string[] };
export type SourcingSignal = { signal_id: string; source: string; external_id: string; title: string; source_url: string; query: string; score: number; observed_at: string; status: string; summary: string; reviewed_by: string | null; reviewed_at: string | null };

export type OrganizationPurgeJob = { status: string; available_at?: string | null; attempt_count?: number; failure_code?: string | null; failure_detail?: string | null };
export type OrganizationDeletion = { deleted_at: string | null; purge_after: string | null; deletion_status: "active" | "pending"; purge_job?: OrganizationPurgeJob | null };

export type OrganizationExportJob = {
  job_id: string;
  status: string;
  current_stage?: string | null;
  progress?: number;
  failure?: { code?: string; detail?: string } | null;
  download_url?: string | null;
};


export function closeOtherHeaderPopovers(event: FormEvent<HTMLDetailsElement>) {
  const current = event.currentTarget;
  if (!current.open) return;
  const actions = current.closest(".workspace-sidebar, .product-header-actions");
  actions?.querySelectorAll<HTMLDetailsElement>("details[open]").forEach((popover) => {
    if (popover !== current && !popover.classList.contains("product-organization-lifecycle")) popover.open = false;
  });
}
export function visualAnalysisFor(result: Record<string, unknown> | null): VisualAnalysis | null {
  const raw = result?.raw_inputs;
  if (!raw || typeof raw !== "object") return null;
  const value = (raw as Record<string, unknown>).visual_analysis;
  if (!value || typeof value !== "object") return null;
  const analysis = value as Record<string, unknown>;
  return {
    status: typeof analysis.status === "string" ? analysis.status : "unavailable",
    artifact_id: typeof analysis.artifact_id === "string" ? analysis.artifact_id : undefined,
    notice: typeof analysis.notice === "string" ? analysis.notice : undefined,
    observations: Array.isArray(analysis.observations) ? analysis.observations.filter((item): item is VisualAnalysis["observations"][number] => Boolean(item && typeof item === "object" && typeof (item as Record<string, unknown>).page_number === "number" && typeof (item as Record<string, unknown>).observation === "string" && typeof (item as Record<string, unknown>).verification_status === "string")).map((item) => ({ ...item, artifact_id: typeof (item as Record<string, unknown>).artifact_id === "string" ? (item as Record<string, unknown>).artifact_id as string : undefined })) : [],
  };
}

export function dateTimeLocalValue(value: string | null) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}


export function safeHref(value: string | null | undefined) {
  if (!value) return null;
  try {
    const url = new URL(value);
    const hostname = url.hostname.toLowerCase().replace(/\.$/, "");
    const ipLiteral = hostname.includes(":") || /^\d{1,3}(?:\.\d{1,3}){3}$/.test(hostname);
    const localHost = hostname === "localhost" || hostname.endsWith(".localhost") || hostname.endsWith(".local") || hostname.endsWith(".internal") || hostname.endsWith(".test");
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password && !ipLiteral && !localHost ? url.href : null;
  } catch { return null; }
}

export function dateLabel(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

export function watchlistUnavailableLabel(code: string | null) {
  if (code === "provider_not_configured") return "Search provider not configured";
  if (code === "budget_cap_exceeded" || code === "search_budget_exhausted") return "Refresh stopped by spend limit";
  return "Source unavailable";
}

export async function responseData(response: Response) {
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

export function isOrganizationAccessRevoked(error: unknown) {
  const typed = error as Error & { status?: number; code?: string };
  return typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found";
}

/** Memo sections are text, lists (hypotheses) or named lists (SWOT). None of them should reach a partner as JSON. */
function memoSectionMarkdown(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map((item) => `- ${typeof item === "string" ? item : JSON.stringify(item)}`).join("\n");
  if (value && typeof value === "object") {
    return Object.entries(value).map(([key, item]) => `### ${labelizeJob(key)}\n\n${memoSectionMarkdown(item)}`).join("\n\n");
  }
  return value == null ? "" : String(value);
}

export function initialMemoMarkdown(evaluation: Evaluation) {
  const memo = evaluation.result && typeof evaluation.result.memo === "object" && evaluation.result.memo !== null
    ? evaluation.result.memo as Record<string, unknown>
    : null;
  if (!memo) return "";
  return Object.entries(memo).map(([key, value]) => {
    const heading = key.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
    const body = memoSectionMarkdown(value);
    return `## ${heading}\n\n${body || "Not available."}`;
  }).join("\n\n");
}


export function labelizeJob(value: string | null | undefined) {
  if (typeof value !== "string" || !value.trim()) return "Unknown";
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
    .replace(/\bIc\b/g, "IC")
    .replace(/\bArxiv\b/g, "arXiv")
    .replace(/\bGithub\b/g, "GitHub")
    .replace(/\bAi\b/g, "AI")
    .replace(/\bPdf\b/g, "PDF")
    .replace(/\bOcr\b/g, "OCR");
}
