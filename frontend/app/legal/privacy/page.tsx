import Link from "next/link";
import { SiteFooter, SiteHeader } from "../../../features/system/site-chrome";

export const metadata = { title: "Privacy policy" };

export default function PrivacyPage() {
  return (
    <div className="site-page">
      <SiteHeader actions={<Link className="secondary-button" href="/login">Sign in</Link>} />
      <main className="site-wrap">
        <article className="prose-page">
          <h1>Privacy policy</h1>
          <p className="prose-meta">Effective December 2026. Data is stored in Frankfurt (eu-central-1).</p>
          <h2>1. What we store</h2>
          <p>Your account (email, display name, and a scrypt password hash or an OAuth identifier), organization memberships, company records, uploaded pitch decks, evidence excerpts, team notes and append-only audit logs.</p>
          <h2>2. How it is protected</h2>
          <p>Each organization’s records are separated in the database with PostgreSQL forced row-level security, under a restricted role that is not a superuser. Pitch decks sit in a private storage bucket and are opened through signed links that expire after five minutes. Webhook and single sign-on secrets are encrypted at rest.</p>
          <h2>3. Export, retention and deletion</h2>
          <p>Administrators can export the whole organization as a ZIP archive at any time, and can schedule it for deletion. Deletion has a seven-day recovery window. After that, private files and database records are permanently removed.</p>
          <h2>4. Who else processes data</h2>
          <p>The <Link href="/legal/subprocessors">list of subprocessors</Link> names our infrastructure providers and the optional AI and search providers.</p>
        </article>
      </main>
      <SiteFooter />
    </div>
  );
}
