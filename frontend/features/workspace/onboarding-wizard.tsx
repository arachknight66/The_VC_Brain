"use client";

import { type FormEvent, useState } from "react";
import { BriefcaseBusiness, Check, Copy, Plus, UserPlus } from "lucide-react";
import { responseData, type Organization } from "./types";
import styles from "./onboarding-wizard.module.css";

type FundType = "solo" | "fund" | "cvc";
type CreatedPayload = {
  organization: Organization;
  organizations: Organization[];
  role: "admin" | "member" | "viewer";
};

const FUND_OPTIONS: Array<{ value: FundType; label: string; hint: string }> = [
  { value: "solo", label: "Solo Investor", hint: "Angel, scout, or solo GP" },
  { value: "fund", label: "VC Fund", hint: "Shared team diligence and IC" },
  { value: "cvc", label: "Corporate VC", hint: "Strategic venture arm" },
];

const STAGE_OPTIONS = ["Pre-seed", "Seed", "Series A", "Series B+"];
const SECTOR_OPTIONS = ["AI & Infra", "Developer Tools", "Climate & Energy", "FinTech", "Enterprise SaaS", "Bio & Health"];

export function OnboardingWizard({
  userEmail,
  onCreated,
  enableLaunchStep = false,
}: {
  userEmail: string;
  onCreated: (payload: CreatedPayload, options?: { openIntake?: boolean }) => void;
  enableLaunchStep?: boolean;
}) {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [name, setName] = useState("");
  const [fundType, setFundType] = useState<FundType>("fund");
  const [stages, setStages] = useState<string[]>(["Seed"]);
  const [sectors, setSectors] = useState<string[]>([]);
  const [thesis, setThesis] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [createdPayload, setCreatedPayload] = useState<CreatedPayload | null>(null);

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"member" | "viewer">("member");
  const [inviteBusy, setInviteBusy] = useState(false);
  const [inviteError, setInviteError] = useState("");
  const [invites, setInvites] = useState<Array<{ email: string; role: string; url: string }>>([]);
  const [copiedUrl, setCopiedUrl] = useState("");

  const toggleItem = (list: string[], value: string, setter: (next: string[]) => void) => {
    setter(list.includes(value) ? list.filter((item) => item !== value) : [...list, value]);
  };

  const buildThesisSummary = () => {
    const parts: string[] = [];
    if (stages.length > 0) parts.push(`Stages: ${stages.join(", ")}`);
    if (sectors.length > 0) parts.push(`Sectors: ${sectors.join(", ")}`);
    if (thesis.trim()) parts.push(thesis.trim());
    return parts.join(" · ").slice(0, 500);
  };

  const createWorkspace = async (enterLaunchStep: boolean) => {
    if (name.trim().length < 2) return;
    setBusy(true);
    setError("");
    try {
      const data = (await responseData(
        await fetch("/api/organizations", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: name.trim(),
            fund_type: fundType,
            thesis_summary: buildThesisSummary(),
          }),
        }),
      )) as CreatedPayload;
      if (enterLaunchStep) {
        setCreatedPayload(data);
        setStep(3);
      } else {
        onCreated(data);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not create your workspace right now.");
    } finally {
      setBusy(false);
    }
  };

  const handleStep1Submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (name.trim().length < 2) return;
    setError("");
    setStep(2);
  };

  const handleStep2Submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void createWorkspace(enableLaunchStep || fundType !== "solo");
  };

  const handleCreateInvite = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!createdPayload || !inviteEmail.trim()) return;
    setInviteBusy(true);
    setInviteError("");
    try {
      const data = (await responseData(
        await fetch(`/api/vc/api/v1/invitations?organizationId=${encodeURIComponent(createdPayload.organization.id)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email: inviteEmail.trim(), role: inviteRole }),
        }),
      )) as { invite_url?: string };
      if (data.invite_url) {
        setInvites((current) => [{ email: inviteEmail.trim(), role: inviteRole, url: data.invite_url! }, ...current]);
        setInviteEmail("");
      }
    } catch (reason) {
      setInviteError(reason instanceof Error ? reason.message : "Could not generate an invitation link.");
    } finally {
      setInviteBusy(false);
    }
  };

  const copyInviteUrl = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedUrl(url);
      window.setTimeout(() => setCopiedUrl(""), 2000);
    } catch {
      setCopiedUrl("");
    }
  };

  const activeFundLabel = FUND_OPTIONS.find((item) => item.value === fundType)?.label ?? "VC Fund";

  return (
    <section className={styles.card} aria-labelledby="onboarding-title">
      <div className={styles.inkColumn}>
        <div className={styles.intro}>
          <span className={styles.stepCounter}>Step {step} of 3</span>
          <h2 id="onboarding-title">Create your venture workspace</h2>
          <p>
            Provision a tenant-isolated ledger for decks, claims, and committee votes. You begin as workspace administrator.
          </p>
        </div>

        {/* Live workspace preview updating as the investor configures */}
        <div className={styles.livePreview} aria-label="Workspace configuration preview">
          <div className={styles.previewHead}>
            <strong>{name.trim() || "Untitled Fund Workspace"}</strong>
            <span>{activeFundLabel}</span>
          </div>
          <div className={styles.previewMetaRow}>
            <span>Free tier preview</span>
            <span>AI spend disabled</span>
          </div>
          {(stages.length > 0 || sectors.length > 0) && (
            <div className={styles.previewTags}>
              {stages.map((s) => (
                <span key={s}>{s}</span>
              ))}
              {sectors.slice(0, 3).map((s) => (
                <span key={s}>{s}</span>
              ))}
            </div>
          )}
        </div>

        <ol className={styles.stepper} aria-label="Onboarding progress">
          <li className={step === 1 ? styles.stepActive : step > 1 ? styles.stepDone : styles.stepIdle}>
            <span className={styles.stepDot}>{step > 1 ? <Check size={14} strokeWidth={2} /> : "1"}</span>
            <div>
              <strong>Workspace identity</strong>
              <small>Fund name and structure</small>
            </div>
          </li>
          <li className={step === 2 ? styles.stepActive : step > 2 ? styles.stepDone : styles.stepIdle}>
            <span className={styles.stepDot}>{step > 2 ? <Check size={14} strokeWidth={2} /> : "2"}</span>
            <div>
              <strong>Investment thesis</strong>
              <small>Stages and focus areas</small>
            </div>
          </li>
          <li className={step === 3 ? styles.stepActive : styles.stepIdle}>
            <span className={styles.stepDot}>3</span>
            <div>
              <strong>Team and launch</strong>
              <small>Invites and first intake</small>
            </div>
          </li>
        </ol>

        <div className={styles.inviteHint}>
          <strong>Joining an existing fund?</strong> Ask your administrator for an email-matched invite link for <code>{userEmail}</code>. Domain matching alone never grants access.
        </div>
      </div>

      <div className={styles.formColumn}>
        {step === 1 && (
          <form className={styles.form} onSubmit={handleStep1Submit}>
            <label className={styles.field}>
              <span>Workspace or fund name</span>
              <input
                required
                minLength={2}
                maxLength={120}
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="Northstar Seed Fund"
              />
            </label>

            <div className={styles.field}>
              <span>Workspace type</span>
              <div className={styles.fundTypes} role="group" aria-label="Workspace type">
                {FUND_OPTIONS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    className={styles.fundChoice}
                    aria-pressed={fundType === option.value}
                    onClick={() => setFundType(option.value)}
                  >
                    <strong>{option.label}</strong>
                    <small>{option.hint}</small>
                  </button>
                ))}
              </div>
            </div>

            {error && (
              <p className={styles.error} role="alert">
                {error}
              </p>
            )}

            <div className={styles.actions}>
              <small>Starts on the Free plan — AI spend stays disabled until configured</small>
              <div className={styles.actionGroup}>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={busy || name.trim().length < 2}
                  onClick={() => void createWorkspace(false)}
                >
                  <BriefcaseBusiness size={16} strokeWidth={1.5} />
                  <span>{busy ? "Creating workspace" : "Create workspace"}</span>
                </button>
                <button className="primary-button" type="submit" disabled={busy || name.trim().length < 2}>
                  Continue to thesis
                </button>
              </div>
            </div>
          </form>
        )}

        {step === 2 && (
          <form className={styles.form} onSubmit={handleStep2Submit}>
            <div className={styles.field}>
              <span>Target investment stages</span>
              <div className={styles.tagGrid} role="group" aria-label="Target investment stages">
                {STAGE_OPTIONS.map((stage) => (
                  <button
                    key={stage}
                    type="button"
                    className={styles.tagChoice}
                    aria-pressed={stages.includes(stage)}
                    onClick={() => toggleItem(stages, stage, setStages)}
                  >
                    {stage}
                  </button>
                ))}
              </div>
            </div>

            <div className={styles.field}>
              <span>Focus sectors (optional)</span>
              <div className={styles.tagGrid} role="group" aria-label="Focus sectors">
                {SECTOR_OPTIONS.map((sector) => (
                  <button
                    key={sector}
                    type="button"
                    className={styles.tagChoice}
                    aria-pressed={sectors.includes(sector)}
                    onClick={() => toggleItem(sectors, sector, setSectors)}
                  >
                    {sector}
                  </button>
                ))}
              </div>
            </div>

            <label className={styles.field}>
              <span>Investment thesis (optional)</span>
              <textarea
                rows={3}
                maxLength={500}
                value={thesis}
                onChange={(event) => setThesis(event.target.value)}
                placeholder="Pre-seed and Seed B2B developer tools and AI infrastructure in Europe and North America"
              />
            </label>

            {error && (
              <p className={styles.error} role="alert">
                {error}
              </p>
            )}

            <div className={styles.actions}>
              <button type="button" className="secondary-button" onClick={() => setStep(1)} disabled={busy}>
                Back
              </button>
              <button className="primary-button" type="submit" disabled={busy || name.trim().length < 2}>
                <BriefcaseBusiness size={16} strokeWidth={1.5} />
                <span>{busy ? "Creating workspace" : "Create workspace"}</span>
              </button>
            </div>
          </form>
        )}

        {step === 3 && createdPayload && (
          <div className={styles.form}>
            <div className={styles.readyHeader}>
              <span className={styles.readyBadge}>Workspace active</span>
              <h3>{createdPayload.organization.name}</h3>
              <p>
                Your private workspace is live on the Free tier. Invite partners now or jump directly into your first pitch-deck intake.
              </p>
            </div>

            <form className={styles.inviteBox} onSubmit={(event) => void handleCreateInvite(event)}>
              <div className={styles.inviteBoxHead}>
                <UserPlus size={16} strokeWidth={1.5} />
                <div>
                  <strong>Invite a teammate (optional)</strong>
                  <small>Generates a one-time email-matched link</small>
                </div>
              </div>
              <div className={styles.inviteRow}>
                <input
                  type="email"
                  required
                  value={inviteEmail}
                  onChange={(event) => setInviteEmail(event.target.value)}
                  placeholder="partner@fund.vc"
                  aria-label="Teammate email"
                />
                <select
                  aria-label="Teammate role"
                  value={inviteRole}
                  onChange={(event) => setInviteRole(event.target.value as "member" | "viewer")}
                >
                  <option value="member">Member</option>
                  <option value="viewer">Viewer</option>
                </select>
                <button type="submit" className="secondary-button" disabled={inviteBusy || !inviteEmail.trim()}>
                  {inviteBusy ? "Creating" : "Create link"}
                </button>
              </div>
              {inviteError && (
                <p className={styles.error} role="alert">
                  {inviteError}
                </p>
              )}
              {invites.length > 0 && (
                <ul className={styles.inviteList}>
                  {invites.map((item) => (
                    <li key={item.url}>
                      <div>
                        <strong>{item.email}</strong>
                        <small>{item.role}</small>
                      </div>
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => void copyInviteUrl(item.url)}
                      >
                        <Copy size={14} strokeWidth={1.5} />
                        <span>{copiedUrl === item.url ? "Copied" : "Copy link"}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </form>

            <div className={styles.actions}>
              <button
                type="button"
                className="secondary-button"
                onClick={() => onCreated(createdPayload, { openIntake: true })}
              >
                <Plus size={16} strokeWidth={1.5} />
                <span>Add first company</span>
              </button>
              <button
                type="button"
                className="primary-button"
                onClick={() => onCreated(createdPayload)}
              >
                Open workspace
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
