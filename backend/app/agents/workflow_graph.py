"""Bounded LangGraph orchestration, with an application-persisted human pause."""

import json
from time import monotonic
from typing import TypedDict

from app.agents.contracts import ACTIVE_TIMEOUT_SECONDS, AgentError, AgentState
from app.agents.evidence import usage
from app.agents.runner import ReadOnlyTools
from app.agents.workflow_contracts import Plan, WorkflowIntent, WorkflowPlanResult
from app.llm.errors import LLMError
from app.llm.service import build_provider
from app.llm.structured import unique_object
from app.llm.types import GenerationRequest, Message


def selected_plan(intent: WorkflowIntent, tool: str):
    if tool == "search_knowledge":
        arguments = {"query": intent.instruction}
    elif tool == "summarize_document" and intent.document_id is not None:
        arguments = {
            "document_id": str(intent.document_id),
            "focus": intent.instruction,
        }
    elif tool == "generate_report":
        arguments = {
            "title": intent.title or "Workspace report",
            "objective": intent.instruction,
        }
    else:
        raise AgentError("AGENT_INVALID_PLAN")
    return WorkflowPlanResult(tool=tool, arguments=arguments)


def plan_read(intent, settings, deadline):
    """Model can choose a read tool only. Arguments/authority stay server-owned."""
    if settings.llm_provider == "disabled":
        raise LLMError("LLM_DISABLED")
    if settings.llm_provider == "groq" and not (
        intent.allow_cloud and settings.llm_allow_cloud
    ):
        raise AgentError("AGENT_CLOUD_CONSENT_REQUIRED")
    left = int(deadline - monotonic())
    if left < 5:
        raise AgentError("AGENT_TIMEOUT")
    settings = settings.model_copy(
        update={"llm_timeout_seconds": min(left, settings.llm_timeout_seconds)}
    )
    tools = ["search_knowledge", "generate_report"]
    if intent.document_id:
        tools.append("summarize_document")
    schema = {
        "type": "object",
        "properties": {"tool": {"type": "string", "enum": tools}},
        "required": ["tool"],
        "additionalProperties": False,
    }
    request = GenerationRequest(
        messages=(
            Message(
                role="system",
                content=(
                    "Select one read-only workspace tool. Search for factual requests; "
                    "generate_report for report requests; summarize_document for an "
                    "explicitly selected document summary if available. "
                    "Never select a write action. Allowed tools: "
                    + ", ".join(tools)
                    + ". Return only the required JSON."
                ),
            ),
            Message(role="user", content=intent.instruction),
        )
    )
    result = build_provider(settings).complete(request, schema=schema)
    try:
        if result.finish_reason != "stop":
            raise ValueError
        chosen = Plan.model_validate(
            json.loads(result.content, object_pairs_hook=unique_object)
        )
        if chosen.tool not in tools:
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        raise LLMError("LLM_BAD_RESPONSE") from None
    return selected_plan(intent, chosen.tool), usage(result)


class GraphData(TypedDict, total=False):
    route: str
    plan: WorkflowPlanResult
    result: dict
    state: AgentState
    usage: list
    draft: bool


def execute_graph(factory, scope, intent, settings):
    # Import lazily to preserve the prior API even before dependencies are installed.
    from langgraph.graph import END, START, StateGraph
    from langsmith import tracing_context

    deadline = monotonic() + ACTIVE_TIMEOUT_SECONDS
    tools = ReadOnlyTools(factory, scope, settings)
    state = AgentState().transition("RUNNING")

    def check():
        if monotonic() >= deadline:
            raise AgentError("AGENT_TIMEOUT")

    def route(data):
        check()
        next_state = data["state"].step()
        if intent.operation == "prepare_internal_request":
            return {"route": "draft", "state": next_state}
        if intent.operation == "auto":
            plan, meta = plan_read(intent, settings, deadline)
            return {
                "route": "read",
                "plan": plan,
                "state": next_state,
                "usage": [
                    {"operation": "agent_plan", "meta": meta.model_dump(mode="json")}
                ],
            }
        return {
            "route": "read",
            "plan": selected_plan(intent, intent.operation),
            "state": next_state,
        }

    def read(data):
        check()
        plan = data["plan"]
        result = tools.invoke(plan.tool, plan.arguments)
        check()
        meta = getattr(result, "usage", None)
        events = data.get("usage", [])
        if meta is not None:
            events = [
                *events,
                {"operation": plan.tool, "meta": meta.model_dump(mode="json")},
            ]
        return {
            "state": data["state"].step(tool=True),
            "result": {"tool": plan.tool, "result": result.model_dump(mode="json")},
            "usage": events,
        }

    def draft(data):
        check()
        # No model and no external effect. Service creates the durable approval.
        return {"draft": True, "state": data["state"].step()}

    def finish(data):
        check()
        return {"state": data["state"].step()}

    flow = StateGraph(GraphData)
    flow.add_node("route", route)
    flow.add_node("read", read)
    flow.add_node("draft", draft)
    flow.add_node("finish", finish)
    flow.add_edge(START, "route")
    flow.add_conditional_edges(
        "route", lambda data: data["route"], {"read": "read", "draft": "draft"}
    )
    flow.add_edge("read", "finish")
    flow.add_edge("draft", "finish")
    flow.add_edge("finish", END)
    with tracing_context(enabled=False):
        return flow.compile().invoke(
            {"state": state, "usage": []}, config={"recursion_limit": 15}
        )
