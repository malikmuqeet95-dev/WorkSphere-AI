"use client";
import { Button, Card, Select, Textarea } from "@/components/ui/ws-ui";
import { State, useData, useOverview } from "./overview";
import { useAction } from "./members";
type Rating = {
  id: string;
  message_id: string;
  rating: string;
  category: string;
  correction: string;
  review: string;
  updated_at: string;
};
export function Rate({ wid, mid }: { wid: string; mid: string }) {
  const { busy, msg, send } = useAction(),
    query = useData<Rating[]>("/workspaces/" + wid + "/feedback?mine=true"),
    old = query.data?.find((r) => r.message_id === mid);
  if (query.error || !query.data) return <State query={query} />;
  return (
    <details>
      <summary>
        Rate answer {old?.rating === "UP" ? "· Helpful" : old ? "· Not helpful" : ""}
      </summary>
      <form
        key={old?.updated_at}
        className="productStack"
        onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          void send("/workspaces/" + wid + "/messages/" + mid + "/feedback", {
            method: "POST",
            body: {
              rating: (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value"),
              category: form.get("category") || null,
              correction: form.get("correction") || null,
            },
          });
        }}
      >
        <label>
          Category
          <Select name="category" defaultValue={old?.category ?? ""}>
            <option value="">Optional</option>
            {[
              "Incorrect answer",
              "Missing information",
              "Irrelevant answer",
              "Incorrect citations",
              "Unsupported claims",
              "Good and useful answer",
            ].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
        </label>
        <label>
          Correction visible to administrators
          <Textarea
            name="correction"
            maxLength={2000}
            defaultValue={old?.correction ?? ""}
          />
        </label>
        <div className="productActions">
          <Button disabled={busy} variant="secondary" value="UP">
            👍 Helpful
          </Button>
          <Button disabled={busy} variant="secondary" value="DOWN">
            👎 Not helpful
          </Button>
        </div>
        <output>{msg}</output>
      </form>
    </details>
  );
}
export function Feedback({ wid }: { wid: string }) {
  const scope = useOverview(wid),
    admin = scope.data?.spaces[0]?.role === "ADMIN",
    base = "/workspaces/" + wid + "/feedback",
    query = useData<Rating[]>(base + "?mine=" + !admin),
    { send, msg, busy } = useAction();
  return (
    <div className="productStack">
      <h1 className="text-3xl">{admin ? "Feedback review" : "My feedback"}</h1>
      <p>
        Candidates require independent verification before inclusion in an evaluation
        dataset.
      </p>
      <State query={query} />
      <output>{msg}</output>
      {!query.error &&
        query.data?.map((r) => (
          <Card key={r.id}>
            <h2>
              {r.rating} · {r.category ?? "Uncategorized"}
            </h2>
            <code>{r.message_id}</code>
            <p>{r.correction}</p>
            <b>{r.review}</b>
            {admin && (
              <div className="productActions">
                {["CANDIDATE", "DISMISSED"].map((review) => (
                  <Button
                    key={review}
                    disabled={busy || r.review === review}
                    variant="secondary"
                    onClick={() =>
                      send(base + "/" + r.id, { method: "PATCH", body: { review } })
                    }
                  >
                    {review === "CANDIDATE" ? "Mark evaluation candidate" : "Dismiss"}
                  </Button>
                ))}
              </div>
            )}
          </Card>
        ))}
      {query.data?.length === 0 && <Card>No ratings yet.</Card>}
    </div>
  );
}
