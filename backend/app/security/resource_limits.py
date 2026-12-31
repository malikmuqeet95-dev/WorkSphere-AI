"""Aggregate per-account resource budgets; no user-supplied key dimensions."""

from app.core.auth_rate_limit import consume, counter_key

# Route templates (never request path or workspace id) are server-owned.
RULES = {
    ("POST", "/workspaces/{wid}/studio/runs"): ("studio-run", 10),
    ("POST", "/workspaces/{wid}/studio/mcp"): ("studio-mcp", 30),
    ("POST", "/workspaces/{wid}/studio/channels/{cid}/read"): ("studio-read", 15),
    ("GET", "/workspaces/{wid}/comparison"): ("comparison", 20),
    ("POST", "/workspaces/{wid}/connectors"): ("connect", 10),
    ("POST", "/workspaces/{wid}/connectors/{cid}/sync"): ("sync", 10),
    ("POST", "/workspaces/{wid}/documents/{did}/reindex"): ("reindex", 10),
    ("GET", "/workspaces/{wid}/documents/{did}/preview"): ("preview", 40),
    ("POST", "/invitations/accept"): ("accept", 20),
    ("POST", "/workspaces/{wid}/invitations"): ("membership", 20),
    ("PATCH", "/workspaces/{wid}/members/{uid}"): ("membership", 20),
    ("POST", "/workspaces/{wid}/documents/{did}/versions"): ("upload", 20),
    ("GET", "/workspaces/{wid}/exports/{kind}/{item}"): ("export", 20),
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
