"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  Empty,
  formatDate,
  Loading,
  Notice,
  styles,
} from "../../components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { errorMessage, type Workspace } from "../../lib/ws-session";
import { listWorkspaces } from "./ws-workspaces";
import { queryKeys } from "../../lib/ws-query-core";

export function useWorkspacePage(offset: number, limit: number) {
  const { client, state } = useAuth();
  const uid = state.user?.id ?? "";
  const query = useQuery({
    queryKey: queryKeys.workspaceList(uid, offset, limit),
    queryFn: ({ signal }) => listWorkspaces(client, offset, limit, signal),
    enabled: !!uid,
  });
  return {
    loading: query.isPending,
    page: query.isError ? undefined : query.data,
    error: query.isError ? errorMessage(query.error) : undefined,
    retry: () => void query.refetch(),
  };
}

export function WorkspaceRows({ items }: { items: Workspace[] }) {
  return (
    <ul className={styles.workspaceList}>
      {items.map((workspace) => (
        <li key={workspace.id}>
          <Link
            className={styles.workspaceRow}
            href={`/workspaces/${workspace.id}`}
          >
            <span className={styles.workspaceIcon} aria-hidden="true">
              {workspace.name.charAt(0).toUpperCase()}
            </span>
            <div className={styles.workspaceText}>
              <div className={styles.workspaceName}>{workspace.name}</div>
              <div className={styles.workspaceDesc}>
                {workspace.description || "No description"}
              </div>
            </div>
            <span className={styles.workspaceDate}>
              {formatDate(workspace.updated_at)}
            </span>
            <span className={styles.arrow} aria-hidden="true">
              ›
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function WorkspaceListState({
  data,
}: {
  data: ReturnType<typeof useWorkspacePage>;
}) {
  if (data.loading) return <Loading label="Loading workspaces…" />;
  if (data.error)
    return (
      <>
        <Notice error>{data.error}</Notice>
        <button className={styles.secondary} onClick={data.retry}>
          Try again
        </button>
      </>
    );
  if (!data.page?.items.length)
    return (
      <Empty title="No workspaces yet">
        <p>Create a workspace to organize your team’s knowledge.</p>
        <Link href="/workspaces" className={styles.primary}>
          Create workspace
        </Link>
      </Empty>
    );
  return <WorkspaceRows items={data.page.items} />;
}
