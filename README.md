# Campus Room Booking

A distributed backend for booking university rooms. Many students can book at the same time,
and the system guarantees that a room is **never booked twice** for overlapping time - even when
requests hit different API replicas, clients retry, or a replica crashes.

CSS4004 Distributed Systems - final project. Author: Nikita Pak.
Repository: https://github.com/nikitapak162005-ai/campus-booking

```
client ──> nginx :8080 ──> api-1 ┐
                       ├──> api-2 ├──> PostgreSQL 16 (source of truth)
                       └──> api-3 ┘──> Redis 7 (cache)
```

## Run it (one command)

Requirements: Docker with Docker Compose v2.

```bash
docker compose up -d --build
```

The first start builds the images, runs the database migrations and loads demo data
(about 1-2 minutes). Then open:

* Swagger UI: http://localhost:8080/docs
* OpenAPI spec: http://localhost:8080/openapi.json (also saved in [docs/openapi.json](docs/openapi.json))
* Health: http://localhost:8080/health/ready

Demo accounts (seed data, for local use only):

| Role | E-mail | Password |
|---|---|---|
| admin | `admin@campus.example.com` | `Admin#2026` |
| student | `aigerim@campus.example.com` | `Student#2026` |
| student | `daniyar@campus.example.com` | `Student#2026` |

Stop everything: `docker compose down` (add `-v` to also delete the database volume).

### Try it with curl

```bash
TOKEN=$(curl -s -X POST localhost:8080/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"aigerim@campus.example.com","password":"Student#2026"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

curl -s "localhost:8080/api/v1/rooms?min_capacity=20&equipment=projector" -H "Authorization: Bearer $TOKEN"

curl -s -X POST localhost:8080/api/v1/bookings -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: my-first-booking-001' \
  -d '{"room_id":1,"title":"Study group","attendees":8,"starts_at":"2026-12-20T10:00:00+05:00","ends_at":"2026-12-20T11:30:00+05:00"}'
```

(Use a date within the next 30 days, between 08:00 and 22:00, on a 15-minute grid.)
Send the same booking again with the same `Idempotency-Key`: you get the same booking back
(`Idempotent-Replayed: true`). With a new key you get `409 slot_taken`.

## Tests

```bash
docker compose run --rm tests
```

Runs 82 unit, integration, concurrency and failure tests against a separate `booking_test`
database (created from the Alembic migrations for every run) and prints coverage (97 %).
Latest report: [docs/results/test-report.txt](docs/results/test-report.txt).

## Fault injection and load test

These scripts run on the host against the running stack (Python 3.11+, `pip install httpx`):

```bash
python scripts/chaos.py      # kills a replica, stops Redis and PostgreSQL, races 30 clients
python scripts/loadtest.py   # 60 users for 20 s with 3 replicas, then with 1 replica
```

Results: [fault-injection.md](docs/results/fault-injection.md), [benchmark.md](docs/results/benchmark.md).

| Measurement | Result |
|---|---|
| 30 parallel requests for one slot through 3 replicas | 1 created, 29 x `409 slot_taken` |
| `docker kill api-2` during 30 bookings, clients retry with the same key | 30/30 bookings, each exactly once |
| PostgreSQL stopped | bookings refused with `503` (CP); ready again 0.2 s after restart |
| Redis stopped | everything keeps working without cache |
| Throughput, 60 users | 452 req/s with 3 replicas vs 198 req/s with 1 (2.28x), p95 340 ms |

## Documentation

* [Requirements, NFRs and capacity estimate](docs/requirements.md)
* [Architecture: HLD, LLD, ERD, concurrency, deployment](docs/architecture.md)
* [CAP / PACELC position](docs/cap-pacelc.md)
* [AI-use statement](docs/AI_USE.md)
* Slides: [slides/slides.pdf](slides/slides.pdf)

## Project structure

```
app/
  main.py            FastAPI app, error handlers, health checks
  routers/           HTTP layer: auth, rooms, bookings, admin
  services/          business logic and transactions
  rules.py           booking rules as pure functions (unit-tested)
  idempotency.py     Idempotency-Key handling
  cache.py           Redis cache and failed-login limiter
  models.py, schemas.py, security.py, db.py, config.py, seed.py
migrations/          Alembic migration (schema, constraints, indexes)
tests/unit/          rules, security, validation (no database)
tests/integration/   API, concurrency and failure tests (real PostgreSQL + Redis)
scripts/             chaos.py, loadtest.py, render_diagrams.py
nginx/               load balancer image and config
docs/                requirements, architecture, CAP/PACELC, diagrams, results
```

## Configuration

All settings have working defaults for local use. For anything beyond a demo, override at least
`JWT_SECRET`, `POSTGRES_PASSWORD` and `ADMIN_PASSWORD` (see [.env.example](.env.example)).
