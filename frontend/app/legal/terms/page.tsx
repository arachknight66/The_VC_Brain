import Link from "next/link";

export const metadata = {
  title: "Terms of Service — The VC Brain",
};

export default function TermsPage() {
  return (
    <main className="product-shell" style={{ maxWidth: 820, paddingBlock: 48 }}>
      <p><Link href="/" className="text-button">← Back to The VC Brain</Link></p>
      <span className="section-kicker">Legal &amp; Governance</span>
      <h1>Terms of Service</h1>
      <p>Effective date: December 2026 · Version 1.0 (Commercial GA Draft)</p>
      <section style={{ display: "flex", flexDirection: "column", gap: 16, marginTop: 24 }}>
        <h2>1. Nature of the Service</h2>
        <p>The VC Brain provides evidence-grounded venture research, document indexing, and team workflow tooling. All AI-generated summaries, extracted claims, and scores are research aids only and do not constitute investment, legal, or financial advice. Final investment decisions remain solely with human partners.</p>
        <h2>2. Tenant Isolation &amp; Account Responsibility</h2>
        <p>Each organization workspace is logically isolated via PostgreSQL Row-Level Security. Organization administrators control member invitations, role changes, spend limits, Slack integrations, and organization deletion requests.</p>
        <h2>3. External AI &amp; Search Processing</h2>
        <p>External AI model and web search calls require explicit user acknowledgment and configured platform and organization spend caps. You are responsible for ensuring you have rights to upload any pitch decks or materials submitted to your workspace.</p>
        <h2>4. Acceptable Use &amp; Availability</h2>
        <p>Preview and Free-tier deployments are provided on a best-effort basis without uptime SLAs. Paid Commercial GA SLAs apply only under an active paid subscription agreement.</p>
      </section>
    </main>
  );
}
