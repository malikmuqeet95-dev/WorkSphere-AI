"""Stateless Streamable HTTP MCP subset. No arbitrary URLs or model dispatch."""

import json
import os
import re
from time import monotonic
from typing import Literal
from uuid import UUID

import httpx
from pydantic import Field

from app.agents.contracts import (
    AgentError,
    DocumentSummaryInput,
    KnowledgeSearchInput,
    ShortText,
)
from app.agents.knowledge import document_snapshot
from app.agents.runner import ReadOnlyTools
from app.llm.structured import unique_object
from app.schemas.workspace import Input

VERSION = "2025-06-18"


class Metadata(Input):
    document_id: UUID


class ReportInfo(Input):
    pass


class Call(Input):
    name: ShortText
    arguments: dict


class Rpc(Input):
    jsonrpc: Literal["2.0"]
    id: int | str | None = None
    method: ShortText
    params: dict = Field(default_factory=dict)


SCHEMAS = {
    "search_knowledge": KnowledgeSearchInput,
    "summarize_document": DocumentSummaryInput,
    "document_metadata": Metadata,
    "report_info": ReportInfo,
}


def specs():
    return [
        dict(
            name=name,
            inputSchema=model.model_json_schema(),
            annotations={"readOnlyHint": True, "destructiveHint": False},
        )
        for name, model in SCHEMAS.items()
    ]


def invoke(factory, scope, settings, call):
    if call.name not in SCHEMAS:
        raise AgentError("DENIED")
    args = SCHEMAS[call.name].model_validate_json(json.dumps(call.arguments))
    if call.name == "report_info":
        return {"formats": ["structured"], "max_sources": 5, "requires_citations": True}
    if call.name == "document_metadata":
        count, chunks = document_snapshot(factory, scope, args.document_id)
        if not chunks:
            raise AgentError("UNAVAILABLE")
        return dict(
            filename=chunks[0].filename,
            chunks=count,
            generation=chunks[0].index_generation,
        )
    return (
        ReadOnlyTools(factory, scope, settings)
        .invoke(call.name, call.arguments)
        .model_dump(mode="json")
    )


def respond(rpc, execute):
    base = dict(jsonrpc="2.0", id=rpc.id)
    if rpc.method == "notifications/initialized" and rpc.id is None:
        return None
    if rpc.method == "initialize":
        result = dict(
            protocolVersion=VERSION,
            capabilities={"tools": {}},
            serverInfo=dict(name="WorkSphere", version="1.3.0"),
        )
    elif rpc.method == "tools/list":
        result = {"tools": specs()}
    elif rpc.method == "tools/call":
        try:
            value = execute(Call.model_validate(rpc.params))
            result = {
                "content": [{"type": "text", "text": json.dumps(value)}],
                "isError": False,
            }
        except Exception:
            return dict(**base, error=dict(code=-32602, message="Tool unavailable"))
    else:
        return dict(**base, error=dict(code=-32601, message="Unsupported method"))
    return dict(**base, result=result)


def endpoint(wid):
    # The deployment pins a single trusted server per tenant. No discovery by URL.
    url = json.loads(os.environ.get("WS_MCP_ENDPOINTS", "{}")).get(str(wid), "")
    if not re.fullmatch(
        r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/[a-zA-Z0-9_/-]+|http://127\.0\.0\.1:[0-9]{2,5}/[a-zA-Z0-9_/-]+",
        url,
    ):
        raise AgentError("DISABLED")
    return url


def remote(url, token, allowed, call=None, transport=None):
    deadline = monotonic() + 15
    with httpx.Client(
        transport=transport,
        timeout=4,
        trust_env=False,
        follow_redirects=False,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": VERSION,
            "Accept-Encoding": "identity",
        },
    ) as client:

        def send(i, method, params):
            msg = dict(jsonrpc="2.0", method=method, params=params)
            if i:
                msg["id"] = i
            if monotonic() >= deadline:
                raise AgentError("TIMEOUT")
            with client.stream("POST", url, json=msg) as response:
                response.raise_for_status()
                if not i:
                    return
                if response.headers.get("content-encoding", "identity") != "identity":
                    raise AgentError("ENCODING")
                buf = bytearray()
                for part in response.iter_bytes():
                    if len(buf) + len(part) > 65536 or monotonic() > deadline:
                        raise AgentError("LIMIT")
                    buf.extend(part)
            data = json.loads(buf, object_pairs_hook=unique_object)
            if data.get("id") != i or data.get("jsonrpc") != "2.0" or "error" in data:
                raise AgentError("INVALID")
            return data["result"]

        hello = send(
            1,
            "initialize",
            dict(
                protocolVersion=VERSION,
                capabilities={},
                clientInfo={"name": "WorkSphere", "version": "1.3.0"},
            ),
        )
        if hello["protocolVersion"] != VERSION or "tools" not in hello["capabilities"]:
            raise AgentError("PROTOCOL")
        send(None, "notifications/initialized", {})
        tools = send(2, "tools/list", {})["tools"]
        safe = [
            s["name"]
            for s in specs()
            if s["name"] in allowed
            and [t for t in tools if t.get("name") == s["name"]] == [s]
        ]
        if not call:
            return {
                "enabled": safe,
                "blocked": len(tools) - len(safe),
                "capability": "read-only",
            }
        if call.name not in safe:
            raise AgentError("DENIED")
        SCHEMAS[call.name].model_validate_json(json.dumps(call.arguments))
        response = send(3, "tools/call", call.model_dump(mode="json"))
        content = response["content"]
        if (
            response.get("isError")
            or len(content) != 1
            or content[0].get("type") != "text"
        ):
            raise AgentError("INVALID")
        return {
            "untrusted_text": ShortOutput.model_validate(
                {"value": content[0]["text"]}
            ).value
        }


class ShortOutput(Input):
    value: str = Field(max_length=16000)
