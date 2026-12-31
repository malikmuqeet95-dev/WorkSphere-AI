"""Explicit synthetic smoke test for the multi-document path."""

import os

import pytest
from test_lifecycle_postgres import context, engine

from app.agents.contracts import ToolScope
from app.agents.studio import Plan, run_graph
from app.ingestion import lifecycle
from app.ingestion.validation import validate_upload
from app.llm.config import LLMSettings
from app.services import workspace as workspace_service

assert engine and context


@pytest.mark.skipif(os.getenv("WS_EVAL_LOCAL") != "1", reason="Opt-in Ollama smoke")
def test_inference(context):
    factory, store, index, uid, wid = context
    ids = []
    for region, days in [("North", 30), ("South", 60)]:
        receipt = validate_upload(
            region + ".txt", f"{region} policy requires {days} days of notice.".encode()
        )
        did = receipt.document_id
        store.objects[f"workspaces/{wid}/documents/{did}/original"] = (
            f"{region} policy requires {days} days of notice.".encode()
        )
        with factory() as db:
            job = workspace_service.register_uploaded_document(db, uid, wid, receipt)
        assert lifecycle.run_job(job.job_id) == "SUCCEEDED"
        ids.append(did)
    plan = Plan(
        name="Policy review",
        documents=ids,
        local=True,
        nodes=[
            {"op": op}
            for op in "start search analysis report approval internal end".split()
        ],
    )
    result = run_graph(
        factory,
        ToolScope(uid, wid),
        plan,
        "Compare the North and South notice periods. Cite both sources.",
        LLMSettings(
            _env_file=None,
            llm_provider="ollama",
            llm_model="llama3.2:3b",
            llm_temperature=0,
        ),
    )
    print("STUDIO_EVIDENCE", result.model_dump_json())
    assert (
        result.action == "internal"
        and result.report
        and all(d in result.text for d in ["30", "60"])
    )
