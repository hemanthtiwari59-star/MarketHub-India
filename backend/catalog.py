"""Product projections and filtering. Prices exposed to clients are INR."""

from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from .auth import DB, optional_user
from .matching import matches
from .providers import Provider

router = APIRouter()


def rupees(amount):
    return amount / 100 if amount is not None else None


def current_offers(db, listing_filter=None):
    """Read the newest observation per matching store listing using the listing/time index."""
    lookup = {
        "from": db.collection("observations").name,
        "localField": "id",
        "foreignField": "listing",
        "pipeline": [{"$sort": {"at": -1}}, {"$limit": 1}],
        "as": "latest",
    }
    for listing in db.aggregate(
        "listings",
        [
            {"$match": listing_filter or {}},
            {"$lookup": lookup},
            {"$unwind": "$latest"},
            {"$sort": {"provider": 1}},
        ],
    ):
        obs = listing.pop("latest")
        listing.pop("_id")
        listing["listing"] = listing.pop("id")
        price, mrp = obs["price"], obs["mrp"]
        discount = None
        if price and mrp:
            discount = float(
                (Decimal(100) * max(0, mrp - price) / mrp).quantize(
                    Decimal(".1"), rounding=ROUND_HALF_UP
                )
            )
        yield dict(
            listing,
            observed=obs["id"],
            at=obs["at"],
            price=rupees(price),
            mrp=rupees(mrp),
            stock=obs["stock"],
            discount=discount,
        )


def project(db, row, offers, watch):
    product = dict(row)
    product.pop("identity", None)
    product.update(offers=offers, watch=None)
    if watch:
        product["watch"] = {k: v for k, v in watch.items() if k not in ("product", "user_id")}
        product["watch"]["target"] = rupees(watch["target"])
    prices = [o["price"] for o in offers if o["price"] and o["stock"] != "out"]
    product["best"] = min(prices, default=None)
    product["gap"] = max(prices) - min(prices) if len(prices) > 1 else None
    lows = []
    for offer in offers:
        valid = {"listing": offer["listing"], "price": {"$gt": 0}, "stock": {"$ne": "out"}}
        last = db.one("observations", dict(valid, at={"$lt": offer["at"]}), sort=[("at", -1)])
        offer["previous"] = rupees(last["price"]) if last else None
        low = db.one("observations", valid, sort=[("price", 1)])
        if low:
            lows.append(low["price"])
    product["floor"] = rupees(min(lows)) if lows else None
    return product


@router.get("/facets")
def facets(db: DB):
    return {
        key: sorted(
            v for v in db.collection("products").distinct(key, {"active": 1}) if v is not None
        )
        for key in ("category", "brand")
    }


def in_collection(watch, collection, label):
    if not watch or (label and watch["label"] != label):
        return False
    if collection == "alerts":
        return watch["tracking"] and any(watch[k] for k in ("target", "drop_pct", "low", "restock"))
    return not collection or watch[collection]


def rank(rows, sort):
    # Balanced order groups pairs first and alternates the remaining stores by recency.
    rows.sort(key=lambda r: (-r["at"], r["id"]))
    if sort == "balanced":
        positions = Counter()
        for row in rows:
            key = (row["stores"], row["first"])
            positions[key] += 1
            row["position"] = positions[key]
        rows.sort(key=lambda r: (-r["stores"], r["position"]))
    elif sort != "recent":
        field = "price" if sort in ("asc", "desc") else sort
        sign = 1 if sort == "asc" else -1
        rows.sort(key=lambda r: (r[field] is None, sign * (r[field] or 0), r["id"]))


@router.get("/products")
def products(
    db: DB,
    user=Depends(optional_user),
    q: str = Query("", max_length=100),
    category: str = Query("", max_length=180),
    brand: str = Query("", max_length=180),
    minimum: float | None = Query(None, ge=0, le=1e8),
    maximum: float | None = Query(None, ge=0, le=1e8),
    rating: float | None = Query(None, ge=0, le=5),
    stock: Literal["in", "out", "unknown"] | None = None,
    provider: Provider | None = None,
    collection: Literal["saved", "tracking", "alerts"] | None = None,
    label: str = Query("", max_length=40),
    sort: Literal["balanced", "recent", "asc", "desc", "rating", "discount", "gap"] = "balanced",
    page: int = Query(1, ge=1, le=100000),
    size: int = Query(12, ge=1, le=50),
):
    if minimum is not None and maximum is not None and minimum > maximum:
        raise HTTPException(422, "Minimum exceeds maximum.")
    if (collection or label) and not user:
        raise HTTPException(401, "Sign in to view your collection.")
    watches = {w["product"]: w for w in db.rows("watches", {"user_id": user["id"]})} if user else {}
    query = {"active": 1}
    if category:
        query["category"] = category
    if brand:
        query["brand"] = brand
    candidates = {p["id"]: p for p in db.rows("products", query)}
    offers = defaultdict(list)
    for offer in current_offers(db, {"product": {"$in": list(candidates)}}):
        offers[offer["product"]].append(offer)
    term = q.strip()
    rows = []
    for pid, p in candidates.items():
        if (collection or label) and not in_collection(watches.get(pid), collection, label):
            continue
        if term and not matches(
            " ".join(p[k] or "" for k in ("title", "brand", "model", "variant", "category")), term
        ):
            if not any(
                o["sku"] == term.upper() or o["url"] == term or matches(o["title"], term)
                for o in offers[pid]
            ):
                continue
        filtered = [
            o
            for o in offers[pid]
            if (not provider or o["provider"] == provider)
            and (not stock or o["stock"] == stock)
            and (rating is None or (o["rating"] is not None and o["rating"] >= rating))
            and (minimum is None or (o["price"] is not None and o["price"] >= minimum))
            and (maximum is None or (o["price"] is not None and o["price"] <= maximum))
        ]
        if not filtered:
            continue
        prices = [o["price"] for o in filtered if o["price"] and o["stock"] != "out"]

        def highest(key):
            return max((o[key] for o in filtered if o[key] is not None), default=None)

        rows.append(
            dict(
                id=pid,
                stores=len(filtered),
                first=filtered[0]["provider"],
                at=highest("at"),
                price=min(prices, default=None),
                rating=highest("rating"),
                discount=highest("discount"),
                gap=max(prices) - min(prices) if len(prices) == 2 else None,
            )
        )
    rank(rows, sort)
    ids = [r["id"] for r in rows[(page - 1) * size : page * size]]
    return dict(
        total=len(rows),
        page=page,
        items=[project(db, candidates[i], offers[i], watches.get(i)) for i in ids],
    )


@router.get("/products/{pid}")
def product(pid: int, db: DB, user=Depends(optional_user)):
    row = db.one("products", {"id": pid, "active": 1})
    if not row:
        raise HTTPException(404, "Product unavailable.")
    watch = db.one("watches", {"user_id": user["id"], "product": pid}) if user else None
    return project(db, row, list(current_offers(db, {"product": pid})), watch)
