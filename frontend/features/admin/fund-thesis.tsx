"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { formatThesis, parseThesis, SECTOR_OPTIONS, STAGE_OPTIONS, THESIS_MAX_LENGTH, type FundThesis } from "../workspace/thesis";
import { responseData } from "../workspace/types";
import styles from "../workspace/onboarding-wizard.module.css";

export function FundThesisSettings({ organizationId }: { organizationId: string }) {
  const [thesis, setThesis] = useState<FundThesis | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const url = `/api/vc/api/v1/organization?organizationId=${encodeURIComponent(organizationId)}`;

  const load = useCallback(async () => {
    const data = await responseData(await fetch(url, { cache: "no-store" }));
    return parseThesis(String(data.thesis_summary ?? ""));
  }, [url]);

  useEffect(() => {
    let active = true;
    load().then((value) => { if (active) setThesis(value); }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : "The thesis could not be loaded.");
    });
    return () => { active = false; };
  }, [load]);

  const retry = async () => {
    setError("");
    try { setThesis(await load()); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "The thesis could not be loaded."); }
  };

  const change = (next: Partial<FundThesis>) => {
    setSaved(false);
    setThesis((current) => current && { ...current, ...next });
  };
  const toggle = (list: string[], value: string) => list.includes(value) ? list.filter((item) => item !== value) : [...list, value];

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!thesis) return;
    setBusy(true); setSaved(false); setError("");
    try {
      const data = await responseData(await fetch(url, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ thesis_summary: formatThesis(thesis) }),
      }));
      setThesis(parseThesis(String(data.thesis_summary ?? "")));
      setSaved(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The thesis was not saved. Your changes are still here.");
    } finally { setBusy(false); }
  };

  const notesRoom = thesis ? THESIS_MAX_LENGTH - formatThesis({ ...thesis, notes: "" }).length - 3 : THESIS_MAX_LENGTH;
  return <section className="settings-section" aria-label="Investment thesis">
    <header><div><h2>Investment thesis</h2><p>A new company outside these stages or sectors is set aside before any AI spending. Leave a list empty to accept everything.</p></div></header>
    {!thesis && !error && <p role="status">Loading the thesis…</p>}
    {!thesis && error && <p role="alert" className="invite-popover-error">{error} <button type="button" className="text-button" onClick={() => void retry()}>Retry</button></p>}
    {thesis && <form className={styles.form} onSubmit={save}>
      <div className={styles.field}>
        <span>Stages</span>
        <div className={styles.tagGrid} role="group" aria-label="Stages">
          {STAGE_OPTIONS.map((stage) => <button key={stage} type="button" className={styles.tagChoice} aria-pressed={thesis.stages.includes(stage)} onClick={() => change({ stages: toggle(thesis.stages, stage) })}>{stage}</button>)}
        </div>
      </div>
      <div className={styles.field}>
        <span>Sectors</span>
        <div className={styles.tagGrid} role="group" aria-label="Sectors">
          {SECTOR_OPTIONS.map((sector) => <button key={sector} type="button" className={styles.tagChoice} aria-pressed={thesis.sectors.includes(sector)} onClick={() => change({ sectors: toggle(thesis.sectors, sector) })}>{sector}</button>)}
        </div>
      </div>
      <label className={styles.field}>
        <span>Notes for your team</span>
        <textarea rows={3} maxLength={notesRoom} value={thesis.notes} onChange={(event) => change({ notes: event.target.value })} />
        <small>Notes don’t screen companies.</small>
      </label>
      <div className={styles.actions}><button className="primary-button" disabled={busy}>{busy ? "Saving…" : "Save thesis"}</button></div>
      {saved && <small role="status" className="budget-success">Thesis saved. It applies to evaluations from now on.</small>}
      {error && <small role="alert" className="invite-popover-error">{error}</small>}
    </form>}
  </section>;
}
