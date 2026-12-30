import { cookies } from "next/headers";
import {
  callBackendAuth,
  clearRegistrationBinding,
  createAppSession,
  REGISTRATION_BINDING_COOKIE,
  setAppSessionCookie,
} from "../../../../auth-session";
import { safeRelativeReturnPath } from "../../../../google-auth";

export async function GET(request: Request) {
  const requestUrl = new URL(request.url);
  const token = requestUrl.searchParams.get("token")?.trim() || "";
  const returnTo = safeRelativeReturnPath(requestUrl.searchParams.get("return_to"));
  if (!token) {
    const fallback = new URL("/", requestUrl.origin);
    fallback.searchParams.set("auth_error", "Missing confirmation token");
    return Response.redirect(fallback);
  }
  const jar = await cookies();
  const result = await callBackendAuth("/api/v1/auth/register/confirm", {
    token,
    binding: jar.get(REGISTRATION_BINDING_COOKIE)?.value || null,
  });
  if (!result.ok) {
    const fallback = new URL("/", requestUrl.origin);
    fallback.searchParams.set(
      "auth_error",
      typeof result.data.detail === "string" ? result.data.detail : "This confirmation link is invalid or has expired",
    );
    return Response.redirect(fallback);
  }
  const user = result.data.user as { email: string; display_name: string; full_name?: string };
  const session = await createAppSession(
    { email: user.email, displayName: user.display_name, fullName: user.full_name ?? user.display_name },
    "email",
  );
  clearRegistrationBinding(jar, request);
  setAppSessionCookie(jar, request, session);
  return Response.redirect(new URL(returnTo, requestUrl.origin));
}
