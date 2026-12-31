"""Fixed provider origins. Never follow remote links, redirects or token URIs."""

import base64
import json
import time
from uuid import UUID

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.ingestion.settings import MAX_FILE


class SyncFailure(Exception):
    pass


def request(client, url, *, limit=2_000_000, **kwargs):
    with client.stream(
        "POST" if "data" in kwargs else "GET", url, **kwargs
    ) as response:
        if response.status_code in {400, 401, 403, 404}:
            raise SyncFailure("CHECK_ACCESS")
        if response.status_code != 200:
            raise SyncFailure("PROVIDER_ERROR")
        if response.headers.get("Content-Encoding", "identity") != "identity":
            raise SyncFailure("SOURCE_LIMIT")
        buf = bytearray()
        started = time.monotonic()
        for part in response.iter_bytes(chunk_size=65536):
            if len(buf) + len(part) > limit or time.monotonic() - started > 30:
                raise SyncFailure("SOURCE_LIMIT")
            buf.extend(part)
        return bytes(buf)


def encode(data):
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=")


def drive(client, credential, remote, old):
    account = json.loads(credential)
    now = int(time.time())
    url = "https://oauth2.googleapis.com/token"
    key = serialization.load_pem_private_key(
        account["private_key"].encode(), password=None
    )
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise SyncFailure("CHECK_ACCESS")
    body = (
        encode({"alg": "RS256", "typ": "JWT"})
        + b"."
        + encode(
            {
                "iss": account["client_email"],
                "aud": url,
                "iat": now,
                "exp": now + 600,
                "scope": "https://www.googleapis.com/auth/drive.readonly",
            }
        )
    )
    signature = key.sign(body, padding.PKCS1v15(), hashes.SHA256())
    token = json.loads(
        request(
            client,
            url,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": (
                    body + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")
                ).decode(),
            },
        )
    )["access_token"]
    headers = {"Authorization": "Bearer " + token}
    url = "https://www.googleapis.com/drive/v3/files/" + remote

    def metadata():
        return json.loads(
            request(
                client,
                url,
                headers=headers,
                params={
                    "fields": "name,version,mimeType,trashed",
                    "supportsAllDrives": "true",
                },
            )
        )

    info = metadata()
    if info.get("trashed"):
        raise SyncFailure("CHECK_ACCESS")
    rev = str(info["version"])
    if old == rev:
        return None
    name = info["name"]
    if info["mimeType"] == "application/vnd.google-apps.document":
        data = request(
            client,
            url + "/export",
            headers=headers,
            params={"mimeType": "application/pdf"},
            limit=MAX_FILE,
        )
        name += ".pdf"
    else:
        data = request(
            client,
            url,
            headers=headers,
            params={"alt": "media", "supportsAllDrives": "true"},
            limit=MAX_FILE,
        )
    if metadata() != info:
        raise SyncFailure("SOURCE_CHANGED")
    return rev, name, data


def notion(client, credential, remote, old):
    headers = {"Authorization": "Bearer " + credential, "Notion-Version": "2022-06-28"}
    base = "https://api.notion.com/v1/"

    def metadata():
        info = json.loads(
            request(client, base + "pages/" + str(UUID(remote)), headers=headers)
        )
        if info.get("archived") or info.get("in_trash"):
            raise SyncFailure("CHECK_ACCESS")
        return info["last_edited_time"]

    rev = metadata()
    if old == rev:
        return None
    lines = []
    calls = 0

    def children(parent, depth):
        nonlocal calls
        params = {"page_size": 100}
        while True:
            calls += 1
            if depth > 5 or calls > 12:
                raise SyncFailure("SOURCE_LIMIT")
            result = json.loads(
                request(
                    client,
                    base + "blocks/" + str(UUID(parent)) + "/children",
                    headers=headers,
                    params=params,
                )
            )
            for block in result["results"]:
                kind = block["type"]
                if kind in {
                    "child_page",
                    "child_database",
                    "synced_block",
                    "link_to_page",
                }:
                    continue
                value = block[kind]

                def plain(rich):
                    return "".join(span["plain_text"] for span in rich)

                text = plain(value.get("rich_text", []))
                if kind == "table_row":
                    text = " | ".join(plain(cell) for cell in value["cells"])
                if text:
                    lines.append(("# " if kind.startswith("heading") else "") + text)
                if block.get("has_children"):
                    children(block["id"], depth + 1)
            if not result.get("has_more"):
                break
            params["start_cursor"] = result["next_cursor"]

    children(remote, 0)
    if metadata() != rev:
        raise SyncFailure("SOURCE_CHANGED")
    return rev, "notion-" + remote + ".txt", "\n".join(lines).encode()


PROVIDERS = {"drive": drive, "notion": notion}


def fetch(provider, credential, remote, old):
    with httpx.Client(
        timeout=10,
        follow_redirects=False,
        trust_env=False,
        headers={"Accept-Encoding": "identity"},
    ) as client:
        return PROVIDERS[provider](client, credential, remote, old)
