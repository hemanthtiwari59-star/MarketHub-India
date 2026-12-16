import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    home: Path
    demo: bool = True
    production: bool = False
    origin: str = "http://127.0.0.1:8000"
    poll: int = 5
    interval: int = 60
    host: str = ""
    port: int = 465
    username: str = ""
    password: str = field(default="", repr=False)
    sender: str = ""
    search_key: str = field(default="", repr=False)
    search_limit: int = 90
    search_seconds: int = 86400
    redis_url: str = field(default="", repr=False)
    smtp_security: str = "ssl"

    database_url: str = field(
        default_factory=lambda: os.getenv("MARKET_TEST_MONGO_URI", ""), repr=False
    )
    namespace: str = ""

    @property
    def schema(self):
        prefix = (
            self.namespace
            or "sandbox_" + hashlib.sha256(str(self.home.resolve()).encode()).hexdigest()[:24]
        )
        return prefix + ("_demo" if self.demo else "_imports")

    def __post_init__(self):
        if self.redis_url and urlsplit(self.redis_url).scheme not in ("redis", "rediss"):
            raise ValueError("Use a redis:// or rediss:// URL")
        if self.smtp_security not in ("ssl", "starttls") or not 1 <= self.port <= 65535:
            raise ValueError("Invalid SMTP security mode or port")
        if self.search_key and (
            self.demo
            or not self.search_key.isascii()
            or not self.search_key.isprintable()
            or " " in self.search_key
        ):
            raise ValueError("Search1API requires imports mode and a valid key")
        if not 1 <= self.search_limit <= 10000000 or not 900 <= self.search_seconds <= 31536000:
            raise ValueError("Invalid Search1API request cap or interval")
        url = urlsplit(self.origin)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username
            or url.path
            or url.query
            or url.fragment
        ):
            raise ValueError("MARKET_ORIGIN must be a bare HTTP(S) origin")
        if self.poll < 1 or self.interval < 5:
            raise ValueError("Invalid worker interval")
        mail = (self.host, self.username, self.password, self.sender)
        if any(mail) and not all(mail):
            raise ValueError("Incomplete SMTP settings")
        if self.production and (self.demo or url.scheme != "https" or not self.host):
            raise ValueError("Production requires imports mode, HTTPS origin and SMTP")

    @property
    def folder(self):
        return self.home / ("demo" if self.demo else "imports")

    @classmethod
    def load(cls):
        load_dotenv(ROOT / ".env")
        env = os.getenv
        mode, stage = env("MARKET_MODE", "demo"), env("MARKET_ENV", "development")
        if mode not in ("demo", "imports") or stage not in ("development", "production"):
            raise ValueError("Invalid mode or environment")
        home = Path(env("MARKET_HOME", str(Path.home() / ".markethub"))).resolve()
        mail = dict(
            host=env("SMTP_HOST", ""),
            port=int(env("SMTP_PORT", 465)),
            username=env("SMTP_USER", ""),
            password=env("SMTP_PASSWORD", ""),
            sender=env("SMTP_FROM", ""),
            smtp_security=env("SMTP_SECURITY", "ssl").lower(),
        )
        if mode == "imports" and not any(
            mail[k] for k in ("host", "username", "password", "sender")
        ):
            from .mail_setup import saved_mail

            mail = saved_mail(home) or mail
        from .mongo_local import resolve

        return cls(
            home,
            mode == "demo",
            stage == "production",
            env("MARKET_ORIGIN", "http://127.0.0.1:8000"),
            int(env("POLL_SECONDS", 5)),
            int(env("FEED_SECONDS", 60)),
            **mail,
            database_url=resolve(home, stage == "production"),
            namespace="market",
            redis_url=env("REDIS_URL", "redis://127.0.0.1:6379/0") if mode == "imports" else "",
        )
