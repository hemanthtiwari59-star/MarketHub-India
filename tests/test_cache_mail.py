"""Isolated service tests. No real recipients, API credits or production data."""

import asyncio
import json
import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend import mail_setup, search1api
from backend.app import create_app
from backend.cache import DiscoveryCache
from backend.config import Settings
from backend.db import connect, now
from backend.providers import ingest
from backend.worker import process

MAIL = dict(
    host="smtp.example.test", sender="shop@example.test", username="shop", password="fixture-only"
)
HEAD = {"x-market": "1"}
API = "/api/v1"


def register(client):
    reply = client.post(
        API + "/auth/register",
        json=dict(name="Reader", email="reader@example.test", password="random-fixture-only"),
    )
    assert reply.status_code == 201
    return reply.json()["id"]


def test_redis_transport(tmp_path):
    """Test the actual redis-py client against a small RESP test double."""
    pytest.importorskip("redis.asyncio")

    async def scenario():
        saved = {}

        async def server(reader, writer):
            try:
                while line := await reader.readline():
                    parts = []
                    for _ in range(int(line[1:])):
                        size = int((await reader.readline())[1:])
                        parts.append((await reader.readexactly(size + 2))[:-2].decode())
                    command, *args = parts
                    if command == "MGET":
                        output = f"*{len(args)}\r\n"
                        for k in args:
                            value = saved.get(k)
                            output += "$-1\r\n" if not value else f"${len(value)}\r\n{value}\r\n"
                    elif command == "SET":
                        key, value, mode, ttl = args
                        assert mode == "PX" and 0 < int(ttl) <= 60000
                        saved[key] = value
                        output = "+OK\r\n"
                    else:
                        output = "+PONG\r\n" if command == "PING" else "+OK\r\n"
                    writer.write(output.encode())
                    await writer.drain()
            finally:
                writer.close()

        async with await asyncio.start_server(server, "127.0.0.1", 0) as service:
            port = service.sockets[0].getsockname()[1]
            cfg = Settings(tmp_path, demo=False, redis_url=f"redis://127.0.0.1:{port}/0")
            cache = DiscoveryCache(cfg.redis_url)
            from backend.db import initialize

            initialize(cfg)
            with connect(cfg) as db:
                await cache.start(db)
            assert cache.status == "ok"
            pair = ("unavailable", now() + 60000)
            await cache.publish("hash", {"amazon": pair})
            assert await cache.read("hash", ["amazon", "flipkart"]) == {"amazon": pair}
            assert cache.hits == 1
            await cache.close()

    asyncio.run(scenario())


def test_fast_path_and_outage(tmp_path, monkeypatch):
    cfg = Settings(tmp_path, demo=False, search_key="fixture")
    calls = []
    data = {}

    class Fake:
        async def mget(self, keys):
            return [data.get(key) for key in keys]

        def pipeline(self, transaction):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def set(self, key, value, px):
            data[key] = value

        async def execute(self):
            return True

        async def aclose(self):
            pass

    async def lookup(code, q, key):
        calls.append(code)
        return dict(success=True, platform=code, endpoint="search", data={"items": []})

    monkeypatch.setattr(search1api, "search", lookup)
    app = create_app(cfg, False)
    with TestClient(app, headers=HEAD) as client, connect(cfg) as db:
        register(client)
        db.collection("discovery_config").update_many({}, {"$set": {"enabled": 1}})
        cache = app.state.cache
        cache.client = Fake()

        def search():
            return client.post(API + "/discovery", json={"q": "phone 15"})

        assert search().json()["stores"] == {"amazon": "empty", "flipkart": "empty"}
        assert len(data) == 2 and len(calls) == 2
        assert all("phone" not in k for k in data)
        db.collection("providers").update_many({"code": "amazon"}, {"$set": {"enabled": 0}})
        with patch("backend.discovery.claim", side_effect=AssertionError):
            assert search().json()["stores"]["amazon"] == "paused"
        assert client.get("/api/health").json()["redis_hits"] == 2
        db.collection("providers").update_many({}, {"$set": {"enabled": 1}})
        data.pop(next(iter(data)))
        assert search().is_success and len(data) == 2
        data.update({k: "cached|1" for k in data})
        assert search().json()["stores"]["amazon"] == "empty"
        with patch.object(cache.client, "mget", side_effect=OSError):
            assert search().is_success and cache.status == "fallback"
        assert len(calls) == 2
        assert db.one("search_budget")["attempts"] == 2
        db.collection("discovery_config").update_many({}, {"$set": {"enabled": 0}})
        assert search().status_code == 409


@pytest.mark.parametrize("security,opt_in", [("ssl", True), ("starttls", True), ("ssl", False)])
def test_actual_alert_path(tmp_path, security, opt_in):
    cfg = Settings(
        tmp_path, demo=False, **MAIL, smtp_security=security, port=465 if security == "ssl" else 587
    )
    with TestClient(create_app(cfg, False), headers=HEAD) as c, connect(cfg) as db:
        register(c)
        profile = dict(name="Reader", mail=True)
        assert c.put(API + "/profile", json=profile).status_code == 409
        driver = "SMTP_SSL" if security == "ssl" else "SMTP"
        with patch("backend.worker.smtplib." + driver) as smtp:
            transport = smtp.return_value.__enter__.return_value
            assert process(db, cfg)
            token = (
                transport.send_message.call_args.args[0]
                .get_content()
                .split("#/verify/")[1]
                .splitlines()[0]
            )
            assert c.post(API + "/auth/verify", json={"token": token}).is_success
            assert c.put(API + "/profile", json=profile).is_success

            def observe(amount):
                item = dict(sku="abc", title="Headset", price=amount, stock="in")
                ingest(db, "amazon", str(amount), json.dumps([item]))

            observe(100)
            assert c.put(
                API + "/watches/1", json={"tracking": True, "target": 80, "low": True}
            ).is_success
            import time

            time.sleep(0.005)
            observe(75)
            if not opt_in:
                assert c.put(API + "/profile", json=dict(name="Reader", mail=False)).is_success
            assert process(db, cfg)
            assert len(c.get(API + "/notifications").json()) == 1
            assert transport.send_message.call_count == 1 + int(opt_in)
            if opt_in:
                msg = transport.send_message.call_args.args[0]
                assert "Target reached" in msg.get_content() and "#/product/1" in msg.get_content()
                assert msg["To"] == "reader@example.test"
            if security == "starttls":
                assert [m[0] for m in transport.method_calls][:3] == [
                    "starttls",
                    "login",
                    "send_message",
                ]


def test_sender_failure_preserves_original(tmp_path):
    folder = tmp_path / "imports"
    folder.mkdir()
    path = folder / "sender.dpapi"
    path.write_bytes(b"original")
    with patch("backend.mail_setup.smtp_session", side_effect=OSError), pytest.raises(OSError):
        mail_setup.configure(tmp_path, MAIL)
    assert path.read_bytes() == b"original"
    assert "fixture-only" not in repr(Settings(tmp_path, **MAIL))


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_protected_sender(tmp_path):
    with patch("backend.mail_setup.smtp_session"):
        mail_setup.configure(tmp_path, MAIL)
    assert b"fixture-only" not in (tmp_path / "imports" / "sender.dpapi").read_bytes()
    assert mail_setup.saved_mail(tmp_path) == MAIL


TEST_EMAIL = API + "/admin/test-email"


def test_admin_sample_permissions_and_validation(tmp_path):
    cfg = Settings(tmp_path, demo=False, **MAIL)
    with TestClient(create_app(cfg, False), headers=HEAD) as c, connect(cfg) as db:
        assert c.post(TEST_EMAIL, json={"confirm": True}).status_code == 401
        register(c)
        for role in ("buyer", "seller", "analyst"):
            db.collection("users").update_many({}, {"$set": {"role": role}})
            assert c.post(TEST_EMAIL, json={"confirm": True}).status_code == 403
        db.collection("users").update_many({}, {"$set": {"role": "admin"}})
        assert c.post(TEST_EMAIL, json={"confirm": True}).status_code == 409
        db.collection("users").update_many({}, {"$set": {"verified": 1}})
        for body in ({}, {"confirm": False}, {"confirm": True, "email": "other@example.test"}):
            assert c.post(TEST_EMAIL, json=body).status_code == 422
        assert not db.one("jobs", {"kind": "test_email"})
    with TestClient(create_app(Settings(tmp_path, demo=False), False), headers=HEAD) as c:
        c.post(
            API + "/auth/login",
            json=dict(email="reader@example.test", password="random-fixture-only"),
        )
        assert c.post(TEST_EMAIL, json={"confirm": True}).status_code == 409


def test_admin_sample_delivery_and_isolation(tmp_path):
    cfg = Settings(tmp_path, demo=False, search_key="offline", **MAIL)
    with TestClient(create_app(cfg, False), headers=HEAD) as c, connect(cfg) as db:
        register(c)
        db.collection("users").update_many({}, {"$set": {"role": "admin", "verified": 1}})
        assert process(db, cfg)  # Already verified. Discard the registration job.
        tables = (
            "products",
            "listings",
            "observations",
            "watches",
            "notifications",
            "tokens",
            "search_budget",
            "discovery_cache",
            "search_targets",
            "discovery_usage",
            "users",
        )

        def snapshot():
            return {t: list(db.rows(t)) for t in tables}

        before = snapshot()
        job = c.post(TEST_EMAIL, json={"confirm": True})
        assert job.status_code == 202 and job.json()["state"] == "pending"
        assert c.post(TEST_EMAIL, json={"confirm": True}).status_code == 409
        with patch("backend.worker.smtplib.SMTP_SSL") as smtp:
            assert process(db, cfg)
            send = smtp.return_value.__enter__.return_value.send_message
            send.assert_called_once()
            mail = send.call_args.args[0]
            assert mail["To"] == "reader@example.test" and "[Test]" in mail["Subject"]
            assert all(
                s in mail.get_content() for s in ["₹18,990", "₹14,999", "21.0%", "fictional"]
            )
            assert "reset/" not in mail.get_content()
        assert snapshot() == before
        assert c.get(API + "/admin").json()["last_test"]["state"] == "sent"
        assert c.post(TEST_EMAIL, json={"confirm": True}).status_code == 429
        db.collection("jobs").update_many({"kind": "test_email"}, {"$set": {"updated": 0}})
        assert c.post(TEST_EMAIL, json={"confirm": True}).status_code == 202
        db.collection("users").update_many({}, {"$set": {"role": "buyer"}})
        with patch("backend.worker.smtp_session") as session:
            assert process(db, cfg)
            session.assert_not_called()
        assert db.one("jobs", sort=[("id", -1)])["state"] == "cancelled"


def test_failed_sample_is_not_a_generic_retry(tmp_path):
    cfg = Settings(tmp_path, demo=False, **MAIL)
    with TestClient(create_app(cfg, False), headers=HEAD) as c, connect(cfg) as db:
        register(c)
        db.collection("users").update_many({}, {"$set": {"role": "admin", "verified": 1}})
        assert process(db, cfg)
        jid = c.post(TEST_EMAIL, json={"confirm": True}).json()["id"]
        with patch("backend.worker.smtp_session", side_effect=TimeoutError):
            for attempt in range(1, 5):
                db.collection("jobs").update_many({"id": jid}, {"$set": {"due": 0}})
                assert process(db, cfg)
                test = c.get(API + "/admin").json()["last_test"]
                assert test["state"] == ("pending" if attempt < 4 else "failed")
                assert test["attempts"] == attempt
        assert c.post(f"{API}/admin/jobs/{jid}/retry", json={}).status_code == 409
