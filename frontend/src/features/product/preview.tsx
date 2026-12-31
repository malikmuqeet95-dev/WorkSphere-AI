"use client";
import { locationLabel } from "./locator";
import { useQueryClient } from "@tanstack/react-query";
import { invalidateDocuments } from "@/lib/ws-query-core";
import { useEffect, useState } from "react";
import Image from "next/image";
import { Button, Card, Select, formatDate } from "@/components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { fileSize } from "../documents/ws-documents";
import { State, useData, useOverview } from "./overview";
import { useAction } from "./members";
type PreviewData = { png?: string; rows?: string[][]; text?: string; pages: number };
type Version = {
  id: string;
  filename: string;
  version: number;
  status: string;
  created_at: string;
  is_current: boolean;
  chunks: number;
  index_generation: number;
  failure?: string;
  uploader: string;
  size_bytes: number;
  mime_type: string;
};
type Detail = {
  versions: Version[];
  chunks: {
    id: string;
    chunk_index: number;
    content: string;
    source_locator: object;
    token_count: number;
    index_generation: number;
    embedding_version: string;
    section?: string;
    chunking_version?: string;
  }[];
};
export function Preview({ path }: { path: string }) {
  const [page, go] = useState(1),
    query = useData<PreviewData>(path + "/preview?page=" + page),
    data = query.data;
  if (query.error || !data) return <State query={query} />;
  return (
    <div className="productStack">
      <div className="max-h-96 overflow-auto">
        {data.png ? (
          <Image
            unoptimized
            width={1000}
            height={1400}
            className="h-auto w-full"
            src={"data:image/png;base64," + data.png}
            alt={"PDF page " + page}
          />
        ) : data.rows ? (
          <table>
            <tbody>
              {data.rows.map((row, i) => (
                <tr key={i}>
                  {row.map((cell, j) => (
                    <td key={j}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="whitespace-pre-wrap">{data.text || "No extracted text"}</p>
        )}
      </div>
      {data.pages > 1 && (
        <div className="productActions">
          <Button disabled={page <= 1} variant="secondary" onClick={() => go(page - 1)}>
            Previous
          </Button>
          {page} / {data.pages}
          <Button
            variant="secondary"
            disabled={page >= data.pages}
            onClick={() => go(page + 1)}
          >
            Next
          </Button>
        </div>
      )}
    </div>
  );
}
export function Inspector({
  wid,
  did,
  admin,
}: {
  wid: string;
  did: string;
  admin: boolean;
}) {
  const [choice, choose] = useState(did),
    [compare, setCompare] = useState(""),
    [offset, move] = useState(0),
    [failure, fail] = useState("");
  const base = "/workspaces/" + wid + "/documents/",
    path = base + choice,
    { client, state } = useAuth(),
    { send, msg, busy } = useAction();
  const canReindex = useOverview(wid).data?.spaces[0]?.role === "ADMIN";
  const query = useData<Detail>(path + "/inspect?offset=" + offset, true, 5000);
  const data = query.data,
    v = data?.versions.find((i) => i.id === choice);
  const current = data?.versions.find((i) => i.is_current)?.id;
  const cache = useQueryClient();
  const uid = state.user?.id;
  useEffect(() => {
    if (current && current !== did && uid) void invalidateDocuments(cache, uid, wid);
  }, [cache, uid, wid, current, did]);
  if (!data || !v || query.error) return <State query={query} />;
  async function download() {
    try {
      const blob = await client.request<Blob>(path + "/download", { response: "blob" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = v!.filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch {
      fail("Download unavailable");
    }
  }
  return (
    <div className="productStack">
      <Card>
        <h2>Version history</h2>
        <div className="productActions">
          <Select
            aria-label="Preview version"
            value={choice}
            onChange={(e) => {
              choose(e.target.value);
              setCompare("");
              move(0);
            }}
          >
            {data.versions.map((i) => (
              <option key={i.id} value={i.id}>
                v{i.version} · {i.filename} · {i.status}
                {i.is_current ? " · Current" : ""}
              </option>
            ))}
          </Select>
          {data.versions.length > 1 && (
            <Select
              aria-label="Compare version"
              value={compare}
              onChange={(e) => setCompare(e.target.value)}
            >
              <option value="">Compare side by side</option>
              {data.versions
                .filter((i) => i.id !== choice)
                .map((i) => (
                  <option value={i.id} key={i.id}>
                    v{i.version} · {i.filename}
                  </option>
                ))}
            </Select>
          )}
          {choice !== did && <Button onClick={download}>Download version</Button>}
        </div>
        <p>
          Uploaded by {v.uploader} · {formatDate(v.created_at)} ·{" "}
          {fileSize(v.size_bytes)} · {v.mime_type}
        </p>
        <p>
          Generation {v.index_generation} · {v.chunks} chunks · {v.status} {v.failure}
        </p>
        {admin &&
          data.versions[0].id === choice &&
          v.status === "FAILED" &&
          !v.is_current && (
            <Button
              disabled={busy}
              onClick={() => send(path + "/retry", { method: "POST" })}
            >
              Retry version
            </Button>
          )}
        {admin && v.is_current && v.status === "READY" && (
          <form
            className="productActions mt-3"
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              void send(
                path + "/versions",
                { method: "POST", body: new FormData(form) },
                () => form.reset(),
              );
            }}
          >
            <label>
              New version{" "}
              <input
                type="file"
                accept=".txt,.pdf,.docx,.csv,.xlsx,.png,.jpeg,.jpg"
                required
                name="file"
              />
            </label>
            <Button
              disabled={
                busy || ["PROCESSING", "PENDING"].includes(data.versions[0].status)
              }
            >
              Upload version
            </Button>
          </form>
        )}
        {canReindex &&
          v.is_current &&
          data.versions[0].id === choice &&
          v.status === "READY" && (
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => {
                if (
                  confirm(
                    "Rebuild the index? Search will be unavailable for this file during processing. Existing citations to this generation will expire.",
                  )
                )
                  void send(path + "/reindex", { method: "POST" });
              }}
            >
              Reindex as administrator
            </Button>
          )}
        <output>{msg || failure}</output>
      </Card>
      <div className="productGrid">
        <Card>
          <h2>Preview · v{v.version}</h2>
          <Preview key={path} path={path} />
        </Card>
        {compare && (
          <Card>
            <h2>
              Comparison · v{data.versions.find((i) => i.id === compare)?.version}
            </h2>
            <Preview key={compare} path={base + compare} />
          </Card>
        )}
      </div>
      <Card>
        <h2>Indexed chunks · {v.chunks}</h2>
        {data.chunks.map((c) => (
          <details key={c.id} className="border-b border-slate-300/40 py-3">
            <summary>
              #{c.chunk_index + 1} · {c.token_count} tokens · {c.content.length}{" "}
              characters · {locationLabel(c.source_locator)}
            </summary>
            <code>
              {c.id} · {c.section} · {c.chunking_version} · {c.embedding_version} ·
              generation {c.index_generation}
            </code>
            <p className="whitespace-pre-wrap">{c.content}</p>
          </details>
        ))}
        <div className="productActions">
          <Button
            variant="secondary"
            disabled={!offset}
            onClick={() => move(offset - 20)}
          >
            Previous
          </Button>
          <Button
            variant="secondary"
            disabled={offset + 20 >= v.chunks}
            onClick={() => move(offset + 20)}
          >
            Next
          </Button>
        </div>
      </Card>
    </div>
  );
}
