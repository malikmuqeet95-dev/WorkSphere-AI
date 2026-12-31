"use client";
import { PageHeader, Card } from "@/components/ui/ws-ui";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Loading, Notice, styles } from "../../../../../../components/ui/ws-ui";
import { DocumentManager } from "../../../../../../features/documents/ws-document-ui";
import { useWorkspace } from "../../../../../../features/workspaces/ws-workspace-query";
import { errorMessage } from "../../../../../../lib/ws-session";

export default function DocumentsPage() {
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
          <h1>Documents</h1>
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
        <DocumentManager key={workspaceId} wid={workspaceId} />
      )}
    </>
  );
}
