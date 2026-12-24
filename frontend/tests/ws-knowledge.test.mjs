import test from "node:test";
import assert from "node:assert/strict";
import { SessionClient, ApiError } from "../src/lib/ws-session.ts";
import {
  createWorkspaceQueryClient,
  invalidateDocuments,
  invalidateWorkspaceLists,
  queryKeys,
} from "../src/lib/ws-query-core.ts";
import {
  availableIntents,
  documentIntent,
  documentStatus,
  fileSize,
  getDocument,
  listDocuments,
} from "../src/features/documents/ws-documents.ts";
import {
  getMessages,
  listConversations,
  parseConversations,
  parseMessages,
  validCitations,
} from "../src/features/chat/ws-chat.ts";

const page = (items) => ({ items, total: items.length, offset: 0, limit: 20 });
const ws = "fixture-workspace";
const uid = "fixture-user";
const other = "other-user";
const conversation = {
  id: "conv",
  workspace_id: ws,
  user_id: uid,
  title: "Fixture conversation",
  updated_at: "2026-01-01",
};
const message = {
  id: "msg",
  workspace_id: ws,
  conversation_id: "conv",
  role: "ASSISTANT",
  status: "COMPLETED",
  created_at: "2026-01-01",
  content: "Fixture text",
  citations: [
    { source_label: "Example source", is_valid: true },
    { source_label: "Invalid source", is_valid: false },
  ],
};
const recorder = (result) => {
  const calls = [];
  return {
    calls,
    client: {
      request: async (path, options) => {
        calls.push({ path, options });
        return result;
      },
    },
  };
};

test("query keys isolate accounts, workspaces and pagination", () => {
  assert.notDeepEqual(
    queryKeys.workspaceList(uid, 0, 20),
    queryKeys.workspaceList(other, 0, 20),
  );
  assert.notDeepEqual(
    queryKeys.workspaceList(uid, 0, 20),
    queryKeys.workspaceList(uid, 20, 20),
  );
  assert.notDeepEqual(
    queryKeys.document(uid, ws, "a"),
    queryKeys.document(uid, "other", "a"),
  );
  assert.notDeepEqual(
    queryKeys.messages(uid, ws, "a", 0, 20),
    queryKeys.messages(uid, ws, "b", 0, 20),
  );
});
test("authenticated cache is not shared across client instances", () => {
  const a = createWorkspaceQueryClient(),
    b = createWorkspaceQueryClient();
  try {
    a.setQueryData(queryKeys.workspaceList(uid, 0, 20), page(["a"]));
    assert.equal(
      b.getQueryData(queryKeys.workspaceList(uid, 0, 20)),
      undefined,
    );
    a.clear();
    assert.equal(a.getQueryCache().getAll().length, 0);
  } finally {
    a.clear();
    b.clear();
  }
});
test("deduplicates concurrent reads using the same key", async () => {
  const cache = createWorkspaceQueryClient();
  let count = 0;
  try {
    const options = {
      queryKey: queryKeys.workspaceList(uid, 0, 20),
      queryFn: async () => {
        count++;
        await new Promise((r) => setTimeout(r, 10));
        return page([]);
      },
    };
    await Promise.all([cache.fetchQuery(options), cache.fetchQuery(options)]);
    assert.equal(count, 1);
  } finally {
    cache.clear();
  }
});
test("query failures are not silently retried", async () => {
  const cache = createWorkspaceQueryClient();
  let count = 0;
  try {
    await assert.rejects(
      cache.fetchQuery({
        queryKey: ["failure"],
        queryFn: async () => {
          count++;
          throw new Error("test failure");
        },
      }),
    );
    assert.equal(count, 1);
  } finally {
    cache.clear();
  }
});
test("mutation policy prohibits automated retries and offline queueing", () => {
  const cache = createWorkspaceQueryClient();
  try {
    const options = cache.getDefaultOptions();
    assert.equal(options.mutations.retry, false);
    assert.equal(options.mutations.networkMode, "always");
    assert.equal(options.queries.retry, false);
    assert.equal(options.queries.staleTime, 0);
  } finally {
    cache.clear();
  }
});
test("workspace creation invalidates only the intended user's list keys", async () => {
  const cache = createWorkspaceQueryClient();
  try {
    const a = queryKeys.workspaceList(uid, 0, 20),
      b = queryKeys.workspaceList(uid, 20, 20),
      c = queryKeys.workspaceList(other, 0, 20),
      d = queryKeys.workspace(uid, ws);
    for (const key of [a, b, c, d]) cache.setQueryData(key, page([]));
    await invalidateWorkspaceLists(cache, uid);
    assert.equal(cache.getQueryState(a).isInvalidated, true);
    assert.equal(cache.getQueryState(b).isInvalidated, true);
    assert.equal(cache.getQueryState(c).isInvalidated, false);
    assert.equal(cache.getQueryState(d).isInvalidated, false);
  } finally {
    cache.clear();
  }
});
test("document mutation invalidates list and detail within the workspace only", async () => {
  const cache = createWorkspaceQueryClient();
  try {
    const a = queryKeys.documentList(uid, ws, 0, 20),
      b = queryKeys.document(uid, ws, "a"),
      c = queryKeys.documentList(uid, "other", 0, 20);
    for (const key of [a, b, c]) cache.setQueryData(key, {});
    await invalidateDocuments(cache, uid, ws);
    assert.equal(cache.getQueryState(a).isInvalidated, true);
    assert.equal(cache.getQueryState(b).isInvalidated, true);
    assert.equal(cache.getQueryState(c).isInvalidated, false);
  } finally {
    cache.clear();
  }
});
test("query cancellation propagates an AbortSignal", async () => {
  const cache = createWorkspaceQueryClient();
  let cancelled = false;
  try {
    const promise = cache.fetchQuery({
      queryKey: ["cancel"],
      queryFn: ({ signal }) =>
        new Promise((_, reject) =>
          signal.addEventListener("abort", () => {
            cancelled = true;
            reject(new Error("aborted"));
          }),
        ),
    });
    const rejection = assert.rejects(promise);
    await cache.cancelQueries({ queryKey: ["cancel"] });
    await rejection;
    assert.equal(cancelled, true);
  } finally {
    cache.clear();
  }
});
test("document list uses correct pagination and cancellation", async () => {
  const { client, calls } = recorder(page([]));
  const signal = new AbortController().signal;
  assert.deepEqual(await listDocuments(client, ws, 20, 20, signal), page([]));
  assert.deepEqual(calls, [
    {
      path: "/workspaces/fixture-workspace/documents?limit=20&offset=20",
      options: { signal },
    },
  ]);
});
test("document detail encodes path segments", async () => {
  const { client, calls } = recorder({ id: "a/b" });
  const signal = new AbortController().signal;
  await getDocument(client, "w/1", "a/b", signal);
  assert.equal(calls[0].path, "/workspaces/w%2F1/documents/a%2Fb");
  assert.equal(calls[0].options.signal, signal);
});
test("document delete and retry send exact authorized intent routes", async () => {
  const { client, calls } = recorder({ status: "DELETING" });
  await documentIntent(client, ws, "doc", "delete");
  await documentIntent(client, ws, "doc", "retry");
  assert.deepEqual(calls, [
    {
      path: "/workspaces/fixture-workspace/documents/doc",
      options: { method: "DELETE" },
    },
    {
      path: "/workspaces/fixture-workspace/documents/doc/retry",
      options: { method: "POST" },
    },
  ]);
});
test("document action eligibility fails closed for non-admin and unknown status", () => {
  for (const status of [
    "PENDING",
    "PROCESSING",
    "READY",
    "FAILED",
    "DELETING",
    "unknown",
  ])
    assert.deepEqual(availableIntents(status, false), []);
  assert.deepEqual(availableIntents("FAILED", true), ["retry", "delete"]);
  assert.deepEqual(availableIntents("READY", true), ["delete"]);
  assert.deepEqual(availableIntents("DELETING", true), []);
  assert.deepEqual(availableIntents("unknown", true), []);
});
test("document status and byte formatting handle unexpected input", () => {
  assert.equal(documentStatus("READY"), "Ready");
  assert.equal(documentStatus("toString"), "Unknown");
  assert.equal(fileSize(0), "0 B");
  assert.equal(fileSize(1024), "1.0 KB");
  assert.equal(fileSize(1048576), "1.0 MB");
  assert.equal(fileSize(-1), "Unknown");
});
test("history parses valid paginated fixture and rejects wrong owner", () => {
  assert.deepEqual(
    parseConversations(page([conversation]), ws, uid),
    page([conversation]),
  );
  assert.throws(() => parseConversations(page([conversation]), ws, other));
  assert.throws(() => parseConversations(page([conversation]), "wrong", uid));
});
test("history rejects malformed pagination and missing fields", () => {
  assert.throws(() => parseConversations({ items: [conversation] }, ws, uid));
  assert.throws(() =>
    parseMessages(page([{ ...message, content: null }]), ws, "conv"),
  );
  assert.throws(() => parseMessages({ ...page([]), offset: -1 }, ws, "conv"));
});
test("message scope and role are validated", () => {
  assert.deepEqual(parseMessages(page([message]), ws, "conv"), page([message]));
  assert.throws(() => parseMessages(page([message]), ws, "other"));
  assert.throws(() =>
    parseMessages(page([{ ...message, role: "ADMIN" }]), ws, "conv"),
  );
});
test("only valid citations are displayed", () => {
  assert.deepEqual(validCitations(message), [
    { source_label: "Example source", is_valid: true },
  ]);
  assert.deepEqual(validCitations({ ...message, citations: undefined }), []);
});
test("provisional history adapters use documented read endpoints", async () => {
  const signal = new AbortController().signal;
  const c = recorder(page([conversation]));
  await listConversations(c.client, ws, uid, 0, 20, signal);
  assert.equal(
    c.calls[0].path,
    "/workspaces/fixture-workspace/conversations?limit=20&offset=0",
  );
  assert.equal(c.calls[0].options.signal, signal);
  const m = recorder(page([message]));
  await getMessages(m.client, ws, "conv", 0, 30, signal);
  assert.equal(
    m.calls[0].path,
    "/workspaces/fixture-workspace/conversations/conv/messages?limit=30&offset=0",
  );
  assert.equal(m.calls[0].options.signal, signal);
});

test("refresh cannot replay an old account request with another account's grant", async () => {
  const calls = [];
  const profile = (id) => ({
    id,
    email: "fixture@example.invalid",
    full_name: "Fixture",
    is_active: true,
    created_at: "2026-01-01",
    updated_at: "2026-01-01",
  });
  const client = new SessionClient(async (path, options) => {
    calls.push([path, options?.token]);
    if (path === "/auth/login")
      return {
        access_token: "fixture-a",
        token_type: "bearer",
        expires_in: 60,
      };
    if (path === "/auth/refresh")
      return {
        access_token: "fixture-b",
        token_type: "bearer",
        expires_in: 60,
      };
    if (path === "/auth/me")
      return profile(options.token === "fixture-a" ? "account-a" : "account-b");
    if (path === "/workspaces") throw new ApiError(401, "EXPIRED", "expired");
    throw new Error("Unexpected request");
  });
  await client.login({
    email: "fixture@example.invalid",
    password: "fixture-password",
  });
  await assert.rejects(client.request("/workspaces"));
  assert.equal(client.getSnapshot().status, "guest");
  assert.deepEqual(
    calls.filter(([path]) => path === "/workspaces"),
    [["/workspaces", "fixture-a"]],
  );
});
