"""MongoDB repositories shared by HTTP handlers and the single worker."""

import json
import os
import secrets
import time
from contextlib import contextmanager
from threading import RLock

from fastapi import Request
from pymongo import MongoClient, ReturnDocument
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

# Public numeric IDs remain stable across imports and existing client URLs.
NUMBERED = (
    "users",
    "products",
    "listings",
    "observations",
    "search_targets",
    "notifications",
    "jobs",
    "audit",
)
UNIQUE = {
    "users": ["email"],
    "sessions": ["digest"],
    "tokens": ["digest", "user_id kind"],
    "providers": ["code"],
    "search_budget": ["id"],
    "search_targets": ["provider sku", "provider identity"],
    "products": ["identity"],
    "listings": ["provider sku", "product provider"],
    "observations": ["listing at"],
    "watches": ["user_id product"],
    "discovery_config": ["id"],
    "discovery_cache": ["query_hash provider"],
    "discovery_usage": [],
    "discovery_targets": ["target", "listing"],
    "notifications": ["user_id observed"],
    "jobs": ["key"],
    "imports": ["digest"],
    "audit": [],
    "followed_categories": ["user_id category"],
    "cache_identity": ["id"],
}
INDEXES = {
    "sessions": ["user_id", "expires"],
    "tokens": ["expires"],
    "products": ["category brand"],
    "observations": ["at id"],
    "watches": ["product tracking"],
    "notifications": ["user_id seen id"],
    "jobs": ["state due id", "user_id kind id"],
    "discovery_usage": ["at"],
    "search_targets": ["enabled due id"],
}
_clients = {}
_active_apps = {}
_guard = RLock()
_writes = RLock()


def now():
    return time.time_ns() // 1_000_000


def log(event, **fields):
    from .monitoring import record

    data = dict(at=now(), event=event, **fields)
    record(data)
    print(json.dumps(data), flush=True)


def get_pool(cfg):
    with _guard:
        key = (cfg.database_url, cfg.schema)
        if not cfg.database_url:
            raise RuntimeError("MongoDB connection missing.")
        if key not in _clients:
            _clients[key] = MongoClient(
                cfg.database_url,
                maxPoolSize=32,
                serverSelectionTimeoutMS=6000,
                tz_aware=True,
                appname="MarketHub",
            )
        return _clients[key]


@contextmanager
def application_pool(cfg):
    """Do not close shared clients until the last active lifespan exits."""
    key = (cfg.database_url, cfg.schema)
    with _guard:
        _active_apps[key] = _active_apps.get(key, 0) + 1
    try:
        yield
    finally:
        with _guard:
            _active_apps[key] -= 1
            if not _active_apps[key]:
                del _active_apps[key]
                close_pool(cfg)


def close_pool(cfg):
    with _guard:
        client = _clients.pop((cfg.database_url, cfg.schema), None)
    if client:
        client.close()


class Store:
    """One operation scope. MongoClient owns the pool, ClientSession belongs to one transaction."""

    def __init__(self, cfg):
        self.client = get_pool(cfg)
        self.database = self.client[cfg.schema if cfg.namespace else "market_tests"]
        self.prefix = "" if cfg.namespace else cfg.schema + "_"
        self.session = None

    def collection(self, name):
        return self.database[self.prefix + name]

    def one(self, name, query=None, **kwargs):
        return self.collection(name).find_one(
            query or {}, {"_id": 0}, session=self.session, **kwargs
        )

    def rows(self, name, query=None, **kwargs):
        return self.collection(name).find(query or {}, {"_id": 0}, session=self.session, **kwargs)

    def count(self, name, query=None):
        return self.collection(name).count_documents(query or {}, session=self.session)

    def add(self, name, /, **fields):
        if name in NUMBERED and "id" not in fields:
            counter = self.collection("counters").find_one_and_update(
                {"_id": name},
                {"$inc": {"value": 1}},
                upsert=True,
                return_document=ReturnDocument.AFTER,
                session=self.session,
            )
            fields["id"] = counter["value"]
        self.collection(name).insert_one(dict(fields), session=self.session)
        return fields

    def change(self, name, query, values, *, upsert=False):
        return (
            self.collection(name)
            .update_one(query, {"$set": values}, upsert=upsert, session=self.session)
            .matched_count
        )

    def remove(self, name, query):
        return self.collection(name).delete_many(query, session=self.session).deleted_count

    def aggregate(self, name, pipeline):
        return self.collection(name).aggregate(pipeline, session=self.session)


@contextmanager
def connect(cfg):
    yield Store(cfg)


@contextmanager
def atomic(db):
    # One writer at a time for short multi-document changes on this single-server app.
    # Remote requests and mail delivery stay outside this scope.
    with _writes, db.client.start_session() as session:
        with session.start_transaction(
            read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority")
        ):
            db.session = session
            try:
                yield
            finally:
                db.session = None


def database(request: Request):
    with connect(request.app.state.cfg) as db:
        yield db


def prepare(db):
    hello = db.client.admin.command("hello")
    if not hello.get("setName") and hello.get("msg") != "isdbgrid":
        raise RuntimeError("MarketHub needs MongoDB transactions. Use a replica set.")
    for name, fields in UNIQUE.items():
        col = db.collection(name)
        for key in fields + (["id"] if name in NUMBERED else []):
            col.create_index([(f, 1) for f in key.split()], unique=True)
        for key in INDEXES.get(name, []):
            col.create_index([(f, 1) for f in key.split()])
    for name in ("storage_version", "counters"):
        db.collection(name).create_index("value")


def initialize(cfg):
    for folder in (cfg.folder, cfg.folder / "inbox", cfg.folder / "outbox"):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with connect(cfg) as db:
        if db.one("storage_version", {"_id": "v1"}):
            return
        if cfg.namespace and (
            os.getenv("MARKET_DATABASE_URL")
            or (cfg.home / "postgres17" / "cluster").is_dir()
            or (cfg.folder / "market.sqlite").exists()
        ):
            raise RuntimeError(
                "Existing installation detected. Run the PostgreSQL import first. See docs/mongodb.md."
            )
        prepare(db)
        with atomic(db):
            if db.one("storage_version", {"_id": "v1"}):
                return
            if any(db.one(name) for name in UNIQUE):
                raise RuntimeError("Refusing to seed a nonempty database without a version marker.")
            db.add("cache_identity", id=1, namespace=secrets.token_hex(16))
            for code in ("amazon", "flipkart"):
                db.add("providers", code=code, enabled=1, last_sync=None, next_scan=0)
            db.add("search_budget", id=1, attempts=0, cooldown=0)
            db.add("discovery_config", id=1, enabled=0)
            if cfg.demo:
                from .demo import seed

                seed(db)
            db.add("storage_version", _id="v1", source="new", installed_at=now())


def queue(db, kind, key, user=None, notice=None, provider=None):
    if not db.one("jobs", {"key": key}):
        stamp = now()
        return db.add(
            "jobs",
            key=key,
            kind=kind,
            user_id=user,
            notice=notice,
            provider=provider,
            state="pending",
            attempts=0,
            due=stamp,
            error=None,
            updated=stamp,
        )


def audit(db, event, detail="", actor=None):
    db.add("audit", at=now(), actor=actor, event=event, detail=detail)


def target_status(db):
    """Map automatic target IDs to metadata and identify those still watched."""
    automatic = {r["target"]: r for r in db.rows("discovery_targets")}
    users = {r["id"] for r in db.rows("users", {"active": 1})}
    watched = {w["product"] for w in db.rows("watches", {"tracking": 1}) if w["user_id"] in users}
    active = [r["id"] for r in db.rows("products", {"active": 1, "id": {"$in": list(watched)}})]
    listings = {r["id"] for r in db.rows("listings", {"product": {"$in": active}})}
    return automatic, {tid for tid, r in automatic.items() if r["listing"] in listings}


def add_target(db, code, sku, url, meta, identity, received=None):
    return db.add(
        "search_targets",
        provider=code,
        sku=sku,
        link=url,
        metadata=json.dumps(meta),
        identity=identity,
        enabled=1,
        due=0,
        attempted=None,
        received=received,
        error=None,
    )["id"]
