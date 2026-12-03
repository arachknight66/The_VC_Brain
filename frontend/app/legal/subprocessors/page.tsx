import Link from "next/link";

export const metadata = {
  title: "AI & Infrastructure Subprocessors — The VC Brain",
};

const SUBPROCESSORS = [
  ["Vercel", "Web application hosting & authenticated BFF proxy", "Global Edge / US-EU"],
  ["Render", "FastAPI application runtime, bounded workers, isolated PDF parser", "Frankfurt (eu-central-1)"],
  ["Supabase", "PostgreSQL 16 + pgvector database & private object storage", "Frankfurt (eu-central-1)"],
  ["OpenAI (Opt-in)", "Structured claim verification, memo drafting, vision sampling, embeddings, Investor Chat", "US / Provider-managed"],
  ["Tavily (Opt-in)", "Public indexed web search for claim grounding and watchlist monitoring", "US / Provider-managed"],
  ["Slack (Opt-in)", "Organization-configured incoming webhook alerts (minimal metadata only)", "Workspace-configured"],
  ["Resend (Opt-in)", "Transactional magic sign-in link email delivery", "US / EU"],
  ["Stripe (Opt-in GA)", "Subscription checkout, customer portal, and invoicing when live billing is enabled", "US / EU"],
];

export default function SubprocessorsPage() {
  return (
    <main className="product-shell" style={{ maxWidth: 860, paddingBlock: 48 }}>
      <p><Link href="/" className="text-button">← Back to The VC Brain</Link></p>
      <span className="section-kicker">Transparency &amp; Compliance</span>
      <h1>AI &amp; Infrastructure Subprocessors</h1>
      <p>Opt-in AI and search subprocessors receive data only after explicit user acknowledgment and within configured platform and organization spend caps.</p>
      <table style={{ width: "100%", borderCollapse: "collapse", marginTop: 24, fontSize: 14 }}>
        <thead>
          <tr style={{ textAlign: "left", borderBottom: "1px solid var(--color-border-subtle)" }}>
            <th style={{ padding: "10px 8px" }}>Provider</th>
            <th style={{ padding: "10px 8px" }}>Purpose</th>
            <th style={{ padding: "10px 8px" }}>Region</th>
          </tr>
        </thead>
        <tbody>
          {SUBPROCESSORS.map(([name, purpose, region]) => (
            <tr key={name} style={{ borderBottom: "1px solid var(--color-border-subtle)" }}>
              <td style={{ padding: "10px 8px", fontWeight: 600 }}>{name}</td>
              <td style={{ padding: "10px 8px" }}>{purpose}</td>
              <td style={{ padding: "10px 8px" }}>{region}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
