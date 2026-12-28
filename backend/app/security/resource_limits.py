"""Aggregate per-account resource budgets; no user-supplied key dimensions."""

from app.core.auth_rate_limit import consume, counter_key

# Route templates (never request path or workspace id) are server-owned.
RULES = {
    ("POST", "/workspaces"): ("workspace-create", 10),
    ("POST", "/workspaces/{wid}/documents"): ("upload", 20),
    ("GET", "/workspaces/{wid}/documents/{did}/download"): ("download", 30),
    ("POST", "/workspaces/{wid}/documents/{did}/retry"): ("retry", 10),
    ("DELETE", "/workspaces/{wid}/documents/{did}"): ("delete", 15),
    ("POST", "/workspaces/{wid}/members"): ("membership", 20),
    ("DELETE", "/workspaces/{wid}/members/{uid}"): ("membership", 20),
    ("POST", "/workspaces/{wid}/search"): ("ai-resource", 50),
    ("POST", "/workspaces/{wid}/conversations/{cid}/messages/stream"): (
        "ai-resource",
        50,
    ),
    ("POST", "/workspaces/{wid}/agent-runs"): ("ai-resource", 50),
}


def enforce_resource(client, auth, actor, method, route):
    rule = RULES.get((method, route.removeprefix("/api/v1")))
    if rule is None:
        return
    name, limit = rule
    consume(
        client,
        counter_key(auth, "resource-v1-" + name, str(actor)),
        maximum=limit,
        seconds=60,
    )
