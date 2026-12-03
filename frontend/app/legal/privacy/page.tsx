import Link from "next/link";

export const metadata = {
  title: "Privacy Policy & Data Residency — The VC Brain",
};

export default function PrivacyPage() {
  return (
    <main className="product-shell" style={{ maxWidth: 820, paddingBlock: 48 }}>
      <p><Link href="/" className="text-button">← Back to The VC Brain</Link></p>
      <span className="section-kicker">Privacy &amp; GDPR</span>
      <h1>Privacy Policy &amp; Data Residency</h1>
      <p>Effective date: December 2026 · Primary Storage Region: Frankfurt (eu-central-1)</p>
      <section style={{ display: "flex", flexDirection: "column", gap: 16, marginTop: 24 }}>
        <h2>1. Data We Store</h2>
        <p>We store account authentication identifiers (email, display name, scrypt password hashes or OAuth identity metadata), organization memberships, company dossiers, uploaded private pitch decks, evidence excerpts, team notes, and append-only audit logs.</p>
        <h2>2. Encryption &amp; Access Controls</h2>
        <p>Tenant records are enforced at the database layer with PostgreSQL Forced Row-Level Security under a restricted non-superuser runtime role. Private pitch decks are stored in a private object bucket served only via short-lived five-minute signed links. Webhook and SSO secrets are encrypted at rest with Fernet symmetric encryption.</p>
        <h2>3. Retention, Export &amp; Deletion</h2>
        <p>Organization administrators can export a complete tenant ZIP archive at any time and can schedule full organization deletion with a seven-day recovery window, after which private objects and tenant database rows are permanently purged.</p>
        <h2>4. Subprocessors</h2>
        <p>See our <Link href="/legal/subprocessors" className="text-button">Subprocessor Disclosure</Link> for infrastructure and optional AI/search providers.</p>
      </section>
    </main>
  );
}
