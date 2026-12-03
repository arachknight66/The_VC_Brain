"use client";

import { useState } from "react";
import { Check, Copy, ShieldCheck, UserPlus } from "lucide-react";
import {
  closeOtherHeaderPopovers,
  dateLabel,
  responseData,
  type OrganizationInvitation,
  type OrganizationMember,
} from "../workspace/types";

export function ProductInvite({ organizationId }: { organizationId: string }) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"member" | "viewer">("member");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const create = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      const data = await responseData(await fetch(`/api/vc/api/v1/invitations?organizationId=${encodeURIComponent(organizationId)}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, role }),
      }));
      setUrl(data.invite_url);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not create this invitation.");
    } finally { setBusy(false); }
  };
  return <details className="product-invite" onToggle={closeOtherHeaderPopovers}><summary><UserPlus size={15} /> Invite</summary><section><strong>Bring in a teammate</strong><small>Use their exact Google sign-in email.</small>{url ? <><label>One-time invite link<input readOnly value={url} onFocus={(event) => event.currentTarget.select()} /></label><button type="button" className="secondary-button" onClick={async () => { try { await navigator.clipboard.writeText(url); setMessage("Link copied. It expires in seven days."); } catch { setMessage("Select the link and copy it manually."); } }}>{message.startsWith("Link copied") ? <Check size={14} /> : <Copy size={14} />}{message.startsWith("Link copied") ? "Copied" : "Copy link"}</button></> : <form onSubmit={create}><label>Email<input required type="email" maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} /></label><label>Access<select value={role} onChange={(event) => setRole(event.target.value as "member" | "viewer")}><option value="member">Member · collaborate</option><option value="viewer">Viewer · read only</option></select></label>{message && <small role="alert" className="invite-popover-error">{message}</small>}<button className="primary-button" disabled={busy}>{busy ? "Creating…" : "Create link"}</button></form>}{message && url && !message.startsWith("Link copied") && <small role="alert" className="invite-popover-error">{message}</small>}</section></details>;
}

export function ProductTeamAccess({ organizationId }: { organizationId: string }) {
  const [members, setMembers] = useState<OrganizationMember[]>([]);
  const [invitations, setInvitations] = useState<OrganizationInvitation[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState("");
  const [confirmUserId, setConfirmUserId] = useState("");
  const [message, setMessage] = useState("");
  const query = `?organizationId=${encodeURIComponent(organizationId)}`;
  const reload = async (keepMessage = false) => {
    if (!keepMessage) setMessage("");
    try {
      const [memberData, inviteData] = await Promise.all([
        responseData(await fetch(`/api/vc/api/v1/members${query}`, { cache: "no-store" })),
        responseData(await fetch(`/api/vc/api/v1/invitations${query}`, { cache: "no-store" })),
      ]);
      setMembers(memberData.members ?? []);
      setInvitations(inviteData.invitations ?? []);
      setLoaded(true);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Team access could not be loaded. Retry to continue.");
    }
  };
  const changeRole = async (member: OrganizationMember, role: string) => {
    setBusy(member.user_id); setMessage("");
    try {
      await responseData(await fetch(`/api/vc/api/v1/members/${encodeURIComponent(member.user_id)}${query}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ role }),
      }));
      setMessage(`${member.display_name} is now a ${role}.`);
      await reload(true);
    } catch (error) { setMessage(error instanceof Error ? error.message : "The role was not changed. Retry when ready."); }
    finally { setBusy(""); }
  };
  const revokeMember = async (userId: string) => {
    const member = members.find((item) => item.user_id === userId);
    setBusy(userId); setMessage("");
    try {
      await responseData(await fetch(`/api/vc/api/v1/members/${encodeURIComponent(userId)}${query}`, { method: "DELETE" }));
      setConfirmUserId("");
      setMessage(`${member?.display_name || "Member"} access was revoked. Assigned tasks are now unassigned; research history is retained.`);
      await reload(true);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Access could not be revoked. Retry when ready."); }
    finally { setBusy(""); }
  };
  const revokeInvitation = async (invitationId: string) => {
    setBusy(invitationId); setMessage("");
    try {
      await responseData(await fetch(`/api/vc/api/v1/invitations/${encodeURIComponent(invitationId)}${query}`, { method: "DELETE" }));
      setMessage("Invitation revoked. Its link can no longer be used.");
      await reload(true);
    } catch (error) { setMessage(error instanceof Error ? error.message : "The invitation could not be revoked. Retry when ready."); }
    finally { setBusy(""); }
  };
  return <details className="product-team-access" onToggle={(event) => { closeOtherHeaderPopovers(event); if (event.currentTarget.open && !loaded) void reload(); }}>
    <summary><ShieldCheck size={15} /> Team access</summary>
    <section aria-label="Team access administration">
      <header><div><strong>People & permissions</strong><small>Roles apply to this investment workspace only.</small></div><button type="button" className="text-button" onClick={() => void reload()}>Refresh</button></header>
      {members.length > 0 && <div className="team-access-list"><h3>Active members · {members.length}</h3>{members.map((member) => <article key={member.user_id}>
        <span><strong>{member.display_name}</strong><small>{member.email}</small></span>
        <label><span className="sr-only">Role for {member.email}</span><select aria-label={`Role for ${member.email}`} value={member.role} disabled={busy === member.user_id} onChange={(event) => void changeRole(member, event.target.value)}><option value="admin">Admin</option><option value="member">Member</option><option value="viewer">Viewer</option></select></label>
        {confirmUserId === member.user_id ? <span className="team-access-confirm"><small>Revoke access?</small><button type="button" className="text-button" disabled={busy === member.user_id} onClick={() => void revokeMember(member.user_id)}>{busy === member.user_id ? "Revoking…" : "Confirm"}</button><button type="button" className="text-button" onClick={() => setConfirmUserId("")}>Keep</button></span> : <button type="button" className="text-button team-revoke-button" onClick={() => setConfirmUserId(member.user_id)}>Remove access</button>}
      </article>)}</div>}
      <div className="team-access-list"><h3>Invitations</h3>{invitations.length ? invitations.map((invite) => <article key={invite.invitation_id}><span><strong>{invite.email}</strong><small>{invite.status} · {invite.role} · expires {dateLabel(invite.expires_at)}</small></span>{invite.status === "pending" && <button type="button" className="text-button" disabled={busy === invite.invitation_id} onClick={() => void revokeInvitation(invite.invitation_id)}>{busy === invite.invitation_id ? "Revoking…" : "Revoke link"}</button>}</article>) : <p>No invitations yet. Create one from Invite.</p>}</div>
      {message && <p role="status" aria-live="polite" className="team-access-message">{message}</p>}
      {!members.length && !invitations.length && !message && loaded && <p>No member records were returned.</p>}
      {!loaded && message && <button type="button" className="secondary-button" onClick={() => void reload()}>Retry loading team access</button>}
    </section>
  </details>;
}

