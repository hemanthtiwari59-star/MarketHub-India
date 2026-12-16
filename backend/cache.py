"""Short-lived discovery outcomes only. MongoDB owns prices, permissions and budgets."""

import asyncio
import time

from .db import log, now
from .monitoring import cache

LIFETIMES = {"cached": 21_600_000, "empty": 900_000, "unavailable": 60_000}


class DiscoveryCache:
    def __init__(self, url):
        self.client = None
        self.status = "off"
        self.retry_at = 0
        self.hits = 0
        self.prefix = ""
        if url:
            try:
                from redis.asyncio import Redis

                self.client = Redis.from_url(
                    url,
                    decode_responses=True,
                    socket_timeout=0.25,
                    socket_connect_timeout=0.25,
                    max_connections=6,
                )
                self.status = "pending"
            except ImportError:
                self.status = "missing-client"
                log("redis.missing-client")
            except (TypeError, ValueError):
                raise ValueError("Invalid REDIS_URL") from None

    async def _run(self, operation):
        if self.client is None or time.monotonic() < self.retry_at:
            return None
        try:
            result = await asyncio.wait_for(operation(), timeout=0.5)
        except Exception as exc:
            # A remote cache error must never turn a committed discovery into a failed request.
            self.status = "fallback"
            self.retry_at = time.monotonic() + 15
            log("redis.fallback", error=type(exc).__name__)
            return None
        self.status = "ok"
        return result

    async def start(self, db):
        if self.client is None:
            return
        identity = db.one("cache_identity", {"id": 1})["namespace"]
        self.prefix = f"mh:discovery:v1:{identity}:"
        await self._run(lambda: self.client.ping())

    async def close(self):
        if self.client is not None:
            await self.client.aclose()

    async def read(self, key, stores):
        keys = [self.prefix + key + ":" + code for code in stores]
        values = await self._run(lambda: self.client.mget(keys))
        result = {}
        stamp = now()
        for code, value in zip(stores, values or []):
            if not isinstance(value, str) or len(value) > 40:
                continue
            outcome, _, raw = value.partition("|")
            if outcome in LIFETIMES and raw.isascii() and raw.isdecimal():
                expires = int(raw)
                if 0 < expires - stamp <= LIFETIMES[outcome]:
                    result[code] = (outcome, expires)
        if values is not None:
            cache.labels("hit").inc(len(result))
            cache.labels("miss").inc(len(keys) - len(result))
        self.hits += len(result)
        return result

    async def publish(self, key, entries):
        if not entries:
            return

        async def write():
            async with self.client.pipeline(transaction=False) as pipe:
                for code, (outcome, expires) in entries.items():
                    remaining = expires - now()
                    if remaining > 0 and outcome in LIFETIMES:
                        pipe.set(
                            self.prefix + key + ":" + code, f"{outcome}|{expires}", px=remaining
                        )
                return await pipe.execute()

        await self._run(write)
