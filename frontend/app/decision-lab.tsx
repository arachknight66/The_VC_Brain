"use client";

import { useEffect, useState } from "react";
import { Check, LoaderCircle, Plus, Save, Scale, ShieldCheck, SlidersHorizontal, Trash2, X } from "lucide-react";

type DecisionCompany = {
  company_id: string;
  name: string;
  sector: string | null;
  stage: string | null;
};
type DecisionDossier = {
  company?: DecisionCompany;
  evaluations: Array<{
    run_number: number;
    status: string;
    created_at: string;
    evidence: unknown[];
    claims: Array<{ evidence_references?: Array<{ evidence_id: string }> }>;
  }>;
  ratings: Array<{ score: number }>;
  decisions: Array<{ outcome: string; decided_by: string; decided_at: string }>;
};
type SavedDecisionScenario = {
  scenario_id: string;
  name: string;
  assumptions: { conviction_weight?: number };
  company_ids: string[];
  version: number;
  updated_at: string;
  created_by?: string;
};

async function readApiResponse(response: Response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const message = typeof detail === "string" ? detail : detail?.message || data.error || `Request failed (${response.status})`;
    throw Object.assign(new Error(message), { status: response.status, detail, code: data.error || detail?.code });
  }
  return data;
}

function isAccessRevoked(error: unknown) {
  const typed = error as Error & { status?: number; code?: string };
  return typed.status === 401 || typed.status === 403 || typed.code === "no_membership" || typed.code === "membership_not_found";
}

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

function formatOutcome(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export default function DecisionLab({ companies, organizationId, role, onOpen, onAccessRevoked }: {
  companies: DecisionCompany[];
  organizationId: string;
  role: "admin" | "member" | "viewer" | "";
  onOpen: (companyId: string) => void;
  onAccessRevoked: () => void;
}) {
  const [selected, setSelected] = useState<DecisionCompany[]>([]);
  const [dossiers, setDossiers] = useState<Record<string, DecisionDossier>>({});
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [convictionWeight, setConvictionWeight] = useState(50);
  const [savedScenarios, setSavedScenarios] = useState<SavedDecisionScenario[]>([]);
  const [activeScenario, setActiveScenario] = useState<SavedDecisionScenario | null>(null);
  const [scenarioName, setScenarioName] = useState("");
  const [scenarioBusy, setScenarioBusy] = useState(false);
  const [scenarioMessage, setScenarioMessage] = useState("");
  const [scenarioError, setScenarioError] = useState("");
  const canWriteScenarios = role === "admin" || role === "member";
  const evidenceWeight = 100 - convictionWeight;

  const scenariosUrl = `/api/vc/api/v1/decision-scenarios?organizationId=${encodeURIComponent(organizationId)}`;
  const refreshScenarios = async () => {
    const data = await readApiResponse(await fetch(scenariosUrl, { cache: "no-store" }));
    setSavedScenarios(data.scenarios ?? data.results ?? []);
  };
  const retryScenarios = async () => {
    setScenarioError("");
    try { await refreshScenarios(); }
    catch (error) {
      if (isAccessRevoked(error)) onAccessRevoked();
      setScenarioError(error instanceof Error ? error.message : "Shared scenarios could not be loaded.");
    }
  };
  useEffect(() => {
    let active = true;
    void fetch(scenariosUrl, { cache: "no-store" }).then(readApiResponse).then((data) => {
      if (active) setSavedScenarios(data.scenarios ?? data.results ?? []);
    }).catch((error) => {
      if (!active) return;
      if (isAccessRevoked(error)) onAccessRevoked();
      setScenarioError(error instanceof Error ? error.message : "Shared scenarios could not be loaded.");
    });
    return () => { active = false; };
  }, [scenariosUrl, onAccessRevoked]);

  const loadDossier = async (company: DecisionCompany): Promise<DecisionDossier | null> => {
    setErrors((current) => ({ ...current, [company.company_id]: "" }));
    setLoading((current) => ({ ...current, [company.company_id]: true }));
    try {
      const data = await readApiResponse(await fetch(`/api/vc/api/v1/companies/${encodeURIComponent(company.company_id)}?organizationId=${encodeURIComponent(organizationId)}`, { cache: "no-store" }));
      setDossiers((current) => ({ ...current, [company.company_id]: data as DecisionDossier }));
      return data as DecisionDossier;
    } catch (error) {
      if (isAccessRevoked(error)) onAccessRevoked();
      setErrors((current) => ({ ...current, [company.company_id]: error instanceof Error ? error.message : "Company evidence could not be loaded." }));
      return null;
    } finally {
      setLoading((current) => ({ ...current, [company.company_id]: false }));
    }
  };

  const openScenario = async (scenario: SavedDecisionScenario) => {
    setScenarioError(""); setScenarioMessage(""); setScenarioBusy(true);
    try {
      const loaded = await Promise.all(scenario.company_ids.slice(0, 4).map(async (companyId) => {
        const known = companies.find((item) => item.company_id === companyId);
        if (known) { await loadDossier(known); return known; }
        const dossier = await loadDossier({ company_id: companyId, name: companyId, sector: null, stage: null });
        return dossier?.company ?? { company_id: companyId, name: companyId, sector: null, stage: null };
      }));
      setSelected(loaded);
      setConvictionWeight(Math.max(0, Math.min(100, scenario.assumptions?.conviction_weight ?? 50)));
      setActiveScenario(scenario);
      setScenarioName(scenario.name);
      setScenarioMessage(`Loaded shared scenario “${scenario.name}”.`);
    } finally { setScenarioBusy(false); }
  };

  const saveScenario = async (asNew = false) => {
    const name = scenarioName.trim();
    if (!name) { setScenarioError("Give this scenario a name before saving."); return; }
    if (!selected.length) { setScenarioError("Add at least one company before saving a shared scenario."); return; }
    setScenarioError(""); setScenarioMessage(""); setScenarioBusy(true);
    const updating = activeScenario && !asNew;
    try {
      const response = await fetch(updating ? `${scenariosUrl.replace(/\?.*$/, "")}/${encodeURIComponent(activeScenario.scenario_id)}?organizationId=${encodeURIComponent(organizationId)}` : scenariosUrl, {
        method: updating ? "PUT" : "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name, assumptions: { conviction_weight: convictionWeight }, company_ids: selected.map((company) => company.company_id), ...(updating ? { expected_version: activeScenario.version } : {}) }),
      });
      const saved = await readApiResponse(response) as SavedDecisionScenario;
      setActiveScenario(saved); setScenarioName(saved.name);
      await refreshScenarios();
      setScenarioMessage(updating ? "Shared scenario updated for your team." : "Scenario saved for your team.");
    } catch (error) {
      if (isAccessRevoked(error)) onAccessRevoked();
      setScenarioError(error instanceof Error ? error.message : "Scenario could not be saved. Your current assumptions are still here.");
      if ((error as { status?: number }).status === 409) {
        setScenarioMessage("This scenario changed in another session. Your current draft is preserved; choose it from the shared list to load the latest version before updating.");
        void refreshScenarios().catch(() => undefined);
      }
    } finally { setScenarioBusy(false); }
  };

  const deleteScenario = async (scenario: SavedDecisionScenario) => {
    if (!window.confirm(`Remove “${scenario.name}” for everyone in this organization?`)) return;
    setScenarioError(""); setScenarioMessage(""); setScenarioBusy(true);
    try {
      const response = await fetch(`${scenariosUrl.replace(/\?.*$/, "")}/${encodeURIComponent(scenario.scenario_id)}?organizationId=${encodeURIComponent(organizationId)}&expected_version=${scenario.version}`, { method: "DELETE" });
      if (!response.ok) await readApiResponse(response);
      if (activeScenario?.scenario_id === scenario.scenario_id) { setActiveScenario(null); setScenarioName(""); }
      await refreshScenarios();
      setScenarioMessage(`Removed “${scenario.name}” from shared scenarios.`);
    } catch (error) {
      if (isAccessRevoked(error)) onAccessRevoked();
      setScenarioError(error instanceof Error ? error.message : "Scenario could not be removed.");
      if ((error as { status?: number }).status === 409) {
        setScenarioMessage("This scenario changed in another session. The latest version is shown in the shared list; reload it before trying again.");
        void refreshScenarios().catch(() => undefined);
      }
    } finally { setScenarioBusy(false); }
  };

  const addCompany = (company: DecisionCompany) => {
    if (selected.some((item) => item.company_id === company.company_id) || selected.length >= 4) return;
    setSelected((current) => [...current, company]);
    void loadDossier(company);
  };

  const metrics = selected.map((company) => {
    const dossier = dossiers[company.company_id];
    const latest = dossier?.evaluations.slice().sort((left, right) => right.run_number - left.run_number)[0];
    const claims = latest?.claims ?? [];
    const linkedClaims = claims.filter((claim) => claim.evidence_references?.some((reference) => Boolean(reference.evidence_id))).length;
    const ratings = dossier?.ratings ?? [];
    const averageRating = ratings.length ? ratings.reduce((sum, rating) => sum + rating.score, 0) / ratings.length : null;
    const evidenceCoverage = claims.length ? linkedClaims / claims.length : null;
    const completedRun = Boolean(latest && ["succeeded", "partial"].includes(latest.status));
    const convictionPoints = averageRating === null ? null : (averageRating / 5) * convictionWeight;
    const evidencePoints = evidenceCoverage === null ? null : evidenceCoverage * evidenceWeight;
    const score = completedRun && convictionPoints !== null && evidencePoints !== null
      ? Math.round(convictionPoints + evidencePoints)
      : null;
    const latestDecision = dossier?.decisions.slice().sort((left, right) => right.decided_at.localeCompare(left.decided_at))[0];
    return { company, dossier, latest, claims, linkedClaims, ratings, averageRating, convictionPoints, evidencePoints, score, latestDecision };
  }).sort((left, right) => (right.score ?? -1) - (left.score ?? -1));
  const ranked = metrics.filter((item) => item.score !== null);
  const unranked = metrics.filter((item) => item.score === null);

  return <section className="decision-lab" id="decision-lab" aria-labelledby="decision-lab-title">
    <header className="decision-lab-heading">
      <div>
        <span className="section-kicker"><Scale size={14} strokeWidth={1.5} /> Scenario comparison</span>
        <h2 id="decision-lab-title">Decision Lab</h2>
        <p>Weight team conviction against claim-to-evidence coverage across up to four companies</p>
      </div>
      <span className="decision-lab-count">{selected.length} / 4 selected</span>
    </header>
    <div className="decision-lab-layout">
      <aside className="decision-lab-controls" aria-label="Scenario assumptions">
        <div className="decision-dial">
          <div className="decision-dial-head">
            <SlidersHorizontal size={15} strokeWidth={1.5} />
            <span>Conviction weight</span>
          </div>
          <strong>{convictionWeight}<small>%</small></strong>
          <input aria-label="Team conviction weight" type="range" min="0" max="100" step="5" value={convictionWeight} onChange={(event) => setConvictionWeight(Number(event.target.value))} />
          <div className="decision-dial-legend">
            <span>Team conviction <strong>{convictionWeight}%</strong></span>
            <span>Evidence coverage <strong>{evidenceWeight}%</strong></span>
          </div>
          <div className="decision-lab-presets" role="group" aria-label="Scenario presets">
            <button type="button" aria-pressed={convictionWeight === 50} onClick={() => setConvictionWeight(50)}>Balanced</button>
            <button type="button" aria-pressed={convictionWeight === 30} onClick={() => setConvictionWeight(30)}>Evidence first</button>
            <button type="button" aria-pressed={convictionWeight === 70} onClick={() => setConvictionWeight(70)}>Conviction first</button>
          </div>
        </div>
        <p className="decision-lab-formula">Score = normalized team rating × weight + linked claim share × weight</p>
        <section className="shared-scenarios" aria-labelledby="shared-scenarios-title">
          <h3 id="shared-scenarios-title">Shared scenarios</h3>
          {canWriteScenarios && <>
          <label htmlFor="scenario-name">Scenario name</label>
          <input id="scenario-name" maxLength={120} value={scenarioName} onChange={(event) => setScenarioName(event.target.value)} placeholder="Q4 evidence-weighted IC" />
          <div className="shared-scenario-actions"><button type="button" className="primary-button" onClick={() => void saveScenario()} disabled={scenarioBusy || !selected.length}><Save size={14} />{scenarioBusy ? "Saving…" : activeScenario ? "Update shared" : "Save shared"}</button>{activeScenario && <button type="button" className="secondary-button" onClick={() => void saveScenario(true)} disabled={scenarioBusy}>Save as new</button>}</div>
          {scenarioError && <p className="scenario-feedback error" role="alert">{scenarioError} <button type="button" className="text-button" onClick={() => void retryScenarios()}>Retry shared scenarios</button></p>}{scenarioMessage && <p className="scenario-feedback" role="status">{scenarioMessage}</p>}
          </>}
          {role === "viewer" && scenarioError && <p className="scenario-feedback error" role="alert">{scenarioError} <button type="button" className="text-button" onClick={() => void retryScenarios()}>Retry shared scenarios</button></p>}{role === "viewer" && scenarioMessage && <p className="scenario-feedback" role="status">{scenarioMessage}</p>}
          {savedScenarios.length > 0 ? <ul className="shared-scenario-list">{savedScenarios.map((scenario) => <li key={scenario.scenario_id}><button type="button" onClick={() => void openScenario(scenario)} disabled={scenarioBusy}><strong>{scenario.name}</strong><small>{scenario.company_ids.length} companies, {scenario.assumptions?.conviction_weight ?? 50}% conviction, updated {formatDate(scenario.updated_at)}</small></button>{canWriteScenarios && <button type="button" className="shared-scenario-delete" aria-label={`Delete shared scenario ${scenario.name}`} onClick={() => void deleteScenario(scenario)} disabled={scenarioBusy}><Trash2 size={14} /></button>}</li>)}</ul> : !scenarioError && <p className="scenario-empty">Saved mixes appear here for everyone in this workspace.</p>}
        </section>
      </aside>
      <div className="decision-lab-main-col">
        <details open className="decision-lab-candidates">
          <summary>Compare companies from pipeline ({companies.length})</summary>
          <div>
            {companies.map((company) => {
              const isSelected = selected.some((item) => item.company_id === company.company_id);
              return <button type="button" key={company.company_id} aria-label={`${isSelected ? "Remove" : "Add"} ${company.name}`} aria-pressed={isSelected} disabled={!isSelected && selected.length >= 4} onClick={() => isSelected ? setSelected((current) => current.filter((item) => item.company_id !== company.company_id)) : addCompany(company)}><span><strong>{company.name}</strong><small>{[company.sector, company.stage].filter(Boolean).join(", ") || "Profile pending"}</small></span>{loading[company.company_id] ? <LoaderCircle className="spin" size={14} /> : isSelected ? <Check size={15} strokeWidth={1.75} /> : <Plus size={15} strokeWidth={1.5} />}</button>;
            })}
            {!companies.length && <p>Add companies in Discovery, then select up to four here to compare.</p>}
          </div>
        </details>

        <div className="decision-lab-results">
          <div className="decision-lab-results-head"><div><h3>Scenario ranking</h3><p>Reorders live as you adjust the mix. Not an investment recommendation.</p></div><span>{ranked.length} rankable</span></div>
          {!selected.length && <div className="decision-lab-empty"><strong>Select up to four companies above</strong><p>Pick companies from your pipeline to compare team conviction ratings against linked evidence coverage.</p></div>}
          {ranked.map((item, index) => <article className="decision-result" aria-label={`${item.company.name} scenario result`} key={item.company.company_id}>
            <span className="decision-result-rank">{index + 1}</span>
            <div className="decision-result-main"><h4>{item.company.name}</h4><p>{[item.company.sector || "Sector unknown", item.company.stage || "Stage unknown"].join(", ")}</p><div className="decision-result-explain"><span>Team rating <strong>{item.averageRating!.toFixed(1)} / 5</strong><small>{item.ratings.length} member rating{item.ratings.length === 1 ? "" : "s"}</small></span><span>Evidence links <strong>{item.linkedClaims} / {item.claims.length} claims</strong><small>{item.latest?.evidence.length ?? 0} stored evidence, run {item.latest?.run_number}, {item.latest ? formatDate(item.latest.created_at) : "date unavailable"}</small></span></div></div>
            <div className="decision-result-score"><span>Scenario score</span><strong>{item.score}</strong><small>{Math.round(item.convictionPoints ?? 0)} + {Math.round(item.evidencePoints ?? 0)} pts</small><button type="button" className="text-button" onClick={() => onOpen(item.company.company_id)}>Open dossier</button></div>
            <section className="decision-recorded" aria-label="Recorded partner decision"><span>Recorded partner decision</span>{item.latestDecision ? <><strong>{formatOutcome(item.latestDecision.outcome)}</strong><small>{item.latestDecision.decided_by.replace(/^user:/, "")}, {formatDate(item.latestDecision.decided_at)}</small></> : <small>No partner decision recorded</small>}</section>
            <button type="button" className="decision-remove" aria-label={`Remove ${item.company.name} from scenario`} onClick={() => setSelected((current) => current.filter((company) => company.company_id !== item.company.company_id))}><X size={14} /></button>
          </article>)}
          {unranked.map((item) => <article className="decision-unranked" aria-label={`${item.company.name} not enough data`} key={item.company.company_id}>
            <div><strong>{item.company.name}</strong><span>{loading[item.company.company_id] ? "Loading ratings and evidence…" : errors[item.company.company_id] || (item.dossier ? "Needs a completed evaluation with at least one claim, plus at least one team rating." : "Waiting for this company’s evidence and ratings.")}</span></div>
            {errors[item.company.company_id] && <button type="button" className="text-button" onClick={() => void loadDossier(item.company)}>Retry</button>}
            <button type="button" className="decision-remove" aria-label={`Remove ${item.company.name} from scenario`} onClick={() => setSelected((current) => current.filter((company) => company.company_id !== item.company.company_id))}><X size={14} /></button>
          </article>)}
        </div>

        <div className="decision-lab-note"><ShieldCheck size={15} strokeWidth={1.5} /><p><strong>Model boundary:</strong> the score uses only team ratings and claim-to-evidence links. It excludes AI evaluation scores and partner decisions. Evidence links indicate traceability, not truth.</p></div>
      </div>
    </div>
  </section>;
}
