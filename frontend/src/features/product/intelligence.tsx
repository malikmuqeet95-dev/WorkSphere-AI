"use client";
import { locationLabel } from "./locator";
import { useState } from "react";
import Link from "next/link";
import { Button, Card, Input, Select, styles } from "@/components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { State, useData } from "./overview";
import { Preview } from "./preview";
import { toggleDocument, scopeBody } from "./selection";

type Source = { id: string; filename: string; version: number; is_current: boolean };
type Snippet = {
  text: string;
  filename: string;
  document_id: string;
  source_locator: object;
  chunk_id: string;
};
type Evidence = { text: string; chunk: string; locator: object };
type Comparison = {
  missing: boolean;
  shared: [Evidence, Evidence][];
  added: Evidence[];
  removed: Evidence[];
  possible_conflicts: [Evidence, Evidence][];
};
type PickProps = {
  wid: string;
  ids: string[];
  setIds: (ids: string[]) => void;
  advanced: boolean;
  setAdvanced: (advanced: boolean) => void;
  disabled?: boolean;
};
export function Scope({
  wid,
  ids,
  setIds,
  advanced,
  setAdvanced,
  disabled,
}: PickProps) {
  const sources = useData<Source[]>("/workspaces/" + wid + "/sources");
  return (
    <details className="my-2 text-sm">
      <summary className="cursor-pointer">
        {ids.length ? ids.length + " selected" : "All current files"} ·{" "}
        {advanced ? "Advanced" : "Standard"}
      </summary>
      <State query={sources} />
      <fieldset disabled={disabled} className="max-h-40 overflow-auto p-2">
        <label className="block">
          <input
            type="checkbox"
            checked={advanced}
            onChange={(e) => setAdvanced(e.target.checked)}
          />{" "}
          Advanced retrieval
        </label>
        <p>
          Choose up to five files. Advanced mode can split a question and use the
          previous question for follow-ups.
        </p>
        {!sources.error &&
          sources.data
            ?.filter((s) => s.is_current)
            .map((s) => (
              <label className="block break-all" key={s.id}>
                <input
                  type="checkbox"
                  checked={ids.includes(s.id)}
                  disabled={ids.length >= 5 && !ids.includes(s.id)}
                  onChange={() => setIds(toggleDocument(ids, s.id))}
                />{" "}
                {s.filename} · v{s.version}
              </label>
            ))}
      </fieldset>
    </details>
  );
}
export function Intelligence({ wid }: { wid: string }) {
  const base = "/workspaces/" + wid,
    { client } = useAuth();
  const sources = useData<Source[]>(base + "/sources");
  const [left, a] = useState(""),
    [right, b] = useState(""),
    [ids, setIds] = useState<string[]>([]),
    [advanced, setAdvanced] = useState(false),
    [busy, setBusy] = useState(false),
    [error, fail] = useState(""),
    [items, setItems] = useState<Snippet[]>(),
    [exportError, show] = useState("");
  const path = base + "/comparison?left=" + left + "&right=" + right;
  const enabled = !!left && !!right && left !== right;
  const comparison = useData<Comparison>(path, enabled),
    result = comparison.data;
  async function download(fmt: string) {
    show("");
    try {
      const blob = await client.request<Blob>(path + "&fmt=" + fmt, {
        response: "blob",
      });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "comparison." + fmt;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch {
      show("Export unavailable. Check access to both versions.");
    }
  }
  return (
    <div className="productStack">
      <h1 className="text-3xl">Search &amp; compare</h1>
      <Card>
        <h2>Search indexed passages</h2>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            fail("");
            setBusy(true);
            setItems(undefined);
            try {
              const response = await client.request<{ items: Snippet[] }>(
                base + "/search",
                {
                  method: "POST",
                  body: {
                    query: form.get("query"),
                    file_type: form.get("type") || null,
                    ...scopeBody(ids, advanced),
                    limit: 10,
                  },
                },
              );
              setItems(response.items);
            } catch {
              fail("Search failed. Check file access and indexing status.");
            } finally {
              setBusy(false);
            }
          }}
        >
          <Scope {...{ wid, ids, setIds, advanced, setAdvanced, disabled: busy }} />
          <div className="productActions">
            <Input
              name="query"
              aria-label="Search indexed text"
              placeholder="Find a clause or requirement"
              maxLength={1000}
              required
            />
            <Select aria-label="File format" name="type">
              <option value="">Any format</option>
              {["pdf", "txt", "docx", "csv", "xlsx", "png", "jpg", "jpeg"].map((t) => (
                <option key={t}>{t}</option>
              ))}
            </Select>
            <Button disabled={busy}>{busy ? "Searching…" : "Find passages"}</Button>
          </div>
        </form>
        <output>{error}</output>
        {items?.length === 0 && <p>No matching passages.</p>}
        {items?.map((s) => (
          <div className="border-b py-3" key={s.chunk_id}>
            <Link
              className={styles.textLink}
              href={base + "/documents?item=" + s.document_id}
            >
              {s.filename}
            </Link>
            <p>{s.text.slice(0, 600)}</p>
            <small className="break-all">{locationLabel(s.source_locator)}</small>
          </div>
        ))}
      </Card>
      <Card>
        <h2>Compare documents or versions</h2>
        <p>
          Exact matches and changes in indexed text, including overlap. Possible
          conflicts match field names or numeric patterns. Verify them against both
          originals.
        </p>
        <State query={sources} />
        <div className="productGrid">
          {[left, right].map((id, i) => (
            <div className="min-w-0" key={i}>
              <label>
                Source {i ? "B" : "A"}
                <Select
                  aria-label={i ? "Source B" : "Source A"}
                  value={id}
                  onChange={(e) => {
                    (i ? b : a)(e.target.value);
                    show("");
                  }}
                >
                  <option value="">Choose a version</option>
                  {!sources.error &&
                    sources.data?.map((s) => (
                      <option
                        key={s.id}
                        disabled={s.id === (i ? left : right)}
                        value={s.id}
                      >
                        {s.filename} · v{s.version}
                        {s.is_current ? "" : " · History"}
                      </option>
                    ))}
                </Select>
              </label>
              {id && <Preview key={id} path={base + "/documents/" + id} />}
            </div>
          ))}
        </div>
        {enabled && <State query={comparison} />}
        {enabled && result && !comparison.error && (
          <>
            <div className="productActions">
              {["md", "pdf"].map((fmt) => (
                <Button key={fmt} variant="secondary" onClick={() => download(fmt)}>
                  Export {fmt === "md" ? "Markdown" : "PDF"}
                </Button>
              ))}
            </div>
            <output>{exportError}</output>
            {result.missing ? (
              <p>Missing evidence in one or both documents.</p>
            ) : (
              (["shared", "removed", "added", "possible_conflicts"] as const).map(
                (key) => (
                  <details
                    key={key}
                    open={key === "possible_conflicts"}
                    className="border-b py-3"
                  >
                    <summary className="cursor-pointer capitalize">
                      {key.replace("_", " ")} · {result[key].length}
                    </summary>
                    {result[key].map((entry, n) => (
                      <div key={n} className="productGrid">
                        {(Array.isArray(entry) ? entry : [entry]).map((ref, i) => (
                          <div className="py-2" key={ref.chunk}>
                            <mark className="rounded bg-indigo-100 px-1.5 py-0.5 font-semibold text-indigo-900">
                              {key === "added" || i ? "B" : "A"}
                            </mark>{" "}
                            {ref.text}
                            <small className="block break-all">
                              {locationLabel(ref.locator)}
                            </small>
                          </div>
                        ))}
                      </div>
                    ))}
                  </details>
                ),
              )
            )}
          </>
        )}
      </Card>
    </div>
  );
}
