import { QueryClient } from "@tanstack/react-query";

/** Only in-memory cache. No retries, offline replay, or persistence. */
export function createWorkspaceQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 0,
        gcTime: 60_000,
        retry: false,
        networkMode: "always",
        refetchOnWindowFocus: true,
      },
      mutations: { retry: false, networkMode: "always" },
    },
  });
}

export const queryKeys = {
  workspaces: (user: string) => ["workspace", user] as const,
  workspaceList: (user: string, offset: number, limit: number) =>
    ["workspace", user, "list", offset, limit] as const,
  workspace: (user: string, wid: string) =>
    ["workspace", user, "detail", wid] as const,
  documents: (user: string, wid: string) => ["documents", user, wid] as const,
  documentList: (user: string, wid: string, offset: number, limit: number) =>
    ["documents", user, wid, "list", offset, limit] as const,
  document: (user: string, wid: string, did: string) =>
    ["documents", user, wid, "detail", did] as const,
  admin: (user: string, wid: string) => ["admin", user, wid] as const,
  conversations: (user: string, wid: string, offset: number, limit: number) =>
    ["conversations", user, wid, offset, limit] as const,
  messages: (
    user: string,
    wid: string,
    cid: string,
    offset: number,
    limit: number,
  ) => ["messages", user, wid, cid, offset, limit] as const,
};

export function invalidateWorkspaceLists(cache: QueryClient, user: string) {
  return cache.invalidateQueries({ queryKey: ["workspace", user, "list"] });
}

export function invalidateDocuments(
  cache: QueryClient,
  user: string,
  wid: string,
) {
  return cache.invalidateQueries({ queryKey: queryKeys.documents(user, wid) });
}
