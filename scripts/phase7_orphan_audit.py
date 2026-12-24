"""Read-only review of old unregistered storage prefixes; never delete by default."""
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.db.session import get_session_factory
from app.ingestion.storage import ObjectStore
from app.models.entities import Document
from sqlalchemy import select


def main():
    store = ObjectStore()
    cutoff = datetime.now(UTC) - timedelta(hours=24)
    candidates = set()
    with get_session_factory()() as db, db.begin():
        registered = set(db.execute(select(Document.workspace_id, Document.id)).all())
    for page in store.client.get_paginator("list_objects_v2").paginate(
        Bucket=store.bucket, Prefix="workspaces/"
    ):
        for entry in page.get("Contents", []):
            parts = entry["Key"].split("/")
            if len(parts) < 5 or parts[2] != "documents" or entry["LastModified"] >= cutoff:
                continue
            try:
                pair = (UUID(parts[1]), UUID(parts[3]))
            except ValueError:
                continue
            if pair not in registered:
                candidates.add(pair)
    for wid, did in sorted(candidates):
        print(f"Review candidate: workspace={wid} document={did}")
    print(f"[PASS] Read-only orphan audit: {len(candidates)} candidate prefixes; none deleted")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("[FAIL] Orphan audit unavailable")
