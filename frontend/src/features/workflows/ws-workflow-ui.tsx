"use client";

import { useOverview } from "../product/overview";
import { useSearchParams } from "next/navigation";
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Badge,
  Select,
  Input,
  Textarea,
  Icon,
  Notice,
  formatDate,
  styles,
  Loading,
} from "../../components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { errorMessage } from "../../lib/ws-session";
import { listDocuments } from "../documents/ws-documents";
import {
  canDecide,
  decide,
  getRun,
  listRequests,
  listRuns,
  startRun,
  workflowKeys,
  type Detail,
  type Intent,
  type Operation,
} from "./ws-workflow";
import css from "./ws-workflow.module.css";

const names: Record<Operation, string> = {
  auto: "AI-selected read-only tool",
  search_knowledge: "Knowledge search",
  summarize_document: "Document summary",
  generate_report: "Business report",
  prepare_internal_request: "Internal request",
};
const text = (x: unknown) => (typeof x === "string" ? x : "");
const objects = (x: unknown): Record<string, unknown>[] =>
  Array.isArray(x)
    ? x.filter((v) => v && typeof v === "object" && !Array.isArray(v))
    : [];
const section = (x: unknown) =>
  x && typeof x === "object" && "text" in x ? text(x.text) : "";

function Output({ detail }: { detail: Detail }) {
  if (detail.sources_stale)
    return (
      <Notice error>
        Sources have changed. The previous result is no longer available. Run the
        workflow again.
      </Notice>
    );
  const output = detail.output;
  if (!output) return null;
  const r = output.result;
  return (
    <div className={css.result}>
      <h3>Result</h3>
      {output.tool === "search_knowledge" && (
        <>
          {objects(r.items).length === 0 && <p>No matching documents.</p>}
          {objects(r.items).map((hit, i) => (
            <div className={css.request} key={i}>
              <strong>{text(hit.filename)}</strong>
              <p>{text(hit.text)}</p>
            </div>
          ))}
        </>
      )}
      {output.tool === "summarize_document" && (
        <>
          <p>{text(r.summary)}</p>
          <small>
            Selected {String(r.selected_chunks)} of {String(r.total_chunks)} chunks
            {r.complete_document
              ? " · Complete source coverage"
              : " · Partial source coverage"}
          </small>
        </>
      )}
      {output.tool === "generate_report" && (
        <>
          <h3>{text(r.title)}</h3>
          <strong>Executive summary</strong>
          <p>{section(r.executive_summary)}</p>
          {!!objects(r.findings).length && (
            <>
              <strong>Findings</strong>
              <ul>
                {objects(r.findings).map((s, i) => (
                  <li key={i}>{text(s.text)}</li>
                ))}
              </ul>
            </>
          )}
          {!!objects(r.recommendations).length && (
            <>
              <strong>Recommendations</strong>
              <ul>
                {objects(r.recommendations).map((s, i) => (
                  <li key={i}>{text(s.text)}</li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
      {output.tool === "create_internal_request" && (
        <p>
          Internal request created. Reference: <code>{text(r.request_id)}</code>
        </p>
      )}
      {!!objects(r.sources).length && (
        <>
          <strong>Sources</strong>
          <ul>
            {objects(r.sources).map((s, i) => (
              <li key={i}>
                <code>[{text(s.source_label)}]</code> {text(s.filename)}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

export function WorkflowWorkspace({ wid, uid }: { wid: string; uid: string }) {
  const { client } = useAuth();
  const cache = useQueryClient();
  const [operation, setOperation] = useState<Operation>("search_knowledge");
  const [instruction, setInstruction] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [document, setDocument] = useState("");
  const [cloud, setCloud] = useState(false);
  const scope = useOverview(wid);
  const role = scope.error ? undefined : scope.data?.spaces[0]?.role;
  const params = useSearchParams();
  const [rid, setRid] = useState(params.get("item") ?? "");
  const [filter, setFilter] = useState("");
  const [oldest, toggle] = useState(false);
  const [offset, setOffset] = useState(0);
  const [requestOffset, setRequestOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState("");
  const lock = useRef(false);
  const attempt = useRef<{ key: string; payload: string } | null>(null);
  const draft = operation === "prepare_internal_request";
  const runs = useQuery({
    queryKey: workflowKeys.runs(uid, wid, offset),
    queryFn: ({ signal }) => listRuns(client, wid, uid, offset, signal),
  });
  const detail = useQuery({
    queryKey: workflowKeys.detail(uid, wid, rid),
    queryFn: ({ signal }) => getRun(client, wid, uid, rid, signal),
    enabled: !!rid,
    refetchInterval: (q) => (q.state.data?.status === "RUNNING" ? 3000 : false),
  });
  const requests = useQuery({
    queryKey: workflowKeys.requests(uid, wid, requestOffset),
    queryFn: ({ signal }) => listRequests(client, wid, requestOffset, signal),
  });
  const docs = useQuery({
    queryKey: ["workflow-documents", uid, wid],
    enabled: operation === "summarize_document",
    queryFn: ({ signal }) => listDocuments(client, wid, 0, 100, signal),
  });
  const refresh = async () => {
    await Promise.all([
      cache.invalidateQueries({ queryKey: ["agent-runs", uid, wid] }),
      cache.invalidateQueries({ queryKey: ["agent-run", uid, wid] }),
      cache.invalidateQueries({ queryKey: ["internal-requests", uid, wid] }),
    ]);
  };
  const valid = draft
    ? !!title.trim() && !!description.trim()
    : !!instruction.trim() && (operation !== "summarize_document" || !!document);
  const start = async () => {
    if (!valid || lock.current || client.getSnapshot().user?.id !== uid) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setConfirm("");
    const input: Intent = draft
      ? {
          operation,
          instruction: "Prepare an internal request for human approval.",
          allow_cloud: false,
          request: { title: title.trim(), description: description.trim() },
        }
      : {
          operation,
          instruction: instruction.trim(),
          allow_cloud: cloud,
          ...(operation === "summarize_document" ? { document_id: document } : {}),
          ...(operation === "generate_report" && title.trim()
            ? { title: title.trim() }
            : {}),
        };
    const payload = JSON.stringify(input);
    if (attempt.current?.payload !== payload)
      attempt.current = { key: crypto.randomUUID(), payload };
    try {
      const receipt = await startRun(client, wid, input, attempt.current.key);
      if (client.getSnapshot().user?.id === uid) {
        setRid(receipt.run_id);
        setOffset(0);
        attempt.current = null;
        await refresh();
      }
    } catch (e) {
      if (client.getSnapshot().user?.id === uid)
        setError(
          errorMessage(e) +
            " Refresh history; resubmitting the same input in this view reuses its key.",
        );
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };
  const decision = async (choice: "APPROVE" | "REJECT") => {
    if (
      lock.current ||
      !detail.data ||
      client.getSnapshot().user?.id !== uid ||
      confirm !== detail.data.approval?.action_sha256 ||
      !canDecide(detail.data, uid, wid)
    )
      return;
    lock.current = true;
    setBusy(true);
    setError("");
    setConfirm("");
    try {
      await decide(client, wid, uid, detail.data, choice);
    } catch (e) {
      if (client.getSnapshot().user?.id === uid) setError(errorMessage(e));
    } finally {
      if (client.getSnapshot().user?.id === uid) await refresh();
      lock.current = false;
      setBusy(false);
    }
  };
  const d = detail.isError ? undefined : detail.data;
  return (
    <div className={css.stack}>
      <div className={css.grid}>
        <div className={css.stack}>
          <section className={styles.panel}>
            <h2>New workflow</h2>
            {!role || role === "VIEWER" ? (
              <p>Editor access required to run workflows.</p>
            ) : (
              <form
                className={css.form}
                onSubmit={(e) => {
                  e.preventDefault();
                  void start();
                }}
              >
                <label>
                  Task
                  <Select
                    value={operation}
                    disabled={busy}
                    onChange={(e) => {
                      setOperation(e.target.value as Operation);
                      setCloud(false);
                      setTitle("");
                    }}
                  >
                    {Object.entries(names).map(([value, name]) => (
                      <option key={value} value={value}>
                        {name}
                      </option>
                    ))}
                  </Select>
                </label>
                {!draft && (
                  <label>
                    Instruction
                    <Textarea
                      rows={4}
                      maxLength={1600}
                      required
                      value={instruction}
                      onChange={(e) => setInstruction(e.target.value)}
                      disabled={busy}
                    />
                  </label>
                )}
                {operation === "summarize_document" && (
                  <label>
                    Ready document
                    <Select
                      required
                      value={document}
                      disabled={busy || docs.isPending}
                      onChange={(e) => setDocument(e.target.value)}
                    >
                      <option value="">Select a document</option>
                      {docs.data?.items
                        .filter((d) => d.status === "READY")
                        .map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.filename}
                          </option>
                        ))}
                    </Select>
                    {docs.isError && <small>Could not load documents.</small>}
                  </label>
                )}
                {(draft || operation === "generate_report") && (
                  <label>
                    Title
                    <Input
                      maxLength={200}
                      required={draft}
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      disabled={busy}
                    />
                  </label>
                )}
                {draft && (
                  <label>
                    Description
                    <Textarea
                      required
                      rows={5}
                      maxLength={1600}
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                      disabled={busy}
                    />
                  </label>
                )}
                {!draft && operation !== "search_knowledge" && (
                  <label className={css.check}>
                    <Input
                      type="checkbox"
                      checked={cloud}
                      onChange={(e) => setCloud(e.target.checked)}
                      disabled={busy}
                    />
                    Allow the configured cloud provider to receive this instruction and
                    selected approved evidence.
                  </label>
                )}
                <button className={styles.primary} disabled={!valid || busy}>
                  {busy ? "Working…" : draft ? "Prepare for approval" : "Run workflow"}
                </button>
              </form>
            )}
          </section>
          <section className={styles.panel}>
            <div className={styles.panelHead}>
              <h2>Execution history</h2>
              <button
                className={styles.secondary}
                onClick={() => void refresh()}
                disabled={busy}
              >
                Refresh
              </button>
            </div>
            {runs.isPending && <Loading label="Loading runs…" />}
            {runs.isError && <Notice error>{errorMessage(runs.error)}</Notice>}
            <input
              aria-label="Filter executions"
              className={styles.control}
              placeholder="Filter page by task or status"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            <button onClick={() => toggle(!oldest)} className={styles.textLink}>
              {oldest ? "Oldest first" : "Newest first"}
            </button>
            <div className={css.history}>
              {runs.data?.items
                .filter((r) =>
                  (names[r.operation] + " " + r.status)
                    .toLowerCase()
                    .includes(filter.toLowerCase()),
                )
                .sort(
                  (a, b) =>
                    (oldest ? 1 : -1) * a.created_at.localeCompare(b.created_at),
                )
                .map((r) => (
                  <button
                    key={r.id}
                    aria-pressed={r.id === rid}
                    disabled={busy}
                    onClick={() => {
                      setRid(r.id);
                      setConfirm("");
                    }}
                  >
                    <strong>{names[r.operation] ?? r.operation}</strong>
                    <small>{formatDate(r.created_at)}</small>
                    <Badge status={r.status} />
                  </button>
                ))}
            </div>
            {!runs.data?.items.length && !runs.isPending && !runs.isError && (
              <p>No saved runs.</p>
            )}
            <div className={css.actions}>
              <button
                className={styles.secondary}
                disabled={offset === 0 || busy}
                onClick={() => setOffset((o) => Math.max(0, o - 20))}
              >
                Previous
              </button>
              <button
                className={styles.secondary}
                disabled={!runs.data || offset + 20 >= runs.data.total || busy}
                onClick={() => setOffset((o) => o + 20)}
              >
                Next
              </button>
            </div>
          </section>
        </div>
        <section className={styles.panel}>
          <h2>Execution detail</h2>
          {error && <Notice error>{error}</Notice>}
          {!rid && (
            <div className={css.muted}>
              <Icon name="flow" size={32} />
              <p>Start a workflow or select a saved run.</p>
            </div>
          )}
          {rid && detail.isPending && <Loading label="Loading execution…" />}
          {detail.isError && <Notice error>{errorMessage(detail.error)}</Notice>}
          {d && (
            <div className={css.stack}>
              <div className={css.actions}>
                <Badge status={d.status} />
                <small>
                  {d.tool_calls} tool calls · {d.graph_steps} graph steps
                </small>
              </div>
              <p>{d.input.instruction}</p>
              {d.error_code && (
                <Notice error>
                  Workflow failed: {d.error_code}. Check provider configuration or retry
                  with a new run.
                </Notice>
              )}
              {d.approval && (
                <section className={css.preview} data-status={d.approval.status}>
                  <strong>Internal request — {d.approval.status.toLowerCase()}</strong>
                  <h3>{d.approval.action.draft.title}</h3>
                  <p>{d.approval.action.draft.description}</p>
                  <small>
                    Expires: {new Date(d.approval.expires_at).toLocaleString()}
                  </small>
                  {role === "ADMIN" && canDecide(d, uid, wid) && (
                    <>
                      <p>
                        Approval creates this exact request, visible to workspace
                        members. Rejection creates nothing.
                      </p>
                      {confirm !== d.approval.action_sha256 ? (
                        <button
                          className={styles.secondary}
                          disabled={busy}
                          onClick={() => setConfirm(d.approval!.action_sha256)}
                        >
                          Review decision
                        </button>
                      ) : (
                        <div className={css.actions}>
                          <button
                            className={styles.primary}
                            disabled={busy}
                            onClick={() => void decision("APPROVE")}
                          >
                            Approve and create
                          </button>
                          <button
                            className={styles.secondary}
                            disabled={busy}
                            onClick={() => void decision("REJECT")}
                          >
                            Reject
                          </button>
                          <button
                            className={styles.secondary}
                            disabled={busy}
                            onClick={() => setConfirm("")}
                          >
                            Cancel
                          </button>
                        </div>
                      )}
                    </>
                  )}
                  {d.approval.decision_reason && (
                    <small>Decision reason: {d.approval.decision_reason}</small>
                  )}
                </section>
              )}
              <Output detail={d} />
              <div>
                <h3>Audit history</h3>
                <ol className={css.audit}>
                  {d.audit.map((e, i) => (
                    <li key={i}>
                      {e.action.replaceAll("_", " ")}{" "}
                      <small>{new Date(e.created_at).toLocaleString()}</small>
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          )}
        </section>
      </div>
      <section className={styles.panel}>
        <h2>Internal requests</h2>
        {requests.isPending && <Loading label="Loading internal requests…" />}
        {requests.isError && <Notice error>{errorMessage(requests.error)}</Notice>}
        {requests.data?.items.map((r) => (
          <article className={css.request} key={r.id}>
            <div className={css.actions}>
              <h3>{r.title}</h3>
              <Badge status={r.status} />
            </div>
            <p>{r.description}</p>
            <small>
              {formatDate(r.created_at)} · <code>{r.id}</code>
            </small>
          </article>
        ))}
        {!requests.data?.items.length && !requests.isPending && !requests.isError && (
          <p>No internal requests created yet.</p>
        )}
        <div className={css.actions}>
          <button
            className={styles.secondary}
            disabled={requestOffset === 0}
            onClick={() => setRequestOffset((o) => Math.max(0, o - 20))}
          >
            Previous
          </button>
          <button
            className={styles.secondary}
            disabled={!requests.data || requestOffset + 20 >= requests.data.total}
            onClick={() => setRequestOffset((o) => o + 20)}
          >
            Next
          </button>
        </div>
      </section>
    </div>
  );
}
