import assert from "node:assert/strict";
import test from "node:test";
import { createTransport } from "../src/lib/ws-session.ts";

const base = "http://localhost:8000/api/v1";
test("multipart uses browser boundary and bearer, not cookies", async () => {
  const body = new FormData();
  body.append("file", new File(["hello"], "a.txt"));
  const transport = createTransport(base, async (_, init) => {
    assert.equal(init.body, body);
    assert.equal(init.headers.has("Content-Type"), false);
    assert.equal(init.headers.get("Authorization"), "Bearer test");
    assert.equal(init.credentials, "omit");
    return Response.json({ job_id: "job" }, { status: 202 });
  });
  assert.equal(
    (await transport("/documents", { method: "POST", body, token: "test" })).job_id,
    "job",
  );
});
test("binary response is preserved", async () => {
  const transport = createTransport(
    base,
    async () =>
      new Response("hello", {
        headers: { "Content-Type": "application/octet-stream" },
      }),
  );
  assert.equal(
    await (await transport("/documents/download", { response: "blob" })).text(),
    "hello",
  );
});
test("binary request still rejects HTTP errors", async () => {
  const transport = createTransport(base, async () =>
    Response.json({ error: { code: "NOT_FOUND" } }, { status: 404 }),
  );
  await assert.rejects(transport("/documents/download", { response: "blob" }), {
    status: 404,
  });
});
