"""Explicit, one-time PostgreSQL import. Never used by the web server or worker."""

import json
import os
from collections import Counter
from dataclasses import replace
from pathlib import Path

from dotenv import load_dotenv

from .config import ROOT, Settings
from .db import NUMBERED, UNIQUE, atomic, connect, now, prepare


def fingerprint(rows):
    # Include every field and duplicate count without logging names, hashes or tokens.
    return Counter(json.dumps(row, sort_keys=True, ensure_ascii=False) for row in rows)


def transfer(db, records):
    if set(records) != set(UNIQUE):
        raise RuntimeError("Source schema does not match the MarketHub release.")
    prepare(db)
    with atomic(db):
        if db.one("storage_version") or db.one("counters") or any(db.one(t) for t in UNIQUE):
            raise RuntimeError("Refusing to merge into an existing MongoDB destination.")
        for name, rows in records.items():
            if rows:
                db.collection(name).insert_many([dict(r) for r in rows], session=db.session)
            if name in NUMBERED:
                db.add("counters", _id=name, value=max((r["id"] for r in rows), default=0))
            if fingerprint(rows) != fingerprint(db.rows(name)):
                raise RuntimeError("Verification failed for " + name)
        db.add(
            "storage_version",
            _id="v1",
            source="postgresql",
            installed_at=now(),
            totals={name: len(rows) for name, rows in records.items()},
        )


def read_snapshot(dsn, schema):
    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row

    with psycopg.connect(dsn, row_factory=dict_row) as source:
        source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        names = {
            r["table_name"]
            for r in source.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema=%s AND table_type='BASE TABLE'",
                (schema,),
            )
        }
        if names - {"storage_version"} != set(UNIQUE):
            raise RuntimeError("Unexpected tables or missing source schema " + schema)
        return {
            name: list(
                source.execute(
                    sql.SQL("SELECT * FROM {}.{}").format(
                        sql.Identifier(schema), sql.Identifier(name)
                    )
                )
            )
            for name in UNIQUE
        }


def main():
    load_dotenv(ROOT / ".env")
    dsn = os.getenv("MARKET_DATABASE_URL")
    if not dsn:
        home = Path(os.getenv("MARKET_HOME", Path.home() / ".markethub")).resolve()
        if not (home / "postgres17" / "cluster" / "PG_VERSION").exists():
            raise RuntimeError("No original PostgreSQL cluster found. Set MARKET_DATABASE_URL.")
        from .pg_local import start

        dsn = start(home)
    cfg = Settings.load()
    for demo in (False, True):
        mode = replace(cfg, demo=demo, search_key="")
        with connect(mode) as db:
            version = db.one("storage_version", {"_id": "v1"})
            if version and version.get("source") == "postgresql":
                print(mode.schema, "previously imported, leaving unchanged")
                continue
            records = read_snapshot(dsn, mode.schema)
            transfer(db, records)
            print(
                mode.schema,
                len(records),
                "collections,",
                sum(map(len, records.values())),
                "records verified",
            )


if __name__ == "__main__":
    main()
