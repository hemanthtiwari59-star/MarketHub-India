from backend.db import add_target

"""Offline contract tests. All product identities and prices are fictional."""
import json
import time
from dataclasses import replace
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.db import connect, initialize, now
from backend.search1api import listing, poll_product

ADMIN = "/api/v1/admin"
SCHEDULE = ADMIN + "/search1api"
ASIN = "TEST000001"
PID = "TESTFLIP00000001"
AM = "https://www.amazon.in/dp/" + ASIN
FK = "https://www.flipkart.com/sample-phone/p/itm123?pid=" + PID
PAIR = dict(
    amazon=ASIN,
    flipkart=FK + "&tracking=drop-this",
    authorized=True,
    shared_id="verified-test",
    brand="Test",
    model="T1",
    variant="Blue 32 GB",
)
KEY = "test-only-not-a-real-key"


@pytest.fixture
def site(tmp_path):
    cfg = Settings(tmp_path, demo=False, search_key=KEY)
    with TestClient(create_app(cfg, False), headers={"x-market": "1"}) as c, connect(cfg) as db:
        result = c.post(
            "/api/v1/auth/register",
            json=dict(
                name="Operator", email="test@example.test", password="temporary-fixture-only"
            ),
        )
        assert result.status_code == 201
        assert c.post(SCHEDULE, json=PAIR).status_code == 403
        db.collection("users").update_many({}, {"$set": {"role": "admin"}})
        yield c, db, cfg


def response(code, amount, **extra):
    amazon = code == "amazon"
    item = dict(
        id=ASIN if amazon else PID,
        url=AM if amazon else FK,
        title="Test phone",
        price=dict(amount=amount, currency="INR"),
        availability="In Stock" if amazon else "in_stock",
        original_price=dict(amount=60000, currency="INR"),
        rating=4.5,
        reviews_count=2,
    )
    item.update(extra)
    return httpx.Response(
        200,
        json=dict(
            success=True, platform=code, endpoint="product", data=dict(product=item), credits_used=1
        ),
    )


def mock(*results):
    responses = iter(results)

    def handle(req):
        assert req.headers["authorization"] == "Bearer " + KEY
        assert req.url.host == "api.search1api.com" and req.url.scheme == "https"
        assert KEY not in str(req.url)
        assert req.method == "GET"
        if req.url.path == "/ecommerce/amazon/product":
            assert dict(req.url.params) == dict(country="in", id=ASIN)
        else:
            assert req.url.path == "/ecommerce/flipkart/product"
            assert dict(req.url.params) == dict(url=FK)
        value = next(responses)
        if isinstance(value, Exception):
            raise value
        return value

    return httpx.MockTransport(handle)


def test_pair_alert_budget_and_restart(site):
    c, db, cfg = site
    cfg = replace(cfg, search_limit=4)
    assert c.post(SCHEDULE, json=PAIR).json() == {"added": 2}
    assert c.post(SCHEDULE, json=PAIR).status_code == 409
    transport = mock(
        response("amazon", 50000),
        response("flipkart", 49000),
        response("amazon", 47000),
        response("amazon", 47000),
    )
    for _ in range(2):
        assert not poll_product(db, cfg, transport)
    product = c.get("/api/v1/products/1").json()
    assert product["gap"] == 1000 and product["best"] == 49000
    assert len(product["offers"]) == 2 and all(o["mrp"] is None for o in product["offers"])
    assert c.put("/api/v1/watches/1", json={"tracking": True, "target": 48000}).is_success
    for _ in range(2):
        time.sleep(0.01)
        db.collection("search_targets").update_many({"provider": "amazon"}, {"$set": {"due": 0}})
        poll_product(db, cfg, transport)
    assert len(c.get("/api/v1/notifications").json()) == 1
    initialize(cfg)
    db.collection("search_targets").update_many({}, {"$set": {"due": 0}})
    with connect(cfg) as fresh:
        poll_product(fresh, cfg, transport)
    data = c.get(ADMIN).json()
    assert data["search1api"]["attempts"] == data["observations"] == 4
    assert KEY not in json.dumps(data) + repr(cfg) + c.get("/api/v1/session").text
    # Check every persisted application table, including the audit records.
    from backend.db import UNIQUE

    for table in (*UNIQUE, "storage_version", "counters"):
        assert all(KEY not in repr(row) for row in db.rows(table))


@pytest.mark.parametrize(
    "bad",
    [
        "https://www.flipkart.com.evil.invalid/p/abc?pid=TEST123",
        FK + "&pid=TEST123",
        "https://www.flipkart.com/p/foo",
        "http://www.flipkart.com/p/abc?pid=TEST123",
        "https://user@flipkart.com/p/foo?pid=TEST123",
        "https://www.flipkart.com/p/foo?pid=bad%26token",
    ],
)
def test_restrict_link(bad):
    with pytest.raises(ValueError):
        listing("flipkart", bad)


def test_disabled_guards_and_switches(site, tmp_path):
    c, db, cfg = site
    with pytest.raises(ValueError):
        Settings(tmp_path, search_key=KEY)
    assert c.post(SCHEDULE, json={**PAIR, "authorized": False}).status_code == 422
    assert c.post(SCHEDULE, json={**PAIR, "variant": ""}).status_code == 422
    assert (
        c.post(SCHEDULE, json={**PAIR, "flipkart": "https://bad.example/p/test"}).status_code == 422
    )
    assert not c.get(ADMIN).json()["search1api"]["targets"]
    assert c.post(SCHEDULE, json=dict(amazon=AM + "/ref=something", authorized=True)).is_success
    poll_product(db, replace(cfg, search_key=""), mock())
    for path in (SCHEDULE + "/1", ADMIN + "/providers/amazon"):
        assert c.put(path, json={"enabled": False}).is_success
        poll_product(db, cfg, mock())
        assert c.put(path, json={"enabled": True}).is_success
    assert c.get(ADMIN).json()["search1api"]["attempts"] == 0
    poll_product(db, cfg, mock(response("amazon", 123.45)))
    poll_product(db, cfg, mock())
    assert c.get("/api/v1/products/1").json()["best"] == 123.45


def test_bad_responses_never_replace_last_price(site):
    c, db, cfg = site
    assert c.post(SCHEDULE, json=dict(flipkart=FK, authorized=True)).is_success
    poll_product(db, cfg, mock(response("flipkart", 120)))
    for bad in (
        response("flipkart", 40, id="OTHER"),
        response("amazon", 30),
        response("flipkart", 20, price={"currency": "USD", "amount": 20}),
        response("flipkart", 20, url=FK.replace(PID, "OTHER1234")),
        response("flipkart", 30, variants=[{"selected": True, "id": "OTHER"}]),
        response("flipkart", 0),
        response("flipkart", 60, price=None),
        httpx.Response(200, content=b"not-json"),
        httpx.Response(200, content=b" " * 2000001),
        httpx.Response(302, headers={"Location": "https://other.invalid"}),
        httpx.ReadTimeout("timed out"),
    ):
        db.collection("search_targets").update_many({}, {"$set": {"due": 0}})
        poll_product(db, cfg, mock(bad))
        assert db.one("search_targets")["error"]
    assert c.get("/api/v1/products/1").json()["best"] == 120
    assert c.get(ADMIN).json()["observations"] == 1
    db.collection("search_targets").update_many({}, {"$set": {"due": 0}})
    poll_product(db, cfg, mock(response("flipkart", None, price=None, availability="out_of_stock")))
    assert c.get("/api/v1/products/1").json()["best"] is None


def test_cooldown_auth_and_credits(site):
    c, db, cfg = site
    assert c.post(SCHEDULE, json=PAIR).is_success
    start = now()
    poll_product(db, cfg, mock(httpx.Response(429, headers={"Retry-After": "120"})))
    poll_product(db, cfg, mock())
    state = c.get(ADMIN).json()["search1api"]
    assert state["attempts"] == 1 and state["cooldown"] >= start + 120000
    db.collection("search_budget").update_many({}, {"$set": {"cooldown": 0}})
    for status in (401, 402, 403):
        db.collection("search_targets").update_many({}, {"$set": {"due": 0}})
        assert poll_product(db, cfg, mock(httpx.Response(status))) == f"HTTP {status}"
    assert c.get(ADMIN).json()["observations"] == 0


def test_worker_startup(tmp_path):
    cfg = Settings(tmp_path, demo=False, search_key=KEY, poll=1)
    transport = mock(response("amazon", 456))
    original = httpx.AsyncClient

    def offline(**kwargs):
        return original(**{**kwargs, "transport": transport})

    with (
        patch("backend.search1api.httpx.AsyncClient", side_effect=offline),
        TestClient(create_app(cfg)) as c,
        connect(cfg) as db,
    ):
        add_target(db, "amazon", ASIN, AM, {}, "test")
        for _ in range(70):
            if db.count("observations"):
                break
            time.sleep(0.1)
        assert c.get("/api/v1/products/1").json()["best"] == 456
        assert c.get("/api/health").json()["worker"] == "ok"
