"use client";

import { QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "../../features/auth/ws-auth-provider";
import { createWorkspaceQueryClient } from "../../lib/ws-query-core";

export function WorkspaceQueryScope({
  userId,
  children,
}: {
  userId: string;
  children: ReactNode;
}) {
  const { client } = useAuth();
  const [cache] = useState(createWorkspaceQueryClient);
  useEffect(
    () =>
      client.subscribe(() => {
        const state = client.getSnapshot();
        if (state.status !== "authenticated" || state.user.id !== userId)
          cache.clear();
      }),
    [cache, client, userId],
  );
  return <QueryClientProvider client={cache}>{children}</QueryClientProvider>;
}
