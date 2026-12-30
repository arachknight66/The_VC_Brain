"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";
import {
  dateLabel,
  labelizeJob,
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
  return <section className="settings-section product-invite" aria-label="Invite a teammate"><header><div><h2>Invite a teammate</h2><p>You get a one-time link that only works for this email address. Send it to them yourself.</p></div></header>{url ? <div className="invite-link-result"><label>One-time invite link<input readOnly value={url} onFocus={(event) => event.currentTarget.select()} /></label><div className="status-actions"><button type="button" className="secondary-button" onClick={async () => { try { await navigator.clipboard.writeText(url); setMessage("Link copied. It expires in seven days."); } catch { setMessage("Select the link and copy it manually."); } }}>{message.startsWith("Link copied") ? <Check size={14} /> : <Copy size={14} />}{message.startsWith("Link copied") ? "Copied" : "Copy link"}</button><button type="button" className="text-button" onClick={() => { setUrl(""); setEmail(""); setMessage(""); }}>Invite someone else</button></div></div> : <form className="inline-form" onSubmit={create}><label>Email<input required type="email" maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} /></label><label>Access<select value={role} onChange={(event) => setRole(event.target.value as "member" | "viewer")}><option value="member">Member, can edit</option><option value="viewer">Viewer, read only</option></select></label><button className="primary-button" disabled={busy}>{busy ? "Creating…" : "Create link"}</button>{message && <small role="alert" className="invite-popover-error">{message}</small>}</form>}{message && url && !message.startsWith("Link copied") && <small role="alert" className="invite-popover-error">{message}</small>}</section>;
}

export function ProductTeamAccess({ organizationId }: { organizationId: string }) {
  const [members, setMembers] = useState<OrganizationMember[]>([]);
  const [invitations, setInvitations] = useState<OrganizationInvitation[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState("");
  const [confirmUserId, setConfirmUserId] = useState("");
  const [message, setMessage] = useState("");
  const query = `?organizationId=${encodeURIComponent(organizationId)}`;
  const reload = useCallback(async (keepMessage = false) => {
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
  }, [query]);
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
  useEffect(() => {
    const timer = window.setTimeout(() => void reload(), 0);
    return () => window.clearTimeout(timer);
  }, [reload]);

  return <section className="settings-section product-team-access" aria-label="Team access administration">
      <header><div><h2>People and permissions</h2><p>Roles apply to this workspace only.</p></div><button type="button" className="text-button" onClick={() => void reload()}>Refresh</button></header>
      {members.length > 0 && <div className="team-access-list"><h3>Members ({members.length})</h3>{members.map((member) => <article key={member.user_id}>
        <span><strong>{member.display_name}</strong><small>{member.email}</small></span>
        <label><span className="sr-only">Role for {member.email}</span><select aria-label={`Role for ${member.email}`} value={member.role} disabled={busy === member.user_id} onChange={(event) => void changeRole(member, event.target.value)}><option value="admin">Admin</option><option value="member">Member</option><option value="viewer">Viewer</option></select></label>
        {confirmUserId === member.user_id ? <span className="team-access-confirm"><small>Revoke access?</small><button type="button" className="text-button" disabled={busy === member.user_id} onClick={() => void revokeMember(member.user_id)}>{busy === member.user_id ? "Revoking…" : "Confirm"}</button><button type="button" className="text-button" onClick={() => setConfirmUserId("")}>Keep</button></span> : <button type="button" className="text-button team-revoke-button" onClick={() => setConfirmUserId(member.user_id)}>Remove access</button>}
      </article>)}</div>}
      <div className="team-access-list"><h3>Invitations</h3>{invitations.length ? invitations.map((invite) => <article key={invite.invitation_id}><span><strong>{invite.email}</strong><small>{labelizeJob(invite.status)} {invite.role} invitation, expires {dateLabel(invite.expires_at)}</small></span>{invite.status === "pending" && <button type="button" className="text-button" disabled={busy === invite.invitation_id} onClick={() => void revokeInvitation(invite.invitation_id)}>{busy === invite.invitation_id ? "Revoking…" : "Revoke link"}</button>}</article>) : <p>No invitations yet.</p>}</div>
      {message && <p role="status" aria-live="polite" className="team-access-message">{message}</p>}
      {!members.length && !invitations.length && !message && loaded && <p>No member records were returned.</p>}
      {!loaded && message && <button type="button" className="secondary-button" onClick={() => void reload()}>Retry loading team access</button>}
      {!loaded && !message && <p role="status">Loading the team…</p>}
  </section>;
}


/** What people who are not administrators see: who is here, and who can change it. */
export function TeamRoster({ members }: { members: OrganizationMember[] }) {
  return <section className="settings-section product-team-access" aria-label="Team members">
    <header><div><h2>People</h2><p>Administrators invite people and change roles.</p></div></header>
    {members.length > 0 ? <div className="team-access-list">{members.map((member) => <article key={member.user_id}>
      <span><strong>{member.display_name}</strong><small>{member.email}</small></span>
      <span>{labelizeJob(member.role)}</span>
    </article>)}</div> : <p>The team list isn’t available right now.</p>}
  </section>;
}
