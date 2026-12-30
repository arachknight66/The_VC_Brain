import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { getAppUser } from "../app-auth";
import { authErrorMessage } from "../auth-errors";
import { safeRelativeReturnPath } from "../google-auth";
import { microsoftOAuthConfigured } from "../microsoft-auth";
import { SignInPanel, type AuthMode } from "../../features/auth/sign-in-panel";
import { PRICING_TIERS } from "../../features/landing/landing-data";
import { SiteFooter, SiteHeader } from "../../features/system/site-chrome";
import styles from "./login-page.module.css";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Sign in" };

function resolveMode(raw?: string): AuthMode {
  return raw === "signup" || raw === "signin" ? raw : "magic";
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams?: Promise<{ mode?: string; plan?: string; auth_error?: string; notice?: string; return_to?: string }>;
}) {
  const params = (await searchParams) ?? {};
  const plan = PRICING_TIERS.find((tier) => tier.id === params.plan && tier.id !== "free");
  const requested = safeRelativeReturnPath(params.return_to);
  // Someone who picked a paid plan should land on it, not lose the choice at sign-in.
  const returnTo = plan && requested === "/" ? "/?view=settings&section=plan" : requested;

  if (await getAppUser()) redirect(returnTo);

  const isSignup = params.mode === "signup";

  return (
    <div className="site-page">
      <SiteHeader />
      <main className={styles.main}>
        <h1>{isSignup ? "Create your fund workspace" : "Sign in to your workspace"}</h1>
        <p className={styles.lede}>
          {isSignup
            ? "Start on the free plan. You don’t need a card."
            : "Use the same method you signed up with, or the address your team invited."}
        </p>
        {plan && (
          <p className={styles.plan}>
            You picked the {plan.name} plan. Paid plans aren’t open yet, so you’ll start on Free and can request {plan.name} from Settings.
          </p>
        )}
        <SignInPanel
          returnTo={returnTo}
          microsoftEnabled={microsoftOAuthConfigured()}
          initialMode={resolveMode(params.mode)}
          authError={authErrorMessage(params.auth_error)}
          initialStatus={
            params.notice === "confirm_email"
              ? "Check your Microsoft account’s inbox and open the confirmation link in this browser (valid for 15 minutes). You only do this once."
              : undefined
          }
        />
        <p className={styles.terms}>
          By continuing you agree to the <Link href="/legal/terms">terms</Link> and <Link href="/legal/privacy">privacy policy</Link>.
        </p>
      </main>
      <SiteFooter />
    </div>
  );
}
