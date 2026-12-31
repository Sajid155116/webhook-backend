# webhook-backend

FastAPI modular monolith for the Webhook Infrastructure Platform.

The Next.js dashboard is in [webhook-frontend](https://github.com/Sajid155116/webhook-frontend). Start both repositories with the guide in [START.md](START.md).

## Stack

- Python 3.12
- FastAPI
- SQLAlchemy 2.0 (async)
- PostgreSQL, Redis, RabbitMQ, Celery
- Alembic, Pytest, Ruff

## What this service does

- Organization registration and JWT cookie authentication
- Projects, webhook endpoints, and API keys
- Event ingestion
- Transactional outbox, Celery delivery workers, retries, and attempt history

## Local start

```bash
# from a parent folder that contains both repositories
cp webhook-backend/deploy/docker-compose.yml .
cp webhook-backend/deploy/.env.example .env
docker compose up --build -d
docker compose exec backend alembic upgrade head
```

Full instructions, database credentials, and the first delivery walkthrough are in [START.md](START.md).

## Health

- `GET /health` — application liveness
- `GET /health/ready` — PostgreSQL, Redis, and RabbitMQ connectivity

## Authentication

- `POST /api/v1/auth/register`
- `POST /api/v1/auth/login`
- `POST /api/v1/auth/logout`
- `POST /api/v1/auth/refresh`
- `GET /api/v1/auth/me`

Browser sessions use HttpOnly cookies. State-changing dashboard requests require the `X-CSRF-Token` header.

Event ingestion uses a project API key:

```text
Authorization: Bearer whk_...
Idempotency-Key: <unique-key>
```

`whsec_...` is the endpoint signing secret. It is not used to ingest events.

## Local commands (inside the backend container)

```bash
docker compose exec backend pytest
docker compose exec backend ruff check app tests
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.cli.bootstrap_admin
```

Do not run the API directly on the host.
