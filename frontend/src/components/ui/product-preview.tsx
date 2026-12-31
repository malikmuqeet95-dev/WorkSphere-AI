import { Icon } from "./ws-ui";
export function ProductPreview() {
  return (
    <figure
      id="preview"
      aria-label="Example workspace conversation"
      className="relative w-full rounded-2xl border border-white/15 bg-white/5 p-2 shadow-2xl backdrop-blur-md"
    >
      <div className="overflow-hidden rounded-xl border border-white/10 bg-[#101324] text-[13px] text-slate-200">
        <figcaption className="flex items-center gap-2 border-b border-white/10 bg-white/[.025] px-5 py-4 text-xs">
          <Icon name="layers" size={16} /> Operations{" "}
          <span className="text-slate-500">/</span> Knowledge chat{" "}
          <span className="ml-auto flex gap-1.5" aria-hidden="true">
            {[1, 2, 3].map((i) => (
              <i key={i} className="size-1.5 rounded-full bg-slate-600" />
            ))}
          </span>
        </figcaption>
        <div className="space-y-5 p-5 sm:p-6">
          <p className="ml-auto w-fit rounded-xl rounded-br-sm bg-indigo-500/20 px-4 py-2.5 text-indigo-50">
            Can I book a flight to Berlin for the summit?
          </p>
          <div className="flex items-center gap-2 font-semibold text-white">
            <span className="rounded-md bg-indigo-500 p-1">
              <Icon name="spark" size={16} />
            </span>
            WorkSphere AI
          </div>
          <p className="leading-6">
            Yes. The travel policy covers economy flights up to $800{" "}
            <code className="text-indigo-300">[S1]</code>. Get manager approval before
            you book <code className="text-indigo-300">[S2]</code>.
          </p>
          <div className="flex flex-wrap gap-2">
            {["Travel policy.pdf · p. 4", "Summit guide.pdf · p. 2"].map((file, i) => (
              <span
                key={file}
                className="flex items-center gap-1.5 rounded-md border border-white/10 bg-white/5 p-2 text-xs"
              >
                <Icon name="file" size={14} />
                <code className="text-indigo-300">S{i + 1}</code>
                {file}
              </span>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-3 border-t border-white/10 pt-4">
            <Icon name="flow" />
            <div>
              Berlin travel request
              <div className="text-xs text-slate-400">Manager approval</div>
            </div>
            <span className="ml-auto flex items-center gap-2 rounded-full bg-emerald-400/10 px-2.5 py-1 text-xs text-emerald-300">
              <span className="size-1.5 rounded-full bg-current" />
              Approved
            </span>
          </div>
        </div>
      </div>
    </figure>
  );
}
