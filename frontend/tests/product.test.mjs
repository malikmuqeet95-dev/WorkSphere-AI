import { test } from "node:test";
import assert from "node:assert/strict";
import { cacheSaving } from "../src/features/product/metrics.ts";

test("Cache comparison requires two measured medians and a positive baseline", () => {
  for (const pair of [[], [null, 12], [12], [0, 1], [10, null]]) {
    assert.equal(
      cacheSaving([
        { cache: "miss", p50_ms: pair[0] },
        { cache: "hit", p50_ms: pair[1] },
      ]),
      "Unavailable",
    );
  }
});
test("Cache comparison reports gains and regressions", () => {
  for (const [hit, expected] of [
    [25, "75.0%"],
    [109, "-9.0%"],
    [0, "100.0%"],
  ]) {
    assert.equal(
      cacheSaving([
        { cache: "hit", p50_ms: hit },
        { cache: "miss", p50_ms: 100 },
      ]),
      expected,
    );
  }
});
