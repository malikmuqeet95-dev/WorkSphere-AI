import assert from "node:assert/strict";
import test from "node:test";
import { POST } from "../src/app/api/v1/auth/[action]/route.ts";

function request(action, origin = "https://ui.example") {
  return {
    nextUrl: new URL("/api/v1/auth/" + action, "https://ui.example"),
    headers: new Headers({
      host: "ui.example",
      origin,
      "x-csrf-protection": "1",
      cookie: "unrelated=private",
    }),
    cookies: { get: (key) => key === "worksphere_refresh" && { value: "old" } },
    text: async () => '{"email":"synthetic@example.invalid"}',
  };
}

test("session proxy restricts destinations and rejects foreign origins", async () => {
  assert.equal((await POST(request("me"))).status, 404);
  assert.equal((await POST(request("refresh", "https://other.example"))).status, 403);
  const missing = request("logout");
  missing.headers.delete("x-csrf-protection");
  assert.equal((await POST(missing)).status, 403);
});

test("proxy forwards only the refresh cookie and preserves rotation and expiry", async (t) => {
  const key = "NEXT_PUBLIC_WORKSPHERE_API_BASE";
  const original = process.env[key];
  process.env[key] = "https://api.example.net/api/v1";
  t.after(() => {
    if (original === undefined) delete process.env[key];
    else process.env[key] = original;
  });
  t.mock.method(globalThis, "fetch", async (url, init) => {
    const login = url.pathname.endsWith("/login");
    const logout = url.pathname.endsWith("/logout");
    assert.equal(url.origin, "https://api.example.net");
    assert.equal(init.headers.get("Cookie"), login ? null : "worksphere_refresh=old");
    assert.equal(init.headers.get("Origin"), "https://ui.example");
    assert.equal(init.headers.get("X-CSRF-Protection"), "1");
    assert.equal(init.redirect, "error");
    assert.equal(init.cache, "no-store");
    const headers = new Headers();
    headers.append("Set-Cookie", "other=unrelated");
    headers.append(
      "Set-Cookie",
      "worksphere_refresh=" +
        (logout ? "; Max-Age=0" : "new") +
        "; Secure; HttpOnly; SameSite=None; Path=/api/v1/auth",
    );
    return new Response(null, { status: logout ? 204 : 200, headers });
  });
  for (const action of ["login", "refresh", "logout"]) {
    const result = await POST(request(action));
    assert.equal(result.status, action === "logout" ? 204 : 200);
    assert.equal(result.headers.get("cache-control"), "private, no-store");
    assert.deepEqual(result.headers.getSetCookie(), [
      "worksphere_refresh=" +
        (action === "logout" ? "; Max-Age=0" : "new") +
        "; Secure; HttpOnly; SameSite=Lax; Path=/api/v1/auth",
    ]);
  }
});
