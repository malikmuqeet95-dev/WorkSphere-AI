import assert from "node:assert/strict";
import test from "node:test";
import {
  ApiError,
  SessionClient,
  createTransport,
  errorMessage,
} from "../src/lib/ws-session.ts";
const profile = {
  id: "test-user",
  email: "test@example.invalid",
  full_name: "Test User",
  is_active: true,
  created_at: "2026-01-01",
  updated_at: "2026-01-01",
};
const grant = (token = "test-access") => ({
  access_token: token,
  token_type: "bearer",
  expires_in: 900,
});
const fail = (status) => new ApiError(status, "TEST", "test");
test("storage errors include the support request ID without server details", () => {
  const message = errorMessage(
    new ApiError(503, "STORAGE_UNAVAILABLE", "private", "abc-123"),
  );
  assert.match(message, /Document storage.*abc-123/);
  assert.doesNotMatch(message, /private/);
});
const base = "http://localhost:8000/api/v1";
function harness(handler = () => undefined) {
  const calls = [];
  let refreshes = 0;
  const client = new SessionClient(async (path, options = {}) => {
    calls.push({ path, options });
    const value = handler(path, options);
    if (value !== undefined) return await value;
    if (path === "/auth/login") return grant();
    if (path === "/auth/refresh") return grant("refresh-" + ++refreshes);
    if (path === "/auth/me" || path === "/auth/register") return profile;
    return undefined;
  });
  return {
    client,
    calls,
    count: (path) => calls.filter((c) => c.path === path).length,
  };
}
const login = (client) =>
  client.login({ email: profile.email, password: "test-only-password" });
test("cross-site login, page reload and logout share the UI cookie path", async () => {
  const ui = "https://app.example";
  const api = "https://api.example.net/api/v1";
  const calls = [];
  const transport = createTransport(
    api,
    async (url, init) => {
      calls.push(String(url));
      if (url.pathname.endsWith("/me")) {
        assert.equal(init.credentials, "omit");
        return Response.json(profile);
      }
      assert.equal(init.credentials, "include");
      assert.equal(init.headers.get("X-CSRF-Protection"), "1");
      return url.pathname.endsWith("/logout")
        ? new Response(null, { status: 204 })
        : Response.json(grant());
    },
    ui,
  );
  await login(new SessionClient(transport));
  const reloaded = new SessionClient(transport);
  await reloaded.restore();
  assert.equal(reloaded.getSnapshot().user.id, profile.id);
  await reloaded.logout();
  assert.deepEqual(calls, [
    ui + "/api/v1/auth/login",
    api + "/auth/me",
    ui + "/api/v1/auth/refresh",
    api + "/auth/me",
    ui + "/api/v1/auth/logout",
  ]);
});
test("cookie requests use credentials, JSON and CSRF header", async () => {
  const t = createTransport(base, async (url, init) => {
    assert.equal(String(url), base + "/auth/login");
    assert.equal(init.credentials, "include");
    assert.equal(init.headers.get("X-CSRF-Protection"), "1");
    assert.equal(init.headers.get("Content-Type"), "application/json");
    assert.equal(init.redirect, "error");
    assert.equal(init.cache, "no-store");
    assert.equal(init.headers.has("Origin"), false);
    return Response.json(grant());
  });
  assert.deepEqual(
    await t("/auth/login", {
      method: "POST",
      body: {},
      cookie: true,
      csrf: true,
    }),
    grant(),
  );
});
test("bearer requests omit cookies", async () => {
  const t = createTransport(base, async (_, init) => {
    assert.equal(init.credentials, "omit");
    assert.equal(init.headers.get("Authorization"), "Bearer test-access");
    assert.equal(init.headers.has("X-CSRF-Protection"), false);
    return Response.json(profile);
  });
  assert.deepEqual(await t("/auth/me", { token: "test-access" }), profile);
});
test("204 response is supported", async () =>
  assert.equal(
    await createTransport(
      base,
      async () => new Response(null, { status: 204 }),
    )("/auth/logout"),
    undefined,
  ));
test("rejects invalid API bases and escaping paths", async () => {
  for (const b of [
    "ftp://localhost/api/v1",
    "http://a:b@localhost/api/v1",
    "http://localhost/other",
  ])
    assert.throws(() => createTransport(b));
  const t = createTransport(base, async () => {
    throw new Error("not called");
  });
  for (const p of [
    "//external.test",
    "/../../outside",
    "https://external.test",
    "/\\outside",
  ])
    await assert.rejects(t(p), /API/);
});
test("server error text is not rendered", async () => {
  const t = createTransport(base, async () =>
    Response.json({ detail: "private server trace" }, { status: 403 }),
  );
  await assert.rejects(
    t("/workspaces"),
    (e) =>
      e.status === 403 &&
      !e.message.includes("private") &&
      errorMessage(e) === "This action is not permitted.",
  );
});
test("network and malformed response are handled safely", async () => {
  await assert.rejects(
    createTransport(base, async () => {
      throw new Error("secret");
    })("/health"),
    (e) => e.code === "NETWORK_ERROR" && !e.message.includes("secret"),
  );
  await assert.rejects(
    createTransport(base, async () => new Response("bad"))("/health"),
    (e) => e.code === "INVALID_RESPONSE",
  );
});
test("restoration distinguishes guest from unavailable", async () => {
  for (const [code, state] of [
    [401, "guest"],
    [503, "unavailable"],
  ]) {
    const { client } = harness((p) => {
      if (p === "/auth/refresh") throw fail(code);
    });
    await assert.rejects(client.restore());
    assert.equal(client.getSnapshot().status, state);
  }
});
test("restoration is single-flight and returns authenticated profile", async () => {
  const { client, count } = harness();
  await Promise.all([client.restore(), client.restore()]);
  assert.equal(count("/auth/refresh"), 1);
  assert.deepEqual(client.getSnapshot(), {
    status: "authenticated",
    user: profile,
  });
});
test("registration does not create an authenticated session", async () => {
  const { client, calls } = harness();
  assert.deepEqual(
    await client.register({
      email: profile.email,
      full_name: profile.full_name,
      password: "test-only-password",
    }),
    profile,
  );
  assert.equal(calls[0].options.csrf, true);
  assert.equal(calls[0].options.cookie, true);
  assert.notEqual(client.getSnapshot().status, "authenticated");
});
test("login grants and validates profile, publishes change", async () => {
  const { client, calls } = harness();
  let changed = 0;
  client.setChangeNotifier(() => changed++);
  await login(client);
  assert.equal(calls[0].options.cookie, true);
  assert.equal(calls[1].options.token, "test-access");
  assert.equal(client.getSnapshot().user.id, profile.id);
  assert.equal(changed, 1);
});
test("concurrent expired requests refresh once and retry with new bearer", async () => {
  const { client, count } = harness((p, o) => {
    if (p === "/workspaces") {
      if (o.token === "test-access") throw fail(401);
      return { items: [] };
    }
  });
  await login(client);
  assert.deepEqual(
    await Promise.all([client.request("/workspaces"), client.request("/workspaces")]),
    [{ items: [] }, { items: [] }],
  );
  assert.equal(count("/auth/refresh"), 1);
  assert.equal(count("/workspaces"), 4);
});
test("403 and 503 do not trigger refresh or replay", async () => {
  for (const code of [403, 503]) {
    const { client, count } = harness((p) => {
      if (p === "/workspaces") throw fail(code);
    });
    await login(client);
    await assert.rejects(client.request("/workspaces"));
    assert.equal(count("/auth/refresh"), 0);
    assert.equal(count("/workspaces"), 1);
  }
});
test("retry stops after second 401 and clears state", async () => {
  const { client, count } = harness((p) => {
    if (p === "/workspaces") throw fail(401);
  });
  await login(client);
  await assert.rejects(client.request("/workspaces"));
  assert.equal(count("/workspaces"), 2);
  assert.equal(count("/auth/refresh"), 1);
  assert.equal(client.getSnapshot().status, "guest");
});
test("failed refresh clears authenticated state", async () => {
  const { client } = harness((p) => {
    if (["/workspaces", "/auth/refresh"].includes(p)) throw fail(401);
  });
  await login(client);
  await assert.rejects(client.request("/workspaces"));
  assert.equal(client.getSnapshot().status, "guest");
});
test("logout clears state and notifies, guest request cannot reach transport", async () => {
  const { client, count } = harness();
  let changes = 0;
  client.setChangeNotifier(() => changes++);
  await login(client);
  await client.logout();
  assert.equal(client.getSnapshot().status, "guest");
  assert.equal(changes, 2);
  await assert.rejects(client.request("/workspaces"));
  assert.equal(count("/workspaces"), 0);
});
test("unconfirmed logout retains current authenticated state", async () => {
  const { client } = harness((p) => {
    if (p === "/auth/logout") throw fail(503);
  });
  await login(client);
  await assert.rejects(client.logout());
  assert.equal(client.getSnapshot().status, "authenticated");
});
test("invalidation rejects stale protected data", async () => {
  let resolve;
  const result = new Promise((r) => {
    resolve = r;
  });
  const { client } = harness((p) => (p === "/workspaces" ? result : undefined));
  await login(client);
  const request = client.request("/workspaces");
  client.invalidate();
  resolve({ items: [] });
  await assert.rejects(request);
  assert.equal(client.getSnapshot().status, "guest");
});
test("invalid token grant is not accepted", async () => {
  const { client } = harness((p) =>
    p === "/auth/login" ? { access_token: "", token_type: "bearer" } : undefined,
  );
  await assert.rejects(login(client));
  assert.equal(client.getSnapshot().status, "unavailable");
});
