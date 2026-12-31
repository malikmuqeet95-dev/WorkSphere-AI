import assert from "node:assert/strict";
import test from "node:test";
import { consumeChatStream } from "../src/features/chat/ws-stream.ts";
import { createTransport } from "../src/lib/ws-session.ts";

const event = (name, data) => `event: ${name}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`;
const start = event("start", { message_id: "test" });
const delta = event("delta", { text: "Hello 🌍" });
const done = event("done", { status: "COMPLETED" });
const bytes = (str) => new TextEncoder().encode(str);
function stream(wire, chunk = 3) {
  const data = bytes(wire);
  return new ReadableStream({
    start(c) {
      for (let i = 0; i < data.length; i += chunk) c.enqueue(data.slice(i, i + chunk));
      c.close();
    },
  });
}
test("SSE handles fragmented UTF-8 and CRLF", async () => {
  let answer = "";
  await consumeChatStream(
    stream(start + delta + event("citations", { sources: [] }) + done, 1),
    (text) => (answer += text),
  );
  assert.equal(answer, "Hello 🌍");
});
for (const [name, wire] of [
  ["missing done", start + delta],
  ["error event", start + delta + event("error", { code: "LLM_NETWORK" })],
  ["delta before start", delta + done],
  ["invalid done", start + delta + event("done", { status: "FAILED" })],
  [
    "nonempty unsupported sources",
    start + delta + event("citations", { sources: [{}] }) + done,
  ],
  ["malformed JSON", start + "event: delta\ndata: {bad}\n\n"],
  ["duplicate start", start + start + delta + done],
])
  test(name, async () => assert.rejects(consumeChatStream(stream(wire), () => {})));
test("aborted stream fails", async () => {
  const c = new AbortController();
  c.abort();
  await assert.rejects(
    consumeChatStream(stream(start + delta + done), () => {}, c.signal),
  );
});
test("transport supports authenticated SSE without JSON buffering", async () => {
  const transport = createTransport("http://localhost:8000/api/v1", async (_, init) => {
    assert.equal(init.headers.get("Authorization"), "Bearer synthetic");
    assert.equal(init.headers.get("Accept"), "text/event-stream");
    assert.equal(init.credentials, "omit");
    return new Response(stream(start + delta + done), {
      headers: { "Content-Type": "text/event-stream" },
    });
  });
  let answer = "";
  await consumeChatStream(
    await transport("/chat", {
      method: "POST",
      token: "synthetic",
      response: "stream",
      body: {},
    }),
    (text) => (answer += text),
  );
  assert.equal(answer, "Hello 🌍");
});
test("transport rejects wrong streaming content type", async () => {
  const transport = createTransport("http://localhost:8000/api/v1", async () =>
    Response.json({ unexpected: true }),
  );
  await assert.rejects(transport("/chat", { response: "stream" }));
});
