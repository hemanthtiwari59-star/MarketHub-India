import secrets
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field
from pymongo.errors import DuplicateKeyError

from .auth import DB, Admin, Input, Role, public
from .db import add_target, atomic, audit, now, queue, target_status
from .providers import ADAPTERS, Offer, Provider, ingest
from .search1api import listing

router = APIRouter(prefix="/admin")


class Account(Input):
    role: Role
    active: bool


class Switch(Input):
    enabled: bool


class EmailTest(Input):
    confirm: Literal[True]


def last_email_test(db, uid):
    row = db.one("jobs", {"user_id": uid, "kind": "test_email"}, sort=[("id", -1)])
    return pick(row, "id state attempts error updated") if row else None


def pick(row, fields):
    return {field: row[field] for field in fields.split()}


@router.post("/test-email", status_code=202)
def test_email(body: EmailTest, request: Request, db: DB, user: Admin):
    """Queue a fixed simulated price drop for the requesting administrator only."""
    if not user["verified"]:
        raise HTTPException(409, "Verify your email address in Settings first.")
    if not request.app.state.cfg.host:
        raise HTTPException(
            409, "Configure a sender with launcher option 3, then restart live mode."
        )
    with atomic(db):
        if not db.one("users", {"id": user["id"], "role": "admin", "verified": 1, "active": 1}):
            raise HTTPException(403, "Verified administrator required.")
        previous = last_email_test(db, user["id"])
        if previous and previous["state"] in ("pending", "running"):
            raise HTTPException(409, "A test email is already in progress.")
        if previous and now() - previous["updated"] < 60_000:
            raise HTTPException(429, "Wait one minute after the last test before sending another.")
        queue(db, "test_email", "test-email:" + secrets.token_hex(16), user["id"])
        job = last_email_test(db, user["id"])
        audit(db, "email.test", str(job["id"]), user["id"])
    return job


class Snapshot(Input):
    batch: str = Field(min_length=8, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    content: str = Field(min_length=1, max_length=500000)


class Sources(Input):
    amazon: str = Field(default="", max_length=2048)
    flipkart: str = Field(default="", max_length=2048)
    shared_id: str = ""
    brand: str = ""
    model: str = ""
    variant: str = ""
    category: str = ""
    region: str = ""
    authorized: Literal[True]


@router.put("/discovery")
def discovery(body: Switch, request: Request, db: DB, user: Admin):
    if body.enabled and not request.app.state.cfg.search_key:
        raise HTTPException(409, "Start with --search1api to enable buyer searches.")
    with atomic(db):
        db.change("discovery_config", {"id": 1}, {"enabled": int(body.enabled)})
        audit(db, "discovery.enabled", str(body.enabled), user["id"])
    return {"enabled": body.enabled}


@router.post("/search1api")
def add_sources(body: Sources, request: Request, db: DB, user: Admin):
    if not request.app.state.cfg.search_key:
        raise HTTPException(409, "Start MarketHub with --search1api first.")
    inputs = {code: getattr(body, code).strip() for code in ADAPTERS if getattr(body, code).strip()}
    meta = {
        k: v.strip()
        for k, v in body.model_dump(exclude={"amazon", "flipkart", "authorized"}).items()
        if v.strip()
    }
    if not inputs:
        raise HTTPException(422, "Enter at least one product link or ASIN.")
    if (len(inputs) == 2 or "shared_id" in meta) and not all(
        meta.get(k) for k in ("shared_id", "brand", "model", "variant")
    ):
        raise HTTPException(422, "Matching requires a shared ID, brand, model and exact variant.")
    try:
        with atomic(db):
            checked = []
            for code, raw in inputs.items():
                sku, url = listing(code, raw)
                offer = Offer(sku=sku, title=sku, url=url, **meta)
                identity = ADAPTERS[code].identity(offer)
                product = db.one("products", {"identity": identity})
                existing = db.one("listings", {"provider": code, "sku": sku})
                conflict = existing and (not product or existing["product"] != product["id"])
                if product:
                    conflict = conflict or db.one(
                        "listings",
                        {"provider": code, "product": product["id"], "sku": {"$ne": sku}},
                    )
                if conflict:
                    raise HTTPException(
                        409, "This listing conflicts with an existing product match."
                    )
                checked.append((code, sku, url, identity))
            for code, sku, url, identity in checked:
                add_target(db, code, sku, url, meta, identity)
                audit(db, "search1api.added", f"{code} {sku}", user["id"])
    except DuplicateKeyError:
        raise HTTPException(409, "This listing or variant is already scheduled.") from None
    except ValueError:
        raise HTTPException(
            422,
            "Check the Amazon.in ASIN or Flipkart product link with pid and the variant fields.",
        ) from None
    return {"added": len(inputs)}


@router.put("/search1api/{tid}")
def switch_source(tid: int, body: Switch, db: DB, user: Admin):
    with atomic(db):
        if not db.change("search_targets", {"id": tid}, {"enabled": int(body.enabled)}):
            raise HTTPException(404, "No such listing.")
        audit(db, "search1api.enabled", f"{tid} enabled={body.enabled}", user["id"])
    return {"ok": True}


@router.get("")
def console(request: Request, db: DB, user: Admin):
    cfg = request.app.state.cfg
    automatic, watched = target_status(db)
    targets = []
    for row in db.rows("search_targets", sort=[("id", -1)]):
        if row["id"] not in automatic or row["id"] in watched:
            item = pick(row, "id provider sku enabled attempted received error due")
            targets.append(dict(item, automatic=row["id"] in automatic))
    search = dict(
        pick(db.one("search_budget"), "attempts cooldown"),
        discovery=bool(db.one("discovery_config")["enabled"]),
        active=bool(cfg.search_key),
        limit=cfg.search_limit,
        seconds=cfg.search_seconds,
        blocked=request.app.state.worker.search_blocked,
        targets=targets,
    )
    tracked = {
        r["_id"]: r["n"]
        for r in db.aggregate(
            "watches",
            [{"$match": {"tracking": 1}}, {"$group": {"_id": "$product", "n": {"$sum": 1}}}],
        )
    }
    jobs = list(
        db.aggregate(
            "jobs",
            [
                {"$set": {"failed": {"$eq": ["$state", "failed"]}}},
                {"$sort": {"failed": -1, "updated": -1, "id": -1}},
                {"$limit": 100},
                {
                    "$project": {
                        "_id": 0,
                        "id": 1,
                        "kind": 1,
                        "provider": 1,
                        "state": 1,
                        "attempts": 1,
                        "error": 1,
                        "updated": 1,
                    }
                },
            ],
        )
    )
    return dict(
        search1api=search,
        last_test=last_email_test(db, user["id"]),
        users=[public(u) for u in db.rows("users", sort=[("id", -1)])],
        products=[
            dict(pick(p, "id title variant active"), tracked=tracked.get(p["id"], 0))
            for p in db.rows("products", sort=[("id", 1)])
        ],
        providers=[
            dict(r, capabilities=ADAPTERS[r["code"]].capabilities) for r in db.rows("providers")
        ],
        jobs=jobs,
        audit=list(db.rows("audit", sort=[("id", -1)], limit=50)),
        metrics=dict(request.app.state.metrics),
        heartbeat=request.app.state.worker.heartbeat,
        observations=db.count("observations"),
    )


@router.put("/users/{uid}")
def change_user(uid: int, body: Account, db: DB, user: Admin):
    if uid == user["id"]:
        raise HTTPException(409, "You cannot change your own role or status here.")
    with atomic(db):
        if not db.change("users", {"id": uid}, {"role": body.role, "active": int(body.active)}):
            raise HTTPException(404, "User not found.")
        db.remove("sessions", {"user_id": uid})
        db.remove("tokens", {"user_id": uid})
        audit(db, "user.changed", f"{uid} {body.role} enabled={body.active}", user["id"])
    return {"ok": True}


@router.put("/products/{pid}")
def change_product(pid: int, body: Switch, db: DB, user: Admin):
    with atomic(db):
        if not db.change("products", {"id": pid}, {"active": int(body.enabled)}):
            raise HTTPException(404, "No such product.")
        audit(db, "product.visibility", f"{pid} {body.enabled}", user["id"])
    return {"ok": True}


@router.put("/providers/{code}")
def change_provider(code: Provider, body: Switch, db: DB, user: Admin):
    with atomic(db):
        db.change("providers", {"code": code}, {"enabled": int(body.enabled)})
        audit(db, "provider.intake", f"{code} {body.enabled}", user["id"])
    return {"ok": True}


@router.post("/imports/{code}")
def upload(code: Provider, body: Snapshot, db: DB, user: Admin):
    try:
        return ingest(db, code, body.batch, body.content, user["id"])
    except ValueError as exc:
        audit(db, "snapshot.rejected", code, user["id"])
        raise HTTPException(422, str(exc)[:150]) from None


@router.post("/jobs/{jid}/retry")
def retry(jid: int, db: DB, user: Admin):
    with atomic(db):
        if db.one("jobs", {"id": jid, "kind": "test_email"}):
            raise HTTPException(409, "Use Test email notification to request a new sample.")
        if not db.change(
            "jobs",
            {"id": jid, "state": "failed"},
            dict(state="pending", attempts=0, due=now(), updated=now(), error=None),
        ):
            raise HTTPException(409, "Only failed jobs can be retried.")
        audit(db, "job.retry", str(jid), user["id"])
    return {"ok": True}
