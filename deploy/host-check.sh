#!/usr/bin/env bash
# Read-only Linux host preflight; no account or cloud changes.
set -euo pipefail
[[ "$(uname -s)" == Linux ]] || { echo "[FAIL] Linux required"; exit 1; }
[[ "$(uname -m)" == x86_64 ]] || { echo "[FAIL] AMD64 assumed; validate models/images on other architecture"; exit 1; }
for tool in docker python3 git; do
  command -v "$tool" >/dev/null || { echo "[FAIL] Missing $tool"; exit 1; }
done
docker version --format 'Docker server {{.Server.Version}}'
docker compose version
echo "[PASS] Docker and Compose available"
printf 'CPU count: '; nproc
free -h
df -h "$HOME"
docker info --format 'Docker root: {{.DockerRootDir}}'
echo "[REVIEW] Check at least 4 vCPU, 8 GB RAM and disk headroom; sizing is provisional."
echo "[REVIEW] Verify public DNS, provider firewall, SSH key, and ports 80/443."
echo "[PASS] Host preflight completed; external reachability checks still required."
