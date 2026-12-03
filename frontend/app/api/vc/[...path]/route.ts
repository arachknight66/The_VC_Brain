import { getAppUser } from "../../../app-auth";
import { SignJWT } from "jose";
import { cookies } from "next/headers";

type RouteContext = { params: Promise<{ path: string[] }> };

async function proxy(request: Request, context: RouteContext) {
  const user = await getAppUser();
  if (!user) return Response.json({ error: "Authentication required" }, { status: 401 });

  const { path } = await context.params;
  const incoming = new URL(request.url);
  const versioned = path[0] === "api" && path[1] === "v1";
  if (!versioned) {
    return Response.json(
      { error: "Only versioned /api/v1 organization endpoints are supported." },
      { status: 410 },
    );
  }
  const acceptingInvitation = path.join("/") === "api/v1/invitations/accept";
  if (!["GET", "HEAD", "OPTIONS"].includes(request.method)) {
    const origin = request.headers.get("origin");
    if (!origin || origin !== incoming.origin) {
      return Response.json({ error: "Cross-origin API mutations are not allowed" }, { status: 403 });
    }
  }

  let organizationId: string | undefined;
  if (versioned) {
    const cookieStore = await cookies();
    const requestedOrganizationId = request.headers.get("x-vc-brain-organization-id") ||
      incoming.searchParams.get("organizationId") || cookieStore.get("vc_brain_org")?.value;
    if (acceptingInvitation) {
      if (!requestedOrganizationId || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(requestedOrganizationId)) {
        return Response.json({ error: "A valid organizationId is required to accept this invitation" }, { status: 400 });
      }
      // This narrowly scoped route is authorized by the one-time invite token
      // and signed-in email. Every other versioned request still needs an
      // active membership returned by the organization resolver.
      organizationId = requestedOrganizationId;
    } else {
      if (!requestedOrganizationId) {
        return Response.json({ error: "organization_required" }, { status: 409, headers: { "cache-control": "no-store" } });
      }
      organizationId = requestedOrganizationId;
    }
  }

  const configuredBase = process.env.VC_BRAIN_BACKEND_URL?.trim();
  const base = (
    configuredBase ||
    (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "")
  ).replace(/\/$/, "");
  if (!base) {
    return Response.json(
      { error: "Analysis service binding is unavailable" },
      { status: 503 },
    );
  }
  const target = new URL(`${base}/${path.map(encodeURIComponent).join("/")}`);
  target.search = incoming.search;

  const declaredLength = Number(request.headers.get("content-length") ?? "0");
  if (versioned && path.join("/") === "api/v1/intake/upload" && declaredLength > 10 * 1024 * 1024 + 256 * 1024) {
    return Response.json({ detail: "Pitch files must be 10 MB or smaller" }, { status: 413 });
  }

  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  const accept = request.headers.get("accept");
  if (contentType) headers.set("content-type", contentType);
  if (accept) headers.set("accept", accept);
  const idempotencyKey = request.headers.get("idempotency-key");
  if (idempotencyKey) headers.set("idempotency-key", idempotencyKey);
  if (organizationId) {
    const secret = process.env.VC_BRAIN_INTERNAL_JWT_SECRET?.trim();
    if (!secret || new TextEncoder().encode(secret).byteLength < 32) {
      return Response.json({ error: "Identity assertion signing is not configured" }, { status: 503 });
    }
    const assertion = await new SignJWT({
      email: user.email.trim().toLowerCase(),
      org_id: organizationId,
      // FastAPI resolves the current membership role from PostgreSQL.
      role: "member",
    })
      .setProtectedHeader({ alg: "HS256", typ: "JWT" })
      .setIssuer("vc-brain-web")
      .setAudience("vc-brain-api")
      .setSubject(`user:${user.email.trim().toLowerCase()}`)
      .setIssuedAt()
      .setExpirationTime("90s")
      .setJti(crypto.randomUUID())
      .sign(new TextEncoder().encode(secret));
    headers.set("authorization", `Bearer ${assertion}`);
  }

  try {
    const response = await fetch(target, {
      method: request.method,
      headers,
      body: ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer(),
      redirect: "manual",
      signal: AbortSignal.timeout(45_000),
    });
    const responseHeaders = new Headers();
    const responseType = response.headers.get("content-type");
    if (responseType) responseHeaders.set("content-type", responseType);
    for (const name of ["idempotency-replayed", "retry-after", "x-request-id", "content-disposition"]) {
      const value = response.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    responseHeaders.set("cache-control", "no-store");
    responseHeaders.set("referrer-policy", "no-referrer");
    if (acceptingInvitation && response.ok) {
      const secure = incoming.protocol === "https:" ? "; Secure" : "";
      responseHeaders.append(
        "set-cookie",
        `vc_brain_org=${encodeURIComponent(organizationId!)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000${secure}`,
      );
    }
    return new Response(response.body, { status: response.status, headers: responseHeaders });
  } catch {
    return Response.json(
      {
        error: "service_waking_up",
        detail: "The analysis service is waking up or temporarily unavailable. Please retry in a few seconds.",
      },
      { status: 503, headers: { "cache-control": "no-store", "retry-after": "5" } },
    );
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
