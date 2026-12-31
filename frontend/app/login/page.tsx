import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { getAppUser } from "../app-auth";
import { authErrorMessage } from "../auth-errors";
import { safeRelativeReturnPath } from "../google-auth";
import { microsoftOAuthConfigured } from "../microsoft-auth";
import { SignInPanel, type AuthMode } from "../../features/auth/sign-in-panel";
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
  searchParams?: Promise<{ mode?: string; auth_error?: string; notice?: string; return_to?: string }>;
}) {
  const params = (await searchParams) ?? {};
  const returnTo = safeRelativeReturnPath(params.return_to);

  if (await getAppUser()) redirect(returnTo);

  const isSignup = params.mode === "signup";

  return (
    <div className="site-page">
      <SiteHeader />
      <main className={styles.main}>
        <h1>{isSignup ? "Create your fund workspace" : "Sign in to your workspace"}</h1>
        <p className={styles.lede}>
          {isSignup
            ? "This is a free demo with monthly limits."
            : "Use the same method you signed up with, or the address your team invited."}
        </p>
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
