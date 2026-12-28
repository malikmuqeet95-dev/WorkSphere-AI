"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import {
  formatDate,
  Loading,
  Notice,
  styles,
} from "../../../../../components/ui/ws-ui";
import { useWorkspace } from "../../../../../features/workspaces/ws-workspace-query";
import { errorMessage } from "../../../../../lib/ws-session";
import extra from "../../../../../features/workspaces/ws-knowledge.module.css";

export default function WorkspaceDetailPage() {
  const { workspaceId } = useParams<{ workspaceId: string }>();
  const result = useWorkspace(workspaceId);
  const workspace = result.isError ? undefined : result.data;
  const path = `/workspaces/${encodeURIComponent(workspaceId)}`;
  return (
    <>
      <div className={styles.pageHeader}>
        <div>
          <Link href="/workspaces" className={styles.textLink}>
            ← All workspaces
          </Link>
          <h1>{workspace?.name ?? "Workspace"}</h1>
        </div>
      </div>
      {result.isPending ? (
        <Loading label="Loading workspace…" />
      ) : result.isError ? (
        <section className={styles.panel}>
          <Notice error>{errorMessage(result.error)}</Notice>
          <button
            className={styles.secondary}
            onClick={() => void result.refetch()}
          >
            Try again
          </button>
        </section>
      ) : workspace ? (
        <div className={extra.stack}>
          <section className={styles.panel}>
            <h2>Workspace overview</h2>
            <p className={styles.description}>
              {workspace.description || "No description has been provided."}
            </p>
            <dl className={styles.detail}>
              <div>
                <dt>Created</dt>
                <dd>{formatDate(workspace.created_at)}</dd>
              </div>
              <div>
                <dt>Last updated</dt>
                <dd>{formatDate(workspace.updated_at)}</dd>
              </div>
            </dl>
          </section>
          <div className={extra.featureGrid}>
            <Link className={extra.featureCard} href={path + "/documents"}>
              <span className={extra.featureIcon} aria-hidden="true">
                ▤
              </span>
              <div>
                <h2>Documents</h2>
                <p>Browse knowledge files and their processing status.</p>
              </div>
              <span aria-hidden="true">→</span>
            </Link>
            <Link className={extra.featureCard} href={path + "/chat"}>
              <span className={extra.featureIcon} aria-hidden="true">
                ◫
              </span>
              <div>
                <h2>Knowledge chat</h2>
                <p>Open the workspace assistant and conversation history.</p>
              </div>
              <span aria-hidden="true">→</span>
            </Link>
            <Link className={extra.featureCard} href={path + "/workflows"}>
              <span className={extra.featureIcon} aria-hidden="true">✓</span>
              <div>
                <h2>Agent workflows</h2>
                <p>Run knowledge tools and review protected internal requests.</p>
              </div>
              <span aria-hidden="true">→</span>
            </Link>
          </div>
        </div>
      ) : null}
    </>
  );
}
