import { cookies } from "next/headers";
import { APP_SESSION_COOKIE } from "../../../auth-session";
import { authCookieOptions, GOOGLE_SESSION_COOKIE } from "../../../google-auth";

export async function GET(request: Request) {
  const url = new URL(request.url);
  const jar = await cookies();
  const expired = authCookieOptions(request, 0);
  jar.set(APP_SESSION_COOKIE, "", expired);
  jar.set(GOOGLE_SESSION_COOKIE, "", expired);
  jar.set("vc_brain_org", "", expired);
  return Response.redirect(new URL("/", url.origin));
}
