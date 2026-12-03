import { Radar } from "lucide-react";

type DiscoveryCompany = {
  company_id: string;
  name: string;
  sector: string | null;
  stage: string | null;
  geography: string | null;
};

const DISCOVERY_STAGES = ["Pre-seed", "Seed", "Series A", "Series B+", "Unknown"] as const;

function discoveryStage(stage: string | null): (typeof DISCOVERY_STAGES)[number] {
  const value = (stage || "").trim().toLowerCase();
  if (!value) return "Unknown";
  if (/pre[-\s]?seed|angel|ideation|early[-\s]?stage/.test(value)) return "Pre-seed";
  if (/\bseed\b/.test(value)) return "Seed";
  if (/series\s*a\b|^a\b/.test(value)) return "Series A";
  if (/series\s*[b-z]\b|growth|late[-\s]?stage/.test(value)) return "Series B+";
  return "Unknown";
}

export default function DiscoveryMap({ companies, onOpen }: { companies: DiscoveryCompany[]; onOpen: (companyId: string) => void }) {
  const sectors = [...new Set(companies.map((company) => company.sector?.trim() || "Unknown"))]
    .sort((left, right) => left === "Unknown" ? 1 : right === "Unknown" ? -1 : left.localeCompare(right));
  return <section className="discovery-map" role="region" aria-label="Company discovery map">
    <div className="discovery-map-intro"><span><Radar size={16} /> {companies.length} current search result{companies.length === 1 ? "" : "s"}</span><p>Grouped by recorded funding round and sector. This view does not rank companies.</p></div>
    <div className="discovery-map-scroll" tabIndex={0} aria-label="Scrollable sector and funding round map">
      <table className="discovery-map-table"><caption>Companies by sector and recorded funding round</caption>
        <thead><tr><th scope="col">Sector</th>{DISCOVERY_STAGES.map((stage) => <th scope="col" key={stage}>{stage}</th>)}</tr></thead>
        <tbody>{sectors.map((sector) => <tr key={sector}><th scope="row">{sector}</th>{DISCOVERY_STAGES.map((stage) => {
          const matches = companies.filter((company) => (company.sector?.trim() || "Unknown") === sector && discoveryStage(company.stage) === stage);
          return <td key={stage} data-stage={stage}>
            {matches.length > 0 && <><span className="discovery-cell-count">{matches.length} company{matches.length === 1 ? "" : "ies"}</span><div className="discovery-map-nodes">{matches.map((company) => <button type="button" key={company.company_id} className="discovery-map-node" aria-label={`${company.name}, ${company.stage || "Unknown funding round"}, ${company.sector || "Unknown sector"}${company.geography ? `, ${company.geography}` : ""}`} onClick={() => onOpen(company.company_id)}><strong>{company.name}</strong>{company.geography && <small>{company.geography}</small>}</button>)}</div></>}
          </td>;
        })}</tr>)}</tbody>
      </table>
    </div>
    <p className="discovery-map-note">“Unknown” means the company record has no matching sector or funding round.</p>
  </section>;
}
