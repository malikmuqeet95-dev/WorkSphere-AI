"use client";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/ws-auth-provider";
import { queryKeys } from "../../lib/ws-query-core";
import { ApiError } from "../../lib/ws-session";
import { getWorkspace } from "./ws-workspaces";

export function useWorkspace(wid: string) {
  const { client, state } = useAuth();
  const uid = state.user?.id ?? "";
  return useQuery({
    queryKey: queryKeys.workspace(uid, wid),
    queryFn: ({ signal }) => getWorkspace(client, wid, signal),
    enabled: !!uid && !!wid,
  });
}

/** Phase 5 members endpoint is administrator-only. Discard membership data. */
export function useWorkspaceAdmin(wid: string, enabled: boolean) {
  const { client, state } = useAuth();
  return useQuery({
    queryKey: queryKeys.admin(state.user?.id ?? "", wid),
    queryFn: async ({ signal }) => {
      try {
        await client.request<unknown>(
          `/workspaces/${encodeURIComponent(wid)}/members?limit=1&offset=0`,
          { signal },
        );
        return true;
      } catch (error) {
        if (error instanceof ApiError && error.status === 403) return false;
        throw error;
      }
    },
    enabled: enabled && !!state.user && !!wid,
  });
}
