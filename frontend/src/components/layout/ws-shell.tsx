"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Brand, Loading, Notice, styles } from "../ui/ws-ui";
import { useAuth } from "../../features/auth/ws-auth-provider";
import { errorMessage } from "../../lib/ws-session";
import { WorkspaceQueryScope } from "./ws-query-scope";

export function ProtectedShell({ children }: { children: ReactNode }) {
  const { client, state } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (state.status === "guest") router.replace("/login");
  }, [state.status, router]);

  async function logout() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await client.logout();
      router.replace("/login");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (state.status === "loading" || state.status === "guest")
    return (
      <div className={styles.center}>
        <Loading label="Checking your session…" />
      </div>
    );
  if (state.status === "unavailable")
    return (
      <main className={styles.center}>
        <section className={styles.panel}>
          <h2>Session unavailable</h2>
          <p>
            We could not connect to your session. Check the backend and try
            again.
          </p>
          <div className={styles.form}>
            <button
              className={styles.primary}
              onClick={() => {
                void client.refresh().catch(() => {});
              }}
            >
              Retry session
            </button>
            <Link className={styles.secondary} href="/login">
              Go to sign in
            </Link>
          </div>
        </section>
      </main>
    );

  return (
    <div className={styles.shell}>
      <aside className={styles.sidebar}>
        <Brand />
        <nav className={styles.nav} aria-label="Main navigation">
          <Link
            href="/dashboard"
            aria-current={pathname === "/dashboard" ? "page" : undefined}
          >
            <span className={styles.navGlyph} aria-hidden="true">
              ▦
            </span>
            Dashboard
          </Link>
          <Link
            href="/workspaces"
            aria-current={
              pathname.startsWith("/workspaces") ? "page" : undefined
            }
          >
            <span className={styles.navGlyph} aria-hidden="true">
              ▣
            </span>
            Workspaces
          </Link>
        </nav>
        <div className={styles.sidebarFoot}>
          <Link href="/status">System status ↗</Link>
        </div>
      </aside>
      <div className={styles.main}>
        <header className={styles.topbar}>
          <span className={styles.topbarTitle}>
            {pathname.startsWith("/workspaces") ? "Workspaces" : "Dashboard"}
          </span>
          <div className={styles.profile}>
            <span className={styles.avatar} aria-hidden="true">
              {state.user.full_name.charAt(0).toUpperCase()}
            </span>
            <div className={styles.profileInfo}>
              <b>{state.user.full_name}</b>
              <small>{state.user.email}</small>
            </div>
            <button
              className={styles.secondary}
              disabled={busy}
              onClick={logout}
            >
              {busy ? "Signing out…" : "Sign out"}
            </button>
          </div>
        </header>
        {error && (
          <div className={styles.logoutError}>
            <Notice error>{error} Sign-out has not been confirmed.</Notice>
          </div>
        )}
        <main className={styles.content}>
          <WorkspaceQueryScope key={state.user.id} userId={state.user.id}>
            {children}
          </WorkspaceQueryScope>
        </main>
      </div>
    </div>
  );
}
