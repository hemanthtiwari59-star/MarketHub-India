from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from .auth import DB, Input, User
from .db import now, queue
from .providers import paise

router = APIRouter()


def format_inr(value):
    whole, fraction = divmod(value, 100)
    digits = str(whole)
    parts = [digits[-3:]]
    digits = digits[:-3]
    while digits:
        parts.insert(0, digits[-2:])
        digits = digits[:-2]
    return "₹" + ",".join(parts) + (f".{fraction:02}" if fraction else "")


def evaluate(db, provider, item, pid, oid, prev):
    if item.stock == "out":
        return
    new = paise(item.price)
    old = prev["price"] if prev and prev["stock"] != "out" else None
    if not db.one("products", {"id": pid, "active": 1}):
        return
    audience = list(db.rows("watches", {"product": pid, "tracking": 1}))
    if not audience:
        return
    ids = [r["id"] for r in db.rows("listings", {"product": pid})]
    earlier = db.one(
        "observations",
        {"listing": {"$in": ids}, "stock": {"$ne": "out"}, "price": {"$gt": 0}, "id": {"$ne": oid}},
        sort=[("price", 1)],
    )
    floor = earlier["price"] if earlier else None
    for w in audience:
        account = db.one("users", {"id": w["user_id"], "active": 1})
        if not account:
            continue
        reasons = []
        if w["restock"] and prev and prev["stock"] == "out" and item.stock == "in":
            reasons.append("Back in stock")
        if new and w["target"] and new <= w["target"] and (old is None or old > w["target"]):
            reasons.append("Target reached")
        if new and old and w["drop_pct"] and 100 * (old - new) >= w["drop_pct"] * old:
            reasons.append(f"Down {100*(old-new)/old:.1f}%")
        if w["low"] and new and floor and new < floor:
            reasons.append("New recorded low")
        if not reasons:
            continue
        price = " · " + format_inr(new) if new else ""
        message = " · ".join(reasons) + " — " + item.title + " · " + provider.title() + price
        if db.one("notifications", {"user_id": w["user_id"], "observed": oid}):
            continue
        note = db.add(
            "notifications",
            user_id=w["user_id"],
            product=pid,
            observed=oid,
            message=message,
            created=now(),
            seen=0,
        )
        if account["verified"] and account["mail"]:
            queue(db, "alert", "alert:" + str(note["id"]), w["user_id"], note["id"])


class Watch(Input):
    saved: bool = False
    tracking: bool = False
    label: str = Field("", max_length=40)
    target: Decimal | None = Field(None, gt=0, le=100_000_000, decimal_places=2)
    drop_pct: float | None = Field(None, gt=0, le=100)
    low: bool = False
    restock: bool = False


@router.put("/watches/{pid}")
def update(pid: int, body: Watch, db: DB, user: User):
    if not db.one("products", {"id": pid, "active": 1}):
        raise HTTPException(404, "Product unavailable.")
    key = {"user_id": user["id"], "product": pid}
    if not body.saved and not body.tracking:
        db.remove("watches", key)
    else:
        db.change(
            "watches",
            key,
            dict(
                saved=int(body.saved),
                tracking=int(body.tracking),
                label=body.label.strip(),
                target=paise(body.target),
                drop_pct=body.drop_pct,
                low=int(body.low),
                restock=int(body.restock),
            ),
            upsert=True,
        )
    return {"ok": True}


@router.get("/notifications")
def inbox(db: DB, user: User, page: Annotated[int, Query(ge=1, le=100000)] = 1):
    notes = list(
        db.rows(
            "notifications",
            {"user_id": user["id"]},
            sort=[("id", -1)],
            skip=(page - 1) * 30,
            limit=30,
        )
    )
    delivery = {
        j["notice"]: j["state"]
        for j in db.rows("jobs", {"notice": {"$in": [n["id"] for n in notes]}})
    }
    for note in notes:
        note["user"] = note.pop("user_id")
        note["delivery"] = delivery.get(note["id"], "in-app")
    return notes


@router.post("/notifications/{nid}/read")
def mark_read(nid: int, db: DB, user: User):
    query = {"user_id": user["id"]}
    if nid:
        query["id"] = nid
    result = db.collection("notifications").update_many(query, {"$set": {"seen": 1}})
    if nid and not result.matched_count:
        raise HTTPException(404, "No such notification.")
    return {"ok": True}
