import { cookies } from "next/headers";
import {
  authCookieOptions,
  GOOGLE_FLOW_TTL_SECONDS,
  randomBase64Url,
  safeRelativeReturnPath,
  sha256Base64Url,
} from "../../../../google-auth";
import {
  MICROSOFT_NONCE_COOKIE,
  MICROSOFT_RETURN_TO_COOKIE,
  MICROSOFT_STATE_COOKIE,
  MICROSOFT_VERIFIER_COOKIE,
  microsoftOAuthConfigured,
  microsoftTenantId,
} from "../../../../microsoft-auth";

export async function GET(request: Request) {
  const url = new URL(request.url);
  const returnTo = safeRelativeReturnPath(url.searchParams.get("return_to"));
  if (!microsoftOAuthConfigured()) {
    const target = new URL("/", url.origin);
    target.searchParams.set("auth_error", "Microsoft sign-in is not configured for this workspace");
    return Response.redirect(target);
  }

  const state = randomBase64Url(24);
  const nonce = randomBase64Url(24);
  const verifier = randomBase64Url(48);
  const challenge = await sha256Base64Url(verifier);
  const jar = await cookies();
  const options = authCookieOptions(request, GOOGLE_FLOW_TTL_SECONDS);
  jar.set(MICROSOFT_STATE_COOKIE, state, options);
  jar.set(MICROSOFT_NONCE_COOKIE, nonce, options);
  jar.set(MICROSOFT_VERIFIER_COOKIE, verifier, options);
  jar.set(MICROSOFT_RETURN_TO_COOKIE, returnTo, options);

  const authUrl = new URL(`https://login.microsoftonline.com/${microsoftTenantId()}/oauth2/v2.0/authorize`);
  authUrl.searchParams.set("client_id", process.env.MICROSOFT_CLIENT_ID?.trim() || "");
  authUrl.searchParams.set("response_type", "code");
  authUrl.searchParams.set("redirect_uri", `${url.origin}/api/auth/microsoft/callback`);
  authUrl.searchParams.set("response_mode", "query");
  authUrl.searchParams.set("scope", "openid email profile");
  authUrl.searchParams.set("state", state);
  authUrl.searchParams.set("nonce", nonce);
  authUrl.searchParams.set("code_challenge", challenge);
  authUrl.searchParams.set("code_challenge_method", "S256");
  authUrl.searchParams.set("prompt", "select_account");
  return Response.redirect(authUrl);
}
