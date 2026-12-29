import "server-only";
import { cookies } from "next/headers";
import type { AdminSessionUser, SessionUser } from "./types";

function backendBaseUrl(): string {
  return (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
}

async function forwardedCookieHeader(): Promise<string> {
  const store = await cookies();
  return store
    .getAll()
    .map((c) => `${c.name}=${c.value}`)
    .join("; ");
}

/** Resolve the authenticated customer session from the authoritative FastAPI backend. */
export async function currentUser(): Promise<SessionUser | null> {
  const cookieHeader = await forwardedCookieHeader();
  if (!cookieHeader) return null;
  try {
    const res = await fetch(`${backendBaseUrl()}/api/auth/me`, {
      method: "GET",
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = (await res.json()) as { authenticated?: boolean; user?: SessionUser | null };
    return data.authenticated && data.user ? data.user : null;
  } catch {
    return null;
  }
}

/** Resolve the authenticated MFA-verified Super Admin session from the FastAPI backend. */
export async function currentAdmin(): Promise<AdminSessionUser | null> {
  const cookieHeader = await forwardedCookieHeader();
  if (!cookieHeader) return null;
  try {
    const res = await fetch(`${backendBaseUrl()}/api/admin/auth/me`, {
      method: "GET",
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = (await res.json()) as { authenticated?: boolean; admin?: AdminSessionUser | null };
    return data.authenticated && data.admin ? data.admin : null;
  } catch {
    return null;
  }
}
