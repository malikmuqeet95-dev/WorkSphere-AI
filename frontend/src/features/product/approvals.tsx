"use client";
import { Button, Card, formatDate } from "@/components/ui/ws-ui";
import { State, useData } from "./overview";
import { useAction } from "./members";
type Approval = {
  id: string;
  agent_run_id: string;
  expires_at: string;
  action_sha256: string;
  draft: { title: string; description: string };
  can_decide: boolean;
};
export function Approvals({ wid }: { wid: string }) {
  const base = "/workspaces/" + wid,
    query = useData<Approval[]>(base + "/approvals"),
    { busy, msg, send } = useAction();
  return (
    <div className="productStack">
      <h1 className="text-3xl">Pending approvals</h1>
      <output>{msg}</output>
      <State query={query} />
      {!query.error &&
        query.data?.map((a) => (
          <Card key={a.id}>
            <h2>{a.draft.title}</h2>
            <p>{a.draft.description}</p>
            <small>Expires {formatDate(a.expires_at)}</small>
            {a.can_decide ? (
              <div className="productActions">
                {["APPROVE", "REJECT"].map((decision) => (
                  <Button
                    key={decision}
                    disabled={busy}
                    variant={decision === "APPROVE" ? "primary" : "secondary"}
                    onClick={() => {
                      if (
                        confirm(
                          (decision === "APPROVE"
                            ? "Create this request for workspace members?"
                            : "Reject this request?") +
                            "\n" +
                            a.draft.title +
                            "\n" +
                            a.draft.description,
                        )
                      )
                        void send(
                          base +
                            "/agent-runs/" +
                            a.agent_run_id +
                            "/approvals/" +
                            a.id +
                            "/decision",
                          {
                            method: "POST",
                            body: { decision, action_sha256: a.action_sha256 },
                          },
                        );
                    }}
                  >
                    {decision === "APPROVE" ? "Approve and create" : "Reject"}
                  </Button>
                ))}
              </div>
            ) : (
              <p>Awaiting an administrator</p>
            )}
          </Card>
        ))}
      {!query.error && query.data?.length === 0 && <Card>No pending approvals.</Card>}
    </div>
  );
}
