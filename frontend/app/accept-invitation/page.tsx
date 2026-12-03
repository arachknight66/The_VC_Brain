import Link from "next/link";
import { getAppUser } from "../app-auth";
import AcceptInvitation from "./accept-invitation";

export const dynamic = "force-dynamic";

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
    return <main className="invite-shell"><section className="invite-card">
      <span className="section-kicker">Workspace invitation</span>
      <h1>This invitation link is incomplete</h1>
      <p>Ask the person who invited you to create a fresh link.</p>
      <Link className="secondary-button" href="/">Back to The VC Brain</Link>
    </section></main>;
  }

  if (!user) {
    const returnTo = `/accept-invitation?organizationId=${encodeURIComponent(organizationId)}&token=${encodeURIComponent(token)}`;
    return <main className="invite-shell"><section className="invite-card">
      <span className="section-kicker">Workspace invitation</span>
      <h1>Sign in to join your team</h1>
      <p>Use the Google account that received this invitation. Membership is checked against the invited email.</p>
      <Link className="primary-button" href={`/api/auth/google/start?return_to=${encodeURIComponent(returnTo)}`}>Continue with Google</Link>
    </section></main>;
  }

  return <AcceptInvitation organizationId={organizationId} token={token} email={user.email} />;
}
