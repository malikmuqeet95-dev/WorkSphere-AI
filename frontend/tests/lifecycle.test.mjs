import test from "node:test";
import assert from "node:assert/strict";
import { processingActive, getJob } from "../src/features/documents/ws-documents.ts";

test("only in-flight document states poll", () => {
  for (const status of ["PENDING", "PROCESSING", "DELETING"])
    assert.equal(processingActive(status), true);
  for (const status of ["READY", "FAILED", "OTHER"])
    assert.equal(processingActive(status), false);
});
test("job request encodes scope and passes cancellation signal", async () => {
  const signal = new AbortController().signal;
  const expected = { id: "job", status: "SUCCEEDED" };
  const client = {
    request: async (path, options) => {
      assert.equal(path, "/workspaces/a%2Fb/jobs/c%3Fd");
      assert.equal(options.signal, signal);
      return expected;
    },
  };
  assert.deepEqual(await getJob(client, "a/b", "c?d", signal), expected);
});
