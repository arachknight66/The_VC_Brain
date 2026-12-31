import Link from "next/link";
import { SiteFooter, SiteHeader } from "../../../features/system/site-chrome";

export const metadata = { title: "Terms of service" };

export default function TermsPage() {
  return (
    <div className="site-page">
      <SiteHeader actions={<Link className="secondary-button" href="/login">Sign in</Link>} />
      <main className="site-wrap">
        <article className="prose-page">
          <h1>Terms of service</h1>
          <p className="prose-meta">Effective December 2026. Version 1.0, for the preview.</p>
          <h2>1. What the service is</h2>
          <p>The VC Brain indexes documents, checks claims against sources and records team decisions. AI-written summaries, extracted claims and scores are research aids. They are not investment, legal or financial advice. Investment decisions stay with the people who make them.</p>
          <h2>2. Workspaces and accounts</h2>
          <p>Each organization’s workspace is logically separated in the database with PostgreSQL row-level security. Organization administrators control invitations, roles, spending limits, Slack alerts and deletion of the organization.</p>
          <h2>3. External AI and search</h2>
          <p>AI model and web search calls need your explicit acknowledgment, and stop at the platform and organization spending caps. You are responsible for having the right to upload any deck or other material you add.</p>
          <h2>4. Availability</h2>
          <p>The preview and the free plan are provided on a best-effort basis with no uptime commitment. An uptime commitment applies only under an active paid agreement that includes one.</p>
        </article>
      </main>
      <SiteFooter />
    </div>
  );
}
