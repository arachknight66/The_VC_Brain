"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

type AcceptanceState = "ready" | "accepting" | "accepted" | "error";

export default function AcceptInvitation({
  organizationId,
  token,
  email,
}: {
  organizationId: string;
  token: string;
  email: string;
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
      setMessage("You’re in. Opening your private workspace…");
      window.setTimeout(() => router.replace("/"), 650);
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "Invitation acceptance failed.");
    }
  };

  return <main className="invite-shell"><section className="invite-card" aria-labelledby="invite-title">
    <span className="section-kicker">Workspace invitation</span>
    <h1 id="invite-title">Join your investment team</h1>
    <p>This invitation is addressed to <strong>{email}</strong>. Accepting adds this account to the invited organization.</p>
    {message && <p className={state === "error" ? "invite-message invite-error" : "invite-message"} role={state === "error" ? "alert" : "status"}>{message}</p>}
    {state !== "accepted" && <button className="primary-button" type="button" onClick={accept} disabled={state === "accepting"}>
      {state === "accepting" ? "Checking invitation…" : state === "error" ? "Try again" : "Accept invitation"}
    </button>}
    {state === "error" && <p className="invite-help">If you signed in with the wrong Google account, sign out and reopen the original invitation link.</p>}
  </section></main>;
}
