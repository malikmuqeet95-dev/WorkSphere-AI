from fastapi import APIRouter

from app.api.v1.endpoints import (
    agent_workflows,
    chat,
    jobs,
    phase7_files,
    search,
    system,
)
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import documents as documents_endpoints
from app.api.v1.endpoints import workspaces as workspaces_endpoints

api_router = APIRouter()

api_router.include_router(system.router)

api_router.include_router(auth_endpoints.router)

api_router.include_router(workspaces_endpoints.router)

api_router.include_router(documents_endpoints.router)

api_router.include_router(phase7_files.router)

api_router.include_router(jobs.router)


api_router.include_router(chat.router)

api_router.include_router(search.router)


api_router.include_router(agent_workflows.router)
api_router.include_router(agent_workflows.requests_router)
