"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";

type OperationsOverview = {
  generated_at: string;
  queue: { queued: number; running: number; awaiting_review: number; failed_last_7d: number; oldest_queued_seconds: number };
  provider_usage_30d: { settled_usd: number };
  provider_usage_outstanding: { reserved_usd: number };
  provider_reviews_pending: number;
  storage: { used_bytes: number; reserved_bytes: number; limit_bytes: number };
};

type ReadResponse = (response: Response) => Promise<unknown>;

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? value as Record<string, unknown> : {};
}

function formatStorageBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${bytes} bytes`;
}

function formatQueueAge(seconds: number): string {
  if (seconds < 60) return "under a minute";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} hr`;
  return `${Math.floor(seconds / 86400)} days`;
}

function closeOtherHeaderPopovers(event: FormEvent<HTMLDetailsElement>) {
  const current = event.currentTarget;
  if (!current.open) return;
  const actions = current.closest(".product-header-actions");
  actions?.querySelectorAll<HTMLDetailsElement>("details[open]").forEach((popover) => {
    if (popover !== current && !popover.classList.contains("product-organization-lifecycle")) popover.open = false;
  });
}

export function ProductBudget({ organizationId, readResponse }: {
  organizationId: string;
  readResponse: ReadResponse;
}) {
  const [daily, setDaily] = useState("0");
  const [monthly, setMonthly] = useState("0");
  const [storageMb, setStorageMb] = useState("0");
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [overview, setOverview] = useState<OperationsOverview | null>(null);
  const [overviewBusy, setOverviewBusy] = useState(true);
  const [overviewError, setOverviewError] = useState("");

  const fetchOverview = useCallback(async (): Promise<OperationsOverview> => (
    asRecord(await readResponse(await fetch(
      `/api/vc/api/v1/operations/overview?organizationId=${encodeURIComponent(organizationId)}`,
      { cache: "no-store" },
    ))) as unknown as OperationsOverview
  ), [organizationId, readResponse]);

  const loadOverview = useCallback(async () => {
    setOverviewBusy(true);
    setOverviewError("");
    try {
      setOverview(await fetchOverview());
    } catch (error) {
      setOverviewError(error instanceof Error ? error.message : "Usage overview is unavailable.");
    } finally {
      setOverviewBusy(false);
    }
  }, [fetchOverview]);

  useEffect(() => {
    let active = true;
    void fetch(`/api/vc/api/v1/budgets?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" }).then(readResponse).then((raw) => {
      if (!active) return;
      const data = asRecord(raw);
      setDaily(String(data.daily_limit_usd ?? 0));
      setMonthly(String(data.monthly_limit_usd ?? 0));
      setStorageMb(String((Number(data.storage_limit_bytes ?? 0) / (1024 * 1024)).toFixed(0)));
      setEnabled(Boolean(data.spending_enabled));
    }).catch((error: unknown) => {
      if (active) setMessage(error instanceof Error ? error.message : "Budget settings are unavailable.");
    });
    return () => { active = false; };
  }, [organizationId, readResponse]);

  useEffect(() => {
    let active = true;
    void fetchOverview().then((data) => {
      if (active) setOverview(data);
    }).catch((error: unknown) => {
      if (active) setOverviewError(error instanceof Error ? error.message : "Usage overview is unavailable.");
    }).finally(() => {
      if (active) setOverviewBusy(false);
    });
    return () => { active = false; };
  }, [fetchOverview]);

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      const raw = await readResponse(await fetch(`/api/vc/api/v1/budgets?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ daily_limit_usd: Number(daily), monthly_limit_usd: Number(monthly), storage_limit_bytes: Math.round(Number(storageMb) * 1024 * 1024), spending_enabled: enabled }),
      }));
      const data = asRecord(raw);
      setDaily(String(data.daily_limit_usd ?? daily));
      setMonthly(String(data.monthly_limit_usd ?? monthly));
      setEnabled(Boolean(data.spending_enabled));
      setStorageMb(String((Number(data.storage_limit_bytes ?? 0) / (1024 * 1024)).toFixed(0)));
      setMessage("Fund-level spend guard saved.");
      void loadOverview();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Budget settings could not be saved.");
    } finally { setBusy(false); }
  };

  return <details className="product-budget" onToggle={closeOtherHeaderPopovers}><summary><ShieldCheck size={15} /> Budget & storage</summary><section><strong>Fund-level spend and storage caps</strong><small>The global operator storage ceiling applies too. Zero disables deck uploads.</small><div className="operations-overview" role="region" aria-label="Operations overview"><div className="operations-overview-heading"><strong>Usage overview</strong><button className="text-button" type="button" onClick={() => void loadOverview()} disabled={overviewBusy}>{overviewBusy ? "Refreshing…" : "Refresh usage"}</button></div>{overviewError && <p className="operations-overview-error" role="alert">{overviewError} <button className="text-button" type="button" onClick={() => void loadOverview()}>Retry</button></p>}{overviewBusy && !overview && <small role="status">Loading queue and usage…</small>}{overview && <div className="operations-overview-grid"><article><span>Queue</span><strong>{overview.queue.queued} queued · {overview.queue.running} running</strong><small>{overview.queue.awaiting_review} awaiting review · oldest {formatQueueAge(overview.queue.oldest_queued_seconds)} · {overview.queue.failed_last_7d} failed in 7 days</small></article><article><span>Provider spend · last 30 days</span><strong>${overview.provider_usage_30d.settled_usd.toFixed(2)} settled</strong><small>${overview.provider_usage_outstanding.reserved_usd.toFixed(2)} currently reserved · {overview.provider_reviews_pending} provider decision{overview.provider_reviews_pending === 1 ? "" : "s"} awaiting review</small></article><article><span>Tracked deck storage</span><strong>{formatStorageBytes(overview.storage.used_bytes)} committed of {formatStorageBytes(overview.storage.limit_bytes)}</strong><small>{formatStorageBytes(overview.storage.reserved_bytes)} reserved · refreshed {new Date(overview.generated_at).toLocaleTimeString()}</small></article></div>}</div><form onSubmit={save}><label>Daily limit · USD<input required type="number" min="0" max="1000000" step="0.01" value={daily} onChange={(event) => setDaily(event.target.value)} /></label><label>Monthly limit · USD<input required type="number" min="0" max="10000000" step="0.01" value={monthly} onChange={(event) => setMonthly(event.target.value)} /></label><label>Private deck storage · MB<input required type="number" min="0" max="9536743" step="1" value={storageMb} onChange={(event) => setStorageMb(event.target.value)} /></label><label className="budget-toggle"><input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} /> Allow evaluation providers to spend within these caps</label><button className="primary-button" disabled={busy}>{busy ? "Saving…" : "Save limits"}</button>{message && <small className={message.includes("saved") ? "budget-success" : "invite-popover-error"} role="status">{message}</small>}</form></section></details>;
}
