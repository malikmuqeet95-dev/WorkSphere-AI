"""Initialize private bucket, then demonstrate verified round trip."""

import hashlib
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ingestion.storage import ObjectStore


def main():
    store = ObjectStore()
    store.initialize()
    key = f"phase7-smoke/{uuid4()}"
    data = b"WorkSphere Phase 7 storage smoke test"
    try:
        store.put(key, data, "text/plain")
        assert (
            store.get(
                key,
                expected_size=len(data),
                expected_sha=hashlib.sha256(data).hexdigest(),
            )
            == data
        )
        print("[PASS] Private bucket, verified write/read")
    finally:
        store.delete(key)
    print("[PASS] Smoke object removed")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("[FAIL] Storage smoke test failed; check service and configuration.")
