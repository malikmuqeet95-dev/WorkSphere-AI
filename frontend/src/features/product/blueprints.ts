export type Step = {
  op: string;
  source?: "input" | "previous" | "report";
  text?: string | null;
};
export type Plan = {
  name: string;
  nodes: Step[];
  documents: string[];
  channel: string | null;
  compare?: boolean;
  local: boolean;
};
export const labels: Record<string, string> = {
  start: "Start trigger",
  input: "User input",
  search: "Knowledge search",
  analysis: "Document analysis",
  agent: "Agent execution",
  report: "Report generation",
  condition: "Conditional decision",
  approval: "Human approval",
  internal: "Internal request",
  external: "Authorized external action",
  notification: "Notification",
  end: "End",
};
export const templates = [
  [
    "Employee onboarding",
    "input search analysis report approval internal",
    "Summarize the onboarding checklist and prepare a request.",
  ],
  ["HR policy research", "input search agent report", "Which HR policies cover leave?"],
  [
    "IT support request",
    "input approval internal",
    "Request access to the support portal.",
  ],
  ["Document summarization", "input analysis", "Summarize the selected document."],
  [
    "Business report generation",
    "input search analysis report",
    "Report key findings across files.",
  ],
  [
    "Contract comparison",
    "input search analysis report",
    "Compare both contracts and cite their differences.",
  ],
  [
    "Weekly operational reporting",
    "input search agent report approval notification",
    "Summarize this week's operational changes.",
  ],
];
export function template(i: number): Plan {
  const [name, ops] = templates[i];
  return {
    name,
    nodes: ("start " + ops + " end").split(" ").map((op) => ({ op })),
    documents: [],
    channel: null,
    compare: i === 5,
    local: false,
  };
}
export function move(steps: Step[], from: number, to: number) {
  if (from <= 0 || to <= 0 || from >= steps.length - 1 || to >= steps.length - 1)
    return steps;
  const copy = steps.slice();
  copy.splice(to, 0, ...copy.splice(from, 1));
  return copy;
}
