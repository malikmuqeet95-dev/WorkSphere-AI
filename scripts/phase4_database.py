"""Safe local migration commands, run from the project root."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.db.migration_support import (  # noqa: E402
    preflight,
    project_engine,
    require_local_dev,
    run_revision,
    verify_cycle,
    verify_schema,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["preflight", "cycle", "upgrade", "verify"])
    args = parser.parse_args()
    engine = project_engine()
    require_local_dev(engine)
    if args.action == "preflight":
        preflight(engine)
    elif args.action == "cycle":
        verify_cycle(engine)
    elif args.action == "upgrade":
        preflight(engine)
        run_revision(engine, "upgrade", "head")
        verify_schema(engine)
    else:
        verify_schema(engine)


if __name__ == "__main__":
    main()
