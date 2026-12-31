from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cookies import REFRESH_COOKIE, clear_auth_cookies, set_auth_cookies, set_csrf_cookie
from app.core.deps import get_current_user
from app.core.security import generate_csrf_token
from app.database.session import get_db_session
from app.modules.authentication.models import User
from app.modules.authentication.schemas import (
    AuthResponse,
    CSRFResponse,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    UserProfile,
)
from app.modules.authentication.service import AuthService
from app.modules.organizations.schemas import OrganizationSummary

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookies(response: Response, access_token: str, refresh_token: str, csrf: str) -> None:
    set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=refresh_token,
        csrf_token=csrf,
    )


@router.get("/csrf", response_model=CSRFResponse)
async def get_csrf_token(request: Request, response: Response) -> CSRFResponse:
    token = request.cookies.get("csrf_token") or generate_csrf_token()
    set_csrf_cookie(response, token)
    return CSRFResponse(csrf_token=token)


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> AuthResponse:
    auth_response, access_token, refresh_token = await AuthService(session).register(payload)
    _set_session_cookies(response, access_token, refresh_token, auth_response.csrf_token)
    return auth_response


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> AuthResponse:
    auth_response, access_token, refresh_token = await AuthService(session).login(payload)
    _set_session_cookies(response, access_token, refresh_token, auth_response.csrf_token)
    return auth_response


@router.post("/refresh", response_model=AuthResponse)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> AuthResponse:
    auth_response, access_token, refresh_token = await AuthService(session).refresh(
        request.cookies.get(REFRESH_COOKIE)
    )
    _set_session_cookies(response, access_token, refresh_token, auth_response.csrf_token)
    return auth_response


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    user_id = None
    try:
        user = await get_current_user(request, session)
        user_id = user.id
    except Exception:
        user_id = None
    await AuthService(session).logout(request.cookies.get(REFRESH_COOKIE), user_id)
    clear_auth_cookies(response)
    return MessageResponse(detail="Logged out")


@router.get("/me", response_model=UserProfile)
async def me(user: User = Depends(get_current_user)) -> UserProfile:
    organization = None
    if user.organization is not None:
        organization = OrganizationSummary.model_validate(user.organization)
    return UserProfile(
        id=user.id,
        organization_id=user.organization_id,
        full_name=user.full_name,
        email=user.email,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
        organization=organization,
    )
