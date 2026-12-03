export const dynamic = "force-dynamic";

export async function GET() {
  const backendConfigured = Boolean(process.env.VC_BRAIN_BACKEND_URL?.trim());
  const jwtConfigured =
    Boolean(process.env.VC_BRAIN_INTERNAL_JWT_SECRET?.trim()) &&
    new TextEncoder().encode(process.env.VC_BRAIN_INTERNAL_JWT_SECRET!.trim()).byteLength >= 32;
  const authConfigured =
    Boolean(process.env.AUTH_SECRET?.trim()) &&
    new TextEncoder().encode(process.env.AUTH_SECRET!.trim()).byteLength >= 32;

  return Response.json(
    {
      status: "ok",
      service: "vc-brain-web",
      checks: {
        backend_url: backendConfigured,
        internal_jwt: jwtConfigured,
        auth_secret: authConfigured,
      },
    },
    { headers: { "cache-control": "no-store" } },
  );
}
