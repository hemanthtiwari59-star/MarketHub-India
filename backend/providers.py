"""Two normalized snapshot adapters. No remote retrieval or HTML parsing."""

import csv
import io
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, ValidationError, field_validator

from .auth import Input, digest
from .db import atomic, audit, now, target_status

Provider = Literal["amazon", "flipkart"]


class Offer(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=180)
    sku: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9._-]+$")
    title: str = Field(min_length=1)
    brand: str | None = None
    category: str | None = None
    model: str | None = None
    variant: str | None = None
    region: str | None = None
    shared_id: str | None = None
    price: Decimal | None = Field(None, gt=0, le=100_000_000, decimal_places=2)
    mrp: Decimal | None = Field(None, gt=0, le=100_000_000, decimal_places=2)
    stock: Literal["in", "out", "unknown"] = "unknown"
    rating: float | None = Field(None, ge=0, le=5)
    reviews: int | None = Field(None, ge=0, le=2_000_000_000)
    url: str | None = Field(None, max_length=1024)
    image: str | None = Field(None, max_length=1024)

    @field_validator("*", mode="before")
    @classmethod
    def clean(cls, v):
        if isinstance(v, bool) or (isinstance(v, str) and re.search(r"[\x00-\x1f\x7f]", v)):
            raise ValueError("Invalid value")
        return v


def paise(amount):
    return int(amount * 100) if amount is not None else None


@dataclass(frozen=True)
class SnapshotAdapter:
    code: Provider
    domain: str
    image_hosts: tuple[str, ...]
    capabilities = ("csv", "json", "snapshot", "stock")

    def validate_link(self, link, image=False):
        if not link:
            return
        parsed = urlsplit(link)
        hosts = self.image_hosts if image else {self.domain, "www." + self.domain}
        if (
            parsed.scheme != "https"
            or parsed.netloc.lower() not in hosts
            or "\\" in link
            or " " in link
            or not parsed.path.strip("/")
        ):
            raise ValueError("Invalid provider link")

    def identity(self, offer):
        # shared_id is an operator-attested variant ID. Missing details never imply equality.
        if all((offer.shared_id, offer.brand, offer.model, offer.variant)):
            return json.dumps(
                [
                    "exact",
                    offer.shared_id,
                    offer.brand.casefold(),
                    offer.model,
                    offer.variant,
                    offer.region,
                ]
            )
        return json.dumps(
            [
                "isolated",
                self.code,
                offer.sku,
                offer.brand,
                offer.model,
                offer.variant,
                offer.region,
            ]
        )

    def parse(self, text):
        if not text.strip() or len(text.encode()) > 500_000:
            raise ValueError("Expected a nonempty file up to 500 KB")
        try:
            text = text.lstrip("\ufeff").strip()
            if text.startswith("["):
                rows = json.loads(text)
            else:
                reader = csv.DictReader(io.StringIO(text), strict=True)
                if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                    raise ValueError("Duplicate or empty header")
                rows = [{k: v for k, v in row.items() if v != ""} for row in reader]
            if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
                raise ValueError("Supply 1 to 500 rows")
            result, unique = [], set()
            for i, row in enumerate(rows, 1):
                try:
                    item = Offer.model_validate(row)
                    self.validate_link(item.url)
                    self.validate_link(item.image, True)
                except (ValidationError, ValueError, TypeError):
                    raise ValueError(f"Invalid fields or URL in row {i}") from None
                if item.sku in unique:
                    raise ValueError(f"Duplicate SKU in row {i}")
                result.append(item)
                unique.add(item.sku)
            return result
        except (csv.Error, json.JSONDecodeError, RecursionError):
            raise ValueError("Malformed CSV or JSON") from None


ADAPTERS = {
    "amazon": SnapshotAdapter(
        "amazon",
        "amazon.in",
        (
            "m.media-amazon.com",
            "images-na.ssl-images-amazon.com",
            "images-eu.ssl-images-amazon.com",
        ),
    ),
    "flipkart": SnapshotAdapter(
        "flipkart",
        "flipkart.com",
        (
            "rukminim2.flixcart.com",
            "rukmini1.flixcart.com",
            "rukmini2.flixcart.com",
            "rukminim1.flixcart.com",
        ),
    ),
}
IMAGE_SOURCES = " ".join("https://" + host for a in ADAPTERS.values() for host in a.image_hosts)


def observe(db, adapter, item, at, art=None, notify=True):
    identity = adapter.identity(item)
    product = db.one("products", {"identity": identity})
    listing = db.one("listings", {"provider": adapter.code, "sku": item.sku})
    if listing and (not product or listing["product"] != product["id"]):
        raise ValueError("Existing SKU has a different identity")
    if (
        product
        and not listing
        and db.one("listings", {"product": product["id"], "provider": adapter.code})
    ):
        raise ValueError("Conflicting listing for this provider and exact variant")
    prev = (
        db.one("observations", {"listing": listing["id"]}, sort=[("at", -1)]) if listing else None
    )
    if prev and prev["at"] >= at:
        raise ValueError("A newer observation already exists, retry with a fresh batch")
    # Validate identity and time before any write, including in multi-result discovery.
    if not product:
        product = db.add(
            "products",
            identity=identity,
            title=item.title,
            brand=item.brand,
            category=item.category,
            model=item.model,
            variant=item.variant,
            region=item.region,
            art=art,
            active=1,
        )
    pid = product["id"]
    fields = dict(
        title=item.title,
        url=item.url,
        image=item.image or (listing or {}).get("image"),
        rating=item.rating,
        reviews=item.reviews,
    )
    if listing:
        db.change("listings", {"id": listing["id"]}, fields)
    else:
        listing = db.add("listings", product=pid, provider=adapter.code, sku=item.sku, **fields)
    obs = db.add(
        "observations",
        listing=listing["id"],
        at=at,
        price=paise(item.price),
        mrp=paise(item.mrp),
        stock=item.stock,
    )
    if notify:
        from .alerts import evaluate

        evaluate(db, adapter.code, item, pid, obs["id"], prev)
    return listing["id"]


def ingest(db, provider, batch, content, actor=None, *, target_id=None):
    adapter = ADAPTERS[provider]
    key = digest(provider + ":" + batch)
    fingerprint = digest(content)
    with atomic(db):
        if target_id is not None:
            automatic, watched = target_status(db)
            if not db.one(
                "search_targets", {"id": target_id, "provider": provider, "enabled": 1}
            ) or (
                target_id in automatic
                and (not db.one("discovery_config")["enabled"] or target_id not in watched)
            ):
                raise ValueError("Target is paused")
        prev = db.one("imports", {"digest": key})
        if prev:
            if prev["fingerprint"] != fingerprint:
                raise ValueError("Batch ID already used with different content")
            return dict(rows=0, duplicate=True, at=prev["at"])
        if not db.one("providers", {"code": provider, "enabled": 1}):
            raise ValueError("Provider is paused")
        rows = adapter.parse(content)
        at = now()
        for item in rows:
            observe(db, adapter, item, at)
        db.add(
            "imports", digest=key, provider=provider, at=at, rows=len(rows), fingerprint=fingerprint
        )
        db.change("providers", {"code": provider}, {"last_sync": at})
        audit(db, "snapshot.accepted", f"{provider} · {len(rows)} rows", actor)
        return dict(rows=len(rows), duplicate=False, at=at)
