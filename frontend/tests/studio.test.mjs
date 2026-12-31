import test from "node:test";
import assert from "node:assert/strict";
import {
  templates,
  template,
  move,
  labels,
} from "../src/features/product/blueprints.ts";
test("Every template terminates and gates effects", () => {
  assert.equal(templates.length, 7);
  templates.forEach((_, i) => {
    const ops = template(i).nodes.map((n) => n.op);
    assert.equal(ops[0], "start");
    assert.equal(ops.at(-1), "end");
    assert.equal(new Set(ops).size, ops.length);
    ops.forEach((op, j) => {
      assert.ok(labels[op]);
      if (["internal", "notification", "external"].includes(op))
        assert.equal(ops[j - 1], "approval");
    });
  });
});
test("Moving a step preserves start, end and the saved version", () => {
  const nodes = template(0).nodes;
  assert.equal(move(nodes, 0, 2), nodes);
  assert.equal(move(nodes, 2, nodes.length - 1), nodes);
  assert.equal(move(nodes, 2, 1)[1].op, "search");
  assert.equal(nodes[1].op, "input");
});
