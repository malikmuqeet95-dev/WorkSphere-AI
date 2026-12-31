"use client";
import { PageHeader, Card } from "@/components/ui/ws-ui";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Loading, Notice, styles } from "../../../../../../components/ui/ws-ui";
import { ChatWorkspace } from "../../../../../../features/chat/ws-chat-ui";
import { useWorkspace } from "../../../../../../features/workspaces/ws-workspace-query";
import { errorMessage } from "../../../../../../lib/ws-session";

export default function ChatPage() {
  const { workspaceId } = useParams<{ workspaceId: string }>();
  const workspace = useWorkspace(workspaceId);
  return (
    <>
      <PageHeader>
        <div>
          <Link
            className={styles.textLink}
            href={`/workspaces/${encodeURIComponent(workspaceId)}`}
          >
            ← {workspace.data?.name ?? "Workspace"}
          </Link>
          <h1>Knowledge chat</h1>
        </div>
      </PageHeader>
      {workspace.isPending ? (
        <Loading label="Checking workspace access…" />
      ) : workspace.isError ? (
        <Card>
          <Notice error>{errorMessage(workspace.error)}</Notice>
          <button className={styles.secondary} onClick={() => void workspace.refetch()}>
            Try again
          </button>
        </Card>
      ) : (
        <ChatWorkspace key={workspaceId} wid={workspaceId} />
      )}
    </>
  );
}
