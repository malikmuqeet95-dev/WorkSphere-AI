"""Authenticated service checks, no data or credentials printed."""

import sys


def main():
    from sqlalchemy import text

    from app.core.auth_rate_limit import get_rate_redis
    from app.db.session import get_engine
    from app.ingestion.storage import ObjectStore
    from app.ingestion.vectors import VectorIndex

    with get_engine().connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1
        assert connection.execute(
            text(
                "SELECT NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).scalar_one()
    print("[PASS] PostgreSQL authenticated; application role is not privileged")
    assert get_rate_redis().ping()
    print("[PASS] Redis authenticated")
    store = ObjectStore()
    store.client.head_bucket(Bucket=store.bucket)
    print("[PASS] Private S3 bucket authenticated")
    vector = VectorIndex()
    assert vector.client.collection_exists(vector.collection)
    print("[PASS] Qdrant collection authenticated")
    if "--worker" in sys.argv:
        from app.ingestion.celery_app import celery_app

        replies = celery_app.control.ping(timeout=10)
        assert replies and any(
            "pong" == value.get("ok") for reply in replies for value in reply.values()
        )
        print("[PASS] Celery worker broker round-trip")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("[FAIL] Dependency or worker check failed") from None
