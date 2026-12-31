"use client";

import { useEffect, useState } from "react";
import { Settings } from "lucide-react";
import { FundThesisSettings } from "../admin/fund-thesis";
import { ProductInvite, ProductTeamAccess, TeamRoster } from "../admin/team-access";
import { ProductOrganizationExport, ProductOrganizationLifecycle } from "../admin/organization-lifecycle";
import { SubscriptionPanel } from "../billing/subscription-panel";
import { ProductBudget } from "../operations/budget-panel";
import { ProductSlackNotifications } from "../operations/slack-notifications";
import { responseData, type Organization, type OrganizationMember } from "./types";

export type SettingsSection = "team" | "thesis" | "plan" | "budget" | "alerts" | "data";
type Role = "admin" | "member" | "viewer" | "";

const SECTIONS: Array<{ id: SettingsSection; label: string; adminOnly?: boolean }> = [
  { id: "team", label: "Team" },
  { id: "thesis", label: "Investment thesis", adminOnly: true },
  { id: "plan", label: "Plan and usage" },
  { id: "budget", label: "Budget and storage", adminOnly: true },
  { id: "alerts", label: "Slack alerts" },
  { id: "data", label: "Export and delete", adminOnly: true },
];

/** Reads `?section=`. A section this role cannot open falls back to Team. */
export function resolveSettingsSection(raw: string | null, role: Role): SettingsSection {
  const match = SECTIONS.find((section) => section.id === raw);
  return match && (!match.adminOnly || role === "admin") ? match.id : "team";
}

export function SettingsView({ organization, role, members, section, onSection, onPendingChange }: {
  organization: Organization;
  role: Role;
  members: OrganizationMember[];
  section: SettingsSection;
  onSection: (section: SettingsSection) => void;
  onPendingChange: (organizationId: string, lifecycle: Pick<Organization, "deletion_status" | "purge_after">) => void;
}) {
  const active = resolveSettingsSection(section, role);
  return <>
    <div className="product-section-heading">
      <div>
        <h1>Settings</h1>
        <p>{role === "admin" ? `These apply to everyone in ${organization.name}.` : `An administrator of ${organization.name} manages most of these.`}</p>
      </div>
    </div>
    <div className={`settings-layout${active === "plan" ? " wide" : ""}`}>
      <nav className="settings-nav" aria-label="Settings sections">
        {SECTIONS.filter((item) => !item.adminOnly || role === "admin").map((item) => (
          <button key={item.id} type="button" aria-current={item.id === active ? "page" : undefined} onClick={() => onSection(item.id)}>{item.label}</button>
        ))}
      </nav>
      <div className="settings-body">
        {active === "team" && (role === "admin" ? <>
          <ProductInvite organizationId={organization.id} />
          <ProductTeamAccess key={`team:${organization.id}`} organizationId={organization.id} />
        </> : <TeamRoster members={members} />)}
        {active === "thesis" && <FundThesisSettings key={`thesis:${organization.id}`} organizationId={organization.id} />}
        {active === "plan" && <SubscriptionPanel key={`plan:${organization.id}`} organizationId={organization.id} role={role} />}
        {active === "budget" && <ProductBudget key={`budget:${organization.id}`} organizationId={organization.id} readResponse={responseData} />}
        {active === "alerts" && <ProductSlackNotifications key={`alerts:${organization.id}:${role}`} organizationId={organization.id} role={role} readResponse={responseData} />}
        {active === "data" && <>
          <ProductOrganizationExport key={`export:${organization.id}`} organizationId={organization.id} />
          <ProductOrganizationLifecycle key={`lifecycle:${organization.id}`} organization={organization} onPendingChange={onPendingChange} />
        </>}
      </div>
    </div>
  </>;
}

/** The sidebar entry carries the failed-alert count, so a broken webhook is noticed without opening Settings. */
export function SettingsNavButton({ organizationId, active, onOpen }: { organizationId: string; active: boolean; onOpen: (section?: SettingsSection) => void }) {
  const [failed, setFailed] = useState(0);
  useEffect(() => {
    let current = true;
    void fetch(`/api/vc/api/v1/notifications?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" })
      .then(async (response) => response.ok ? await response.json() as { notifications?: Array<{ status?: string }> } : null)
      .then((data) => { if (current) setFailed(data?.notifications?.filter((item) => item.status === "failed").length ?? 0); })
      // The count is a hint. Settings shows the real error when it is opened.
      .catch(() => undefined);
    return () => { current = false; };
  }, [organizationId, active]);
  return <button type="button" className="sidebar-nav-button" aria-current={active ? "page" : undefined} title={failed > 0 ? `${failed} Slack ${failed === 1 ? "alert" : "alerts"} failed` : undefined} onClick={() => onOpen(failed > 0 ? "alerts" : undefined)}>
    <Settings size={16} strokeWidth={1.5} />
    <span>Settings</span>
    {failed > 0 && <span className="sidebar-count attention">{failed}<span className="sr-only"> failed alerts</span></span>}
  </button>;
}
