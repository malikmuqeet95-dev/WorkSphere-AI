"""Create and validate a private Compose environment without printing secrets."""
import argparse
import getpass
import os
import re
import secrets
import stat
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
KEYS = ("DEPLOY_MODE", "PUBLIC_ORIGIN", "CADDY_SITE", "HTTP_PUBLISH",
        "HTTPS_PUBLISH", "EDGE_SUBNET", "PROXY_IP", "RELEASE_TAG",
        "POSTGRES_ADMIN_PASSWORD", "POSTGRES_PASSWORD", "AUTH_JWT_SECRET",
        "REDIS_PASSWORD", "S3_ACCESS_KEY", "S3_SECRET_KEY",
        "QDRANT_API_KEY", "SEAWEEDFS_ADMIN_PASSWORD", "LLM_PROVIDER",
        "LLM_MODEL", "LLM_ALLOW_CLOUD", "GROQ_API_KEY", "EDGE_DYNAMIC_RANGE")
SECRET_KEYS = KEYS[8:16]
TAG = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}")
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)


def routing(mode, origin):
    if mode == "stage":
        if origin != "http://localhost:8080":
            raise ValueError("Stage origin must be http://localhost:8080")
        return {
            "CADDY_SITE": "http://localhost",
            "HTTP_PUBLISH": "127.0.0.1:8080:80",
            "HTTPS_PUBLISH": "127.0.0.1:8443:443",
            "EDGE_SUBNET": "172.29.241.0/24",
            "EDGE_DYNAMIC_RANGE": "172.29.241.128/25",
            "PROXY_IP": "172.29.241.2",
        }
    if mode != "production":
        raise ValueError("Unknown deployment mode")
    parts = urlsplit(origin)
    # Exact HTTPS DNS hostname; no custom port, path, credentials, query or fragment.
    if not parts.hostname or not DOMAIN.fullmatch(parts.hostname) or origin != "https://" + parts.hostname:
        raise ValueError("Production origin must be https://your-public-dns-hostname")
    return {
        "CADDY_SITE": origin,
        "HTTP_PUBLISH": "80:80",
        "HTTPS_PUBLISH": "443:443",
        "EDGE_SUBNET": "172.29.242.0/24",
        "EDGE_DYNAMIC_RANGE": "172.29.242.128/25",
        "PROXY_IP": "172.29.242.2",
    }


def validate(values):
    if set(values) != set(KEYS):
        raise ValueError("Environment keys missing or unknown")
    mode, origin = values["DEPLOY_MODE"], values["PUBLIC_ORIGIN"]
    expected = routing(mode, origin)
    for key, value in expected.items():
        if values[key] != value:
            raise ValueError("Unsafe routing value: " + key)
    if not TAG.fullmatch(values["RELEASE_TAG"]):
        raise ValueError("Invalid release image tag")
    for key in SECRET_KEYS:
        needed = 96 if key == "AUTH_JWT_SECRET" else 32
        if not re.fullmatch(r"[a-f0-9]{%d,128}" % needed, values[key]):
            raise ValueError("Invalid generated secret: " + key)
    if len({values[k] for k in SECRET_KEYS}) != len(SECRET_KEYS):
        raise ValueError("Secrets must be distinct")
    if values["LLM_PROVIDER"] == "disabled":
        if (values["LLM_ALLOW_CLOUD"], values["LLM_MODEL"], values["GROQ_API_KEY"]) != ("false", "", ""):
            raise ValueError("Disabled provider must have no key or model")
    elif values["LLM_PROVIDER"] == "groq":
        if values["LLM_ALLOW_CLOUD"] != "true" or values["LLM_MODEL"] not in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
            raise ValueError("Groq requires explicit cloud opt-in and supported model")
        if not re.fullmatch(r"gsk_[A-Za-z0-9_-]{20,200}", values["GROQ_API_KEY"]):
            raise ValueError("Invalid Groq credential format")
    else:
        raise ValueError("Unsupported production provider")
    return values


def private_path(file):
    path = Path(file).expanduser().resolve()
    if path.is_relative_to(ROOT):
        raise ValueError("Keep secret environment outside the repository")
    return path


def read_env(file):
    path = private_path(file)
    if not path.is_file():
        raise ValueError("Private environment file does not exist")
    if os.name != "nt" and stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("Require chmod 600 on environment file")
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        # Reject Compose expansion, quote parsing, whitespace, and ambiguous keys.
        if not sep or key in values or not re.fullmatch(r"[A-Z0-9_]+", key) or not re.fullmatch(
            r"[A-Za-z0-9.:/_-]*", value
        ):
            raise ValueError("Invalid environment syntax (value redacted)")
        values[key] = value
    return validate(values)


def initialize(file, mode, origin, release_tag, groq_key="", model="openai/gpt-oss-120b"):
    path = private_path(file)
    values = {"DEPLOY_MODE": mode, "PUBLIC_ORIGIN": origin,
              "RELEASE_TAG": release_tag, **routing(mode, origin)}
    values.update({key: secrets.token_hex(48 if key == "AUTH_JWT_SECRET" else 32)
                   for key in SECRET_KEYS})
    values.update(LLM_PROVIDER="groq" if groq_key else "disabled",
                  LLM_MODEL=model if groq_key else "",
                  LLM_ALLOW_CLOUD="true" if groq_key else "false", GROQ_API_KEY=groq_key)
    validate(values)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                   "w", encoding="utf-8", newline="\n") as output:
        output.write("".join(f"{key}={values[key]}\n" for key in KEYS))
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    init = sub.add_parser("init")
    init.add_argument("--file", required=True)
    init.add_argument("--mode", choices=["stage", "production"], required=True)
    init.add_argument("--origin", required=True)
    init.add_argument("--release-tag", required=True)
    init.add_argument("--enable-groq", action="store_true")
    check = sub.add_parser("check")
    check.add_argument("--file", required=True)
    args = parser.parse_args()
    if args.action == "init":
        # No plaintext CLI secret arguments or echo.
        key = getpass.getpass("Groq key (approved synthetic data only, hidden): ") if args.enable_groq else ""
        if args.enable_groq and not key:
            raise ValueError("Groq key required")
        values = initialize(args.file, args.mode, args.origin, args.release_tag, key)
        print("[CREATE] Private environment (existing file never overwritten)")
    else:
        values = read_env(args.file)
    print("[PASS] Mode:", values["DEPLOY_MODE"])
    print("[PASS] Public origin:", values["PUBLIC_ORIGIN"])
    print("[PASS] Image tag:", values["RELEASE_TAG"])
    print("[PASS] Provider:", values["LLM_PROVIDER"], "cloud opt-in:", values["LLM_ALLOW_CLOUD"])
    print("[PASS] Unique secrets; credential values not printed")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError):
        raise SystemExit("[FAIL] Environment invalid, unsafe path, or already exists; review instructions.") from None
