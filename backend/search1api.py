"""Fixed-host Search1API transport and scheduled product lookups."""

import asyncio
import json
import re
import time
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urlsplit

import httpx

from .db import atomic, audit, log, now, target_status
from .monitoring import lookups, remote_time
from .providers import ADAPTERS, ingest


def listing(code, raw):
    """Extract the specific listing and discard tracking parameters and fragments."""
    if code == "amazon" and re.fullmatch("[A-Za-z0-9]{10}", raw):
        raw = "https://www.amazon.in/dp/" + raw.upper()
    ADAPTERS[code].validate_link(raw)
    parts = urlsplit(raw)
    if code == "amazon":
        match = re.search(
            r"/(?:dp|gp/product|gp/aw/d|exec/obidos/ASIN)/([A-Za-z0-9]{10})(?:/|$)",
            parts.path,
            re.I,
        )
        if not match:
            raise ValueError("Use a ten-character ASIN or an Amazon.in product link")
        sku = match[1].upper()
        return sku, "https://www.amazon.in/dp/" + sku
    pids = parse_qs(parts.query, keep_blank_values=True).get("pid", [])
    if (
        len(pids) != 1
        or not re.fullmatch("[A-Za-z0-9]{6,40}", pids[0])
        or not re.fullmatch(r"/(?:[A-Za-z0-9_%-]+/)?p/[A-Za-z0-9_-]+/?", parts.path)
        or re.search(r"%(?![a-fA-F0-9]{2})|%2[fFeE]|%5[cC]", parts.path)
    ):
        raise ValueError("Use a full Flipkart product link with a single pid")
    return pids[0], "https://www.flipkart.com" + parts.path + "?pid=" + pids[0]


def product_image(code, item):
    """Search rows supply image, while detail rows typically supply images."""
    gallery = item.get("images")
    candidates = [
        item.get("image"),
        *(gallery[:12] if isinstance(gallery, list) else []),
        item.get("thumbnail"),
        item.get("image_url"),
    ]
    for source in candidates:
        if isinstance(source, dict):
            source = source.get("url") or source.get("src")
        if not isinstance(source, str):
            continue
        source = source.strip()
        if source.startswith("//"):
            source = "https:" + source
        if not source or len(source) > 1024 or re.search(r"[\x00-\x1f\x7f]", source):
            continue
        try:
            ADAPTERS[code].validate_link(source, image=True)
            return source
        except ValueError:
            continue
    return None


def response_listing(code, item):
    """Use an explicit Indian listing or an ASIN from the India endpoint."""
    if code == "flipkart":
        sku, url = listing(code, item["url"])
        if sku != item["id"]:
            raise ValueError("Listing changed")
        return sku, url
    raw = item.get("url") or ""
    sku = str(item.get("id") or item.get("asin") or "").upper()
    if not re.fullmatch("[A-Z0-9]{10}", sku) or (item.get("asin") and item["asin"].upper() != sku):
        raise ValueError("ASIN mismatch")
    if raw.startswith("//"):
        raw = "https:" + raw
    if raw.startswith("/") and not raw.startswith("//"):
        raw = "https://www.amazon.in" + raw
    if raw and listing("amazon", raw)[0] != sku:
        raise ValueError("Listing changed")
    return listing("amazon", sku)


def normalize(target, payload):
    code, sku = target["provider"], target["sku"]
    if (
        payload["success"] is not True
        or payload["platform"] != code
        or payload["endpoint"] != "product"
    ):
        raise ValueError("Unexpected response")
    item = payload["data"]["product"]
    if response_listing(code, item)[0] != sku:
        raise ValueError("Listing changed")
    for variant in item.get("variants") or []:
        if variant.get("selected") is True and variant.get("id") != sku:
            raise ValueError("Variant changed")
    status = (item.get("availability") or "").strip().lower().replace("_", " ").rstrip(".")
    stock = {"in stock": "in", "out of stock": "out", "currently unavailable": "out"}.get(
        status, "unknown"
    )
    price = item.get("price")
    amount = None
    if price is not None:
        if price.get("currency") not in ("INR", "\u20b9") and not (
            not price.get("currency") and str(price.get("raw", "")).lstrip().startswith("\u20b9")
        ):
            raise ValueError("Expected an INR amount")
        amount = price.get("amount")
        if amount is None:
            raw = str(price.get("raw", "")).strip()
            if raw.startswith("₹"):
                amount = raw[1:].strip()
        if isinstance(amount, str):
            amount = amount.strip()
            if re.fullmatch(
                r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?:\.\d{1,2})?", amount
            ):
                amount = amount.replace(",", "")
        if type(amount) not in (int, float) and not (
            isinstance(amount, str) and re.fullmatch(r"\d+(?:\.\d{1,2})?", amount)
        ):
            raise ValueError("Invalid price")
    elif stock != "out":
        raise ValueError("Missing price")
    # A crossed-out list price is not necessarily India's statutory MRP.
    offer = dict(
        json.loads(target["metadata"]),
        sku=sku,
        title=" ".join(item["title"].split())[:180],
        image=product_image(code, item),
        url=target["link"],
        stock=stock,
        price=amount,
        rating=item.get("rating"),
        reviews=item.get("reviews_count"),
    )
    return json.dumps([offer], allow_nan=False)


class LookupFailure(Exception):
    def __init__(self, status, retry=None):
        self.status, self.retry = status, retry


async def fetch(target, key, transport=None):
    code = target["provider"]
    params = {"id": target["sku"], "country": "in"} if code == "amazon" else {"url": target["link"]}
    return await request_json(code, "product", params, key, transport)


async def search(code, text, key, transport=None, *, page=1):
    params = {"query": text}
    if code == "amazon":
        params["country"] = "in"
        if page == 2:
            params["page"] = 2
    return await request_json(code, "search", params, key, transport)


async def request_json(code, endpoint, params, key, transport):
    start = time.monotonic()
    outcome = "error"
    try:
        data = await _send(code, endpoint, params, key, transport)
        outcome = "ok"
        return data
    finally:
        elapsed = time.monotonic() - start
        remote_time.labels(code, endpoint).observe(elapsed)
        lookups.labels(code, endpoint, outcome).inc()
        log(
            "store.lookup",
            store=code,
            operation=endpoint,
            outcome=outcome,
            page=params.get("page", 1),
            ms=round(1000 * elapsed, 2),
        )


async def _send(code, endpoint, params, key, transport):
    async with (
        asyncio.timeout(28),
        httpx.AsyncClient(
            timeout=25, follow_redirects=False, trust_env=False, transport=transport
        ) as client,
    ):
        async with client.stream(
            "GET",
            f"https://api.search1api.com/ecommerce/{code}/{endpoint}",
            params=params,
            headers={"Authorization": "Bearer " + key, "Accept-Encoding": "identity"},
        ) as res:
            if res.status_code != 200:
                raise LookupFailure(res.status_code, res.headers.get("Retry-After"))
            if res.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("Unexpected encoding")
            body = bytearray()
            async for chunk in res.aiter_bytes():
                if len(body) + len(chunk) > 2_000_000:
                    raise ValueError("Response too large")
                body.extend(chunk)
            return json.loads(body)


def cooldown(retry):
    stamp = now()
    fallback = stamp + 60_000
    if not retry:
        return fallback
    try:
        until = (
            stamp + int(retry) * 1000
            if retry.isdigit()
            else int(parsedate_to_datetime(retry).timestamp() * 1000)
        )
        return max(fallback, min(until, 2**63 - 1))
    except (TypeError, ValueError, OverflowError, OSError):
        return fallback


def reserve(db, cfg):
    # Charge an attempt before I/O, even on failure or interrupted shutdown.
    with atomic(db):
        stamp = now()
        budget = db.one("search_budget")
        if budget["attempts"] >= cfg.search_limit or budget["cooldown"] > stamp:
            return None
        automatic, watched = target_status(db)
        discovery = db.one("discovery_config")["enabled"]
        active = [p["code"] for p in db.rows("providers", {"enabled": 1})]
        target = None
        for row in db.rows(
            "search_targets",
            {"provider": {"$in": active}, "enabled": 1, "due": {"$lte": stamp}},
            sort=[("due", 1), ("id", 1)],
        ):
            tid = row["id"]
            if tid not in automatic or (discovery and tid in watched):
                target = dict(row, signature=automatic.get(tid, {}).get("signature"))
                break
        if not target:
            return None
        db.change("search_budget", {"id": 1}, {"attempts": budget["attempts"] + 1})
        db.change(
            "search_targets",
            {"id": target["id"]},
            {"attempted": stamp, "due": stamp + cfg.search_seconds * 1000},
        )
        return target, budget["attempts"] + 1


def poll_product(db, cfg, transport=None):
    """One due lookup per worker pass. Return a reason to stop until restart."""
    if cfg.demo or not cfg.search_key:
        return
    claim = reserve(db, cfg)
    if not claim:
        return
    target, attempt = claim
    tid, code = target["id"], target["provider"]
    stop = error = None
    delay = 0
    try:
        data = asyncio.run(fetch(target, cfg.search_key, transport))
        content = normalize(target, data)
        if target["signature"]:
            from .matching import compatible

            if not compatible(data["data"]["product"], target["signature"]):
                raise ValueError("Variant changed")
        result = ingest(db, code, f"search1api:{attempt}", content, target_id=tid)
    except LookupFailure as exc:
        error = f"HTTP {exc.status}"
        if exc.status in (401, 402, 403):
            stop = error
        if exc.status == 429 or exc.retry:
            delay = cooldown(exc.retry)
    except (httpx.HTTPError, TimeoutError):
        error = "Network error or timeout"
    except (KeyError, ValueError, AttributeError, TypeError, OverflowError, RecursionError):
        error = "Check response, price, listing ID or variant"
    with atomic(db):
        if delay:
            db.collection("search_budget").update_one(
                {"id": 1}, {"$max": {"cooldown": delay}}, session=db.session
            )
        changes = {"error": error}
        if not error:
            changes["received"] = result["at"]
        if stop:
            changes["due"] = 0
        db.change("search_targets", {"id": tid}, changes)
        audit(
            db,
            "search1api.failure" if error else "search1api.received",
            f"{code} {target['sku']} {error or 'OK'}",
        )
    return stop
