"""Test collections have a unique prefix in the dedicated market_tests database."""

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

from backend.config import ROOT, Settings
from backend.db import close_pool, connect
from backend.mongo_local import resolve


@pytest.fixture(scope="session")
def mongo_url():
    load_dotenv(ROOT / ".env")
    home = Path(os.getenv("MARKET_HOME", Path.home() / ".markethub")).resolve()
    return os.getenv("MARKET_TEST_MONGO_URI") or resolve(home)


@pytest.fixture(autouse=True)
def isolated_mongo(tmp_path, monkeypatch, mongo_url):
    monkeypatch.setenv("MARKET_TEST_MONGO_URI", mongo_url)
    yield
    for demo in (False, True):
        cfg = Settings(tmp_path, demo=demo)
        with connect(cfg) as db:
            assert db.prefix.startswith("sandbox_") and db.database.name == "market_tests"
            for name in db.database.list_collection_names():
                if name.startswith(db.prefix):
                    db.database.drop_collection(name)
        close_pool(cfg)
