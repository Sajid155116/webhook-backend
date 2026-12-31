import hashlib
import secrets
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import get_owned_project
from app.modules.api_keys.models import ApiKey
from app.modules.api_keys.repository import ApiKeyRepository
from app.modules.api_keys.schemas import ApiKeyCreated, ApiKeyCreateRequest, ApiKeyRead, PaginatedApiKeys
from app.modules.authentication.models import User
from app.modules.organizations.models import OrganizationStatus
from app.modules.organizations.repository import OrganizationRepository
from app.modules.projects.models import ProjectStatus

API_KEY_PREFIX = "whk_"
EVENTS_WRITE = "events:write"


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_api_key() -> str:
    return f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"


class ApiKeyService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.keys = ApiKeyRepository(session)
        self.organizations = OrganizationRepository(session)

    async def create(self, user: User, project_id: UUID, payload: ApiKeyCreateRequest) -> ApiKeyCreated:
        project = await get_owned_project(self.session, user, project_id)
        if project.status != ProjectStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Archived projects cannot create API keys",
            )
        raw_key = generate_api_key()
        record = ApiKey(
            organization_id=project.organization_id,
            project_id=project.id,
            name=payload.name,
            key_prefix=raw_key[:12],
            key_hash=hash_api_key(raw_key),
            permissions=[EVENTS_WRITE],
        )
        self.keys.add(record)
        await self.session.commit()
        await self.session.refresh(record)
        data = self._read(record, project.name)
        return ApiKeyCreated(**data.model_dump(), api_key=raw_key)

    async def list(
        self,
        user: User,
        *,
        page: int,
        page_size: int,
        project_id: UUID | None,
    ) -> PaginatedApiKeys:
        if project_id is not None:
            await get_owned_project(self.session, user, project_id)
        items, total = await self.keys.list_for_organization(
            user.organization_id,  # type: ignore[arg-type]
            page=page,
            page_size=page_size,
            project_id=project_id,
        )
        return PaginatedApiKeys(
            items=[self._read(item, item.project.name if item.project else None) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def revoke(self, user: User, key_id: UUID) -> ApiKeyRead:
        record = await self.keys.get_by_id(key_id)
        if record is None or record.organization_id != user.organization_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found")
        if record.revoked_at is None:
            record.revoked_at = datetime.now(UTC)
            await self.session.commit()
            await self.session.refresh(record)
        return self._read(record, record.project.name if record.project else None)

    async def authenticate(self, raw_key: str, project_id: UUID) -> ApiKey:
        record = await self.keys.get_by_hash(hash_api_key(raw_key))
        if record is None or record.revoked_at is not None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
        if record.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="API key is not scoped to this project")
        if EVENTS_WRITE not in record.permissions:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="API key lacks events:write permission")

        project = record.project
        if project is None or project.status != ProjectStatus.ACTIVE:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Project is archived")

        organization = await self.organizations.get_by_id(record.organization_id)
        if organization is None or organization.status != OrganizationStatus.ACTIVE:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization is suspended")

        record.last_used_at = datetime.now(UTC)
        return record

    def _read(self, record: ApiKey, project_name: str | None) -> ApiKeyRead:
        return ApiKeyRead(
            id=record.id,
            organization_id=record.organization_id,
            project_id=record.project_id,
            name=record.name,
            key_prefix=record.key_prefix,
            permissions=record.permissions,
            last_used_at=record.last_used_at,
            revoked_at=record.revoked_at,
            created_at=record.created_at,
            project_name=project_name,
        )
