"""Fault-injection experiments against the running stack (docker compose up -d first).

    python scripts/chaos.py            # writes docs/results/fault-injection.md

Experiments
  1. Load balancing      - requests are spread over api-1/2/3
  2. Replica crash       - `docker kill` api-2 while 30 students book; clients retry with the
                           SAME Idempotency-Key -> every booking exists exactly once
  3. Race via nginx      - 30 students book one slot at once through 3 replicas -> exactly 1 wins
  4. Redis outage        - cache/rate-limit gone -> everything still works (cache MISS)
  5. PostgreSQL outage   - bookings are refused with 503 (CP), service recovers on restart
  6. Invariant check     - SQL: no overlapping ACTIVE bookings, no duplicate bookings
"""

import collections
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

BASE = "http://localhost:8080"
API = BASE + "/api/v1"
ROOT = Path(__file__).resolve().parents[1]
CAMPUS = timezone(timedelta(hours=5))
report: list[str] = []


def say(line: str = "") -> None:
    print(line, flush=True)
    report.append(line)


def compose(*args: str) -> str:
    r = subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


def psql(sql: str) -> str:
    return compose("exec", "-T", "postgres", "psql", "-U", "booking", "-d", "booking", "-tAc", sql)


def wait_ready(timeout: float = 60) -> float:
    start = time.time()
    while time.time() - start < timeout:
        try:
            if httpx.get(BASE + "/health/ready", timeout=2).status_code == 200:
                return time.time() - start
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise TimeoutError("stack did not become ready")


def token(email: str, password: str) -> dict:
    r = httpx.post(API + "/auth/login", json={"email": email, "password": password}, timeout=10)
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def new_students(n: int, tag: str) -> list[dict]:
    headers = []
    for i in range(n):
        email = f"chaos-{tag}-{i}@campus.example.com"
        httpx.post(API + "/auth/register", json={"email": email, "password": "Chaos#2026", "full_name": f"Chaos {i}"},
                   timeout=10)
        headers.append(token(email, "Chaos#2026"))
    return headers


def rooms(headers: dict) -> list[int]:
    return [r["id"] for r in httpx.get(API + "/rooms", headers=headers, timeout=10).json()]


def slot(days: int, hour: int, minutes: int = 60) -> tuple[str, str]:
    start = (datetime.now(CAMPUS) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return start.isoformat(), (start + timedelta(minutes=minutes)).isoformat()


def book_with_retry(headers: dict, body: dict, attempts: int = 8) -> dict:
    """A well-behaved client: on network errors / 502 / 503 it retries with the SAME key."""
    key = str(uuid.uuid4())
    log = []
    for attempt in range(1, attempts + 1):
        try:
            r = httpx.post(API + "/bookings", json=body, headers={**headers, "Idempotency-Key": key}, timeout=10)
            log.append(r.status_code)
            if r.status_code not in (502, 503, 504):
                return {"status": r.status_code, "body": r.json(), "attempts": attempt, "log": log,
                        "replayed": r.headers.get("idempotent-replayed") == "true"}
        except httpx.HTTPError as e:
            log.append(type(e).__name__)
        time.sleep(0.3 * attempt)
    return {"status": "gave-up", "attempts": attempts, "log": log}


def parallel(fn, items):
    results = [None] * len(items)
    gate = threading.Barrier(len(items))

    def run(i, item):
        gate.wait()
        results[i] = fn(item)

    threads = [threading.Thread(target=run, args=(i, it)) for i, it in enumerate(items)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


# ---------------------------------------------------------------- experiments


def exp_load_balancing():
    say("## 1. Load balancing")
    c = collections.Counter(httpx.get(BASE + "/health/live", timeout=5).headers["x-instance"] for _ in range(60))
    say(f"60 requests through nginx -> {dict(sorted(c.items()))}")
    say(f"Result: {'PASS' if len(c) == 3 and min(c.values()) >= 15 else 'FAIL'} (round robin over 3 replicas)")


def exp_replica_crash():
    say("\n## 2. Replica crash during bookings (docker kill api-2)")
    students = new_students(30, "crash")
    room_ids = rooms(students[0])
    bodies = []
    for i in range(30):  # 30 different (room, day) slots: no conflicts between students
        start, end = slot(days=2 + i // len(room_ids), hour=9)
        bodies.append({"room_id": room_ids[i % len(room_ids)], "title": f"Crash test {i}", "attendees": 2,
                       "starts_at": start, "ends_at": end})

    def killer():
        time.sleep(0.15)
        say(f"t+0.15 s: docker kill api-2 -> {compose('kill', 'api-2')[-40:]!r}")

    k = threading.Thread(target=killer)
    k.start()
    t0 = time.time()
    results = parallel(lambda pair: book_with_retry(*pair), list(zip(students, bodies)))
    k.join()
    elapsed = time.time() - t0
    ok = [r for r in results if r["status"] == 201]
    retried = [r for r in results if r["attempts"] > 1]
    ids = [r["body"]["id"] for r in ok]
    say(f"30 booking requests finished in {elapsed:.1f} s: {len(ok)} x 201, "
        f"{sum(r['status'] == 'gave-up' for r in results)} gave up")
    say(f"Requests that needed a retry: {len(retried)}; responses seen by them: "
        f"{[r['log'] for r in retried][:6]}")
    say(f"Retries answered from the idempotency store (booking had been saved before the failure): "
        f"{sum(r['replayed'] for r in retried)}")
    titles = psql("SELECT count(*), count(DISTINCT title) FROM bookings WHERE title LIKE 'Crash test %'")
    say(f"Database: bookings with 'Crash test' title (rows, distinct titles) = {titles}")
    passed = len(ok) == 30 and len(set(ids)) == 30 and titles == "30|30"
    say(f"Result: {'PASS' if passed else 'FAIL'} - every booking exists exactly once, none lost, none duplicated")
    say(f"Restart api-2: {compose('start', 'api-2')[-30:]!r}")


def exp_race():
    say("\n## 3. 30 students race for the same slot through 3 replicas")
    students = new_students(30, "race")
    start, end = slot(days=10, hour=14)
    body = {"room_id": rooms(students[0])[0], "title": "Race", "attendees": 2, "starts_at": start, "ends_at": end}
    results = parallel(lambda h: book_with_retry(h, body), students)
    codes = collections.Counter(r["status"] for r in results)
    say(f"Status codes: {dict(codes)}")
    say(f"Result: {'PASS' if codes.get(201) == 1 and codes.get(409) == 29 else 'FAIL'} - exactly one booking wins")


def exp_redis_down(headers):
    say("\n## 4. Redis outage")
    say(f"docker stop redis -> {compose('stop', 'redis')[-30:]!r}")
    r1 = httpx.get(API + "/rooms", headers=headers, timeout=10)
    login = httpx.post(API + "/auth/login", json={"email": "daniyar@campus.example.com", "password": "Student#2026"},
                       timeout=10)
    start, end = slot(days=12, hour=16)
    b = book_with_retry(headers, {"room_id": rooms(headers)[1], "title": "Redis down", "attendees": 2,
                                  "starts_at": start, "ends_at": end})
    ready = httpx.get(BASE + "/health/ready", timeout=5).json()
    say(f"GET /rooms -> {r1.status_code} (X-Cache {r1.headers.get('x-cache')}), login -> {login.status_code}, "
        f"booking -> {b['status']}, /health/ready redis = {ready['redis']!r}")
    say(f"docker start redis -> {compose('start', 'redis')[-30:]!r}")
    passed = r1.status_code == 200 and login.status_code == 200 and b["status"] == 201
    say(f"Result: {'PASS' if passed else 'FAIL'} - Redis is only a cache, the service degrades gracefully")


def exp_postgres_down(headers):
    say("\n## 5. PostgreSQL outage (CP behaviour)")
    start, end = slot(days=13, hour=10)
    body = {"room_id": rooms(headers)[2], "title": "DB down", "attendees": 2, "starts_at": start, "ends_at": end}
    say(f"docker stop postgres -> {compose('stop', 'postgres')[-30:]!r}")
    t0 = time.time()
    r = httpx.post(API + "/bookings", json=body, headers={**headers, "Idempotency-Key": "db-down-attempt-1"},
                   timeout=15)
    took = time.time() - t0
    ready = httpx.get(BASE + "/health/ready", timeout=10)
    say(f"POST /bookings -> {r.status_code} {r.json().get('error')} in {took:.2f} s; "
        f"/health/ready -> {ready.status_code}")
    say(f"docker start postgres -> {compose('start', 'postgres')[-30:]!r}")
    recovered_in = wait_ready()
    r2 = httpx.post(API + "/bookings", json=body, headers={**headers, "Idempotency-Key": "db-down-attempt-1"},
                    timeout=15)
    say(f"Service ready again {recovered_in:.1f} s after the database started; "
        f"retry with the same key -> {r2.status_code}")
    passed = r.status_code == 503 and r2.status_code == 201
    say(f"Result: {'PASS' if passed else 'FAIL'} - no booking accepted without the database; automatic recovery")


def exp_invariants():
    say("\n## 6. Invariant check in PostgreSQL")
    overlaps = psql("SELECT count(*) FROM bookings a JOIN bookings b ON a.room_id = b.room_id AND a.id < b.id "
                    "AND a.status = 'ACTIVE' AND b.status = 'ACTIVE' "
                    "AND tstzrange(a.starts_at, a.ends_at) && tstzrange(b.starts_at, b.ends_at)")
    keys = psql("SELECT count(*) - count(DISTINCT (user_id, key)) FROM idempotency_keys")
    say(f"Overlapping ACTIVE bookings: {overlaps}; duplicate idempotency keys: {keys}")
    say(f"Result: {'PASS' if overlaps == '0' and keys == '0' else 'FAIL'}")


def main():
    wait_ready()
    say("# Fault-injection report")
    say(f"Run at {datetime.now(CAMPUS):%Y-%m-%d %H:%M} (UTC+5) against {BASE}, "
        "stack: nginx + api-1/2/3 + PostgreSQL 16 + Redis 7\n")
    student = token("aigerim@campus.example.com", "Student#2026")
    exp_load_balancing()
    exp_replica_crash()
    wait_ready()
    exp_race()
    exp_redis_down(student)
    exp_postgres_down(student)
    exp_invariants()
    out = ROOT / "docs" / "results" / "fault-injection.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"\nreport -> {out}")


if __name__ == "__main__":
    main()
