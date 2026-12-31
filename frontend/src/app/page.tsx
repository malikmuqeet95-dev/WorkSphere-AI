import Link from "next/link";
import { Brand, Icon, styles } from "@/components/ui/ws-ui";
import { ProductPreview } from "@/components/ui/product-preview";

const modules = [
  [
    "file",
    "Knowledge Management",
    "Keep team files in one workspace and track which ones are ready to search.",
  ],
  [
    "spark",
    "Grounded AI Assistant",
    "Ask a question and follow each citation back to the original passage.",
  ],
  [
    "flow",
    "Workflow Automation",
    "Draft reports and route internal requests to a person for approval.",
  ],
  [
    "pulse",
    "AI Observability",
    "Review tool calls, decisions and the audit trail for each run.",
  ],
] as const;

export default function Home() {
  return (
    <main className={styles.dark}>
      <header className="border-b border-white/10">
        <nav className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-5 sm:px-10">
          <Brand />
          <div className="hidden gap-8 text-sm text-slate-300 md:flex">
            <a href="#preview">Product preview</a>
            <a href="#features">Features</a>
          </div>
          <div className="flex items-center gap-3 sm:gap-6">
            <Link href="/login">Sign in</Link>
            <Link className={styles.primary} href="/register">
              Get started
            </Link>
          </div>
        </nav>
      </header>
      <div className="mx-auto max-w-7xl px-5 sm:px-10">
        <section className="grid items-center gap-12 py-16 lg:grid-cols-[1.1fr_1fr] lg:py-28">
          <div>
            <div className="mb-6 flex items-center gap-3 font-mono text-xs tracking-widest text-indigo-300 uppercase">
              <span className="h-px w-8 bg-indigo-400" />
              Enterprise knowledge
            </div>
            <h1 className="text-[clamp(2.6rem,5.1vw,4.65rem)] leading-[1.06]">
              Your team’s files.
              <br />
              Answers you
              <br />{" "}
              <span className="bg-linear-to-r from-indigo-300 to-violet-400 bg-clip-text text-transparent">
                can verify.
              </span>
            </h1>
            <p className="mt-6 max-w-md text-lg leading-relaxed text-slate-300">
              Search shared documents, check the sources behind each answer, and send
              requests for human approval.
            </p>
            <div className="mt-8 flex gap-3">
              <Link className={styles.primary} href="/register">
                Get started <Icon name="arrow" />
              </Link>
              <Link className={styles.secondary} href="/login">
                Sign in
              </Link>
            </div>
          </div>
          <ProductPreview />
        </section>
        <section
          id="features"
          aria-label="Features"
          className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4"
        >
          {modules.map(([icon, title, copy]) => (
            <article
              key={title}
              className="rounded-xl border border-white/10 bg-white/[.035] p-6"
            >
              <span className="mb-6 inline-flex rounded-lg border border-indigo-400/20 bg-indigo-400/10 p-2.5 text-indigo-300">
                <Icon name={icon} size={21} />
              </span>
              <h2 className="text-base">{title}</h2>
              <p className="mt-2 text-sm leading-6 text-slate-400">{copy}</p>
            </article>
          ))}
        </section>
        <footer className="mt-16 flex justify-between border-t border-white/10 py-7 text-sm text-slate-400">
          WorkSphere AI<Link href="/status">System status ↗</Link>
        </footer>
      </div>
    </main>
  );
}
