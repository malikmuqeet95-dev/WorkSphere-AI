
import sys
from pathlib import Path

from sqlalchemy import text


ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "backend"))

from app.db.session import (  # noqa: E402
    dispose_engine,
    get_engine,
    get_session_factory,
)


def main() -> int:
    print("=" * 60)
    print("WORKSPHERE AI - DATABASE CONNECTION VERIFICATION")
    print("=" * 60)

    try:
        engine = get_engine()

        print("[PASS] SQLAlchemy engine initialized")
        print("Dialect:", engine.dialect.name)
        print("Driver:", engine.dialect.driver)

        with engine.connect() as connection:
            result = connection.execute(
                text("SELECT 1")
            ).scalar_one()

            if result != 1:
                raise RuntimeError("Unexpected query result")

            print("[PASS] PostgreSQL SELECT 1")

            database = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()

            print("Database:", database)

            version = connection.execute(
                text("SHOW server_version")
            ).scalar_one()

            print("PostgreSQL version:", version)

        with get_session_factory()() as session:
            result = session.execute(
                text("SELECT 1")
            ).scalar_one()

            if result != 1:
                raise RuntimeError("Session query failed")

            print("[PASS] SQLAlchemy session query")

        print("Connection pool:", engine.pool.status())

        print("-" * 60)
        print("[SUCCESS] Database connectivity verified.")

        return 0

    except Exception as exc:
        print("[FAIL]", type(exc).__name__)
        return 1

    finally:
        dispose_engine()


if __name__ == "__main__":
    sys.exit(main())
