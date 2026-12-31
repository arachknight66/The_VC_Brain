/**
 * Sign-in failures travel through the URL as a code, never as text. Anything
 * that is not on this list renders the generic message, so a crafted link
 * cannot put its own words on the sign-in page.
 */
const AUTH_ERRORS = {
  cancelled: "Sign-in was cancelled. Nothing was changed.",
  session_mismatch: "That sign-in attempt expired or was started in another tab. Please try again.",
  not_allowed: "This account isn’t allowed to sign in here. Try the address your team invited.",
  no_email: "Your provider didn’t share an email address, so we can’t match your account. Try another method.",
  google_unavailable: "Google sign-in isn’t set up on this site yet. Use your work email instead.",
  microsoft_unavailable: "Microsoft sign-in isn’t set up on this site yet. Use Google or your work email instead.",
  link_invalid: "That sign-in link has expired or was already used. Request a new one below.",
  confirmation_invalid: "That confirmation link has expired or was already used. Create the account again to get a new one.",
  email_unavailable: "We can’t send email yet, so this account can’t be confirmed. Use Google to sign in for now.",
  email_limit: "Too many sign-in emails were requested. Open the newest one, or try again later.",
  service_unavailable: "Sign-in is temporarily unavailable. Please try again in a minute.",
  failed: "We couldn’t sign you in. Please try again, or use another method.",
} as const;

export type AuthErrorCode = keyof typeof AUTH_ERRORS;

export function authErrorMessage(code: string | undefined): string | undefined {
  if (!code) return undefined;
  return Object.hasOwn(AUTH_ERRORS, code) ? AUTH_ERRORS[code as AuthErrorCode] : AUTH_ERRORS.failed;
}

/** Map an error raised during a sign-in callback to a code that is safe to show. */
export function authErrorCode(error: unknown): AuthErrorCode {
  const message = error instanceof Error ? error.message.toLowerCase() : "";
  if (/cancel|access_denied|denied/.test(message)) return "cancelled";
  if (/login state|login nonce|incomplete .* login response/.test(message)) return "session_mismatch";
  if (/not approved|not allowed|not permitted|allowlist|not authorized/.test(message)) return "not_allowed";
  if (/did not provide/.test(message)) return "no_email";
  if (/several emails|sign-in emails/.test(message)) return "email_limit";
  if (/email delivery is not configured/.test(message)) return "email_unavailable";
  if (/service unavailable|could not be delivered|fetch failed/.test(message)) return "service_unavailable";
  return "failed";
}

/** Where a failed sign-in lands. It keeps the page the person was heading for. */
export function authFailureUrl(origin: string, code: AuthErrorCode, returnTo = "/"): URL {
  const url = new URL("/login", origin);
  url.searchParams.set("auth_error", code);
  if (returnTo !== "/") url.searchParams.set("return_to", returnTo);
  return url;
}
