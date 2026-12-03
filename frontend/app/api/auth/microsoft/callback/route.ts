import { cookies } from "next/headers";
import { createAppSession, setAppSessionCookie } from "../../../../auth-session";
import { authCookieOptions, safeRelativeReturnPath } from "../../../../google-auth";
import {
  MICROSOFT_NONCE_COOKIE,
  MICROSOFT_RETURN_TO_COOKIE,
  MICROSOFT_STATE_COOKIE,
  MICROSOFT_VERIFIER_COOKIE,
  microsoftTenantId,
  verifyMicrosoftIdToken,
} from "../../../../microsoft-auth";

function clearFlowCookies(jar: Awaited<ReturnType<typeof cookies>>, request: Request) {
  const expired = authCookieOptions(request, 0);
  for (const name of [
    MICROSOFT_STATE_COOKIE,
    MICROSOFT_NONCE_COOKIE,
    MICROSOFT_VERIFIER_COOKIE,
    MICROSOFT_RETURN_TO_COOKIE,
  ]) {
    jar.set(name, "", expired);
  }
}

export async function GET(request: Request) {
  const requestUrl = new URL(request.url);
  const jar = await cookies();
  const state = jar.get(MICROSOFT_STATE_COOKIE)?.value;
  const nonce = jar.get(MICROSOFT_NONCE_COOKIE)?.value;
  const verifier = jar.get(MICROSOFT_VERIFIER_COOKIE)?.value;
  const returnTo = safeRelativeReturnPath(jar.get(MICROSOFT_RETURN_TO_COOKIE)?.value);
  const receivedState = requestUrl.searchParams.get("state");
  const code = requestUrl.searchParams.get("code");

  try {
    const oauthError = requestUrl.searchParams.get("error");
    if (oauthError) {
      throw new Error(requestUrl.searchParams.get("error_description") || `Microsoft sign-in failed: ${oauthError}`);
    }
    if (!state || !receivedState || state !== receivedState) {
      throw new Error("Invalid Microsoft login state");
    }
    if (!nonce || !verifier || !code) {
      throw new Error("Incomplete Microsoft login response");
    }

    const tokenResponse = await fetch(
      `https://login.microsoftonline.com/${microsoftTenantId()}/oauth2/v2.0/token`,
      {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          client_id: process.env.MICROSOFT_CLIENT_ID?.trim() || "",
          client_secret: process.env.MICROSOFT_CLIENT_SECRET?.trim() || "",
          code,
          code_verifier: verifier,
          grant_type: "authorization_code",
          redirect_uri: `${requestUrl.origin}/api/auth/microsoft/callback`,
          scope: "openid email profile",
        }),
      },
    );
    const tokens = (await tokenResponse.json()) as { id_token?: string; error_description?: string };
    if (!tokenResponse.ok || !tokens.id_token) {
      throw new Error(tokens.error_description || "Microsoft token exchange failed");
    }

    const user = await verifyMicrosoftIdToken(tokens.id_token, nonce);
    const session = await createAppSession(user, "microsoft");
    setAppSessionCookie(jar, request, session);
    clearFlowCookies(jar, request);
    return Response.redirect(new URL(returnTo, requestUrl.origin));
  } catch (error) {
    clearFlowCookies(jar, request);
    const fallback = new URL("/", requestUrl.origin);
    fallback.searchParams.set("auth_error", error instanceof Error ? error.message : "Microsoft sign-in failed");
    return Response.redirect(fallback);
  }
}
