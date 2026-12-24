"use client";

import Link from "next/link";
import { styles } from "../../../../components/ui/ws-ui";
import { useAuth } from "../../../../features/auth/ws-auth-provider";
import {
  useWorkspacePage,
  WorkspaceListState,
} from "../../../../features/workspaces/ws-workspace-ui";

export default function DashboardPage() {
  const { state } = useAuth();
  const data = useWorkspacePage(0, 5);
  return (
    <>
      <div className={styles.pageHeader}>
        <div>
          <h1>
            Welcome{state.user ? `, ${state.user.full_name.split(" ")[0]}` : ""}
          </h1>
          <p>Access your team workspaces and manage your knowledge.</p>
        </div>
        <Link href="/workspaces" className={styles.primary}>
          + Create workspace
        </Link>
      </div>
      <div className={styles.overview}>
        <section className={styles.stat}>
          <span>Accessible workspaces</span>
          <strong>{data.page?.total ?? "—"}</strong>
          <small>Workspaces you belong to</small>
        </section>
        <section className={styles.stat}>
          <span>Account</span>
          <strong>{state.user?.is_active ? "Active" : "—"}</strong>
          <small>Authenticated session</small>
        </section>
      </div>
      <section className={styles.panel}>
        <div className={styles.panelHead}>
          <h2>Your workspaces</h2>
          <Link href="/workspaces" className={styles.textLink}>
            View all →
          </Link>
        </div>
        <WorkspaceListState data={data} />
      </section>
    </>
  );
}
