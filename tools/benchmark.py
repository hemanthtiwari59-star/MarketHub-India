import os
from contextlib import redirect_stdout
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.db import close_pool, connect


def run():
    with TemporaryDirectory() as folder, open(os.devnull, "w") as sink:
        cfg = Settings(Path(folder), database_url=Settings.load().database_url)
        with TestClient(create_app(cfg, False)) as c:
            for endpoint in ("products?q=auralis", "products/1/history", "overview"):
                times = []
                with redirect_stdout(sink):
                    for _ in range(31):
                        start = perf_counter()
                        c.get("/api/v1/" + endpoint).raise_for_status()
                        times.append((perf_counter() - start) * 1000)
                times = sorted(times[1:])
                print(
                    endpoint,
                    "30 warm TestClient requests, ms, median",
                    round(median(times), 2),
                    "p95",
                    round(times[28], 2),
                )

        with connect(cfg) as store:
            assert store.database.name == "market_tests" and store.prefix.startswith("sandbox_")
            for name in store.database.list_collection_names():
                if name.startswith(store.prefix):
                    store.database.drop_collection(name)
        close_pool(cfg)


if __name__ == "__main__":
    run()
