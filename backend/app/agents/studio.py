"""A closed delegation graph. Only the caller supplies authority and effects."""

from time import monotonic
from types import MappingProxyType
from typing import Literal, TypedDict
from uuid import UUID

from pydantic import Field, model_validator

from app.agents.contracts import AgentError, InferenceMeta, ShortText, SourceRef, Text
from app.agents.evidence import recheck, refs, usage
from app.agents.knowledge import document_snapshot
from app.llm.structured import generate_structured
from app.retrieval.context import (
    build_context,
    evidence_prefix,
    labels,
    validate_grounded,
)
from app.retrieval.rerank import Reranked
from app.schemas.rag import SearchRequest
from app.schemas.workspace import Input
from app.services import comparison, retrieval

ROLES = MappingProxyType(
    {
        "Orchestrator": ("start", "input", "condition", "end"),
        "Knowledge research": ("search",),
        "Document analysis": ("analysis", "agent"),
        "Business report": ("report",),
        "Workflow automation": ("approval", "internal", "external", "notification"),
    }
)
TOOLS = {op: role for role, ops in ROLES.items() for op in ops}
WRITE = {"internal", "external", "notification"}


class Node(Input):
    op: Literal[
        "start",
        "input",
        "search",
        "analysis",
        "agent",
        "report",
        "condition",
        "approval",
        "internal",
        "external",
        "notification",
        "end",
    ]
    source: Literal["input", "previous", "report"] = "previous"
    text: ShortText | None = None


class Plan(Input):
    name: ShortText
    nodes: list[Node] = Field(min_length=3, max_length=15)
    channel: UUID | None = None
    documents: list[UUID] = Field(default_factory=list, max_length=4)
    compare: bool = Field(False, strict=True)
    local: bool = Field(False, strict=True)

    @model_validator(mode="after")
    def valid(self):
        ops = [n.op for n in self.nodes]
        if (
            ops[0] != "start"
            or ops[-1] != "end"
            or ops.count("start") != 1
            or ops.count("end") != 1
        ):
            raise ValueError("One start and end required")
        if self.compare and (len(self.documents) != 2 or "analysis" not in ops):
            raise ValueError("Comparison requires two files and analysis")
        if self.local and not {"agent", "analysis"}.intersection(ops):
            raise ValueError("Enable an analysis step")
        if "input" in ops and ops[1] != "input":
            raise ValueError("Input must follow start")
        if "analysis" in ops and "agent" in ops:
            raise ValueError("Only one analysis stage is permitted")
        if "report" in ops and any(
            op in ops[ops.index("report") + 1 :]
            for op in ("agent", "analysis", "search")
        ):
            raise ValueError("Research precedes reporting")
        if "search" in ops and any(
            op in ops[: ops.index("search")] for op in ("agent", "analysis")
        ):
            raise ValueError("Search precedes analysis")
        effects = set(ops) & WRITE
        if effects and (
            ops[-3] != "approval"
            or ops[-2] not in WRITE
            or sum(op in WRITE for op in ops) != 1
        ):
            raise ValueError("One final action after human approval")
        if ops.count("approval") != int(bool(effects)) or bool(self.channel) != bool(
            effects & {"external", "notification"}
        ):
            raise ValueError("Invalid approval or destination")
        if len(set(self.documents)) != len(self.documents) or len(ops) != len(set(ops)):
            raise ValueError("Duplicate nodes or documents")
        for i, node in enumerate(self.nodes):
            if node.source != "previous" and node.op not in WRITE | {
                "condition",
                "search",
            }:
                raise ValueError("Invalid mapping")
            if node.text and node.op not in {"condition", "report"}:
                raise ValueError("Unexpected node configuration")
            if node.source == "report" and "report" not in ops[:i]:
                raise ValueError("Report unavailable")
            if node.op in ("analysis", "agent", "report") and not (
                "search" in ops[:i] or self.documents
            ):
                raise ValueError("Select documents or connect research")
            if node.op == "condition" and not node.text:
                raise ValueError("A literal condition is required")
        return self


class Finding(Input):
    quote: str = Field(max_length=600)
    source: SourceRef


class Report(Input):
    title: ShortText
    summary: Text
    findings: list[Finding] = Field(max_length=5)


class Result(Input):
    text: Text
    findings: list[Finding] = Field(default_factory=list, max_length=5)
    report: Report | None = None
    trace: list[dict] = Field(default_factory=list, max_length=15)
    inference: InferenceMeta | None = None
    action: Literal["internal", "external", "notification"] | None = None


class State(TypedDict):
    output: Result
    stop: bool


def run_graph(
    factory,
    scope,
    plan,
    instruction,
    settings,
    active=lambda: True,
    progress=lambda trace: None,
):
    from langgraph.graph import END, START, StateGraph
    from langsmith import tracing_context

    deadline = monotonic() + 120
    graph = StateGraph(State)
    selected = []

    def stage(node):
        def apply(state):
            start = monotonic()
            if start >= deadline or not active():
                raise AgentError("AGENT_TIMEOUT")
            out = state["output"].model_copy(deep=True)
            op = node.op
            value = {
                "input": instruction,
                "previous": out.text,
                "report": out.report.summary if out.report else None,
            }[node.source]
            stop = False
            if op == "input":
                out.text = instruction
            calls = 0
            if op in ("search", "analysis", "agent", "report") and not out.findings:
                calls = max(1, len(plan.documents))
                if plan.documents:
                    passages = [
                        document_snapshot(factory, scope, d)[1][0]
                        for d in plan.documents
                    ]
                else:
                    with factory() as db:
                        passages = retrieval.search(
                            db,
                            scope.actor_id,
                            scope.workspace_id,
                            SearchRequest(query=value, limit=5),
                        ).items
                selected.extend(passages)
                recheck(factory, scope, passages)
                out.findings = [
                    Finding(quote=q, source=refs([(f"S{i}", p)])[0])
                    for i, p in enumerate(passages, 1)
                    if (q := evidence_prefix(p.text)[:600].strip())
                ]
                if not out.findings or (
                    plan.documents and len(out.findings) != len(plan.documents)
                ):
                    raise AgentError("INSUFFICIENT_EVIDENCE")
                out.text = "\n".join(
                    f"[{f.source.source_label}] {f.quote[:270]}" for f in out.findings
                )
            if op in ("agent", "analysis"):
                out.text = "\n".join(
                    f"[{f.source.source_label}] {f.quote[:220]}" for f in out.findings
                )
                if plan.local and not out.inference:
                    if settings.llm_provider != "ollama" or monotonic() > deadline - 5:
                        raise AgentError("LOCAL_MODEL_REQUIRED")
                    calls += 1
                    chosen = selected
                    ctx = build_context(instruction, [Reranked(p, 1.0) for p in chosen])
                    if not ctx.request:
                        raise AgentError("INSUFFICIENT_EVIDENCE")
                    cfg = settings.model_copy(
                        update={
                            "llm_max_output_tokens": 256,
                            "llm_timeout_seconds": min(90, int(deadline - monotonic())),
                            "llm_max_retries": 0,
                        }
                    )
                    result = generate_structured(
                        cfg, ctx.request, allowed_labels=labels(ctx)
                    )
                    answer, bound = validate_grounded(result.answer, ctx)
                    if (
                        not bound
                        or len(answer) > 1600
                        or {p.document_id for _, p in bound}
                        != set(plan.documents or [p.document_id for _, p in bound])
                    ):
                        raise AgentError("INSUFFICIENT_EVIDENCE")
                    out.inference = usage(result.generation)
                    out.text = answer
                    recheck(factory, scope, chosen)
                if plan.compare and op == "analysis":
                    calls += 1
                    with factory() as db:
                        diff = comparison.compare(
                            db, scope.actor_id, scope.workspace_id, *plan.documents
                        )
                    if diff["missing"]:
                        raise AgentError("INSUFFICIENT_EVIDENCE")
                    counts = ", ".join(
                        f"{len(diff[k])} {k.replace('_', ' ')}"
                        for k in ["shared", "removed", "added", "possible_conflicts"]
                    )
                    out.text = (counts + " [S1] [S2]\n" + out.text)[:1600]
            if op == "report":
                out.report = Report(
                    title=node.text or plan.name,
                    summary=out.text,
                    findings=out.findings,
                )
            if op == "condition":
                stop = node.text.casefold() not in value.casefold()
            if op in WRITE:
                out.action = op
                out.text = value
            if monotonic() >= deadline:
                raise AgentError("AGENT_TIMEOUT")
            out.trace.append(
                dict(
                    agent=TOOLS[op],
                    node=op,
                    status="DRAFT"
                    if op in WRITE
                    else "PENDING"
                    if op == "approval"
                    else "WAITING"
                    if op == "end" and out.action
                    else "DONE",
                    ms=round((monotonic() - start) * 1000),
                    calls=calls,
                )
            )
            if sum(t["calls"] for t in out.trace) > 7:
                raise AgentError("AGENT_BUDGET")
            progress(out.trace)
            return {"output": out, "stop": stop}

        return apply

    previous = START
    for node in plan.nodes:
        graph.add_node(node.op, stage(node))
        if previous == "condition":
            graph.add_conditional_edges(
                previous, lambda s: s["stop"], {True: "end", False: node.op}
            )
        else:
            graph.add_edge(previous, node.op)
        previous = node.op
    graph.add_edge(previous, END)
    with tracing_context(enabled=False):
        return graph.compile().invoke(
            {"output": Result(text=instruction), "stop": False}, {"recursion_limit": 16}
        )["output"]
