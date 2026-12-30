"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { dateLabel, labelizeJob, responseData } from "../workspace/types";
import styles from "./subscription-panel.module.css";

type PlanItem = {
  code: "free" | "pro" | "team" | "enterprise";
  display_name: string;
  tagline: string;
  monthly_price_usd: number | null;
  seat_limit: number | null;
  monthly_ai_cap_usd: number;
  daily_ai_cap_usd: number;
  storage_cap_bytes: number;
  monthly_evaluations_limit: number | null;
  feature_flags: Record<string, boolean>;
};

type UpgradeRequestItem = {
  request_id: string;
  current_plan_code: string;
  requested_plan_code: string;
  team_size_estimate: number | null;
  note: string;
  status: string;
  created_at: string;
};

type SubscriptionPayload = {
  billing_status: string;
  billing_notice: string;
  subscription: {
    plan_code: "free" | "pro" | "team" | "enterprise";
    status: string;
    seat_limit: number | null;
    monthly_ai_cap_usd: number;
    daily_ai_cap_usd: number;
    storage_cap_bytes: number;
    monthly_evaluations_limit: number | null;
    feature_flags: Record<string, boolean>;
  };
  usage: {
    active_seats: number;
    pending_invitations: number;
    evaluations_this_month: number;
    storage_used_bytes: number;
    ai_spend_month_usd: number;
  };
  plans: PlanItem[];
  upgrade_requests: UpgradeRequestItem[];
};

function formatMegabytes(bytes: number) {
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
  return `${Math.round(bytes / (1024 * 1024))} MB`;
}

function ratioPercent(used: number, limit: number | null) {
  if (!limit || limit <= 0) return 0;
  return Math.min(100, Math.round((used / limit) * 100));
}

export function SubscriptionPanel({
  organizationId,
  role,
}: {
  organizationId: string;
  role: "admin" | "member" | "viewer" | "";
}) {
  const [data, setData] = useState<SubscriptionPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selectedPlan, setSelectedPlan] = useState<"pro" | "team" | "enterprise" | null>(null);
  const [teamSize, setTeamSize] = useState("");
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [confirmation, setConfirmation] = useState("");

  const loadSubscription = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const payload = (await responseData(
        await fetch(`/api/vc/api/v1/subscription?organizationId=${encodeURIComponent(organizationId)}`, {
          cache: "no-store",
        }),
      )) as SubscriptionPayload;
      setData(payload);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Subscription details are unavailable right now.");
    } finally {
      setLoading(false);
    }
  }, [organizationId]);

  useEffect(() => {
    const timer = window.setTimeout(() => void loadSubscription(), 0);
    return () => window.clearTimeout(timer);
  }, [loadSubscription]);

  const submitUpgradeRequest = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedPlan || role !== "admin") return;
    setSubmitting(true);
    setError("");
    setConfirmation("");
    try {
      const payload = (await responseData(
        await fetch(`/api/vc/api/v1/subscription/upgrade-request?organizationId=${encodeURIComponent(organizationId)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            requested_plan_code: selectedPlan,
            team_size_estimate: teamSize.trim() ? Number(teamSize) : null,
            note: note.trim(),
          }),
        }),
      )) as { request: UpgradeRequestItem; message: string };
      setData((current) =>
        current ? { ...current, upgrade_requests: [payload.request, ...current.upgrade_requests] } : current,
      );
      setConfirmation(payload.message);
      setSelectedPlan(null);
      setTeamSize("");
      setNote("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not record your upgrade request.");
    } finally {
      setSubmitting(false);
    }
  };

  const currentPlanCode = data?.subscription.plan_code ?? "free";

  return (
          <div className="settings-body">
          <section className="settings-section" aria-labelledby="subscription-title">
            <header>
              <div>
                <h2 id="subscription-title">Workspace plan and usage</h2>
                <p>{data?.billing_notice || "Payments are not enabled yet. You are on a preview plan with no card on file."}</p>
              </div>
            </header>
            {error && <p className="invite-popover-error" role="alert">{error}{!data && <> <button type="button" className="text-button" onClick={() => void loadSubscription()}>Retry</button></>}</p>}
            {confirmation && <p className="company-note-message" role="status">{confirmation}</p>}

            {loading && !data && <p role="status">Loading subscription and usage…</p>}

            {data && (
              <>
                <div className={styles.usageGrid} aria-label="Current plan usage">
                  <article className={styles.usageCard}>
                    <span>Seats</span>
                    <strong>
                      {data.usage.active_seats} of {data.subscription.seat_limit ?? "Unlimited"}
                    </strong>
                    <div className={styles.meter}>
                      <div className={styles.meterFill} style={{ width: `${ratioPercent(data.usage.active_seats, data.subscription.seat_limit)}%` }} />
                    </div>
                  </article>
                  <article className={styles.usageCard}>
                    <span>Evaluations this month</span>
                    <strong>
                      {data.usage.evaluations_this_month} of {data.subscription.monthly_evaluations_limit ?? "Unlimited"}
                    </strong>
                    <div className={styles.meter}>
                      <div className={styles.meterFill} style={{ width: `${ratioPercent(data.usage.evaluations_this_month, data.subscription.monthly_evaluations_limit)}%` }} />
                    </div>
                  </article>
                  <article className={styles.usageCard}>
                    <span>Deck storage</span>
                    <strong>
                      {formatMegabytes(data.usage.storage_used_bytes)} of {formatMegabytes(data.subscription.storage_cap_bytes)}
                    </strong>
                    <div className={styles.meter}>
                      <div className={styles.meterFill} style={{ width: `${ratioPercent(data.usage.storage_used_bytes, data.subscription.storage_cap_bytes)}%` }} />
                    </div>
                  </article>
                  <article className={styles.usageCard}>
                    <span>AI spend this month</span>
                    <strong>
                      ${data.usage.ai_spend_month_usd.toFixed(2)} of ${data.subscription.monthly_ai_cap_usd.toFixed(0)}
                    </strong>
                    <div className={styles.meter}>
                      <div className={styles.meterFill} style={{ width: `${ratioPercent(data.usage.ai_spend_month_usd, data.subscription.monthly_ai_cap_usd)}%` }} />
                    </div>
                  </article>
                </div>

                <div className="table-scroll">
                <table className={`plain-table ${styles.plans}`} aria-label="Available subscription plans">
                  <thead><tr><th scope="col">Plan</th><th scope="col">Seats</th><th scope="col">Evaluations a month</th><th scope="col">Deck storage</th><th scope="col">Price</th><td /></tr></thead>
                  <tbody>
                  {data.plans.map((plan) => (
                    <tr key={plan.code}>
                      <th scope="row">{plan.display_name}<small>{plan.tagline}</small></th>
                      <td data-label="Seats">{plan.seat_limit ?? "Unlimited"}</td>
                      <td data-label="Evaluations a month">{plan.monthly_evaluations_limit ?? "Unlimited"}</td>
                      <td data-label="Deck storage">{formatMegabytes(plan.storage_cap_bytes)}</td>
                      <td data-label="Price">{plan.monthly_price_usd === null ? "Custom" : `$${plan.monthly_price_usd} a month`}</td>
                      <td>
                        {plan.code === currentPlanCode ? <span className="status-tag good">Current plan</span>
                          : plan.code !== "free" && role === "admin" ? (
                            <button
                              type="button"
                              className="secondary-button"
                              aria-expanded={selectedPlan === plan.code}
                              onClick={() => {
                                setSelectedPlan(plan.code as "pro" | "team" | "enterprise");
                                setConfirmation("");
                                setError("");
                              }}
                            >
                              Request {plan.display_name}
                            </button>
                          ) : null}
                      </td>
                    </tr>
                  ))}
                  </tbody>
                </table>
                </div>
                {role !== "admin" && <p>An administrator can request a different plan.</p>}

                {selectedPlan && role === "admin" && (
                  <form className={styles.requestForm} onSubmit={(event) => void submitUpgradeRequest(event)}>
                    <h3>Request the {data.plans.find((plan) => plan.code === selectedPlan)?.display_name} plan</h3>
                    <p>This records your interest. No payment is taken.</p>
                    <div className={styles.requestGrid}>
                      <label>
                        Team size (optional)
                        <input
                          type="number"
                          min={1}
                          max={500}
                          value={teamSize}
                          onChange={(event) => setTeamSize(event.target.value)}
                          placeholder="e.g. 5"
                        />
                      </label>
                      <label>
                        Notes or timeline (optional)
                        <textarea
                          rows={2}
                          maxLength={500}
                          value={note}
                          onChange={(event) => setNote(event.target.value)}
                          placeholder="Tell us about your fund workflow or deck volume…"
                        />
                      </label>
                    </div>
                    <div className="status-actions">
                      <button type="submit" className="primary-button" disabled={submitting}>
                        {submitting ? "Submitting…" : "Submit upgrade request"}
                      </button>
                      <button type="button" className="secondary-button" onClick={() => setSelectedPlan(null)}>Cancel</button>
                    </div>
                  </form>
                )}

                {data.upgrade_requests.length > 0 && (
                  <div className={styles.requestsHistory} aria-label="Recent upgrade requests">
                    <h3>Recent upgrade requests</h3>
                    {data.upgrade_requests.map((item) => (
                      <div key={item.request_id} className={styles.requestRow}>
                        <span>
                          <strong>{labelizeJob(item.current_plan_code)} to {labelizeJob(item.requested_plan_code)}</strong>
                          {item.team_size_estimate ? `, ${item.team_size_estimate} seats` : ""}
                          {item.note ? `. ${item.note}` : ""}
                        </span>
                        <span>{labelizeJob(item.status)}, {dateLabel(item.created_at)}</span>
                      </div>
                    ))}
                  </div>
                )}

                <p>No card is on file and nothing is charged during the preview. Invoices will appear here once billing opens.</p>
              </>
            )}
          </section>
          </div>
  );
}
