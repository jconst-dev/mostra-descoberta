"""Reproducible load test against a running server, with synthetic data created through the public API.

For each concurrency level a fresh event is created (projects, delivered passports, open status),
then ``clients`` workers play visitors: activate the card, read progress, open a stand and
evaluate it, repeating until every visitor has evaluated ``evals_per_visitor`` distinct projects.
A share of submissions is re-sent to exercise the idempotent replay path.

Afterwards the server's own indicators are compared with the confirmed submissions:
any lost or duplicated evaluation fails the run.

Usage (see docs/development.md):
    MD_LOAD_ADMIN_PASSWORD=... python tools/loadtest.py --base http://127.0.0.1:8000 \\
        --admin-email admin@example.org --visitors 600 --projects 30 --evals-per-visitor 5 \\
        --levels 10,50,100,200 --sse 50 --server-pid <uvicorn pid>
Never point it at a production event: it creates events named "Carga ...".
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import httpx

API = "/api/v1"


@dataclass
class Stats:
    lat: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    status: dict[str, dict[int, int]] = field(default_factory=lambda: defaultdict(lambda: defaultdict(int)))
    unexpected: int = 0
    confirmed: int = 0
    replays: int = 0
    sse_events: int = 0
    sse_errors: int = 0

    def add(self, op: str, seconds: float, code: int, expected: tuple[int, ...]) -> None:
        self.lat[op].append(seconds * 1000)
        self.status[op][code] += 1
        if code not in expected:
            self.unexpected += 1


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, round(p / 100 * (len(s) - 1)))]


class ProcSampler:
    """CPU and RSS of the server process tree (Linux /proc), sampled every 0.5 s."""

    def __init__(self, pid: int | None) -> None:
        self.pid = pid
        self.rss_max = 0
        self.cpu_start = self.cpu_end = 0.0
        self._task: asyncio.Task | None = None

    def _pids(self) -> list[int]:
        """The uvicorn master and its direct children (workers)."""
        assert self.pid
        out = [self.pid]
        for d in Path("/proc").iterdir():
            if d.name.isdigit():
                try:
                    status = (d / "status").read_text()
                except OSError:
                    continue
                if f"\nPPid:\t{self.pid}\n" in status:
                    out.append(int(d.name))
        return out

    def _cpu(self) -> float:
        tick = os.sysconf("SC_CLK_TCK")
        total = 0.0
        for p in self._pids():
            try:
                fields = Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()
                total += (int(fields[11]) + int(fields[12])) / tick
            except OSError:
                pass
        return total

    def _rss(self) -> int:
        total = 0
        for p in self._pids():
            try:
                for line in Path(f"/proc/{p}/status").read_text().splitlines():
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1]) * 1024
            except OSError:
                pass
        return total

    async def _loop(self) -> None:
        while True:
            self.rss_max = max(self.rss_max, self._rss())
            await asyncio.sleep(0.5)

    def start(self) -> None:
        if self.pid:
            self.cpu_start = self._cpu()
            self._task = asyncio.create_task(self._loop())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self.cpu_end = self._cpu()


class PoolSampler:
    """Server-side connections (pg_stat_activity) by state, sampled every second."""

    def __init__(self, db_url: str | None) -> None:
        self.url = db_url.replace("postgresql+psycopg://", "postgresql://") if db_url else None
        self.max: dict[str, int] = defaultdict(int)
        self._task: asyncio.Task | None = None

    def _sample(self) -> dict[str, int]:
        import psycopg

        assert self.url
        with psycopg.connect(self.url) as con:
            rows = con.execute(
                "SELECT coalesce(state, 'other'), count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid() GROUP BY 1"
            ).fetchall()
        return {str(k): int(v) for k, v in rows}

    async def _loop(self) -> None:
        while True:
            snap = await asyncio.to_thread(self._sample)
            snap["total"] = sum(snap.values())
            for k, v in snap.items():
                self.max[k] = max(self.max[k], v)
            await asyncio.sleep(1)

    def start(self) -> None:
        if self.url:
            self._task = asyncio.create_task(self._loop())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()


async def staff_client(base: str, email: str, password: str) -> tuple[httpx.AsyncClient, dict[str, str]]:
    c = httpx.AsyncClient(base_url=base, timeout=60)
    r = await c.post(f"{API}/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    return c, {"X-CSRF-Token": c.cookies["md_csrf"]}


async def setup_event(admin: httpx.AsyncClient, h: dict[str, str], args: argparse.Namespace, level: int):
    async def call(method: str, path: str, body: object | None = None):
        r = await admin.request(method, f"{API}{path}", json=body if body is not None else {}, headers=h)
        if r.status_code >= 400:
            raise SystemExit(f"setup failed: {method} {path} -> {r.status_code} {r.text}")
        return r.json()

    slug = f"carga-{level}-{int(time.time())}"
    ev = await call("POST", "/events", {"slug": slug, "name": f"Carga {level} clientes", "challenge_goal": 3})
    base = f"/events/{ev['id']}"
    stands = []
    for i in range(args.projects):
        p = await call(
            "POST",
            f"{base}/projects",
            {
                "code": f"P{i + 1:03d}",
                "title": f"Projeto sintético {i + 1}",
                "criteria": [{"label": "A"}, {"label": "B"}, {"label": "C"}],
            },
        )
        stands.append(p["stand_token"])
    codes: list[str] = []
    remaining = args.visitors
    while remaining:
        n = min(remaining, 500)
        batch = await call("POST", f"{base}/passports", {"quantity": n})
        remaining -= n

        async def deliver(pp: dict, sem: asyncio.Semaphore) -> None:
            async with sem:
                await call("POST", f"{base}/passports/{pp['id']}/delivery", {"school_id": None, "class_id": None})

        sem = asyncio.Semaphore(20)
        await asyncio.gather(*(deliver(pp, sem) for pp in batch))
        codes.extend(pp["code"] for pp in batch)
    await call("POST", f"{base}/status", {"status": "open"})
    return ev["id"], stands, codes


async def visitor(
    base: str, code: str, stands: list[str], k: int, replay_rate: float, st: Stats, think: tuple[float, float]
) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=60) as c:

        async def timed(op: str, method: str, path: str, expected: tuple[int, ...], **kw) -> httpx.Response | None:
            t = time.perf_counter()
            try:
                r = await c.request(method, f"{API}{path}", **kw)
            except httpx.HTTPError:
                st.add(op, time.perf_counter() - t, 0, expected)
                return None
            st.add(op, time.perf_counter() - t, r.status_code, expected)
            return r

        r = await timed("activate", "POST", "/visitor/session", (200,), json={"code": code})
        if r is None or r.status_code != 200:
            return
        h = {"X-CSRF-Token": c.cookies["md_csrf"]}
        await timed("me", "GET", "/visitor/me", (200,))
        for token in random.sample(stands, k):
            if think[1] > 0:  # walking to the next stand and reading the poster
                await asyncio.sleep(random.uniform(*think))
            await timed("stand", "GET", f"/visitor/stands/{token}", (200,))
            body = {"stand_token": token, "scores": [random.randint(1, 5) for _ in range(3)]}
            r = await timed("evaluate", "POST", "/visitor/evaluations", (200, 201), json=body, headers=h)
            if r is not None and r.status_code == 201:
                st.confirmed += 1
                if random.random() < replay_rate:  # client retry after a lost response
                    rr = await timed("evaluate-replay", "POST", "/visitor/evaluations", (200,), json=body, headers=h)
                    if rr is not None and rr.status_code == 200:
                        st.replays += 1
            await timed("me", "GET", "/visitor/me", (200,))


async def sse_listener(base: str, cookies: httpx.Cookies, event_id: int, st: Stats, stop: asyncio.Event) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(10, read=None), cookies=cookies) as c:
        try:
            async with c.stream("GET", f"{API}/events/{event_id}/stream?max_seconds=3600") as r:
                if r.status_code != 200:
                    st.sse_errors += 1
                    return
                async for line in r.aiter_lines():
                    if line.startswith("event: evaluation.created"):
                        st.sse_events += 1
                    if stop.is_set():
                        return
        except httpx.HTTPError:
            st.sse_errors += 1


async def run_level(args: argparse.Namespace, level: int, password: str) -> dict:
    admin, h = await staff_client(args.base, args.admin_email, password)
    event_id, stands, codes = await setup_event(admin, h, args, level)
    st = Stats()
    stop = asyncio.Event()
    listeners = [
        asyncio.create_task(sse_listener(args.base, admin.cookies, event_id, st, stop)) for _ in range(args.sse)
    ]
    await asyncio.sleep(1)
    queue: asyncio.Queue[str] = asyncio.Queue()
    for c in codes:
        queue.put_nowait(c)

    async def worker(i: int) -> None:
        if args.ramp > 0:  # arrivals spread over the ramp instead of one instant
            await asyncio.sleep(args.ramp * i / level)
        while not queue.empty():
            code = queue.get_nowait()
            await visitor(
                args.base, code, stands, args.evals_per_visitor, args.replay_rate, st, (args.think_min, args.think_max)
            )

    sampler = ProcSampler(args.server_pid)
    sampler.start()
    pool = PoolSampler(args.db_url)
    pool.start()
    t0 = time.perf_counter()
    await asyncio.gather(*(worker(i) for i in range(level)))
    duration = time.perf_counter() - t0
    sampler.stop()
    pool.stop()
    await asyncio.sleep(2.5)  # let SSE pollers drain
    stop.set()
    for t in listeners:
        t.cancel()

    ind = (await admin.get(f"{API}/events/{event_id}/reports/indicators")).json()
    await admin.aclose()
    total_req = sum(len(v) for v in st.lat.values())
    reads = [x for op in ("me", "stand") for x in st.lat.get(op, [])]
    writes = [x for op in ("evaluate", "evaluate-replay", "activate") for x in st.lat.get(op, [])]
    return {
        "clients": level,
        "event_id": event_id,
        "duration_s": round(duration, 1),
        "requests": total_req,
        "throughput_rps": round(total_req / duration, 1),
        "unexpected_errors": st.unexpected,
        "error_pct": round(100 * st.unexpected / max(1, total_req), 3),
        "evaluations_confirmed": st.confirmed,
        "evaluations_server": ind["evaluations"],
        "replays_ok": st.replays,
        "integrity_ok": ind["evaluations"] == st.confirmed == args.visitors * args.evals_per_visitor,
        "reads_ms": {p: round(pct(reads, q), 1) for p, q in (("p50", 50), ("p95", 95), ("p99", 99))},
        "writes_ms": {p: round(pct(writes, q), 1) for p, q in (("p50", 50), ("p95", 95), ("p99", 99))},
        "by_op": {
            op: {
                "n": len(v),
                "p50": round(pct(v, 50), 1),
                "p95": round(pct(v, 95), 1),
                "p99": round(pct(v, 99), 1),
                "mean": round(statistics.fmean(v), 1),
                "status": dict(st.status[op]),
            }
            for op, v in sorted(st.lat.items())
            if v
        },
        "sse": {"streams": args.sse, "evaluation_events_received": st.sse_events, "errors": st.sse_errors},
        "db_connections_max": dict(pool.max) if args.db_url else None,
        "server_cpu_s": round(sampler.cpu_end - sampler.cpu_start, 1) if args.server_pid else None,
        "server_rss_max_mb": round(sampler.rss_max / 2**20, 1) if args.server_pid else None,
    }


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--admin-email", required=True)
    ap.add_argument("--visitors", type=int, default=600)
    ap.add_argument("--projects", type=int, default=30)
    ap.add_argument("--evals-per-visitor", type=int, default=5)
    ap.add_argument("--levels", default="10,50,100,200")
    ap.add_argument("--replay-rate", type=float, default=0.05)
    ap.add_argument("--sse", type=int, default=20, help="concurrent staff SSE streams during the run")
    ap.add_argument("--server-pid", type=int, help="uvicorn master pid (CPU/RSS of master + workers)")
    ap.add_argument("--db-url", help="sample pg_stat_activity of this database during the run")
    ap.add_argument("--think-min", type=float, default=0.0, help="seconds between stands (realistic mode)")
    ap.add_argument("--think-max", type=float, default=0.0)
    ap.add_argument("--ramp", type=float, default=0.0, help="seconds over which clients start (arrivals)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args()
    password = os.environ.get("MD_LOAD_ADMIN_PASSWORD")
    if not password:
        print("defina MD_LOAD_ADMIN_PASSWORD", file=sys.stderr)
        return 2
    if args.evals_per_visitor > args.projects:
        print("evals-per-visitor > projects", file=sys.stderr)
        return 2
    random.seed(1)
    report = {
        "machine": {"python": platform.python_version(), "system": platform.platform(), "cpus": os.cpu_count()},
        "workload": {k: v for k, v in vars(args).items() if k not in {"out"}},
        "levels": [],
    }
    for level in (int(x) for x in args.levels.split(",")):
        res = await run_level(args, level, password)
        report["levels"].append(res)
        print(
            json.dumps(
                {
                    k: res[k]
                    for k in (
                        "clients",
                        "duration_s",
                        "throughput_rps",
                        "error_pct",
                        "integrity_ok",
                        "reads_ms",
                        "writes_ms",
                    )
                }
            )
        )
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2))
    return 0 if all(r["integrity_ok"] and r["error_pct"] < 1 for r in report["levels"]) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
