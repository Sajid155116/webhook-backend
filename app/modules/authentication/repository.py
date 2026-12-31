from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.authentication.models import RefreshSession, User, UserRole


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_email(self, email: str) -> User | None:
        result = await self.session.execute(
            select(User).options(selectinload(User.organization)).where(User.email == email)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: UUID) -> User | None:
        result = await self.session.execute(
            select(User).options(selectinload(User.organization)).where(User.id == user_id)
        )
        return result.scalar_one_or_none()

    async def count_admins(self) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(User).where(User.role == UserRole.PLATFORM_ADMIN)
        )
        return int(result.scalar_one())

    async def list_users(
        self,
        *,
        page: int,
        page_size: int,
        search: str | None = None,
        role: UserRole | None = None,
    ) -> tuple[list[User], int]:
        query = select(User).options(selectinload(User.organization))
        count_query = select(func.count()).select_from(User)
        if search:
            pattern = f"%{search.lower()}%"
            query = query.where(
                func.lower(User.email).like(pattern) | func.lower(User.full_name).like(pattern)
            )
            count_query = count_query.where(
                func.lower(User.email).like(pattern) | func.lower(User.full_name).like(pattern)
            )
        if role:
            query = query.where(User.role == role)
            count_query = count_query.where(User.role == role)

        total = int((await self.session.execute(count_query)).scalar_one())
        result = await self.session.execute(
            query.order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
        return list(result.scalars().all()), total

    def add(self, user: User) -> None:
        self.session.add(user)


class RefreshSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_active_by_hash(self, token_hash: str) -> RefreshSession | None:
        result = await self.session.execute(
            select(RefreshSession).where(RefreshSession.token_hash == token_hash)
        )
        return result.scalar_one_or_none()

    async def revoke_all_for_user(self, user_id: UUID, revoked_at: datetime) -> None:
        result = await self.session.execute(
            select(RefreshSession).where(
                RefreshSession.user_id == user_id,
                RefreshSession.revoked_at.is_(None),
            )
        )
        for session in result.scalars().all():
            session.revoked_at = revoked_at

    def add(self, refresh_session: RefreshSession) -> None:
        self.session.add(refresh_session)
