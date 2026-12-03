import { createRemoteJWKSet, jwtVerify } from "jose";
import type { GoogleUser } from "./google-auth";

export const MICROSOFT_STATE_COOKIE = "vc_brain_ms_state";
export const MICROSOFT_VERIFIER_COOKIE = "vc_brain_ms_verifier";
export const MICROSOFT_NONCE_COOKIE = "vc_brain_ms_nonce";
export const MICROSOFT_RETURN_TO_COOKIE = "vc_brain_ms_return_to";

const MICROSOFT_JWKS = createRemoteJWKSet(
  new URL("https://login.microsoftonline.com/common/discovery/v2.0/keys"),
);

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

export async function verifyMicrosoftIdToken(idToken: string, nonce: string): Promise<GoogleUser> {
  const clientId = process.env.MICROSOFT_CLIENT_ID?.trim();
  if (!clientId) throw new Error("MICROSOFT_CLIENT_ID is not configured");
  const { payload } = await jwtVerify(idToken, MICROSOFT_JWKS, {
    audience: clientId,
    algorithms: ["RS256"],
  });
  const issuer = typeof payload.iss === "string" ? payload.iss : "";
  if (!issuer.startsWith("https://login.microsoftonline.com/") || !issuer.endsWith("/v2.0")) {
    throw new Error("Invalid Microsoft token issuer");
  }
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
  return { email, displayName, fullName: displayName };
}
