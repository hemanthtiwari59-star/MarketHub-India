"""MongoDB-specific guarantees using a private test collection prefix."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import BulkWriteError

from backend.app import create_app
from backend.config import Settings
from backend.db import UNIQUE, connect, initialize, queue
from backend.migration import transfer
from backend.worker import process


def source():
    rows = {name: [] for name in UNIQUE}
    rows["users"] = [
        dict(
            id=73,
            name="Asha",
            email="legacy@example.test",
            password="fixture",
            role="buyer",
            active=1,
            verified=0,
            mail=0,
            created=100,
        )
    ]
    rows["sessions"] = [dict(digest="legacy", user_id=73, expires=200)]
    rows["cache_identity"] = [dict(id=1, namespace="fixture")]
    rows["discovery_config"] = [dict(id=1, enabled=0)]
    rows["search_budget"] = [dict(id=1, attempts=4, cooldown=0)]
    return rows


def test_copy_restart_and_id_continuity(tmp_path):
    cfg = Settings(tmp_path, demo=False)
    with connect(cfg) as db:
        transfer(db, source())
        assert db.one("sessions", {"digest": "legacy"})["user_id"] == 73
        assert db.add("users", name="B", email="b@example.test")["id"] == 74
        db.change("users", {"id": 73}, {"name": "Updated"})
        with pytest.raises(RuntimeError, match="merge"):
            transfer(db, source())
        initialize(cfg)
        assert db.one("users", {"id": 73})["name"] == "Updated"
        assert db.one("search_budget")["attempts"] == 4


def test_failed_copy_is_atomic(tmp_path):
    cfg = Settings(tmp_path, demo=False)
    rows = source()
    rows["audit"] = [{"id": 1}, {"id": 1}]
    with connect(cfg) as db:
        with pytest.raises(BulkWriteError) as error:
            transfer(db, rows)
        assert error.value.details["writeErrors"][0]["code"] == 11000
        assert not db.one("users") and not db.one("storage_version") and not db.one("counters")
        transfer(db, source())
        assert db.count("users") == 1


def test_job_is_claimed_once(tmp_path):
    cfg = Settings(tmp_path, demo=False)
    initialize(cfg)
    with connect(cfg) as db:
        queue(db, "verify", "only-once")

    def run(_):
        with connect(cfg) as db:
            return process(db, cfg)

    with ThreadPoolExecutor(4) as executor:
        assert sum(executor.map(run, range(4))) == 1


def test_isolated_modes_and_filters(tmp_path):
    demo = Settings(tmp_path)
    live = Settings(tmp_path, demo=False)
    with TestClient(create_app(demo, False)) as c, TestClient(create_app(live, False)) as other:
        assert other.get("/api/v1/products").json()["total"] == 0
        for sort in ("balanced", "recent", "asc", "desc", "rating", "discount", "gap"):
            reply = c.get(
                "/api/v1/products", params={"sort": sort, "q": "Auralis", "provider": "amazon"}
            )
            assert reply.status_code == 200 and reply.json()["total"] > 0
        assert c.get("/api/v1/products?q=noresultfixture").json()["total"] == 0
