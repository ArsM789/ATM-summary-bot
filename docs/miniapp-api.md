# Deylo Mini App API

The API is a separate FastAPI process sharing the same SQLite file as the Telegram bot.

## Run locally

Install dependencies and configure the same `BOT_TOKEN` and `DATABASE_PATH` used by the bot:

```bash
pip install -r requirements.txt
uvicorn api.app:app --host 127.0.0.1 --port 8000 --reload
```

OpenAPI documentation: `http://127.0.0.1:8000/docs`.

For deployment, put the API behind HTTPS and a reverse proxy. Do not expose the development server directly. Set `MINIAPP_ALLOWED_ORIGINS` to an exact comma-separated list of frontend origins. Set `MINIAPP_URL` to the frontend URL; the bot appends `?screen=schedule` for timetable buttons. The API and bot must point to the same persistent database file.

## Authentication

1. The frontend sends the raw `Telegram.WebApp.initData` string to `POST /api/v1/auth/telegram`.
2. The backend validates Telegram's HMAC-SHA-256 hash and `auth_date`. It does not trust `initDataUnsafe`, a client-supplied Telegram ID, or profile fields outside the verified payload.
3. On success, the backend issues a random opaque bearer token. SQLite stores only the SHA-256 digest of that token.
4. Send the token in `Authorization: Bearer <token>` for subsequent requests.

Access tokens expire after 30 days. `POST /api/v1/auth/logout` revokes the active token. A frontend should keep the raw token only in memory or an appropriately protected client-side session, and request a new token from fresh Telegram `initData` when needed.

## Endpoints

### Identity
- `POST /api/v1/auth/telegram`
- `GET /api/v1/auth/session`
- `POST /api/v1/auth/logout`
- `GET /api/v1/me`

### Personal tasks
- `GET /api/v1/tasks` — list with optional `status`, `due_from`, `due_to`, `limit`, `offset`.
- `POST /api/v1/tasks` — create.
- `GET /api/v1/tasks/{task_id}`
- `PATCH /api/v1/tasks/{task_id}`
- `DELETE /api/v1/tasks/{task_id}`

Every task query and mutation is scoped to the authenticated user. The Telegram bot uses the same `TaskService` and SQLite repository; supported bot inputs include `/task`, `/tasks`, `/task_done` and natural-language task phrases.

### School profile and academic data
- `GET /api/v1/schools`
- `GET /api/v1/schools/{school_id}/classes`
- `GET /api/v1/registration/status`
- `POST /api/v1/registration` and `PATCH /api/v1/registration`
- `GET /api/v1/schedule?date=YYYY-MM-DD`
- `GET /api/v1/schedule/today`
- `GET /api/v1/schedule/week`
- `GET /api/v1/homework`
- `GET /api/v1/homework/{homework_id}`
- `PATCH /api/v1/homework/{homework_id}/status`
- `GET /api/v1/grades`
- `GET /api/v1/grades/{grade_id}`
- `GET /api/v1/assessments` — upcoming class-wide assessments and tests.
- `POST /api/v1/assessments` — publish an assessment (ADMIN_ID only); insertion creates a class notification.
- `GET /api/v1/school/updates?after_id=0` — class-scoped change feed for the Mini App.

### Synchronization status and development reload
- `GET /api/v1/sync/status` — current user's profile, timetable, homework and grade sync state.
- `POST /api/v1/dev/demo/reload` — rebuild the local demo fixture; available only when `APP_ENV=development`, `DEYLO_ENABLE_DEMO_TOOLS=true` and the authenticated user matches `ADMIN_ID`.

Each sync item exposes `status` (`idle`, `running`, `success`, `error` or `unavailable`), `is_loading`, `retryable`, `last_synced_at`, `last_error` and `updated_at`. The frontend can poll this endpoint while `is_loading=true`, show the last successful data during a refresh, and offer a retry when `retryable=true`. A successful reload is idempotent: it does not duplicate demo lessons, homework or grades, and it preserves the student's per-homework completion status.

Schedule, homework, assessments and school updates are class-scoped. Homework completion status is stored per student. Grades are always filtered by the authenticated student's Telegram ID and cannot be requested for another student.

Database migration 13 adds class assessments and durable school-change events. SQLite triggers record timetable changes, new/updated homework and assessment changes. The bot's school-update dispatcher delivers these events to registered students with per-user deduplication and retry state. Timetable imports are debounced per class to avoid one message per lesson row. Demo fixture rows do not generate notifications.

The assessment API accepts types such as контрольная, самостоятельная, сочинение, тест, опрос and зачёт по карте. The Mini App can use the assessment list and school update feed to render warning cards; the frontend must implement that presentation and handle the `screen=schedule` launch query parameter.

A school profile must reference a school, class and academic year already present in the database. The database is not populated with guessed classes or timetable records. Until an approved school-system integration or a verified import process is connected, these endpoints return only records deliberately loaded into Deylo.

## Local demo data and Telegram bot smoke test

Use a separate local database. The sample school is explicitly named `DEMO — Школа № 12`; the sample class is `9Д`. These are fabricated records and are not an import of real School No. 12 data.

```bash
# .env for an isolated local run
export APP_ENV=development
export DEYLO_ENABLE_DEMO_TOOLS=true
export ADMIN_ID=<your Telegram ID>
export DATABASE_PATH=data/deylo-demo.db

# Fill the explicit DB with the demo profile and fixtures
python -m scripts.seed_demo_data --telegram-id <your Telegram ID> --database-path data/deylo-demo.db --confirm

# Start the API and bot against the same DATABASE_PATH
uvicorn api.app:app --host 127.0.0.1 --port 8000
python main.py
```

The seeder adds 20 weekday lessons, five shared class homework items and three private demo grades. Re-run the command to refresh the fixtures. It preserves an existing user's name and personal homework status. It only tags records with `source='demo'`; do not point it at a production database. The API reload endpoint has the same environment gate and additionally requires the configured admin account.

The Telegram bot reads these same records through shared services: `/school`, `/school_schedule`, `/school_week`, `/homework`, `/homework_done <id>` and `/grades`. The backend tests also cover the registration, schedule, homework, grades, repeated reload, loading status, authorization and error-response flows.

## Database and migration safety

Migrations 10–12 add API sessions, personal tasks and school-data tables. Existing user identifiers and existing tables are preserved. Before applying pending migrations, the database layer creates a versioned SQLite backup. Migration execution uses `BEGIN IMMEDIATE` so concurrently starting bot and API processes cannot both apply the same pending migration chain.

The backend continues to use the current `telegram_id` as its user key for compatibility. A transition to an internal immutable `user_id` requires a separate migration of every related table and is intentionally not mixed into this first integration.

## Testing

The dedicated Mini App workflow runs the API, authentication, task, school-data, migration-locking and wiring tests independently from the existing full project test suite.
