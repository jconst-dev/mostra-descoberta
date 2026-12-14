# Performance and load testing

Measured results only. Capacity that was not measured is not claimed.

## How to reproduce

```bash
# 1. A dedicated database (never a production one)
createdb mostra_load
MD_DATABASE_URL=postgresql+psycopg://USER:PASS@HOST/mostra_load alembic -c backend/alembic.ini upgrade head
echo 'a-long-load-password' | MD_DATABASE_URL=... python -m app.cli create-admin --email load@example.org --name Load --password-stdin

# 2. The server, as it would run in production (4 workers)
MD_DATABASE_URL=... MD_DB_POOL_SIZE=10 MD_DB_MAX_OVERFLOW=5 \
  uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001 --workers 4 --no-access-log

# 3. The workload (from backend/)
MD_LOAD_ADMIN_PASSWORD='a-long-load-password' python -u tools/loadtest.py \
  --base http://127.0.0.1:8001 --admin-email load@example.org \
  --visitors 600 --projects 30 --evals-per-visitor 5 --levels 10,50,100,200 --sse 20 \
  --server-pid <uvicorn master pid> --out load-medium.json
```

`tools/loadtest.py` creates a fresh event per concurrency level through the public API: projects with three
criteria, delivered passports, then opens it. Then `N` **closed-loop clients**, which send the next request
as soon as the previous one answers (no think time), play visitors. Each visitor:

1. activates the card;
2. reads its progress;
3. for each of k random distinct projects: opens the stand, submits the evaluation, and reads progress again.

5% of confirmed submissions are re-sent to exercise idempotent replay. At the same time, `--sse` staff
streams listen to the event feed.

After each level, the server's own indicators are compared with the confirmed submissions. A lost or
duplicated evaluation fails the run (`integrity_ok`).

## Environment of the recorded run (2026-12-14)

| Item | Value |
|---|---|
| CPU | AMD Ryzen 7 5700G, 16 logical CPUs, WSL2 (Linux 6.6) |
| Memory | 31 GiB |
| Database | PostgreSQL 16.16 in Docker on the same host, `max_connections=100`, default settings |
| Server | uvicorn 0.57, 4 workers, `MD_DB_POOL_SIZE=10`, `MD_DB_MAX_OVERFLOW=5`, access log off |
| Load generator | same host, one Python 3.12 asyncio process (httpx) |

The generator, the server and the database share one machine. The numbers are therefore a lower bound
for a dedicated server, and they say nothing about network latency to phones.

## Results

Latencies are in milliseconds, given as p50 / p95 / p99. Reads are progress and stand lookups. Writes are
activation, evaluation and replay.

**Small scenario:** 100 visitors, 15 projects, 500 evaluations per level, 10 SSE streams.

| Clients | Duration (s) | Requests | Req/s | Reads | Writes | Unexpected errors | Evaluations (server / confirmed) |
|---|---|---|---|---|---|---|---|
| 10 | 10.5 | 1,724 | 164 | 37 / 75 / 94 | 85 / 183 / 253 | 0% | 500 / 500 |
| 50 | 13.0 | 1,733 | 133 | 241 / 716 / 826 | 445 / 900 / 1,016 | 0% | 500 / 500 |

**Medium scenario:** 600 visitors, 30 projects, 3,000 evaluations per level, 20 SSE streams.

| Clients | Duration (s) | Requests | Req/s | Reads | Writes | Unexpected errors | Evaluations (server / confirmed) | Server CPU (s) | Peak RSS, 4 workers (MB) |
|---|---|---|---|---|---|---|---|---|---|
| 10 | 71.0 | 10,347 | 146 | 39 / 97 / 143 | 91 / 231 / 287 | 0% | 3,000 / 3,000 | 155 | 424 |
| 50 | 55.9 | 10,352 | 185 | 159 / 482 / 825 | 325 / 786 / 1,034 | 0% | 3,000 / 3,000 | 219 | 429 |
| 100 | 60.7 | 10,337 | 170 | 270 / 1,434 / 1,828 | 463 / 1,674 / 2,056 | 0% | 3,000 / 3,000 | 217 | 433 |
| 200 | 53.8 | 10,342 | 192 | 748 / 1,880 / 2,664 | 965 / 2,404 / 3,004 | 0% | 3,000 / 3,000 | 214 | 436 |

**Large scenario** (one level): 2,000 visitors, 100 projects, 20,000 evaluations, 20 SSE streams.

| Clients | Duration (s) | Requests | Req/s | Reads | Writes | Unexpected errors | Evaluations (server / confirmed) |
|---|---|---|---|---|---|---|---|
| 50 | 377.5 | 64,981 | 172 | 141 / 722 / 953 | 325 / 944 / 1,204 | 0% | 20,000 / 20,000 |

Data volume barely moved latency: the 2,000-visitor event behaved like the 600-visitor one at the same
concurrency. This run used the final code, with `populate_existing` on locks. Its server CPU sampling
picked a single process, so CPU and RSS are not reported.

**Stress scenario:** 10,000 visitors, 300 projects, 100,000 evaluations per level (10 per visitor),
20 SSE streams. Each level uses a fresh event, so the database ends with 20,000 visitors and 200,000
evaluations.

| Clients | Duration (s) | Requests | Req/s | Reads | Writes | Unexpected errors | Evaluations (server / confirmed) | Server CPU (s) | Peak RSS, 4 workers (MB) | DB connections (max total / active / idle in tx) |
|---|---|---|---|---|---|---|---|---|---|---|
| 50 | 1,504.0 | 325,035 | 216 | 122 / 528 / 674 | 275 / 710 / 865 | 0% | 100,000 / 100,000 | 6,949 | 450 | 56 / 7 / 39 |
| 200 | 1,649.7 | 324,951 | 197 | 180 / 3,750 / 4,225 | 354 / 3,953 / 4,454 | 0% | 100,000 / 100,000 | 7,448 | 467 | 55 / 18 / 38 |

- Every request succeeded. Integrity held: no lost or duplicated evaluations, and about 5,000 idempotent
  replays per level returned 200.
- Each SSE stream received about 100,000 events per level (2 million deliveries in all), with 0 errors.
- Server CPU averaged about 4.6 cores. The four workers were saturated for the whole run, so throughput
  is capped at about 200 req/s whatever the client count. At 200 clients the extra demand only waits in the
  admission queue. The p95 grows to about 4 s, but nothing fails.
- The connection pool never exceeded 56 connections (limit 4 × (10 + 5 + 6) = 84, PostgreSQL 100).
  "Idle in transaction" means a worker holding its connection while Python runs between two statements.
  It is not a leak: the count stays bounded and drops to zero after the run.
- Memory stayed flat at about 115 MB per worker. The 10× data volume did not change it.

**Realistic scenario:** 1,000 visitors on 300 projects, each making 10 evaluations, with 20–60 s of think
time before every stand (scan, read, evaluate). 20 SSE streams.

| Arrivals | Duration (s) | Requests | Req/s | Reads | Writes | Activation | Unexpected errors | Evaluations | Server CPU (s) | DB connections (max total / active) |
|---|---|---|---|---|---|---|---|---|---|---|
| All at once (t = 0) | 555.5 | 32,535 | 58.6 | 15 / 141 / 4,413 | 38 / 10,110 / 14,092 | 11,758 / 14,429 / 15,184 | 0% | 10,000 / 10,000 | 447 | 65 / 4 |
| Spread over 120 s | 604.0 | 32,494 | 53.8 | 15 / 51 / 93 | 38 / 120 / 196 | 22 / 51 / 98 | 0% | 10,000 / 10,000 | 459 | 38 / 3 |

- Spread arrivals meet every target by a wide margin: reads p95 51 ms, writes p95 120 ms.
- With all 1,000 visitors activating in the same second, activations queue behind the admission limit
  (40 concurrent requests across 4 workers). Activation p95 reached about 14 s, and requests made during
  the burst also waited. Once the burst cleared, latency returned to normal.
- Activation itself is cheap (one locked lookup, one session insert). The tail is queueing, not slow code.
  An opening rush where hundreds of visitors scan in the same second can therefore expect a wait of
  several seconds. Staggered entry, as happens naturally at a door, removes it.

### Data volume, registered users and concurrent clients

These are three different quantities, and the tables measure them separately:
- **Data volume** (visitors, projects and evaluations stored) had no measurable effect on latency, from 600
  to 20,000 visitors and up to 200,000 evaluations in one database.
- **Registered users** are visitors with a passport. They cost nothing while idle.
- **Concurrent clients** are requests in flight at the same instant. This is what limits throughput: about
  200 req/s with 4 workers on this machine.

In the small, medium and large scenarios:
- Idempotent replays answered 200 and never created a second evaluation.
- Each SSE stream received `evaluation.created` for every evaluation (about 60,000 deliveries per level).
- A few dozen deliveries were not counted at the very end. Those events were published after the
  listeners were stopped (2.5 s after the run). They remain in the feed and are delivered on resume
  (`Last-Event-ID`).

## Reading the numbers

- **Target** (plan, medium scenario): p95 reads < 300 ms, p95 writes < 500 ms, unexpected errors < 1%, zero
  lost or duplicated evaluations.
  - Met at 10 closed-loop clients (about 146 req/s).
  - Integrity and error targets met at every level.
  - Latency targets not met from 50 closed-loop clients up. There the four workers are CPU-saturated (about
    185 req/s; server CPU close to 4 cores for the whole run), and extra requests queue.
- **Closed-loop clients are not people.** A visitor spends minutes at each stand. 600 visitors producing
  the medium workload over a 4-hour event average under 1 req/s. Even a 20× peak (about 15 req/s) is a
  tenth of the throughput at which the targets were met.
- **Scaling.** Throughput is bounded by Python CPU per request (ORM and routing, about 20 ms of CPU per
  request across the mix).
  - More workers on more cores increase it.
  - Keep `workers * (MD_DB_POOL_SIZE + MD_DB_MAX_OVERFLOW + 6)` below PostgreSQL `max_connections`. The
    6 is the small auxiliary pool used for rate-limit counters.
- **Realistic load.** 1,000 visitors with think time produce about 55 req/s, a quarter of the measured
  capacity, and meet the targets as long as arrivals are not perfectly simultaneous.

## Problems found by load testing and fixed

1. **Pool and threadpool circular wait.** At 200 clients, one worker hung with dozens of connections idle in
   transaction. In-flight requests held a pooled connection between threadpool hops, while the threads were
   waiting for a connection.
   - Fix: `AdmissionMiddleware` caps in-flight API requests per process at the pool size. Extra requests
     wait in the event loop. SSE is exempt, because streams hold no connection.
   - Fix: rate-limit counters use a separate small pool (`get_aux_engine`).
   - Tests: `test_admission_caps_inflight_api_requests`.
2. **Activation lockout behind a shared IP.** Every activation counted against a per-IP limit of 30 per
   5 minutes, so a school's Wi-Fi, or every visitor behind the reverse proxy, would be blocked.
   - Fix: only wrong codes count now.
   - Tests: `test_valid_activations_from_one_network_are_not_limited`; team codes
     (`test_team_code_guessing_is_rate_limited`).
3. **N+1 on visitor progress.** Each evaluation's scores were lazily loaded. Now they are loaded with
   `selectinload`.

## Concurrency rehearsals (automated, PostgreSQL)

| Race | Test |
|---|---|
| Two attendants asking for the next card | `test_passports.py` (SKIP LOCKED, single winner) |
| One passport submitting the same stand from 8 sessions | `test_concurrent_submissions_single_evaluation` |
| 12 visitors competing for 10 pioneer badges | `test_concurrent_pioneers_exactly_ten` |
| Closing the event during submissions | `test_closing_during_submissions_is_consistent` |
| Concurrent raffle draws / prize claims | `test_operations.py` |

The close race also exposed a latent hazard. Rows locked with `FOR UPDATE` or `FOR SHARE` were returned
from SQLAlchemy's identity map, which could hold values read before the lock. Every locking query now uses
`populate_existing`, so the rules are checked on the locked row's current values.
