import { createRemoteJWKSet, jwtVerify } from "jose";

export const MICROSOFT_STATE_COOKIE = "vc_brain_ms_state";
export const MICROSOFT_VERIFIER_COOKIE = "vc_brain_ms_verifier";
export const MICROSOFT_NONCE_COOKIE = "vc_brain_ms_nonce";
export const MICROSOFT_RETURN_TO_COOKIE = "vc_brain_ms_return_to";

const MICROSOFT_JWKS = createRemoteJWKSet(
  new URL("https://login.microsoftonline.com/common/discovery/v2.0/keys"),
);

const TENANT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type MicrosoftIdentity = {
  /** `tenant:object`, which Microsoft never reassigns. Use this to find the account. */
  subject: string;
  /** Set by the user's tenant and not proof of ownership. Use it only to send mail. */
  claimedEmail: string;
  displayName: string;
};

export function microsoftTenantId() {
  return process.env.MICROSOFT_TENANT_ID?.trim() || "common";
}

export function microsoftOAuthConfigured() {
  return Boolean(
    process.env.MICROSOFT_CLIENT_ID?.trim() &&
      process.env.MICROSOFT_CLIENT_SECRET?.trim() &&
      (process.env.AUTH_SECRET?.trim()?.length || 0) >= 32,
  );
}

export async function verifyMicrosoftIdToken(idToken: string, nonce: string): Promise<MicrosoftIdentity> {
  const clientId = process.env.MICROSOFT_CLIENT_ID?.trim();
  if (!clientId) throw new Error("MICROSOFT_CLIENT_ID is not configured");
  const { payload } = await jwtVerify(idToken, MICROSOFT_JWKS, {
    audience: clientId,
    algorithms: ["RS256"],
  });
  const tenantId = typeof payload.tid === "string" ? payload.tid.toLowerCase() : "";
  const objectId = typeof payload.oid === "string" ? payload.oid.toLowerCase() : "";
  if (!TENANT_ID.test(tenantId) || payload.iss !== `https://login.microsoftonline.com/${tenantId}/v2.0`) {
    throw new Error("Invalid Microsoft token issuer");
  }
  const configuredTenant = microsoftTenantId().toLowerCase();
  if (TENANT_ID.test(configuredTenant) && configuredTenant !== tenantId) {
    throw new Error("This Microsoft organization is not allowed to sign in here");
  }
  if (!objectId) throw new Error("Microsoft did not identify this account");
  if (payload.nonce !== nonce) throw new Error("Invalid Microsoft login nonce");
  const rawEmail =
    (typeof payload.email === "string" && payload.email) ||
    (typeof payload.preferred_username === "string" && payload.preferred_username) ||
    "";
  if (!rawEmail || !rawEmail.includes("@")) {
    throw new Error("Microsoft did not provide an email address for this account");
  }
  const email = rawEmail.trim().toLowerCase();
  const displayName = typeof payload.name === "string" && payload.name.trim() ? payload.name.trim() : email;
  return { subject: `${tenantId}:${objectId}`, claimedEmail: email, displayName };
}
