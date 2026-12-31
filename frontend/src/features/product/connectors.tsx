"use client";
import { useState } from "react";
import { Button, Card, Input, Select, Textarea, styles } from "@/components/ui/ws-ui";
import { State, useData, useOverview } from "./overview";
import { useAction } from "./members";
type Source = {
  id: string;
  provider: string;
  remote_id: string;
  revision: string | null;
  scheduled: boolean;
  owned: boolean;
  status: string;
  failures: number;
  next_run: string;
  updated_at: string;
};
export function Connectors({ wid }: { wid: string }) {
  const overview = useOverview(wid),
    admin = overview.data?.spaces[0]?.role === "ADMIN";
  const path = "/workspaces/" + wid + "/connectors",
    query = useData<Source[]>(path, admin, 15000);
  const { send, busy, msg } = useAction(),
    [provider, change] = useState("drive");
  if (!overview.data || overview.error) return <State query={overview} />;
  if (admin && query.error)
    return (
      <Card>
        <State query={query} />
      </Card>
    );
  if (!admin)
    return <Card>Only workspace administrators can connect external sources.</Card>;
  return (
    <div className="productStack">
      <h1 className="text-3xl">Connectors</h1>
      <div className="productGrid">
        <Card>
          <h2>Publish a source</h2>
          <p>
            Only the selected file or page is imported. Workspace members can read its
            contents and retained versions.
          </p>
          <form
            className={styles.form}
            key={provider}
            autoComplete="off"
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget,
                values = new FormData(form);
              const credential = String(values.get("credential")).trim();
              form.reset();
              void send(path, {
                method: "POST",
                body: {
                  provider,
                  credential,
                  remote_id: String(values.get("remote_id")).trim(),
                  scheduled: values.has("scheduled"),
                  publish_to_workspace: values.has("publish"),
                },
              });
            }}
          >
            <label>
              Provider
              <Select
                aria-label="Provider"
                value={provider}
                onChange={(e) => change(e.target.value)}
              >
                <option value="drive">Google Drive</option>
                <option value="notion">Notion</option>
              </Select>
            </label>
            <p>
              {provider === "drive"
                ? "Share a file as Viewer with a dedicated service account. Use a supported file or Google Doc."
                : "Grant a read-only internal integration access to this page. Linked pages stay separate."}
            </p>
            <label>
              {provider === "drive" ? "Drive file ID" : "Notion page ID"}
              <Input name="remote_id" required maxLength={160} />
            </label>
            <label>
              {provider === "drive"
                ? "Service account JSON"
                : "Internal integration token"}
              <Textarea
                name="credential"
                required
                autoComplete="off"
                maxLength={10000}
                className="w-full rounded-lg border p-3"
              />
            </label>
            <label>
              <input type="checkbox" name="scheduled" /> Check hourly for changes
            </label>
            <label>
              <input type="checkbox" name="publish" required /> I authorize sharing this
              source with the entire workspace
            </label>
            <Button disabled={busy}>Queue import</Button>
          </form>
        </Card>
        <Card>
          <h2>Workspace sources</h2>
          <output>{msg}</output>
          <State query={query} />
          {!query.error && query.data?.length === 0 && <p>No connected sources.</p>}
          {!query.error &&
            query.data?.map((s) => (
              <div key={s.id} className="border-b py-4">
                <b>
                  {s.provider === "drive" ? "Google Drive" : "Notion"} · {s.status}
                </b>
                <p className="break-all">{s.remote_id}</p>
                <p>
                  Revision {s.revision ?? "pending"} · {s.failures} failures
                </p>
                <small>
                  {new Date(s.updated_at).toLocaleString()} ·{" "}
                  {s.scheduled ? "Hourly" : "Manual"}
                </small>
                {s.status === "SUBMITTED" && (
                  <p>Submitted for indexing. Check Documents for processing status.</p>
                )}
                <div className="productActions">
                  {s.owned && (
                    <Button
                      disabled={
                        busy || ["SYNCING", "QUEUED", "RETRY"].includes(s.status)
                      }
                      onClick={() =>
                        send(path + "/" + s.id + "/sync", { method: "POST" })
                      }
                    >
                      Sync now
                    </Button>
                  )}
                  <Button
                    disabled={busy}
                    variant="secondary"
                    onClick={() => {
                      if (
                        confirm(
                          "Disconnect and remove the saved credential? Imported documents remain until deleted. Revoke provider access separately.",
                        )
                      )
                        void send(path + "/" + s.id, { method: "DELETE" });
                    }}
                  >
                    Disconnect
                  </Button>
                </div>
              </div>
            ))}
        </Card>
      </div>
    </div>
  );
}
