import { cookies } from "next/headers";
import { callBackendAuth, createAppSession, setAppSessionCookie } from "../../../../auth-session";

export async function POST(request: Request) {
  const incoming = new URL(request.url);
  const origin = request.headers.get("origin");
  if (!origin || origin !== incoming.origin) {
    return Response.json({ error: "Cross-origin authentication requests are not allowed" }, { status: 403 });
  }
  const body = (await request.json().catch(() => ({}))) as { email?: string; password?: string };
  const result = await callBackendAuth(
    "/api/v1/auth/login",
    { email: body.email ?? "", password: body.password ?? "" },
    typeof body.email === "string" ? body.email : undefined,
  );
  if (!result.ok) {
    return Response.json(
      { error: typeof result.data.detail === "string" ? result.data.detail : "Invalid email or password" },
      { status: result.status, headers: { "cache-control": "no-store" } },
    );
  }
  const user = result.data.user as { email: string; display_name: string; full_name?: string };
  const session = await createAppSession(
    { email: user.email, displayName: user.display_name, fullName: user.full_name ?? user.display_name },
    "email",
  );
  const jar = await cookies();
  setAppSessionCookie(jar, request, session);
  return Response.json({ ok: true, user }, { status: 200, headers: { "cache-control": "no-store" } });
}
