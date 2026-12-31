"use client";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { Button, Card, Input, Select, formatDate, styles } from "@/components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { errorMessage, type RequestOptions } from "@/lib/ws-session";
import { State, useData } from "./overview";
type Person = {
  id: string;
  email: string;
  full_name: string;
  role: string;
  legacy_limits: boolean;
  expires_at: string;
};
export function useAction() {
  const { client } = useAuth(),
    cache = useQueryClient(),
    [msg, set] = useState(""),
    [busy, pending] = useState(false);
  async function send(
    path: string,
    options: RequestOptions,
    success?: (result: { token?: string; workspace_id?: string }) => void,
  ) {
    if (busy) return;
    pending(true);
    set("");
    try {
      const result = await client.request<{ token?: string; workspace_id?: string }>(
        path,
        options,
      );
      await cache.invalidateQueries();
      set("Saved");
      success?.(result);
    } catch (e) {
      set(errorMessage(e));
    } finally {
      pending(false);
    }
  }
  return { send, busy, msg };
}
export function AcceptInvite() {
  const { busy, msg, send } = useAction(),
    router = useRouter();
  return (
    <details>
      <summary className={styles.textLink}>Accept invitation</summary>
      <form
        className={styles.form}
        onSubmit={(e) => {
          e.preventDefault();
          void send(
            "/invitations/accept",
            { method: "POST", body: Object.fromEntries(new FormData(e.currentTarget)) },
            (r) => router.push("/workspaces/" + r.workspace_id),
          );
        }}
      >
        <label>
          Invitation code
          <Input type="password" name="token" required autoComplete="off" />
        </label>
        <Button disabled={busy}>Join workspace</Button>
        <output>{msg}</output>
      </form>
    </details>
  );
}
function Role({ initial = "VIEWER" }: { initial?: string }) {
  return (
    <Select aria-label="Role" name="role" defaultValue={initial}>
      {["ADMIN", "EDITOR", "VIEWER"].map((r) => (
        <option key={r}>{r}</option>
      ))}
    </Select>
  );
}
export function Members({ wid }: { wid: string }) {
  const base = "/workspaces/" + wid,
    query = useData<{ admin: boolean; members: Person[]; pending: Person[] }>(
      base + "/team",
    ),
    { send, msg, busy } = useAction(),
    [code, setCode] = useState("");
  const data = query.data;
  if (!data || query.error) return <State query={query} />;
  return (
    <div className="productStack">
      <h1 className="text-3xl">Members</h1>
      <output>{msg}</output>
      {data.admin && (
        <Card>
          <h2>Invite by email</h2>
          <form
            className="productActions"
            onSubmit={(e) => {
              e.preventDefault();
              setCode("");
              void send(
                base + "/invitations",
                {
                  method: "POST",
                  body: Object.fromEntries(new FormData(e.currentTarget)),
                },
                (r) => setCode(r.token ?? ""),
              );
            }}
          >
            <label>
              Email address
              <Input required type="email" name="email" />
            </label>
            <Role />
            <Button disabled={busy}>Create invitation</Button>
          </form>
          {code && (
            <p>
              Share this single-use code privately. It expires in 72 hours. No email was
              sent. <code>{code}</code>
            </p>
          )}
          {data.pending.map((i) => (
            <div className="productRow" key={i.id}>
              {i.email} · {i.role} · expires {formatDate(i.expires_at)}
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => {
                  setCode("");
                  void send(base + "/invitations/" + i.id, { method: "DELETE" });
                }}
              >
                Revoke
              </Button>
            </div>
          ))}
        </Card>
      )}
      <Card>
        <h2>Team · {data.members.length}</h2>
        {data.members.map((m) => (
          <div className="productRow flex-wrap" key={m.id}>
            <div>
              <b>{m.full_name}</b>
              <p>
                {m.email} {m.role} {m.legacy_limits && "· Document writes restricted"}
              </p>
            </div>
            {data.admin && (
              <form
                className="productActions"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (
                    confirm(
                      "Apply this role to " +
                        m.full_name +
                        "? Editor grants document management.",
                    )
                  )
                    void send(base + "/members/" + m.id, {
                      method: "PATCH",
                      body: Object.fromEntries(new FormData(e.currentTarget)),
                    });
                }}
              >
                <Role initial={m.role} />
                <Button disabled={busy}>Apply role</Button>
                <Button
                  type="button"
                  variant="secondary"
                  disabled={busy}
                  onClick={() => {
                    if (confirm("Remove " + m.full_name + "?"))
                      void send(base + "/members/" + m.id, { method: "DELETE" });
                  }}
                >
                  Remove
                </Button>
              </form>
            )}
          </div>
        ))}
      </Card>
    </div>
  );
}
