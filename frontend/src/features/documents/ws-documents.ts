import type { Page, SessionClient } from "../../lib/ws-session";

export type DocumentRecord = {
  id: string;
  workspace_id: string;
  uploaded_by: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  status: string;
  index_generation: number;
  created_at: string;
  updated_at: string;
};
export type DocumentDeletion = { document_id: string; status: "DELETING" };
export type DocumentQueued = {
  document_id: string;
  job_id: string;
  filename: string;
  status: string;
};
export type DocumentIntent = "delete" | "retry";

const root = (wid: string) =>
  `/workspaces/${encodeURIComponent(wid)}/documents`;
const record = (wid: string, did: string) =>
  `${root(wid)}/${encodeURIComponent(did)}`;

export function listDocuments(
  client: SessionClient,
  wid: string,
  offset: number,
  limit: number,
  signal?: AbortSignal,
) {
  return client.request<Page<DocumentRecord>>(
    `${root(wid)}?limit=${limit}&offset=${offset}`,
    { signal },
  );
}
export function getDocument(
  client: SessionClient,
  wid: string,
  did: string,
  signal?: AbortSignal,
) {
  return client.request<DocumentRecord>(record(wid, did), { signal });
}
export async function documentIntent(
  client: SessionClient,
  wid: string,
  did: string,
  intent: DocumentIntent,
): Promise<DocumentDeletion | DocumentQueued> {
  return intent === "delete"
    ? client.request<DocumentDeletion>(record(wid, did), { method: "DELETE" })
    : client.request<DocumentQueued>(record(wid, did) + "/retry", {
        method: "POST",
      });
}

export function uploadDocument(client: SessionClient, wid: string, file: File) {
  const body = new FormData();
  body.append("file", file);
  return client.request<DocumentQueued>(root(wid), { method: "POST", body });
}
export function downloadDocument(client: SessionClient, wid: string, did: string) {
  return client.request<Blob>(record(wid, did) + "/download", { response: "blob" });
}

export type JobRecord = {
  id: string;
  document_id: string;
  status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED";
  attempt_count: number;
  index_generation: number;
  error_code: string | null;
  error_message: string | null;
};

export function getJob(client: SessionClient, wid: string, jid: string, signal?: AbortSignal) {
  return client.request<JobRecord>(
    `/workspaces/${encodeURIComponent(wid)}/jobs/${encodeURIComponent(jid)}`,
    { signal },
  );
}

export function processingActive(status: string) {
  return ["PENDING", "PROCESSING", "DELETING"].includes(status);
}

const labels: Record<string, string> = {
  PENDING: "Pending",
  PROCESSING: "Processing",
  READY: "Ready",
  FAILED: "Failed",
  DELETING: "Deleting",
};
export function documentStatus(status: string) {
  return Object.hasOwn(labels, status) ? labels[status] : "Unknown";
}
export function availableIntents(
  status: string,
  admin: boolean,
): DocumentIntent[] {
  if (!admin) return [];
  switch (status) {
    case "FAILED":
      return ["retry", "delete"];
    case "PENDING":
    case "PROCESSING":
    case "READY":
      return ["delete"];
    default:
      return [];
  }
}
export function fileSize(bytes: number) {
  if (!Number.isFinite(bytes) || bytes < 0) return "Unknown";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
