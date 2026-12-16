"""Explicit buyer submissions only. All catalogue reads remain free of side effects."""

import asyncio
import json
import re
from collections import Counter

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from . import search1api as remote
from .auth import DB, Input, User, digest
from .cache import LIFETIMES
from .catalog import current_offers
from .db import add_target, atomic, audit, log, now, target_status
from .matching import ACCESSORY, classify, matches, store_query, terms
from .monitoring import searches
from .providers import ADAPTERS, observe

router = APIRouter()
FRESH = LIFETIMES["cached"]
BAD_DATA = (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError)


class Search(Input):
    amazon_page: int = Field(default=1, ge=1, le=2, strict=True)
    q: str = Field(min_length=1, max_length=2048)


def parse_query(raw):
    q = " ".join(raw.split())
    if "://" in q or re.fullmatch(r"B0[A-Z0-9]{8}", q, re.I):
        for code in ADAPTERS:
            try:
                sku, url = remote.listing(code, q)
                if len(url) <= 1024:
                    return sku, {code: dict(provider=code, sku=sku, link=url, metadata="{}")}
            except ValueError:
                pass
        raise HTTPException(422, "Use an Amazon.in product link or a Flipkart link containing pid.")
    if (
        not 2 <= len(terms(q)) <= 100
        or len(q) > 100
        or "@" in q
        or re.search(r"www\.|https?:", q, re.I)
    ):
        raise HTTPException(422, "Enter a product name, model or supported store link.")
    return q, dict.fromkeys(ADAPTERS)


def enabled(db):
    return bool(db.one("discovery_config")["enabled"])


def recent(db, code, stamp, q):
    active = [p["id"] for p in db.rows("products", {"active": 1})]
    discovered = {d["listing"] for d in db.rows("discovery_targets")}
    for offer in current_offers(db, {"provider": code, "product": {"$in": active}}):
        if offer["at"] > stamp - FRESH and (offer["image"] or offer["listing"] not in discovered):
            if offer["sku"] == q or matches(offer["title"], q):
                return True
    return False


def claim(db, state, q, key, stores, uid, hits, publish, page=1):
    """Serialize reservations with the scheduled worker, never holding a transaction during I/O."""
    statuses, calls = {}, {}
    stamp = now()
    with atomic(db):
        if not enabled(db) or not state.cfg.search_key:
            raise HTTPException(409, "Marketplace discovery is off. Showing saved prices.")
        db.remove("discovery_cache", {"expires": {"$lte": stamp}})
        db.remove("discovery_usage", {"at": {"$lte": stamp - 60_000}})
        budget = db.one("search_budget")
        for code, target in stores.items():
            cache = hits.get(code)
            if not cache or cache[1] <= stamp:
                record = db.one("discovery_cache", {"query_hash": key, "provider": code})
                cache = (record["outcome"], record["expires"]) if record else None
                if cache:
                    publish[code] = cache
            if not db.one("providers", {"code": code, "enabled": 1}):
                statuses[code] = "paused"
            elif cache:
                statuses[code] = cache[0]
            elif page == 1 and recent(db, code, stamp, q):
                statuses[code] = "local"
            elif state.worker.search_blocked or budget["cooldown"] > stamp:
                statuses[code] = "unavailable"
            elif budget["attempts"] + len(calls) >= state.cfg.search_limit:
                statuses[code] = "limit"
            else:
                calls[code] = target
        if calls:
            total, mine = db.count("discovery_usage"), db.count("discovery_usage", {"user_id": uid})
            if total >= 20 or (mine or 0) >= 5:
                raise HTTPException(429, "Search limit reached. Try again in a minute.")
            db.add("discovery_usage", user_id=uid, at=stamp)
            db.change("search_budget", {"id": 1}, {"attempts": budget["attempts"] + len(calls)})
    return statuses, calls


def candidates(code, target, payload, q, stats=None):
    if stats is None:
        stats = Counter()
    if target:
        # A submitted product link must resolve back to its own marketplace and exact SKU.
        remote.normalize(target, payload)
        items = [payload["data"]["product"]]
    else:
        if (
            payload["success"] is not True
            or payload["platform"] != code
            or payload["endpoint"] != "search"
        ):
            raise ValueError("Unexpected store response")
        items = payload["data"]["items"]
        if not isinstance(items, list):
            raise ValueError("Invalid results")
    results = {}
    stats["returned"] = len(items)
    for item in items[:50]:
        stage = "invalid"
        try:
            if item.get("sponsored") in (True, 1, "true", "1"):
                stats["sponsored"] += 1
                continue
            if not target and not matches(item["title"], q):
                stats["accessory" if ACCESSORY.search(terms(item["title"])) else "unrelated"] += 1
                continue
            stage = "identity"
            sku, link = remote.response_listing(code, item)
            if sku in results:
                stats["duplicate"] += 1
                continue
            stage = "fields"
            meta = classify(item)
            row = dict(provider=code, sku=sku, link=link, metadata=json.dumps(meta))
            # Reuse price, stock, host, selected-variant and currency checks.
            content = remote.normalize(
                row, dict(success=True, platform=code, endpoint="product", data={"product": item})
            )
            offer = ADAPTERS[code].parse(content)[0]
            results[sku] = (offer, meta)
            if offer.image:
                stats["images"] += 1
            if len(results) >= 12:
                break
        except BAD_DATA:
            stats[stage] += 1
            continue
    return results


def store_rows(db, code, rows, stamp, ambiguous, detail):
    adapter = ADAPTERS[code]
    count = 0
    automatic, watched = target_status(db)
    links = {r["listing"]: tid for tid, r in automatic.items()}
    for sku, (item, meta) in rows.items():
        existing = db.one("listings", {"provider": code, "sku": sku})
        if existing:
            lid = existing["id"]
            tid = links.get(lid)
            target = db.one("search_targets", {"id": tid}) if tid else None
            active = db.one("products", {"id": existing["product"], "active": 1})
            last = db.one("observations", {"listing": lid}, sort=[("at", -1)])
            if not active or not last:
                continue
            if target and target["enabled"] and item.image and not existing["image"]:
                db.change("listings", {"id": lid}, {"image": item.image})
            if last["at"] > stamp - FRESH:
                count += 1
            elif (
                target
                and target["enabled"]
                and tid not in watched
                and target["identity"] == adapter.identity(item)
            ):
                observe(db, adapter, item, stamp, notify=False)
                db.change("search_targets", {"id": tid}, {"received": stamp, "error": None})
                count += 1
            continue
        if db.one("search_targets", {"provider": code, "sku": sku}):
            continue
        signature = meta.get("shared_id")
        product = db.one("products", {"identity": adapter.identity(item)}) if signature else None
        if signature and (
            signature in ambiguous
            or (
                product
                and (
                    not product["active"]
                    or db.one("listings", {"product": product["id"], "provider": code})
                )
            )
        ):
            meta = {k: v for k, v in meta.items() if k != "shared_id"}
            item = item.model_copy(update={"shared_id": None})
            signature = None
        identity = adapter.identity(item)
        if db.one("search_targets", {"provider": code, "identity": identity}):
            continue
        try:
            lid = observe(db, adapter, item, stamp, notify=detail)
        except ValueError:
            continue
        tid = add_target(db, code, sku, item.url, meta, identity, stamp)
        db.add("discovery_targets", target=tid, listing=lid, signature=signature)
        count += 1
    return count


async def retrieve(code, target, q, key, page=1):
    stats = Counter()
    try:
        data = (
            await remote.fetch(target, key)
            if target
            else await remote.search(
                code, store_query(code, q), key, **({"page": 2} if page == 2 else {})
            )
        )
        return candidates(code, target, data, q, stats), None, stats
    except remote.LookupFailure as exc:
        return {}, exc, stats
    except (httpx.HTTPError, TimeoutError, *BAD_DATA):
        return {}, remote.LookupFailure(502), stats


def query_key(q, stores, page):
    version = (
        "matching-v4-page-" + str(page) if all(t is None for t in stores.values()) else "images-v2"
    )
    return digest(version + "|" + ",".join(stores) + "|" + terms(q))


async def discover(db, state, uid, q, key, stores, page=1):
    hits = await state.cache.read(key, stores)
    if not enabled(db) or not state.cfg.search_key:
        raise HTTPException(409, "Marketplace discovery is off. Showing saved prices.")
    if len(hits) == len(stores):
        # Re-check the operator switches after network I/O, even on a warm search.
        live = {r["code"] for r in db.rows("providers", {"enabled": 1})}
        return {code: hits[code][0] if code in live else "paused" for code in stores}
    publish = {}
    statuses, calls = claim(db, state, q, key, stores, uid, hits, publish, page)
    if not calls:
        await state.cache.publish(key, publish)
        return statuses
    replies = await asyncio.gather(
        *(retrieve(code, target, q, state.cfg.search_key, page) for code, target in calls.items())
    )
    upgraded = {}
    ambiguous = set()
    for rows, _, _stats in replies:
        seen = set()
        for _, meta in rows.values():
            sig = meta.get("shared_id")
            if sig and sig in seen:
                ambiguous.add(sig)
            seen.add(sig)
    with atomic(db):
        stamp = now()
        for code, (rows, error, stats) in zip(calls, replies):
            if error:
                if error.status in (401, 402, 403):
                    state.worker.search_blocked = f"HTTP {error.status}"
                if error.status == 429 or error.retry:
                    db.collection("search_budget").update_one(
                        {"id": 1},
                        {"$max": {"cooldown": remote.cooldown(error.retry)}},
                        session=db.session,
                    )
                statuses[code] = "unavailable"
                audit(db, "discovery.error", f"{code} HTTP {error.status}")
            elif not enabled(db) or not db.one("providers", {"code": code, "enabled": 1}):
                statuses[code] = "paused"
                continue
            else:
                count = store_rows(db, code, rows, stamp, ambiguous, calls[code] is not None)
                statuses[code] = "found" if count else "empty"
                summary = " ".join(f"{k}={v}" for k, v in stats.items())
                audit(db, "discovery.results", f"{code} {count} {summary}")
            outcome = "cached" if statuses[code] == "found" else statuses[code]
            expires = stamp + LIFETIMES[outcome]
            db.change(
                "discovery_cache",
                {"query_hash": key, "provider": code},
                {"expires": expires, "outcome": outcome},
                upsert=True,
            )
            publish[code] = (outcome, expires)
            # A successful continuation supersedes an earlier negative result.
            if page == 2 and outcome == "cached":
                first_key = query_key(q, dict.fromkeys(ADAPTERS), 1)
                if db.change(
                    "discovery_cache",
                    {"query_hash": first_key, "provider": code, "outcome": "empty"},
                    {"expires": expires, "outcome": "cached"},
                ):
                    upgraded[code] = (outcome, expires)
    if upgraded:
        await state.cache.publish(first_key, upgraded)
    await state.cache.publish(key, publish)
    return statuses


@router.post("/discovery")
async def submit(body: Search, request: Request, db: DB, user: User):
    state = request.app.state
    q, stores = parse_query(body.q)
    if body.amazon_page == 2:
        if len(stores) != 2:
            raise HTTPException(422, "Use a product name for the next page.")
        stores = {"amazon": None}
    key = query_key(q, stores, body.amazon_page)
    # Identical submissions share a single task, including concurrent empty results.
    if not state.cfg.search_key or not enabled(db):
        raise HTTPException(409, "Marketplace discovery is off. Showing saved prices.")
    pending = state.discovery_locks
    if key in pending:
        return dict(q=q, stores=await asyncio.shield(pending[key]))
    if state.discovery_slots.locked():
        raise HTTPException(429, "Marketplace searches are busy. Try again shortly.")
    async with state.discovery_slots:
        task = asyncio.create_task(
            discover(db, state, user["id"], q, key, stores, body.amazon_page)
        )
        pending[key] = task
        try:
            result = await task
        finally:
            pending.pop(key, None)
        for code, outcome in result.items():
            searches.labels(code, outcome).inc()
            log("discovery.result", store=code, outcome=outcome, page=body.amazon_page)
        return dict(q=q, stores=result)
