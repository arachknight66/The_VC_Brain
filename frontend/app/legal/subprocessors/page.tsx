import Link from "next/link";
import { SiteFooter, SiteHeader } from "../../../features/system/site-chrome";

export const metadata = { title: "Subprocessors" };

const SUBPROCESSORS = [
  ["Vercel", "Web application hosting", "Global Edge / US-EU"],
  ["Render", "API, background workers and PDF reading", "Frankfurt (eu-central-1)"],
  ["Supabase", "Database and private file storage", "Frankfurt (eu-central-1)"],
  ["OpenAI (optional)", "Claim checking, memo drafting, reading slides, similarity search and company chat", "US / Provider-managed"],
  ["Tavily (optional)", "Public web search for checking claims and monitoring watchlists", "US / Provider-managed"],
  ["Slack (optional)", "Alerts to a channel your organization sets up, with minimal metadata", "Workspace-configured"],
  ["Resend (optional)", "Sign-in and confirmation email", "US / EU"],
  ["Stripe (not active yet)", "Checkout and invoices, once paid plans open", "US / EU"],
];

export default function SubprocessorsPage() {
  return (
    <div className="site-page">
      <SiteHeader actions={<Link className="secondary-button" href="/login">Sign in</Link>} />
      <main className="site-wrap">
        <article className="prose-page">
          <h1>Subprocessors</h1>
          <p>These companies process data for The VC Brain. The optional ones receive data only after someone in your organization turns the feature on and acknowledges it, and only within your spending caps.</p>
          <div className="table-scroll">
            <table className="plain-table">
              <thead><tr><th scope="col">Provider</th><th scope="col">What it does</th><th scope="col">Region</th></tr></thead>
              <tbody>
                {SUBPROCESSORS.map(([name, purpose, region]) => (
                  <tr key={name}><th scope="row">{name}</th><td>{purpose}</td><td>{region}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>
      </main>
      <SiteFooter />
    </div>
  );
}
