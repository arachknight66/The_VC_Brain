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

/**
 * Whether the browser says this post came from one of our own pages. The site sends no referrer, and
 * browsers then send `Origin: null` with a form post, even to the same site, so `Origin` alone turns
 * every real sign-out away. `Sec-Fetch-Site` is set by the browser and cannot be changed by a page.
 */
function isFromThisSite(request: Request): boolean {
  const site = request.headers.get("sec-fetch-site");
  if (site) return site === "same-origin";
  return request.headers.get("origin") === new URL(request.url).origin;
}

/** Sign out from a button in the product. `return_to` lets an invitee switch accounts. */
export async function POST(request: Request) {
  if (!isFromThisSite(request)) {
    return Response.json({ error: "Cross-origin sign-out requests are not allowed" }, { status: 403 });
  }
  const form = await request.formData().catch(() => null);
  const returnTo = form?.get("return_to");
  return endSession(request, safeRelativeReturnPath(typeof returnTo === "string" ? returnTo : null));
}

export async function GET(request: Request) {
  return endSession(request, "/");
}
