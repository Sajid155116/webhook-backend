from fastapi import APIRouter

from app.modules.admin.router import router as admin_router
from app.modules.api_keys.router import router as api_keys_router
from app.modules.authentication.router import router as auth_router
from app.modules.deliveries.router import router as deliveries_router
from app.modules.endpoints.router import project_router as project_endpoints_router
from app.modules.endpoints.router import router as endpoints_router
from app.modules.events.router import router as events_router
from app.modules.organizations.router import router as organizations_router
from app.modules.projects.router import router as projects_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(organizations_router)
api_router.include_router(projects_router)
api_router.include_router(endpoints_router)
api_router.include_router(project_endpoints_router)
api_router.include_router(api_keys_router)
api_router.include_router(events_router)
api_router.include_router(deliveries_router)
api_router.include_router(admin_router)


@api_router.get("/meta")
async def api_metadata() -> dict[str, str]:
    return {
        "name": "Webhook Infrastructure Platform",
        "version": "v1",
        "status": "delivery",
    }
