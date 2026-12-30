import { cookies } from "next/headers";
import { callBackendAuth, setRegistrationBinding } from "../../../../auth-session";
import { safeRelativeReturnPath } from "../../../../google-auth";

export async function POST(request: Request) {
  const incoming = new URL(request.url);
  const origin = request.headers.get("origin");
  if (!origin || origin !== incoming.origin) {
    return Response.json({ error: "Cross-origin authentication requests are not allowed" }, { status: 403 });
  }
  const body = (await request.json().catch(() => ({}))) as {
    email?: string;
    password?: string;
    display_name?: string;
    return_to?: string;
  };
  const result = await callBackendAuth(
    "/api/v1/auth/register",
    {
      email: body.email ?? "",
      password: body.password ?? "",
      display_name: body.display_name ?? "",
      return_to: safeRelativeReturnPath(body.return_to),
    },
    typeof body.email === "string" ? body.email : undefined,
  );
  if (!result.ok) {
    return Response.json(
      { error: typeof result.data.detail === "string" ? result.data.detail : "Registration failed" },
      { status: result.status, headers: { "cache-control": "no-store" } },
    );
  }
  // The account does not exist yet: the emailed link has to be opened first.
  const { binding, ...publicData } = result.data;
  const jar = await cookies();
  setRegistrationBinding(jar, request, binding);
  return Response.json(publicData, { status: 202, headers: { "cache-control": "no-store" } });
}
