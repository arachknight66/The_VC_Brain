import { cookies } from "next/headers";
import { jwtVerify, SignJWT } from "jose";
import { authCookieOptions, GOOGLE_SESSION_TTL_SECONDS, type GoogleUser } from "./google-auth";

export const APP_SESSION_COOKIE = "vc_brain_session";

function sessionSecret(): Uint8Array | null {
  const value = process.env.AUTH_SECRET?.trim();
  if (value && value.length >= 32) return new TextEncoder().encode(value);
  if (process.env.NODE_ENV === "development") {
    return new TextEncoder().encode("vc-brain-local-development-secret");
  }
  return null;
}

export async function createAppSession(user: GoogleUser, provider: string): Promise<string> {
  const secret = sessionSecret();
  if (!secret) throw new Error("AUTH_SECRET must be set to at least 32 characters");
  return new SignJWT({
    email: user.email.trim().toLowerCase(),
    name: user.displayName,
    fullName: user.fullName ?? user.displayName,
    provider,
  })
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setIssuer("vc-brain")
    .setAudience("vc-brain-web")
    .setSubject(`user:${user.email.trim().toLowerCase()}`)
    .setIssuedAt()
    .setExpirationTime(`${GOOGLE_SESSION_TTL_SECONDS}s`)
    .sign(secret);
}

export async function getAppSessionUser(): Promise<GoogleUser | null> {
  const secret = sessionSecret();
  if (!secret) return null;
  const token = (await cookies()).get(APP_SESSION_COOKIE)?.value;
  if (!token) return null;
  try {
    const { payload } = await jwtVerify(token, secret, {
      issuer: "vc-brain",
      audience: "vc-brain-web",
      algorithms: ["HS256"],
    });
    if (typeof payload.email !== "string" || !payload.email) return null;
    const displayName = typeof payload.name === "string" && payload.name ? payload.name : payload.email;
    return {
      email: payload.email.toLowerCase(),
      displayName,
      fullName: typeof payload.fullName === "string" ? payload.fullName : displayName,
    };
  } catch {
    return null;
  }
}

export function setAppSessionCookie(
  jar: Awaited<ReturnType<typeof cookies>>,
  request: Request,
  sessionToken: string,
) {
  jar.set(APP_SESSION_COOKIE, sessionToken, authCookieOptions(request, GOOGLE_SESSION_TTL_SECONDS));
}

// Proves that the browser opening an emailed confirmation link is the one that asked for it.
export const REGISTRATION_BINDING_COOKIE = "vc_brain_registration";
const REGISTRATION_BINDING_TTL_SECONDS = 15 * 60;

export function setRegistrationBinding(
  jar: Awaited<ReturnType<typeof cookies>>,
  request: Request,
  binding: unknown,
) {
  if (typeof binding !== "string" || !binding) return;
  jar.set(REGISTRATION_BINDING_COOKIE, binding, authCookieOptions(request, REGISTRATION_BINDING_TTL_SECONDS));
}

export function clearRegistrationBinding(jar: Awaited<ReturnType<typeof cookies>>, request: Request) {
  jar.set(REGISTRATION_BINDING_COOKIE, "", authCookieOptions(request, 0));
}

export async function callBackendAuth(
  endpoint: string,
  body: Record<string, unknown>,
  subjectEmail = "auth-bff@vcbrain.internal",
): Promise<{ ok: boolean; status: number; data: Record<string, unknown> }> {
  const configuredBase = process.env.VC_BRAIN_BACKEND_URL?.trim();
  const base = (configuredBase || (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "")).replace(/\/$/, "");
  const secret = process.env.VC_BRAIN_INTERNAL_JWT_SECRET?.trim();
  if (!base || !secret || new TextEncoder().encode(secret).byteLength < 32) {
    return { ok: false, status: 503, data: { detail: "Authentication service binding is unavailable" } };
  }
  const normalizedEmail = subjectEmail.trim().toLowerCase() || "auth-bff@vcbrain.internal";
  const assertion = await new SignJWT({
    email: normalizedEmail,
    org_id: "auth-context",
    role: "member",
  })
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setIssuer("vc-brain-web")
    .setAudience("vc-brain-api")
    .setSubject(`user:${normalizedEmail}`)
    .setIssuedAt()
    .setExpirationTime("60s")
    .setJti(crypto.randomUUID())
    .sign(new TextEncoder().encode(secret));

  try {
    const upstream = await fetch(`${base}${endpoint}`, {
      method: "POST",
      headers: {
        authorization: `Bearer ${assertion}`,
        "content-type": "application/json",
        accept: "application/json",
      },
      body: JSON.stringify(body),
      cache: "no-store",
      redirect: "manual",
    });
    const data = (await upstream.json().catch(() => ({}))) as Record<string, unknown>;
    return { ok: upstream.ok, status: upstream.status, data };
  } catch {
    return { ok: false, status: 502, data: { detail: "Authentication service unavailable" } };
  }
}
