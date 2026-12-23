"""Generate the local signing secret once; never print or overwrite it."""

import os
import subprocess
from pathlib import Path
from secrets import token_urlsafe

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
KEY = "AUTH_JWT_SECRET"


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=False)


def main():
    path = ROOT / ".env"
    if not path.is_file():
        raise SystemExit("[STOP] Expected existing project .env")
    if git("check-ignore", "-q", ".env").returncode != 0:
        raise SystemExit("[STOP] .env is not ignored by Git")
    if git("ls-files", "--error-unmatch", ".env").returncode == 0:
        raise SystemExit("[STOP] .env is tracked by Git")
    values = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
    if KEY in values:
        raw = values[KEY] or ""
        if len(raw.encode("utf-8")) < 48 or raw.startswith(("change", "replace", "<")):
            raise SystemExit("[STOP] Existing key is invalid; correct it privately")
        if KEY in os.environ and os.environ[KEY] != raw:
            raise SystemExit(
                "[STOP] Conflicting environment override; resolve privately"
            )
        print("[KEEP] Existing local signing key; no value displayed")
        return
    if KEY in os.environ:
        raise SystemExit("[STOP] Existing process override; resolve privately")
    with path.open("ab") as output:
        output.write(
            (
                "\n# Phase 5 local JWT signing secret\n"
                + KEY
                + "="
                + token_urlsafe(64)
                + "\n"
            ).encode("ascii")
        )
    print("[SUCCESS] Local signing key configured. No value displayed.")


if __name__ == "__main__":
    main()
