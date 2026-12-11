# CAP / PACELC position

## Short answer

* **Bookings are CP / EC.** One PostgreSQL primary is the single source of truth. If it cannot be
  reached, the API refuses the request with `503 database_unavailable` instead of guessing.
  In normal operation every booking is checked and written inside one serialisable step
  (row locks + `EXCLUDE` constraint), so we pay some latency for consistency.
* **The room catalogue is cached (EL for reads).** The list of rooms is served from Redis for up to
  30 s. A student may briefly see an old capacity or equipment list - harmless, and admins'
  changes invalidate the cache immediately. Availability is never cached.
* **The API tier is stateless and replicated**, so losing an API replica does not affect
  consistency or availability: nginx sends traffic to the other replicas.

## Why CP for bookings

A double booking is the one failure the system exists to prevent. With an AP design (e.g. two
database nodes accepting writes during a partition) two students could each book room 101 for
10:00 on different sides of the partition, and the conflict would only be found after the
partition heals - when both already planned their meeting. Refusing the booking for the duration
of an outage is the better trade-off: the student can retry a minute later, and nobody is promised
a room that is not theirs.

## PACELC

| Situation | Choice | What happens |
|---|---|---|
| **P**artition / database unreachable | **C** over A | `POST /bookings` -> 503; nothing is written; clients retry with the same Idempotency-Key, which is safe |
| **E**lse, normal operation | **C** over L for bookings | locks serialise bookings of one room and of one student; p50 ~70 ms, p95 ~340 ms at 60 users |
| **E**lse, normal operation | **L** over C for the room catalogue | Redis cache, 30 s TTL, invalidated on admin change |

## What happens when ...

| Event | Behaviour | Proven by |
|---|---|---|
| An API replica crashes mid-request | nginx retries GETs elsewhere; a POST that was in flight returns 502; the client retries with the same key -> booking exists exactly once | `scripts/chaos.py` experiment 2 |
| Two requests for the same slot arrive at different replicas | both reach the same PostgreSQL; the room row lock makes the second wait, it then sees the first booking -> 409 | experiment 3, `test_twenty_students_race_for_one_slot` |
| A client retries a timed-out request | the idempotency key returns the stored result, no second booking | `test_ten_retries_with_the_same_key_create_one_booking` |
| Redis goes down | cache is bypassed (reads go to PostgreSQL), failed-login limiter is skipped (fails open) | experiment 4, `test_redis_down_service_keeps_working` |
| PostgreSQL restarts | requests get 503 while it is down; the connection pool (`pool_pre_ping`) reconnects automatically | experiment 5, `test_database_down_returns_503` |
| Latency spikes between API and database | `statement_timeout` (5 s) and `connect_timeout` (3 s) bound the wait; the request fails with 503 rather than hanging | `app/db.py` |

## Limits of this design (honest)

* The single PostgreSQL primary is a single point of failure for **writes**. The next step would
  be a synchronous standby (`synchronous_commit = on`) with automatic failover (Patroni), which keeps
  CP and removes the SPOF - at the cost of one extra network round trip per commit (PACELC "EC").
* Redis is not replicated; it does not need to be, because it holds no data that cannot be rebuilt.
