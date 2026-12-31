"use client";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/ws-auth-provider";
import { queryKeys } from "../../lib/ws-query-core";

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

export function useWorkspaceAdmin(wid: string, enabled: boolean) {
  const { client, state } = useAuth();
  return useQuery({
    queryKey: queryKeys.admin(state.user?.id ?? "", wid),
    enabled: enabled && !!state.user && !!wid,
    queryFn: async ({ signal }) => {
      const result = await client.request<{
        spaces: { role: string; legacy_limits: boolean }[];
      }>("/overview?wid=" + encodeURIComponent(wid), { signal });
      const s = result.spaces[0];
      return s?.role === "ADMIN" || (s?.role === "EDITOR" && !s.legacy_limits);
    },
  });
}
