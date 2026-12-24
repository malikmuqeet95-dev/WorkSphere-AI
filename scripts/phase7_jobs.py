"""Inspect or deliberately replay one durable ingestion job; no document text printed."""

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.db.session import get_session_factory
from app.ingestion.dispatch import job_query, publish_job
from app.ingestion.storage import ObjectStore, parsed_key
from app.models.entities import IngestionJob


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["verify", "replay"])
    parser.add_argument("--job-id", required=True, type=UUID)
    args = parser.parse_args()
    if args.action == "replay":
        if not publish_job(args.job_id):
            sys.exit("[FAIL] Job not eligible for parse replay")
        print("[PASS] Published targeted job")
        return
    with get_session_factory()() as db, db.begin():
        job, doc = db.execute(job_query().where(IngestionJob.id == args.job_id)).one()
        key = parsed_key(job.workspace_id, doc.id, job.index_generation)
        artifact = json.loads(ObjectStore().get(key))
        assert artifact["job_id"] == str(job.id)
        assert artifact["workspace_id"] == str(job.workspace_id)
        assert artifact["document_id"] == str(doc.id)
        assert artifact["source_sha256"] == doc.sha256
        assert (
            artifact["index_generation"] == job.index_generation == doc.index_generation
        )
        print("Document:", doc.filename)
        print(
            "Document state:",
            doc.status,
            "| Job state:",
            job.status,
            "| Published:",
            job.published_at is not None,
        )
        print("Parse result:", artifact["status"], "| Units:", len(artifact["units"]))
        if artifact["status"] != "PARSED":
            sys.exit("[FAIL] Parse rejected: " + artifact["error_code"])
        assert artifact["units"] and all(
            unit["text"].strip() and unit["locator"] for unit in artifact["units"]
        )
        print("[PASS] Scoped, generation-matched parsed artifact with source locators")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("[FAIL] Job or artifact unavailable; check worker and job ID.")
