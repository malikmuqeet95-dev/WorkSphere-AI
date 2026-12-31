"""Fixed-origin delivery adapters. An uncertain POST is never replayed."""

import json
import os
import re
from datetime import timedelta
from time import monotonic
from typing import Literal
from urllib.parse import quote
from uuid import UUID

import httpx
from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, model_validator

from app.agents import mcp
from app.agents.contracts import AgentError
from app.models.entities import Automation
from app.schemas.workspace import Input
from app.services import workspace as workspace_service

PATTERNS = {
    "slack": r"[CG][A-Z0-9]{6,30}",
    "ticket": r"[A-Za-z0-9_-]{1,60}/[A-Za-z0-9_-]{1,80}",
    "calendar": r"primary|[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+",
    "email": r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+",
}


class Grant(Input):
    provider: Literal["slack", "ticket", "email", "calendar", "mcp"]
    destination: str = Field(min_length=1, max_length=160)
    credential: SecretStr = Field(min_length=10, max_length=5000)
    sender: str | None = None
    tools: list[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def valid(self):
        if self.provider == "mcp":
            if (
                not self.tools
                or set(self.tools) - mcp.SCHEMAS.keys()
                or self.destination != "configured"
            ):
                raise ValueError("Invalid tools")
        elif not re.fullmatch(PATTERNS[self.provider], self.destination) or self.tools:
            raise ValueError("Invalid destination")
        if self.provider == "email":
            if not re.fullmatch(PATTERNS["email"], self.sender or ""):
                raise ValueError("Sender required")
        elif self.sender:
            raise ValueError("Unexpected sender")
        if not re.fullmatch(r"[!-~]+", self.credential.get_secret_value()):
            raise ValueError("Invalid token")
        return self


def binding(row):
    return (
        json.dumps(
            [
                str(row.id),
                str(row.owner_id),
                str(row.workspace_id),
                {k: v for k, v in row.data.items() if k != "sealed"},
            ],
            sort_keys=True,
        ).encode()
        + b"\n"
    )


def seal(row, secret):
    try:
        return (
            Fernet(os.environ["WS_CONNECTOR_KEY"].encode())
            .encrypt(binding(row) + secret.encode())
            .decode()
        )
    except Exception:
        raise workspace_service.Conflict("Encryption unavailable") from None


def token(row):
    try:
        msg = Fernet(os.environ["WS_CONNECTOR_KEY"].encode()).decrypt(
            row.data["sealed"].encode()
        )
        prefix = binding(row)
        if not msg.startswith(prefix):
            raise ValueError
        return msg[len(prefix) :].decode()
    except Exception:
        raise workspace_service.Conflict("Credential unavailable") from None


def channel(db, wid, actor, cid):
    row = db.get(Automation, UUID(str(cid)))
    if (
        not row
        or row.kind != "channel"
        or row.workspace_id != wid
        or row.owner_id != actor
        or row.status != "ACTIVE"
    ):
        raise workspace_service.NotFound("Connection unavailable")
    workspace_service.access(db, actor, wid, admin=True)
    return row


def proposal(config, title, text, key, start=None, reply=None):
    provider = config["provider"]
    dest = config["destination"]
    title = " ".join(title.splitlines())
    if provider == "email":
        body = {"from": config["sender"], "to": [dest], "subject": title, "text": text}
        if reply:
            if not re.fullmatch(r"<[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+>", reply):
                raise workspace_service.Conflict()
            body["headers"] = {"In-Reply-To": reply}
        return body
    if provider == "slack":
        return dict(
            channel=dest,
            text=text,
            mrkdwn=False,
            unfurl_links=False,
            unfurl_media=False,
            client_msg_id=str(key),
        )
    if provider == "calendar":
        if not start:
            raise workspace_service.Conflict("Event start required")
        return dict(
            id=key.hex,
            summary=title,
            description=text,
            start={"dateTime": start.isoformat()},
            end={"dateTime": (start + timedelta(minutes=30)).isoformat()},
        )
    if provider == "ticket":
        return {
            "title": title,
            "body": text + "\n\n<!-- worksphere-" + key.hex + " -->",
        }
    raise workspace_service.Conflict()


def endpoint(provider, dest):
    return {
        "email": "https://api.resend.com/emails",
        "slack": "https://slack.com/api/chat.postMessage",
        "ticket": "https://api.github.com/repos/" + dest + "/issues",
        "calendar": "https://www.googleapis.com/calendar/v3/calendars/"
        + quote(dest, safe="")
        + "/events",
    }[provider]


def request(method, url, secret, *, transport=None, **kw):
    deadline = monotonic() + 16
    with httpx.Client(
        transport=transport,
        trust_env=False,
        timeout=8,
        follow_redirects=False,
        headers={"Authorization": "Bearer " + secret, "Accept-Encoding": "identity"},
    ) as client:
        with client.stream(method, url, **kw) as response:
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity") != "identity":
                raise AgentError("UNAVAILABLE")
            data = bytearray()
            for part in response.iter_bytes():
                if len(data) + len(part) > 262144 or monotonic() > deadline:
                    raise AgentError("LIMIT")
                data.extend(part)
            return json.loads(data)


def deliver(action, secret, transport=None):
    p = action["provider"]
    headers = {"Idempotency-Key": action["id"]} if p == "email" else {}
    result = request(
        "POST",
        endpoint(p, action["destination"]),
        secret,
        transport=transport,
        headers=headers,
        json=action["body"],
    )
    if p == "slack" and result.get("ok") is not True:
        raise AgentError("DENIED")
    value = result[{"slack": "ts", "ticket": "number"}.get(p, "id")]
    if type(value) not in (str, int):
        raise AgentError("UNCONFIRMED")
    ref = str(value)
    if not re.fullmatch("[a-zA-Z0-9._-]{1,128}", ref):
        raise AgentError("UNCONFIRMED")
    return ref


def read(data, secret, number, transport=None):
    dest = data["destination"]
    if data["provider"] == "ticket":
        ticket = request(
            "GET",
            endpoint("ticket", dest) + "/" + str(number),
            secret,
            transport=transport,
        )
        return {
            "number": number,
            "state": ticket["state"],
            "title": ticket["title"][:200],
        }
    if data["provider"] == "slack":
        result = request(
            "GET",
            "https://slack.com/api/conversations.history",
            secret,
            params={"channel": dest, "limit": 5},
            transport=transport,
        )
        return {"messages": [m["text"][:800] for m in result["messages"][:5]]}
    raise AgentError("UNSUPPORTED")


def reconcile(action, secret, reference, transport=None):
    """A receipt can close an unknown submission, never authorize a resend."""
    provider = action["provider"]
    dest = action["destination"]
    url = endpoint(provider, dest)
    body = action["body"]
    if provider == "slack":
        result = request(
            "GET",
            "https://slack.com/api/conversations.history",
            secret,
            params={
                "channel": dest,
                "oldest": reference,
                "latest": reference,
                "inclusive": "true",
                "limit": 1,
            },
            transport=transport,
        )
        return any(
            m.get("ts") == reference
            and m.get("client_msg_id") == action["id"]
            and m.get("text") == body["text"]
            for m in result["messages"]
        )
    if provider == "ticket" and not reference.isdigit():
        return False
    if provider == "calendar" and reference != body["id"]:
        return False
    result = request("GET", url + "/" + reference, secret, transport=transport)
    if provider == "ticket":
        return (
            str(result["number"]) == reference
            and result["body"] == body["body"]
            and result["title"] == body["title"]
        )
    if provider == "email":
        return result["id"] == reference and all(
            result.get(k) == body[k] for k in ("from", "to", "subject", "text")
        )
    return result.get("status") != "cancelled" and all(
        result.get(k) == body[k]
        for k in ("id", "summary", "description", "start", "end")
    )
