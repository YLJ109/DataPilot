"""Run from backend with python -m scripts.profile_datasets in a local development DB."""

import asyncio
import json
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.parse import urlsplit


async def main():
    sys.path.insert(0, str(Path("tests").resolve()))
    from task_support import harness

    from app.core.config import Settings

    cfg = Settings()
    if urlsplit(cfg.database_url.get_secret_value()).hostname not in (
        "localhost",
        "127.0.0.1",
    ):
        raise RuntimeError("Local tests only")
    with TemporaryDirectory() as root:
        async with harness(Path(root)) as (owner, other, _, __, dataset, version):
            url = "/api/v1/datasets"

            async def read():
                start = perf_counter()
                r = await owner.get(url)
                assert r.status_code == 200, r.status_code
                assert [x["id"] for x in r.json()["items"]] == [str(dataset.id)]
                return 1000 * (perf_counter() - start)

            assert (await other.get(url)).json()["items"] == []
            await asyncio.gather(*(read() for _ in range(8)))

            async def worker():
                return [await read() for _ in range(50)]

            t = perf_counter()
            results = await asyncio.gather(*(worker() for _ in range(8)))
            elapsed = perf_counter() - t
            samples = sorted(t for batch in results for t in batch)
            print(
                json.dumps(
                    dict(
                        route=url,
                        transport="ASGI",
                        concurrency=8,
                        passed=len(samples),
                        rps=round(len(samples) / elapsed, 2),
                        p50=round(median(samples), 2),
                        p95=round(samples[379], 2),
                    )
                )
            )


if __name__ == "__main__":
    asyncio.run(main())
