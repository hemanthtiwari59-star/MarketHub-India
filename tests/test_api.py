import json
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.db import connect, now
from backend.providers import ADAPTERS, Offer, ingest
from backend.reports import summary
from backend.worker import process, schedule

API = "/api/v1"
HEADERS = {"x-market": "1"}
LOGIN = dict(email="reader@example.test", password="fixture-only-signin")
ROW = dict(
    sku="fixture",
    title="Fixture",
    shared_id="unit",
    brand="Test",
    model="T",
    variant="Blue 32GB",
    price=100,
    stock="in",
)


@pytest.fixture
def cfg(tmp_path):
    return Settings(tmp_path, demo=False)


@pytest.fixture
def client(cfg):
    with TestClient(create_app(cfg, False), headers=HEADERS, raise_server_exceptions=False) as c:
        yield c


def register(c):
    result = c.post(API + "/auth/register", json={**LOGIN, "name": "Reader"})
    assert result.status_code == 201, result.text
    return result.json()["id"]


def put(db, batch, provider="amazon", **patches):
    time.sleep(0.004)
    return ingest(db, provider, str(batch), json.dumps([{**ROW, **patches}]))


def test_registration_login_and_expiry(client, cfg):
    assert (
        client.post(
            API + "/auth/register", json={**LOGIN, "name": "X", "role": "admin"}
        ).status_code
        == 422
    )
    register(client)
    assert client.get(API + "/admin").status_code == 403
    assert client.get(API + "/reports").status_code == 403
    assert client.post(API + "/auth/logout", json={}).status_code == 200
    assert client.get(API + "/admin").status_code == 401
    assert client.post(API + "/auth/login", json={**LOGIN, "password": "bad"}).status_code == 401
    assert client.post(API + "/auth/login", json=LOGIN).status_code == 200
    with connect(cfg) as db:
        db.collection("sessions").update_many({}, {"$set": {"expires": 0}})
    assert client.get(API + "/notifications").status_code == 401


def test_reset_one_use_and_revocation(client, cfg):
    register(client)
    assert client.post(API + "/auth/forgot", json={"email": LOGIN["email"]}).status_code == 202
    with connect(cfg) as db:
        assert process(db, cfg) and process(db, cfg)
    preview = next((cfg.folder / "outbox").glob("*-reset.txt")).read_text(encoding="utf-8")
    token = preview.split("#/reset/")[1].splitlines()[0]
    reset = dict(token=token, password="different-fixture-password")
    assert client.post(API + "/auth/reset", json=reset).status_code == 200
    assert client.get(API + "/session").json()["user"] is None
    assert client.post(API + "/auth/reset", json=reset).status_code == 400


def test_reject_invalid_origin_and_rate_limit(client):
    assert (
        client.post(
            API + "/auth/logout", headers={"origin": "https://example.invalid"}, json={}
        ).status_code
        == 403
    )
    with patch("backend.app.time", wraps=time) as clock:
        clock.monotonic.return_value = 120.0
        codes = [client.post(API + "/auth/logout", json={}).status_code for _ in range(13)]
    assert codes[-1] == 429


def test_variants_and_missing_data(client, cfg):
    with connect(cfg) as db:
        put(db, "a")
        put(db, "b", "flipkart", variant="Blue 64GB")
        put(db, "c", "flipkart", sku="other", price=80, title="Test T")
        put(db, "d", sku="unknown", shared_id=None, price=None, stock="unknown")
        assert db.count("products") == 3
    assert client.get(API + "/products/1").json()["gap"] == 20
    assert client.get(API + "/products/3").json()["best"] is None
    assert client.get(API + "/products?q=nope").json()["total"] == 0
    assert (
        client.get(API + "/products?provider=flipkart&maximum=90&brand=Test").json()["total"] == 1
    )
    assert client.get(API + "/products?minimum=800&maximum=20").status_code == 422
    assert client.get(API + "/products?page=0").status_code == 422
    assert client.get(API + "/products?provider=other").status_code == 422


def test_batch_rollback_and_dedup(client, cfg):
    with connect(cfg) as db:
        assert put(db, "first")["rows"] == 1
        assert put(db, "first")["duplicate"]
        with pytest.raises(ValueError):
            put(db, "first", price=50)
        with pytest.raises(ValueError):
            ingest(db, "amazon", "invalid", json.dumps([ROW, {**ROW, "sku": "duplicate"}]))
        assert db.count("observations") == 1
        assert ADAPTERS["amazon"].parse("sku,title,price\nA,Test,10.75")[0].price == 10.75


@pytest.mark.parametrize(
    "link",
    [
        "http://amazon.in/dp/1",
        "https://localhost/path",
        "https://www.amazon.in.example.test/x",
        "https://127.0.0.1/x",
        "https://amazon.in@other.example/x",
        "https://www.amazon.com/x",
    ],
)
def test_domains(link):
    with pytest.raises(ValueError):
        ADAPTERS["amazon"].validate_link(link)


def test_history_watch_transition_alerts(client, cfg):
    uid = register(client)
    with connect(cfg) as db:
        put(db, "a")
        db.collection("users").update_many({"id": uid}, {"$set": {"mail": 1, "verified": 1}})
    watch = dict(saved=True, tracking=True, target=90, drop_pct=10, low=True, restock=True)
    assert client.put(API + "/watches/1", json=watch).status_code == 200
    assert client.get(API + "/products?collection=saved").json()["total"] == 1
    with connect(cfg) as db:
        put(db, "b", price=90)
        put(db, "c", price=90)
        put(db, "d", price=None, stock="out")
        assert client.get(API + "/products/1").json()["best"] is None
        put(db, "e", price=90)
        assert db.count("jobs", {"kind": "alert"}) == 2
    notes = client.get(API + "/notifications").json()
    assert len(notes) == 2 and "Back in stock" in notes[0]["message"]
    assert "Target reached" in notes[1]["message"] and "New recorded low" in notes[1]["message"]
    assert client.post(API + "/notifications/0/read", json={}).is_success
    assert client.get(API + "/session").json()["unread"] == 0
    h = client.get(API + "/products/1/history").json()[0]
    assert h["samples"] == 4 and h["mean"] == 92.5 and h["pct"] == -10 and len(h["points"]) == 1
    assert client.put(API + "/watches/1", json={}).is_success
    assert client.get(API + "/products?collection=saved").json()["total"] == 0


def test_statistics():
    assert summary([100, 80])["volatility"] == 10
    assert summary([])["mean"] is None
    assert summary([10])["pct"] is None
    assert Offer.model_validate({"sku": "x", "title": "Y"}).rating is None


def test_retry_timeout_and_recover(client, cfg):
    register(client)
    with connect(cfg) as db, patch("backend.worker.deliver", side_effect=TimeoutError):
        for i in range(4):
            db.collection("jobs").update_many({}, {"$set": {"due": 0}})
            assert process(db, cfg)
            job = db.one("jobs")
            assert job["state"] == ("failed" if i == 3 else "pending")
            assert job["due"] > now()
        db.collection("users").update_many({}, {"$set": {"role": "admin"}})
    assert client.post(API + "/admin/jobs/1/retry", json={}).is_success
    with connect(cfg) as db:
        assert process(db, cfg)
        assert db.one("jobs")["state"] == "preview"


def test_feed_failure_and_interval(client, cfg):
    path = cfg.folder / "inbox" / "amazon.json"
    path.write_text("invalid snapshot", encoding="utf8")
    with connect(cfg) as db:
        schedule(db, cfg)
        assert process(db, cfg)
        assert db.one("jobs")["state"] == "failed"
        path.write_text(json.dumps([ROW]), encoding="utf8")
        schedule(db, cfg)
        assert not process(db, cfg)
        db.collection("providers").update_many({}, {"$set": {"next_scan": 0}})
        schedule(db, cfg)
        assert process(db, cfg)
        assert db.count("observations") == 1


def test_admin_and_export(client, cfg):
    register(client)
    with connect(cfg) as db:
        db.collection("users").update_many({}, {"$set": {"role": "admin"}})
    body = {"batch": "fixture-01", "content": json.dumps([ROW])}
    assert client.post(API + "/admin/imports/amazon", json=body).is_success
    assert client.put(API + "/admin/providers/amazon", json={"enabled": False}).is_success
    assert (
        client.post(API + "/admin/imports/amazon", json={**body, "batch": "fixture-02"}).status_code
        == 422
    )
    assert (
        client.put(API + "/admin/users/1", json={"role": "buyer", "active": True}).status_code
        == 409
    )
    assert "Fixture" in client.get(API + "/reports?export=true").text
    assert client.get(API + "/admin").json()["observations"] == 1


def test_concurrent_batches(client, cfg):
    def import_same(_):
        with connect(cfg) as db:
            return put(db, "same")["rows"]

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(import_same, range(6))) == 1


def test_configuration_and_database_failure(client, cfg):
    with pytest.raises(ValueError):
        Settings(cfg.home, demo=False, production=True)
    with patch("backend.db.get_pool", side_effect=__import__("pymongo").errors.ConnectionFailure()):
        assert client.get("/api/health").status_code == 503


def test_account_boundaries_and_mail_preview(client, cfg):
    uid = register(client)
    with connect(cfg) as db:
        assert process(db, cfg)
        put(db, "seed")
    verify = next((cfg.folder / "outbox").glob("*-verify.txt")).read_text(encoding="utf-8")
    token = verify.split("#/verify/")[1].splitlines()[0]
    assert client.post(API + "/auth/verify", json={"token": token}).is_success
    assert client.put(API + "/profile", json={"name": "Shopper", "mail": True}).is_success
    assert client.put(
        API + "/watches/1", json={"tracking": True, "saved": True, "target": 80}
    ).is_success
    with connect(cfg) as db:
        put(db, "drop", price=75)
        assert process(db, cfg)
        assert db.one("jobs", {"kind": "alert"})["state"] == "preview"
    note = client.get(API + "/notifications").json()[0]
    assert "Target reached" in next((cfg.folder / "outbox").glob("*-alert.txt")).read_text(
        encoding="utf-8"
    )
    assert client.post(API + "/auth/logout", json={}).is_success
    other = client.post(
        API + "/auth/register", json={**LOGIN, "email": "another@example.test", "name": "Other"}
    )
    assert other.json()["id"] != uid
    assert client.get(API + "/notifications").json() == []
    assert client.post(API + f"/notifications/{note['id']}/read", json={}).status_code == 404
    assert client.get(API + "/products/1").json()["watch"] is None
    assert client.get(API + "/products?collection=saved").json()["total"] == 0


def test_ist_boundaries_missing_days_and_low(client, cfg):
    from datetime import datetime

    from backend.reports import IST

    with connect(cfg) as db:
        for day, price in [(1, 105), (2, 99), (4, 89), (5, 91)]:
            put(db, "day" + str(day), price=price)
            stamp = int(datetime(2025, 11, day, tzinfo=IST).timestamp() * 1000)
            db.change(
                "observations",
                {"id": db.one("observations", sort=[("id", -1)])["id"]},
                {"at": stamp},
            )
    dates = "?start=2025-11-02&end=2025-11-04"
    series = client.get(API + "/products/1/history" + dates).json()[0]
    assert [p["label"] for p in series["points"]] == ["2025-11-02", "2025-11-04"]
    assert series["low"] == 89 and series["mean"] == 94
    data = client.get(API + "/overview" + dates).json()
    assert data["lows"] == 1 and data["dropCount"] == 1
    assert client.get(API + "/overview?start=2025-04-10&end=2025-02-10").status_code == 422


def test_roles_category_and_safe_export(client, cfg):
    uid = register(client)
    preference = {"category": "Phones", "follow": True}
    assert client.put(API + "/reports/categories", json=preference).status_code == 403
    with connect(cfg) as db:
        db.collection("users").update_many({"id": uid}, {"$set": {"role": "seller"}})
        put(db, "initial", category="Phones", title="=1+1")
        put(db, "paired", "flipkart", category="Phones", price=130)
        put(db, "bad-stock", "flipkart", category="Phones", stock="out", price=50)
    assert client.put(API + "/reports/categories", json=preference).json()["followed"] == ["Phones"]
    assert client.get(API + "/reports").json()["followed"] == ["Phones"]
    assert client.get(API + "/products/1").json()["gap"] is None
    assert client.get(API + "/products/1").json()["best"] == 100
    assert "'=1+1" in client.get(API + "/reports?export=true").text
    assert (
        client.put(API + "/reports/categories", json={**preference, "follow": False}).json()[
            "followed"
        ]
        == []
    )
    assert client.get(API + "/admin").status_code == 403


def test_import_identity_and_validation(client, cfg):
    with connect(cfg) as db:
        put(db, "snapshot")
        with pytest.raises(ValueError):
            put(db, "conflict", variant="Blue 64GB")
        with pytest.raises(ValueError):
            put(db, "negative", price=-1)
        with pytest.raises(ValueError):
            put(db, "unexpected", secret="forbidden")
        assert db.collection("observations").index_information()["listing_1_at_1"]["unique"]
        assert db.collection("listings").index_information()["provider_1_sku_1"]["unique"]
    assert client.get(API + "/products/1").json()["best"] == 100


def test_headers_openapi_and_health(client):
    health = client.get("/api/health")
    assert health.json()["database"] == "ok"
    assert health.headers["x-request-id"]
    assert "frame-ancestors 'none'" in health.headers["content-security-policy"]
    assert API + "/admin/imports/{code}" in client.get("/api/openapi.json").json()["paths"]
    client.headers.pop("x-market")
    assert client.post(API + "/auth/logout", json={}).status_code == 403


def test_mock_smtp_delivery(client, cfg):
    from dataclasses import replace

    register(client)
    configured = replace(
        cfg,
        host="smtp.example.test",
        sender="service@example.test",
        username="local-user",
        password="fixture-only",
    )
    with connect(cfg) as db, patch("backend.worker.smtplib.SMTP_SSL") as smtp:
        assert process(db, configured)
        transport = smtp.return_value.__enter__.return_value
        transport.send_message.assert_called_once()
        assert db.one("jobs")["state"] == "sent"
