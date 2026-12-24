import type { Page, SessionClient, Workspace } from "../../lib/ws-session";

export function listWorkspaces(
  client: SessionClient,
  offset = 0,
  limit = 20,
  signal?: AbortSignal,
) {
  return client.request<Page<Workspace>>(
    `/workspaces?limit=${limit}&offset=${offset}`,
    { signal },
  );
}

export function createWorkspace(
  client: SessionClient,
  name: string,
  description: string,
) {
  return client.request<Workspace>("/workspaces", {
    method: "POST",
    body: { name: name.trim(), description: description.trim() || null },
  });
}

export function getWorkspace(
  client: SessionClient,
  id: string,
  signal?: AbortSignal,
) {
  return client.request<Workspace>(`/workspaces/${encodeURIComponent(id)}`, {
    signal,
  });
}
