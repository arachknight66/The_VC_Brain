"use client";

import { useCallback, useEffect, useState } from "react";
import { responseData } from "../workspace/types";
import styles from "./usage-panel.module.css";

type Usage = {
  limits: { seats: number | null; evaluations_per_month: number | null; ai_usd_per_month: number; ai_usd_per_day: number; storage_bytes: number };
  usage: { active_seats: number; pending_invitations: number; evaluations_this_month: number; storage_used_bytes: number; ai_spend_month_usd: number };
  resets_at: string;
};

const megabytes = (bytes: number) => `${Math.round(bytes / (1024 * 1024))} MB`;
const share = (used: number, limit: number | null) => (limit ? Math.min(100, Math.round((used / limit) * 100)) : 0);

export function UsagePanel({ organizationId }: { organizationId: string }) {
  const [data, setData] = useState<Usage | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setData((await responseData(
        await fetch(`/api/vc/api/v1/usage?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" }),
      )) as Usage);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Usage is unavailable right now.");
    }
  }, [organizationId]);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  const meters = data ? [
    { label: "Evaluations this month", text: `${data.usage.evaluations_this_month} of ${data.limits.evaluations_per_month ?? "Unlimited"}`, percent: share(data.usage.evaluations_this_month, data.limits.evaluations_per_month) },
    { label: "AI use this month", text: `$${data.usage.ai_spend_month_usd.toFixed(2)} of $${data.limits.ai_usd_per_month.toFixed(2)}`, percent: share(data.usage.ai_spend_month_usd, data.limits.ai_usd_per_month) },
    { label: "Seats", text: `${data.usage.active_seats} of ${data.limits.seats ?? "Unlimited"}`, percent: share(data.usage.active_seats, data.limits.seats) },
    { label: "Deck storage", text: `${megabytes(data.usage.storage_used_bytes)} of ${megabytes(data.limits.storage_bytes)}`, percent: share(data.usage.storage_used_bytes, data.limits.storage_bytes) },
  ] : [];

  return (
    <section className="settings-section" aria-labelledby="usage-title">
      <header>
        <div>
          <h2 id="usage-title">Usage and limits</h2>
          <p>This is a free demo. Every workspace has the same limits, and nothing is charged.</p>
        </div>
      </header>
      {error && <p className="invite-popover-error" role="alert">{error} <button type="button" className="text-button" onClick={() => void load()}>Retry</button></p>}
      {!data && !error && <p role="status">Loading usage…</p>}
      {data && <>
        <div className={styles.usageGrid}>
          {meters.map((meter) => (
            <article key={meter.label} className={styles.usageCard}>
              <span>{meter.label}</span>
              <strong>{meter.text}</strong>
              <div className={styles.meter}><div className={styles.meterFill} style={{ width: `${meter.percent}%` }} /></div>
            </article>
          ))}
        </div>
        <p>
          Evaluations and AI use start again on {new Date(data.resets_at).toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" })} (UTC).
          AI use also stops at ${data.limits.ai_usd_per_day.toFixed(2)} a day. Seats and storage don’t reset.
        </p>
      </>}
    </section>
  );
}
