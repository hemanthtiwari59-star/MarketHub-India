import csv
import io
import statistics as stats
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import Field

from .auth import DB, Input, User, optional_user
from .catalog import rupees
from .providers import Provider

router = APIRouter()
IST = timezone(timedelta(hours=5, minutes=30))
DAY = 86_400_000


def window(start: date | None = None, end: date | None = None):
    today = datetime.now(IST).date()
    end = end or today
    if end.year < 2000 or end > today:
        raise HTTPException(422, "Choose an end date from 2000 through today.")
    start = start or end - timedelta(days=29)
    if start > end or (end - start).days > 365:
        raise HTTPException(422, "Choose an ordered range up to 366 days.")
    first = int(datetime(start.year, start.month, start.day, tzinfo=IST).timestamp() * 1000)
    return first, first + ((end - start).days + 1) * DAY


def summary(prices):
    if not prices:
        return dict(
            low=None, high=None, mean=None, change=None, pct=None, volatility=None, samples=0
        )
    change = prices[-1] - prices[0] if len(prices) > 1 else None
    return dict(
        low=min(prices),
        high=max(prices),
        mean=round(stats.fmean(prices), 2),
        change=change,
        pct=round(100 * change / prices[0], 2) if change is not None else None,
        volatility=round(stats.pstdev(prices), 2) if len(prices) > 1 else None,
        samples=len(prices),
    )


def usable(series):
    return [v["price"] for v in series if v["stock"] != "out" and v["price"] is not None]


def bucket(at, group):
    day = datetime.fromtimestamp(at / 1000, IST).date()
    if group == "week":
        day -= timedelta(days=day.weekday())
    elif group == "month":
        day = day.replace(day=1)
    return day.isoformat()


@router.get("/products/{pid}/history")
def history(
    pid: int, db: DB, group: Literal["day", "week", "month"] = "day", bounds=Depends(window)
):
    if not db.one("products", {"id": pid, "active": 1}):
        raise HTTPException(404, "Product unavailable.")
    result = []
    for listing in db.rows("listings", {"product": pid}, sort=[("provider", 1)]):
        first = db.one("observations", {"listing": listing["id"]}, sort=[("at", 1)])
        last = db.one("observations", {"listing": listing["id"]}, sort=[("at", -1)])
        rows = list(
            db.rows(
                "observations",
                {"listing": listing["id"], "at": {"$gte": bounds[0], "$lt": bounds[1]}},
                sort=[("at", 1)],
            )
        )
        for r in rows:
            r["price"] = rupees(r["price"])
        points = {}
        for r in rows:
            label = bucket(r["at"], group)
            points[label] = dict(
                label=label,
                at=r["at"],
                price=r["price"] if r["stock"] != "out" else None,
                stock=r["stock"],
            )
        result.append(
            dict(
                provider=listing["provider"],
                points=list(points.values()),
                firstAt=first["at"] if first else None,
                lastAt=last["at"] if last else None,
                **summary(usable(rows)),
            )
        )
    return result


def analyze(db, bounds, user, category, provider, tracked):
    if tracked and not user:
        raise HTTPException(401, "Sign in to filter your tracked products.")
    uid = user["id"] if user else -1
    series = defaultdict(list)
    watching = {w["product"]: w["tracking"] for w in db.rows("watches", {"user_id": uid})}
    query = {"active": 1}
    if category:
        query["category"] = category
    products = {
        p["id"]: p for p in db.rows("products", query) if not tracked or watching.get(p["id"])
    }
    condition = {"product": {"$in": list(products)}}
    if provider:
        condition["provider"] = provider
    listings = {l["id"]: l for l in db.rows("listings", condition)}
    where = {"listing": {"$in": list(listings)}, "at": {"$gte": bounds[0], "$lt": bounds[1]}}
    for obs in db.rows("observations", where, sort=[("at", 1), ("id", 1)]):
        listing = listings[obs["listing"]]
        p = products[listing["product"]]
        row = {k: p[k] for k in ("id", "title", "variant", "category", "art")}
        row.update(
            image=listing["image"],
            provider=listing["provider"],
            listing=obs["listing"],
            at=obs["at"],
            price=rupees(obs["price"]),
            mrp=rupees(obs["mrp"]),
            stock=obs["stock"],
            tracking=watching.get(p["id"]),
        )
        series[obs["listing"]].append(row)
    rows, prices, categories, gaps = [], [], defaultdict(list), defaultdict(list)
    discounts = {"0–9%": 0, "10–19%": 0, "20–29%": 0, "30%+": 0}
    stocks, daily = Counter(), defaultdict(list)
    all_lows = {
        r["_id"]: rupees(r["low"])
        for r in db.aggregate(
            "observations",
            [
                {
                    "$match": {
                        "listing": {"$in": list(series)},
                        "stock": {"$ne": "out"},
                        "at": {"$lt": bounds[1]},
                        "price": {"$gt": 0},
                    }
                },
                {"$group": {"_id": "$listing", "low": {"$min": "$price"}}},
            ],
        )
    }
    for lid, observations in series.items():
        end = observations[-1]
        values = usable(observations)
        prices.extend(values)
        for obs in observations:
            if obs["stock"] != "out" and obs["price"]:
                daily[bucket(obs["at"], "day")].append(obs["price"])
        current = end["price"] if end["stock"] != "out" else None
        trend = summary(values)
        stocks[end["stock"]] += 1
        discount = None
        if current:
            categories[end["category"] or "Uncategorized"].append(current)
            gaps[end["id"]].append(current)
            if end["mrp"]:
                discount = max(0, round(100 * (1 - current / end["mrp"]), 1))
                discounts[list(discounts)[min(3, int(discount // 10))]] += 1
        if not current:
            trend.update(change=None, pct=None)
        rows.append(
            {
                **dict(end),
                **trend,
                "price": current,
                "discount": discount,
                "atLow": bool(current and current == all_lows.get(lid) and len(values) > 1),
            }
        )
    for row in rows:
        pair = gaps[row["id"]]
        row["gap"] = max(pair) - min(pair) if len(pair) == 2 else None
    rows.sort(key=lambda r: -r["at"])
    drops = sorted([r for r in rows if r["price"] and (r["pct"] or 0) < 0], key=lambda r: r["pct"])
    return dict(
        rows=rows,
        drops=drops,
        tracked=len({r["id"] for r in rows if r["tracking"]}),
        products=len({r["id"] for r in rows}),
        average=round(stats.fmean(prices), 2) if prices else None,
        lows=sum(r["atLow"] for r in rows),
        stocks=dict(stocks),
        discounts=discounts,
        categories={name: summary(values) for name, values in categories.items()},
        daily=[dict(label=k, price=round(stats.fmean(v), 2)) for k, v in sorted(daily.items())],
    )


@router.get("/overview")
def overview(db: DB, user=Depends(optional_user), bounds=Depends(window)):
    report = analyze(db, bounds, user, "", None, False)
    report["rows"] = report["rows"][:10]
    report["dropCount"] = len(report["drops"])
    # Give each variant one slot. Keep the largest percentage fall among its stores.
    leaders = {}
    for row in report["drops"]:
        leaders.setdefault(row["id"], row)
    report["drops"] = list(leaders.values())[:5]
    return report


class CategoryPreference(Input):
    category: str = Field(min_length=1, max_length=180)
    follow: bool


def followed(db, user):
    return sorted(r["category"] for r in db.rows("followed_categories", {"user_id": user["id"]}))


@router.put("/reports/categories")
def follow_category(body: CategoryPreference, db: DB, user: User):
    if user["role"] == "buyer":
        raise HTTPException(403, "Seller or analyst access required.")
    key = {"user_id": user["id"], "category": body.category}
    if body.follow:
        if not db.one("products", {"category": body.category, "active": 1}):
            raise HTTPException(404, "Category unavailable.")
        db.change("followed_categories", key, key, upsert=True)
    else:
        db.remove("followed_categories", key)
    return {"followed": followed(db, user)}


@router.get("/reports")
def report(
    request: Request,
    db: DB,
    user: User,
    category: str = Query("", max_length=180),
    provider: Provider | None = None,
    tracked: bool = False,
    export: bool = False,
    bounds=Depends(window),
):
    if user["role"] == "buyer":
        raise HTTPException(403, "Seller or analyst access required.")
    data = analyze(db, bounds, user, category, provider, tracked)
    if not export:
        data["followed"] = followed(db, user)
        return data
    output = io.StringIO()
    keys = [
        "source",
        "title",
        "variant",
        "category",
        "provider",
        "at",
        "stock",
        "price",
        "discount",
        "gap",
        "low",
        "high",
        "mean",
        "change",
        "pct",
        "volatility",
        "samples",
        "atLow",
    ]
    writer = csv.writer(output)
    writer.writerow(keys)
    for row in data["rows"]:
        row["source"] = "SIMULATED DEMO" if request.app.state.cfg.demo else "Imported snapshot"
        row["at"] = datetime.fromtimestamp(row["at"] / 1000, IST).isoformat()
        writer.writerow(
            [
                "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                for v in (row[k] for k in keys)
            ]
        )
    return Response(
        "\ufeff" + output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="MarketHub-INR.csv"'},
    )
