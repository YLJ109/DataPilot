"""Local readiness load and isolated PostgreSQL index comparison. Run from backend."""

import asyncio
import json
from statistics import median
from time import perf_counter

import httpx
import psycopg


def connect():
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    url = make_url(dotenv_values(".env")["DATABASE_URL"])
    if url.host not in ("localhost", "127.0.0.1", "::1"):
        raise RuntimeError("Local PostgreSQL only")
    return psycopg.connect(
        **url.translate_connect_args(username="user", database="dbname")
    )


async def load():
    async with httpx.AsyncClient(trust_env=False, timeout=5) as client:

        async def request():
            start = perf_counter()
            r = await client.get("http://127.0.0.1:8001/ready", follow_redirects=False)
            r.raise_for_status()
            if r.json().get("status") != "ready":
                raise RuntimeError("Not ready")
            return 1000 * (perf_counter() - start)

        async def worker():
            return [await request() for _ in range(50)]

        await asyncio.gather(*(request() for _ in range(8)))
        start = perf_counter()
        samples = sorted(
            t
            for batch in await asyncio.gather(*(worker() for _ in range(8)))
            for t in batch
        )
        elapsed = perf_counter() - start
        return dict(
            requests=len(samples),
            concurrency=8,
            rps=round(len(samples) / elapsed, 2),
            p50_ms=round(median(samples), 2),
            p95_ms=round(samples[379], 2),
        )


def compare():
    with connect() as db:
        if db.info.host not in ("localhost", "127.0.0.1", "::1"):
            raise RuntimeError("Local PostgreSQL only")
        db.execute("SET LOCAL statement_timeout = '15s'")
        db.execute("""CREATE TEMP TABLE profile_rows ON COMMIT DROP AS
            SELECT md5(i::text)::uuid AS id, md5((i%20)::text)::uuid AS scope,
            timestamp '2026-01-01' + (i/100)*interval '1 second' AS created_at
            FROM generate_series(1,100000) AS i""")
        db.execute("CREATE INDEX profile_scope ON profile_rows(scope)")
        db.execute("ANALYZE profile_rows")
        sql = """SELECT id, created_at FROM pg_temp.profile_rows WHERE scope=md5('1')::uuid
                 ORDER BY created_at DESC, id ASC LIMIT 20"""

        def timing():
            rows = db.execute(sql).fetchall()
            plans = [
                db.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql).fetchone()[
                    0
                ][0]
                for _ in range(11)
            ]
            plan = plans[-1]["Plan"]
            return rows, dict(
                ms=median(p["Execution Time"] for p in plans),
                node=plan["Plans"][0]["Node Type"],
                hits=plan["Local Hit Blocks"],
            )

        before, first = timing()
        db.execute(
            "CREATE INDEX profile_order ON pg_temp.profile_rows(scope, created_at DESC, id ASC)"
        )
        after, second = timing()
        if before != after or len(before) != 20:
            raise RuntimeError("Unexpected page")
        return dict(postgres=db.info.server_version, baseline=first, composite=second)


def business():
    """Read-only local page query. Never include row contents or IDs in output."""
    with connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout = '3s'")
        key = db.execute(
            "SELECT owner_id FROM datasets GROUP BY owner_id ORDER BY count(*) DESC LIMIT 1"
        ).fetchone()
        if not key:
            return None
        sql = """SELECT d.id,d.name,d.created_at,
        (SELECT count(*) FROM dataset_versions v WHERE v.dataset_id=d.id),
        (SELECT status FROM dataset_versions v WHERE v.dataset_id=d.id ORDER BY version_no DESC LIMIT 1)
        FROM datasets d WHERE owner_id=%s ORDER BY created_at DESC,id LIMIT 20"""
        samples = []
        for _ in range(51):
            start = perf_counter()
            rows = db.execute(sql, key).fetchall()
            samples.append(1000 * (perf_counter() - start))
        return dict(
            rows=len(rows),
            p50_ms=round(median(samples[1:]), 3),
            p95_ms=round(sorted(samples[1:])[47], 3),
        )


if __name__ == "__main__":
    print(
        json.dumps(
            dict(readiness=asyncio.run(load()), sql=compare(), business=business())
        )
    )
