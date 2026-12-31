import type { Page, SessionClient } from "../../lib/ws-session";

export type Operation =
  | "auto"
  | "search_knowledge"
  | "summarize_document"
  | "generate_report"
  | "prepare_internal_request";
export type RunStatus =
  "PENDING" | "RUNNING" | "AWAITING_APPROVAL" | "COMPLETED" | "REJECTED" | "FAILED";
export type Intent = {
  instruction: string;
  allow_cloud: boolean;
  operation: Operation;
  document_id?: string;
  title?: string;
  request?: { title: string; description: string };
};
export type Run = {
  id: string;
  workspace_id: string;
  user_id: string;
  status: RunStatus;
  operation: Operation;
  created_at: string;
  updated_at: string;
  tool_calls: number;
  graph_steps: number;
  error_code: string | null;
};
export type Approval = {
  id: string;
  status: "PENDING" | "APPROVED" | "REJECTED";
  expires_at: string;
  action_sha256: string;
  decision_reason: string | null;
  action: {
    tool: string;
    workspace_id: string;
    run_id: string;
    owner_id: string;
    draft: { title: string; description: string };
  };
};
export type Detail = Run & {
  input: Intent;
  output: { tool: string; result: Record<string, unknown> } | null;
  sources_stale: boolean;
  approval: Approval | null;
  audit: { action: string; created_at: string }[];
};
export type InternalRequest = {
  id: string;
  workspace_id: string;
  title: string;
  description: string;
  status: string;
  created_at: string;
};
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const part = (id: string) => {
  if (!UUID.test(id)) throw new Error("Invalid resource identifier");
  return encodeURIComponent(id);
};
const root = (wid: string) => `/workspaces/${part(wid)}`;
export const workflowKeys = {
  runs: (uid: string, wid: string, offset: number) => ["agent-runs", uid, wid, offset],
  detail: (uid: string, wid: string, rid: string) => ["agent-run", uid, wid, rid],
  requests: (uid: string, wid: string, offset: number) => [
    "internal-requests",
    uid,
    wid,
    offset,
  ],
};
export function canDecide(d: Detail, uid: string, wid: string, now = Date.now()) {
  const a = d.approval;
  return (
    d.workspace_id === wid &&
    d.user_id === uid &&
    d.status === "AWAITING_APPROVAL" &&
    !!a &&
    a.status === "PENDING" &&
    UUID.test(a.id) &&
    a.action.tool === "create_internal_request" &&
    a.action.workspace_id === wid &&
    a.action.run_id === d.id &&
    a.action.owner_id === uid &&
    /^[a-f0-9]{64}$/.test(a.action_sha256) &&
    Date.parse(a.expires_at) > now &&
    typeof a.action.draft.title === "string" &&
    typeof a.action.draft.description === "string"
  );
}
export async function startRun(
  client: SessionClient,
  wid: string,
  intent: Intent,
  key: string,
) {
  return client.request<{ run_id: string; status: RunStatus }>(
    root(wid) + "/agent-runs",
    {
      method: "POST",
      body: {
        workflow_type: "knowledge_assistant",
        input: intent,
        idempotency_key: key,
      },
    },
  );
}
export async function listRuns(
  client: SessionClient,
  wid: string,
  uid: string,
  offset = 0,
  signal?: AbortSignal,
) {
  const page = await client.request<Page<Run>>(
    root(wid) + `/agent-runs?limit=20&offset=${offset}`,
    { signal },
  );
  if (
    !Array.isArray(page.items) ||
    page.items.some((r) => r.workspace_id !== wid || r.user_id !== uid)
  )
    throw new Error("Invalid workflow scope");
  return page;
}
export async function getRun(
  client: SessionClient,
  wid: string,
  uid: string,
  rid: string,
  signal?: AbortSignal,
) {
  const d = await client.request<Detail>(root(wid) + "/agent-runs/" + part(rid), {
    signal,
  });
  if (d.workspace_id !== wid || d.user_id !== uid || d.id !== rid)
    throw new Error("Invalid workflow scope");
  return d;
}
export async function decide(
  client: SessionClient,
  wid: string,
  uid: string,
  detail: Detail,
  decision: "APPROVE" | "REJECT",
) {
  if (!canDecide(detail, uid, wid) || (decision !== "APPROVE" && decision !== "REJECT"))
    throw new Error("Approval is unavailable; refresh history.");
  const a = detail.approval!;
  return client.request(
    root(wid) +
      "/agent-runs/" +
      part(detail.id) +
      "/approvals/" +
      part(a.id) +
      "/decision",
    {
      method: "POST",
      body: { decision, action_sha256: a.action_sha256 },
    },
  );
}
export async function listRequests(
  client: SessionClient,
  wid: string,
  offset = 0,
  signal?: AbortSignal,
) {
  const page = await client.request<Page<InternalRequest>>(
    root(wid) + `/requests?limit=20&offset=${offset}`,
    { signal },
  );
  if (!Array.isArray(page.items) || page.items.some((r) => r.workspace_id !== wid))
    throw new Error("Invalid request scope");
  return page;
}
