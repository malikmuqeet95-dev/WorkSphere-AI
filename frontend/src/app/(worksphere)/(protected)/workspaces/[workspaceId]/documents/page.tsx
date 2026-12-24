"use client";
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
      <div className={styles.pageHeader}>
        <div>
          <Link
            className={styles.textLink}
            href={`/workspaces/${encodeURIComponent(workspaceId)}`}
          >
            ← {workspace.data?.name ?? "Workspace"}
          </Link>
          <h1>Documents</h1>
        </div>
      </div>
      {workspace.isPending ? (
        <Loading label="Checking workspace access…" />
      ) : workspace.isError ? (
        <section className={styles.panel}>
          <Notice error>{errorMessage(workspace.error)}</Notice>
          <button
            className={styles.secondary}
            onClick={() => void workspace.refetch()}
          >
            Try again
          </button>
        </section>
      ) : (
        <DocumentManager key={workspaceId} wid={workspaceId} />
      )}
    </>
  );
}
