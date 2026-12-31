from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.outbox.models import OutboxEvent


class OutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def add(self, record: OutboxEvent) -> None:
        self.session.add(record)
