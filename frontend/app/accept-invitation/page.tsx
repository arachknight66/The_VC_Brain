import type { Metadata } from "next";
import type { ReactNode } from "react";
import Link from "next/link";
import { getAppUser } from "../app-auth";
import { microsoftOAuthConfigured } from "../microsoft-auth";
import { SignInPanel } from "../../features/auth/sign-in-panel";
import { SiteFooter, SiteHeader } from "../../features/system/site-chrome";
import AcceptInvitation from "./accept-invitation";

export const dynamic = "force-dynamic";
// The invitation token is in this page's address: never pass it on as a referrer.
export const metadata: Metadata = { title: "Workspace invitation", referrer: "no-referrer", robots: { index: false } };

function InvitationFrame({ children }: { children: ReactNode }) {
  return <div className="site-page">
    <SiteHeader />
    <main className="invite-shell"><section className="invite-card">{children}</section></main>
    <SiteFooter />
  </div>;
}

export default async function AcceptInvitationPage({
  searchParams,
}: {
  searchParams: Promise<{ organizationId?: string; token?: string }>;
}) {
  const params = await searchParams;
  const organizationId = params.organizationId || "";
  const token = params.token || "";
  const valid = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(organizationId) &&
    /^[A-Za-z0-9_-]{30,200}$/.test(token);
  const user = await getAppUser();

  if (!valid) {
    return <InvitationFrame>
      <h1>This invitation link is incomplete</h1>
      <p>Part of the address is missing. Copy the whole link from the message you received, or ask the person who invited you for a new one.</p>
      <Link className="primary-button" href="/">{user ? "Go to your workspace" : "Go to The VC Brain"}</Link>
    </InvitationFrame>;
  }

  const invitationPath = `/accept-invitation?organizationId=${encodeURIComponent(organizationId)}&token=${encodeURIComponent(token)}`;

  if (!user) {
    return <InvitationFrame>
      <h1>Sign in to join your team</h1>
      <p>Use the email address that received this invitation. The link only works for that address.</p>
      <SignInPanel returnTo={invitationPath} microsoftEnabled={microsoftOAuthConfigured()} />
    </InvitationFrame>;
  }

  return <InvitationFrame>
    <AcceptInvitation organizationId={organizationId} token={token} email={user.email} invitationPath={invitationPath} />
  </InvitationFrame>;
}
