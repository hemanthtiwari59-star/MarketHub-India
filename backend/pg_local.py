"""Private Windows PostgreSQL cluster. External servers use MARKET_DATABASE_URL."""

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

PACKAGE = "@embedded-postgres/windows-x64@17.12.0-beta.19"
SHA256 = "7abb702ed3b9b82fe2807e48938f53638ee61f91f9f79454895c28b9205b956a"
PORT = 55437


def binaries(root):
    native = root / "runtime"
    if not (native / "bin" / "pg_ctl.exe").exists():
        npm = shutil.which("npm.cmd")
        if not npm:
            raise RuntimeError(
                "Install Node with npm for first setup or supply MARKET_DATABASE_URL."
            )
        print("Installing the pinned local PostgreSQL 17 runtime...")
        with tempfile.TemporaryDirectory(dir=root) as folder:
            subprocess.run(
                [npm, "pack", PACKAGE, "--ignore-scripts", "--silent"], cwd=folder, check=True
            )
            (archive,) = Path(folder).glob("*.tgz")
            with archive.open("rb") as download:
                digest = hashlib.file_digest(download, "sha256").hexdigest()
            if digest != SHA256:
                raise RuntimeError("PostgreSQL archive integrity check failed.")
            with tarfile.open(archive) as src:
                src.extractall(folder, filter="data")
            (Path(folder) / "package" / "native").rename(native)
    return native / "bin"


def start(home):
    if os.name != "nt":
        raise RuntimeError("Set MARKET_DATABASE_URL to a dedicated PostgreSQL database.")
    from .windows_secrets import protect

    root = home / "postgres17"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    tools = binaries(root)
    data = root / "cluster"
    vault = root / "credentials.dpapi"
    if not vault.exists():
        if data.exists():
            raise RuntimeError(
                "Missing local PostgreSQL credentials. Restore the original credentials.dpapi."
            )
        keys = {role: secrets.token_urlsafe(36) for role in ("owner", "app")}
        with vault.open("xb") as f:
            f.write(protect(json.dumps(keys).encode()))
    keys = json.loads(protect(vault.read_bytes(), True))
    if not (data / "global" / "pg_control").exists():
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
            f.write(keys["owner"].encode() + b"\n")
        try:
            subprocess.run(
                [
                    tools / "initdb.exe",
                    "-D",
                    data,
                    "--username=mh_owner",
                    "--auth=scram-sha-256",
                    "--encoding=UTF8",
                    "--locale=C",
                    "-c",
                    "max_connections=40",
                    "-c",
                    "shared_buffers=32MB",
                    "--pwfile=" + f.name,
                ],
                check=True,
            )
        finally:
            Path(f.name).unlink(missing_ok=True)
    # Never hand out the bootstrap account to the web application.
    addr = dict(
        host="127.0.0.1",
        port=PORT,
        connect_timeout=5,
        sslmode="disable",
        require_auth="scram-sha-256",
    )
    app_url = make_conninfo(**addr, dbname="markethub", user="mh_app", password=keys["app"])
    try:
        with psycopg.connect(app_url) as existing:
            existing.execute("SELECT 1")
        return app_url
    except psycopg.OperationalError:
        pass
    ctl = [tools / "pg_ctl.exe", "-D", data]
    if subprocess.run(ctl + ["status"], stdout=subprocess.DEVNULL).returncode != 0:
        subprocess.run(
            ctl
            + [
                "-w",
                "-l",
                root / "server.log",
                "-o",
                f"-h 127.0.0.1 -p {PORT} -c max_connections=50 -c shared_buffers=32MB",
                "start",
            ],
            check=True,
            stdin=subprocess.DEVNULL,
        )
    with psycopg.connect(
        **addr, dbname="postgres", user="mh_owner", password=keys["owner"], autocommit=True
    ) as db:
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='mh_app'").fetchone():
            db.execute(
                sql.SQL("CREATE ROLE mh_app LOGIN PASSWORD {}").format(sql.Literal(keys["app"]))
            )
        if not db.execute("SELECT 1 FROM pg_database WHERE datname='markethub'").fetchone():
            db.execute("CREATE DATABASE markethub OWNER mh_app")
    return app_url
