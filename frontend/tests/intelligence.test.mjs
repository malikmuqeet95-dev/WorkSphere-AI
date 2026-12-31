import test from "node:test";
import assert from "node:assert/strict";
import { scopeBody, toggleDocument } from "../src/features/product/selection.ts";
test("Selection is bounded, reversible and leaves normal requests unchanged", () => {
  const initial = ["a", "b", "c", "d", "e"];
  assert.deepEqual(toggleDocument(initial, "extra"), initial);
  assert.deepEqual(toggleDocument(initial, "b"), ["a", "c", "d", "e"]);
  assert.deepEqual(scopeBody([], false), {});
  assert.deepEqual(scopeBody(["a"], true), { document_ids: ["a"], advanced: true });
});

import { locationLabel } from "../src/features/product/locator.ts";
test("Citations distinguish page, scan and sheet ranges", () => {
  assert.equal(
    locationLabel({
      start: { page: 1 },
      end: { page: 2, ocr: true, confidence: 0.9818 },
    }),
    "Pages 1–2 · OCR 98.2%",
  );
  assert.equal(
    locationLabel({
      start: { sheet: "Travel", row: 1 },
      end: { sheet: "Travel", row: 2 },
    }),
    "Travel · Rows 1–2",
  );
  assert.equal(locationLabel({ start: { line: 1 } }), "Line 1");
});
