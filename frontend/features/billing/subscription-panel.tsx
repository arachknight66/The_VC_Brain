"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Check, CreditCard, Sparkles, X } from "lucide-react";
import { dateLabel, responseData } from "../workspace/types";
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
  const [open, setOpen] = useState(false);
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

  const openDialog = () => {
    setOpen(true);
    void loadSubscription();
  };

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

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
    <>
      <button
        type="button"
        className={`secondary-button ${styles.trigger}`}
        onClick={openDialog}
        aria-haspopup="dialog"
        aria-expanded={open}
      >
        <CreditCard size={14} />
        <span>Plan</span>
      </button>

      {open && (
        <div
          className={styles.scrim}
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setOpen(false);
          }}
        >
          <section className={styles.sheet} role="dialog" aria-modal="true" aria-labelledby="subscription-dialog-title">
            <header className={styles.header}>
              <div>
                <span className="section-kicker">
                  <Sparkles size={14} />
                  Subscription &amp; quotas
                </span>
                <h2 id="subscription-dialog-title">Workspace plan &amp; usage</h2>
              </div>
              <button type="button" className="icon-button" aria-label="Close subscription dialog" onClick={() => setOpen(false)}>
                <X size={16} />
              </button>
            </header>

            <div className={styles.notice}>
              <div>
                <strong>{data?.billing_notice || "Payments are not enabled yet. You are on a preview plan with no card on file."}</strong>
              </div>
              <span className={styles.badge}>Current: {currentPlanCode}</span>
            </div>

            {error && <p className="company-note-error" role="alert">{error}</p>}
            {confirmation && <p className="company-note-message" role="status">{confirmation}</p>}

            {loading && !data && <p role="status">Loading subscription and usage…</p>}

            {data && (
              <>
                <div className={styles.usageGrid} aria-label="Current plan usage">
                  <article className={styles.usageCard}>
                    <span>Seats</span>
                    <strong>
                      {data.usage.active_seats} / {data.subscription.seat_limit ?? "Unlimited"}
                    </strong>
                    <div className={styles.meter}>
                      <div className={styles.meterFill} style={{ width: `${ratioPercent(data.usage.active_seats, data.subscription.seat_limit)}%` }} />
                    </div>
                  </article>
                  <article className={styles.usageCard}>
                    <span>Evaluations (MTD)</span>
                    <strong>
                      {data.usage.evaluations_this_month} / {data.subscription.monthly_evaluations_limit ?? "Unlimited"}
                    </strong>
                    <div className={styles.meter}>
                      <div className={styles.meterFill} style={{ width: `${ratioPercent(data.usage.evaluations_this_month, data.subscription.monthly_evaluations_limit)}%` }} />
                    </div>
                  </article>
                  <article className={styles.usageCard}>
                    <span>Deck Storage</span>
                    <strong>
                      {formatMegabytes(data.usage.storage_used_bytes)} / {formatMegabytes(data.subscription.storage_cap_bytes)}
                    </strong>
                    <div className={styles.meter}>
                      <div className={styles.meterFill} style={{ width: `${ratioPercent(data.usage.storage_used_bytes, data.subscription.storage_cap_bytes)}%` }} />
                    </div>
                  </article>
                  <article className={styles.usageCard}>
                    <span>AI Spend (MTD)</span>
                    <strong>
                      ${data.usage.ai_spend_month_usd.toFixed(2)} / ${data.subscription.monthly_ai_cap_usd.toFixed(0)}
                    </strong>
                    <div className={styles.meter}>
                      <div className={styles.meterFill} style={{ width: `${ratioPercent(data.usage.ai_spend_month_usd, data.subscription.monthly_ai_cap_usd)}%` }} />
                    </div>
                  </article>
                </div>

                <div className={styles.planGrid} aria-label="Available subscription plans">
                  {data.plans.map((plan) => {
                    const isCurrent = plan.code === currentPlanCode;
                    return (
                      <article key={plan.code} className={`${styles.planCard} ${isCurrent ? styles.planCardActive : ""}`}>
                        <div className={styles.planHead}>
                          <h3>{plan.display_name}</h3>
                          {isCurrent && <span className={styles.badge}>Active</span>}
                        </div>
                        <div className={styles.price}>
                          {plan.monthly_price_usd === null ? "Custom" : `$${plan.monthly_price_usd}`}
                          {plan.monthly_price_usd !== null && <small> /mo preview</small>}
                        </div>
                        <p className={styles.tagline}>{plan.tagline}</p>
                        <ul className={styles.featureList}>
                          <li><Check size={13} /> {plan.seat_limit ? `Up to ${plan.seat_limit} seat${plan.seat_limit > 1 ? "s" : ""}` : "Unlimited seats"}</li>
                          <li><Check size={13} /> {plan.monthly_evaluations_limit ? `${plan.monthly_evaluations_limit} evaluations / mo` : "Unlimited evaluations"}</li>
                          <li><Check size={13} /> {formatMegabytes(plan.storage_cap_bytes)} private deck vault</li>
                          {plan.feature_flags.investor_chat && <li><Check size={13} /> Investor Chat &amp; NL Search</li>}
                          {plan.feature_flags.slack_alerts && <li><Check size={13} /> Encrypted Slack alerts</li>}
                          {plan.feature_flags.sso_saml && <li><Check size={13} /> SAML SSO &amp; custom SLA</li>}
                        </ul>
                        {isCurrent ? (
                          <button type="button" className="secondary-button" disabled>Current plan</button>
                        ) : plan.code !== "free" && role === "admin" ? (
                          <button
                            type="button"
                            className="primary-button"
                            onClick={() => {
                              setSelectedPlan(plan.code as "pro" | "team" | "enterprise");
                              setConfirmation("");
                              setError("");
                            }}
                          >
                            {plan.code === "enterprise" ? "Contact sales" : `Request ${plan.display_name}`}
                          </button>
                        ) : (
                          <button type="button" className="secondary-button" disabled>
                            {role === "admin" ? "Included" : "Admin managed"}
                          </button>
                        )}
                      </article>
                    );
                  })}
                </div>

                {selectedPlan && role === "admin" && (
                  <form className={styles.requestForm} onSubmit={(event) => void submitUpgradeRequest(event)}>
                    <strong>Request early access to {selectedPlan.toUpperCase()} (no payment collected)</strong>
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
                    <div style={{ display: "flex", gap: "8px", justifyContent: "flex-end" }}>
                      <button type="button" className="text-button" onClick={() => setSelectedPlan(null)}>Cancel</button>
                      <button type="submit" className="primary-button" disabled={submitting}>
                        {submitting ? "Submitting…" : "Submit upgrade request"}
                      </button>
                    </div>
                  </form>
                )}

                {data.upgrade_requests.length > 0 && (
                  <div className={styles.requestsHistory} aria-label="Recent upgrade requests">
                    <strong>Recent upgrade requests</strong>
                    {data.upgrade_requests.map((item) => (
                      <div key={item.request_id} className={styles.requestRow}>
                        <span>
                          <strong>{item.current_plan_code.toUpperCase()} → {item.requested_plan_code.toUpperCase()}</strong>
                          {item.team_size_estimate ? ` · ${item.team_size_estimate} seats` : ""}
                          {item.note ? ` · ${item.note}` : ""}
                        </span>
                        <span>{item.status} · {dateLabel(item.created_at)}</span>
                      </div>
                    ))}
                  </div>
                )}

                <div className={styles.billingPlaceholder}>
                  <div>
                    <strong>Billing &amp; Invoices (Coming soon)</strong>
                    <p style={{ margin: "4px 0 0" }}>
                      No payment method is on file and no charges are collected during preview. Invoices and self-serve card management will appear here once billing launches.
                    </p>
                  </div>
                  <button type="button" className="secondary-button" disabled>
                    Manage billing (soon)
                  </button>
                </div>
              </>
            )}
          </section>
        </div>
      )}
    </>
  );
}
