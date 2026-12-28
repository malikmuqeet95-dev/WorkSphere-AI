"""Cross-platform orchestration for the isolated Stage/Production Compose stack."""
import argparse
import os
from pathlib import Path
import subprocess

from phase13_env import ROOT, read_env


def compose_command(file):
    path = Path(file).expanduser().resolve()
    values = read_env(path)
    # Docker Compose prioritizes exported shell variables over --env-file.
    collision = set(values) & set(os.environ)
    if collision:
        raise ValueError("Unset conflicting shell variables: " + ", ".join(sorted(collision)))
    if any(k in os.environ for k in ("COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "COMPOSE_PROFILES")):
        raise ValueError("Unset custom COMPOSE_FILE/PROJECT_NAME/PROFILES")
    project = "worksphere-" + values["DEPLOY_MODE"]
    return ["docker", "compose", "--env-file", str(path), "-f",
            str(ROOT / "compose.production.yml"), "-p", project], values


def run(command, *args, **kwargs):
    return subprocess.run([*command, *args], cwd=ROOT, check=True, **kwargs)


def deploy(command):
    run(command, "config", "--quiet")
    running = run(command, "ps", "--status", "running", "-q",
                  "api", "worker", "frontend", "gateway",
                  capture_output=True, text=True).stdout.strip()
    if running:
        raise ValueError("App running: first-deploy only; plan backup and upgrade separately")
    run(command, "build", "api", "frontend")
    run(command, "up", "-d", "--wait", "--wait-timeout", "180",
        "postgres", "redis", "qdrant", "seaweedfs")
    run(command, "run", "--rm", "bootstrap")
    run(command, "up", "-d", "--wait", "--wait-timeout", "240",
        "api", "worker", "frontend", "gateway")
    run(command, "ps")
    print("[SUCCESS] Startup done; public smoke and backup gates still required")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "build", "up", "ps", "stop", "images", "health"])
    parser.add_argument("--file", required=True)
    args = parser.parse_args()
    command, values = compose_command(args.file)
    print("[PASS] Isolated Compose project:", "worksphere-" + values["DEPLOY_MODE"], flush=True)
    if args.action == "check":
        run(command, "config", "--quiet")
        print("[PASS] Compose configuration valid (secrets not displayed)")
    elif args.action == "build":
        run(command, "config", "--quiet")
        run(command, "build", "api", "frontend")
        print("[PASS] API and frontend images built")
    elif args.action == "up":
        deploy(command)
    elif args.action == "ps":
        run(command, "ps")
    elif args.action == "images":
        run(command, "images")
    elif args.action == "health":
        run(command, "exec", "-T", "api", "python", "-m", "deployment.health")
        run(command, "exec", "-T", "worker", "python", "-m", "deployment.health", "--worker")
        run(command, "ps")
    else:
        if input("Stop ONLY this deployment while preserving volumes (yes/no)? ") != "yes":
            raise ValueError("Stopped by user")
        run(command, "stop")
        print("[PASS] Deployment stopped; persistent data preserved")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        raise SystemExit("[FAIL] Compose command failed; inspect sanitized service status.") from None
    except (OSError, ValueError) as exc:
        raise SystemExit("[FAIL] " + str(exc)) from None
