import assert from "node:assert/strict";
import test from "node:test";
import { consumeChatStream } from "../src/features/chat/ws-stream.ts";
import { formatCitationLocator } from "../src/features/chat/ws-chat.ts";
const event = (name, data) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;
const src = {
  source_label: "S1",
  citation_index: 0,
  is_valid: true,
  document_id: "00000000-0000-0000-0000-000000000001",
  filename: "policy.pdf",
  source_locator: { start: { page: 1 }, end: { page: 2 } },
};
const start = event("start", { message_id: "x" });
const delta = event("delta", { text: "Friday [S1]" });
const done = event("done", { status: "COMPLETED" });
const wire = (sources) => start + delta + event("citations", { sources }) + done;
function stream(x) {
  return new ReadableStream({
    start(c) {
      c.enqueue(new TextEncoder().encode(x));
      c.close();
    },
  });
}
test("valid grounding cites a real source record", async () => {
  let answer = "";
  await consumeChatStream(stream(wire([src])), (x) => (answer += x));
  assert.equal(answer, "Friday [S1]");
});
test("invalidated source is replayable with no download identifiers", async () => {
  await consumeChatStream(
    stream(wire([{ ...src, is_valid: false, filename: null, document_id: null }])),
    () => {},
  );
});
for (const [name, sources] of [
  ["unknown label", [{ ...src, source_label: "S9" }]],
  ["mismatched index", [{ ...src, citation_index: 2 }]],
  ["duplicate sources", [src, src]],
  ["invalid source link", [{ ...src, document_id: "javascript:bad" }]],
  ["deleted source with link", [{ ...src, is_valid: false }]],
])
  test(name, async () =>
    assert.rejects(consumeChatStream(stream(wire(sources)), () => {})),
  );
test("PDF citation range", () =>
  assert.equal(formatCitationLocator(src.source_locator), "Pages 1–2"));
test("CSV row citation", () =>
  assert.equal(formatCitationLocator({ start: { row: 3 }, end: { row: 3 } }), "Row 3"));
test("invalid locator falls back to generic label", () =>
  assert.equal(
    formatCitationLocator({ start: { page: -1 }, end: { page: 1 } }),
    "Document passage",
  ));
