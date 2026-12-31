from fastapi import APIRouter

from app.api.v1.endpoints import (
    agent_workflows,
    chat,
    connectors,
    exports,
    feedback,
    files,
    jobs,
    product,
    search,
    studio,
    system,
    team,
)
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import documents as documents_endpoints
from app.api.v1.endpoints import workspaces as workspaces_endpoints

api_router = APIRouter()

api_router.include_router(system.router)

api_router.include_router(auth_endpoints.router)

api_router.include_router(workspaces_endpoints.router)

api_router.include_router(documents_endpoints.router)

api_router.include_router(files.router)

api_router.include_router(jobs.router)


api_router.include_router(chat.router)

api_router.include_router(search.router)


api_router.include_router(agent_workflows.router)
api_router.include_router(agent_workflows.requests_router)

api_router.include_router(product.router)

api_router.include_router(team.router)

api_router.include_router(exports.router)

api_router.include_router(feedback.router)

api_router.include_router(connectors.router)

api_router.include_router(studio.router)
