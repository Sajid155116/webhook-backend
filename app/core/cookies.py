from fastapi import Response

from app.core.config import get_settings

ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"
CSRF_COOKIE = "csrf_token"


def _cookie_kwargs(*, httponly: bool, max_age: int, path: str = "/") -> dict[str, object]:
    settings = get_settings()
    kwargs: dict[str, object] = {
        "httponly": httponly,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_samesite,
        "max_age": max_age,
        "path": path,
    }
    if settings.cookie_domain:
        kwargs["domain"] = settings.cookie_domain
    return kwargs


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str,
) -> None:
    settings = get_settings()
    access_max_age = settings.jwt_access_token_expire_minutes * 60
    refresh_max_age = settings.jwt_refresh_token_expire_days * 24 * 60 * 60

    response.set_cookie(
        ACCESS_COOKIE,
        access_token,
        **_cookie_kwargs(httponly=True, max_age=access_max_age),
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        **_cookie_kwargs(httponly=True, max_age=refresh_max_age, path="/api/v1/auth"),
    )
    set_csrf_cookie(response, csrf_token)


def set_csrf_cookie(response: Response, csrf_token: str) -> None:
    settings = get_settings()
    refresh_max_age = settings.jwt_refresh_token_expire_days * 24 * 60 * 60
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        **_cookie_kwargs(httponly=False, max_age=refresh_max_age),
    )


def clear_auth_cookies(response: Response) -> None:
    settings = get_settings()
    cookie_args: dict[str, object] = {"path": "/"}
    refresh_args: dict[str, object] = {"path": "/api/v1/auth"}
    if settings.cookie_domain:
        cookie_args["domain"] = settings.cookie_domain
        refresh_args["domain"] = settings.cookie_domain

    response.delete_cookie(ACCESS_COOKIE, **cookie_args)
    response.delete_cookie(REFRESH_COOKIE, **refresh_args)
    response.delete_cookie(CSRF_COOKIE, **cookie_args)
