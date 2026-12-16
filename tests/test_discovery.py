from backend.db import target_status

"""No remote traffic. Search, coalescing, automatic tracking and adverse responses."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import search1api as api
from backend.app import create_app
from backend.config import Settings
from backend.db import connect
from backend.matching import classify
from backend.search1api import poll_product

BASE = "/api/v1"
SEARCH = BASE + "/discovery"
ADMIN = BASE + "/admin/discovery"
HEAD = {"x-market": "1"}
Q = "iphone 15 128GB black"
A = "https://www.amazon.in/dp/TEST000001"
F = "https://www.flipkart.com/sample/p/itm123?pid=TESTFLIP00000001"


def item(code, amount=None):
    am = code == "amazon"
    return dict(
        id="TEST000001" if am else "TESTFLIP00000001",
        url=A if am else F,
        image=(
            "https://m.media-amazon.com/images/I/test.jpg"
            if am
            else "https://rukminim2.flixcart.com/image/test.jpeg"
        ),
        title="Apple iPhone 15 Black 128GB" if am else "Apple iPhone 15 (128 GB, Black)",
        price=dict(amount=amount or (50000 if am else 49000), currency="INR"),
    )


def register(c, email):
    res = c.post(
        BASE + "/auth/register",
        json={"email": email, "name": "Test", "password": "mock-password-123"},
    )
    assert res.status_code == 201
    return res.json()["id"]


@pytest.fixture
def site(tmp_path, monkeypatch):
    cfg = Settings(tmp_path, demo=False, search_key="fake-do-not-send")
    calls = []

    async def lookup(code, q, key):
        calls.append((code, q))
        await asyncio.sleep(0.04)
        return dict(success=True, platform=code, endpoint="search", data=dict(items=[item(code)]))

    monkeypatch.setattr(api, "search", lookup)
    with TestClient(create_app(cfg, False), headers=HEAD) as c, connect(cfg) as db:
        uid = register(c, "a@example.test")
        db.collection("users").update_many({"id": uid}, {"$set": {"role": "admin"}})
        assert c.put(ADMIN, json={"enabled": True}).is_success
        yield c, db, cfg, calls


def test_buyer_pair_and_shared_tracking(site):
    c, db, cfg, calls = site
    assert c.post(BASE + "/auth/logout", json={}).is_success
    assert c.post(SEARCH, json={"q": Q}).status_code == 401
    register(c, "buyer@example.test")
    assert c.put(ADMIN, json={"enabled": False}).status_code == 403
    assert c.get(BASE + "/products", params={"q": Q}).json()["total"] == 0 and not calls
    result = c.post(SEARCH, json={"q": Q})
    assert result.json()["stores"] == {"amazon": "found", "flipkart": "found"}
    found = c.get(BASE + "/products", params={"q": Q}).json()
    assert found["total"] == 1
    p = found["items"][0]
    assert p["gap"] == 1000 and p["best"] == 49000 and len(p["offers"]) == 2
    assert (
        c.post(SEARCH, json={"q": "iPHONE  15 128 GB  BLACK"}).json()["stores"]["amazon"]
        == "cached"
    )
    assert c.post(SEARCH, json={"q": "apple iphone 15"}).json()["stores"]["amazon"] == "local"
    assert len(calls) == 2
    assert not api.reserve(db, cfg)
    path = BASE + "/watches/" + str(p["id"])
    assert c.put(path, json={"saved": True}).is_success
    assert not api.reserve(db, cfg)
    assert c.put(path, json={"tracking": True, "target": 48000}).is_success

    def product(req):
        code = req.url.path.split("/")[2]
        return httpx.Response(
            200,
            json=dict(
                success=True,
                platform=code,
                endpoint="product",
                data=dict(product=item(code, 47000 if code == "amazon" else 49000)),
            ),
        )

    with TestClient(c.app, headers=HEAD) as other:
        register(other, "second@example.test")
        assert other.post(SEARCH, json={"q": Q}).is_success and len(calls) == 2
        assert other.put(path, json={"tracking": True}).is_success
        for _ in range(2):
            assert poll_product(db, cfg, httpx.MockTransport(product)) is None
        assert len(c.get(BASE + "/notifications").json()) == 1
        assert not api.reserve(db, cfg)
        assert c.put(path, json={}).is_success
        db.collection("search_targets").update_many({}, {"$set": {"due": 0}})
        assert len(target_status(db)[1]) == 2
        assert other.put(path, json={}).is_success
        assert not api.reserve(db, cfg)
    assert db.one("search_budget")["attempts"] == 4


def test_concurrent_queries(site):
    c, db, cfg, calls = site
    with ThreadPoolExecutor(4) as pool:
        statuses = list(pool.map(lambda _: c.post(SEARCH, json={"q": Q}).status_code, range(4)))
    assert statuses == [200] * 4
    assert len(calls) == 2 and db.count("observations") == 2


@pytest.mark.parametrize(
    "title",
    [
        "Apple iPhone 15 (Black, 256 GB)",
        "Apple iPhone 15 Pro (Black, 128 GB)",
        "Apple iPhone 15 (Blue, 128 GB)",
        "Apple iPhone 15 (128 GB)",
        "Apple iPhone 15 Cover (128 GB, Black)",
        "Apple iPhone 15 Black 128GB ...",
        "Apple iPhone 15 Black 128GB Renewed",
        "Apple iPhone 15 Black 128GB 256GB",
        "Apple iPhone 15 Black 128GB Red",
        "Apple iPhone 15 Black 128GB Plus",
    ],
)
def test_conflicts(title):
    assert classify({"title": title}).get("shared_id") != classify(item("amazon"))["shared_id"]


def test_ram_and_model():
    first = classify({"title": "Samsung Galaxy S24 5G (Black, 256 GB) (8 GB RAM)"})
    assert (
        first["shared_id"]
        == classify({"title": "Samsung Galaxy S24 5G 8GB RAM 256GB Black"})["shared_id"]
    )
    assert (
        first["shared_id"]
        != classify({"title": "Samsung Galaxy S24 5G Black 256GB 12GB RAM"})["shared_id"]
    )


def test_limits_partial_and_failure(site):
    c, db, cfg, calls = site
    assert c.put(ADMIN, json={"enabled": False}).is_success
    assert c.post(SEARCH, json={"q": Q}).status_code == 409 and not calls
    assert c.put(ADMIN, json={"enabled": True}).is_success
    c.app.state.cfg = replace(cfg, search_limit=1)
    assert c.post(SEARCH, json={"q": Q}).json()["stores"] == dict(amazon="found", flipkart="limit")
    assert len(calls) == 1
    assert c.get(BASE + "/products/1").json()["gap"] is None
    c.app.state.cfg = cfg
    assert c.post(SEARCH, json={"q": Q}).json()["stores"]["flipkart"] == "found"
    assert c.get(BASE + "/products/1").json()["gap"] == 1000

    async def fail(code, q, key):
        raise api.LookupFailure(429, "120")

    with patch.object(api, "search", fail):
        assert c.post(SEARCH, json={"q": "camera"}).json()["stores"]["amazon"] == "unavailable"
    assert c.post(SEARCH, json={"q": "keyboard"}).json()["stores"]["amazon"] == "unavailable"
    assert len(calls) == 2


def test_negative_cache_and_throttling(site):
    c, db, cfg, calls = site
    for _ in range(3):
        result = c.post(SEARCH, json={"q": "irrelevant camera"})
        assert result.json()["stores"]["amazon"] == "empty"
    assert len(calls) == 2
    for i in range(4):
        assert c.post(SEARCH, json={"q": "other product " + str(i)}).is_success
    assert c.post(SEARCH, json={"q": "one more"}).status_code == 429
    assert db.count("products") == 0


def test_exact_link(site):
    c, db, cfg, calls = site
    assert c.post(SEARCH, json={"q": "https://other.example/path"}).status_code == 422

    async def detail(t, key):
        assert t["link"] == F
        return dict(
            success=True,
            platform="flipkart",
            endpoint="product",
            data=dict(product=item("flipkart")),
        )

    with patch.object(api, "fetch", detail):
        assert c.post(SEARCH, json={"q": F + "&tracking=removed"}).json()["q"] == "TESTFLIP00000001"
    assert c.get(BASE + "/products", params={"q": "TESTFLIP00000001"}).json()["total"] == 1
    assert len(calls) == 0 and db.one("search_budget")["attempts"] == 1


def test_http_contract():
    def handle(req):
        code = req.url.path.split("/")[2]
        assert req.url.path == f"/ecommerce/{code}/search"
        assert (
            req.url.host == "api.search1api.com"
            and req.headers["authorization"] == "Bearer fixture"
        )
        assert req.url.params.get("country") == ("in" if code == "amazon" else None)
        assert req.url.params.get("query") == Q
        return httpx.Response(200, json={"test": True})

    for code in ["amazon", "flipkart"]:
        assert asyncio.run(api.search(code, Q, "fixture", httpx.MockTransport(handle)))["test"]


def test_images_and_backfill(site):
    c, db, cfg, calls = site
    assert c.post(SEARCH, json={"q": Q}).is_success
    db.collection("listings").update_many({}, {"$set": {"image": None}})
    db.remove("discovery_cache", {})
    assert c.post(SEARCH, json={"q": Q}).is_success
    product = c.get(BASE + "/products/1")
    assert [r["image"] for r in product.json()["offers"]] == [
        item(k)["image"] for k in ("amazon", "flipkart")
    ]
    assert db.count("observations") == 2
    assert "https://rukmini1.flixcart.com" in product.headers["content-security-policy"]
    assert c.put(BASE + "/watches/1", json={"tracking": True}).is_success

    def detail(req):
        code = req.url.path.split("/")[2]
        result = item(code)
        del result["image"]
        if code == "flipkart":
            result["images"] = [
                "https://example.invalid/1",
                "https://rukmini1.flixcart.com/image/test2.jpg",
            ]
        return httpx.Response(
            200,
            json=dict(success=True, platform=code, endpoint="product", data=dict(product=result)),
        )

    for i in range(2):
        poll_product(db, cfg, httpx.MockTransport(detail))
    offers = c.get(BASE + "/products/1").json()["offers"]
    assert offers[0]["image"] == item("amazon")["image"]
    assert offers[1]["image"].endswith("/test2.jpg")


def test_mixed_store_results_and_price_sorts(site):
    c, db, cfg, calls = site
    import json

    from backend.providers import ingest

    for code, num in [("flipkart", 15), ("amazon", 2)]:
        data = [dict(sku=code + str(i), title="New product", price=200 + i) for i in range(num)]
        ingest(db, code, code, json.dumps(data))
    first = c.get(BASE + "/products?size=4").json()["items"]
    assert {p["offers"][0]["provider"] for p in first[:2]} == {"flipkart", "amazon"}
    assert {p["offers"][0]["provider"] for p in first[2:]} == {"flipkart", "amazon"}
    assert c.get(BASE + "/products?sort=desc").json()["items"][0]["best"] == 214
    assert c.get(BASE + "/products?provider=amazon").json()["total"] == 2


def test_india_search_formats_and_accessories():
    from backend.discovery import candidates
    from backend.matching import matches

    phone = dict(
        item("amazon"),
        title="Apple iPhone 15 128 GB: 5G Mobile Phone, A16 Bionic - Black",
        asin="TEST000001",
        url="/gp/aw/d/TEST000001/",
        sponsored="false",
        price={"amount": "47500", "currency": "INR"},
        image="https://bad.invalid/p.png",
    )
    del phone["id"]

    def parse(**patches):
        payload = dict(
            success=True,
            endpoint="search",
            platform="amazon",
            data={"items": [dict(phone, **patches)]},
        )
        return candidates("amazon", None, payload, Q)

    offer, meta = parse()["TEST000001"]
    assert offer.price == 47500 and offer.image is None and offer.url == A
    assert meta["shared_id"] == classify(item("flipkart"))["shared_id"]
    assert not parse(url="https://amazon.com/dp/TEST000001")
    assert not parse(asin="TEST000002")
    assert not parse(price={"amount": 500, "currency": "USD"})
    assert not parse(sponsored=True)
    assert not matches("Bumper Back Cover Case for Samsung Galaxy A56 5G", "Samsung Galaxy A56")
    assert matches("Bumper Back Cover Case for Samsung Galaxy A56 5G", "Galaxy A56 case")
    assert matches("Apple iPhone 15 (Black, 128 GB)", "iphone15 128gb")


def test_handset_query_and_store_aliases(site):
    from backend.matching import matches, store_query

    c, db, cfg, calls = site
    assert c.post(SEARCH, json={"q": Q}).json()["stores"] == dict(amazon="found", flipkart="found")
    assert sorted(calls) == [("amazon", Q), ("flipkart", Q)]
    assert store_query("amazon", "Apple iPhone 16") == "iPhone 16"
    assert store_query("amazon", "Samsung Galaxy A56") == "Samsung Galaxy A56 smartphone"
    for q in ("iPhone 16 case", "Google Pixel 8 charger", "Samsung Galaxy Watch 7", "headphones"):
        assert store_query("amazon", q) == q
    assert matches("iPhone 16 (128 GB, Pink)", "Apple iPhone16 128 mobile")
    assert matches("Samsung A56 5G 128GB", "Samsung Galaxy A56 5G smartphone")
    assert not matches("Apple iPhone 15 128GB", "iPhone 16")
    assert not matches("Case compatible with Pixel 8", "Google Pixel 8 smartphone")
    assert not matches("Samsung Galaxy S24 5G", "Samsung Galaxy S24+")
    assert not matches("Samsung Galaxy S24 5G 128GB", "Samsung Galaxy S24 256GB")


def test_iphone_without_brand_prefix():
    short = classify({"title": "Apple iPhone 16 (Black, 128 GB)"})
    long = "iPhone 16 128 GB: 5G Mobile Phone with Camera Control. Works with AirPods; Black"
    assert classify({"title": long})["shared_id"] == short["shared_id"]
    assert (
        classify({"title": "Apple iPhone 16 Plus (Black, 128 GB)"})["shared_id"]
        != short["shared_id"]
    )
    assert "shared_id" not in classify({"title": long.replace("AirPods", "Apple Care")})


def test_ambiguous_and_invalid(site):
    c, db, cfg, calls = site

    async def duplicates(code, q, key):
        rows = [item(code)]
        if code == "amazon":
            rows.append(dict(rows[0], id="TEST000002", url=A[:-1] + "2"))
        rows += [dict(rows[0], id="BAD"), {"url": "invalid"}, None]
        return dict(success=True, platform=code, endpoint="search", data={"items": rows})

    with patch.object(api, "search", duplicates):
        assert c.post(SEARCH, json={"q": Q}).is_success
    products = c.get(BASE + "/products").json()["items"]
    assert len(products) == 3 and all(p["gap"] is None for p in products)


def test_expired_search_and_automatic_pause(site):
    c, db, cfg, calls = site
    assert c.post(SEARCH, json={"q": Q}).is_success
    db.collection("observations").update_many({}, {"$set": {"at": 1}})
    db.collection("discovery_cache").update_many({}, {"$set": {"expires": 1}})

    async def refreshed(code, q, key):
        return dict(
            success=True, platform=code, endpoint="search", data=dict(items=[item(code, 46000)])
        )

    with patch.object(api, "search", refreshed):
        assert c.post(SEARCH, json={"q": Q}).is_success
    assert c.get(BASE + "/products/1").json()["best"] == 46000
    assert db.count("observations") == 4
    assert c.put(BASE + "/watches/1", json={"tracking": True}).is_success
    assert c.put(ADMIN, json={"enabled": False}).is_success
    assert not api.reserve(db, cfg)
    assert c.put(ADMIN, json={"enabled": True}).is_success
    assert c.put(BASE + "/admin/providers/flipkart", json={"enabled": False}).is_success

    def changed(req):
        product = item("amazon", 12000)
        product["title"] = "Apple iPhone 15 Pro Black 128GB"
        return httpx.Response(
            200,
            json=dict(
                success=True, platform="amazon", endpoint="product", data=dict(product=product)
            ),
        )

    poll_product(db, cfg, httpx.MockTransport(changed))
    assert c.get(BASE + "/products/1").json()["best"] == 46000
    assert not api.reserve(db, cfg)
    assert db.one("search_targets", {"provider": "amazon"})["error"]


def test_amazon_second_page_is_bounded_and_cached(site):
    c, db, cfg, calls = site

    async def lookup(code, q, key, *, page=1):
        calls.append((code, page))
        row = item(code)
        if code == "amazon" and page == 1:
            row["title"] = "Replacement case for Apple iPhone 15 Black 128 GB"
        if page == 2:
            row["price"] = {"raw": "₹49,999"}
        return dict(success=True, endpoint="search", platform=code, data={"items": [row]})

    with patch.object(api, "search", lookup):
        assert c.post(SEARCH, json={"q": Q}).json()["stores"] == {
            "amazon": "empty",
            "flipkart": "found",
        }
        body = {"q": Q, "amazon_page": 2}
        assert c.post(SEARCH, json=body).json()["stores"] == {"amazon": "found"}
        assert c.post(SEARCH, json=body).json()["stores"] == {"amazon": "cached"}
        assert c.post(SEARCH, json={"q": Q}).json()["stores"]["amazon"] == "cached"
        assert c.post(SEARCH, json={"q": Q, "amazon_page": 3}).status_code == 422
        assert c.post(SEARCH, json={"q": A, "amazon_page": 2}).status_code == 422
        assert calls == [("amazon", 1), ("flipkart", 1), ("amazon", 2)]
        assert db.one("search_budget")["attempts"] == 3
        products = c.get(BASE + "/products", params={"q": Q}).json()["items"]
        assert len(products) == 1 and products[0]["gap"] == 999
        assert len(products[0]["offers"]) == 2


def test_amazon_formats():
    from backend.matching import matches

    assert matches("Sony WH-1000XM5 Headphones", "Sony WH1000XM5")
    assert matches("OnePlus 12 256GB", "One Plus 12 256 GB")
    assert matches("Cube 3×3", "Cube 3x3")
    assert not matches("OnePlus 12 case", "One Plus 12")
    assert not matches("Sony WH-1000XM4", "Sony WH1000XM5")

    def respond(req):
        assert req.url.params["page"] == "2" and req.url.params["country"] == "in"
        return httpx.Response(200, json={"items": []})

    asyncio.run(api.search("amazon", Q, "fixture", httpx.MockTransport(respond), page=2))
