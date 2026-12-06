"use client";

import { type FormEvent, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Activity, ArrowDownRight, ArrowUpRight, ArrowUpRightFromSquare, BriefcaseBusiness, Check, ChevronDown, CircleAlert, Download, FileSearch, FolderPlus, LoaderCircle, MessageSquareText, Plus, Radar, RefreshCw, Rows3, Scale, Search, ShieldCheck, UserPlus, X } from "lucide-react";
import Link from "next/link";
import DecisionLab from "./decision-lab";
import DiscoveryMap from "../features/discovery/discovery-map";
import CompanyRatingPanel from "../features/diligence/company-rating-panel";
import { FieldGuide } from "../features/help/field-guide";
import { ArtifactReview } from "../features/diligence/artifact-review";
import { WatchlistChange } from "../features/monitoring/watchlist-change";
import { TrackedMetrics } from "../features/monitoring/tracked-metrics";
import { ProductBudget } from "../features/operations/budget-panel";
import { ProductSlackNotifications } from "../features/operations/slack-notifications";
import { SubscriptionPanel } from "../features/billing/subscription-panel";
import { SemanticIndexAction, SemanticSearchPanel } from "./semantic-search-panel";
import { DensityToggle, ThemeToggle } from "../features/workspace/preferences";
import { OnboardingWizard } from "../features/workspace/onboarding-wizard";
import { BrandMark } from "../features/workspace/brand-mark";
import { ProductInvite, ProductTeamAccess } from "../features/admin/team-access";
import { ProductOrganizationExport, ProductOrganizationLifecycle } from "../features/admin/organization-lifecycle";
import { CompanyStageEditor, CompanyTaskEditor } from "../features/diligence/company-task-editor";
import { InvestorChat } from "../features/diligence/investor-chat";
import { MemoRevisionPanel } from "../features/diligence/memo-revision-panel";
import { NlSearchBar } from "../features/discovery/nl-search-bar";
import {
  closeOtherHeaderPopovers,
  dateLabel,
  isOrganizationAccessRevoked,
  labelizeJob,
  responseData,
  safeHref,
  visualAnalysisFor,
  watchlistUnavailableLabel,
  type Claim,
  type Company,
  type CompanyMatchCandidate,
  type CompanyNote,
  type CompanyTask,
  type Dossier,
  type Evaluation,
  type IcDecision,
  type IntakeIdentityDecision,
  type JobStatus,
  type Organization,
  type OrganizationMember,
  type SavedSearch,
  type SourcingSignal,
  type WatchlistEntry,
} from "../features/workspace/types";

export default function ProductWorkspace({ currentUser }: { currentUser: { displayName: string; email: string } }) {
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [organization, setOrganization] = useState<Organization | null>(null);
  const [role, setRole] = useState<"admin" | "member" | "viewer" | "">("");
  const [query, setQuery] = useState("");
  const [sectorFilter, setSectorFilter] = useState("");
  const [stageFilter, setStageFilter] = useState("");
  const [companies, setCompanies] = useState<Company[]>([]);
  const [discoveryView, setDiscoveryView] = useState<"list" | "map">("list");
  const [workspaceLens, setWorkspaceLens] = useState<"discovery" | "sourcing" | "decision-lab">("discovery");
  const [dossierTab, setDossierTab] = useState<"overview" | "diligence" | "evaluations">("overview");
  const [researchTab, setResearchTab] = useState<"saved" | "semantic" | "nl">("saved");
  const dossierDismissedRef = useRef(false);
  const [watchlists, setWatchlists] = useState<WatchlistEntry[]>([]);
  const [signals, setSignals] = useState<SourcingSignal[]>([]);
  const [signalBusy, setSignalBusy] = useState(false);
  const [signalMessage, setSignalMessage] = useState("");
  const [signalError, setSignalError] = useState("");
  const [signalCoverageErrors, setSignalCoverageErrors] = useState<Record<string, string>>({});
  const [signalSpendUncertain, setSignalSpendUncertain] = useState(false);
  const [signalQuery, setSignalQuery] = useState("");
  const [signalPreview, setSignalPreview] = useState<SourcingSignal[]>([]);
  const [signalPreviewId, setSignalPreviewId] = useState("");
  const [signalJob, setSignalJob] = useState<JobStatus | null>(null);
  const [signalJobError, setSignalJobError] = useState("");
  const [signalAccept, setSignalAccept] = useState<Set<string>>(new Set());
  const [signalDismiss, setSignalDismiss] = useState<Set<string>>(new Set());
  const [promotionSignal, setPromotionSignal] = useState<SourcingSignal | null>(null);
  const [promotionOpen, setPromotionOpen] = useState(false);
  const [promotionValues, setPromotionValues] = useState({ company_name: "", founder_name: "", context: "", external_processing_acknowledged: false });
  const [promotionError, setPromotionError] = useState("");
  const [promotionDuplicateCandidates, setPromotionDuplicateCandidates] = useState<CompanyMatchCandidate[] | null>(null);
  const [promotionMatchCode, setPromotionMatchCode] = useState<"duplicate_company" | "possible_company_matches" | null>(null);
  const [promotionBusy, setPromotionBusy] = useState(false);
  const promotionDialogRef = useRef<HTMLElement>(null);
  const promotionReturnFocus = useRef<HTMLElement | null>(null);
  const promotionIdempotencyKeys = useRef<Record<string, { key: string; fingerprint: string }>>({});
  const [watchlistBusy, setWatchlistBusy] = useState(false);
  const [watchlistError, setWatchlistError] = useState("");
  const [watchlistMessage, setWatchlistMessage] = useState("");
  const [savedSearches, setSavedSearches] = useState<SavedSearch[]>([]);
  const [savedSearchName, setSavedSearchName] = useState("");
  const [savingSearch, setSavingSearch] = useState(false);
  const [savedSearchError, setSavedSearchError] = useState("");
  const [savedSearchMessage, setSavedSearchMessage] = useState("");
  const [noteDrafts, setNoteDrafts] = useState<Record<string, string>>({});
  const [noteBusyCompanyId, setNoteBusyCompanyId] = useState<string | null>(null);
  const [noteErrors, setNoteErrors] = useState<Record<string, string>>({});
  const [noteMessages, setNoteMessages] = useState<Record<string, string>>({});
  const noteIdempotencyKeys = useRef<Record<string, { key: string; body: string }>>({});
  const [decisionDrafts, setDecisionDrafts] = useState<Record<string, { outcome: "invest" | "pass" | "continue_diligence" | "defer"; rationale: string }>>({});
  const [decisionBusyCompanyId, setDecisionBusyCompanyId] = useState<string | null>(null);
  const [decisionErrors, setDecisionErrors] = useState<Record<string, string>>({});
  const decisionIdempotencyKeys = useRef<Record<string, { key: string; fingerprint: string }>>({});
  const [members, setMembers] = useState<OrganizationMember[]>([]);
  const [taskDrafts, setTaskDrafts] = useState<Record<string, { title: string; description: string; assigned_to: string; due_at: string }>>({});
  const [taskErrors, setTaskErrors] = useState<Record<string, string>>({});
  const [taskBusyCompanyId, setTaskBusyCompanyId] = useState<string | null>(null);
  const taskIdempotencyKeys = useRef<Record<string, { key: string; fingerprint: string }>>({});
  const [exportingKey, setExportingKey] = useState<string | null>(null);
  const [exportError, setExportError] = useState("");
  const [exportMessage, setExportMessage] = useState("");
  const [failedExport, setFailedExport] = useState<{ evaluationId: string; runNumber: number; format: "markdown" | "pdf" } | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [selectedCompany, setSelectedCompany] = useState<Dossier | null>(null);
  const [artifactFocus, setArtifactFocus] = useState<{ artifactId: string; page: number; nonce: number } | null>(null);
  const [loadingOrganizations, setLoadingOrganizations] = useState(true);
  const [wakingUp, setWakingUp] = useState(false);
  const wakeRetryCount = useRef(0);
  const wakeTimerRef = useRef<number | null>(null);
  const [loadingCompanies, setLoadingCompanies] = useState(true);
  const [loadingDossier, setLoadingDossier] = useState(false);
  const [pageError, setPageError] = useState("");
  const [intakeOpen, setIntakeOpen] = useState(false);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [jobError, setJobError] = useState("");
  const [intakeError, setIntakeError] = useState("");
  const [intakeBusy, setIntakeBusy] = useState(false);
  const [duplicateCandidates, setDuplicateCandidates] = useState<CompanyMatchCandidate[] | null>(null);
  const [duplicateMatchCode, setDuplicateMatchCode] = useState<"duplicate_company" | "possible_company_matches" | "company_alias_conflict" | null>(null);
  const [intakeValues, setIntakeValues] = useState({ founder_name: "", company_name: "", deck_text: "", sector: "", stage: "", geography: "", external_processing_acknowledged: false });
  const [deckFile, setDeckFile] = useState<File | null>(null);
  const deckFileInput = useRef<HTMLInputElement>(null);
  const intakeDialogRef = useRef<HTMLElement>(null);
  const intakeReturnFocus = useRef<HTMLElement | null>(null);
  const intakeReturnFocusId = useRef<string | null>(null);
  const intakeWasOpen = useRef(false);
  const activeOrganizationId = useRef<string | null>(null);
  const organizationRequestId = useRef(0);
  const searchRequestId = useRef(0);
  const [density, setDensity] = useState<"comfortable" | "compact">("comfortable");

  useEffect(() => {
    const saved = localStorage.getItem("vc-brain-density");
    if (saved === "compact") {
      const frame = window.requestAnimationFrame(() => setDensity("compact"));
      return () => window.cancelAnimationFrame(frame);
    }
    return undefined;
  }, []);

  const toggleDensity = () => {
    const next = density === "comfortable" ? "compact" : "comfortable";
    setDensity(next);
    localStorage.setItem("vc-brain-density", next);
  };

  const clearRevokedOrganization = useCallback(() => {
    organizationRequestId.current += 1;
    searchRequestId.current += 1;
    activeOrganizationId.current = null;
    const url = new URL(window.location.href);
    url.searchParams.delete("organizationId");
    url.searchParams.delete("company");
    window.history.replaceState(null, "", url);
    setOrganizations([]);
    setOrganization(null);
    setRole("");
    setCompanies([]);
    setSignals([]);
    setWatchlists([]);
    setWatchlistBusy(false);
    setWatchlistError("");
    setWatchlistMessage("");
    setSavedSearches([]);
    setSavedSearchName("");
    setSavingSearch(false);
    setSavedSearchError("");
    setSavedSearchMessage("");
    setNextCursor(null);
    setSelectedCompany(null);
    setNoteBusyCompanyId(null);
    setNoteDrafts({});
    setNoteErrors({});
    setNoteMessages({});
    noteIdempotencyKeys.current = {};
    setDecisionDrafts({});
    setDecisionBusyCompanyId(null);
    setDecisionErrors({});
    decisionIdempotencyKeys.current = {};
    setMembers([]);
    setTaskDrafts({});
    setTaskErrors({});
    setTaskBusyCompanyId(null);
    taskIdempotencyKeys.current = {};
    setExportingKey(null);
    setExportError("");
    setExportMessage("");
    setFailedExport(null);
    setIntakeOpen(false);
    setIntakeBusy(false);
    setDuplicateCandidates(null);
    setIntakeValues({ founder_name: "", company_name: "", deck_text: "", sector: "", stage: "", geography: "", external_processing_acknowledged: false });
    setDeckFile(null);
    if (deckFileInput.current) deckFileInput.current.value = "";
    setJob(null);
    setJobError("");
    setSignalJob(null);
    setSignalJobError("");
    setSignalPreview([]);
    setSignalPreviewId("");
    setSignalCoverageErrors({});
    setSignalSpendUncertain(false);
    setSignalError("");
    setSignalMessage("");
    setSignalAccept(new Set());
    setSignalDismiss(new Set());
    setSignalQuery("");
    setSignalBusy(false);
    setPromotionSignal(null);
    setPromotionOpen(false);
    setPromotionValues({ company_name: "", founder_name: "", context: "", external_processing_acknowledged: false });
    setPromotionError("");
    setPromotionBusy(false);
    promotionIdempotencyKeys.current = {};
  }, []);


  const onOrganizationPendingChange = useCallback((organizationId: string, lifecycle: Pick<Organization, "deletion_status" | "purge_after">) => {
    setOrganization((current) => current?.id === organizationId ? { ...current, ...lifecycle } : current);
    setOrganizations((current) => current.map((item) => item.id === organizationId ? { ...item, ...lifecycle } : item));
  }, []);

  useEffect(() => {
    const markPending = (event: Event) => {
      const organizationId = (event as CustomEvent<{ organizationId?: string }>).detail?.organizationId;
      if (organizationId) onOrganizationPendingChange(organizationId, { deletion_status: "pending", purge_after: null });
    };
    window.addEventListener("vc-brain:organization-deletion-pending", markPending);
    return () => window.removeEventListener("vc-brain:organization-deletion-pending", markPending);
  }, [onOrganizationPendingChange]);

  const organizationQuery = useMemo(() => organization ? `?organizationId=${encodeURIComponent(organization.id)}` : "", [organization]);

  const loadOrganizations = useCallback(async (organizationId?: string) => {
    const requestId = ++organizationRequestId.current;
    if (organizationId && activeOrganizationId.current !== organizationId) {
      const changingWorkspace = activeOrganizationId.current !== null;
      searchRequestId.current += 1;
      activeOrganizationId.current = organizationId;
      const url = new URL(window.location.href);
      url.searchParams.set("organizationId", organizationId);
      if (changingWorkspace) url.searchParams.delete("company");
      window.history.replaceState(null, "", url);
      setOrganization(null);
      setCompanies([]);
      setLoadingCompanies(true);
      setLoadingDossier(false);
      setWatchlists([]);
      setWatchlistBusy(false);
      setWatchlistError("");
      setWatchlistMessage("");
      setSavedSearches([]);
      setSavedSearchName("");
      setSavingSearch(false);
      setSavedSearchError("");
      setSavedSearchMessage("");
      setNextCursor(null);
      setSelectedCompany(null);
      setNoteBusyCompanyId(null);
      setNoteDrafts({});
      setNoteErrors({});
      setNoteMessages({});
      noteIdempotencyKeys.current = {};
      setDecisionDrafts({});
      setDecisionBusyCompanyId(null);
      setDecisionErrors({});
      decisionIdempotencyKeys.current = {};
      setMembers([]);
      setTaskDrafts({});
      setTaskErrors({});
      setTaskBusyCompanyId(null);
      taskIdempotencyKeys.current = {};
      setExportingKey(null);
      setExportError("");
      setExportMessage("");
      setFailedExport(null);
      setIntakeOpen(false);
      setIntakeBusy(false);
      setDuplicateCandidates(null);
      setIntakeValues({ founder_name: "", company_name: "", deck_text: "", sector: "", stage: "", geography: "", external_processing_acknowledged: false });
      setDeckFile(null);
      if (deckFileInput.current) deckFileInput.current.value = "";
      setJob(null);
      setJobError("");
      setSignalJob(null);
      setSignalJobError("");
      setSignalPreview([]);
      setSignalPreviewId("");
      setSignalAccept(new Set());
      setSignalDismiss(new Set());
      setSignalQuery("");
      setPromotionSignal(null);
      setPromotionOpen(false);
      setPromotionValues({ company_name: "", founder_name: "", context: "", external_processing_acknowledged: false });
      setPromotionError("");
      setPromotionBusy(false);
      promotionIdempotencyKeys.current = {};
    }
    setLoadingOrganizations(true);
    setPageError("");
    try {
      const queryString = organizationId ? `?organizationId=${encodeURIComponent(organizationId)}` : "";
      const response = await fetch(`/api/organizations${queryString}`, { cache: "no-store" });
      const data = await response.json().catch(() => ({}));
      if (organizationRequestId.current !== requestId) return;
      if (response.status === 409 && data.error === "organization_required") {
        activeOrganizationId.current = null;
        const url = new URL(window.location.href);
        url.searchParams.delete("organizationId");
        url.searchParams.delete("company");
        window.history.replaceState(null, "", url);
        setOrganizations(data.organizations ?? []);
        setOrganization(null);
        return;
      }
      if (response.status === 403 && data.error === "no_membership") {
        activeOrganizationId.current = null;
        const url = new URL(window.location.href);
        url.searchParams.delete("organizationId");
        url.searchParams.delete("company");
        window.history.replaceState(null, "", url);
        setOrganizations([]);
        setOrganization(null);
        setRole("");
        setPageError("");
        return;
      }
      if (response.status === 503 && data.error === "service_waking_up") {
        setWakingUp(true);
        setPageError("");
        if (wakeRetryCount.current < 4) {
          wakeRetryCount.current += 1;
          const retryMs = Math.min(8000, 1500 * wakeRetryCount.current);
          if (wakeTimerRef.current) window.clearTimeout(wakeTimerRef.current);
          wakeTimerRef.current = window.setTimeout(() => void loadOrganizations(organizationId), retryMs);
        } else {
          setWakingUp(false);
          setPageError(data.detail || "The workspace engine is still waking up. Click Retry in a few seconds.");
        }
        return;
      }
      wakeRetryCount.current = 0;
      setWakingUp(false);
      if (!response.ok) throw Object.assign(new Error(data.error || "Workspace access is unavailable."), { status: response.status });
      setOrganizations(data.organizations ?? []);
      setOrganization(data.organization);
      setRole(data.role);
      activeOrganizationId.current = data.organization?.id ?? null;
      const url = new URL(window.location.href);
      if (data.organization?.id) url.searchParams.set("organizationId", data.organization.id);
      else url.searchParams.delete("organizationId");
      window.history.replaceState(null, "", url);
    } catch (error) {
      if (organizationRequestId.current !== requestId) return;
      if ((error as Error & { status?: number }).status === 401 || (error as Error & { status?: number }).status === 403) clearRevokedOrganization();
      setPageError(error instanceof Error ? error.message : "Workspace access is unavailable.");
    } finally {
      if (organizationRequestId.current === requestId) setLoadingOrganizations(false);
    }
  }, [clearRevokedOrganization]);

  const loadCompanies = useCallback(async (
    cursor?: string | null,
    queryOverride?: string,
    filterOverride?: { sector?: string; stage?: string },
  ) => {
    if (!organization) return;
    const requestedOrganizationId = organization.id;
    const requestedSearchId = ++searchRequestId.current;
    setLoadingCompanies(true);
    setPageError("");
    try {
      const params = new URLSearchParams({ q: queryOverride ?? query, limit: "25", organizationId: organization.id });
      const filters = filterOverride ?? { sector: sectorFilter, stage: stageFilter };
      if (filters.sector?.trim()) params.set("sector", filters.sector.trim());
      if (filters.stage?.trim()) params.set("stage", filters.stage.trim());
      if (cursor) params.set("cursor", cursor);
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/search?${params}`, { cache: "no-store" }));
      if (activeOrganizationId.current !== requestedOrganizationId || searchRequestId.current !== requestedSearchId) return;
      setCompanies((current) => cursor ? [...current, ...data.results] : data.results);
      setNextCursor(data.next_cursor || null);
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId || searchRequestId.current !== requestedSearchId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (isOrganizationAccessRevoked(typed)) clearRevokedOrganization();
      setPageError(error instanceof Error ? error.message : "Company search is unavailable.");
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId && searchRequestId.current === requestedSearchId) setLoadingCompanies(false);
    }
  }, [organization, query, sectorFilter, stageFilter, clearRevokedOrganization]);

  const loadRecentJobs = useCallback(async () => {
    if (!organization) return;
    const requestedOrganizationId = organization.id;
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/jobs${organizationQuery}&limit=20`, { cache: "no-store" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setJob(data.jobs?.find((item: JobStatus) => item.job_type === "evaluation") ?? null);
      const sourcingJob = data.jobs?.find((item: JobStatus) => item.job_type === "sourcing_preview") ?? null;
      if (sourcingJob) setSignalJob(sourcingJob);
      setJobError("");
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      if (isOrganizationAccessRevoked(error)) {
        clearRevokedOrganization();
        return;
      }
      setJobError(error instanceof Error ? error.message : "Saved job progress is unavailable.");
    }
  }, [organization, organizationQuery, clearRevokedOrganization]);

  const loadWatchlists = useCallback(async () => {
    if (!organization) return;
    const requestedOrganizationId = organization.id;
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/watchlists${organizationQuery}`, { cache: "no-store" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setWatchlists(data.watchlists ?? []);
      setWatchlistError("");
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setWatchlistError(error instanceof Error ? error.message : "Watchlist is unavailable.");
    }
  }, [organization, organizationQuery, clearRevokedOrganization]);

  const loadSignals = useCallback(async () => {
    if (!organization) return;
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/signals${organizationQuery}`, { cache: "no-store" }));
      if (activeOrganizationId.current === organization.id) setSignals(data.signals ?? []);
    } catch (error) {
      if (activeOrganizationId.current === organization.id) {
        if (isOrganizationAccessRevoked(error)) {
          clearRevokedOrganization();
          return;
        }
        setSignalError(error instanceof Error ? error.message : "Sourcing review is unavailable.");
      }
    }
  }, [organization, organizationQuery, clearRevokedOrganization]);

  useEffect(() => { void loadSignals(); }, [loadSignals]);

  const runSignalPreview = async (freeSourcesOnly = false) => {
    if (!organization || !signalQuery.trim() || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    setSignalBusy(true); setSignalError(""); setSignalMessage(""); setSignalCoverageErrors({}); setSignalSpendUncertain(false);
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/scanners/run${organizationQuery}`, {
        method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({ query: signalQuery.trim(), sources: freeSourcesOnly ? ["github", "arxiv", "accelerator"] : ["github", "arxiv", "producthunt", "accelerator", "substack", "devpost", "linkedin"], max_results: 8, persist: false }),
      }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setSignalJob({ job_id: data.job_id, job_type: "sourcing_preview", status: "queued", current_stage: "sources", failure: null, created_at: new Date().toISOString(), started_at: null, completed_at: null, stages: [{ stage: "sources", status: "queued", failure_code: null }], progress: 0, recovery_actions: ["cancel"] });
      setSignalMessage("Scan saved. Progress will resume if the service restarts.");
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      if (isOrganizationAccessRevoked(error)) {
        clearRevokedOrganization();
        return;
      }
      setSignalError(error instanceof Error ? error.message : "Signal preview failed.");
    }
    finally { if (activeOrganizationId.current === requestedOrganizationId) setSignalBusy(false); }
  };

  const loadSourcingPreview = useCallback(async (jobId: string, organizationId: string) => {
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(jobId)}/sourcing-preview?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" }));
      if (activeOrganizationId.current !== organizationId) return;
      setSignalPreview(data.signals ?? []); setSignalPreviewId(data.preview_id ?? "");
      setSignalAccept(new Set()); setSignalDismiss(new Set());
      setSignalCoverageErrors(data.errors ?? {});
      setSignalSpendUncertain(Boolean(data.usage?.uncertain_outcome || data.usage?.unmetered_calls));
      setSignalMessage(`${data.signals?.length ?? 0} results ready for human review.`);
    } catch (error) {
      if (activeOrganizationId.current !== organizationId) return;
      if (isOrganizationAccessRevoked(error)) {
        clearRevokedOrganization();
        return;
      }
      setSignalJobError(error instanceof Error ? error.message : "Saved scan results could not be restored.");
    }
  }, [clearRevokedOrganization]);

  useEffect(() => {
    if (!organization || !signalJob?.job_id || ["succeeded", "partial", "failed", "cancelled", "awaiting_review"].includes(signalJob.status)) return;
    const requestedOrganizationId = organization.id;
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const status = await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(signalJob.job_id)}${organizationQuery}`, { cache: "no-store" }));
          if (activeOrganizationId.current !== requestedOrganizationId) return;
          setSignalJob(status);
          setSignalJobError("");
          if (["succeeded", "partial", "awaiting_review"].includes(status.status)) {
            await loadSourcingPreview(signalJob.job_id, requestedOrganizationId);
          }
        } catch (error) {
          if (activeOrganizationId.current === requestedOrganizationId) {
            if (isOrganizationAccessRevoked(error)) {
              clearRevokedOrganization();
              return;
            }
            setSignalJobError(error instanceof Error ? error.message : "Scan progress could not be refreshed. The job remains saved.");
          }
        }
      })();
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [organization, organizationQuery, signalJob, loadSourcingPreview, clearRevokedOrganization]);

  useEffect(() => {
    if (!organization || !signalJob?.job_id || !["succeeded", "partial", "awaiting_review"].includes(signalJob.status) || signalPreviewId) return;
    void loadSourcingPreview(signalJob.job_id, organization.id);
  }, [organization, signalJob, signalPreviewId, loadSourcingPreview]);

  const retrySourcingJob = async () => {
    if (!organization || !signalJob || !signalJob.recovery_actions?.includes("retry")) return;
    const requestedOrganizationId = organization.id;
    setSignalJobError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(signalJob.job_id)}/retry${organizationQuery}`, { method: "POST" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setSignalJob(data);
    } catch (error) {
      if (activeOrganizationId.current === requestedOrganizationId) {
        if (isOrganizationAccessRevoked(error)) {
          clearRevokedOrganization();
          return;
        }
        setSignalJobError(error instanceof Error ? error.message : "The scan could not be retried.");
      }
    }
  };

  const cancelSourcingJob = async () => {
    if (!organization || !signalJob?.recovery_actions?.includes("cancel")) return;
    const requestedOrganizationId = organization.id;
    const jobId = signalJob.job_id;
    try {
      await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(jobId)}${organizationQuery}`, { method: "DELETE" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setSignalJob((current) => current ? { ...current, status: "cancelled", recovery_actions: [] } : current);
      try {
        const status = await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(jobId)}${organizationQuery}`, { cache: "no-store" }));
        if (activeOrganizationId.current !== requestedOrganizationId) return;
        setSignalJob(status);
        setSignalJobError("");
        if (["succeeded", "partial", "awaiting_review"].includes(status.status)) {
          await loadSourcingPreview(jobId, requestedOrganizationId);
        }
      } catch (refreshError) {
        if (activeOrganizationId.current !== requestedOrganizationId) return;
        if (isOrganizationAccessRevoked(refreshError)) {
          clearRevokedOrganization();
          return;
        }
        setSignalJobError(refreshError instanceof Error
          ? `Cancellation was sent, but saved status could not be refreshed. Showing a provisional cancelled state. ${refreshError.message}`
          : "Cancellation was sent, but saved status could not be refreshed. Showing a provisional cancelled state.");
      }
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      if (isOrganizationAccessRevoked(error)) {
        clearRevokedOrganization();
        return;
      }
      setSignalJobError(error instanceof Error ? error.message : "The scan could not be cancelled.");
    }
  };

  const commitSignalReview = async () => {
    if (!organization || role === "viewer") return;
    setSignalBusy(true); setSignalError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/signals/review${organizationQuery}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preview_id: signalPreviewId, accepted_ids: [...signalAccept], dismissed_ids: [...signalDismiss] }),
      }));
      setSignalPreview([]); setSignalPreviewId(""); setSignalAccept(new Set()); setSignalDismiss(new Set());
      setSignalMessage(`${data.accepted} accepted · ${data.dismissed} dismissed. Reviewer attribution was recorded.`);
      await loadSignals();
    } catch (error) { setSignalError(error instanceof Error ? error.message : "Signal review could not be saved."); }
    finally { setSignalBusy(false); }
  };

  const reviewStoredSignal = async (signalId: string, outcome: "accepted" | "dismissed") => {
    if (!organization || role === "viewer") return;
    setSignalBusy(true); setSignalError(""); setSignalMessage("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/signals/review${organizationQuery}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ accepted_ids: outcome === "accepted" ? [signalId] : [], dismissed_ids: outcome === "dismissed" ? [signalId] : [] }),
      }));
      setSignalMessage(`${data.accepted} accepted · ${data.dismissed} dismissed. Reviewer attribution was recorded.`);
      await loadSignals();
    } catch (error) { setSignalError(error instanceof Error ? error.message : "Signal review could not be saved."); }
    finally { setSignalBusy(false); }
  };

  const loadSavedSearches = useCallback(async () => {
    if (!organization) return;
    const requestedOrganizationId = organization.id;
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/saved-searches${organizationQuery}`, { cache: "no-store" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setSavedSearches(data.saved_searches ?? []);
      setSavedSearchError("");
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setSavedSearchError(error instanceof Error ? error.message : "Saved searches are unavailable.");
    }
  }, [organization, organizationQuery, clearRevokedOrganization]);

  const loadMembers = useCallback(async () => {
    if (!organization) return;
    const requestedOrganizationId = organization.id;
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/members${organizationQuery}`, { cache: "no-store" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setMembers(data.members ?? []);
      setTaskErrors((current) => ({ ...current, [requestedOrganizationId]: "" }));
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") {
        clearRevokedOrganization();
        return;
      }
      setTaskErrors((current) => ({ ...current, [requestedOrganizationId]: error instanceof Error ? error.message : "Team members are unavailable." }));
    }
  }, [organization, organizationQuery, clearRevokedOrganization]);

  const saveCurrentSearch = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!organization || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    const name = savedSearchName.trim();
    if (!name) return;
    setSavingSearch(true);
    setSavedSearchError("");
    setSavedSearchMessage("");
    try {
      await responseData(await fetch(`/api/vc/api/v1/saved-searches${organizationQuery}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          query: query.trim(),
          filters: Object.fromEntries([
            ["sector", sectorFilter.trim()],
            ["stage", stageFilter.trim()],
          ].filter(([, value]) => value)),
        }),
      }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setSavedSearchName("");
      setSavedSearchMessage("Search saved for this team.");
      await loadSavedSearches();
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setSavedSearchError(error instanceof Error ? error.message : "This search could not be saved.");
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setSavingSearch(false);
    }
  };

  const applySavedSearch = (savedSearch: SavedSearch) => {
    const sector = typeof savedSearch.filters.sector === "string" ? savedSearch.filters.sector : "";
    const stage = typeof savedSearch.filters.stage === "string" ? savedSearch.filters.stage : "";
    setQuery(savedSearch.query);
    setSectorFilter(sector);
    setStageFilter(stage);
    setNextCursor(null);
    void loadCompanies(null, savedSearch.query, { sector, stage });
  };

  const deleteSavedSearch = async (savedSearchId: string) => {
    if (!organization || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    setSavedSearchError("");
    setSavedSearchMessage("");
    try {
      await responseData(await fetch(`/api/vc/api/v1/saved-searches/${encodeURIComponent(savedSearchId)}${organizationQuery}`, { method: "DELETE" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setSavedSearches((current) => current.filter((item) => item.saved_search_id !== savedSearchId));
      setSavedSearchMessage("Saved search removed.");
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setSavedSearchError(error instanceof Error ? error.message : "This search could not be removed.");
    }
  };

  const createCompanyNote = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!organization || !selectedCompany || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    const companyId = selectedCompany.company.company_id;
    const body = (noteDrafts[companyId] || "").trim();
    if (!body) return;
    const previousAttempt = noteIdempotencyKeys.current[companyId];
    const idempotencyKey = previousAttempt?.body === body ? previousAttempt.key : crypto.randomUUID();
    noteIdempotencyKeys.current[companyId] = { key: idempotencyKey, body };
    setNoteBusyCompanyId(companyId);
    setNoteErrors((current) => ({ ...current, [companyId]: "" }));
    setNoteMessages((current) => ({ ...current, [companyId]: "" }));
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/notes${organizationQuery}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
        body: JSON.stringify({ body }),
      }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const note = data.note as CompanyNote;
      setSelectedCompany((current) => current?.company.company_id === companyId
        ? { ...current, notes: [note, ...current.notes.filter((item) => item.note_id !== note.note_id)] }
        : current);
      setNoteDrafts((current) => (current[companyId] || "").trim() === body
        ? { ...current, [companyId]: "" }
        : current);
      setNoteMessages((current) => ({ ...current, [companyId]: "Note added to the shared dossier." }));
      delete noteIdempotencyKeys.current[companyId];
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setNoteErrors((current) => ({ ...current, [companyId]: error instanceof Error ? error.message : "The note could not be saved. Your draft is still here." }));
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setNoteBusyCompanyId(null);
    }
  };

  const createIcDecision = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!organization || !selectedCompany || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    const companyId = selectedCompany.company.company_id;
    const draft = decisionDrafts[companyId] || { outcome: "continue_diligence" as const, rationale: "" };
    const rationale = draft.rationale.trim();
    if (!rationale) return;
    const fingerprint = JSON.stringify({ outcome: draft.outcome, rationale, evaluation_id: selectedCompany.evaluations[0]?.evaluation_id || null });
    const previousAttempt = decisionIdempotencyKeys.current[companyId];
    const idempotencyKey = previousAttempt?.fingerprint === fingerprint ? previousAttempt.key : crypto.randomUUID();
    decisionIdempotencyKeys.current[companyId] = { key: idempotencyKey, fingerprint };
    setDecisionBusyCompanyId(companyId);
    setDecisionErrors((current) => ({ ...current, [companyId]: "" }));
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/decisions${organizationQuery}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
        body: JSON.stringify({
          outcome: draft.outcome,
          rationale,
          evaluation_id: selectedCompany.evaluations[0]?.evaluation_id || null,
        }),
      }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const decision = data.decision as IcDecision;
      setSelectedCompany((current) => current?.company.company_id === companyId
        ? { ...current, decisions: [decision, ...current.decisions.filter((item) => item.decision_id !== decision.decision_id)] }
        : current);
      setDecisionDrafts((current) => {
        const latest = current[companyId];
        if (!latest || latest.rationale.trim() !== rationale || latest.outcome !== draft.outcome) return current;
        return { ...current, [companyId]: { ...latest, rationale: "" } };
      });
      delete decisionIdempotencyKeys.current[companyId];
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") {
        clearRevokedOrganization();
        return;
      }
      setDecisionErrors((current) => ({ ...current, [companyId]: error instanceof Error ? error.message : "The IC decision could not be saved. Your draft is still here." }));
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setDecisionBusyCompanyId(null);
    }
  };

  const saveCompanyTask = async (companyId: string, draft: { title: string; description: string; assigned_to: string; due_at: string }) => {
    if (!organization || !selectedCompany || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    const title = draft.title.trim();
    if (!title) return;
    const draftSnapshot = JSON.stringify(draft);
    const dueDate = draft.due_at ? new Date(draft.due_at) : null;
    if (dueDate && Number.isNaN(dueDate.getTime())) {
      setTaskErrors((current) => ({ ...current, [companyId]: "Choose a valid due date, or clear the date field." }));
      return;
    }
    const dueAt = dueDate?.toISOString() ?? null;
    const payload = { title, description: draft.description.trim(), assigned_to: draft.assigned_to || null, due_at: dueAt };
    const fingerprint = JSON.stringify(payload);
    const previousAttempt = taskIdempotencyKeys.current[companyId];
    const idempotencyKey = previousAttempt?.fingerprint === fingerprint ? previousAttempt.key : crypto.randomUUID();
    taskIdempotencyKeys.current[companyId] = { key: idempotencyKey, fingerprint };
    setTaskBusyCompanyId(companyId);
    setTaskErrors((current) => ({ ...current, [companyId]: "" }));
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/tasks${organizationQuery}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
        body: JSON.stringify(payload),
      }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const task = data.task as CompanyTask;
      setSelectedCompany((current) => current?.company.company_id === companyId
        ? { ...current, tasks: [task, ...current.tasks.filter((item) => item.task_id !== task.task_id)] }
        : current);
      setTaskDrafts((current) => {
        const latest = current[companyId];
        if (latest && JSON.stringify(latest) !== draftSnapshot) return current;
        return { ...current, [companyId]: { ...draft, title: "", description: "", due_at: "" } };
      });
      delete taskIdempotencyKeys.current[companyId];
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") {
        clearRevokedOrganization();
        return;
      }
      setTaskErrors((current) => ({ ...current, [companyId]: error instanceof Error ? error.message : "The task could not be saved. Your draft is still here." }));
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setTaskBusyCompanyId(null);
    }
  };

  const createCompanyTask = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedCompany) return;
    const companyId = selectedCompany.company.company_id;
    await saveCompanyTask(companyId, taskDrafts[companyId] || { title: "", description: "", assigned_to: "", due_at: "" });
  };

  const createClaimReviewTask = async (claim: Claim, evaluation: Evaluation) => {
    if (!selectedCompany || role === "viewer") return;
    const companyId = selectedCompany.company.company_id;
    const artifact = evaluation.artifacts.find((item) => item.artifact_id === claim.source_artifact_id);
    const title = `Review claim: ${claim.claim_text}`.slice(0, 200);
    const provenance = claim.source_page_number
      ? `Deck provenance: ${artifact?.filename || claim.source_artifact_id || "source artifact"}, page ${claim.source_page_number}.`
      : "Deck provenance: unavailable.";
    const excerpts = claim.evidence_references.length
      ? claim.evidence_references.map((item) => `- Evidence ${item.evidence_id}: “${item.supporting_excerpt}”`).join("\n")
      : "- No cited evidence excerpt was attached to this claim.";
    const description = `Follow up on a claim marked ${claim.status} in evaluation ${evaluation.evaluation_id}. This status is a review signal, not an independent verification.\n\nClaim: ${claim.claim_text}\n${provenance}\nCited evidence:\n${excerpts}`.slice(0, 4000);
    const draft = { title, description, assigned_to: "", due_at: "" };
    setTaskDrafts((current) => ({ ...current, [companyId]: draft }));
    await saveCompanyTask(companyId, draft);
  };

  const updateCompanyTaskStatus = async (task: CompanyTask, status: CompanyTask["status"]) => {
    if (!organization || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    const companyId = task.company_id;
    setTaskBusyCompanyId(companyId);
    setTaskErrors((current) => ({ ...current, [companyId]: "" }));
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/tasks/${encodeURIComponent(task.task_id)}${organizationQuery}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_version: task.version, status }),
      }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const updated = data.task as CompanyTask;
      setSelectedCompany((current) => current?.company.company_id === companyId
        ? { ...current, tasks: current.tasks.map((item) => item.task_id === task.task_id ? updated : item) }
        : current);
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string; detail?: unknown };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") {
        clearRevokedOrganization();
        return;
      }
      const detail = typed.detail as { message?: string } | undefined;
      const message = typed.status === 409
        ? detail?.message || "This task changed in another session. Reload the dossier before updating it."
        : error instanceof Error ? error.message : "The task could not be updated.";
      setTaskErrors((current) => ({ ...current, [companyId]: message }));
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setTaskBusyCompanyId(null);
    }
  };

  const downloadIcPackage = async (evaluationId: string, runNumber: number, format: "markdown" | "pdf") => {
    if (!organization || !selectedCompany) return;
    const requestedOrganizationId = organization.id;
    const companyId = selectedCompany.company.company_id;
    const key = `${evaluationId}:${format}`;
    setExportingKey(key);
    setExportError("");
    setExportMessage("");
    setFailedExport(null);
    try {
      const response = await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}/evaluations/${encodeURIComponent(evaluationId)}/export?organizationId=${encodeURIComponent(requestedOrganizationId)}&format=${format}`);
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        const detail = data.detail;
        throw Object.assign(new Error(typeof detail === "string" ? detail : detail?.message || "The IC package could not be exported."), { status: response.status, code: data.error || detail?.code });
      }
      const blob = await response.blob();
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const disposition = response.headers.get("content-disposition") || "";
      const filename = disposition.match(/filename="([A-Za-z0-9._-]+)"/)?.[1] || `vc-brain-run-${runNumber}.${format === "markdown" ? "md" : "pdf"}`;
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setExportMessage(`${format === "markdown" ? "Markdown" : "PDF"} package downloaded.`);
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") {
        clearRevokedOrganization();
        return;
      }
      setExportError(error instanceof Error ? error.message : "The IC package could not be exported.");
      setFailedExport({ evaluationId, runNumber, format });
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setExportingKey(null);
    }
  };

  useEffect(() => {
    const initialOrganizationId = new URLSearchParams(window.location.search).get("organizationId") || undefined;
    const timer = window.setTimeout(() => void loadOrganizations(initialOrganizationId), 0);
    return () => window.clearTimeout(timer);
  }, [loadOrganizations]);
  useEffect(() => {
    if (!organization) return;
    const timer = window.setTimeout(() => void loadCompanies(), 180);
    return () => window.clearTimeout(timer);
  }, [organization, loadCompanies]);
  useEffect(() => {
    if (!organization) return;
    const timer = window.setTimeout(() => void loadRecentJobs(), 0);
    const reconnect = () => void loadRecentJobs();
    window.addEventListener("online", reconnect);
    return () => { window.clearTimeout(timer); window.removeEventListener("online", reconnect); };
  }, [organization, loadRecentJobs]);
  useEffect(() => {
    if (!organization) return;
    const timer = window.setTimeout(() => void loadWatchlists(), 0);
    return () => window.clearTimeout(timer);
  }, [organization, loadWatchlists]);
  useEffect(() => {
    if (!organization) return;
    const timer = window.setTimeout(() => void loadSavedSearches(), 0);
    return () => window.clearTimeout(timer);
  }, [organization, loadSavedSearches]);
  useEffect(() => {
    if (!organization) return;
    const timer = window.setTimeout(() => void loadMembers(), 0);
    return () => window.clearTimeout(timer);
  }, [organization, loadMembers]);

  const openCompany = useCallback(async (companyId: string, historyBehavior: "push" | "none" = "push") => {
    if (!organization) return;
    const requestedOrganizationId = organization.id;
    dossierDismissedRef.current = false;
    setWorkspaceLens("discovery");
    setDossierTab("overview");
    setSelectedCompany(null);
    setLoadingDossier(true);
    setPageError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(companyId)}${organizationQuery}`, { cache: "no-store" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setSelectedCompany(data);
      const url = new URL(window.location.href);
      url.searchParams.delete("view");
      const currentCompanyId = url.searchParams.get("company");
      if (currentCompanyId !== companyId) {
        url.searchParams.set("company", companyId);
        if (historyBehavior === "push") window.history.pushState(null, "", url);
        else window.history.replaceState(null, "", url);
      }
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setPageError(error instanceof Error ? error.message : "Company dossier is unavailable.");
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setLoadingDossier(false);
    }
  }, [organization, organizationQuery, clearRevokedOrganization]);

  useEffect(() => {
    if (!organization) return;
    const restoreDossierFromHistory = () => {
      const view = new URLSearchParams(window.location.search).get("view");
      setWorkspaceLens(view === "decision-lab" ? "decision-lab" : view === "sourcing" ? "sourcing" : "discovery");
      const companyId = new URLSearchParams(window.location.search).get("company");
      if (companyId) {
        void openCompany(companyId, "none");
      } else {
        setSelectedCompany(null);
        setLoadingDossier(false);
        setPageError("");
      }
    };
    window.addEventListener("popstate", restoreDossierFromHistory);
    return () => window.removeEventListener("popstate", restoreDossierFromHistory);
  }, [organization, openCompany]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const view = params.get("view");
    if (view === "decision-lab" || view === "sourcing") setWorkspaceLens(view);
    if (params.get("intake") === "1") {
      setIntakeOpen(true);
      const url = new URL(window.location.href);
      url.searchParams.delete("intake");
      window.history.replaceState(null, "", url);
    }
  }, []);

  useEffect(() => {
    if (
      workspaceLens !== "discovery" ||
      !organization ||
      loadingCompanies ||
      loadingDossier ||
      selectedCompany ||
      dossierDismissedRef.current ||
      companies.length === 0
    ) {
      return;
    }
    if (typeof window !== "undefined" && window.innerWidth < 1024) return;
    const urlCompany = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("company") : null;
    if (urlCompany) return;
    void openCompany(companies[0].company_id, "none");
  }, [workspaceLens, organization, loadingCompanies, loadingDossier, selectedCompany, companies, openCompany]);

  const openSignalPromotion = (signal: SourcingSignal) => {
    if (signal.status !== "accepted" || role === "viewer") return;
    promotionReturnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setPromotionSignal(signal);
    setPromotionValues({ company_name: "", founder_name: "", context: "", external_processing_acknowledged: false });
    setPromotionError("");
    setPromotionDuplicateCandidates(null);
    setPromotionOpen(true);
  };

  const closeSignalPromotion = () => {
    setPromotionOpen(false);
    setPromotionSignal(null);
  };

  useEffect(() => {
    if (!promotionOpen) return;
    const dialog = promotionDialogRef.current;
    if (!dialog) return;
    const focusable = () => Array.from(dialog.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    )).filter((element) => element.offsetParent !== null);
    const firstInput = dialog.querySelector<HTMLElement>('input:not([type="checkbox"]):not([disabled]), textarea:not([disabled]), select:not([disabled])');
    firstInput?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeSignalPromotion();
        return;
      }
      if (event.key !== "Tab") return;
      const elements = focusable();
      if (!elements.length) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = elements[0];
      const last = elements[elements.length - 1];
      const outsideDialog = !dialog.contains(document.activeElement);
      if (event.shiftKey && (document.activeElement === first || outsideDialog)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || outsideDialog)) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      if (promotionReturnFocus.current?.isConnected) promotionReturnFocus.current.focus();
    };
  }, [promotionOpen]);

  const promoteSignalToDiligence = async (
    event?: FormEvent<HTMLFormElement>,
    existingCompany?: { company_id: string; name: string },
    confirmedDistinctCompany = false,
  ) => {
    event?.preventDefault();
    if (!organization || !promotionSignal || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    const requestBody = {
      company_name: existingCompany?.name ?? promotionValues.company_name.trim(),
      ...(existingCompany ? { existing_company_id: existingCompany.company_id } : {}),
      ...(promotionValues.founder_name.trim() ? { founder_name: promotionValues.founder_name.trim() } : {}),
      ...(promotionValues.context.trim() ? { context: promotionValues.context.trim() } : {}),
      external_processing_acknowledged: true as const,
      confirmed_distinct_company: confirmedDistinctCompany,
    };
    const fingerprint = JSON.stringify({ signal_id: promotionSignal.signal_id, ...requestBody });
    const previousAttempt = promotionIdempotencyKeys.current[promotionSignal.signal_id];
    const idempotencyKey = previousAttempt?.fingerprint === fingerprint ? previousAttempt.key : crypto.randomUUID();
    promotionIdempotencyKeys.current[promotionSignal.signal_id] = { key: idempotencyKey, fingerprint };
    setPromotionBusy(true);
    setPromotionError("");
    if (!existingCompany && !confirmedDistinctCompany) {
      setPromotionDuplicateCandidates(null);
      setPromotionMatchCode(null);
    }
    try {
      const response = await fetch(`/api/vc/api/v1/signals/${encodeURIComponent(promotionSignal.signal_id)}/promote${organizationQuery}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
        body: JSON.stringify(requestBody),
      });
      const data = await responseData(response);
      if (response.status !== 202) throw new Error("The diligence record was not queued. Try again.");
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      if (!data.company_id || !data.evaluation_id || !data.job_id) {
        throw new Error("The promotion response was incomplete. Your details are still here; try again.");
      }
      setJob({
        job_id: data.job_id, job_type: "evaluation", status: "queued", current_stage: "thesis_gate", failure: null,
        created_at: new Date().toISOString(), started_at: null, completed_at: null,
        stages: [{ stage: "thesis_gate", status: "queued", failure_code: null }], progress: 0, recovery_actions: ["cancel"],
      });
      setSignals((current) => current.map((item) => item.signal_id === promotionSignal.signal_id ? { ...item, status: "promoted" } : item));
      delete promotionIdempotencyKeys.current[promotionSignal.signal_id];
      setPromotionDuplicateCandidates(null);
      setPromotionMatchCode(null);
      setPromotionValues({ company_name: "", founder_name: "", context: "", external_processing_acknowledged: false });
      closeSignalPromotion();
      await openCompany(data.company_id);
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      if (isOrganizationAccessRevoked(error)) {
        clearRevokedOrganization();
        return;
      }
      const typed = error as Error & { status?: number; detail?: { code?: string; candidates?: CompanyMatchCandidate[] } };
      setPromotionError(typed.message || "The signal could not be promoted. Your details are still here.");
      const matchCode = typed.detail?.code;
      if (typed.status === 409 && ["duplicate_company", "possible_company_matches"].includes(matchCode || "")) {
        setPromotionDuplicateCandidates(typed.detail?.candidates ?? []);
        setPromotionMatchCode(matchCode as "duplicate_company" | "possible_company_matches");
      }
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setPromotionBusy(false);
    }
  };

  const addToWatchlist = async (companyId: string) => {
    if (!organization || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    setWatchlistBusy(true);
    setWatchlistError("");
    setWatchlistMessage("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/watchlists${organizationQuery}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ company_id: companyId }),
      }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      await loadWatchlists();
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setWatchlistMessage(data.created ? "Added to the team watchlist." : "This company is already on the team watchlist.");
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setWatchlistError(error instanceof Error ? error.message : "This company could not be added to the watchlist.");
    } finally { if (activeOrganizationId.current === requestedOrganizationId) setWatchlistBusy(false); }
  };

  const removeFromWatchlist = async (watchlistId: string) => {
    if (!organization || role === "viewer") return;
    const requestedOrganizationId = organization.id;
    setWatchlistBusy(true);
    setWatchlistError("");
    try {
      await responseData(await fetch(`/api/vc/api/v1/watchlists/${encodeURIComponent(watchlistId)}${organizationQuery}`, { method: "DELETE" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setWatchlists((current) => current.filter((item) => item.watchlist_id !== watchlistId));
      setWatchlistMessage("Removed from the team watchlist.");
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setWatchlistError(error instanceof Error ? error.message : "This company could not be removed.");
    } finally { if (activeOrganizationId.current === requestedOrganizationId) setWatchlistBusy(false); }
  };

  useEffect(() => {
    if (!organization) return;
    const companyId = new URLSearchParams(window.location.search).get("company");
    if (!companyId) return;
    const timer = window.setTimeout(() => void openCompany(companyId, "none"), 0);
    return () => window.clearTimeout(timer);
  }, [organization, openCompany]);

  const pollJob = useCallback(async (jobId: string) => {
    if (!organization) return;
    const requestedOrganizationId = organization.id;
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(jobId)}${organizationQuery}`, { cache: "no-store" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setJob(data);
      setJobError("");
      if (["succeeded", "partial", "failed", "cancelled", "awaiting_review"].includes(data.status)) {
        void loadCompanies();
      }
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; code?: string };
      if (typed.status === 401 || typed.code === "no_membership" || typed.code === "membership_not_found") clearRevokedOrganization();
      setJobError(error instanceof Error ? error.message : "Progress could not be refreshed. Your job remains saved.");
    }
  }, [organization, organizationQuery, loadCompanies, clearRevokedOrganization]);

  useEffect(() => {
    if (!job?.job_id || ["succeeded", "partial", "failed", "cancelled", "awaiting_review"].includes(job.status)) return;
    const timer = window.setTimeout(() => void pollJob(job.job_id), 3500);
    return () => window.clearTimeout(timer);
  }, [job, pollJob]);

  const openIntake = () => {
    const activeElement = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    intakeReturnFocus.current = activeElement;
    intakeReturnFocusId.current = activeElement?.id || null;
    setIntakeOpen(true);
  };

  useEffect(() => {
    if (!intakeOpen) return;
    const dialog = intakeDialogRef.current;
    if (!dialog) return;
    const focusable = () => Array.from(dialog.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    )).filter((element) => element.offsetParent !== null);
    const firstInput = dialog.querySelector<HTMLElement>('input:not([type="checkbox"]):not([disabled]), textarea:not([disabled]), select:not([disabled])');
    (firstInput ?? focusable()[0])?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setIntakeOpen(false);
        return;
      }
      if (event.key !== "Tab") return;
      const elements = focusable();
      if (!elements.length) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = elements[0];
      const last = elements[elements.length - 1];
      const outsideDialog = !dialog.contains(document.activeElement);
      if (event.shiftKey && (document.activeElement === first || outsideDialog)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || outsideDialog)) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [intakeOpen]);

  useLayoutEffect(() => {
    if (intakeWasOpen.current && !intakeOpen) {
      const opener = (intakeReturnFocusId.current ? document.getElementById(intakeReturnFocusId.current) : null) ?? intakeReturnFocus.current;
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    }
    intakeWasOpen.current = intakeOpen;
  }, [intakeOpen]);

  const submitIntake = async (
    event: React.FormEvent<HTMLFormElement>,
    intent: "new_company" | "new_deck_version" = "new_company",
    companyId?: string,
    identityDecision: IntakeIdentityDecision = {},
  ) => {
    event.preventDefault();
    if (!organization) return;
    if (!deckFile && !intakeValues.deck_text.trim()) {
      setIntakeError("Add deck text or choose a PDF, TXT, or Markdown file.");
      return;
    }
    const requestedOrganizationId = organization.id;
    setIntakeBusy(true);
    setIntakeError("");
    try {
      const key = crypto.randomUUID();
      const endpoint = deckFile ? "intake/upload" : "intake";
      const headers = new Headers({ "Idempotency-Key": key });
      let body: BodyInit;
      const identityFields = {
        confirmed_distinct_company: identityDecision.confirmed_distinct_company === true,
        confirm_company_alias: identityDecision.confirm_company_alias === true,
      };
      if (deckFile) {
        const form = new FormData();
        Object.entries({ ...intakeValues, intent, company_id: companyId || "", ...identityFields }).forEach(([field, value]) => form.append(field, String(value)));
        form.append("file", deckFile);
        body = form;
      } else {
        headers.set("Content-Type", "application/json");
        body = JSON.stringify({ ...intakeValues, intent, company_id: companyId || null, ...identityFields });
      }
      const data = await responseData(await fetch(`/api/vc/api/v1/${endpoint}${organizationQuery}`, {
        method: "POST", headers, body,
      }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setJob({ job_id: data.job_id, status: "queued", current_stage: "thesis_gate", failure: null, created_at: new Date().toISOString(), started_at: null, completed_at: null, stages: [{ stage: "thesis_gate", status: "queued", failure_code: null }], progress: 0, recovery_actions: ["cancel"] });
      setDuplicateCandidates(null);
      setDuplicateMatchCode(null);
      setIntakeOpen(false);
      setSelectedCompany(null);
      setIntakeValues({ founder_name: "", company_name: "", deck_text: "", sector: "", stage: "", geography: "", external_processing_acknowledged: false });
      setDeckFile(null);
      if (deckFileInput.current) deckFileInput.current.value = "";
      void pollJob(data.job_id);
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      const typed = error as Error & { status?: number; detail?: { code?: string; candidates?: CompanyMatchCandidate[] } };
      if ((error as Error & { status?: number }).status === 403) {
        clearRevokedOrganization();
        return;
      }
      setIntakeError(typed.message);
      const matchCode = typed.detail?.code;
      if (typed.status === 409 && ["duplicate_company", "possible_company_matches", "company_alias_conflict"].includes(matchCode || "")) {
        setDuplicateMatchCode(matchCode as "duplicate_company" | "possible_company_matches" | "company_alias_conflict");
        setDuplicateCandidates(typed.detail?.candidates ?? []);
      }
    } finally {
      if (activeOrganizationId.current === requestedOrganizationId) setIntakeBusy(false);
    }
  };

  const cancelJob = async () => {
    if (!job || !organization) return;
    const requestedOrganizationId = organization.id;
    const jobId = job.job_id;
    try {
      await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(jobId)}${organizationQuery}`, { method: "DELETE" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setJob((current) => current ? { ...current, status: "cancelled", completed_at: new Date().toISOString(), recovery_actions: [] } : current);
      try {
        const latest = await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(jobId)}${organizationQuery}`, { cache: "no-store" })) as JobStatus;
        if (activeOrganizationId.current !== requestedOrganizationId) return;
        setJob(latest);
        setJobError("");
        if (["succeeded", "partial", "failed", "cancelled", "awaiting_review"].includes(latest.status)) void loadCompanies();
      } catch (refreshError) {
        if (activeOrganizationId.current !== requestedOrganizationId) return;
        const typed = refreshError as Error & { status?: number; code?: string };
        if (typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found") {
          clearRevokedOrganization();
          return;
        }
        setJobError(refreshError instanceof Error
          ? `Cancellation was sent, but saved status could not be refreshed. Showing a provisional cancelled state. ${refreshError.message}`
          : "Cancellation was sent, but saved status could not be refreshed. Showing a provisional cancelled state.");
      }
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      if (isOrganizationAccessRevoked(error)) {
        clearRevokedOrganization();
        return;
      }
      setJobError(error instanceof Error ? error.message : "The job could not be cancelled.");
    }
  };

  const retryJob = async () => {
    if (!job || !organization) return;
    const requestedOrganizationId = organization.id;
    setJobError("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/jobs/${encodeURIComponent(job.job_id)}/retry${organizationQuery}`, { method: "POST" }));
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setJob(data);
      void pollJob(job.job_id);
    } catch (error) {
      if (activeOrganizationId.current !== requestedOrganizationId) return;
      setJobError(error instanceof Error ? error.message : "The job could not be retried.");
    }
  };

  const retryPageError = () => {
    const companyId = new URLSearchParams(window.location.search).get("company");
    if (companyId && !selectedCompany) void openCompany(companyId);
    else if (organization) void loadCompanies();
    else void loadOrganizations();
  };

  const isTerminal = job && ["succeeded", "partial", "failed", "cancelled", "awaiting_review"].includes(job.status);
  const changeWorkspaceLens = (next: "discovery" | "sourcing" | "decision-lab") => {
    setWorkspaceLens(next);
    const url = new URL(window.location.href);
    if (next === "discovery") url.searchParams.delete("view");
    else url.searchParams.set("view", next);
    window.history.pushState(null, "", url);
  };

  const initials = currentUser.displayName
    .split(/\s+/)
    .map((part) => part.replace(/[^A-Za-z0-9]/g, "")[0])
    .filter(Boolean)
    .slice(0, 2)
    .join("")
    .toUpperCase() || "VC";

  const companyMonogram = (name: string) =>
    name
      .split(/\s+/)
      .map((part) => part.replace(/[^A-Za-z0-9]/g, "")[0])
      .filter(Boolean)
      .slice(0, 2)
      .join("")
      .toUpperCase() || "CO";

  const awaitingSignalsCount = signals.filter((signal) => signal.status === "raw").length;
  const acceptedSignalsCount = signals.filter((signal) => signal.status === "accepted").length;
  const openTasksCount = selectedCompany?.tasks?.filter((task) => task.status !== "done").length ?? 0;
  const diligenceItemsCount = (selectedCompany?.notes?.length ?? 0) + openTasksCount + (selectedCompany?.decisions?.length ?? 0);

  return <main className="product-shell" data-density={density}>
    <aside className="workspace-sidebar" aria-label="Workspace navigation">
      <div className="sidebar-brand-row">
        <Link className="product-brand" href="/" aria-label="The VC Brain home">
          <span className="brand-mark-wrap"><BrandMark size={24} /></span>
          <span><strong>The VC Brain</strong></span>
        </Link>
        <div className="sidebar-utility-icons">
          <DensityToggle density={density} onToggle={toggleDensity} />
          <ThemeToggle />
        </div>
      </div>

      {organizations.length > 1 ? (
        <label className="product-org-select">
          <span className="sr-only">Investment workspace</span>
          <select value={organization?.id || ""} onChange={(event) => void loadOrganizations(event.target.value)}>
            <option value="" disabled>Select workspace</option>
            {organizations.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
          <ChevronDown size={14} strokeWidth={1.5} />
        </label>
      ) : organization ? (
        <div className="sidebar-org-label">
          <BriefcaseBusiness size={16} strokeWidth={1.5} />
          <span>{organization.name}</span>
        </div>
      ) : null}

      <nav className="sidebar-nav-groups">
        {organization && organization.deletion_status !== "pending" && (
          <div className="sidebar-group" role="group" aria-label="Workspace view">
            <span className="sidebar-group-label">Research</span>
            <button
              type="button"
              className={`sidebar-nav-button ${workspaceLens === "discovery" ? "active" : ""}`}
              aria-pressed={workspaceLens === "discovery"}
              onClick={() => changeWorkspaceLens("discovery")}
            >
              <Search size={16} strokeWidth={1.5} />
              <span>Discovery</span>
              <span className="sidebar-count" aria-hidden="true">{companies.length}</span>
            </button>
            <button
              type="button"
              className={`sidebar-nav-button ${workspaceLens === "sourcing" ? "active" : ""}`}
              aria-pressed={workspaceLens === "sourcing"}
              onClick={() => changeWorkspaceLens("sourcing")}
            >
              <Radar size={16} strokeWidth={1.5} />
              <span>Sourcing</span>
              {awaitingSignalsCount > 0 ? <span className="sidebar-count active" aria-hidden="true">{awaitingSignalsCount}</span> : signals.length > 0 ? <span className="sidebar-count" aria-hidden="true">{signals.length}</span> : null}
            </button>
            <button
              type="button"
              className={`sidebar-nav-button ${workspaceLens === "decision-lab" ? "active" : ""}`}
              aria-pressed={workspaceLens === "decision-lab"}
              onClick={() => changeWorkspaceLens("decision-lab")}
            >
              <Scale size={16} strokeWidth={1.5} />
              <span>Decision Lab</span>
            </button>
            <Link href="/onboarding" className="sidebar-nav-button">
              <FolderPlus size={16} strokeWidth={1.5} />
              <span>New workspace</span>
            </Link>
          </div>
        )}

        <div className="sidebar-group">
          <span className="sidebar-group-label">Workspace</span>
          <FieldGuide />
          {organization && organization.deletion_status !== "pending" && (
            <>
              <SubscriptionPanel organizationId={organization.id} role={role} />
              <ProductSlackNotifications key={`${organization.id}:${role}`} organizationId={organization.id} role={role} readResponse={responseData} onToggle={closeOtherHeaderPopovers} />
            </>
          )}
        </div>

        {role === "admin" && organization && organization.deletion_status !== "pending" && (
          <div className="sidebar-group">
            <span className="sidebar-group-label">Administration</span>
            <ProductBudget key={organization.id} organizationId={organization.id} readResponse={responseData} />
            <ProductInvite organizationId={organization.id} />
            <ProductTeamAccess key={`team:${organization.id}`} organizationId={organization.id} />
            <ProductOrganizationExport key={`export:${organization.id}`} organizationId={organization.id} />
            <ProductOrganizationLifecycle key={`lifecycle:${organization.id}`} organization={organization} onPendingChange={onOrganizationPendingChange} />
          </div>
        )}
      </nav>

      <div className="sidebar-footer">
        <span className="product-user">
          <span className="avatar small neutral">{initials}</span>
          <span>
            <strong>{currentUser.displayName}</strong>
            <small>{role || "Checking access"}</small>
          </span>
        </span>
      </div>
    </aside>

    <div className="workspace-main">
      <header className="product-topbar">
        <div className="topbar-context">
          {organization && organization.deletion_status !== "pending" ? (
            <div className="topbar-breadcrumb">
              <span className="topbar-org-name">{organization.name}</span>
              <span className="topbar-sep" aria-hidden="true">/</span>
              <span className="topbar-view-name">
                {workspaceLens === "discovery" ? "Discovery" : workspaceLens === "sourcing" ? "Sourcing" : "Decision Lab"}
              </span>
            </div>
          ) : organization ? (
            <span className="topbar-org-meta">
              <ShieldCheck size={16} strokeWidth={1.5} />
              <span>{organization.name} access paused</span>
            </span>
          ) : (
            <span className="topbar-org-meta">Workspace setup</span>
          )}
        </div>
        <div className="product-header-actions">
          {organization && organization.deletion_status !== "pending" && (
            <span className="topbar-stat">
              <Activity size={14} strokeWidth={1.5} />
              <span>{companies.length} {companies.length === 1 ? "company" : "companies"}</span>
            </span>
          )}
          {organization && organization.deletion_status !== "pending" && role !== "viewer" && (
            <button id="intake-open-header" className="primary-button" onClick={() => { openIntake(); setIntakeError(""); }}>
              <Plus size={16} strokeWidth={1.5} />
              <span>Add company</span>
            </button>
          )}
        </div>
      </header>

      <div className="workspace-content">
    {organizations.length > 0 && !organization && !loadingOrganizations && <section className="product-org-picker"><span className="section-kicker">Select workspace</span><p>You belong to more than one investment team. Choose where this research should live.</p><div>{organizations.map((item) => <button key={item.id} className="org-choice" onClick={() => void loadOrganizations(item.id)}><BriefcaseBusiness size={16} strokeWidth={1.5} /><span>{item.name}</span><ArrowUpRight size={16} strokeWidth={1.5} /></button>)}</div></section>}

    {loadingOrganizations && !wakingUp && <section className="product-state-card" role="status"><LoaderCircle className="spin" size={16} strokeWidth={1.5} />Checking your private workspace…</section>}
    {wakingUp && <section className="product-state-card" role="status" aria-live="polite"><LoaderCircle className="spin" size={16} strokeWidth={1.5} /><div><strong>Waking up workspace engine (~30–60 s)…</strong><p>The free-tier API spins down when idle. Retrying automatically — no saved work is lost.</p></div><button type="button" className="secondary-button" onClick={() => { wakeRetryCount.current = 0; void loadOrganizations(); }}>Retry now</button></section>}
    {!loadingOrganizations && !wakingUp && !organization && !organizations.length && !pageError && (
      <OnboardingWizard
        userEmail={currentUser.email}
        onCreated={(data, options) => {
          activeOrganizationId.current = data.organization.id;
          const url = new URL(window.location.href);
          url.searchParams.set("organizationId", data.organization.id);
          window.history.replaceState(null, "", url);
          setOrganizations(data.organizations);
          setOrganization(data.organization);
          setRole(data.role);
          if (options?.openIntake) setIntakeOpen(true);
        }}
      />
    )}
    {pageError && <div className="product-error" role="alert"><CircleAlert size={16} strokeWidth={1.5} /><span>{pageError}</span><button className="secondary-button" onClick={retryPageError}>Retry</button></div>}

    {organization?.deletion_status === "pending" && <section className="product-deletion-state" aria-labelledby="deletion-state-title">
      <div className="product-deletion-state-copy"><span className="section-kicker"><ShieldCheck size={16} strokeWidth={1.5} /> Workspace access paused</span><h2 id="deletion-state-title">{organization.name} is scheduled for deletion</h2><p>This workspace is read-only. Its members can no longer run research, send notifications, or change records. An administrator can restore it before the recovery deadline.</p>{organization.purge_after && <p className="deletion-deadline">Permanent deletion is scheduled for <time dateTime={organization.purge_after}>{new Date(organization.purge_after).toLocaleString()}</time>.</p>}</div>
      {role === "admin" && <ProductOrganizationLifecycle key={`lifecycle-pending:${organization.id}`} organization={organization} onPendingChange={onOrganizationPendingChange} />}
    </section>}

    {organization && organization.deletion_status !== "pending" && <section className="product-workarea">
      {workspaceLens === "decision-lab" ? (
        <DecisionLab key={organization.id} companies={companies} organizationId={organization.id} role={role} onOpen={(companyId) => void openCompany(companyId)} onAccessRevoked={clearRevokedOrganization} />
      ) : workspaceLens === "sourcing" ? (
        <div className="sourcing-workspace">
          <div className="product-section-heading">
            <div>
              <h2>Signal sourcing</h2>
              <p>Scan public repositories, research papers, and cohorts, then review every signal before promoting it to diligence</p>
            </div>
            <div className="sourcing-summary-pills">
              <span className="meta-pill">{awaitingSignalsCount} awaiting review</span>
              <span className="meta-pill accent">{acceptedSignalsCount} accepted</span>
              <span className="meta-pill">{signals.length} total</span>
            </div>
          </div>

          <section className="surface-card sourcing-review-panel" aria-label="Tenant sourcing review queue">
            <div className="sourcing-card-header">
              <div>
                <h3>Public source scan</h3>
                <p>GitHub, arXiv, and accelerator cohorts run free. Web sources activate when search spend is enabled.</p>
              </div>
              <div className="sourcing-source-tags" aria-label="Supported scanner sources">
                <span className="source-tag live">GitHub</span>
                <span className="source-tag live">arXiv</span>
                <span className="source-tag live">Accelerators</span>
                <span className="source-tag">Web &amp; X</span>
              </div>
            </div>
            {role !== "viewer" && (
              <div className="scanner-query">
                <label>
                  <Search size={16} strokeWidth={1.5} />
                  <input value={signalQuery} maxLength={500} onChange={(event) => setSignalQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") void runSignalPreview(); }} placeholder="Search thesis, founder, or company" aria-label="Sourcing query" />
                </label>
                <button className="primary-button" disabled={signalBusy || Boolean(signalJob && !["succeeded", "partial", "failed", "cancelled", "awaiting_review"].includes(signalJob.status)) || !signalQuery.trim()} onClick={() => void runSignalPreview()}>
                  {signalBusy ? "Saving…" : signalJob && !["succeeded", "partial", "failed", "cancelled", "awaiting_review"].includes(signalJob.status) ? "Scan in progress…" : "Preview sources"}
                </button>
              </div>
            )}
            {signalJob && <div className="watchlist-row sourcing-job" role="status" aria-live="polite"><span><strong>{labelizeJob(signalJob.status)} ({labelizeJob(signalJob.current_stage || "sources")})</strong><small>{signalJob.failure?.detail || (signalJob.status === "queued" ? "Saved safely and waiting for a sourcing worker." : signalJob.status === "running" ? "Progress is saved and can resume after a service restart." : signalJob.status === "awaiting_review" ? "Review the completed source results before deciding whether to retry." : "Sourcing job status")}</small>{signalJobError && <small className="job-error">{signalJobError}</small>}</span>{signalJob.recovery_actions?.includes("retry") && role !== "viewer" && <button className="secondary-button" onClick={() => void retrySourcingJob()}><RefreshCw size={13} /> Retry scan</button>}{signalJob.recovery_actions?.includes("cancel") && role !== "viewer" && <button className="secondary-button" onClick={() => void cancelSourcingJob()}>Cancel scan</button>}{["succeeded", "partial", "failed", "cancelled", "awaiting_review"].includes(signalJob.status) && <button className="icon-button" aria-label="Dismiss sourcing job status" onClick={() => setSignalJob(null)}><X size={15} /></button>}</div>}
            {signalError && <p className="saved-search-error" role="alert">{signalError}</p>}
            {((signalError.toLowerCase().includes("budget") || signalError.toLowerCase().includes("spending") || signalError.toLowerCase().includes("paid search is disabled")) || ["provider_budget_not_configured", "budget_cap_exceeded"].includes(signalJob?.failure?.code || "")) && role !== "viewer" && <button className="secondary-button" disabled={signalBusy || !signalQuery.trim()} onClick={() => void runSignalPreview(true)}>Run with GitHub, arXiv, and accelerator sources</button>}
            {signalMessage && <p className="saved-search-message" role="status">{signalMessage}</p>}
            {Object.keys(signalCoverageErrors).length > 0 && <p className="watchlist-message signal-coverage" role="status">Partial coverage: {Object.keys(signalCoverageErrors).length} source{Object.keys(signalCoverageErrors).length === 1 ? "" : "s"} unavailable ({Object.keys(signalCoverageErrors).map(labelizeJob).join(", ")}). Successful results are ready for review.</p>}
            {signalSpendUncertain && <p className="saved-search-error signal-uncertain" role="alert">A paid search response may have been lost. Its reserved cost was retained; review before retrying.</p>}
            {signalPreview.length > 0 && <div className="sourcing-queue-list"><div className="watchlist-row sourcing-preview-bar"><strong>{signalPreview.length} preview results</strong><span>{signalAccept.size} accept, {signalDismiss.size} dismiss, {signalPreview.length - signalAccept.size - signalDismiss.size} undecided</span><button className="primary-button" disabled={signalBusy || signalAccept.size + signalDismiss.size !== signalPreview.length} onClick={() => void commitSignalReview()}>Save review</button></div>{signalPreview.map((signal) => { const accepted = signalAccept.has(signal.signal_id), dismissed = signalDismiss.has(signal.signal_id); return <div className="watchlist-row" key={signal.signal_id}><span><strong>{signal.title}</strong><small>{labelizeJob(signal.source)} — score {Math.round(signal.score)} — {signal.summary || "No summary supplied"}</small>{safeHref(signal.source_url) && <a href={safeHref(signal.source_url)!} target="_blank" rel="noreferrer">Inspect source <ArrowUpRightFromSquare size={11} /></a>}</span><div className="signal-row-actions"><button className="secondary-button" aria-pressed={accepted} onClick={() => { setSignalAccept((items) => new Set([...items, signal.signal_id])); setSignalDismiss((items) => { const next = new Set(items); next.delete(signal.signal_id); return next; }); }}>Accept</button><button className="secondary-button" aria-pressed={dismissed} onClick={() => { setSignalDismiss((items) => new Set([...items, signal.signal_id])); setSignalAccept((items) => { const next = new Set(items); next.delete(signal.signal_id); return next; }); }}>Dismiss</button></div></div>; })}</div>}
          </section>

          <section className="surface-card sourcing-stored-card" aria-label="Stored sourcing queue">
            <div className="sourcing-card-header">
              <div>
                <h3>Review queue</h3>
                <p>Accept promising signals to promote them into private company dossiers</p>
              </div>
              <span className="meta-pill">{signals.filter((signal) => signal.status === "raw" || signal.status === "accepted").length} active</span>
            </div>
            <div className="sourcing-queue-list">
              {signals.filter((signal) => signal.status === "raw" || signal.status === "accepted").map((signal) => <div className="watchlist-row" key={signal.signal_id}><span><strong>{signal.title}</strong><small>{labelizeJob(signal.source)}, {dateLabel(signal.observed_at)}, {signal.status}{signal.reviewed_by ? ` — reviewed by ${signal.reviewed_by}` : ""}</small>{safeHref(signal.source_url) && <a href={safeHref(signal.source_url)!} target="_blank" rel="noreferrer">Inspect source <ArrowUpRightFromSquare size={11} /></a>}</span><div className="signal-row-actions">{role !== "viewer" && (signal.status === "accepted" ? <button className="primary-button" disabled={promotionBusy} onClick={() => openSignalPromotion(signal)}>Promote to diligence</button> : <><button className="secondary-button" disabled={signalBusy} onClick={() => void reviewStoredSignal(signal.signal_id, "accepted")}>Accept</button><button className="secondary-button" disabled={signalBusy} onClick={() => void reviewStoredSignal(signal.signal_id, "dismissed")}>Dismiss</button></>)}</div></div>)}
              {!signals.filter((signal) => signal.status === "raw" || signal.status === "accepted").length && <p className="watchlist-empty">No sourcing signals awaiting review. Run a query above to populate this queue.</p>}
            </div>
          </section>
        </div>
      ) : (
      <>
      <div className="product-section-heading">
        <div>
          <h2>Pipeline &amp; dossiers</h2>
          <p>Filter your private deal ledger and inspect primary evidence, partner ratings, and committee notes</p>
        </div>
        {awaitingSignalsCount > 0 && (
          <button type="button" className="secondary-button" onClick={() => changeWorkspaceLens("sourcing")}>
            <Radar size={15} strokeWidth={1.5} />
            <span>{awaitingSignalsCount} sourcing {awaitingSignalsCount === 1 ? "signal" : "signals"} to review</span>
          </button>
        )}
      </div>

      {!loadingCompanies && companies.length === 0 && !query.trim() && !sectorFilter.trim() && !stageFilter.trim() && !pageError && <section className="first-run-panel" aria-labelledby="first-run-title"><div className="first-run-heading"><div><span className="section-kicker">Getting started</span><h3 id="first-run-title">{role === "viewer" ? "Your team’s research will show up here." : "Start with one company you’re curious about."}</h3><p>{role === "viewer" ? "You have read-only access. Ask a workspace admin to add a company or adjust your role if you need to contribute." : "Use a name and a deck or notes you already have. We’ll build a private research record around what you provide."}</p></div></div><div className="first-run-steps"><article><span>Step 1</span><div><strong>{role === "viewer" ? "Explore when records arrive" : "Add a company"}</strong><small>{role === "viewer" ? "Open a company to review its evidence, notes, and decisions." : "Start an intake with founder details and deck text or a file."}</small></div>{role !== "viewer" && <button id="intake-open-first-run" type="button" className="first-run-action" onClick={() => { openIntake(); setIntakeError(""); }}>Start intake <ArrowUpRight size={14} strokeWidth={1.5} /></button>}</article><article><span>Step 2</span><div><strong>{role === "admin" ? "Invite your team" : role === "member" ? "Share the workspace" : "Keep your admin in the loop"}</strong><small>{role === "admin" ? "Create an email-matched invitation from the Invite control in the sidebar." : role === "member" ? "Research, notes, and decisions are shared with your fund." : "An admin can invite collaborators or change access."}</small></div>{role === "admin" && <span className="first-run-hint"><UserPlus size={14} strokeWidth={1.5} /> Invite in sidebar</span>}</article><article><span>Step 3</span><div><strong>Follow the evidence</strong><small>Review source trails and claims, then add notes, tasks, or a watchlist.</small></div></article></div><p className="first-run-footnote"><ShieldCheck size={16} strokeWidth={1.5} /> This workspace is live and starts empty. No sample companies or research are shown.</p></section>}

      {job && <section className={`job-banner ${isTerminal ? "terminal" : ""}`} aria-live="polite"><span className="job-pulse" /><div className="job-banner-copy"><strong>{labelizeJob(job.status)} — {job.current_stage ? labelizeJob(job.current_stage) : "Saved job"}</strong><small>{job.status === "queued" ? "Saved safely and waiting for an evaluation worker to claim it." : job.failure?.detail || (isTerminal ? "The saved job has reached a terminal state." : "Progress is saved and will resume if the service restarts.")}</small>{jobError && <small className="job-error">{jobError}</small>}<div className="job-progress" role="progressbar" aria-label="Evaluation progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((job.progress ?? 0) * 100)}><span style={{ width: `${Math.round((job.progress ?? 0) * 100)}%` }} /></div>{(job.stages ?? []).length > 0 && <span className="job-stage-list">{(job.stages ?? []).map((stage) => `${labelizeJob(stage.stage)}: ${labelizeJob(stage.status)}`).join("  /  ")}</span>}</div>{!isTerminal && role !== "viewer" && job.recovery_actions?.includes("cancel") && <button className="secondary-button" onClick={cancelJob}>Cancel</button>}{isTerminal && role !== "viewer" && job.recovery_actions?.includes("retry") && <button className="secondary-button" onClick={retryJob}><RefreshCw size={13} /> Retry stages</button>}{isTerminal && <button className="icon-button" aria-label="Dismiss job status" onClick={() => setJob(null)}><X size={15} /></button>}</section>}

      <div className="product-columns">
        <section className="product-list-panel" aria-label="Company search results">
          <div className="surface-card pipeline-card">
            <form className="command-filter-bar" onSubmit={(event) => { event.preventDefault(); setNextCursor(null); void loadCompanies(); }}>
              <label className="command-search-input">
                <Search size={16} strokeWidth={1.5} />
                <input value={query} onChange={(event) => setQuery(event.target.value)} aria-label="Search company names" placeholder="Search companies" />
              </label>
              <input className="command-filter-input" value={sectorFilter} onChange={(event) => setSectorFilter(event.target.value)} aria-label="Filter by sector" placeholder="Sector" maxLength={120} />
              <input className="command-filter-input" value={stageFilter} onChange={(event) => setStageFilter(event.target.value)} aria-label="Filter by stage" placeholder="Stage" maxLength={80} />
              <button type="submit" className="secondary-button">Filter</button>
            </form>

            <div className="company-view-toolbar">
              <span className="toolbar-count">{companies.length} {companies.length === 1 ? "company" : "companies"}</span>
              <div className="company-view-toggle" role="group" aria-label="Company result view">
                <button type="button" aria-pressed={discoveryView === "list"} onClick={() => setDiscoveryView("list")}><Rows3 size={14} strokeWidth={1.5} /> List</button>
                <button type="button" aria-pressed={discoveryView === "map"} onClick={() => setDiscoveryView("map")}><Radar size={14} strokeWidth={1.5} /> Map</button>
              </div>
            </div>

            {loadingCompanies && <div className="product-state-card compact" role="status"><LoaderCircle className="spin" size={16} strokeWidth={1.5} />Loading companies…</div>}
            {!loadingCompanies && !companies.length && !pageError && <div className="product-empty"><h3>{query.trim() || sectorFilter.trim() || stageFilter.trim() ? "No matching companies" : "No companies in your pipeline"}</h3><p>{query.trim() || sectorFilter.trim() || stageFilter.trim() ? "Try broadening the name, sector, or stage filter." : "Add a company with a pitch deck or notes to open your first evidence dossier."}</p>{query.trim() || sectorFilter.trim() || stageFilter.trim() ? <button className="secondary-button" onClick={() => { setQuery(""); setSectorFilter(""); setStageFilter(""); setNextCursor(null); void loadCompanies(null, "", { sector: "", stage: "" }); }}>Clear filters</button> : role !== "viewer" && <button id="intake-open-empty" className="primary-button" onClick={() => openIntake()}><Plus size={16} strokeWidth={1.5} /> Add first company</button>}</div>}
            {discoveryView === "list" ? (
              <div className="company-result-list">
                {companies.map((company) => {
                  const isActive = selectedCompany?.company.company_id === company.company_id;
                  return (
                    <button
                      className={`company-result ${isActive ? "active" : ""}`}
                      aria-current={isActive ? "true" : undefined}
                      key={company.company_id}
                      onClick={() => void openCompany(company.company_id)}
                    >
                      <span className="company-monogram" aria-hidden="true">{companyMonogram(company.name)}</span>
                      <span className="company-main">
                        <strong>{company.name}</strong>
                        <span className="company-meta-tags">
                          {company.sector && <span>{company.sector}</span>}
                          {company.stage && <span>{company.stage}</span>}
                          {company.geography && <span>{company.geography}</span>}
                          {!company.sector && !company.stage && !company.geography && <span>Profile pending</span>}
                        </span>
                      </span>
                      <span className="company-row-right">
                        {company.pipeline_stage && <span className="stage-chip">{labelizeJob(company.pipeline_stage)}</span>}
                        <span className="company-updated">{dateLabel(company.updated_at)}</span>
                      </span>
                    </button>
                  );
                })}
              </div>
            ) : companies.length > 0 ? (
              <div className="discovery-map-frame">
                <DiscoveryMap companies={companies} onOpen={(companyId) => void openCompany(companyId)} />
              </div>
            ) : (
              <p className="saved-search-empty">Add or filter companies to plot them on the map.</p>
            )}
            {nextCursor && !loadingCompanies && <div className="pipeline-card-footer"><button className="secondary-button product-load-more" onClick={() => void loadCompanies(nextCursor)}><ArrowDownRight size={16} strokeWidth={1.5} /> Load more companies</button></div>}
          </div>

          <section className="surface-card research-tools-card" aria-label="Search tools">
            <div className="card-tab-bar" role="tablist" aria-label="Search tools">
              <button type="button" role="tab" aria-selected={researchTab === "saved"} className={researchTab === "saved" ? "active" : ""} onClick={() => setResearchTab("saved")}>
                Saved filters <span className="tab-count">{savedSearches.length}</span>
              </button>
              <button type="button" role="tab" aria-selected={researchTab === "semantic"} className={researchTab === "semantic" ? "active" : ""} onClick={() => setResearchTab("semantic")}>
                Semantic search
              </button>
              <button type="button" role="tab" aria-selected={researchTab === "nl"} className={researchTab === "nl" ? "active" : ""} onClick={() => setResearchTab("nl")}>
                Natural-language filter
              </button>
            </div>
            <div className="research-tools-body">
              {researchTab === "saved" && (
                <section className="saved-search-panel" aria-label="Saved searches">
                  {role !== "viewer" && <form className="saved-search-form" onSubmit={(event) => void saveCurrentSearch(event)}><label className="sr-only" htmlFor="saved-search-name">Name this filter</label><input id="saved-search-name" required maxLength={120} value={savedSearchName} onChange={(event) => setSavedSearchName(event.target.value)} placeholder="Name current filter" /><button className="secondary-button" disabled={savingSearch || !savedSearchName.trim()}>{savingSearch ? "Saving…" : "Save filter"}</button></form>}
                  {savedSearchError && <p className="saved-search-error" role="alert">{savedSearchError}</p>}
                  {savedSearchMessage && <p className="saved-search-message" role="status">{savedSearchMessage}</p>}
                  {savedSearches.length > 0 && <ul className="saved-search-list">{savedSearches.map((savedSearch) => <li key={savedSearch.saved_search_id}><button className="saved-search-apply" onClick={() => applySavedSearch(savedSearch)}><Search size={14} strokeWidth={1.5} /><span><strong>{savedSearch.name}</strong><small>{savedSearch.query || "All companies"}</small></span></button>{role !== "viewer" && <button className="icon-button" aria-label={`Remove saved search ${savedSearch.name}`} onClick={() => void deleteSavedSearch(savedSearch.saved_search_id)}><X size={14} strokeWidth={1.5} /></button>}</li>)}</ul>}
                  {!savedSearches.length && !savedSearchError && <p className="saved-search-empty">Save the active filters above to reuse them in one click.</p>}
                </section>
              )}
              {researchTab === "semantic" && (
                <SemanticSearchPanel key={`semantic:${organization.id}`} organizationId={organization.id} onOpenCompany={(companyId) => void openCompany(companyId)} />
              )}
              {researchTab === "nl" && (
                <NlSearchBar key={`nl:${organization.id}`} organizationId={organization.id} onOpenCompany={(companyId) => void openCompany(companyId)} />
              )}
            </div>
          </section>

          <section className="surface-card watchlist-panel"><header><div><h3>Watchlist <span>{watchlists.length}</span></h3><small>Daily public checks queue automatically when the worker is awake</small></div></header>{watchlistError && <p className="watchlist-error" role="alert">{watchlistError}</p>}{watchlistMessage && <p className="watchlist-message" role="status">{watchlistMessage}</p>}{!watchlists.length && !watchlistError && <p className="watchlist-empty">Watchlisted companies are checked daily when the worker and provider budget are available.</p>}{watchlists.map((item) => <div className="watchlist-row" key={item.watchlist_id}><button className="text-button" onClick={() => void openCompany(item.company_id)}>{item.company_name}</button><small>{item.latest_status === "unavailable" ? `${watchlistUnavailableLabel(item.latest_error_code)}${item.latest_observed_at ? ` · ${dateLabel(item.latest_observed_at)}` : ""}` : item.latest_status === "empty" ? `Checked · no indexed results${item.latest_observed_at ? ` · ${dateLabel(item.latest_observed_at)}` : ""}` : item.latest_status === "available" ? `Checked · ${item.latest_results.length} results${item.latest_observed_at ? ` · ${dateLabel(item.latest_observed_at)}` : ""}` : "Queued for first refresh"}{item.next_refresh_at ? ` · Next ${dateLabel(item.next_refresh_at)}` : ""}</small>{item.latest_results?.length > 0 && <div className="watchlist-results">{item.latest_results.slice(0, 3).map((result) => safeHref(result.url) && <a className="watchlist-result" key={result.url} href={safeHref(result.url)!} target="_blank" rel="noreferrer">{result.title}<ArrowUpRightFromSquare size={11} /></a>)}</div>}{item.latest_status === "unavailable" && item.last_success_results.length > 0 && <div className="watchlist-prior-success"><strong>Last successful check · {item.last_success_observed_at ? dateLabel(item.last_success_observed_at) : "date unavailable"}</strong><div className="watchlist-results">{item.last_success_results.slice(0, 3).map((result) => safeHref(result.url) && <a className="watchlist-result" key={result.url} href={safeHref(result.url)!} target="_blank" rel="noreferrer">{result.title}<ArrowUpRightFromSquare size={11} /></a>)}</div></div>}<WatchlistChange change={item.latest_change} safeHref={safeHref} />{role !== "viewer" && <button className="icon-button" disabled={watchlistBusy} aria-label={`Remove ${item.company_name} from watchlist`} onClick={() => void removeFromWatchlist(item.watchlist_id)}><X size={14} strokeWidth={1.5} /></button>}</div>)}</section>
        </section>

        <aside className="product-dossier-panel" aria-label="Company dossier">
          {loadingDossier && <div className="product-state-card compact dossier-loading" role="status"><LoaderCircle className="spin" size={16} strokeWidth={1.5} />Loading company dossier…</div>}
          {!selectedCompany && !loadingDossier && <div className="dossier-placeholder"><span className="dossier-stamp"><FileSearch size={18} strokeWidth={1.5} /></span><h3>Select a company</h3><p>Open any row in the pipeline to inspect its stage, partner conviction, diligence tasks, memos, and source trail.</p></div>}
          {selectedCompany && <div className="dossier-content">
            <div className="dossier-sticky-head">
              <div className="dossier-header">
                <span className="section-kicker">Company dossier</span>
                <div className="dossier-actions">
                  {watchlists.some((item) => item.company_id === selectedCompany.company.company_id) ? <span className="watching-badge"><Check size={13} strokeWidth={1.75} /> Watching</span> : role !== "viewer" && <button className="secondary-button compact-btn" disabled={watchlistBusy} onClick={() => void addToWatchlist(selectedCompany.company.company_id)}><Plus size={13} /> Watch</button>}
                  <button className="icon-button" aria-label="Close dossier" onClick={() => { dossierDismissedRef.current = true; const url = new URL(window.location.href); url.searchParams.delete("company"); window.history.replaceState(null, "", url); setSelectedCompany(null); }}><X size={16} strokeWidth={1.5} /></button>
                </div>
              </div>
              <h3>{selectedCompany.company.name}</h3>
              <div className="dossier-meta-row">
                {selectedCompany.company.sector && <span className="meta-pill">{selectedCompany.company.sector}</span>}
                {selectedCompany.company.stage && <span className="meta-pill">{selectedCompany.company.stage}</span>}
                {selectedCompany.company.geography && <span className="meta-pill">{selectedCompany.company.geography}</span>}
                {safeHref(selectedCompany.company.website_url) && <a className="dossier-source-link" href={safeHref(selectedCompany.company.website_url)!} target="_blank" rel="noreferrer">Website <ArrowUpRightFromSquare size={12} /></a>}
              </div>
              <div className="dossier-tab-bar" role="tablist" aria-label="Dossier sections">
                <button type="button" role="tab" aria-selected={dossierTab === "overview"} className={dossierTab === "overview" ? "active" : ""} onClick={() => setDossierTab("overview")}>
                  Overview
                </button>
                <button type="button" role="tab" aria-selected={dossierTab === "diligence"} className={dossierTab === "diligence" ? "active" : ""} onClick={() => setDossierTab("diligence")}>
                  Notes &amp; IC <span className="tab-count">{diligenceItemsCount}</span>
                </button>
                <button type="button" role="tab" aria-selected={dossierTab === "evaluations"} className={dossierTab === "evaluations" ? "active" : ""} onClick={() => setDossierTab("evaluations")}>
                  Evaluations <span className="tab-count">{selectedCompany.evaluations.length}</span>
                </button>
              </div>
            </div>

            <div className="dossier-body">
              {dossierTab === "overview" && (
                <>
                  <CompanyStageEditor key={`stage:${organization.id}:${selectedCompany.company.company_id}`} isOrganizationActive={() => activeOrganizationId.current === organization.id} companyId={selectedCompany.company.company_id} organizationId={organization.id} pipelineStage={selectedCompany.company.pipeline_stage} version={selectedCompany.company.version} role={role} onSaved={(company) => { if (activeOrganizationId.current !== organization.id) return; setSelectedCompany((current) => current?.company.company_id === selectedCompany.company.company_id ? { ...current, company: { ...current.company, pipeline_stage: company.pipeline_stage, version: company.version } } : current); setCompanies((current) => current.map((item) => item.company_id === selectedCompany.company.company_id ? { ...item, pipeline_stage: company.pipeline_stage } : item)); }} onAccessRevoked={() => { if (activeOrganizationId.current === organization.id) clearRevokedOrganization(); }} />
                  <CompanyRatingPanel key={`rating:${organization.id}:${selectedCompany.company.company_id}`} isOrganizationActive={() => activeOrganizationId.current === organization.id} companyId={selectedCompany.company.company_id} organizationId={organization.id} currentUserEmail={currentUser.email} role={role} ratings={selectedCompany.ratings ?? []} onSaved={(rating) => { if (activeOrganizationId.current !== organization.id) return; setSelectedCompany((current) => current?.company.company_id === selectedCompany.company.company_id ? { ...current, ratings: [rating, ...current.ratings.filter((item) => item.rater_user_id !== rating.rater_user_id)] } : current); }} onAccessRevoked={() => { if (activeOrganizationId.current === organization.id) clearRevokedOrganization(); }} />
                  <TrackedMetrics key={`metrics:${organization.id}:${selectedCompany.company.company_id}`} companyId={selectedCompany.company.company_id} organizationId={organization.id} role={role} evidence={selectedCompany.evaluations.flatMap((evaluation) => evaluation.evidence)} isOrganizationActive={() => activeOrganizationId.current === organization.id} onAccessRevoked={() => { if (activeOrganizationId.current === organization.id) clearRevokedOrganization(); }} />
                  <InvestorChat key={`chat:${organization.id}:${selectedCompany.company.company_id}`} companyId={selectedCompany.company.company_id} companyName={selectedCompany.company.name} organizationId={organization.id} role={role} isOrganizationActive={() => activeOrganizationId.current === organization.id} onAccessRevoked={() => { if (activeOrganizationId.current === organization.id) clearRevokedOrganization(); }} />
                  {role !== "viewer" && <SemanticIndexAction key={`${organization.id}:${selectedCompany.company.company_id}:company`} organizationId={organization.id} companyId={selectedCompany.company.company_id} entityType="company" label="Index company summary for semantic search" />}
                </>
              )}

              {dossierTab === "diligence" && (
                <>
                  <section className="company-notes" aria-label="Shared company notes"><header><div><span className="section-kicker"><MessageSquareText size={13} /> Team context</span><h4>Shared notes <span>{selectedCompany.notes?.length ?? 0}</span></h4></div><small>Attributed to the signed-in teammate</small></header>{selectedCompany.notes?.map((note) => <article className="company-note" key={note.note_id}><p>{note.body}</p><small>{note.author_id.replace(/^user:/, "")} — {dateLabel(note.created_at)}</small></article>)}{!selectedCompany.notes?.length && <p className="company-notes-empty">No team notes yet. Add context that should travel with this company.</p>}{role !== "viewer" && <form className="company-note-form" onSubmit={(event) => void createCompanyNote(event)}><label className="sr-only" htmlFor="company-note-draft">Add a shared note</label><textarea id="company-note-draft" rows={3} maxLength={10000} value={noteDrafts[selectedCompany.company.company_id] || ""} onChange={(event) => setNoteDrafts((current) => ({ ...current, [selectedCompany.company.company_id]: event.target.value }))} placeholder="Add a sourcing note, diligence question, or partner context" /><div><small>{(noteDrafts[selectedCompany.company.company_id] || "").length}/10,000</small><button className="secondary-button" disabled={noteBusyCompanyId === selectedCompany.company.company_id || !(noteDrafts[selectedCompany.company.company_id] || "").trim()}>{noteBusyCompanyId === selectedCompany.company.company_id ? "Saving…" : "Add note"}</button></div>{noteErrors[selectedCompany.company.company_id] && <p className="company-note-error" role="alert">{noteErrors[selectedCompany.company.company_id]} Your draft is still here.</p>}{noteMessages[selectedCompany.company.company_id] && <p className="company-note-message" role="status">{noteMessages[selectedCompany.company.company_id]}</p>}</form>}</section>
                  <section className="company-task-panel" aria-label="Diligence tasks"><header><div><span className="section-kicker">Shared diligence queue</span><h4>Tasks <span>{openTasksCount} open</span></h4></div><small>Assigned work stays with this company</small></header>{selectedCompany.tasks?.map((task) => <div className="company-task-item" key={task.task_id}><article className="company-task-row"><div className="company-task-copy"><strong>{task.title}</strong>{task.description && <p>{task.description}</p>}<small>{task.assignee_name ? `Assigned to ${task.assignee_name}` : "Unassigned"}{task.due_at ? `, due ${dateLabel(task.due_at)}` : ""} (v{task.version})</small></div><select aria-label={`Update ${task.title} status`} disabled={role === "viewer" || taskBusyCompanyId === selectedCompany.company.company_id} value={task.status} onChange={(event) => void updateCompanyTaskStatus(task, event.target.value as CompanyTask["status"])}><option value="open">Open</option><option value="in_progress">In progress</option><option value="blocked">Blocked</option><option value="done">Done</option></select></article><CompanyTaskEditor key={`${organization.id}:${task.task_id}`} task={task} organizationId={organization.id} members={members} role={role} isOrganizationActive={() => activeOrganizationId.current === organization.id} onUpdated={(updated) => { if (activeOrganizationId.current !== organization.id) return; setSelectedCompany((current) => current?.company.company_id === selectedCompany.company.company_id ? { ...current, tasks: current.tasks.map((item) => item.task_id === updated.task_id ? updated : item) } : current); }} onAccessRevoked={() => { if (activeOrganizationId.current === organization.id) clearRevokedOrganization(); }} /></div>)}{!selectedCompany.tasks?.length && <p className="company-notes-empty">No diligence tasks yet. Turn a question into a clear next step and owner.</p>}{taskErrors[organization?.id || ""] && <p className="company-note-error" role="alert">{taskErrors[organization?.id || ""]}</p>}{taskErrors[selectedCompany.company.company_id] && <p className="company-note-error" role="alert">{taskErrors[selectedCompany.company.company_id]} <button className="text-button" onClick={() => void openCompany(selectedCompany.company.company_id)}>Reload dossier</button></p>}{role !== "viewer" && <form className="company-task-form" onSubmit={(event) => void createCompanyTask(event)}><label>Task title<input required maxLength={200} value={taskDrafts[selectedCompany.company.company_id]?.title || ""} onChange={(event) => setTaskDrafts((current) => ({ ...current, [selectedCompany.company.company_id]: { title: event.target.value, description: current[selectedCompany.company.company_id]?.description || "", assigned_to: current[selectedCompany.company.company_id]?.assigned_to || "", due_at: current[selectedCompany.company.company_id]?.due_at || "" } }))} placeholder="Validate the three design partners" /></label><label>Owner (optional)<select value={taskDrafts[selectedCompany.company.company_id]?.assigned_to || ""} onChange={(event) => setTaskDrafts((current) => ({ ...current, [selectedCompany.company.company_id]: { title: current[selectedCompany.company.company_id]?.title || "", description: current[selectedCompany.company.company_id]?.description || "", assigned_to: event.target.value, due_at: current[selectedCompany.company.company_id]?.due_at || "" } }))}><option value="">Unassigned</option>{members.map((member) => <option key={member.user_id} value={member.user_id}>{member.display_name} ({member.role})</option>)}</select></label><label>Due date<input type="datetime-local" value={taskDrafts[selectedCompany.company.company_id]?.due_at || ""} onChange={(event) => setTaskDrafts((current) => ({ ...current, [selectedCompany.company.company_id]: { title: current[selectedCompany.company.company_id]?.title || "", description: current[selectedCompany.company.company_id]?.description || "", assigned_to: current[selectedCompany.company.company_id]?.assigned_to || "", due_at: event.target.value } }))} /></label><label>Context<textarea rows={2} maxLength={4000} value={taskDrafts[selectedCompany.company.company_id]?.description || ""} onChange={(event) => setTaskDrafts((current) => ({ ...current, [selectedCompany.company.company_id]: { title: current[selectedCompany.company.company_id]?.title || "", description: event.target.value, assigned_to: current[selectedCompany.company.company_id]?.assigned_to || "", due_at: current[selectedCompany.company.company_id]?.due_at || "" } }))} placeholder="What evidence or answer will complete this?" /></label><button className="secondary-button" disabled={taskBusyCompanyId === selectedCompany.company.company_id || !(taskDrafts[selectedCompany.company.company_id]?.title || "").trim()}>{taskBusyCompanyId === selectedCompany.company.company_id ? "Saving task…" : "Add diligence task"}</button></form>}</section>
                  <section className="ic-decision-panel" aria-label="Investment committee record"><header><div><span className="section-kicker">Partner room</span><h4>IC decisions <span>{selectedCompany.decisions?.length ?? 0}</span></h4></div><small>Append-only ({selectedCompany.evaluations.length ? "linked to latest evaluation" : "no evaluation linked yet"})</small></header>{selectedCompany.decisions?.map((decision) => <article className="ic-decision-card" key={decision.decision_id}><div><strong>{labelizeJob(decision.outcome)}</strong><small>{decision.decided_by.replace(/^user:/, "")} — {dateLabel(decision.decided_at)}</small></div><p>{decision.rationale}</p>{decision.evaluation_id && <small>Evaluation {decision.evaluation_id.slice(0, 8)}</small>}</article>)}{!selectedCompany.decisions?.length && <p className="ic-decision-empty">No partner decision recorded yet. Keep the decision separate from the model’s assessment.</p>}{role !== "viewer" && <form className="ic-decision-form" onSubmit={(event) => void createIcDecision(event)}><label>Decision<select value={decisionDrafts[selectedCompany.company.company_id]?.outcome || "continue_diligence"} onChange={(event) => setDecisionDrafts((current) => ({ ...current, [selectedCompany.company.company_id]: { outcome: event.target.value as "invest" | "pass" | "continue_diligence" | "defer", rationale: current[selectedCompany.company.company_id]?.rationale || "" } }))}><option value="continue_diligence">Continue diligence</option><option value="invest">Invest</option><option value="pass">Pass</option><option value="defer">Defer</option></select></label><label>Partner rationale<textarea required maxLength={10000} rows={3} value={decisionDrafts[selectedCompany.company.company_id]?.rationale || ""} onChange={(event) => setDecisionDrafts((current) => ({ ...current, [selectedCompany.company.company_id]: { outcome: current[selectedCompany.company.company_id]?.outcome || "continue_diligence", rationale: event.target.value } }))} placeholder="Record the human reasoning and any conditions" /></label><small className="ic-decision-immutability">This creates an attributed record. The AI assessment is not the partner decision.</small><button className="secondary-button" disabled={decisionBusyCompanyId === selectedCompany.company.company_id || !(decisionDrafts[selectedCompany.company.company_id]?.rationale || "").trim()}>{decisionBusyCompanyId === selectedCompany.company.company_id ? "Recording…" : "Record IC decision"}</button>{decisionErrors[selectedCompany.company.company_id] && <p className="company-note-error" role="alert">{decisionErrors[selectedCompany.company.company_id]} Your draft is still here.</p>}</form>}</section>
                </>
              )}

              {dossierTab === "evaluations" && (
                <>
                  {!selectedCompany.evaluations.length && <div className="dossier-empty"><p>No evaluation runs yet</p><small>Upload a pitch deck via Add company to run claim verification and generate an investment memo.</small></div>}
                  {selectedCompany.evaluations.map((evaluation) => <article className="evaluation-card" key={`${evaluation.evaluation_id}:${evaluation.run_number}`}><div className="evaluation-heading"><span>Run {evaluation.run_number}</span><strong>{labelizeJob(evaluation.status)}</strong></div><small>{dateLabel(evaluation.created_at)}</small>{role !== "viewer" && ["succeeded", "partial"].includes(evaluation.status) && <SemanticIndexAction key={`${organization.id}:${evaluation.evaluation_id}:evaluation`} organizationId={organization.id} companyId={selectedCompany.company.company_id} entityType="evaluation" evaluationId={evaluation.evaluation_id} label="Index evaluation summary for semantic search" />}<div className="ic-package-actions"><button className="secondary-button" disabled={exportingKey === `${evaluation.evaluation_id}:markdown`} onClick={() => void downloadIcPackage(evaluation.evaluation_id, evaluation.run_number, "markdown")}><Download size={13} /> {exportingKey === `${evaluation.evaluation_id}:markdown` ? "Building…" : "Markdown"}</button><button className="secondary-button" disabled={exportingKey === `${evaluation.evaluation_id}:pdf`} onClick={() => void downloadIcPackage(evaluation.evaluation_id, evaluation.run_number, "pdf")}><Download size={13} /> {exportingKey === `${evaluation.evaluation_id}:pdf` ? "Building…" : "PDF"}</button></div>{exportError && failedExport?.evaluationId === evaluation.evaluation_id && <p className="company-note-error" role="alert">{exportError} <button type="button" className="text-button" onClick={() => void downloadIcPackage(failedExport.evaluationId, failedExport.runNumber, failedExport.format)}>Try {failedExport.format === "markdown" ? "Markdown" : "PDF"} again</button></p>}{exportMessage && <p className="company-note-message" role="status">{exportMessage}</p>}
                    {evaluation.result && typeof evaluation.result === "object" && <p className="evaluation-summary">{String((evaluation.result as Record<string, unknown>).assessment_status || "Evaluation result")}</p>}
                    {(() => { const visual = visualAnalysisFor(evaluation.result); const visualArtifact = evaluation.artifacts.find((item) => item.artifact_id === visual?.artifact_id); return visual && <div className="evidence-section visual-observations"><h4>Deck visuals <span>{visual.observations.length} observations</span></h4><p className="visual-analysis-notice">{visual.notice || "Visual interpretation is model-assisted and unverified; it is not independent evidence."}</p>{visual.status !== "succeeded" && <p className="saved-search-empty">Visual review {labelizeJob(visual.status)}. Text and other evidence remain available.</p>}{visual.observations.map((item, index) => { const artifact = evaluation.artifacts.find((candidate) => candidate.artifact_id === item.artifact_id) || visualArtifact; return <article className="source-card" key={`${item.page_number}:${index}`}><span>Unverified visual observation, page {item.page_number}</span><p>{item.observation}</p>{artifact && <button type="button" className="text-button" onClick={() => setArtifactFocus({ artifactId: artifact.artifact_id, page: item.page_number, nonce: Date.now() })}>Open deck page {item.page_number}</button>}</article>; })}</div>; })()}
                    <MemoRevisionPanel key={`${organization!.id}:${evaluation.evaluation_id}:${evaluation.run_number}`} evaluation={evaluation} organizationId={organization!.id} role={role} onAccessRevoked={() => { if (activeOrganizationId.current === organization!.id) clearRevokedOrganization(); }} />
                    {evaluation.artifacts.map((artifact) => { const focusRequest = artifactFocus?.artifactId === artifact.artifact_id ? artifactFocus : undefined; return <ArtifactReview key={`${artifact.artifact_id}:${focusRequest?.nonce ?? "base"}`} artifact={artifact} organizationId={organization!.id} focusRequest={focusRequest} />; })}
                    {evaluation.claims.length > 0 && <div className="evidence-section"><h4>Claim ledger <span>{evaluation.claims.length}</span></h4>{evaluation.claims.map((claim) => <div className="claim-card" key={claim.claim_id}><span className={`claim-status ${claim.status}`}>{labelizeJob(claim.status)}</span><p>{claim.claim_text}</p><small>Model view: {claim.model_confidence == null ? "Unavailable" : `${Math.round(claim.model_confidence * 100)}%`}</small>{claim.source_artifact_id && claim.source_page_number && <button type="button" className="text-button" onClick={() => setArtifactFocus({ artifactId: claim.source_artifact_id!, page: claim.source_page_number!, nonce: Date.now() })}>Open deck page {claim.source_page_number}</button>}{claim.evidence_references.map((reference) => <blockquote key={reference.evidence_id}>{reference.supporting_excerpt}</blockquote>)}{role !== "viewer" && ["contradicted", "unverifiable", "unverified"].includes(claim.status) && <button type="button" className="secondary-button" disabled={taskBusyCompanyId === selectedCompany.company.company_id} onClick={() => void createClaimReviewTask(claim, evaluation)}>{taskBusyCompanyId === selectedCompany.company.company_id ? "Creating follow-up…" : "Create diligence follow-up"}</button>}{taskErrors[selectedCompany.company.company_id] && <p className="company-note-error" role="alert">{taskErrors[selectedCompany.company.company_id]} The task draft is retained below for retry.</p>}</div>)}</div>}
                    {evaluation.evidence.length > 0 && <div className="evidence-section"><h4>Source trail <span>{evaluation.evidence.length}</span></h4>{evaluation.evidence.map((evidence) => <article className="source-card" key={evidence.evidence_id}><span>{labelizeJob(evidence.provenance)} — {dateLabel(evidence.observed_at)}</span><p>{evidence.excerpt}</p>{safeHref(evidence.source_url) && <a href={safeHref(evidence.source_url)!} target="_blank" rel="noreferrer">{evidence.source_name || evidence.source_url}<ArrowUpRightFromSquare size={12} /></a>}</article>)}</div>}
                  </article>)}
                </>
              )}
            </div>
          </div>}
        </aside>
      </div>
      <footer className="product-footer"><span><ShieldCheck size={16} strokeWidth={1.5} /> Evidence can be incomplete, stale, or contradictory</span><span>Research support, partner decisions stay human</span></footer>
      </>
      )}
    </section>}
      </div>
    </div>

    {promotionOpen && promotionSignal && <div className="intake-scrim" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) closeSignalPromotion(); }}><section ref={promotionDialogRef} className="intake-sheet" role="dialog" aria-modal="true" aria-labelledby="promotion-title" tabIndex={-1}><header><div><span className="section-kicker">Human-confirmed handoff</span><h2 id="promotion-title">Promote signal to diligence</h2><p>Confirm the company’s identity before creating a shared diligence record.</p></div><button className="icon-button" type="button" onClick={closeSignalPromotion} aria-label="Close promotion"><X size={17} /></button></header><div className="source-card promotion-source-card"><span>Source evidence: {labelizeJob(promotionSignal.source)}, {dateLabel(promotionSignal.observed_at)}</span><strong>{promotionSignal.title}</strong><p>{promotionSignal.summary || "No summary supplied."}</p>{safeHref(promotionSignal.source_url) && <a href={safeHref(promotionSignal.source_url)!} target="_blank" rel="noreferrer">Inspect source <ArrowUpRightFromSquare size={12} /></a>}<small>This result is evidence to review; its title is not used as the company name.</small></div><form onSubmit={(event) => void promoteSignalToDiligence(event)}><div className="intake-grid"><label className="intake-wide">Canonical company name<input autoFocus required maxLength={200} value={promotionValues.company_name} onChange={(event) => setPromotionValues((current) => ({ ...current, company_name: event.target.value }))} placeholder="Enter the verified or best-known company name" /></label><label className="intake-wide">Founder name (optional)<input maxLength={160} value={promotionValues.founder_name} onChange={(event) => setPromotionValues((current) => ({ ...current, founder_name: event.target.value }))} placeholder="Add a founder only when you can identify them" /></label><label className="intake-wide">Research context (optional)<textarea rows={4} maxLength={4000} value={promotionValues.context} onChange={(event) => setPromotionValues((current) => ({ ...current, context: event.target.value }))} placeholder="What should the diligence team verify?" /></label></div><aside className="provider-disclosure"><ShieldCheck size={16} /><div><strong>External provider processing</strong><p>The company details and source evidence may be sent to configured AI and search providers for evaluation. Processing may happen outside this workspace’s storage region.</p><label><input type="checkbox" required checked={promotionValues.external_processing_acknowledged} onChange={(event) => setPromotionValues((current) => ({ ...current, external_processing_acknowledged: event.target.checked }))} /> I understand these details may be sent to those providers for diligence.</label></div></aside>{promotionError && <p className="intake-error" role="alert">{promotionError} Your entries are still here.</p>}{promotionDuplicateCandidates && promotionDuplicateCandidates.length > 0 && <div className="duplicate-options" role="group" aria-label="Possible matching companies"><strong>{promotionMatchCode === "possible_company_matches" ? "Possible matches from this name" : "This company already has a record"}</strong><p>{promotionMatchCode === "possible_company_matches" ? "Similarity is a clue, not a decision. Choose a company to attach this signal, create a separate record, or keep editing." : "Choose a record to attach this source and create a new diligence run. The selected name will be used, and company histories stay separate."}</p>{promotionDuplicateCandidates.map((candidate) => <div className="duplicate-row" key={candidate.company_id}><span><strong>{candidate.name}</strong><small>{candidate.match_type === "similar_name" && candidate.similarity != null ? `${Math.round(candidate.similarity * 100)}% name similarity (suggestion only)` : "Existing company record"}</small></span><button type="button" className="text-button" disabled={promotionBusy} onClick={() => { closeSignalPromotion(); void openCompany(candidate.company_id); }}>Open {candidate.name}</button><button type="button" className="secondary-button" disabled={promotionBusy} onClick={() => void promoteSignalToDiligence(undefined, candidate)}>Attach to {candidate.name}</button></div>)}{promotionMatchCode === "possible_company_matches" && <button type="button" className="primary-button" disabled={promotionBusy} onClick={() => void promoteSignalToDiligence(undefined, undefined, true)}>{promotionBusy ? "Saving…" : "Create as a separate company"}</button>}<button type="button" className="text-button" disabled={promotionBusy} onClick={() => { setPromotionDuplicateCandidates(null); setPromotionMatchCode(null); setPromotionError(""); }}>Keep editing</button></div>}<div className="intake-actions"><span>The source result remains attached as evidence</span><button className="primary-button" type="submit" disabled={promotionBusy}>{promotionBusy ? <><LoaderCircle className="spin" size={15} /> Creating…</> : "Create diligence record"}</button></div></form></section></div>}

    {intakeOpen && <div className="intake-scrim" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setIntakeOpen(false); }}><section ref={intakeDialogRef} className="intake-sheet" role="dialog" aria-modal="true" aria-labelledby="intake-title" tabIndex={-1}><header><div><span className="section-kicker">New diligence record</span><h2 id="intake-title">Add a company</h2><p>Upload a pitch deck or paste notes to start a private diligence dossier.</p></div><button className="icon-button" type="button" onClick={() => setIntakeOpen(false)} aria-label="Close intake"><X size={17} /></button></header><form onSubmit={(event) => void submitIntake(event)}>
      <div className="intake-grid"><label>Founder name<input autoFocus required maxLength={160} value={intakeValues.founder_name} onChange={(event) => setIntakeValues({ ...intakeValues, founder_name: event.target.value })} placeholder="Full name" /></label><label>Company name<input required maxLength={200} value={intakeValues.company_name} onChange={(event) => setIntakeValues({ ...intakeValues, company_name: event.target.value })} placeholder="Company name" /></label><label>Sector<input maxLength={120} value={intakeValues.sector} onChange={(event) => setIntakeValues({ ...intakeValues, sector: event.target.value })} placeholder="Climate, fintech, dev tools" /></label><label>Stage<input maxLength={80} value={intakeValues.stage} onChange={(event) => setIntakeValues({ ...intakeValues, stage: event.target.value })} placeholder="Pre-seed, Seed, Series A" /></label><label className="intake-wide">Geography<input maxLength={120} value={intakeValues.geography} onChange={(event) => setIntakeValues({ ...intakeValues, geography: event.target.value })} placeholder="City or region" /></label><label className="intake-wide file-field">Upload pitch deck<input ref={deckFileInput} type="file" accept=".pdf,.txt,.md,.markdown,application/pdf,text/plain,text/markdown" onChange={(event) => setDeckFile(event.target.files?.[0] ?? null)} /><small>{deckFile ? `${deckFile.name} (${(deckFile.size / (1024 * 1024)).toFixed(1)} MB)` : "PDF, TXT, or Markdown — up to 10 MB and 50 PDF pages"}</small>{deckFile && <button type="button" className="text-button" onClick={() => { setDeckFile(null); if (deckFileInput.current) deckFileInput.current.value = ""; }}>Remove selected file</button>}</label><label className="intake-wide">Or paste deck text<textarea maxLength={1_000_000} rows={6} disabled={Boolean(deckFile)} value={intakeValues.deck_text} onChange={(event) => setIntakeValues({ ...intakeValues, deck_text: event.target.value })} placeholder="Paste accessible deck text or partner notes. PDF page text is indexed by page." /></label></div>
      <aside className="provider-disclosure"><ShieldCheck size={16} /><div><strong>External provider processing</strong><p>If workspace and platform budgets are enabled, thesis-passing evaluations may send founder details, deck text, and up to five rendered PDF pages to configured AI and search providers. With spending disabled, the record stays saved and waits for review.</p><label><input type="checkbox" required checked={intakeValues.external_processing_acknowledged} onChange={(event) => setIntakeValues({ ...intakeValues, external_processing_acknowledged: event.target.checked })} /> I understand this data may be sent to those providers for evaluation.</label></div></aside>
      {intakeError && <p className="intake-error" role="alert">{intakeError}</p>}
      {duplicateCandidates && duplicateCandidates.length > 0 && <section className="duplicate-options" role="group" aria-label="Possible matching companies">
        <strong>{duplicateMatchCode === "possible_company_matches" ? "These names might refer to the same company" : duplicateMatchCode === "company_alias_conflict" ? "This name already belongs to a different company record" : "This company already has a record"}</strong>
        <p>{duplicateMatchCode === "possible_company_matches"
          ? "Similarity is a clue, not a match decision. Choose a record to confirm this name as an alias, create a separate company, or keep editing."
          : duplicateMatchCode === "company_alias_conflict"
            ? "The submitted alias is already confirmed for another record. Choose that canonical company or keep editing; no histories were combined."
            : "Open the existing history or add this as a deliberate new deck version. This action keeps previous runs intact."}</p>
        {duplicateCandidates.map((candidate) => <div className="duplicate-row" key={candidate.company_id}>
          <span><strong>{candidate.name}</strong><small>{candidate.match_type === "similar_name" && candidate.similarity != null
            ? `${Math.round(candidate.similarity * 100)}% name similarity (suggestion only)`
            : candidate.match_type === "confirmed_alias" ? "Previously confirmed alias" : "Exact company name"}</small></span>
          <button type="button" className="text-button" onClick={() => { setIntakeOpen(false); void openCompany(candidate.company_id); }}>Open {candidate.name}</button>
          <button type="button" className="secondary-button" disabled={intakeBusy} onClick={(event) => void submitIntake(
            event as unknown as React.FormEvent<HTMLFormElement>,
            "new_deck_version",
            candidate.company_id,
            { confirm_company_alias: candidate.match_type === "similar_name" },
          )}>{candidate.match_type === "similar_name" ? "Confirm alias & add version" : "New deck version"}</button>
        </div>)}
        {duplicateMatchCode === "possible_company_matches" && <button type="button" className="primary-button" disabled={intakeBusy} onClick={(event) => void submitIntake(
          event as unknown as React.FormEvent<HTMLFormElement>,
          "new_company",
          undefined,
          { confirmed_distinct_company: true },
        )}>{intakeBusy ? "Saving…" : "Create as a separate company"}</button>}
        <button type="button" className="text-button" disabled={intakeBusy} onClick={() => { setDuplicateCandidates(null); setDuplicateMatchCode(null); setIntakeError(""); }}>Keep editing</button>
      </section>}
      <div className="intake-actions"><span>{deckFile ? "Private upload, indexed per page" : "Private to your workspace, up to 1 MB pasted text"}</span><button className="primary-button" type="submit" disabled={intakeBusy}>{intakeBusy ? <><LoaderCircle className="spin" size={15} /> Saving…</> : <><Plus size={15} /> Save and queue</>}</button></div>
    </form></section></div>}
  </main>;
}

