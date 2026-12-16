import argparse
import os
from dataclasses import replace
from getpass import getpass

import uvicorn

from .app import create_app
from .config import ROOT, Settings
from .db import atomic, audit, connect, initialize


def main():
    parser = argparse.ArgumentParser(description="MarketHub single-host server")
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--promote", metavar="REGISTERED_EMAIL")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--api-only", action="store_true")
    parser.add_argument(
        "--search1api",
        action="store_true",
        help="Use the imports database and enable scheduled Search1API lookups",
    )
    args = parser.parse_args()
    if args.search1api:
        os.environ["MARKET_MODE"] = "imports"
    cfg = Settings.load()
    if args.init or args.promote:
        initialize(cfg)
        if args.promote:
            with connect(cfg) as db, atomic(db):
                user = db.one("users", {"email": args.promote.strip().lower(), "active": 1})
                if not user:
                    parser.error("Register the account first.")
                uid = user["id"]
                db.change("users", {"id": uid}, {"role": "admin"})
                db.remove("sessions", {"user_id": uid})
                audit(db, "bootstrap.admin", str(uid))
        print("Initialized", cfg.folder)
        return
    if args.search1api:
        key = os.getenv("SEARCH1API_KEY") or getpass("Search1API key (hidden, this session only): ")
        if not key.strip():
            parser.error("Search1API key required")
        cfg = replace(
            cfg,
            search_key=key.strip(),
            search_limit=int(os.getenv("SEARCH1API_LIMIT", "90")),
            search_seconds=int(os.getenv("SEARCH1API_SECONDS", "86400")),
        )
    if not args.api_only and not (ROOT / "dist" / "index.html").exists():
        parser.error("Run npm run build first, or start with --api-only for Vite development.")
    uvicorn.run(
        create_app(cfg),
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=cfg.production,
        forwarded_allow_ips="127.0.0.1",
        timeout_keep_alive=5,
        ws="none",
    )


if __name__ == "__main__":
    main()
