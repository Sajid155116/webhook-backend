# Start guide

This repository is the FastAPI backend. The Next.js dashboard lives in [webhook-frontend](https://github.com/Sajid155116/webhook-frontend). Local development runs both repositories together with Docker Compose.

Do not commit a real `.env` file. Use `.env.example` as the template.

## 1. Clone both repositories as siblings

```bash
mkdir webhook-platform
cd webhook-platform
git clone https://github.com/Sajid155116/webhook-backend.git
git clone https://github.com/Sajid155116/webhook-frontend.git
```

The parent folder should look like this:

```text
webhook-platform/
  webhook-backend/
  webhook-frontend/
```

## 2. Copy Compose and environment files into the parent folder

```bash
cp webhook-backend/deploy/docker-compose.yml .
cp webhook-backend/deploy/docker-compose.prod.yml .
cp webhook-backend/deploy/.env.example .env
```

Edit `.env` and replace the placeholder secrets:

```bash
# Generate a Fernet key for ENCRYPTION_KEY
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set long random values for `APP_SECRET_KEY` and `JWT_SECRET_KEY`.

## 3. Start the stack

```bash
docker compose up --build -d
docker compose exec backend alembic upgrade head
```

Optional platform admin:

```bash
docker compose exec backend python -m app.cli.bootstrap_admin
```

## 4. Local URLs

| Service | URL |
|---|---|
| Frontend | http://localhost:3100 |
| Backend API | http://localhost:8100 |
| OpenAPI docs | http://localhost:8100/docs |
| Health | http://localhost:8100/health |
| RabbitMQ management | http://localhost:15680 |
| Local test receiver | internal only: `http://receiver:8089` |

## 5. Database connection details

Use these values from a database client on your machine:

| Setting | Local value |
|---|---|
| Host | `localhost` |
| Port | `5540` |
| Database | `webhook_platform` |
| User | `webhook` |
| Password | `webhook_dev_pg` |

```text
postgresql://webhook:webhook_dev_pg@localhost:5540/webhook_platform
```

Inside Docker, the hostname is `postgres` and the port is `5432`.

```bash
docker compose exec postgres psql -U webhook -d webhook_platform
```

Useful tables: `organizations`, `users`, `projects`, `webhook_endpoints`, `api_keys`, `events`, `deliveries`, `delivery_attempts`, `delivery_audit_logs`, `outbox_events`.

## 6. Other local service credentials

These are development defaults from `.env.example`. Change them before any shared or production deployment.

| Service | Detail | Local value |
|---|---|---|
| Redis | Host / port | `localhost:6385` |
| Redis | Password | `webhook_dev_redis` |
| RabbitMQ AMQP | Host / port | `localhost:5680` |
| RabbitMQ | User / password / vhost | `webhook` / `webhook_dev_rmq` / `webhook` |
| RabbitMQ UI | URL | http://localhost:15680 |

## 7. First delivery walkthrough

1. Open http://localhost:3100 and register an organization.
2. Create a project.
3. Create an API key. The full `whk_...` value is shown only once.
4. Create an endpoint. For a local test, use `http://receiver:8089/ok`.
5. Subscribe the endpoint to `order.created`.
6. Ingest an event with the project API key, not the endpoint signing secret:

```bash
curl --location 'http://localhost:8100/api/v1/projects/<PROJECT_ID>/events' \
  --header 'Authorization: Bearer <PROJECT_API_KEY>' \
  --header 'Idempotency-Key: order-1001' \
  --header 'Content-Type: application/json' \
  --data '{
    "event_type": "order.created",
    "payload": { "order_id": "ORD-1001" }
  }'
```

- `whk_...` authenticates event ingestion.
- `whsec_...` is the endpoint signing secret used to verify `X-Integration-Signature`. It is not an API key.

7. Open **Deliveries** in the dashboard, then click a delivery ID to see the request, response body, and attempt timeline.

## 8. Stop

```bash
docker compose down
```

To delete local volumes as well:

```bash
docker compose down -v
```
