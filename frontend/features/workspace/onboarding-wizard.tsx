"use client";

import { type FormEvent, useState } from "react";
import { BriefcaseBusiness, Sparkles } from "lucide-react";
import { responseData, type Organization } from "./types";
import styles from "./onboarding-wizard.module.css";

type FundType = "solo" | "fund" | "cvc";

const FUND_OPTIONS: Array<{ value: FundType; label: string; hint: string }> = [
  { value: "solo", label: "Solo Investor", hint: "Angel, scout, or solo GP" },
  { value: "fund", label: "VC Fund", hint: "Shared team diligence & IC" },
  { value: "cvc", label: "Corporate VC", hint: "Strategic venture arm" },
];

export function OnboardingWizard({
  userEmail,
  onCreated,
}: {
  userEmail: string;
  onCreated: (payload: { organization: Organization; organizations: Organization[]; role: "admin" | "member" | "viewer" }) => void;
}) {
  const [name, setName] = useState("");
  const [fundType, setFundType] = useState<FundType>("fund");
  const [thesis, setThesis] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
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
            thesis_summary: thesis.trim(),
          }),
        }),
      )) as { organization: Organization; organizations: Organization[]; role: "admin" | "member" | "viewer" };
      onCreated(data);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not create your workspace right now.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={styles.card} aria-labelledby="onboarding-title">
      <div className={styles.intro}>
        <span className="section-kicker">
          <Sparkles size={14} />
          Self-serve workspace setup
        </span>
        <h2 id="onboarding-title">Create your venture workspace</h2>
        <p>
          Start a tenant-isolated workspace for your deals, decks, evidence ledger, and IC memos. You will start as the workspace administrator and can invite teammates anytime.
        </p>
        <div className={styles.inviteHint}>
          <strong>Joining an existing fund?</strong> Ask your fund administrator to send an invitation link for <code>{userEmail}</code>. A matching email domain alone never grants access.
        </div>
      </div>

      <form className={styles.form} onSubmit={(event) => void submit(event)}>
        <label className={styles.field}>
          Workspace or fund name
          <input
            required
            minLength={2}
            maxLength={120}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Northstar Seed Fund"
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

        <label className={styles.field}>
          Investment thesis (optional)
          <textarea
            rows={2}
            maxLength={500}
            value={thesis}
            onChange={(event) => setThesis(event.target.value)}
            placeholder="e.g. Pre-seed & Seed B2B developer tools and AI infrastructure in Europe and North America."
          />
        </label>

        {error && <p className={styles.error} role="alert">{error}</p>}

        <div className={styles.actions}>
          <small>Starts on the Free plan · AI spend stays disabled until configured</small>
          <button className="primary-button" type="submit" disabled={busy || name.trim().length < 2}>
            <BriefcaseBusiness size={16} />
            {busy ? "Creating workspace…" : "Create workspace"}
          </button>
        </div>
      </form>
    </section>
  );
}
