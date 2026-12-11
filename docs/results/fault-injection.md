# Fault-injection report
Run at 2026-12-11 18:18 (UTC+5) against http://localhost:8080, stack: nginx + api-1/2/3 + PostgreSQL 16 + Redis 7

## 1. Load balancing
60 requests through nginx -> {'api-1': 20, 'api-2': 20, 'api-3': 20}
Result: PASS (round robin over 3 replicas)

## 2. Replica crash during bookings (docker kill api-2)
t+0.15 s: docker kill api-2 -> ' Container campus-booking-api-2-1 Killed'
30 booking requests finished in 2.3 s: 30 x 201, 0 gave up
Requests that needed a retry: 3; responses seen by them: [[502, 201], [502, 201], [502, 201]]
Retries answered from the idempotency store (booking had been saved before the failure): 0
Database: bookings with 'Crash test' title (rows, distinct titles) = 30|30
Result: PASS - every booking exists exactly once, none lost, none duplicated
Restart api-2: 'campus-booking-api-2-1 Started'

## 3. 30 students race for the same slot through 3 replicas
Status codes: {409: 29, 201: 1}
Result: PASS - exactly one booking wins

## 4. Redis outage
docker stop redis -> 'campus-booking-redis-1 Stopped'
GET /rooms -> 200 (X-Cache MISS), login -> 200, booking -> 201, /health/ready redis = 'down (cache bypassed)'
docker start redis -> 'campus-booking-redis-1 Started'
Result: PASS - Redis is only a cache, the service degrades gracefully

## 5. PostgreSQL outage (CP behaviour)
docker stop postgres -> 'pus-booking-postgres-1 Stopped'
POST /bookings -> 503 database_unavailable in 4.21 s; /health/ready -> 503
docker start postgres -> 'pus-booking-postgres-1 Started'
Service ready again 0.2 s after the database started; retry with the same key -> 201
Result: PASS - no booking accepted without the database; automatic recovery

## 6. Invariant check in PostgreSQL
Overlapping ACTIVE bookings: 0; duplicate idempotency keys: 0
Result: PASS
