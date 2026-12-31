"use client";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, useRef, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "../auth/ws-auth-provider";
import { errorMessage } from "@/lib/ws-session";
import {
  Badge,
  Button,
  Card,
  Icon,
  Input,
  Loading,
  Notice,
  Select,
  Textarea,
  styles,
  formatDate,
} from "@/components/ui/ws-ui";
export type Space = {
  id: string;
  name: string;
  role: string;
  legacy_limits: boolean;
  description: string | null;
};
type Item = {
  id: string;
  workspace_id: string;
  name: string;
  title: string;
  status: string | null;
  created_at: string;
};
type Overview = {
  spaces: Space[];
  counts: { members: number; conversations: number; approvals: number };
  docs: { status: string; n: number }[];
  runs: { status: string; n: number }[];
  recent: Record<string, Item[]>;
};
export function useData<T>(
  url: string,
  enabled = true,
  interval: number | false = false,
) {
  const { client, state } = useAuth();
  return useQuery({
    queryKey: ["product", state.user?.id, url],
    queryFn: ({ signal }) => client.request<T>(url, { signal }),
    enabled: enabled && !!state.user,
    refetchOnMount: "always",
    refetchInterval: interval,
  });
}
export const useOverview = (wid = "", q = "") =>
  useData<Overview>(
    "/overview?q=" +
      encodeURIComponent(q) +
      (wid ? "&wid=" + encodeURIComponent(wid) : ""),
  );
export function State({
  query,
}: {
  query: { isPending: boolean; error: unknown; refetch: () => unknown };
}) {
  return query.error ? (
    <>
      <Notice error>{errorMessage(query.error)}</Notice>
      <Button variant="secondary" onClick={() => query.refetch()}>
        Try again
      </Button>
    </>
  ) : query.isPending ? (
    <Loading />
  ) : null;
}
const labels: Record<string, string> = {
  chat: "Conversations",
  documents: "Documents",
  workflows: "Workflow executions",
  audit: "Activity",
};
function List({
  items,
  kind,
  close,
}: {
  items: Item[];
  kind: string;
  close?: () => void;
}) {
  return (
    <div>
      {items.length === 0 && <p>No {labels[kind].toLowerCase()} yet.</p>}
      {items.map((i) => (
        <Link
          className="productRow"
          key={i.id}
          onClick={close}
          href={"/workspaces/" + i.workspace_id + "/" + kind + "?item=" + i.id}
        >
          <div className="min-w-0">
            <b className="block truncate">{i.title.replaceAll("_", " ")}</b>
            <small>
              {i.name} · {formatDate(i.created_at)}
            </small>
          </div>
          {i.status && <Badge status={i.status} />}
        </Link>
      ))}
    </div>
  );
}
export function Toolbar({ wid }: { wid?: string }) {
  const router = useRouter(),
    [q, setQ] = useState(""),
    [mode, setMode] = useState(""),
    dialog = useRef<HTMLDialogElement>(null);
  const query = useOverview("", q),
    data = query.data;
  function show(value: string) {
    setQ("");
    setMode(value);
    dialog.current?.showModal();
  }
  const close = () => dialog.current?.close();
  return (
    <div className="toolbar">
      <select
        aria-label="Switch workspace"
        value={wid || ""}
        onChange={(e) => router.push("/workspaces/" + e.target.value)}
      >
        <option value="" disabled>
          Switch workspace
        </option>
        {data?.spaces.map((s) => (
          <option key={s.id} value={s.id}>
            {s.name}
          </option>
        ))}
      </select>
      <button onClick={() => show("Search")} aria-label="Global search">
        <svg
          width="17"
          height="17"
          viewBox="0 0 20 20"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        >
          <circle cx="8" cy="8" r="6" />
          <path d="m13 13 6 6" />
        </svg>
      </button>
      <button aria-label="Notifications" onClick={() => show("Notifications")}>
        <Icon name="pulse" />
        {data?.counts.approvals || ""}
      </button>
      <dialog
        onClose={() => {
          setMode("");
          setQ("");
        }}
        ref={dialog}
        className="productDialog"
        aria-label={mode}
      >
        <div className={styles.panelHead}>
          <h2>{mode}</h2>
          <Button variant="secondary" onClick={close}>
            Close
          </Button>
        </div>
        {mode === "Search" && (
          <Input
            type="search"
            aria-label="Search titles"
            placeholder="Search workspace, file, chat or workflow titles"
            value={q}
            maxLength={100}
            onChange={(e) => setQ(e.target.value)}
          />
        )}
        <State query={query} />
        {mode &&
          data &&
          !query.error &&
          (mode === "Notifications" ? (
            <>
              <p>{data.counts.approvals} pending approvals</p>
              <List close={close} items={data.recent.audit} kind="audit" />
            </>
          ) : (
            <>
              {data.spaces
                .filter((s) => s.name.toLowerCase().includes(q.toLowerCase()))
                .map((s) => (
                  <Link
                    key={s.id}
                    onClick={close}
                    className="productRow"
                    href={"/workspaces/" + s.id}
                  >
                    {s.name}
                  </Link>
                ))}
              {["documents", "chat", "workflows"].map((k) => (
                <section key={k}>
                  <h3>{labels[k]}</h3>
                  <List close={close} kind={k} items={data.recent[k]} />
                </section>
              ))}
            </>
          ))}
      </dialog>
    </div>
  );
}
export function Grid({ children }: { children: ReactNode }) {
  return <div className="productGrid">{children}</div>;
}
export function Overview({ wid = "" }: { wid?: string }) {
  const { state } = useAuth(),
    query = useOverview(wid),
    team = useData<{ members: { id: string; full_name: string; role: string }[] }>(
      "/workspaces/" + wid + "/team",
      !!wid,
    ),
    [selected, setSelected] = useState("");
  const d = query.data;
  if (!d || query.error) return <State query={query} />;
  const space = d.spaces.find((s) => s.id === selected) ?? d.spaces[0],
    base = "/workspaces/" + space?.id;
  const n = (items: Overview["docs"], ...statuses: string[]) =>
    items.filter((i) => statuses.includes(i.status)).reduce((sum, i) => sum + i.n, 0);
  return (
    <div className="productStack">
      <div className={styles.pageHeader}>
        <div>
          <h1>
            {wid ? space?.name : "Welcome, " + state.user?.full_name.split(" ")[0]}
          </h1>
          <p>
            {wid ? space?.description : "Your work across all accessible workspaces"}
          </p>
        </div>
        {!wid ? (
          <Link className={styles.primary} href="/workspaces#create-workspace">
            + Create workspace
          </Link>
        ) : (
          <Link className={styles.secondary} href={base + "/settings"}>
            Workspace settings
          </Link>
        )}
      </div>
      {space ? (
        <>
          <div className="metrics">
            {[
              [
                wid ? "Members" : "Workspaces",
                wid ? d.counts.members : d.spaces.length,
              ],
              ["Indexed files", n(d.docs, "READY")],
              ["My chats", d.counts.conversations],
              ["Completed runs", n(d.runs, "COMPLETED")],
              ["Pending runs", n(d.runs, "PENDING", "RUNNING", "AWAITING_APPROVAL")],
              ["Approvals", d.counts.approvals],
            ].map(([label, value]) => (
              <Card key={label}>
                <small>{label}</small>
                <h2>{value}</h2>
              </Card>
            ))}
          </div>
          <Card>
            <div className="productActions">
              {!wid && (
                <Select
                  aria-label="Quick action workspace"
                  value={space.id}
                  onChange={(e) => setSelected(e.target.value)}
                >
                  {d.spaces.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </Select>
              )}
              {(
                [
                  [
                    "documents",
                    space.legacy_limits || space.role === "VIEWER"
                      ? "Documents"
                      : "Upload document",
                    "upload",
                  ],
                  ["chat", "Knowledge chat", "chat"],
                  ["workflows", "Agent workflows", "flow"],
                  ["approvals", "Approvals", "check"],
                  ["analytics", "Analytics", "pulse"],
                ] as const
              )
                .filter(([slug]) => slug !== "analytics" || space.role === "ADMIN")
                .map(([slug, label, icon]) => (
                  <Link
                    key={slug}
                    className={styles.secondary}
                    href={
                      slug === "analytics"
                        ? "/analytics?wid=" + space.id
                        : base + "/" + slug
                    }
                  >
                    <Icon name={icon} />
                    {label}
                  </Link>
                ))}
            </div>
          </Card>
          {wid && (
            <Card>
              <div className={styles.panelHead}>
                <h2>Workspace members</h2>
                <Link className={styles.textLink} href={base + "/members"}>
                  View team
                </Link>
              </div>
              <State query={team} />
              {!team.error && (
                <div className="productActions">
                  {team.data?.members.slice(0, 6).map((m) => (
                    <span key={m.id}>
                      {m.full_name} · {m.role}
                    </span>
                  ))}
                </div>
              )}
            </Card>
          )}
          <Grid>
            {Object.keys(labels).map((k) => (
              <Card key={k}>
                <h2>Recent {labels[k].toLowerCase()}</h2>
                {k === "documents" && (
                  <div className="productActions">
                    {d.docs.map((i) => (
                      <Badge key={i.status} status={i.status}>
                        {i.n} {i.status}
                      </Badge>
                    ))}
                  </div>
                )}
                <List kind={k} items={d.recent[k].slice(0, 5)} />
              </Card>
            ))}
          </Grid>
        </>
      ) : (
        <Card>
          <h2>No workspaces yet</h2>
          <p>Create a workspace or accept an invitation to get started.</p>
        </Card>
      )}
    </div>
  );
}
type AuditEvent = {
  id: string;
  created_at: string;
  action: string;
  actor: string | null;
  resource_type: string;
  resource_id: string | null;
};
export function Audit({ wid }: { wid: string }) {
  const [offset, setOffset] = useState(0);
  const selected = useSearchParams().get("item");
  const query = useData<AuditEvent[]>("/workspaces/" + wid + "/audit?offset=" + offset);
  return (
    <Card>
      <h2>Audit history</h2>
      <State query={query} />
      {query.data && !query.error && (
        <>
          {!query.data.length && <p>No activity yet.</p>}
          {query.data.slice(0, 20).map((event) => (
            <details
              key={event.id}
              open={event.id === selected}
              className="border-b py-3"
            >
              <summary>
                {event.action.replaceAll("_", " ")} ·{" "}
                {new Date(event.created_at).toLocaleString()}
              </summary>
              <p>
                {event.actor ?? "System"} · {event.resource_type}
              </p>
              <small className="break-all">{event.resource_id}</small>
            </details>
          ))}
          <div className="productActions mt-3">
            <Button
              disabled={!offset}
              variant="secondary"
              onClick={() => setOffset(offset - 20)}
            >
              Previous
            </Button>
            <Button
              disabled={query.data.length <= 20}
              variant="secondary"
              onClick={() => setOffset(offset + 20)}
            >
              Next
            </Button>
          </div>
        </>
      )}
    </Card>
  );
}
export function Settings({ wid }: { wid: string }) {
  const query = useOverview(wid),
    { client } = useAuth(),
    cache = useQueryClient(),
    [msg, setMsg] = useState("");
  const space = query.data?.spaces[0];
  if (!space || query.error) return <State query={query} />;
  return (
    <Card>
      <h2>Workspace settings</h2>
      <p>Your role · {space.role}</p>
      <form
        key={wid}
        className={styles.form}
        onSubmit={async (e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          try {
            await client.request("/workspaces/" + wid, {
              method: "PATCH",
              body: Object.fromEntries(form),
            });
            await cache.invalidateQueries();
            setMsg("Changes saved");
          } catch (err) {
            setMsg(errorMessage(err));
          }
        }}
      >
        <label>
          Workspace name
          <Input
            name="name"
            defaultValue={space.name}
            maxLength={150}
            required
            disabled={space.role !== "ADMIN"}
          />
        </label>
        <label>
          Description
          <Textarea
            defaultValue={space.description ?? ""}
            name="description"
            maxLength={4000}
            disabled={space.role !== "ADMIN"}
          />
        </label>
        {space.role === "ADMIN" && <Button>Save changes</Button>}
        <output>{msg}</output>
      </form>
    </Card>
  );
}
