"use client";
import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { Card, Select, Input } from "@/components/ui/ws-ui";
import { State, useData, useOverview } from "@/features/product/overview";
import { cacheSaving } from "@/features/product/metrics";
import advanced from "@/features/product/advanced.json";
import evidence from "@/features/product/historical.json";
type Row = Record<string, number | string | null>;
function Table({ rows }: { rows: Row[] }) {
  return rows.length ? (
    <div className="overflow-x-auto">
      <table>
        <thead>
          <tr>
            {Object.keys(rows[0]).map((k) => (
              <th key={k}>{k.replaceAll("_", " ")}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {Object.entries(r).map(([k, v]) => (
                <td key={k}>{v ?? "Unavailable"}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <p>Unavailable for this period</p>
  );
}
function today(before = 0) {
  return new Date(Date.now() - 86400000 * before).toISOString().slice(0, 10);
}
export default function Analytics() {
  const overview = useOverview(),
    params = useSearchParams(),
    [wid, choose] = useState(params.get("wid") ?? ""),
    [start, from] = useState(() => today(29)),
    [end, to] = useState(() => today());
  const admins = overview.data?.spaces.filter((s) => s.role === "ADMIN") ?? [];
  const live = useData<Record<string, Row[]>>(
    "/analytics?start=" +
      start +
      "&end=" +
      end +
      (wid ? "&wid=" + encodeURIComponent(wid) : ""),
    !!(admins.length && start && end && start <= end),
  );
  return (
    <div className="productStack">
      <h1 className="text-3xl">Analytics</h1>
      <State query={overview} />
      <Card>
        <h2>Live workspace metrics</h2>
        <div className="productActions">
          <label>
            Workspace
            <Select value={wid} onChange={(e) => choose(e.target.value)}>
              <option value="">All administered workspaces</option>
              {admins.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </label>
          <label>
            From
            <Input type="date" value={start} onChange={(e) => from(e.target.value)} />
          </label>
          <label>
            Through
            <Input type="date" value={end} onChange={(e) => to(e.target.value)} />
          </label>
        </div>
        <p>
          Records created in the UTC period, grouped by current status. P50 is the
          median. P95 is the time within which 95% of calls finished. Costs are
          estimates only when every call has a price. Trace counts indicate local
          references, not confirmed delivery.
        </p>
      </Card>
      {!admins.length ? (
        <p>Live metrics require workspace administration.</p>
      ) : !start || !end || start > end ? (
        <p>Choose a valid interval.</p>
      ) : (
        <>
          <State query={live} />
          {!live.error &&
            Object.entries(live.data ?? {}).map(([label, rows]) => (
              <Card key={label}>
                <h2>{label}</h2>
                {rows.map(
                  (r, i) =>
                    r.status && (
                      <div className="flex items-center gap-2" key={i}>
                        <small>{r.status}</small>
                        <progress
                          className="accent-indigo-600"
                          value={Number(r.total)}
                          max={rows.reduce((n, row) => n + Number(row.total), 0)}
                        />
                      </div>
                    ),
                )}
                <Table rows={rows} />
                {label === "Retrieval" && (
                  <p>
                    Median latency reduction on hits compared with misses ·{" "}
                    {cacheSaving(rows)}
                  </p>
                )}
              </Card>
            ))}
        </>
      )}
      <Card>
        <h2>Document intelligence · Local benchmark</h2>
        <p>
          {advanced.date.slice(0, 10)} · Eight answerable held-out questions and one
          missing-evidence case. R@K measures distinct document recall. Median search
          time includes reranking where used.
        </p>
        <Table rows={advanced.table} />
        <p>
          The scanned reference line matched exactly. Mixed PDF indexing took{" "}
          {(advanced.ocr / 1000).toFixed(2)} seconds. The original hybrid configuration
          remains the default.
        </p>
        <h3>Local generation · Llama 3.2 3B</h3>
        <Table rows={advanced.samples} />
        <p>
          Local inference cost unavailable. An embedded instruction changed the first
          answer. Filtering fixed the value on replay, but the model still cited an
          unrelated contract.
        </p>
        <h3>Human review · 2 answers</h3>
        <p>
          Both values were correct. The notice periods were supported by both policies.
          The Paris answer included an extra citation to a scan that never named the
          city. Three of four citations supported the requested facts.
        </p>
      </Card>
      <Card>
        <h2>Historical evaluation · Phases 11–12</h2>
        <p>
          {evidence.run} · {evidence.model} · {evidence.release} reviewed release probes
          · {evidence.traceCount} trace records. Independent of the live filters.
        </p>
        <Table
          rows={Object.entries(evidence.results).map(([mode, r]) => ({
            mode,
            "Recall@1": r.metrics["1"].recall_at_k,
            "Recall@3": r.metrics["3"].recall_at_k,
            "Recall@5": r.metrics["5"].recall_at_k,
            "Recall@1 vs dense (pp)": (
              (r.metrics["1"].recall_at_k -
                evidence.results.dense.metrics["1"].recall_at_k) *
              100
            ).toFixed(1),
            "MRR@5": r.metrics["5"].mrr_at_k,
            p50_ms: Math.round(r.latency_ms.p50_ms),
            p95_ms: Math.round(r.latency_ms.p95_ms),
          }))}
        />
        <Table
          rows={[
            {
              ...evidence.human,
              citation_precision: evidence.answers.citation_precision,
              citation_recall: evidence.answers.citation_recall,
              abstention_accuracy: evidence.answers.abstention_accuracy,
              tool_selection_accuracy: evidence.planner,
            },
          ]}
        />
        <p>
          Held-out recall measures source coverage. MRR rewards higher-ranked correct
          results. Cold versus cached benchmark unavailable.
        </p>
      </Card>
    </div>
  );
}
