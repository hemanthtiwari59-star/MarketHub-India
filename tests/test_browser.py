"""Start a real loopback test server and use an isolated browser and database."""

import os
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from backend.app import create_app
from backend.config import Settings
from backend.db import connect
from backend.providers import ingest


@pytest.fixture
def live(tmp_path, request, monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    if getattr(request, "param", None) == "email":

        @contextmanager
        def local_sender(_cfg):
            class Mailbox:
                def send_message(self, message):
                    if "[Test]" in message["Subject"]:
                        (tmp_path / "sample.eml").write_bytes(message.as_bytes())

            yield Mailbox()

        monkeypatch.setattr("backend.worker.smtp_session", local_sender)
        cfg = Settings(
            tmp_path,
            origin=origin,
            poll=1,
            demo=False,
            host="smtp.example.test",
            username="local",
            password="fixture-only",
            sender="shop@example.test",
        )
    elif getattr(request, "param", None) == "discovery":

        def phone(code, price):
            return dict(
                id="TEST000001" if code == "amazon" else "TEST1234",
                url=(
                    "https://www.amazon.in/dp/TEST000001"
                    if code == "amazon"
                    else "https://www.flipkart.com/test/p/itm123?pid=TEST1234"
                ),
                image=(
                    "https://m.media-amazon.com/images/I/test.jpg"
                    if code == "amazon"
                    else "https://rukmini1.flixcart.com/image/test.jpg"
                ),
                title=(
                    "Apple iPhone 15 Black 128GB"
                    if code == "amazon"
                    else "Apple iPhone 15 (128 GB, Black)"
                ),
                price=dict(currency="INR", amount=price),
            )

        async def offline_search(code, q, key):
            return dict(
                success=True,
                platform=code,
                endpoint="search",
                data={"items": [phone(code, 50000 if code == "amazon" else 49000)]},
            )

        async def offline_detail(target, key, transport=None):
            code = target["provider"]
            return dict(
                success=True,
                platform=code,
                endpoint="product",
                data={"product": phone(code, 47000 if code == "amazon" else 49000)},
            )

        monkeypatch.setattr("backend.search1api.search", offline_search)
        monkeypatch.setattr("backend.search1api.fetch", offline_detail)
        cfg = Settings(tmp_path, origin=origin, poll=1, demo=False, search_key="fixture-key")
    elif getattr(request, "param", None) == "search1api":

        async def offline(target, key, transport=None):
            assert key == "fixture-key"
            return dict(
                success=True,
                platform=target["provider"],
                endpoint="product",
                data=dict(
                    product=dict(
                        id=target["sku"],
                        url=target["link"],
                        title="Synthetic test listing",
                        availability="in_stock",
                        price=dict(currency="INR", amount=100),
                    )
                ),
            )

        monkeypatch.setattr("backend.search1api.fetch", offline)
        cfg = Settings(tmp_path, origin=origin, poll=1, demo=False, search_key="fixture-key")
    else:
        cfg = Settings(tmp_path, origin=origin, poll=1)
    server = uvicorn.Server(
        uvicorn.Config(create_app(cfg), host="127.0.0.1", port=port, access_log=False, ws="none")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(150):
            if server.started:
                break
            time.sleep(0.1)
        assert server.started
        with sync_playwright() as p:
            channel = os.getenv("BROWSER_CHANNEL")
            if not channel and not Path(p.chromium.executable_path).exists():
                if Path("C:/Program Files/Google/Chrome/Application/chrome.exe").is_file():
                    channel = "chrome"
            browser = p.chromium.launch(channel=channel or None, headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 850})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(8000)
            yield page, origin, cfg
            assert not errors, errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(15)


def test_buyer_journey(live):
    page, origin, cfg = live
    page.goto(origin)
    page.get_by_role("heading", name="Market overview").wait_for()
    page.locator(".graph").hover()
    page.locator(".tooltip").wait_for()
    page.goto(origin + "/#/register")
    page.get_by_label("Name", exact=True).fill("Test Reader")
    page.get_by_label("Email address").fill("flow@example.test")
    page.get_by_label("Password", exact=True).fill("local-test-only-1234")
    page.get_by_role("button", name="Create your account").click()
    page.get_by_role("heading", name="My dashboard").wait_for()
    search = page.get_by_role("searchbox")
    search.fill("Auralis Studio")
    search.press("Enter")
    page.get_by_role("link", name="View details").click()
    page.get_by_role("button", name="Add to wishlist").click()
    page.get_by_role("button", name="Remove from wishlist").wait_for()
    page.get_by_label("Target price", exact=False).fill("15000")
    page.get_by_role("button", name="Track product", exact=True).click()
    page.get_by_text("Update tracking", exact=True).wait_for()
    with connect(cfg) as db:
        ingest(
            db,
            "amazon",
            "flow-test",
            '[{"sku":"DEMO-1","title":"Auralis Studio Pro","shared_id":"fixture-1","model":"Auralis Studio Pro","brand":"Auralis","variant":"Graphite","price":14999,"stock":"in"}]',
        )
    page.goto(origin + "/#/inbox")
    page.get_by_text("Target reached", exact=False).wait_for()
    page.get_by_role("button", name="Mark read", exact=True).click()
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("button", name="Open menu").click()
    page.get_by_role("link", name="Wishlist").click()
    page.locator("article").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")

    page.get_by_role("link", name="Manage").click()
    page.get_by_role("button", name="Stop tracking").click()
    page.get_by_role("dialog").get_by_role("button", name="Stop tracking").click()
    page.get_by_role("button", name="Track product", exact=True).wait_for()


def signup(page, origin, identity):
    page.goto(origin + "/#/register")
    page.get_by_label("Name", exact=True).fill(identity)
    page.get_by_label("Email address").fill(identity + "@example.test")
    page.get_by_label("Password", exact=True).fill("local-test-only-1234")
    page.get_by_role("button", name="Create your account").click()
    page.get_by_role("heading", name="My dashboard").wait_for()


@pytest.mark.parametrize("live", ["email"], indirect=True)
def test_admin_email_button(live):
    page, origin, cfg = live
    signup(page, origin, "operator")
    with connect(cfg) as db:
        db.collection("users").update_many({}, {"$set": {"role": "admin", "verified": 1}})
    page.reload()
    page.get_by_role("link", name="Administration").click()
    button = page.get_by_role("button", name="Test Email Notification")
    button.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("operator@example.test", exact=False).wait_for()
    dialog.get_by_role("button", name="Cancel").click()
    with connect(cfg) as db:
        assert not db.one("jobs", {"kind": "test_email"})
    page.set_viewport_size({"width": 360, "height": 820})
    button.click()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    with page.expect_response(lambda r: r.url.endswith("/admin/test-email")) as result:
        dialog.get_by_role("button", name="Send test email").click()
    assert result.value.status == 202
    page.get_by_text("The mail server accepted the sample.", exact=False).wait_for(timeout=15000)
    assert (cfg.home / "sample.eml").is_file()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")


@pytest.mark.parametrize("live", ["discovery"], indirect=True)
def test_buyer_discovery(live):
    page, origin, cfg = live
    signup(page, origin, "owner")
    with connect(cfg) as db:
        db.collection("users").update_many({}, {"$set": {"role": "admin"}})
    page.reload()
    page.get_by_role("link", name="Administration").click()
    page.get_by_role("button", name="Search1API").click()
    page.get_by_role("button", name="Enable buyer search").click()
    page.get_by_role("dialog").get_by_role("button", name="Enable search").click()
    page.get_by_role("button", name="Pause buyer search").wait_for()
    buyer = page.context.browser.new_page()
    buyer.set_default_timeout(12000)
    buyer.route("https://m.media-amazon.com/**", lambda r: r.fulfill(status=404, body=""))
    buyer.route(
        "https://rukmini1.flixcart.com/**",
        lambda r: r.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="64" height="128"><rect width="64" height="128"/></svg>',
        ),
    )
    signup(buyer, origin, "shopper")
    assert buyer.get_by_role("link", name="Administration").count() == 0
    buyer.get_by_role("searchbox").fill("iphone 15 128gb black")
    buyer.get_by_role("searchbox").press("Enter")
    buyer.wait_for_function("""() => document.querySelector('article img')?.naturalWidth===64""")
    assert buyer.locator("article img").first.evaluate("img=>img.getBoundingClientRect().height>50")
    buyer.get_by_role("link", name="View details").click()
    buyer.get_by_role("heading", name="Marketplace comparison").wait_for()
    buyer.wait_for_function("""() => document.querySelector('.columns img')?.naturalWidth===64""")
    assert buyer.get_by_role("link", name="Open listing").count() == 2
    buyer.get_by_label("Target price").fill("48000")
    buyer.get_by_role("button", name="Track product", exact=True).click()
    buyer.get_by_role("button", name="Stop tracking").wait_for()
    for _ in range(100):
        with connect(cfg) as db:
            if db.count("observations") == 4:
                break
        time.sleep(0.1)
    with connect(cfg) as db:
        assert db.count("observations") == 4, [
            (r["provider"], r["error"]) for r in db.rows("search_targets")
        ]
        assert db.count("notifications") == 1
    buyer.goto(origin + "/#/inbox")
    buyer.get_by_text("Target reached", exact=False).first.wait_for()
    buyer.set_viewport_size({"width": 390, "height": 844})
    buyer.get_by_role("searchbox").fill("iphone 15 128 gb black")
    buyer.get_by_role("searchbox").press("Enter")
    buyer.get_by_text("Saved results", exact=False).first.wait_for()
    buyer.get_by_role("link", name="View details").wait_for()
    assert buyer.evaluate("document.documentElement.scrollWidth<=innerWidth")
    with connect(cfg) as db:
        assert db.one("search_budget")["attempts"] == 4
    buyer.close()


@pytest.mark.parametrize("live", ["search1api"], indirect=True)
def test_search_admin(live):
    page, origin, cfg = live
    signup(page, origin, "sourceadmin")
    with connect(cfg) as db:
        db.collection("users").update_many({}, {"$set": {"role": "admin"}})
    page.reload()
    page.get_by_role("link", name="Administration").click()
    page.get_by_role("button", name="Search1API").click()
    page.get_by_label("Amazon India ASIN").fill("TEST000001")
    page.get_by_label("Flipkart product URL").fill(
        "https://www.flipkart.com/test/p/itm123?pid=TEST1234"
    )
    page.get_by_label("Match the same variant").check()
    for label, value in [
        ("Verified shared ID", "TESTID"),
        ("Brand", "Brand"),
        ("Model", "M"),
        ("Exact variant", "Red"),
    ]:
        page.get_by_label(label, exact=True).fill(value)
    page.get_by_label("I have permission").check()
    page.get_by_role("button", name="Schedule checks").click()
    page.get_by_role("button", name="Pause listing").first.wait_for()
    for _ in range(60):
        with connect(cfg) as db:
            if db.count("observations") == 2:
                break
        time.sleep(0.1)
    page.get_by_role("button", name="Refresh").click()
    page.get_by_text("88 of 90 local requests left").wait_for()
    page.get_by_role("button", name="Pause listing").first.click()
    page.get_by_role("button", name="Resume listing").wait_for()
    page.set_viewport_size({"width": 360, "height": 820})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.goto(origin + "/#/product/1")
    page.get_by_role("heading", name="Marketplace comparison").wait_for()
    assert page.get_by_role("link", name="Open listing").count() == 2


def test_operator_and_reports(live):
    page, origin, cfg = live
    signup(page, origin, "operator")
    with connect(cfg) as db:
        db.collection("users").update_many(
            {"email": "operator@example.test"}, {"$set": {"role": "admin"}}
        )
    page.reload()
    page.get_by_role("link", name="Administration").click()
    page.get_by_label("CSV or JSON", exact=False).set_input_files(
        str(Path("fixtures/demo-drop.csv").resolve())
    )
    page.get_by_role("checkbox").check()
    page.get_by_role("button", name="Import snapshot").click()
    page.get_by_text("1 observation added").wait_for()
    page.get_by_role("button", name="Pause intake").first.click()
    page.get_by_role("dialog").get_by_role("button", name="Confirm").click()
    page.get_by_role("button", name="Resume intake").wait_for()
    member = page.context.browser.new_page()
    member.set_default_timeout(9000)
    errors = []
    member.on("pageerror", lambda exc: errors.append(str(exc)))
    signup(member, origin, "merchant")
    for role, heading in [("seller", "Seller dashboard"), ("analyst", "Market analytics")]:
        page.get_by_role("button", name="Refresh").click()
        page.get_by_role("button", name="Users", exact=True).click()
        with page.expect_response(
            lambda r: "/admin/users/" in r.url and r.request.method == "PUT"
        ) as updated:
            page.get_by_label("Role for merchant@example.test").select_option(role)
            page.get_by_role("dialog").get_by_role("button", name="Confirm").click()
        assert updated.value.status == 200
        member.goto(origin + "/#/login")
        member.get_by_label("Email address").fill("merchant@example.test")
        member.get_by_label("Password", exact=True).fill("local-test-only-1234")
        member.get_by_role("button", name="Sign in").click()
        member.get_by_role(
            "link", name="Seller analytics" if role == "seller" else "Analytics", exact=True
        ).click()
        member.get_by_role("heading", name=heading).wait_for()
        if role == "seller":
            member.get_by_label("Category", exact=True).select_option("Headphones")
            member.get_by_role("button", name="Follow category", exact=True).click()
            member.get_by_role("button", name="Unfollow category", exact=True).wait_for()
        else:
            member.get_by_role("button", name="Headphones").click()
        member.get_by_label("Store", exact=True).select_option("amazon")
        member.locator("tbody").get_by_text("Auralis Studio Pro").wait_for()
        with member.expect_download() as info:
            member.get_by_role("link", name="Export CSV").click()
        output = info.value.path().read_text(encoding="utf-8-sig")
        assert "SIMULATED DEMO" in output and "14999" in output and "flipkart" not in output
        member.goto(origin + "/#/admin")
        member.get_by_text("Access restricted").wait_for()
    assert not errors, errors
    member.close()


def test_discovery_filters_and_layout(live):
    page, origin, _ = live
    page.goto(origin + "/#/discover")
    page.get_by_role("button", name="Filters", exact=True).click()
    page.get_by_label("category", exact=True).select_option("Phones")
    page.get_by_label("Maximum price").fill("31000")
    with page.expect_response(
        lambda r: "/products?" in r.url and "maximum=31000" in r.url
    ) as filtered:
        page.get_by_role("button", name="Apply").click()
    assert filtered.value.json()["total"] == 1
    page.get_by_text("Blue · 128 GB · 8 GB").wait_for()
    assert page.locator("article").count() == 1
    page.get_by_role("link", name="View details").click()
    page.get_by_role("heading", name="Marketplace comparison").wait_for()
    page.get_by_label("Group history").select_option("week")
    page.locator(".graph").wait_for()
    for width in (360, 390, 768, 1024, 1366):
        page.set_viewport_size({"width": width, "height": 850})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
    page.get_by_role("searchbox").fill("no-such-fixture")
    page.get_by_role("searchbox").press("Enter")
    page.get_by_text("No matching products.", exact=False).wait_for()


def test_chart_date_ranges_and_one_observation(live):
    from datetime import datetime, timedelta

    from backend.reports import IST

    page, origin, cfg = live
    page.goto(origin + "/#/product/1")
    page.locator(".graph").wait_for()
    for days in (7, 30, 90, 365):
        with page.expect_response(lambda r: "/products/1/history?" in r.url) as response:
            page.get_by_label("Date range").select_option(str(days))
        assert len(response.value.json()[0]["points"]) == min(days, 30)
        page.locator('.graph svg path[stroke-width="2.6"]').first.wait_for()
        assert page.locator(".ticks span").count() == 5
    page.get_by_label("Date range").select_option("custom")
    today = datetime.now(IST).date()
    page.get_by_label("start", exact=True).fill(str(today))
    page.get_by_text("Only one price point", exact=False).wait_for()
    assert page.locator(".graph circle").count() == 2
    page.get_by_label("end", exact=True).fill(str(today - timedelta(days=60)))
    page.get_by_text("Choose dates in order", exact=False).wait_for()
    page.get_by_label("start", exact=True).fill(str(today - timedelta(days=62)))
    page.get_by_text("No prices recorded", exact=False).wait_for()
    page.get_by_label("Date range").select_option("7")
    page.get_by_label("Group history").select_option("month")
    page.locator(".graph").wait_for()
    page.set_viewport_size({"width": 360, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
