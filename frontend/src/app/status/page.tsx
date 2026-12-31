import { Brand, Card, Badge } from "@/components/ui/ws-ui";
import { getBackendHealth } from "@/services/health";

export const instant = false;

export default async function StatusPage() {
  const backend = await getBackendHealth();
  const online = backend.status === "online";

  return (
    <main className="mx-auto max-w-2xl px-6 py-16">
      <Brand />
      <h1 className="my-8 text-3xl">System Status</h1>
      <Card>
        {[
          ["Frontend", true],
          ["FastAPI Backend", online],
        ].map(([name, up]) => (
          <div key={String(name)} className="flex items-center justify-between py-3">
            <h2>{name}</h2>
            <Badge status={up ? "READY" : "FAILED"}>{up ? "Online" : "Offline"}</Badge>
          </div>
        ))}
      </Card>
      <p className="mt-5 text-sm text-slate-600">
        Refresh this page to check the latest backend status.
      </p>
    </main>
  );
}
