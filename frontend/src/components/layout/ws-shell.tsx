"use client";

import { Toolbar } from "@/features/product/overview";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useRef, useEffect, useState, type ReactNode } from "react";
import { Icon, Brand, Loading, Notice, styles } from "../ui/ws-ui";
import { useAuth } from "../../features/auth/ws-auth-provider";
import { errorMessage } from "../../lib/ws-session";
import { WorkspaceQueryScope } from "./ws-query-scope";

export function ProtectedShell({ children }: { children: ReactNode }) {
  const { client, state } = useAuth();
  const router = useRouter();
  const drawer = useRef<HTMLDialogElement>(null);
  const pathname = usePathname();
  const [collapsed, collapse] = useState(false),
    [dark, theme] = useState(false);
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
          <p>We could not connect to your session. Check the backend and try again.</p>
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

  const base = pathname.match(/^\/workspaces\/[^/]+/)?.[0];
  const tools = [
    ["documents", "Documents", "file"],
    ["intelligence", "Search & compare", "layers"],
    ["connectors", "Connectors", "grid"],
    ["chat", "AI Assistant", "chat"],
    ["workflows", "Workflows", "flow"],
    ["studio", "Automation studio", "layers"],
    ["approvals", "Approvals", "check"],
    ["reports", "Reports", "file"],
    ["members", "Members", "layers"],
    ["audit", "Audit history", "pulse"],
    ["feedback", "Feedback", "chat"],
    ["settings", "Workspace settings", "grid"],
  ] as const;
  const tool = tools.find(([slug]) => pathname === base + "/" + slug);
  const navigation = (
    <>
      <Brand compact={collapsed} />
      <nav
        onClick={() => drawer.current?.close()}
        className={styles.nav}
        aria-label="Main navigation"
      >
        <Link
          aria-label="Dashboard"
          title="Dashboard"
          href="/dashboard"
          aria-current={pathname === "/dashboard" ? "page" : undefined}
        >
          <Icon name="grid" />
          Dashboard
        </Link>
        <Link
          aria-label="Workspaces"
          title="Workspaces"
          href="/workspaces"
          aria-current={
            pathname.startsWith("/workspaces") && !tool ? "page" : undefined
          }
        >
          <Icon name="layers" />
          Workspaces
        </Link>
        <Link
          aria-label="Analytics"
          title="Analytics"
          href="/analytics"
          aria-current={pathname === "/analytics" ? "page" : undefined}
        >
          <Icon name="pulse" />
          Analytics
        </Link>
        {base && (
          <>
            <small>Workspace tools</small>
            {tools.map(([slug, label, icon]) => (
              <Link
                key={slug}
                title={label}
                aria-label={label}
                href={base + "/" + slug}
                aria-current={pathname === base + "/" + slug ? "page" : undefined}
              >
                <Icon name={icon} />
                {label}
              </Link>
            ))}
          </>
        )}
      </nav>
      <div className={styles.sidebarFoot}>
        <Link href="/status">
          <Icon name="pulse" />
          System status ↗
        </Link>
        <details>
          <summary className={styles.profile}>
            <span className={styles.avatar} aria-hidden="true">
              {state.user.full_name
                .trim()
                .split(/\s+/)
                .slice(0, 2)
                .map((n) => n.charAt(0))
                .join("")
                .toUpperCase()}
            </span>
            <div className={styles.profileInfo}>
              <b>{state.user.full_name}</b>
              <small>{state.user.email}</small>
            </div>
          </summary>
          <button
            className={styles.secondary}
            disabled={busy}
            onClick={() => {
              drawer.current?.close();
              void logout();
            }}
          >
            <Icon name="logout" size={16} />
            {busy ? "Signing out…" : "Sign out"}
          </button>
        </details>
      </div>
    </>
  );
  return (
    <WorkspaceQueryScope key={state.user.id} userId={state.user.id}>
      <div className={styles.shell} data-dark={dark} data-compact={collapsed}>
        <aside className={styles.sidebar}>{navigation}</aside>
        <dialog
          className={styles.drawer}
          ref={drawer}
          aria-label="Navigation"
          onClick={(e) => {
            if (e.target === e.currentTarget) drawer.current?.close();
          }}
        >
          <div className={styles.sidebar}>
            <button
              aria-label="Close navigation"
              onClick={() => drawer.current?.close()}
            >
              <Icon name="close" />
            </button>
            {navigation}
          </div>
        </dialog>
        <div className={styles.main}>
          <header className={styles.topbar}>
            <button
              className="collapseNav"
              aria-label="Toggle sidebar"
              aria-expanded={!collapsed}
              onClick={() => collapse(!collapsed)}
            >
              <Icon name="menu" />
            </button>
            <button
              aria-label="Open navigation"
              onClick={() => drawer.current?.showModal()}
            >
              <Icon name="menu" />
            </button>
            {base ? (
              <>
                <Link href="/workspaces">Workspaces</Link> /{" "}
                <Link href={base}>Overview</Link>
                {tool && <span> / {tool[1]}</span>}
              </>
            ) : (
              <span>
                {pathname === "/analytics"
                  ? "Analytics"
                  : pathname === "/dashboard"
                    ? "Dashboard"
                    : "Workspaces"}
              </span>
            )}
            <Toolbar wid={base?.split("/")[2]} />
            <button
              className="theme"
              aria-label="Switch color theme"
              aria-pressed={dark}
              onClick={() => theme(!dark)}
            >
              {dark ? "☀" : "◐"}
            </button>
          </header>
          {error && (
            <div className={styles.logoutError}>
              <Notice error>{error} Sign-out has not been confirmed.</Notice>
            </div>
          )}
          <main className={styles.content} data-chat={tool?.[0] === "chat"}>
            {children}
          </main>
        </div>
      </div>
    </WorkspaceQueryScope>
  );
}
