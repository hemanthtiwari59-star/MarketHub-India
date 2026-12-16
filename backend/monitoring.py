"""Opt-in local exporter. Neither HTTP handlers nor the worker wait on Docker."""

import json
import os
import time
from contextlib import contextmanager
from logging import Formatter, LogRecord
from logging.handlers import RotatingFileHandler
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from pymongo import timeout

REGISTRY = CollectorRegistry()


def metric(kind, name, help_text, *labels):
    return kind("markethub_" + name, help_text, labels, registry=REGISTRY)


requests = metric(Counter, "requests", "Responses by route and status", "route", "status")
latency = Histogram(
    "markethub_request_seconds",
    "Time to response headers",
    ["route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 20, 30),
    registry=REGISTRY,
)
jobs = metric(Counter, "jobs", "Completed job attempts", "kind", "outcome")
searches = metric(Counter, "store_searches", "Discovery outcomes by store", "store", "outcome")
lookups = metric(Counter, "lookups", "Upstream request attempts", "store", "operation", "outcome")
remote_time = Histogram(
    "markethub_lookup_seconds",
    "Upstream request duration",
    ["store", "operation"],
    buckets=(0.1, 0.5, 1, 2, 3, 5, 10, 15, 20, 30),
    registry=REGISTRY,
)
cache = metric(Counter, "cache", "Redis per-store reads", "result")
heartbeat = metric(Gauge, "snapshot_timestamp_seconds", "Latest exporter snapshot")
healthy = metric(Gauge, "healthy", "Component available at last check", "component")
queue_size = metric(Gauge, "job_count", "Jobs by state", "state")
budget = metric(Gauge, "attempts_remaining", "Local shared attempts remaining")
db_time = metric(Gauge, "mongo_read_seconds", "Duration of last MongoDB budget read")
cpu = metric(Gauge, "host_cpu_percent", "Host CPU percent")
ram = metric(Gauge, "host_memory_percent", "Host memory percent")
disk = metric(Gauge, "host_disk_percent", "Database volume used percent")
dropped = metric(Counter, "log_drops", "Events missed because the log queue was full")
_events = Queue(maxsize=2048)
_logging = Event()
_ALLOWED = {
    "at",
    "event",
    "request",
    "path",
    "method",
    "status",
    "ms",
    "error",
    "kind",
    "outcome",
    "store",
    "operation",
    "id",
    "page",
}


def root():
    return Path(os.getenv("MARKET_OBS_DIR") or Path.home() / ".markethub-monitor").resolve()


def record(event):
    if not _logging.is_set():
        return
    try:
        _events.put_nowait(
            {("route" if k == "path" else k): v for k, v in event.items() if k in _ALLOWED}
        )
    except Full:
        dropped.inc()


def snapshot(app):
    import psutil

    from .db import connect, now

    cfg = app.state.cfg
    worker = app.state.worker
    healthy.labels("worker").set(
        worker.thread.is_alive() and now() - worker.heartbeat < (cfg.poll + 60) * 1000
    )
    healthy.labels("redis").set(app.state.cache.status == "ok")
    try:
        with timeout(2), connect(cfg) as db:
            start = time.monotonic()
            row = db.one("search_budget", {"id": 1})
            db_time.set(time.monotonic() - start)
            budget.set(max(0, cfg.search_limit - row["attempts"]))
            for state in ("pending", "running", "failed"):
                queue_size.labels(state).set(db.count("jobs", {"state": state}))
        healthy.labels("mongo").set(1)
    except Exception:
        healthy.labels("mongo").set(0)
        for item in (
            db_time,
            budget,
            *(queue_size.labels(s) for s in ("pending", "running", "failed")),
        ):
            item.set(float("nan"))
    cpu.set(psutil.cpu_percent())
    ram.set(psutil.virtual_memory().percent)
    disk.set(psutil.disk_usage(str(cfg.home)).percent)
    heartbeat.set_to_current_time()
    return generate_latest(REGISTRY)


def publish(app, folder):
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "snapshot.tmp"
    tmp.write_bytes(snapshot(app))
    tmp.replace(folder / "market.prom")


def export(app, folder, stop):
    handler = None
    next_tick = 0
    try:
        while not stop.is_set() or not _events.empty():
            try:
                if time.monotonic() >= next_tick:
                    next_tick = time.monotonic() + 5
                    if (folder / "logs.on").is_file() and not handler:
                        (folder / "logs").mkdir(parents=True, exist_ok=True)
                        handler = RotatingFileHandler(
                            folder / "logs" / "events.json",
                            maxBytes=4_000_000,
                            backupCount=3,
                            encoding="utf8",
                        )
                        handler.setFormatter(Formatter("%(message)s"))
                        _logging.set()
                    elif not (folder / "logs.on").is_file():
                        _logging.clear()
                    elif handler:
                        _logging.set()
                    if (folder / "metrics.on").is_file():
                        publish(app, folder / "metrics")
                event = _events.get(timeout=0.25)
                if handler:
                    handler.emit(LogRecord("market", 20, "", 0, json.dumps(event), (), None))
            except Empty:
                continue
            except Exception as exc:
                if stop.is_set():
                    break
                print("Monitoring export unavailable", type(exc).__name__, flush=True)
                stop.wait(2)
    finally:
        _logging.clear()
        if handler:
            handler.close()


@contextmanager
def monitor(app):
    # Only configured application instances export. Unit tests use isolated settings.
    folder = root()
    if not app.state.cfg.namespace or not folder.exists():
        yield
        return
    stop = Event()
    thread = Thread(target=export, args=(app, folder, stop), name="market-monitor", daemon=True)
    thread.start()
    try:
        yield
    finally:
        _logging.clear()
        stop.set()
        thread.join(4)
