"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

type AcceptanceState = "ready" | "accepting" | "accepted" | "error";

export default function AcceptInvitation({
  organizationId,
  token,
  email,
  invitationPath,
}: {
  organizationId: string;
  token: string;
  email: string;
  invitationPath: string;
}) {
  const router = useRouter();
  const [state, setState] = useState<AcceptanceState>("ready");
  const [message, setMessage] = useState("");

  useEffect(() => {
    // The one-time token remains in component memory for retry, but should no
    // longer sit in browser history or be copied into a later referrer.
    window.history.replaceState(window.history.state, "", "/accept-invitation");
  }, []);

  const accept = async () => {
    setState("accepting");
    setMessage("");
    try {
      const response = await fetch(
        `/api/vc/api/v1/invitations/accept?organizationId=${encodeURIComponent(organizationId)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token }),
        },
      );
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail || body.error || "Invitation acceptance failed.");
      setState("accepted");
      setMessage("You’re in. Opening the workspace…");
      window.setTimeout(() => router.replace(`/?organizationId=${encodeURIComponent(organizationId)}`), 650);
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "Invitation acceptance failed.");
    }
  };

  return <>
    <h1>Join your investment team</h1>
    <p>You’re signed in as <strong>{email}</strong>. Accepting adds this account to the workspace that invited you.</p>
    {message && <p className={state === "error" ? "invite-message invite-error" : "invite-message"} role={state === "error" ? "alert" : "status"}>{message}</p>}
    {state !== "accepted" && <button className="primary-button" type="button" onClick={accept} disabled={state === "accepting"}>
      {state === "accepting" ? "Checking invitation…" : state === "error" ? "Try again" : "Accept invitation"}
    </button>}
    {state !== "accepted" && <div className="invite-alternatives">
      <p>{state === "error" ? "Was the invitation sent to another address?" : "Not the address that was invited?"}</p>
      <form className="status-actions" action="/api/auth/logout" method="post">
        <input type="hidden" name="return_to" value={invitationPath} />
        <button className="secondary-button" type="submit">Use a different account</button>
        <Link className="text-button" href="/">Go to your workspace</Link>
      </form>
    </div>}
  </>;
}
