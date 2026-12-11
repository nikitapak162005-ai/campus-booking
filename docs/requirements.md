# Requirements and capacity estimation

## Problem

Students and staff book university rooms (classrooms, labs, meeting rooms) for study groups,
club meetings and defences. Today this happens in chats and spreadsheets, which leads to
**double bookings**, rooms that are "reserved" but never used, and no history of who booked what.

The service must let many people book at the same time - e.g. at the start of a semester or
before exam week, when hundreds of students search and book within minutes - while guaranteeing
that **one room can never be booked twice for overlapping time**.

## Functional requirements

| # | Requirement | Endpoint(s) | Role |
|---|---|---|---|
| FR1 | Register a student account (strong password, unique e-mail) | `POST /auth/register` | public |
| FR2 | Log in and receive a JWT; brute-force protection | `POST /auth/login` | public |
| FR3 | Search rooms by building, minimum capacity, equipment and free time window | `GET /rooms` | student |
| FR4 | See the busy time slots of a room for a given day | `GET /rooms/{id}/schedule` | student |
| FR5 | Book a room: no overlaps, opening hours 08:00-22:00, max 3 h, 15-min grid, capacity, at most 30 days ahead, max 3 upcoming bookings per student; idempotent | `POST /bookings` | student |
| FR6 | List my bookings (upcoming / past / all, by status) | `GET /bookings` | student |
| FR7 | Cancel a booking: owner at least 1 h before start, admin any time before start | `POST /bookings/{id}/cancel` | student, admin |
| FR8 | Add a room with equipment | `POST /rooms` | admin |
| FR9 | Change capacity / equipment or take a room out of service (its upcoming bookings are cancelled) | `PATCH /rooms/{id}` | admin |
| FR10 | See all bookings with filters (room, date, status) | `GET /admin/bookings` | admin |
| FR11 | Audit log of every change (who, what, when) | `GET /admin/audit-log` | admin |
| FR12 | Usage statistics (upcoming bookings, busiest rooms) | `GET /admin/stats` | admin |

All endpoints are under `/api/v1`. The full contract is in [openapi.json](openapi.json) and live at
`http://localhost:8080/docs` (Swagger UI).

## Non-functional requirements (measurable)

| # | Requirement | Target | Measured | Evidence |
|---|---|---|---|---|
| NFR1 | Latency through the load balancer, 60 concurrent users | p95 < 500 ms | p95 **340 ms** (3 replicas) | [benchmark.md](results/benchmark.md) |
| NFR2 | Peak throughput (see capacity estimate) | >= 170 req/s | **452 req/s** (3 replicas) | [benchmark.md](results/benchmark.md) |
| NFR3 | No double bookings under concurrency | 0 overlaps | 30 parallel clients on one slot: **1 created, 29 x 409**; SQL check: **0 overlaps** | [fault-injection.md](results/fault-injection.md), tests |
| NFR4 | Losing one API replica loses no booking and creates no duplicate | 0 lost, 0 duplicates | `docker kill api-2` during 30 bookings: **30/30 created once** | [fault-injection.md](results/fault-injection.md) |
| NFR5 | Recovery after a database restart | ready < 10 s | ready **0.2 s** after PostgreSQL started | [fault-injection.md](results/fault-injection.md) |
| NFR6 | Security: hashed passwords, expiring tokens, brute-force limit, RBAC | bcrypt, JWT 2 h, 5 failed logins/min -> 429, admin-only endpoints | all covered by tests | [test-report.txt](results/test-report.txt) |
| NFR7 | Automated test coverage of the application code | >= 80 % | **97 %** (82 tests) | [test-report.txt](results/test-report.txt) |
| NFR8 | Reproducible deployment | one command from a clean clone | `docker compose up -d --build` | [README](../README.md) |

## Capacity estimation

Assumptions for a mid-size university (round numbers, stated so they can be challenged):

| Quantity | Assumption | Result |
|---|---|---|
| Users | 10 000 students + 500 staff | ~10 500 accounts |
| Rooms | 300 bookable rooms | |
| Bookings | each room booked ~6 times per working day | ~1 800 bookings/day, ~470 000/year |
| Normal traffic | 1 000 active users/day x 30 requests | ~30 000 requests/day, ~1 req/s average |
| Peak traffic | start of semester: 3 000 students in one hour, 20 requests each, x10 burst factor inside the hour | 60 000 req/h = 17 req/s average, **~170 req/s burst** |
| Read/write mix | searching and viewing schedules dominate | ~90 % reads, ~10 % writes |
| Storage | booking row + indexes ~0.6 KB, audit row ~0.4 KB, idempotency row ~0.5 KB | ~0.75 GB/year; idempotency keys can be purged after 24 h |

Conclusion: three small API replicas (measured 452 req/s on a laptop) cover the estimated
peak with ~2.6x headroom. A single PostgreSQL instance easily stores years of bookings; the
measured bottleneck is CPU of the Python API processes, which scale horizontally (more replicas),
and PostgreSQL is the next component to watch (64 % CPU at peak load in the test).
