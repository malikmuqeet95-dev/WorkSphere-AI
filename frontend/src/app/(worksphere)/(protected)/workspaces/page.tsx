"use client";

import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { invalidateWorkspaceLists } from "../../../../lib/ws-query-core";
import { useState, type FormEvent } from "react";
import { Notice, styles } from "../../../../components/ui/ws-ui";
import { useAuth } from "../../../../features/auth/ws-auth-provider";
import {
  useWorkspacePage,
  WorkspaceListState,
} from "../../../../features/workspaces/ws-workspace-ui";
import { createWorkspace } from "../../../../features/workspaces/ws-workspaces";
import { errorMessage } from "../../../../lib/ws-session";

export default function WorkspacesPage() {
  const { client, state } = useAuth();
  const cache = useQueryClient();
  const router = useRouter();
  const [offset, setOffset] = useState(0);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  const [error, setError] = useState("");
  const limit = 20;
  const data = useWorkspacePage(offset, limit);
  const mutation = useMutation({
    mutationFn: () => createWorkspace(client, name, description),
    onSuccess: () => invalidateWorkspaceLists(cache, state.user?.id ?? ""),
  });
  const busy = mutation.isPending;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!name.trim()) {
      setError("Enter a workspace name.");
      return;
    }
    setError("");
    try {
      const workspace = await mutation.mutateAsync();
      if (client.getSnapshot().user?.id === state.user?.id)
        router.push(`/workspaces/${workspace.id}`);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <>
      <div className={styles.pageHeader}>
        <div>
          <h1>Workspaces</h1>
          <p>Find and open the workspaces you have access to.</p>
        </div>
      </div>
      <div className={styles.split}>
        <section className={styles.panel}>
          <div className={styles.panelHead}>
            <h2>All workspaces</h2>
            {data.page && <span>{data.page.total} total</span>}
          </div>
          <WorkspaceListState data={data} />
          {data.page && data.page.total > 0 && (
            <div className={styles.pagination}>
              <span>
                {data.page.offset + 1}–
                {Math.min(
                  data.page.offset + data.page.items.length,
                  data.page.total,
                )}{" "}
                of {data.page.total}
              </span>
              <div>
                <button
                  className={styles.secondary}
                  disabled={offset === 0}
                  onClick={() => setOffset((v) => Math.max(0, v - limit))}
                >
                  Previous
                </button>
                <button
                  className={styles.secondary}
                  disabled={offset + limit >= data.page.total}
                  onClick={() => setOffset((v) => v + limit)}
                >
                  Next
                </button>
              </div>
            </div>
          )}
          {data.page && data.page.items.length === 0 && offset > 0 && (
            <button className={styles.secondary} onClick={() => setOffset(0)}>
              Return to first page
            </button>
          )}
        </section>
        <section className={styles.panel} id="create-workspace">
          <h2>Create workspace</h2>
          <p>You will become the administrator of the workspace you create.</p>
          <form className={styles.form} onSubmit={submit}>
            {error && <Notice error>{error}</Notice>}
            <div className={styles.field}>
              <label htmlFor="workspace-name">Workspace name</label>
              <input
                id="workspace-name"
                required
                maxLength={150}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Product team"
              />
            </div>
            <div className={styles.field}>
              <label htmlFor="workspace-description">
                Description (optional)
              </label>
              <textarea
                id="workspace-description"
                maxLength={4000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="What will this workspace be used for?"
              />
            </div>
            <button className={styles.primary} type="submit" disabled={busy}>
              {busy ? "Creating…" : "Create workspace"}
            </button>
          </form>
        </section>
      </div>
    </>
  );
}
