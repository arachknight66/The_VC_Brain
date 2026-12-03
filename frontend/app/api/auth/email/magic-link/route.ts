import { callBackendAuth } from "../../../../auth-session";
import { safeRelativeReturnPath } from "../../../../google-auth";

export async function POST(request: Request) {
  const incoming = new URL(request.url);
  const origin = request.headers.get("origin");
  if (!origin || origin !== incoming.origin) {
    return Response.json({ error: "Cross-origin authentication requests are not allowed" }, { status: 403 });
  }
  const body = (await request.json().catch(() => ({}))) as { email?: string; return_to?: string };
  const result = await callBackendAuth(
    "/api/v1/auth/magic-link/request",
    {
      email: body.email ?? "",
      return_to: safeRelativeReturnPath(body.return_to),
    },
    typeof body.email === "string" ? body.email : undefined,
  );
  if (!result.ok) {
    return Response.json(
      { error: typeof result.data.detail === "string" ? result.data.detail : "Could not send magic sign-in link" },
      { status: result.status, headers: { "cache-control": "no-store" } },
    );
  }
  return Response.json(result.data, { status: 202, headers: { "cache-control": "no-store" } });
}
