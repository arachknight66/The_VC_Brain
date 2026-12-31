import { cookies } from "next/headers";
import { callBackendAuth, createAppSession, setAppSessionCookie } from "../../../../auth-session";
import { authFailureUrl } from "../../../../auth-errors";
import { safeRelativeReturnPath } from "../../../../google-auth";

export async function GET(request: Request) {
  const requestUrl = new URL(request.url);
  const token = requestUrl.searchParams.get("token")?.trim() || "";
  const returnTo = safeRelativeReturnPath(requestUrl.searchParams.get("return_to"));
  if (!token) {
    return Response.redirect(authFailureUrl(requestUrl.origin, "link_invalid", returnTo));
  }
  const result = await callBackendAuth("/api/v1/auth/magic-link/verify", { token });
  if (!result.ok) {
    const code = result.status >= 500 ? "service_unavailable" : "link_invalid";
    return Response.redirect(authFailureUrl(requestUrl.origin, code, returnTo));
  }
  const user = result.data.user as { email: string; display_name: string; full_name?: string };
  const session = await createAppSession(
    { email: user.email, displayName: user.display_name, fullName: user.full_name ?? user.display_name },
    "magic_link",
  );
  const jar = await cookies();
  setAppSessionCookie(jar, request, session);
  return Response.redirect(new URL(returnTo, requestUrl.origin));
}
