# Phase 13 — DevOps & Cloud Deployment

All six steps, one pass. A separate deployment, not replacement of the development
Compose project. Never deploy real workspaces/documents without a privacy and
hosting review. Production is a single-node portfolio MVP, not HA or a guarantee
against abuse. Provider calls use explicit consent; Groq is disabled by default.

## 1. Images and dependency constraints (Windows)
Activate the Phase 12 .venv, run pip check, then
`python scripts/phase13_lock.py`. Commit backend/constraints.production.txt
and the existing package-lock.json after review. This captures versions, not URLs
or secrets; Windows and Linux transitive dependencies may differ. Linux container
build and pip check are the acceptance gates. Do not change existing dependency
versions just to bypass an error. Base image tags remain mutable; record actual
built image IDs and review patch/security updates before public deployment.

## 2. Stage production configuration (Windows)
Use a private directory outside the repo, separate fresh stage credentials and
a unique stage image tag. Local stage binds only 127.0.0.1:8080 (HTTP).
No production service ports are exposed directly. Only Caddy can supply the
trusted forwarded client IP to API; app database role has no server admin rights.
App and worker share persistent model cache, but worker runs one process.
Initial bootstrap migrates an empty database and initializes S3 and Qdrant.
Never run destructive down -v or reuse development volumes.

PowerShell (project root, .venv active):
```powershell
$stage = Join-Path $env:LOCALAPPDATA "WorkSphereAI\phase13\stage.env"
python scripts/phase13_env.py init --file $stage --mode stage --origin http://localhost:8080 --release-tag stage-rc1 --enable-groq
python scripts/phase13_env.py check --file $stage
python scripts/test_phase13_deployment.py
python scripts/phase13_stack.py check --file $stage
python scripts/phase13_stack.py up --file $stage
python scripts/phase13_stack.py health --file $stage
python scripts/phase13_smoke.py --origin http://localhost:8080 --synthetic --live-llm
```
Omit --enable-groq and --live-llm when testing without provider calls.
Stage uses the localhost secure-cookie browser exception, so browser login,
refresh, and logout must be checked separately. Public HTTPS is not proven by
stage runs. If the stage stack is already running, use ps/health rather than up.
Stop with `python scripts/phase13_stack.py stop --file $stage`; volumes survive.
Do not change secrets in an initialized deployment; PostgreSQL initial role
creation only runs on empty volumes. To rotate credentials, plan coordinated
server and application changes. Do not print raw Compose config or container
inspect output, which can reveal secrets.

## 3. CI
Review all changes and constraints, then commit the listed Phase 13 files and push.
The workflow runs on GitHub's Ubuntu runner, with a disposable local PostgreSQL
and Redis, no production keys and no provider calls. It runs existing backend
tests and branch coverage (80% minimum), frontend lint/tests/build, then builds
production Linux images. Existing local Phase 12 Playwright and evaluation gates
remain separate. Green CI does not publish images or deploy the app.
Actions are pinned to major release refs; review/pin commit SHAs for tighter
supply-chain control.

## 4. Minimal cloud provisioning (user-approved only)
Choose a Linux AMD64 VM or existing machine; suggested starting sizing, not a
benchmark: 4 vCPU, 8 GB RAM, 60+ GB disk, with room for images/models/snapshots.
No paid resource is created by the installer. Review provider pricing and quota
before creating any resources. This stack is intentionally not split across
several hosted DBs and requires persistent disk and enough memory. Free-only
local staging is possible; do not claim an enduring free public VM or HTTPS
deployment without a confirmed provider. Use Ubuntu with Git, Python 3,
Docker Engine and Compose v2 installed from their official instructions.
SSH key access, firewall SSH restricted to your admin IP, HTTP/HTTPS 80/443 open.
Never publish 5432, 6379, 6333, 8333, 8000, 3000. Docker published-port rules may
bypass some host firewall frontends; check provider network firewall and external
ports. Point a DNS A record at server IPv4; add AAAA only if IPv6 works. Caddy
needs public DNS and reachable 80/443. Use HTTPS subdomain of a domain you control.
Cloud provider must be selected and approved by you; no credentials in chat.

## 5. Deployment on Linux
Clone the reviewed repository using your normal Git access; use the same commit
that passed CI. If private, use least-privileged deploy key and don't paste tokens.
Run as trusted deployment admin with Docker access (Docker access is privileged).
```bash
cd WorkSphere-AI
bash deploy/phase13-host-check.sh
mkdir -p ~/.local/share/worksphere
chmod 700 ~/.local/share/worksphere
PROD_ENV="$HOME/.local/share/worksphere/production.env"
read -r -p 'Public HTTPS origin (e.g. https://app.yourdomain.com): ' ORIGIN
python3 scripts/phase13_env.py init --file "$PROD_ENV" --mode production --origin "$ORIGIN" --release-tag rc1-prod --enable-groq
python3 scripts/phase13_env.py check --file "$PROD_ENV"
python3 scripts/phase13_stack.py check --file "$PROD_ENV"
python3 scripts/phase13_stack.py up --file "$PROD_ENV"
python3 scripts/phase13_stack.py health --file "$PROD_ENV"
python3 scripts/phase13_stack.py images --file "$PROD_ENV"
```
The first deployment may need model downloads. The prewarm verifies inference
using local cache. The production frontend embeds the exact public API base at
build time; changing hostname requires rebuilding. Model names are the already
verified Phase 12 choices. Never bypass TLS certificate validation. If a service
fails, inspect its private status/logs without sharing secrets. Don't rerun the
first-deploy command over a running application; use a planned maintenance
upgrade with backups and explicit migration review.

## 6. Live verification and backup
From Windows, with your verified virtualenv, set the verified public HTTPS URL:
```powershell
$origin = Read-Host "Public HTTPS origin"
python scripts/phase13_smoke.py --origin $origin
python scripts/phase13_smoke.py --origin $origin --synthetic --live-llm
```
Synthetic smoke creates two unique accounts and one workspace/document and
leaves records. It tests owner/outsider, ingestion/download, retrieval, TLS,
HTTP redirect, secure cookie, refresh, real SSE with citation and abstention.
Run only against your dedicated demo stack. Do not share generated credentials
or tokens. Browser checks: register/login, refresh, logout; upload synthetic
policy, see READY/download; cited question and abstention; knowledge search,
summary, report; prepare/approve/reject internal request; reload persistent
history; independent outsider denied. Use only synthetic details. Verify public
ports externally, and check that Caddy is the only published service.
Confirm Langfuse delivery from Phase 12 separately via dashboard (no raw secrets).

On the server, during an agreed maintenance window:
```bash
mkdir -p "$HOME/.local/share/worksphere/backups"
chmod 700 "$HOME/.local/share/worksphere/backups"
python3 scripts/phase13_backup.py create --file "$PROD_ENV" --out "$HOME/.local/share/worksphere/backups"
read -r -p 'Exact backup directory printed above: ' BACKUP
python3 scripts/phase13_backup.py restore-drill --backup "$BACKUP"
python3 scripts/phase13_stack.py health --file "$PROD_ENV"
```
Cold snapshot stops public writes and worker; captures PostgreSQL logical dump
and all data volumes except reproducible model cache. It contains sensitive
records/certificates, so keep in a private directory and maintain encrypted
off-host copy plus separate encrypted environment-secret backup. Never upload
archives to GitHub or chat. Check hashes and verify a real logical restore in the
isolated disposable PostgreSQL container. Volume TAR integrity does not prove
cross-service restoration: for a full recovery rehearsal use a separate test
host with matching images and restored cold archives, no public port collision,
same initial credentials, and verify original object download, Qdrant search,
and workflow history. Never restore over live volumes. Schedule regular backups;
test recovery after changes. Check disk, memory, Docker logs and health regularly;
log rotation limited to 3x10 MB per service. Application APIs remain rate-limited;
public registration can still be abused, so limit access during demo/testing and
monitor Groq usage. No public data or production LLM cost budget is assumed.

Phase 13 is not complete until staging, CI, public HTTPS, real inference,
browser/tenant checks, private dependency health, logging, and backup/restore
rehearsal pass. Keep evidence; do not commit secrets, raw backups, or logs.
