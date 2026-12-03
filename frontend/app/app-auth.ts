import { headers } from "next/headers";
import { getAppSessionUser } from "./auth-session";
import { getGoogleUser, googleOAuthConfigured, type GoogleUser } from "./google-auth";

export type AppUser = GoogleUser & {
  authenticated: boolean;
};

function isLoopbackHost(value: string): boolean {
  try {
    const parsed = new URL(`http://${value.trim()}`);
    if (parsed.username || parsed.password || parsed.pathname !== "/" || parsed.search || parsed.hash) return false;
    const hostname = parsed.hostname.toLowerCase();
    return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]";
  } catch {
    return false;
  }
}

async function allowGuestAccess(): Promise<boolean> {
  const explicitFlag = process.env.VC_BRAIN_ALLOW_GUEST?.trim().toLowerCase();
  const explicitlyEnabled = explicitFlag === "true";
  if (process.env.NODE_ENV === "production") return false;
  if (explicitFlag === "false") return false;
  if (!explicitlyEnabled && googleOAuthConfigured()) return false;

  // Guest access is only for local review and browser tests. Check both the
  // request host and any forwarded host so a public proxy cannot inherit it.
  const requestHeaders = await headers();
  const host = requestHeaders.get("host");
  const forwardedHosts = requestHeaders.get("x-forwarded-host")?.split(",").map((item) => item.trim());
  return Boolean(host && isLoopbackHost(host) && (!forwardedHosts || forwardedHosts.every(isLoopbackHost)));
}
export async function getAppUser(): Promise<AppUser | null> {
  const appSessionUser = await getAppSessionUser();
  if (appSessionUser) return { ...appSessionUser, authenticated: true };
  const user = await getGoogleUser();
  if (user) return { ...user, authenticated: true };
  if (await allowGuestAccess()) {
    return {
      displayName: "Partner (Guest Access)",
      email: "partner@vcbrain.internal",
      fullName: "Investment Partner (Guest)",
      authenticated: true,
    };
  }
  return null;
}
