from fastapi import APIRouter, Response, status

from app.core.config import get_settings
from app.core.health import readiness_report

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
    }


@router.get("/health/ready")
async def readiness(response: Response) -> dict[str, object]:
    report = await readiness_report()
    if report["status"] != "ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
