import { getBackendHealth } from "@/services/health";

// export const dynamic = "force-dynamic";
export const instant = false;

export default async function StatusPage() {
  const backend = await getBackendHealth();
  const online = backend.status === "online";

  return (
    <main className="min-h-screen bg-slate-950 px-6 py-20 text-white">
      <section className="mx-auto max-w-2xl">
        <h1 className="text-3xl font-bold">System Status</h1>

        <p className="mt-3 text-slate-400">WorkSphere AI development environment.</p>

        <div className="mt-8 rounded-xl border border-slate-800 bg-slate-900 p-6">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">Frontend</h2>
            <span className="text-green-400">Online</span>
          </div>

          <div className="mt-6 flex items-center justify-between">
            <h2 className="font-semibold">FastAPI Backend</h2>

            <span className={online ? "text-green-400" : "text-red-400"}>
              {online ? "Online" : "Offline"}
            </span>
          </div>
        </div>

        <p className="mt-6 text-sm text-slate-500">
          Refresh this page to check the latest backend status.
        </p>
      </section>
    </main>
  );
}
