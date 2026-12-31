import assert from "node:assert/strict";
import test from "node:test";
import {
  canDecide,
  decide,
  getRun,
  listRuns,
  listRequests,
  startRun,
  workflowKeys,
} from "../src/features/workflows/ws-workflow.ts";
const wid = "00000000-0000-0000-0000-000000000001";
const uid = "00000000-0000-0000-0000-000000000002";
const rid = "00000000-0000-0000-0000-000000000003";
const aid = "00000000-0000-0000-0000-000000000004";
const hash = "a".repeat(64);
const fixture = () => ({
  id: rid,
  workspace_id: wid,
  user_id: uid,
  status: "AWAITING_APPROVAL",
  approval: {
    id: aid,
    status: "PENDING",
    expires_at: new Date(Date.now() + 3600000).toISOString(),
    action_sha256: hash,
    action: {
      workspace_id: wid,
      run_id: rid,
      owner_id: uid,
      tool: "create_internal_request",
      draft: { title: "Test", description: "Synthetic" },
    },
  },
});
test("approval only for current owner and matching workspace", () =>
  assert.equal(canDecide(fixture(), uid, wid), true));
for (const [name, change] of [
  ["foreign workspace", (d) => (d.workspace_id = uid)],
  ["foreign owner", (d) => (d.user_id = wid)],
  ["foreign run preview", (d) => (d.approval.action.run_id = aid)],
  ["invalid hash", (d) => (d.approval.action_sha256 = "fake")],
  ["expired", (d) => (d.approval.expires_at = "2000-01-01T00:00:00Z")],
  ["already rejected", (d) => (d.approval.status = "REJECTED")],
  ["unregistered action", (d) => (d.approval.action.tool = "shell")],
])
  test(name, () => {
    const d = fixture();
    change(d);
    assert.equal(canDecide(d, uid, wid), false);
  });
test("decision sends only explicit decision and reviewed digest", async () => {
  const client = {
    request: async (path, options) => {
      assert.equal(
        path,
        `/workspaces/${wid}/agent-runs/${rid}/approvals/${aid}/decision`,
      );
      assert.deepEqual(options, {
        method: "POST",
        body: { decision: "APPROVE", action_sha256: hash },
      });
    },
  };
  await decide(client, wid, uid, fixture(), "APPROVE");
});
test("invalid approval never calls transport", async () => {
  await assert.rejects(
    decide(
      { request: () => assert.fail("transport called") },
      wid,
      uid,
      { ...fixture(), status: "COMPLETED" },
      "APPROVE",
    ),
  );
});
test("start binds intent and idempotency key", async () => {
  const intent = {
    operation: "prepare_internal_request",
    allow_cloud: false,
    instruction: "Draft",
    request: { title: "Test", description: "Synthetic" },
  };
  const key = "unique";
  await startRun(
    {
      request: async (path, options) => {
        assert.equal(path, `/workspaces/${wid}/agent-runs`);
        assert.deepEqual(options.body, {
          workflow_type: "knowledge_assistant",
          input: intent,
          idempotency_key: key,
        });
      },
    },
    wid,
    intent,
    key,
  );
});
test("owner and workspace cache isolation", () => {
  assert.notDeepEqual(workflowKeys.runs(uid, wid, 0), workflowKeys.runs(wid, wid, 0));
  assert.notDeepEqual(
    workflowKeys.detail(uid, wid, rid),
    workflowKeys.detail(uid, uid, rid),
  );
});
test("foreign detail rejected", async () =>
  assert.rejects(
    getRun({ request: async () => ({ ...fixture(), user_id: wid }) }, wid, uid, rid),
  ));
test("foreign history item rejected", async () =>
  assert.rejects(
    listRuns(
      { request: async () => ({ items: [{ ...fixture(), workspace_id: uid }] }) },
      wid,
      uid,
    ),
  ));
test("foreign request rejected", async () =>
  assert.rejects(
    listRequests({ request: async () => ({ items: [{ workspace_id: uid }] }) }, wid),
  ));
