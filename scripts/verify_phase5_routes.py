"""Check the actual OpenAPI contract without sending credentials or requests."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def main():
    from app.main import app

    spec = app.openapi()
    auth = {
        ("/auth/register", "post"),
        ("/auth/login", "post"),
        ("/auth/refresh", "post"),
        ("/auth/logout", "post"),
        ("/auth/me", "get"),
        ("/auth/me", "patch"),
    }
    ws = {
        ("/workspaces", "post"),
        ("/workspaces", "get"),
        ("/workspaces/{wid}", "get"),
        ("/workspaces/{wid}", "patch"),
        ("/workspaces/{wid}/members", "get"),
        ("/workspaces/{wid}/members", "post"),
        ("/workspaces/{wid}/members/{uid}", "delete"),
    }
    docs = {
        ("/workspaces/{wid}/documents", "get"),
        ("/workspaces/{wid}/documents/{did}", "get"),
        ("/workspaces/{wid}/documents/{did}", "delete"),
        ("/workspaces/{wid}/documents/{did}/retry", "post"),
    }
    protected = ws | docs | {("/auth/me", "get"), ("/auth/me", "patch")}
    for path, method in sorted(auth | ws | docs):
        operation = spec["paths"]["/api/v1" + path][method]
        if (path, method) in protected:
            assert operation.get("security"), (method, path, "missing bearer security")
        print(f"[PASS] {method.upper():6} /api/v1{path}")
    for path in ("/health", "/ready", "/version"):
        assert "get" in spec["paths"]["/api/v1" + path]
    print(
        "[SUCCESS] 17 Phase 5 operations; 13 bearer-protected operations; 3 existing system operations."
    )


if __name__ == "__main__":
    main()
