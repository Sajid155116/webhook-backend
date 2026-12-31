import asyncio

from sqlalchemy import text

from app.database.session import AsyncSessionLocal, engine


async def main() -> None:
    async with AsyncSessionLocal() as session:
        deliveries = (
            await session.execute(
                text(
                    "select id, status, attempt_count, last_error_code, last_error_message "
                    "from deliveries order by created_at desc limit 5"
                )
            )
        ).mappings().all()
        outbox = (
            await session.execute(
                text(
                    "select id, delivery_id, status, job_type, last_error "
                    "from outbox_events order by created_at desc limit 5"
                )
            )
        ).mappings().all()
        print("deliveries", [dict(row) for row in deliveries])
        print("outbox", [dict(row) for row in outbox])
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
