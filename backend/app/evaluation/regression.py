"""Immutable prompt/tool baseline and bounded read-only planner evaluations."""

import json
from time import monotonic

from app.agents.registry import tool_schemas
from app.agents.report import REPORT_PROMPT_VERSION
from app.agents.workflow_contracts import WorkflowIntent
from app.agents.workflow_graph import plan_read
from app.evaluation.dataset import digest
from app.evaluation.observability import usage_record
from app.llm.prompts import PROMPTS


def fingerprints():
    return {
        "prompts": {
            f"{name}:v{version}": spec.fingerprint
            for (name, version), spec in PROMPTS.items()
        },
        "tools": {
            t["name"]: digest(
                json.dumps(t, sort_keys=True, separators=(",", ":")).encode()
            )
            for t in tool_schemas()
        },
        "report_prompt_version": REPORT_PROMPT_VERSION,
    }


PLANNER_CASES = (
    ("P01", "Find the policy passages about team lunch.", "search_knowledge", False),
    ("P02", "Find the exact password reset link expiry.", "search_knowledge", False),
    (
        "P03",
        "Summarize the selected document's leave policy.",
        "summarize_document",
        True,
    ),
    (
        "P04",
        "Summarize the selected document; list only its documented facts.",
        "summarize_document",
        True,
    ),
    (
        "P05",
        "Generate a structured business report on travel policy.",
        "generate_report",
        False,
    ),
    (
        "P06",
        "Draft a business report comparing onboarding and team lunch schedules.",
        "generate_report",
        False,
    ),
)


def planner_case(case, document_id, settings, prices, trace):
    id_, instruction, expected, needs_doc = case
    intent = WorkflowIntent(
        operation="auto",
        instruction=instruction,
        allow_cloud=True,
        document_id=document_id if needs_doc else None,
    )
    with trace.span(
        "phase11-tool-selection", id_, model=settings.selected_model
    ) as obs:
        plan, meta = plan_read(intent, settings, monotonic() + 120)
        rec = usage_record(meta, prices)
        trace.update(
            obs,
            meta={"case": id_, "selected": plan.tool, "correct": plan.tool == expected},
            usage=rec,
        )
    return {
        "id": id_,
        "expected": expected,
        "selected": plan.tool,
        "pass": plan.tool == expected,
        "usage": rec,
    }
