import type { NextRequest } from "next/server";

const COOKIE = "worksphere_refresh";

export async function POST(request: NextRequest) {
  const path = request.nextUrl.pathname;
  if (!/^\/api\/v1\/auth\/(login|refresh|logout)$/.test(path)) {
    return new Response(null, { status: 404 });
  }
  const origin = request.headers.get("origin");
  const host = request.headers.get("host");
  if (
    !host ||
    !origin ||
    (origin !== "https://" + host && origin !== "http://" + host) ||
    request.headers.get("x-csrf-protection") !== "1"
  ) {
    return new Response(null, { status: 403 });
  }
  const base = process.env.NEXT_PUBLIC_WORKSPHERE_API_BASE;
  if (!base) return new Response(null, { status: 503 });
  const api = new URL(base);
  if (api.protocol !== "https:" || api.origin === origin) {
    return new Response(null, { status: 404 });
  }

  // Forward only the refresh cookie, never unrelated cookies from the UI host.
  const headers = new Headers({ Origin: origin, "X-CSRF-Protection": "1" });
  const login = path.endsWith("/login");
  const token = request.cookies.get(COOKIE)?.value;
  if (login) headers.set("Content-Type", "application/json");
  else if (token) headers.set("Cookie", COOKIE + "=" + encodeURIComponent(token));

  const upstream = await fetch(new URL(path, api), {
    method: "POST",
    headers,
    body: login ? await request.text() : undefined,
    cache: "no-store",
    redirect: "error",
    signal: request.signal,
  });
  const outgoing = new Headers({ "Cache-Control": "private, no-store" });
  for (const name of ["content-type", "retry-after", "x-request-id"]) {
    const value = upstream.headers.get(name);
    if (value) outgoing.set(name, value);
  }
  for (const cookie of upstream.headers.getSetCookie()) {
    if (cookie.startsWith(COOKIE + "=")) {
      outgoing.append("Set-Cookie", cookie.replace(/SameSite=None/i, "SameSite=Lax"));
    }
  }
  return new Response(upstream.body, { status: upstream.status, headers: outgoing });
}
