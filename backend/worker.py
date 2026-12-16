"""One bounded worker for the single-host deployment."""

import secrets
import smtplib
import ssl
from contextlib import contextmanager
from email.message import EmailMessage
from threading import Event, Thread

from pymongo import ReturnDocument

from .auth import digest
from .db import atomic, audit, connect, log, now, queue
from .monitoring import jobs
from .providers import ADAPTERS, ingest
from .search1api import poll_product


@contextmanager
def smtp_session(cfg):
    tls = ssl.create_default_context()
    starttls = cfg.smtp_security == "starttls"
    client = (
        smtplib.SMTP(cfg.host, cfg.port, timeout=10)
        if starttls
        else smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=10, context=tls)
    )
    with client as smtp:
        if starttls:
            smtp.starttls(context=tls)
        smtp.login(cfg.username, cfg.password)
        yield smtp


def deliver(db, cfg, job):
    account = db.one("users", {"id": job["user_id"], "active": 1})
    if not account:
        return "cancelled"
    kind = job["kind"]
    if kind == "test_email":
        if account["role"] != "admin" or not account["verified"] or not cfg.host:
            return "cancelled"
        subject = "[Test] Simulated price drop"
        body = (
            "This is a test you requested in MarketHub Administration.\n\n"
            "Auralis Studio Pro · Graphite (fictional example)\n"
            "Previous price: ₹18,990\n"
            "Simulated price: ₹14,999\n"
            "Target: ₹15,000 · Target reached\n"
            "Price drop: ₹3,991 (21.0%)\n\n"
            "No live price, watch or notification was changed. No action is required."
        )
    elif kind == "alert":
        if not account["mail"] or not account["verified"]:
            return "cancelled"
        row = db.one("notifications", {"id": job["notice"]})
        body = row["message"] + "\n" + cfg.origin + "/#/product/" + str(row["product"])
        subject = "Price update"
    elif kind in ("verify", "reset"):
        if kind == "verify" and account["verified"]:
            return "cancelled"
        token = secrets.token_urlsafe(32)
        db.change(
            "tokens",
            {"user_id": account["id"], "kind": kind},
            {"digest": digest(token), "expires": now() + 1_800_000},
            upsert=True,
        )
        subject = "Reset your password" if kind == "reset" else "Verify your email"
        body = (
            f"{subject} within 30 minutes.\n{cfg.origin}/#/{kind}/{token}\nIgnore if unrequested."
        )
    else:
        raise ValueError("Unknown email job")
    if cfg.demo:
        subject = "[Demo] " + subject
    if not cfg.host:
        target = cfg.folder / "outbox" / f"{job['id']}-{kind}.txt"
        target.write_text(account["email"] + "\n" + subject + "\n" + body, encoding="utf-8")
        return "preview"
    mail = EmailMessage()
    mail["Subject"], mail["To"], mail["From"] = (
        "MarketHub · " + subject,
        account["email"],
        cfg.sender,
    )
    mail["Message-ID"] = f"<{job['key'].replace(':','-')}@{cfg.sender.split('@')[-1]}>"
    mail.set_content(body)
    with smtp_session(cfg) as smtp:
        smtp.send_message(mail)
    return "sent"


def file_for(cfg, provider):
    return cfg.folder / "inbox" / (provider + ".json")


def read_feed(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 500_000:
        raise ValueError("Invalid snapshot file")
    return path.read_text(encoding="utf-8")


def schedule(db, cfg):
    stamp = now()
    with atomic(db):
        db.remove("sessions", {"expires": {"$lte": stamp}})
        db.remove("tokens", {"expires": {"$lte": stamp}})
        db.remove("audit", {"at": {"$lt": stamp - 90 * 86_400_000}})
        for code in ADAPTERS:
            due = db.change(
                "providers",
                {"code": code, "enabled": 1, "next_scan": {"$lte": stamp}},
                {"next_scan": stamp + cfg.interval * 1000},
            )
            if not due:
                continue
            path = file_for(cfg, code)
            if path.exists():
                # Atomic replacement is the feed publisher's contract.
                stat = path.stat()
                key = f"feed:{code}:{stat.st_mtime_ns}:{stat.st_size}"
                queue(db, "feed", key, provider=code)
    if not cfg.host:
        for path in (cfg.folder / "outbox").glob("*.txt"):
            if path.stat().st_mtime < stamp / 1000 - 86400:
                path.unlink(missing_ok=True)


def process(db, cfg):
    stamp = now()
    job = db.collection("jobs").find_one_and_update(
        {"state": "pending", "due": {"$lte": stamp}},
        {"$inc": {"attempts": 1}, "$set": {"state": "running", "updated": stamp}},
        sort=[("due", 1), ("id", 1)],
        return_document=ReturnDocument.AFTER,
    )
    if not job:
        return False
    due, error = stamp, None
    try:
        if job["kind"] == "feed":
            code = job["provider"]
            path = file_for(cfg, code)
            content = read_feed(path)
            stat = path.stat()
            if job["key"] != f"feed:{code}:{stat.st_mtime_ns}:{stat.st_size}":
                state = "superseded"
            else:
                ingest(db, code, job["key"], content)
                state = "done"
        else:
            state = deliver(db, cfg, job)
    except Exception as exc:
        error = type(exc).__name__
        state = "failed" if job["attempts"] >= 4 or isinstance(exc, ValueError) else "pending"
        due = now() + 5000 * 2 ** (job["attempts"] - 1)
        audit(db, "job.error", f"{job['id']} {job['provider'] or job['kind']} {error}")
        log("job.error", id=job["id"], error=error)
    db.change("jobs", {"id": job["id"]}, dict(state=state, due=due, updated=now(), error=error))
    jobs.labels(job["kind"], state).inc()
    log("job.result", kind=job["kind"], outcome=state, id=job["id"])
    return True


class Worker:
    def __init__(self, cfg):
        self.cfg, self.stop, self.heartbeat = cfg, Event(), 0
        self.thread = Thread(target=self.run, name="market-worker", daemon=True)
        self.search_blocked = None

    def run(self):
        with connect(self.cfg) as db:
            db.collection("jobs").update_many(
                {"state": "running"},
                [{"$set": {"state": {"$cond": [{"$gte": ["$attempts", 4]}, "failed", "pending"]}}}],
            )
            while not self.stop.is_set():
                try:
                    schedule(db, self.cfg)
                    self.heartbeat = now()
                    for _ in range(10):
                        if self.stop.is_set() or not process(db, self.cfg):
                            break
                    if self.cfg.search_key and not self.search_blocked and not self.stop.is_set():
                        self.search_blocked = poll_product(db, self.cfg)
                        self.heartbeat = now()
                except Exception as exc:
                    log("worker.error", error=type(exc).__name__)
                self.stop.wait(self.cfg.poll)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=30)
