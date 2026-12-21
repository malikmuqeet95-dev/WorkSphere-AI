const modules = [
  {
    title: "Knowledge Management",
    description: "Upload, organize and retrieve organizational documents.",
  },
  {
    title: "Intelligent AI Assistant",
    description: "Ask questions and receive grounded answers with citations.",
  },
  {
    title: "Workflow Automation",
    description: "Execute controlled business workflows with human approval.",
  },
  {
    title: "AI Observability",
    description: "Monitor AI quality, performance and resource usage.",
  },
];

export default function Home() {
  return (
    <main className="min-h-screen bg-slate-950 text-white">
      <header className="border-b border-slate-800">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
          <span className="text-xl font-bold">WorkSphere AI</span>
          <span className="rounded-full border border-slate-700 px-3 py-1 text-xs text-slate-300">
            Development Preview
          </span>
        </div>
      </header>

      <section className="mx-auto max-w-6xl px-6 py-24">
        <p className="mb-4 text-sm font-semibold tracking-widest text-cyan-400">
          ENTERPRISE INTELLIGENCE PLATFORM
        </p>

        <h1 className="max-w-4xl text-5xl font-bold tracking-tight md:text-7xl">
          Your knowledge.
          <br />
          <span className="text-cyan-400">Intelligently connected.</span>
        </h1>

        <p className="mt-6 max-w-2xl text-lg text-slate-400">
          A unified platform for organizational knowledge, grounded AI assistance and
          controlled workflow automation.
        </p>

        <div className="mt-12 grid gap-5 sm:grid-cols-2">
          {modules.map((module) => (
            <article
              key={module.title}
              className="rounded-xl border border-slate-800 bg-slate-900 p-6"
            >
              <h2 className="text-xl font-semibold">{module.title}</h2>
              <p className="mt-3 text-sm leading-relaxed text-slate-400">
                {module.description}
              </p>
              <p className="mt-5 text-xs text-cyan-400">Planned module</p>
            </article>
          ))}
        </div>

        <footer className="mt-12 border-t border-slate-800 pt-6 text-sm text-slate-500">
          WorkSphere AI | Phase 3 - Development Foundation
        </footer>
      </section>
    </main>
  );
}
