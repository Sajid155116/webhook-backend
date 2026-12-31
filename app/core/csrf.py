from collections.abc import Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings
from app.core.cookies import CSRF_COOKIE
from app.core.security import generate_csrf_token

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_EXEMPT_PATHS = {"/health", "/health/ready", "/docs", "/openapi.json", "/redoc"}


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        settings = get_settings()
        csrf_cookie = request.cookies.get(CSRF_COOKIE)

        authorization = request.headers.get("authorization", "")
        bearer_request = authorization.lower().startswith("bearer ")
        if (
            request.method not in SAFE_METHODS
            and request.url.path not in CSRF_EXEMPT_PATHS
            and not bearer_request
        ):
            header_token = request.headers.get(settings.csrf_header_name)
            if not csrf_cookie or not header_token or header_token != csrf_cookie:
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "CSRF validation failed"},
                )

        response = await call_next(request)
        if not csrf_cookie:
            set_cookie_headers = response.headers.getlist("set-cookie")
            already_set = any(header.startswith(f"{CSRF_COOKIE}=") for header in set_cookie_headers)
            if not already_set:
                from app.core.cookies import set_csrf_cookie

                set_csrf_cookie(response, generate_csrf_token())
        return response
