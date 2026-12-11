# Architecture

## High-level design (HLD)

![HLD](diagrams/hld.png)

| Component | Role | Why |
|---|---|---|
| **nginx** | Single entry point on port 8080; round-robin load balancing over 3 replicas; skips a replica that refuses connections | Clients need one address; replicas can come and go |
| **api-1/2/3** | Identical, stateless FastAPI containers (same image) | Horizontal scaling and fault tolerance; any replica can serve any request because all state is in PostgreSQL |
| **PostgreSQL 16** | Single source of truth: users, rooms, bookings, idempotency keys, audit log | Transactions, row locks and constraints are what make "no double booking" provable |
| **Redis 7** | Cache for the room catalogue (30 s) and counters of failed logins | Takes repetitive reads off the database; holds nothing that cannot be rebuilt |
| **migrate** | One-shot container: `alembic upgrade head` + idempotent seed | The schema always matches the code before any API replica starts |

## Low-level design (LLD)

Code is layered: **routers** (HTTP, validation, auth) -> **services** (business logic,
transactions) -> **models** (ORM). Pure business rules live in `app/rules.py` and are unit-tested
without a database.

![LLD classes](diagrams/lld-classes.png)

### Booking request, step by step

![Sequence](diagrams/sequence-booking.png)

### Booking lifecycle

![States](diagrams/booking-states.png)

## Data model (ERD)

![ERD](diagrams/erd.png)

### Normalisation (3NF)

* Every table has a single-column or composite primary key and only atomic values (1NF).
* No partial dependencies: the only composite key, `room_equipment(room_id, equipment_id)`, has no
  other columns (2NF).
* No transitive dependencies (3NF): a booking stores `room_id`, not the room name or building;
  a room stores `building_id`, not the address; equipment names live once in `equipment` and rooms
  link to them through `room_equipment` (many-to-many) instead of a comma-separated text column.
* `idempotency_keys.response_body` (JSONB) is a stored *copy of a response*, not a fact about the
  booking, so it does not break normalisation; `audit_log.details` is likewise historical.

### Integrity constraints

| Constraint | Protects against |
|---|---|
| `ex_bookings_no_overlap`: `EXCLUDE USING gist (room_id WITH =, tstzrange(starts_at, ends_at) WITH &&) WHERE status = 'ACTIVE'` | double booking, even if application code had a bug (needs `btree_gist`) |
| `ck_bookings_time_order` (`ends_at > starts_at`), `ck_bookings_attendees`, `ck_rooms_capacity` | impossible values |
| `ck_bookings_cancelled_at`: `(status = 'CANCELLED') = (cancelled_at IS NOT NULL)` | inconsistent state |
| `uq_idempotency_user_key (user_id, key)` | the same retried request creating two bookings |
| `UNIQUE (building_id, name)`, `UNIQUE(email)`, `ck_users_email_lowercase` | duplicate rooms / accounts |
| Foreign keys with `ON DELETE RESTRICT` | deleting a room or user that still has bookings |

### Indexes

| Index | Query it serves |
|---|---|
| `ix_bookings_room_starts (room_id, starts_at)` | room schedule for a day; overlap check |
| `ix_bookings_user_starts (user_id, starts_at)` | "my bookings"; max-3-upcoming rule |
| GiST index behind `ex_bookings_no_overlap` | overlap detection on insert |
| `ix_rooms_building_id` | rooms of a building |
| `ix_audit_created_at` | newest audit entries first |
| unique indexes above | idempotency lookups, login by e-mail |

## Concurrency control and idempotency

* **Transaction isolation:** PostgreSQL default `READ COMMITTED` plus explicit row locks. Inside
  `POST /bookings` the service locks the student row and then the room row with
  `SELECT ... FOR NO KEY UPDATE`, always in this order (no lock cycles -> no deadlocks).
  A second booking of the same room waits for the first transaction and then sees its result.
* **Why `FOR NO KEY UPDATE` and not `FOR UPDATE`:** inserting an idempotency key or a booking takes
  a `FOR KEY SHARE` lock on the referenced user/room (foreign key). `FOR UPDATE` conflicts with it,
  and two parallel requests of the same student deadlocked - our concurrency test found this.
  `FOR NO KEY UPDATE` does not conflict with foreign-key locks but still serialises bookings.
* **Idempotency keys:** every `POST /bookings` needs an `Idempotency-Key` header. The key row is
  inserted *first*, in the same transaction as the booking; a concurrent duplicate blocks on the
  unique index and afterwards returns the stored response (`Idempotent-Replayed: true`). A key
  reused with a different body -> 422. Failed requests are rolled back together with their key,
  so the key can be retried.
* **Cancel is idempotent by state:** cancelling an already cancelled booking returns it unchanged.

## Deployment (docker-compose)

* **Start order:** `postgres` and `redis` must be *healthy* (health checks `pg_isready`,
  `redis-cli ping`) -> `migrate` must *complete successfully* -> `api-1..3` must be *healthy*
  (`/health/live`) -> `nginx` starts. `depends_on` with `condition:` enforces this.
* **Networking:** one private bridge network; only nginx publishes a port (8080). PostgreSQL and
  Redis are not reachable from outside. nginx re-resolves replica names through Docker DNS every 5 s.
* **Persistence:** named volume `pgdata` for PostgreSQL. Redis runs without persistence (cache).
* **Restart policy:** `unless-stopped` for long-running services; `migrate` runs once.
* **Images:** multi-stage Dockerfile - `runtime` (API, non-root user, health check) and `test`
  (adds pytest; used by `docker compose run --rm tests`).
