# WorkSphere AI — Codex Engineering Rules
- OS: Windows 11 (PowerShell). Always use `.venv\Scripts\python.exe` for Python commands.
- Backend: FastAPI (Python 3.12, SQLAlchemy 2.x, Alembic) in `backend/`.
  - Lint: `python -m ruff check .` and `python -m ruff format --check .` (88-char max line length).
  - Tests: `python -m pytest -v` (set `$env:WORKSPHERE_RUN_DB_TESTS = "1"` when running live PostgreSQL integration tests).
- Frontend: Next.js 16 (App Router, TypeScript, Tailwind) in `frontend/`.
  - `cacheComponents` is enabled in `next.config.ts` (do NOT use `export const dynamic = "force-dynamic"`).
- Object storage: SeaweedFS (NOT MinIO).
- Security: Never read, print, modify, or commit `.env` or `frontend/.env.local`.
- After implementing edits, run the verification commands requested in the guide and output a clean summary of every file changed plus the raw test/lint results.
