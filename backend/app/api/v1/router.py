from fastapi import APIRouter

from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import documents as documents_endpoints
from app.api.v1.endpoints import system
from app.api.v1.endpoints import workspaces as workspaces_endpoints

api_router = APIRouter()

api_router.include_router(system.router)

api_router.include_router(auth_endpoints.router)

api_router.include_router(workspaces_endpoints.router)

api_router.include_router(documents_endpoints.router)
