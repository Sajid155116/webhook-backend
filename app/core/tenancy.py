from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.authentication.models import User
from app.modules.projects.models import Project
from app.modules.projects.repository import ProjectRepository


async def get_owned_project(session: AsyncSession, user: User, project_id: UUID) -> Project:
    if user.organization_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context is required")
    project = await ProjectRepository(session).get_by_id(project_id)
    if project is None or project.organization_id != user.organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project
