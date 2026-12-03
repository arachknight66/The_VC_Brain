import { SignJWT } from "jose";
import { cookies } from "next/headers";
import { getAppUser } from "../../app-auth";

const CONTEXT_ORGANIZATION_ID = "organization-context";

export async function GET(request: Request) {
  const user = await getAppUser();
  if (!user) return Response.json({ error: "Authentication required" }, { status: 401 });

  const incoming = new URL(request.url);
  const cookieStore = await cookies();
  const selected = incoming.searchParams.get("organizationId") || cookieStore.get("vc_brain_org")?.value;
  const configuredBase = process.env.VC_BRAIN_BACKEND_URL?.trim();
  const base = (configuredBase || (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "")).replace(/\/$/, "");
  const secret = process.env.VC_BRAIN_INTERNAL_JWT_SECRET?.trim();
  if (!base || !secret || new TextEncoder().encode(secret).byteLength < 32) {
    return Response.json({ error: "Organization service binding is unavailable" }, { status: 503, headers: { "cache-control": "no-store" } });
  }

  const email = user.email.trim().toLowerCase();
  const assertion = await new SignJWT({ email, org_id: CONTEXT_ORGANIZATION_ID, role: "member" })
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setIssuer("vc-brain-web")
    .setAudience("vc-brain-api")
    .setSubject(`user:${email}`)
    .setIssuedAt()
    .setExpirationTime("90s")
    .setJti(crypto.randomUUID())
    .sign(new TextEncoder().encode(secret));

  const target = new URL("/api/v1/organizations", base);
  if (selected) target.searchParams.set("organizationId", selected);
  try {
    const upstream = await fetch(target, {
      headers: { authorization: `Bearer ${assertion}`, accept: "application/json" },
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(25_000),
    });
    if ([502, 503, 504].includes(upstream.status)) {
      return Response.json(
        {
          error: "service_waking_up",
          detail: "The workspace engine is waking up from sleep (~30–60 s). Retrying shortly…",
        },
        { status: 503, headers: { "cache-control": "no-store", "retry-after": "5" } },
      );
    }
    const payload = await upstream.json().catch(() => ({}));
    const body = payload?.detail && typeof payload.detail === "object"
      ? payload.detail
      : payload;
    const response = Response.json(body, { status: upstream.status, headers: { "cache-control": "no-store", "referrer-policy": "no-referrer" } });
    if (body?.error === "membership_not_found" || body?.error === "no_membership") {
      response.headers.append("set-cookie", "vc_brain_org=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0");
    } else if (upstream.ok && body?.organization?.id) {
      const secure = incoming.protocol === "https:" ? "; Secure" : "";
      response.headers.append("set-cookie", `vc_brain_org=${encodeURIComponent(body.organization.id)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000${secure}`);
    }
    return response;
  } catch {
    return Response.json(
      {
        error: "service_waking_up",
        detail: "The workspace engine is waking up or temporarily unreachable. Retrying shortly…",
      },
      { status: 503, headers: { "cache-control": "no-store", "retry-after": "5" } },
    );
  }
}

export async function POST(request: Request) {
  const user = await getAppUser();
  if (!user) return Response.json({ error: "Authentication required" }, { status: 401 });

  const incoming = new URL(request.url);
  const origin = request.headers.get("origin");
  if (!origin || origin !== incoming.origin) {
    return Response.json({ error: "Cross-origin organization mutations are not allowed" }, { status: 403 });
  }

  const configuredBase = process.env.VC_BRAIN_BACKEND_URL?.trim();
  const base = (configuredBase || (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "")).replace(/\/$/, "");
  const secret = process.env.VC_BRAIN_INTERNAL_JWT_SECRET?.trim();
  if (!base || !secret || new TextEncoder().encode(secret).byteLength < 32) {
    return Response.json({ error: "Organization service binding is unavailable" }, { status: 503, headers: { "cache-control": "no-store" } });
  }

  const payloadIn = (await request.json().catch(() => ({}))) as Record<string, unknown>;
  const email = user.email.trim().toLowerCase();
  const assertion = await new SignJWT({ email, org_id: CONTEXT_ORGANIZATION_ID, role: "member" })
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setIssuer("vc-brain-web")
    .setAudience("vc-brain-api")
    .setSubject(`user:${email}`)
    .setIssuedAt()
    .setExpirationTime("90s")
    .setJti(crypto.randomUUID())
    .sign(new TextEncoder().encode(secret));

  const target = new URL("/api/v1/organizations", base);
  try {
    const upstream = await fetch(target, {
      method: "POST",
      headers: {
        authorization: `Bearer ${assertion}`,
        "content-type": "application/json",
        accept: "application/json",
      },
      body: JSON.stringify({
        name: payloadIn.name ?? "",
        fund_type: payloadIn.fund_type ?? "fund",
        thesis_summary: payloadIn.thesis_summary ?? "",
        display_name: user.displayName,
      }),
      cache: "no-store",
      redirect: "manual",
    });
    const payload = await upstream.json().catch(() => ({}));
    const body = payload?.detail && typeof payload.detail === "object" ? payload.detail : payload;
    const response = Response.json(body, {
      status: upstream.status,
      headers: { "cache-control": "no-store", "referrer-policy": "no-referrer" },
    });
    if (upstream.ok && body?.organization?.id) {
      const secure = incoming.protocol === "https:" ? "; Secure" : "";
      response.headers.append(
        "set-cookie",
        `vc_brain_org=${encodeURIComponent(body.organization.id)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000${secure}`,
      );
    }
    return response;
  } catch {
    return Response.json({ error: "Organization service unavailable" }, { status: 502, headers: { "cache-control": "no-store" } });
  }
}
