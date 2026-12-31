"""Maintenance-window backup and isolated PostgreSQL restore rehearsal."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tarfile
import time
from uuid import uuid4

from phase13_env import ROOT
from phase13_stack import compose_command, run

DATA = ("postgres", "redis", "qdrant", "seaweedfs")
APP = ("api", "worker", "frontend", "gateway")
VOLUMES = ("postgres_data", "redis_data", "qdrant_data", "seaweedfs_data",
           "caddy_data", "caddy_config")


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def private_directory(path):
    result = Path(path).expanduser().resolve()
    if result.is_relative_to(ROOT):
        raise ValueError("Backup directory must be outside repository")
    return result


def verify_archive(path):
    # Read every regular member. No extraction to the host.
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            if member.isfile():
                with archive.extractfile(member) as data:
                    while data.read(1024 * 1024):
                        pass


def write_output(path, args):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as dest:
        subprocess.run(args, cwd=ROOT, check=True, stdout=dest)


def backup(file, output):
    command, values = compose_command(file)
    project = "worksphere-" + values["DEPLOY_MODE"]
    running = run(command, "ps", "--status", "running", "--services",
                  capture_output=True, text=True).stdout.splitlines()
    if not set(DATA + APP) <= set(running):
        raise ValueError("Require all eight services running before maintenance")
    if input(f"Stop {project} for a consistent cold snapshot? (yes/no): ") != "yes":
        raise ValueError("Maintenance not approved")
    home = private_directory(output)
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt" and home.stat().st_mode & 0o077:
        raise ValueError("Require chmod 700 on backup directory")
    dest = home / ("backup-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    dest.mkdir(mode=0o700)
    # Image must be available before public downtime starts.
    subprocess.run(["docker", "pull", "alpine:3.22"], check=True)
    for volume in VOLUMES:
        subprocess.run(["docker", "volume", "inspect", project + "_" + volume,
                        "--format", "{{.Name}}"], check=True)
    completed = False
    try:
        run(command, "stop", "gateway")
        run(command, "stop", "api", "worker", "frontend")
        write_output(dest / "worksphere.dump",
                     [*command, "exec", "-T", "postgres", "pg_dump", "-U", "postgres",
                      "-d", "worksphere", "-Fc"])
        with (dest / "worksphere.dump").open("rb") as source:
            run(command, "exec", "-T", "postgres", "pg_restore", "--list",
                stdin=source, stdout=subprocess.DEVNULL)
        print("[PASS] PostgreSQL logical dump and archive TOC")
        run(command, "stop", *DATA)
        for volume in VOLUMES:
            path = dest / (volume + ".tar.gz")
            write_output(path, ["docker", "run", "--rm", "--network", "none",
                                "--read-only", "--mount",
                                f"type=volume,src={project}_{volume},dst=/source,readonly",
                                "alpine:3.22", "tar", "-C", "/source", "-czf", "-", "."])
            verify_archive(path)
            print("[PASS] Cold volume archive", volume)
        names = [p for p in dest.iterdir() if p.is_file()]
        manifest = {"project": project, "release_tag": values["RELEASE_TAG"],
                    "files": {p.name: digest(p) for p in names},
                    "model_cache_excluded": True, "environment_secrets_excluded": True,
                    "logical_restore_rehearsal_required": True}
        with os.fdopen(os.open(dest / "manifest.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                       "w", encoding="utf-8") as report:
            json.dump(manifest, report, indent=2)
        completed = True
    finally:
        # Start existing containers, never create/replace volumes during recovery.
        run(command, "start", "--wait", "--wait-timeout", "180", *DATA)
        run(command, "start", "--wait", "--wait-timeout", "240", "api", "worker", "frontend")
        run(command, "start", "gateway")
        run(command, "ps")
    if completed:
        print("[SUCCESS] Cold backup created; services restarted")
        print("Private backup directory:", dest)
        print("Run isolated restore rehearsal and public health smoke now")


def check_manifest(folder):
    directory = private_directory(folder)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    expected = {"worksphere.dump"} | {v + ".tar.gz" for v in VOLUMES}
    if set(manifest["files"]) != expected:
        raise ValueError("Incomplete backup manifest")
    for name in sorted(expected):
        if digest(directory / name) != manifest["files"][name]:
            raise ValueError("Backup checksum mismatch")
    print("[PASS] All backup hashes match")
    return directory / "worksphere.dump"


def restore_drill(folder):
    dump = check_manifest(folder)
    if input("Restore logical dump into a NEW isolated disposable PostgreSQL container? (yes/no): ") != "yes":
        raise ValueError("Restore rehearsal not approved")
    name = "worksphere-restore-" + uuid4().hex
    env = {**os.environ, "POSTGRES_PASSWORD": secrets.token_hex(32)}
    subprocess.run(["docker", "run", "-d", "--name", name, "--network", "none",
                    "-e", "POSTGRES_PASSWORD", "-e", "POSTGRES_DB=worksphere",
                    "postgres:16-alpine"], env=env, check=True, stdout=subprocess.DEVNULL)
    try:
        for _ in range(60):
            ready = subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1",
                                    "-U", "postgres", "-d", "worksphere"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if ready.returncode == 0:
                break
            time.sleep(2)
        else:
            raise ValueError("Isolated restore database not ready")
        with dump.open("rb") as source:
            subprocess.run(["docker", "exec", "-i", name, "pg_restore", "--exit-on-error",
                            "--no-owner", "--no-privileges", "-U", "postgres", "-d", "worksphere"],
                           stdin=source, check=True)
        result = subprocess.run(["docker", "exec", name, "psql", "-U", "postgres", "-d", "worksphere",
                                 "-tAc", "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'"],
                                check=True, text=True, capture_output=True).stdout.strip()
        if not result.isdigit() or int(result) < 16:
            raise ValueError("Restored schema missing required tables")
        subprocess.run(["docker", "exec", name, "psql", "-U", "postgres", "-d", "worksphere",
                        "-v", "ON_ERROR_STOP=1", "-tAc", "SELECT version_num FROM alembic_version"],
                       check=True)
        print("[PASS] Isolated PostgreSQL logical restore; table count:", result)
        print("[NOT RUN] Full cross-service disaster recovery drill")
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", name], check=True, stdout=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create")
    create.add_argument("--file", required=True)
    create.add_argument("--out", required=True)
    drill = sub.add_parser("restore-drill")
    drill.add_argument("--backup", required=True)
    args = parser.parse_args()
    if args.action == "create":
        backup(args.file, args.out)
    else:
        restore_drill(args.backup)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError):
        raise SystemExit("[FAIL] Backup/restore operation failed; verify service status and keep partial archives private") from None
