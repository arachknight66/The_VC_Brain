import { ArrowLeft, Check, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { redirect } from "next/navigation";
import { getAppUser } from "../app-auth";
import { microsoftOAuthConfigured } from "../microsoft-auth";
import { BrandMark } from "../../features/workspace/brand-mark";
import { SignInPanel, type AuthMode } from "../../features/auth/sign-in-panel";
import styles from "./login-page.module.css";

export const dynamic = "force-dynamic";

const loginHref = "/api/auth/google/start?return_to=%2F";
const microsoftLoginHref = "/api/auth/microsoft/start?return_to=%2F";

function resolveMode(raw?: string): AuthMode {
  if (raw === "signup" || raw === "signin" || raw === "magic") return raw;
  return "magic";
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams?: Promise<{ mode?: string; plan?: string; auth_error?: string; notice?: string }>;
}) {
  const user = await getAppUser();
  if (user) {
    redirect("/");
  }

  const params = (await searchParams) ?? {};
  const initialMode = resolveMode(params.mode);
  const selectedPlan = params.plan?.trim() || null;
  const authError = params.auth_error;
  const isSignup = initialMode === "signup";

  return (
    <div className={styles.page}>
      <div className={styles.leftColumn}>
        <div className={styles.topRow}>
          <Link href="/" className={styles.backLink}>
            <ArrowLeft size={15} strokeWidth={1.75} />
            <span>Back to product</span>
          </Link>
          <Link href="/" className={styles.brand}>
            <span className={styles.brandBadge}>
              <BrandMark size={26} />
            </span>
            <span>The VC Brain</span>
          </Link>
        </div>

        <main className={styles.formWrap}>
          <div className={styles.headingBlock}>
            <h1>{isSignup ? "Create your fund workspace" : "Sign in to your workspace"}</h1>
            <p>
              {isSignup
                ? "Begin on the Free tier with no card on file. Name your fund, record your thesis, and invite partners in three quick steps."
                : "Sign in with Google, Microsoft, or work email to open your private diligence ledger."}
            </p>
            {selectedPlan && (
              <div className={styles.planBanner}>
                Preview tier selected: <strong>{selectedPlan}</strong> · Paid billing stays paused during preview.
              </div>
            )}
          </div>

          <SignInPanel
            googleHref={loginHref}
            microsoftHref={microsoftLoginHref}
            microsoftEnabled={microsoftOAuthConfigured()}
            initialMode={initialMode}
            authError={authError}
            initialStatus={
              params.notice === "confirm_email"
                ? "Check your Microsoft account's inbox and open the confirmation link in this browser (valid for 15 minutes). You only do this once."
                : undefined
            }
          />
        </main>

        <footer className={styles.legalFooter}>
          <Link href="/legal/terms">Terms</Link>
          <Link href="/legal/privacy">Privacy &amp; GDPR</Link>
          <Link href="/legal/subprocessors">Subprocessors</Link>
        </footer>
      </div>

      <aside className={styles.rightColumn} aria-label="Platform security overview">
        <div className={styles.rightInner}>
          <div className={styles.securityPill}>
            <ShieldCheck size={15} strokeWidth={1.75} />
            <span>Private, isolated workspace for every fund</span>
          </div>

          <h2>Every claim pinned to its source. Every committee vote preserved.</h2>
          <p className={styles.rightSubhead}>
            Built for solo angels, multi-partner venture funds, and corporate investment teams that demand verifiable diligence instead of generic chat summaries.
          </p>

          <ul className={styles.checklist}>
            <li>
              <Check size={16} strokeWidth={2} />
              <span>Strict fund-level privacy — your deal flow is never visible to other firms</span>
            </li>
            <li>
              <Check size={16} strokeWidth={2} />
              <span>Zero sample or invented companies injected into live funds</span>
            </li>
            <li>
              <Check size={16} strokeWidth={2} />
              <span>Explicit AI opt-in consent and hard daily/monthly spend caps</span>
            </li>
            <li>
              <Check size={16} strokeWidth={2} />
              <span>Email-matched teammate invitations with Admin, Member, and Viewer roles</span>
            </li>
          </ul>

          <div className={styles.specCard}>
            <div className={styles.specHead}>
              <strong>Helios Grid Systems · Run 02</strong>
              <span>Illustrative specimen</span>
            </div>
            <div className={styles.specRow}>
              <span className={styles.pageTag}>p. 07</span>
              <span className={styles.supportedBadge}>Supported · 88%</span>
              <p>42 regional grid operators contracted across Germany and Austria on 18-month terms.</p>
            </div>
            <div className={styles.specRow}>
              <span className={styles.pageTag}>p. 11</span>
              <span className={styles.reviewBadge}>Needs review · 54%</span>
              <p>14-month field hardware payback flagged for CFO bill-of-materials verification.</p>
            </div>
          </div>
        </div>
      </aside>
    </div>
  );
}
