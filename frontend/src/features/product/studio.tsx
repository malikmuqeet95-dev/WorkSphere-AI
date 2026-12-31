"use client";
import { useState } from "react";
import Link from "next/link";
import { Button, Card, Input, Select, Textarea, styles } from "@/components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { State, useData, useOverview } from "./overview";
import { labels, move, template, templates, type Plan, type Step } from "./blueprints";
import { locationLabel } from "./locator";
import { errorMessage } from "@/lib/ws-session";

type Row = {
  id: string;
  mine: boolean;
  created: string;
  due: string;
  status: string;
  data: {
    plan: Plan;
    number: number;
    provider: string;
    destination: string;
    tools?: string[];
    rule: { trigger: string; zone: string; instruction: string };
    trace?: {
      node: string;
      status: string;
      agent: string;
      ms: number;
      calls: number;
    }[];
    event: string;
    item: string;
    events?: { time: string; status: string; by: string }[];
    digest: string;
    action?: object;
    reference?: string;
    error?: string;
    failed_node?: string;
    usage?: {
      input_tokens: number;
      output_tokens: number;
      estimated_cost_usd: string | null;
    };
    output?: {
      text: string;
      report?: { title: string; summary: string };
      findings: {
        quote: string;
        source: {
          filename: string;
          source_label: string;
          document_id: string;
          source_locator: object;
        };
      }[];
    };
  };
};
type Home = Record<"run" | "version" | "channel" | "schedule" | "notice", Row[]>;
const methods = [
  "report_info",
  "document_metadata",
  "summarize_document",
  "search_knowledge",
];
const choices = [
  "Builder",
  "Versions",
  "Runs & approvals",
  "Schedules",
  "Notifications",
  "Connections",
];
export function Studio({ wid }: { wid: string }) {
  const root = "/workspaces/" + wid,
    path = root + "/studio",
    { client } = useAuth();
  const state = useData<Home>(path, true, 12000),
    overview = useOverview(wid),
    files = useData<{ id: string; filename: string; is_current: boolean }[]>(
      root + "/sources",
    );
  const [plan, set] = useState<Plan>(template(2)),
    [instruction, ask] = useState(templates[2][2]),
    [tab, show] = useState("Builder"),
    [version, choose] = useState(""),
    [msg, say] = useState(""),
    [busy, wait] = useState(false),
    [provider, change] = useState("slack"),
    [preview, display] = useState(""),
    [selected, pick] = useState(1),
    [when, time] = useState(""),
    [reply, respond] = useState(""),
    [method, tool] = useState("report_info"),
    [documentId, document] = useState(""),
    [ticket, num] = useState(1);
  const admin = overview.data?.spaces[0]?.role === "ADMIN";
  if (!state.data || state.error) return <State query={state} />;
  const data = state.data,
    channels = data.channel.filter((c) => c.status === "ACTIVE"),
    destinations = channels.filter((c) => c.data.provider !== "mcp"),
    published = data.version.filter((v) => v.mine && v.status === "PUBLISHED");
  const current = published.find((v) => v.id === version);
  async function send(route: string, body?: unknown, del = false) {
    if (busy) return;
    wait(true);
    say("");
    display("");
    try {
      const result = await client.request<{
        status?: string;
        steps?: string[];
        id?: string;
      }>(path + route, { method: del ? "DELETE" : "POST", body });
      if (route.endsWith("/read")) display(JSON.stringify(result, null, 2));
      say(
        result.steps
          ? "Preview only · " + result.steps.map((s) => labels[s]).join(" → ")
          : (result.status ?? "Saved"),
      );
      if (route === "/versions") show("Versions");
      if (route === "/runs") show("Runs & approvals");
      if (route.endsWith("/publish") && result.id) choose(result.id);
      await state.refetch();
    } catch (e) {
      say(errorMessage(e) + " Check the node order, selected sources and destination.");
    } finally {
      wait(false);
    }
  }
  function load(p: Plan) {
    set(p);
    pick(1);
    show("Builder");
    say("");
  }
  const node = plan.nodes[selected];
  function update(changes: Partial<Step>) {
    set({
      ...plan,
      nodes: plan.nodes.map((n, i) => (i === selected ? { ...n, ...changes } : n)),
    });
  }
  function reorder(i: number, j: number) {
    set({ ...plan, nodes: move(plan.nodes, i, j) });
    if (j > 0 && j < plan.nodes.length - 1) pick(j);
  }
  const input = (
    <label>
      Run instructions
      <Textarea
        className="w-full rounded-lg border p-3"
        maxLength={1600}
        value={instruction}
        onChange={(e) => ask(e.target.value)}
      />
    </label>
  );
  const versions = (
    <label>
      Published version
      <Select value={version} onChange={(e) => choose(e.target.value)}>
        <option value="">Choose a version</option>
        {published.map((v) => (
          <option key={v.id} value={v.id}>
            {v.data.plan.name} · v{v.data.number}
          </option>
        ))}
      </Select>
    </label>
  );
  return (
    <div className="productStack">
      <div>
        <h1 className="text-3xl">Automation studio</h1>
        <p>Build a workflow, inspect its evidence and review each proposed action.</p>
      </div>
      <div className="productActions">
        {choices.map((t) => (
          <Button
            key={t}
            variant={tab === t ? "primary" : "secondary"}
            onClick={() => {
              show(t);
              say("");
              display("");
            }}
          >
            {t}
            {t === "Runs & approvals" && data.run.some((r) => r.status === "PENDING")
              ? " · Pending"
              : ""}
          </Button>
        ))}
      </div>
      <output aria-live="polite">{busy ? "Working…" : msg}</output>
      {tab === "Builder" && (
        <>
          <Card>
            <div className="productActions">
              {templates.map(([title], i) => (
                <Button
                  key={title}
                  variant="secondary"
                  disabled={
                    i === 6 &&
                    !destinations.some((c) =>
                      ["email", "slack"].includes(c.data.provider),
                    )
                  }
                  onClick={() => {
                    load(template(i));
                    ask(templates[i][2]);
                  }}
                >
                  {title}
                </Button>
              ))}
            </div>
            <p>
              Weekly delivery requires email or Slack. Select two files for contract
              comparison.
            </p>
          </Card>
          <div className="grid gap-5 xl:grid-cols-2">
            <Card>
              <h2>Workflow canvas</h2>
              <p>Drag a step to reorder it, or use the arrow controls.</p>
              <div
                className="my-4 rounded-xl border p-4"
                style={{
                  backgroundImage: "radial-gradient(#8883 1px, transparent 1px)",
                  backgroundSize: "14px 14px",
                }}
              >
                {plan.nodes.map((n, i) => (
                  <div key={n.op}>
                    {i > 0 && (
                      <div className="ml-6 border-l pl-4 text-xs opacity-75">
                        {plan.nodes[i - 1].op === "condition"
                          ? "Match ↓  ·  No match → End"
                          : "↓"}
                      </div>
                    )}
                    <div
                      draggable={i > 0 && i < plan.nodes.length - 1}
                      onDragStart={(e) =>
                        e.dataTransfer.setData("text/plain", String(i))
                      }
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={(e) => {
                        e.preventDefault();
                        const from = Number(e.dataTransfer.getData("text/plain"));
                        if (Number.isInteger(from)) reorder(from, i);
                      }}
                      className={
                        "flex items-center gap-2 rounded-lg border p-3 " +
                        (selected === i ? "border-indigo-500 bg-indigo-500/10" : "")
                      }
                    >
                      <button
                        className="grow text-left font-semibold"
                        onClick={() => pick(i)}
                      >
                        {i + 1} · {labels[n.op]}
                      </button>
                      {i > 0 && i < plan.nodes.length - 1 && (
                        <>
                          <button
                            aria-label={"Move " + n.op + " up"}
                            onClick={() => reorder(i, i - 1)}
                          >
                            ↑
                          </button>
                          <button
                            aria-label={"Move " + n.op + " down"}
                            onClick={() => reorder(i, i + 1)}
                          >
                            ↓
                          </button>
                          <button
                            aria-label={"Remove " + n.op}
                            onClick={() => {
                              set({
                                ...plan,
                                nodes: plan.nodes.filter((_, j) => i !== j),
                              });
                              pick(0);
                            }}
                          >
                            ×
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                ))}
              </div>
              <label>
                Add step before End
                <Select
                  value=""
                  onChange={(e) => {
                    const nodes = plan.nodes.slice();
                    nodes.splice(-1, 0, { op: e.target.value });
                    set({ ...plan, nodes });
                    pick(nodes.length - 2);
                  }}
                >
                  <option value="">Choose a node</option>
                  {Object.entries(labels)
                    .filter(([op]) => !plan.nodes.some((n) => n.op === op))
                    .map(([op, title]) => (
                      <option key={op} value={op}>
                        {title}
                      </option>
                    ))}
                </Select>
              </label>
            </Card>
            <Card>
              <div className={styles.form}>
                <h2>Configure · {labels[node.op]}</h2>
                <label>
                  Workflow name
                  <Input
                    value={plan.name}
                    maxLength={200}
                    onChange={(e) => set({ ...plan, name: e.target.value })}
                  />
                </label>
                {[
                  "condition",
                  "internal",
                  "external",
                  "notification",
                  "search",
                ].includes(node.op) && (
                  <label>
                    Map input from
                    <Select
                      value={node.source ?? "previous"}
                      onChange={(e) =>
                        update({ source: e.target.value as Step["source"] })
                      }
                    >
                      <option value="previous">Previous output</option>
                      <option value="input">Run instructions</option>
                      <option value="report">Report summary</option>
                    </Select>
                  </label>
                )}
                {["condition", "report"].includes(node.op) && (
                  <label>
                    {node.op === "report"
                      ? "Report title"
                      : "Continue if input contains"}
                    <Input
                      value={node.text ?? ""}
                      onChange={(e) => update({ text: e.target.value || null })}
                    />
                  </label>
                )}
                <p>
                  Analysis uses a sample of each selected file. Without a selection,
                  connect a search step first.
                </p>
                <details>
                  <summary>Current documents · {plan.documents.length} / 4</summary>
                  {files.data
                    ?.filter((d) => d.is_current)
                    .map((d) => (
                      <label key={d.id} className="block">
                        <input
                          type="checkbox"
                          checked={plan.documents.includes(d.id)}
                          disabled={
                            plan.documents.length >= 4 && !plan.documents.includes(d.id)
                          }
                          onChange={(e) =>
                            set({
                              ...plan,
                              documents: e.target.checked
                                ? [...plan.documents, d.id]
                                : plan.documents.filter((id) => id !== d.id),
                            })
                          }
                        />{" "}
                        {d.filename}
                      </label>
                    ))}
                </details>
                <label>
                  <input
                    type="checkbox"
                    checked={!!plan.compare}
                    onChange={(e) => set({ ...plan, compare: e.target.checked })}
                  />{" "}
                  Compare two documents during analysis
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={plan.local}
                    onChange={(e) => set({ ...plan, local: e.target.checked })}
                  />{" "}
                  Use local Ollama for analysis
                </label>
                <label>
                  Approved destination
                  <Select
                    value={plan.channel ?? ""}
                    onChange={(e) => set({ ...plan, channel: e.target.value || null })}
                  >
                    <option value="">Internal only</option>
                    {destinations.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.data.provider} · {c.data.destination}
                      </option>
                    ))}
                  </Select>
                </label>
                <p>
                  Place Human approval immediately before the final action. Each
                  delivery needs a separate decision.
                </p>
                <Button
                  disabled={busy}
                  variant="secondary"
                  onClick={() => send("/preview", plan)}
                >
                  Validate & preview
                </Button>
                <Button disabled={busy} onClick={() => send("/versions", plan)}>
                  Save draft
                </Button>
              </div>
            </Card>
          </div>
        </>
      )}
      {tab === "Versions" && (
        <div className="productGrid">
          <Card>
            <h2>Version history</h2>
            {!data.version.length && <p>Save a draft in the builder first.</p>}
            {data.version.map((v) => (
              <div className="border-b py-4" key={v.id}>
                <b>
                  {v.data.plan.name} · v{v.data.number} · {v.status}
                </b>
                <p>{v.data.plan.nodes.map((n) => labels[n.op]).join(" → ")}</p>
                <details>
                  <summary>Version configuration</summary>
                  <pre className="break-all whitespace-pre-wrap">
                    {JSON.stringify(v.data.plan, null, 2)}
                  </pre>
                </details>
                <div className="productActions">
                  <Button variant="secondary" onClick={() => load(v.data.plan)}>
                    Edit a copy
                  </Button>
                  {admin && v.status === "DRAFT" && (
                    <Button
                      disabled={busy}
                      onClick={() => send("/versions/" + v.id + "/publish")}
                    >
                      Approve & publish
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </Card>
          <Card>
            <div className={styles.form}>
              <h2>Manual run</h2>
              {versions}
              {input}
              {current?.data.plan.channel && (
                <>
                  <label>
                    Calendar start · local time
                    <Input
                      type="datetime-local"
                      value={when}
                      onChange={(e) => time(e.target.value)}
                    />
                  </label>
                  <label>
                    Email reply · original Message-ID
                    <Input
                      value={reply}
                      placeholder="<id@example.org>"
                      onChange={(e) => respond(e.target.value)}
                    />
                  </label>
                </>
              )}
              <Button
                disabled={!current || busy || !instruction.trim()}
                onClick={() =>
                  send("/runs", {
                    version,
                    instruction,
                    key: crypto.randomUUID(),
                    start: when ? new Date(when).toISOString() : null,
                    reply: reply || null,
                  })
                }
              >
                Start run
              </Button>
            </div>
          </Card>
        </div>
      )}
      {tab === "Runs & approvals" && (
        <>
          {!data.run.length && <Card>No runs yet.</Card>}
          {data.run.map((r) => {
            const d = r.data,
              path = "/runs/" + r.id;
            return (
              <Card key={r.id}>
                <h2>
                  {d.plan?.name} · {r.status}
                </h2>
                <p>
                  {new Date(r.created).toLocaleString()} · {r.id}
                </p>
                {d.trace?.map((n) => (
                  <div
                    key={n.node}
                    className="flex flex-wrap justify-between gap-2 border-b py-2"
                  >
                    <b>{labels[n.node]}</b>
                    <span>
                      {n.agent} ·{" "}
                      {["PENDING", "DRAFT", "WAITING"].includes(n.status) &&
                      r.status !== "PENDING"
                        ? r.status
                        : n.status}{" "}
                      · {n.ms} ms · {n.calls} calls
                    </span>
                  </div>
                ))}
                {d.error && (
                  <p role="alert">
                    {d.failed_node} · {d.error}
                  </p>
                )}
                {d.usage && (
                  <p>
                    {d.usage.input_tokens} input · {d.usage.output_tokens} output tokens
                    · Estimated USD {d.usage.estimated_cost_usd ?? "unavailable"}
                  </p>
                )}
                {d.output && (
                  <div className="py-4">
                    <h3>{d.output.report?.title ?? "Result"}</h3>
                    <p className="whitespace-pre-wrap">
                      {d.output.report?.summary ?? d.output.text}
                    </p>
                    {d.output.findings.map((f) => (
                      <div key={f.source.source_label}>
                        <Link
                          className="underline"
                          href={root + "/documents?item=" + f.source.document_id}
                        >
                          [{f.source.source_label}] {f.source.filename} ·{" "}
                          {locationLabel(f.source.source_locator)}
                        </Link>
                        <blockquote>{f.quote}</blockquote>
                      </div>
                    ))}
                  </div>
                )}
                {d.action && (
                  <>
                    <h3>Exact proposal</h3>
                    <pre className="my-3 rounded-lg bg-slate-500/10 p-3 break-all whitespace-pre-wrap">
                      {JSON.stringify(d.action, null, 2)}
                    </pre>
                  </>
                )}
                {r.status === "UNCERTAIN" && (
                  <form
                    className={styles.form}
                    onSubmit={(e) => {
                      e.preventDefault();
                      void send(path + "/reconcile", {
                        digest: d.digest,
                        reference: new FormData(e.currentTarget).get("reference"),
                      });
                    }}
                  >
                    <p role="alert">
                      Delivery is unconfirmed. Check the provider using the proposal ID.
                      Verification never sends the action again.
                    </p>
                    {admin && d.digest && (
                      <>
                        <label>
                          Provider receipt ID
                          <Input name="reference" required maxLength={128} />
                        </label>
                        <Button disabled={busy} variant="secondary">
                          Verify receipt
                        </Button>
                      </>
                    )}
                  </form>
                )}
                {d.reference && <p>Receipt · {d.reference}</p>}
                <div className="productActions">
                  {admin &&
                    r.status === "PENDING" &&
                    d.digest &&
                    ["approve", "reject"].map((choice) => (
                      <Button
                        disabled={busy}
                        key={choice}
                        variant={choice === "approve" ? "primary" : "secondary"}
                        onClick={() => {
                          if (
                            confirm(
                              choice === "approve"
                                ? "Execute this exact action once?"
                                : "Reject this proposal?",
                            )
                          )
                            void send(path + "/decision", { choice, digest: d.digest });
                        }}
                      >
                        {choice === "approve" ? "Approve & execute" : "Reject"}
                      </Button>
                    ))}
                  {r.mine && ["QUEUED", "RUNNING", "PENDING"].includes(r.status) && (
                    <Button variant="secondary" onClick={() => send(path + "/cancel")}>
                      Cancel run
                    </Button>
                  )}
                  {r.status === "FAILED" && (
                    <Button onClick={() => send(path + "/retry")}>Queue retry</Button>
                  )}
                </div>
                <details>
                  <summary>Execution & approval history</summary>
                  {d.events?.map((e) => (
                    <p key={e.time}>
                      {new Date(e.time).toLocaleString()} · {e.status} · {e.by}
                    </p>
                  ))}
                </details>
              </Card>
            );
          })}
        </>
      )}
      {tab === "Schedules" && (
        <Card>
          <h2>Scheduled runs</h2>
          <form
            className={styles.form}
            onSubmit={(e) => {
              e.preventDefault();
              const values = new FormData(e.currentTarget);
              void send("/schedules", {
                version,
                instruction,
                trigger: values.get("trigger"),
                zone: values.get("zone"),
                hour: Number(values.get("hour")),
                weekday: Number(values.get("weekday")),
              });
            }}
          >
            {versions}
            {input}
            <label>
              Trigger
              <Select name="trigger">
                <option value="daily">Daily</option>
                <option value="weekly">Weekly</option>
                <option value="ingestion">Document ingested</option>
                <option value="event">Internal request created</option>
              </Select>
            </label>
            <label>
              Time zone
              <Input
                name="zone"
                defaultValue={Intl.DateTimeFormat().resolvedOptions().timeZone}
              />
            </label>
            <label>
              Hour (0–23)
              <Input name="hour" type="number" min="0" max="23" defaultValue="9" />
            </label>
            <label>
              Weekly day
              <Select name="weekday">
                {[
                  "Monday",
                  "Tuesday",
                  "Wednesday",
                  "Thursday",
                  "Friday",
                  "Saturday",
                  "Sunday",
                ].map((d, i) => (
                  <option key={d} value={i}>
                    {d}
                  </option>
                ))}
              </Select>
            </label>
            <Button disabled={busy || !current}>Enable schedule</Button>
          </form>
          {data.schedule.map((r) => (
            <div className="border-t py-4" key={r.id}>
              {r.data.rule.trigger} · {r.data.rule.zone} · {r.status}
              <p>{r.data.rule.instruction}</p>
              <p>Next check · {new Date(r.due).toLocaleString()}</p>
              <Button
                variant="secondary"
                onClick={() =>
                  send(
                    "/schedules/" +
                      r.id +
                      (r.status === "ENABLED" ? "/disable" : "/enable"),
                  )
                }
              >
                {r.status === "ENABLED" ? "Disable" : "Enable"}
              </Button>
            </div>
          ))}
        </Card>
      )}
      {tab === "Notifications" && (
        <Card>
          <h2>Notification center</h2>
          {!data.notice.length && <p>No recent events.</p>}
          {data.notice.map((n) => (
            <div className="border-b py-3" key={n.id}>
              <b>{n.data.event.replaceAll("_", " ")}</b> ·{" "}
              {new Date(n.created).toLocaleString()}
              <p>{n.data.item}</p>
            </div>
          ))}
        </Card>
      )}
      {tab === "Connections" &&
        (admin ? (
          <div className="productGrid">
            <Card>
              <h2>Authorize a destination</h2>
              <form
                className={styles.form}
                autoComplete="off"
                onSubmit={(e) => {
                  e.preventDefault();
                  const f = new FormData(e.currentTarget);
                  e.currentTarget.reset();
                  void send("/channels", {
                    provider,
                    destination: f.get("destination") ?? "configured",
                    sender: f.get("sender"),
                    credential: f.get("credential"),
                    tools: f.getAll("tools"),
                  });
                }}
              >
                <label>
                  Service
                  <Select value={provider} onChange={(e) => change(e.target.value)}>
                    {["slack", "ticket", "email", "calendar", "mcp"].map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </Select>
                </label>
                {provider === "mcp" ? (
                  <fieldset>
                    <legend>Deployment-pinned MCP server · read tools only</legend>
                    {methods.map((m) => (
                      <label className="block" key={m}>
                        <input type="checkbox" name="tools" value={m} /> {m}
                      </label>
                    ))}
                  </fieldset>
                ) : (
                  <label>
                    {
                      {
                        email: "Resend recipient",
                        ticket: "GitHub owner/repository",
                        slack: "Slack channel ID",
                        calendar: "Google Calendar ID",
                      }[provider]
                    }
                    <Input name="destination" required />
                  </label>
                )}
                {provider === "email" && (
                  <label>
                    Verified sender
                    <Input name="sender" type="email" required />
                  </label>
                )}
                <label>
                  Access token
                  <Input
                    type="password"
                    name="credential"
                    autoComplete="off"
                    required
                  />
                </label>
                <Button disabled={busy}>Save connection</Button>
              </form>
            </Card>
            <Card>
              <h2>Active connections</h2>
              {channels.map((c) => (
                <div key={c.id} className="border-b py-3">
                  <b>
                    {c.data.provider} · {c.data.destination}
                  </b>
                  {c.data.provider === "ticket" && (
                    <label>
                      Issue number
                      <Input
                        type="number"
                        value={ticket}
                        onChange={(e) => num(Number(e.target.value))}
                      />
                    </label>
                  )}
                  {["slack", "ticket", "mcp"].includes(c.data.provider) && (
                    <Button
                      variant="secondary"
                      onClick={() =>
                        send("/channels/" + c.id + "/read", { number: ticket })
                      }
                    >
                      {c.data.provider === "mcp"
                        ? "Discover capabilities"
                        : "Read status or messages"}
                    </Button>
                  )}
                  {c.data.provider === "mcp" && (
                    <>
                      <Select
                        aria-label="Read tool"
                        value={method}
                        onChange={(e) => tool(e.target.value)}
                      >
                        {methods.map((m) => (
                          <option key={m}>{m}</option>
                        ))}
                      </Select>
                      <Input
                        aria-label="Remote document ID"
                        placeholder="Document ID for metadata or summary"
                        value={documentId}
                        onChange={(e) => document(e.target.value)}
                      />
                      {input}
                      <Button
                        disabled={!c.data.tools?.includes(method)}
                        onClick={() =>
                          send("/channels/" + c.id + "/read", {
                            call: {
                              name: method,
                              arguments:
                                method === "report_info"
                                  ? {}
                                  : method === "search_knowledge"
                                    ? { query: instruction }
                                    : { document_id: documentId },
                            },
                          })
                        }
                      >
                        Invoke read tool
                      </Button>
                    </>
                  )}
                  <Button
                    variant="secondary"
                    onClick={() => send("/channels/" + c.id, undefined, true)}
                  >
                    Revoke
                  </Button>
                </div>
              ))}
              {preview && (
                <>
                  <h3>Untrusted provider response</h3>
                  <pre className="break-all whitespace-pre-wrap">{preview}</pre>
                </>
              )}
            </Card>
          </div>
        ) : (
          <Card>Administrator access required.</Card>
        ))}
    </div>
  );
}
