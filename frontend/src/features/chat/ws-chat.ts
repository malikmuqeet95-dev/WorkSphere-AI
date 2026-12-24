import type { Page, SessionClient } from "../../lib/ws-session";

/** Provisional Phase 9 adapter. Validate against final backend OpenAPI before enabling. */
export type Conversation = {
  id: string;
  workspace_id: string;
  user_id: string;
  title: string;
  updated_at: string;
};
export type Citation = { source_label: string; is_valid: boolean };
export type ChatMessage = {
  id: string;
  workspace_id: string;
  conversation_id: string;
  role: "USER" | "ASSISTANT";
  content: string;
  status: "STREAMING" | "COMPLETED" | "FAILED";
  created_at: string;
  citations?: Citation[];
};

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
function parsePage<T>(
  value: unknown,
  valid: (item: unknown) => item is T,
): Page<T> {
  if (
    !object(value) ||
    !Array.isArray(value.items) ||
    !value.items.every(valid) ||
    !Number.isSafeInteger(value.total) ||
    !Number.isSafeInteger(value.limit) ||
    !Number.isSafeInteger(value.offset) ||
    Number(value.total) < 0 ||
    Number(value.limit) < 1 ||
    Number(value.offset) < 0
  ) {
    throw new Error("Unexpected conversation history contract");
  }
  return value as Page<T>;
}
export function parseConversations(data: unknown, wid: string, uid: string) {
  return parsePage<Conversation>(
    data,
    (v): v is Conversation =>
      object(v) &&
      typeof v.id === "string" &&
      v.workspace_id === wid &&
      v.user_id === uid &&
      typeof v.title === "string" &&
      typeof v.updated_at === "string",
  );
}
export function parseMessages(data: unknown, wid: string, cid: string) {
  return parsePage<ChatMessage>(
    data,
    (v): v is ChatMessage =>
      object(v) &&
      typeof v.id === "string" &&
      v.workspace_id === wid &&
      v.conversation_id === cid &&
      (v.role === "USER" || v.role === "ASSISTANT") &&
      typeof v.content === "string" &&
      (v.status === "STREAMING" ||
        v.status === "COMPLETED" ||
        v.status === "FAILED") &&
      typeof v.created_at === "string" &&
      (v.citations === undefined ||
        (Array.isArray(v.citations) &&
          v.citations.every(
            (c) =>
              object(c) &&
              typeof c.source_label === "string" &&
              typeof c.is_valid === "boolean",
          ))),
  );
}
const base = (wid: string) =>
  `/workspaces/${encodeURIComponent(wid)}/conversations`;
export async function listConversations(
  client: SessionClient,
  wid: string,
  uid: string,
  offset: number,
  limit: number,
  signal?: AbortSignal,
) {
  const data = await client.request<unknown>(
    `${base(wid)}?limit=${limit}&offset=${offset}`,
    { signal },
  );
  return parseConversations(data, wid, uid);
}
export async function getMessages(
  client: SessionClient,
  wid: string,
  cid: string,
  offset: number,
  limit: number,
  signal?: AbortSignal,
) {
  const data = await client.request<unknown>(
    `${base(wid)}/${encodeURIComponent(cid)}/messages?limit=${limit}&offset=${offset}`,
    { signal },
  );
  return parseMessages(data, wid, cid);
}
export function validCitations(message: ChatMessage) {
  return (message.citations ?? []).filter((c) => c.is_valid);
}

export async function createConversation(client: SessionClient, wid: string) {
  return client.request<Conversation>(base(wid), { method: "POST", body: {} });
}

export async function renameConversation(client: SessionClient, wid: string, cid: string, title: string) {
  return client.request<Conversation>(`${base(wid)}/${encodeURIComponent(cid)}`, { method: "PATCH", body: { title } });
}

export async function deleteConversation(client: SessionClient, wid: string, cid: string) {
  await client.request<void>(`${base(wid)}/${encodeURIComponent(cid)}`, { method: "DELETE" });
}

export function sendMessage(client: SessionClient, wid: string, cid: string, content: string, id: string, signal: AbortSignal) {
  return client.request<ReadableStream<Uint8Array>>(
    `${base(wid)}/${encodeURIComponent(cid)}/messages/stream`,
    { method: "POST", body: { content, client_request_id: id }, response: "stream", signal },
  );
}
