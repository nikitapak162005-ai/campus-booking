# Load test

Run at 2026-12-11 18:25 (UTC+5) on one laptop (Docker Desktop, Windows 11). Client: scripts/loadtest.py (6 Python processes, asyncio + httpx) through nginx on localhost:8080.

Workload: 70 % room search, 20 % room schedule, 10 % booking attempts (random room and hour, so many attempts end in 409 slot_taken - expected business result, not an error).

### 3 API replicas behind nginx (60 concurrent users, 21.0 s)

| Endpoint | Requests | RPS | p50 ms | p95 ms | p99 ms | 5xx % | Status codes |
|---|---|---|---|---|---|---|---|
| search | 6629 | 316.2 | 60.1 | 297.8 | 332.6 | 0.0 | {'200': 6629} |
| schedule | 1907 | 91.0 | 84.3 | 363.3 | 407.6 | 0.0 | {'200': 1907} |
| book | 946 | 45.1 | 130.9 | 488.2 | 563.9 | 0.0 | {'409': 146, '201': 178, '400': 622} |
| all | 9482 | 452.2 | 72.6 | 340.2 | 454.3 | 0.0 | {'200': 8536, '409': 146, '201': 178, '400': 622} |

CPU in the middle of the run (100 % = one core): api-1 129 %, api-2 106 %, api-3 119 %, nginx 11 %, postgres 64 %, redis 3 %

### 1 API replica (api-2 and api-3 stopped) (60 concurrent users, 21.0 s)

| Endpoint | Requests | RPS | p50 ms | p95 ms | p99 ms | 5xx % | Status codes |
|---|---|---|---|---|---|---|---|
| search | 2887 | 137.4 | 262.2 | 313.7 | 348.3 | 0.0 | {'200': 2887} |
| schedule | 853 | 40.6 | 312.5 | 368.6 | 398.0 | 0.0 | {'200': 853} |
| book | 425 | 20.2 | 388.4 | 473.8 | 537.8 | 0.0 | {'201': 149, '409': 183, '400': 93} |
| all | 4165 | 198.3 | 275.5 | 395.4 | 461.4 | 0.0 | {'200': 3740, '201': 149, '409': 183, '400': 93} |

CPU in the middle of the run (100 % = one core): api-1 128 %, nginx 4 %, postgres 48 %, redis 1 %

Throughput with 3 replicas is **2.28x** the throughput with 1 replica.
