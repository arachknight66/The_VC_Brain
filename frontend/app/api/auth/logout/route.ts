import { cookies } from "next/headers";
import { APP_SESSION_COOKIE } from "../../../auth-session";
import { authCookieOptions, GOOGLE_SESSION_COOKIE, safeRelativeReturnPath } from "../../../google-auth";

async function endSession(request: Request, destination: string) {
  const jar = await cookies();
  const expired = authCookieOptions(request, 0);
  jar.set(APP_SESSION_COOKIE, "", expired);
  jar.set(GOOGLE_SESSION_COOKIE, "", expired);
  jar.set("vc_brain_org", "", expired);
  return new Response(null, {
    status: 303,
    headers: { location: destination, "cache-control": "no-store" },
  });
}

/** Sign out from a button in the product. `return_to` lets an invitee switch accounts. */
export async function POST(request: Request) {
  const origin = request.headers.get("origin");
  if (origin !== new URL(request.url).origin) {
    return Response.json({ error: "Cross-origin sign-out requests are not allowed" }, { status: 403 });
  }
  const form = await request.formData().catch(() => null);
  const returnTo = form?.get("return_to");
  return endSession(request, safeRelativeReturnPath(typeof returnTo === "string" ? returnTo : null));
}

export async function GET(request: Request) {
  return endSession(request, "/");
}
