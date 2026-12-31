"use client";
import { useState } from "react";
import Link from "next/link";
import { useAuth } from "../auth/ws-auth-provider";
import { Card, styles, formatDate } from "@/components/ui/ws-ui";
import { State, useData } from "./overview";
export function Export({
  wid,
  item,
  kind,
}: {
  wid: string;
  item: string;
  kind: "conversation" | "report" | "answer";
}) {
  const { client } = useAuth(),
    [msg, set] = useState("");
  async function save(fmt: string) {
    set("Preparing…");
    try {
      const blob = await client.request<Blob>(
        "/workspaces/" + wid + "/exports/" + kind + "/" + item + "?fmt=" + fmt,
        { response: "blob" },
      );
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = kind + "-" + item + "." + fmt;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      set("");
    } catch {
      set("Export unavailable. Check the saved result and its sources.");
    }
  }
  return (
    <div className="productActions">
      <small>Export {kind}</small>
      {["md", "pdf"].map((fmt) => (
        <button
          key={fmt}
          className={styles.textLink}
          disabled={msg === "Preparing…"}
          onClick={() => save(fmt)}
        >
          {fmt === "md" ? "Markdown" : "PDF"}
        </button>
      ))}
      <output>{msg}</output>
    </div>
  );
}
export function Reports({ wid }: { wid: string }) {
  const base = "/workspaces/" + wid,
    query = useData<{ id: string; updated_at: string; kind: string }[]>(
      base + "/reports",
    );
  return (
    <div className="productStack">
      <h1 className="text-3xl">My reports</h1>
      <State query={query} />
      {!query.error &&
        query.data?.map((r) => (
          <Card key={r.id}>
            <Link className={styles.textLink} href={base + "/workflows?item=" + r.id}>
              {r.kind === "generate_report" ? "Business report" : "Document summary"} ·{" "}
              {formatDate(r.updated_at)} →
            </Link>
            <Export wid={wid} kind="report" item={r.id} />
          </Card>
        ))}
      {!query.error && query.data?.length === 0 && (
        <Card>
          <h2>No saved reports</h2>
          <Link href={base + "/workflows"} className={styles.textLink}>
            Run a report or document summary →
          </Link>
        </Card>
      )}
    </div>
  );
}
