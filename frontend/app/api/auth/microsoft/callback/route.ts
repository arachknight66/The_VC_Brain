import { authErrorCode, authFailureUrl } from "../../../../auth-errors";
import { cookies } from "next/headers";
import {
  callBackendAuth,
  createAppSession,
  setAppSessionCookie,
  setRegistrationBinding,
} from "../../../../auth-session";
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
      const description = requestUrl.searchParams.get("error_description");
      throw new Error(`Microsoft sign-in failed: ${oauthError}${description ? ` (${description})` : ""}`);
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

    const identity = await verifyMicrosoftIdToken(tokens.id_token, nonce);
    const result = await callBackendAuth("/api/v1/auth/oauth/resolve", {
      provider: "microsoft",
      provider_subject: identity.subject,
      email: identity.claimedEmail,
      display_name: identity.displayName,
      return_to: returnTo,
    });
    if (!result.ok) {
      throw new Error(typeof result.data.detail === "string" ? result.data.detail : "Microsoft sign-in failed");
    }
    if (result.data.status === "unconfigured") {
      throw new Error("Email delivery is not configured yet, so this Microsoft account cannot be confirmed.");
    }
    if (result.data.status !== "linked") {
      // First sign-in: the token's email is only a claim until its mailbox confirms it.
      setRegistrationBinding(jar, request, result.data.binding);
      clearFlowCookies(jar, request);
      if (typeof result.data.preview_url === "string") return Response.redirect(result.data.preview_url);
      const pending = new URL("/login", requestUrl.origin);
      pending.searchParams.set("notice", "confirm_email");
      if (returnTo !== "/") pending.searchParams.set("return_to", returnTo);
      return Response.redirect(pending);
    }
    const user = result.data.user as { email: string; display_name: string };
    const session = await createAppSession(
      { email: user.email, displayName: user.display_name, fullName: user.display_name },
      "microsoft",
    );
    setAppSessionCookie(jar, request, session);
    clearFlowCookies(jar, request);
    return Response.redirect(new URL(returnTo, requestUrl.origin));
  } catch (error) {
    clearFlowCookies(jar, request);
    console.error("Microsoft sign-in failed", error);
    return Response.redirect(authFailureUrl(requestUrl.origin, authErrorCode(error), returnTo));
  }
}
