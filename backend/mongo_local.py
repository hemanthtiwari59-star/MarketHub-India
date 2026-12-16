"""Start only MarketHub's private MongoDB replica set on Windows."""

import json
import os
import secrets
import shutil
import socket
import subprocess
import time
from pathlib import Path
from urllib.parse import quote_plus

from pymongo import MongoClient
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

PORT = 55438
HOST = "127.0.0.1"
SET = "marketHubLocal"


def executable():
    found = shutil.which("mongod.exe")
    if found:
        return found
    base = Path(os.environ["ProgramFiles"]) / "MongoDB" / "Server"
    choices = sorted(base.glob("*/bin/mongod.exe"), reverse=True)
    if not choices:
        raise RuntimeError("Install MongoDB Community Server 8 or set MARKET_MONGO_URI.")
    return str(choices[0])


def running():
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((HOST, PORT)) == 0


def start(home):
    if os.name != "nt":
        raise RuntimeError("Set MARKET_MONGO_URI for a MongoDB replica set.")
    from .windows_secrets import protect

    root = home / "mongodb"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    vault, data, key = root / "credentials.dpapi", root / "data", root / "replica.key"
    if not vault.exists():
        if data.exists() or running():
            raise RuntimeError(
                "Refusing to initialise an existing database or occupied port 55438."
            )
        creds = {name: secrets.token_urlsafe(36) for name in ("owner", "app")}
        with vault.open("xb") as f:
            f.write(protect(json.dumps(creds).encode()))
    creds = json.loads(protect(vault.read_bytes(), True))
    if not key.exists():
        if data.exists():
            raise RuntimeError("Restore the original MongoDB replica.key before starting.")
        key.write_text(secrets.token_hex(96), encoding="ascii")
    data.mkdir(exist_ok=True)
    uri = (
        f"mongodb://mh_app:{quote_plus(creds['app'])}@{HOST}:{PORT}/"
        f"?authSource=admin&replicaSet={SET}&directConnection=true"
    )
    started = not running()
    if started:
        proc = subprocess.Popen(
            [
                executable(),
                "--bind_ip",
                HOST,
                "--port",
                str(PORT),
                "--dbpath",
                str(data),
                "--keyFile",
                str(key),
                "--replSet",
                SET,
                "--logpath",
                str(root / "server.log"),
                "--logappend",
                "--wiredTigerCacheSizeGB",
                "0.25",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    with MongoClient(HOST, PORT, directConnection=True, serverSelectionTimeoutMS=1500) as raw:
        deadline = time.monotonic() + 80
        while time.monotonic() < deadline:
            if started and proc.poll() is not None:
                raise RuntimeError("MongoDB did not start. Check the private mongodb/server.log.")
            try:
                status = raw.admin.command("hello")
                if status.get("isWritablePrimary") and status.get("setName") == SET:
                    break
                if not status.get("setName") and status.get("isreplicaset") and started:
                    try:
                        raw.admin.command(
                            "replSetInitiate",
                            {"_id": SET, "members": [{"_id": 0, "host": f"localhost:{PORT}"}]},
                        )
                    except OperationFailure as exc:
                        if exc.code not in (23, 13):
                            raise
            except ServerSelectionTimeoutError:
                pass
            time.sleep(0.3)
        else:
            raise RuntimeError("MarketHub MongoDB primary unavailable on port 55438.")
        if not (root / "configured").exists():
            if not started:
                raise RuntimeError(
                    "Local setup interrupted. Stop the private instance and restart."
                )
            try:
                raw.admin.command("createUser", "mh_owner", pwd=creds["owner"], roles=["root"])
            except OperationFailure as exc:
                if exc.code not in (13, 51003):
                    raise
            with MongoClient(
                HOST, PORT, directConnection=True, username="mh_owner", password=creds["owner"]
            ) as owner:
                if not owner.admin.command("usersInfo", "mh_app")["users"]:
                    owner.admin.command(
                        "createUser",
                        "mh_app",
                        pwd=creds["app"],
                        roles=[
                            {"role": "readWrite", "db": name}
                            for name in ("market_imports", "market_demo", "market_tests")
                        ],
                    )
            (root / "configured").touch()
    with MongoClient(uri, serverSelectionTimeoutMS=5000) as check:
        check.admin.command("ping")
    return uri


def resolve(home, production=False):
    if uri := os.getenv("MARKET_MONGO_URI"):
        return uri
    if production:
        raise RuntimeError("Set MARKET_MONGO_URI for production.")
    return start(home)
