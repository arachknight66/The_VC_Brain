import { ArrowRight, CheckCircle2, Radar, ShieldCheck, Sparkles } from "lucide-react";
import Link from "next/link";
import ProductWorkspace from "./product-workspace";
import { getAppUser } from "./app-auth";
import { microsoftOAuthConfigured } from "./microsoft-auth";
import { SignInPanel } from "../features/auth/sign-in-panel";

export const dynamic = "force-dynamic";

const loginHref = "/api/auth/google/start?return_to=%2F";
const microsoftLoginHref = "/api/auth/microsoft/start?return_to=%2F";

export default async function Page({
  searchParams,
}: {
  searchParams?: Promise<{ auth_error?: string }>;
}) {
  const user = await getAppUser();
  const authError = (await searchParams)?.auth_error;

  if (user) {
    return <ProductWorkspace currentUser={user} />;
  }

  return (
    <main className="landing-shell">
      <nav className="landing-nav" aria-label="Landing navigation">
        <div className="logo" aria-label="The VC Brain">
          <span className="logo-mark">
            <span />
            <span />
            <span />
            <span />
          </span>
          <span>
            <strong>The VC Brain</strong>
            <small>Investment OS</small>
          </span>
        </div>
        <Link prefetch={false} className="secondary-button" href={loginHref}>
          Sign in to your investment operating system
          <ArrowRight size={14} />
        </Link>
      </nav>

      <section className="landing-hero" aria-labelledby="landing-title">
        <div className="landing-copy">
          <span className="section-kicker">
            <Sparkles size={14} />
            Evidence-first venture workspace
          </span>
          <h1 id="landing-title">The VC Brain</h1>
          <p>
            Move from sourcing signal to diligence memo with provenance, confidence, and shared investor workflows in one quiet operating system.
          </p>
          {authError && (
            <p className="auth-error landing-error" role="alert">
              {authError}
            </p>
          )}
          <div className="landing-actions">
            <SignInPanel
              googleHref={loginHref}
              microsoftHref={microsoftLoginHref}
              microsoftEnabled={microsoftOAuthConfigured()}
            />
          </div>
        </div>

        <div className="landing-preview" aria-label="Investment workflow preview">
          <div className="preview-toolbar">
            <span>Illustrative sample · not live research</span>
            <strong>Demo only</strong>
          </div>
          <div className="preview-score">
            <span>Example score</span>
            <strong>86</strong>
            <small>Synthetic sample · no decision value</small>
          </div>
          <div className="preview-list">
            <span>
              <Radar size={15} />
              Public code artifact observed
            </span>
            <span>
              <ShieldCheck size={15} />
              Claims mapped to source record
            </span>
            <span>
              <CheckCircle2 size={15} />
              IC memo ready for review
            </span>
          </div>
        </div>
      </section>

      <section className="landing-band" aria-label="Workspace capabilities">
        {[
          ["Signal inbox", "Rank new opportunities by relevance, novelty, and source confidence."],
          ["Diligence memory", "Keep evidence, claims, tasks, and reviewer decisions attached to every company."],
          ["IC workflow", "Turn scored context into accountable partner review and portfolio monitoring."],
        ].map(([title, detail]) => (
          <article key={title}>
            <strong>{title}</strong>
            <p>{detail}</p>
          </article>
        ))}
      </section>

      <footer className="product-footer" style={{ marginTop: 32 }}>
        <span>The VC Brain · Evidence-grounded venture intelligence</span>
        <span style={{ display: "inline-flex", gap: 16 }}>
          <Link href="/legal/terms">Terms</Link>
          <Link href="/legal/privacy">Privacy &amp; GDPR</Link>
          <Link href="/legal/subprocessors">Subprocessors</Link>
        </span>
      </footer>
    </main>
  );
}
