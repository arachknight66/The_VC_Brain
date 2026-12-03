"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Activity } from "lucide-react";

type NotificationStatus = {
  notification_id: string;
  event_type: string;
  status: string;
  attempts: number;
  failure_code: string | null;
  created_at: string;
  delivered_at: string | null;
};
type OrganizationRole = "admin" | "member" | "viewer" | "";
type ReadResponse = (response: Response) => Promise<unknown>;
type DetailsToggle = (event: FormEvent<HTMLDetailsElement>) => void;

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? value as Record<string, unknown> : {};
}

export function ProductSlackNotifications({ organizationId, role, readResponse, onToggle }: {
  organizationId: string;
  role: OrganizationRole;
  readResponse: ReadResponse;
  onToggle: DetailsToggle;
}) {
  const [webhook, setWebhook] = useState("");
  const [configured, setConfigured] = useState(false);
  const [notifications, setNotifications] = useState<NotificationStatus[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const loadState = useCallback(async () => {
    const [alertsResponse, integrationResponse] = await Promise.all([
      fetch(`/api/vc/api/v1/notifications?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" }),
      role === "admin"
        ? fetch(`/api/vc/api/v1/integrations/slack?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" })
        : Promise.resolve(null),
    ]);
    const [alertRaw, integrationRaw] = await Promise.all([
      readResponse(alertsResponse),
      integrationResponse ? readResponse(integrationResponse) : Promise.resolve(null),
    ]);
    const alerts = asRecord(alertRaw);
    const integration = integrationRaw === null ? null : asRecord(integrationRaw);
    return {
      notifications: Array.isArray(alerts.notifications) ? alerts.notifications as NotificationStatus[] : [],
      configured: integration ? Boolean(integration.configured) : null,
    };
  }, [organizationId, readResponse, role]);

  const refreshAfterAction = async (successMessage: string) => {
    setMessage(successMessage);
    try {
      const state = await loadState();
      setNotifications(state.notifications);
      if (state.configured !== null) setConfigured(state.configured);
    } catch {
      setMessage(`${successMessage} Delivery status could not be refreshed.`);
    }
  };

  const refresh = async () => {
    setBusy(true);
    try {
      const state = await loadState();
      setNotifications(state.notifications);
      if (state.configured !== null) setConfigured(state.configured);
      setMessage("Delivery status refreshed.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Delivery status is still unavailable.");
    } finally { setBusy(false); }
  };

  useEffect(() => {
    let active = true;
    void loadState().then((state) => {
      if (!active) return;
      setNotifications(state.notifications);
      if (state.configured !== null) setConfigured(state.configured);
    }).catch((error: unknown) => {
      if (active) setMessage(error instanceof Error ? error.message : "Notification status is unavailable.");
    });
    return () => { active = false; };
  }, [loadState]);

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      await readResponse(await fetch(`/api/vc/api/v1/integrations/slack?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ webhook_url: webhook }),
      }));
      setWebhook("");
      setConfigured(true);
      await refreshAfterAction("Slack alerts configured. The webhook is stored encrypted and will not be shown again.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Slack could not be configured.");
    } finally { setBusy(false); }
  };

  const remove = async () => {
    if (!window.confirm("Remove Slack alerts? Queued messages will be marked failed.")) return;
    setBusy(true);
    setMessage("");
    try {
      await readResponse(await fetch(`/api/vc/api/v1/integrations/slack?organizationId=${encodeURIComponent(organizationId)}`, { method: "DELETE" }));
      setConfigured(false);
      await refreshAfterAction("Slack integration removed.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Slack could not be removed.");
    } finally { setBusy(false); }
  };

  const retry = async (notificationId: string) => {
    setBusy(true);
    setMessage("");
    try {
      await readResponse(await fetch(`/api/vc/api/v1/notifications/${encodeURIComponent(notificationId)}/retry?organizationId=${encodeURIComponent(organizationId)}`, { method: "POST" }));
      setNotifications((current) => current.map((item) => item.notification_id === notificationId
        ? { ...item, status: "queued", failure_code: null }
        : item));
      await refreshAfterAction("Notification queued for retry.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Notification could not be retried.");
    } finally { setBusy(false); }
  };

  const failed = notifications.filter((item) => item.status === "failed");
  const pending = notifications.filter((item) => item.status === "queued" || item.status === "delivering");
  return <details className="product-slack" onToggle={onToggle}><summary><Activity size={15} /> Alerts{failed.length > 0 && <span className="alert-count">{failed.length}</span>}</summary><section>
    <strong>Monitoring notifications</strong><small>Slack receives minimal metadata and a private dossier deep link. Source excerpts stay in VC Brain.</small>
    {role === "admin" && (configured ? <div className="slack-configured"><span>Slack webhook configured</span><button type="button" className="secondary-button" disabled={busy} onClick={() => void remove()}>Remove</button></div> : <form onSubmit={(event) => void save(event)}><label>Slack incoming webhook<input required type="url" maxLength={512} value={webhook} onChange={(event) => setWebhook(event.target.value)} placeholder="https://hooks.slack.com/services/…" autoComplete="off" /></label><button className="primary-button" disabled={busy || !webhook.trim()}>{busy ? "Saving…" : "Configure Slack"}</button></form>)}
    {failed.map((item) => <div className="slack-delivery-status failed" key={item.notification_id}><span><strong>Delivery failed</strong><small>{item.failure_code || "unknown_error"} · {item.attempts} attempts</small></span>{role === "admin" && configured && <button type="button" className="secondary-button" disabled={busy} onClick={() => void retry(item.notification_id)}>Retry</button>}</div>)}
    {pending.length > 0 && <small role="status">{pending.length} notification{pending.length === 1 ? "" : "s"} queued or delivering.</small>}
    {message && <small className={message.includes("failed") || message.includes("could not") || message.includes("unavailable") ? "invite-popover-error" : "budget-success"} role="status">{message}</small>}
    {message.includes("Delivery status could not be refreshed") && <button type="button" className="text-button" disabled={busy} onClick={() => void refresh()}>{busy ? "Refreshing…" : "Refresh status"}</button>}
  </section></details>;
}
