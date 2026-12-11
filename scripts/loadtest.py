"""Load test through nginx: 3 API replicas vs 1 replica.

    python scripts/loadtest.py               # writes docs/results/benchmark.md and benchmark.json

Workload per virtual user (a student using the app), in a loop:
  70 % GET /rooms?min_capacity=..   (search, served from the Redis cache most of the time)
  20 % GET /rooms/{id}/schedule      (always PostgreSQL)
  10 % POST /bookings                (row locks + constraint; many end in 409 slot_taken, as in real life)
"""

import asyncio
import json
import multiprocessing as mp
import random
import statistics
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

BASE = "http://localhost:8080"
API = BASE + "/api/v1"
ROOT = Path(__file__).resolve().parents[1]
CAMPUS = timezone(timedelta(hours=5))
USERS = 60
PROCESSES = 6  # one Python process cannot generate enough load on its own (first run: client CPU-bound)
DURATION_S = 20


def compose(*args):
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True).stdout


def pct(values, p):
    values = sorted(values)
    k = (len(values) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


async def setup(client: httpx.AsyncClient) -> list[dict]:
    """Register the load-test students (only failed logins are rate-limited, so this is fine)."""
    tag = uuid.uuid4().hex[:6]
    headers = []
    for i in range(USERS):
        email = f"load-{tag}-{i}@campus.example.com"
        await client.post(API + "/auth/register", json={"email": email, "password": "Load#2026x", "full_name": "Load"})
        r = await client.post(API + "/auth/login", json={"email": email, "password": "Load#2026x"})
        headers.append({"Authorization": "Bearer " + r.json()["access_token"]})
    return headers


async def user_loop(client, headers, room_ids, stop_at, samples):
    while time.perf_counter() < stop_at:
        roll = random.random()
        if roll < 0.7:
            name, coro = "search", client.get(API + "/rooms", params={"min_capacity": random.choice([1, 10, 25])},
                                              headers=headers)
        elif roll < 0.9:
            day = (datetime.now(CAMPUS) + timedelta(days=random.randint(1, 20))).date().isoformat()
            name, coro = "schedule", client.get(f"{API}/rooms/{random.choice(room_ids)}/schedule",
                                                params={"date": day}, headers=headers)
        else:
            start = (datetime.now(CAMPUS) + timedelta(days=random.randint(1, 25))).replace(
                hour=random.randint(8, 20), minute=0, second=0, microsecond=0)
            body = {"room_id": random.choice(room_ids), "title": "Load test", "attendees": 1,
                    "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat()}
            name, coro = "book", client.post(API + "/bookings", json=body,
                                             headers={**headers, "Idempotency-Key": str(uuid.uuid4())})
        t = time.perf_counter()
        try:
            r = await coro
            code = r.status_code
        except httpx.HTTPError:
            code = "error"
        samples.append((name, (time.perf_counter() - t) * 1000, code))


async def _worker_async(headers, room_ids, duration_s):
    limits = httpx.Limits(max_connections=len(headers), max_keepalive_connections=len(headers))
    samples: list = []
    async with httpx.AsyncClient(timeout=20, limits=limits) as client:
        stop_at = time.perf_counter() + duration_s
        await asyncio.gather(*(user_loop(client, h, room_ids, stop_at, samples) for h in headers))
    return samples


def worker(args):
    return asyncio.run(_worker_async(*args))


async def _prepare():
    async with httpx.AsyncClient(timeout=20) as client:
        headers = await setup(client)
        room_ids = [r["id"] for r in (await client.get(API + "/rooms", headers=headers[0])).json()]
    return headers, room_ids


def container_cpu() -> dict:
    """CPU % per container (docker stats); 100 % = one full core."""
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}}"],
                         capture_output=True, text=True).stdout
    cpu = {}
    for line in out.splitlines():
        name, value = line.rsplit(" ", 1)
        if name.startswith("campus-booking-"):
            cpu[name.removeprefix("campus-booking-").removesuffix("-1")] = float(value.rstrip("%"))
    return cpu


def run_phase(label: str) -> dict:
    headers, room_ids = asyncio.run(_prepare())
    chunks = [(headers[i::PROCESSES], room_ids, DURATION_S) for i in range(PROCESSES)]
    started = time.perf_counter()
    with mp.Pool(PROCESSES) as pool:
        pending = pool.map_async(worker, chunks)
        time.sleep(DURATION_S / 2)
        cpu = container_cpu()  # snapshot in the middle of the run
        samples = [s for part in pending.get() for s in part]
    elapsed = time.perf_counter() - started
    result = {"label": label, "users": USERS, "duration_s": round(elapsed, 1), "cpu_pct": cpu, "endpoints": {}}
    for name in ("search", "schedule", "book", "all"):
        rows = [s for s in samples if name == "all" or s[0] == name]
        lat = [s[1] for s in rows]
        codes = {}
        for s in rows:
            codes[str(s[2])] = codes.get(str(s[2]), 0) + 1
        server_errors = sum(v for k, v in codes.items() if k == "error" or k.startswith("5"))
        result["endpoints"][name] = {
            "requests": len(rows), "rps": round(len(rows) / elapsed, 1),
            "p50_ms": round(statistics.median(lat), 1), "p95_ms": round(pct(lat, 95), 1),
            "p99_ms": round(pct(lat, 99), 1), "server_error_rate_pct": round(100 * server_errors / len(rows), 2),
            "status_codes": codes,
        }
    return result


def table(res: dict) -> list[str]:
    lines = [f"### {res['label']} ({res['users']} concurrent users, {res['duration_s']} s)", "",
             "| Endpoint | Requests | RPS | p50 ms | p95 ms | p99 ms | 5xx % | Status codes |",
             "|---|---|---|---|---|---|---|---|"]
    for name, e in res["endpoints"].items():
        lines.append(f"| {name} | {e['requests']} | {e['rps']} | {e['p50_ms']} | {e['p95_ms']} | {e['p99_ms']} "
                     f"| {e['server_error_rate_pct']} | {e['status_codes']} |")
    cpu = ", ".join(f"{k} {v:.0f} %" for k, v in sorted(res["cpu_pct"].items()))
    return lines + ["", f"CPU in the middle of the run (100 % = one core): {cpu}", ""]


def main():
    compose("up", "-d", "--wait")  # make sure all three replicas are running and healthy
    running = [n for n in compose("ps", "--status", "running", "--services").split() if n.startswith("api-")]
    assert sorted(running) == ["api-1", "api-2", "api-3"], running
    print("phase 1: 3 replicas")
    three = run_phase("3 API replicas behind nginx")
    print(json.dumps(three["endpoints"]["all"]))
    compose("stop", "api-2", "api-3")
    time.sleep(6)  # let nginx notice that the two replicas are gone
    print("phase 2: 1 replica")
    one = run_phase("1 API replica (api-2 and api-3 stopped)")
    print(json.dumps(one["endpoints"]["all"]))
    compose("start", "api-2", "api-3")

    out_dir = ROOT / "docs" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "benchmark.json").write_text(json.dumps([three, one], indent=2))
    speedup = three["endpoints"]["all"]["rps"] / one["endpoints"]["all"]["rps"]
    md = ["# Load test", "",
          f"Run at {datetime.now(CAMPUS):%Y-%m-%d %H:%M} (UTC+5) on one laptop (Docker Desktop, Windows 11). "
          "Client: scripts/loadtest.py (6 Python processes, asyncio + httpx) through nginx on localhost:8080.", "",
          "Workload: 70 % room search, 20 % room schedule, 10 % booking attempts "
          "(random room and hour, so many attempts end in 409 slot_taken - expected business result, not an error).",
          ""] + table(three) + table(one) + [
          f"Throughput with 3 replicas is **{speedup:.2f}x** the throughput with 1 replica.", ""]
    (out_dir / "benchmark.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
