import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    generate_csrf_token,
    generate_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.modules.authentication.models import RefreshSession, User, UserRole
from app.modules.authentication.repository import RefreshSessionRepository, UserRepository
from app.modules.authentication.schemas import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    UserProfile,
)
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import OrganizationSummary


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "organization"


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.organizations = OrganizationRepository(session)
        self.refresh_sessions = RefreshSessionRepository(session)

    async def register(self, payload: RegisterRequest) -> tuple[AuthResponse, str, str]:
        existing = await self.users.get_by_email(payload.email)
        if existing:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already exists")

        organization = Organization(
            name=payload.organization_name,
            slug=await self._unique_slug(payload.organization_name),
            status=OrganizationStatus.ACTIVE,
        )
        user = User(
            organization=organization,
            full_name=payload.owner_name,
            email=payload.email,
            password_hash=hash_password(payload.password),
            role=UserRole.ORGANIZATION_OWNER,
            is_active=True,
        )
        self.organizations.add(organization)
        self.users.add(user)
        await self.session.flush()

        tokens = await self._issue_session(user)
        await self.session.commit()
        loaded = await self.users.get_by_id(user.id)
        if loaded is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to load registered user",
            )
        return self._auth_response(loaded, tokens[2]), tokens[0], tokens[1]

    async def login(self, payload: LoginRequest) -> tuple[AuthResponse, str, str]:
        user = await self.users.get_by_email(payload.email)
        if user is None or not verify_password(payload.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )
        self._ensure_user_can_authenticate(user)
        tokens = await self._issue_session(user)
        await self.session.commit()
        return self._auth_response(user, tokens[2]), tokens[0], tokens[1]

    async def refresh(self, refresh_token: str | None) -> tuple[AuthResponse, str, str]:
        if not refresh_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token is missing",
            )

        session = await self.refresh_sessions.get_active_by_hash(hash_token(refresh_token))
        now = datetime.now(UTC)
        if (
            session is None
            or session.revoked_at is not None
            or session.expires_at <= now
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token is invalid or expired",
            )

        user = await self.users.get_by_id(session.user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
        self._ensure_user_can_authenticate(user)

        session.revoked_at = now
        tokens = await self._issue_session(user)
        await self.session.commit()
        return self._auth_response(user, tokens[2]), tokens[0], tokens[1]

    async def logout(self, refresh_token: str | None, user_id: UUID | None) -> None:
        now = datetime.now(UTC)
        if refresh_token:
            session = await self.refresh_sessions.get_active_by_hash(hash_token(refresh_token))
            if session and session.revoked_at is None:
                session.revoked_at = now
        elif user_id:
            await self.refresh_sessions.revoke_all_for_user(user_id, now)
        await self.session.commit()

    async def create_platform_admin(self, *, email: str, password: str, full_name: str) -> User:
        if await self.users.count_admins() > 0:
            raise RuntimeError("A platform admin already exists")
        if await self.users.get_by_email(email.lower()):
            raise RuntimeError("A user with this email already exists")

        user = User(
            organization_id=None,
            full_name=full_name,
            email=email.lower(),
            password_hash=hash_password(password),
            role=UserRole.PLATFORM_ADMIN,
            is_active=True,
        )
        self.users.add(user)
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def _issue_session(self, user: User) -> tuple[str, str, str]:
        settings = get_settings()
        access_token = create_access_token(
            user_id=user.id,
            role=user.role.value,
            organization_id=user.organization_id,
        )
        refresh_token = generate_token()
        csrf_token = generate_csrf_token()
        self.refresh_sessions.add(
            RefreshSession(
                user_id=user.id,
                token_hash=hash_token(refresh_token),
                expires_at=datetime.now(UTC)
                + timedelta(days=settings.jwt_refresh_token_expire_days),
            )
        )
        return access_token, refresh_token, csrf_token

    async def _unique_slug(self, name: str) -> str:
        base = slugify(name)
        slug = base
        suffix = 2
        while await self.organizations.get_by_slug(slug):
            slug = f"{base}-{suffix}"
            suffix += 1
        return slug

    def _ensure_user_can_authenticate(self, user: User) -> None:
        if not user.is_active:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")
        if user.role == UserRole.ORGANIZATION_OWNER:
            organization = user.organization
            if organization is None or organization.status != OrganizationStatus.ACTIVE:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Organization is suspended",
                )

    def _auth_response(self, user: User, csrf_token: str) -> AuthResponse:
        organization = None
        if user.organization is not None:
            organization = OrganizationSummary.model_validate(user.organization)
        profile = UserProfile(
            id=user.id,
            organization_id=user.organization_id,
            full_name=user.full_name,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
            created_at=user.created_at,
            organization=organization,
        )
        return AuthResponse(user=profile, csrf_token=csrf_token)
