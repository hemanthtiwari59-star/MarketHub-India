"""One-time imports-mode sender setup for the current Windows user."""

import json
import os
import tempfile
from getpass import getpass
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv

from .auth import Email
from .config import ROOT
from .windows_secrets import protect
from .worker import smtp_session


def saved_mail(home):
    path = home / "imports" / "sender.dpapi"
    return json.loads(protect(path.read_bytes(), True)) if path.is_file() else None


def configure(home, mail):
    # Check credentials over TLS before replacing a working configuration. No message is sent.
    with smtp_session(SimpleNamespace(**mail)):
        pass
    data = protect(json.dumps(mail).encode())
    folder = home / "imports"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
        tmp.write(data)
    try:
        os.replace(tmp.name, folder / "sender.dpapi")
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def main():
    load_dotenv(ROOT / ".env")
    if any(os.getenv("SMTP_" + k) for k in ("HOST", "USER", "PASSWORD", "FROM")):
        raise SystemExit(
            "Existing SMTP environment settings take priority. Edit those settings directly."
        )
    home = Path(os.getenv("MARKET_HOME", str(Path.home() / ".markethub"))).resolve()
    print("Configure the imports server. This checks the login without sending email.")
    host = input("SMTP host [smtp.gmail.com]: ").strip() or "smtp.gmail.com"
    port = int(input("Port [465 for TLS, or type 587 for STARTTLS]: ").strip() or "465")
    if port not in (465, 587):
        raise ValueError("Use SMTP environment variables for nonstandard ports.")
    sender = Email(email=input("Sender email: ").strip()).email
    user = input("SMTP login [same as sender]: ").strip() or sender
    password = getpass("App password or SMTP secret (hidden): ")
    if host.lower() == "smtp.gmail.com":
        password = password.replace(" ", "")
    if not password:
        raise ValueError("A password is required.")
    configure(
        home,
        dict(
            host=host,
            port=port,
            username=user,
            password=password,
            sender=sender,
            smtp_security="starttls" if port == 587 else "ssl",
        ),
    )
    print("Login accepted. Choose option 1 in Start-MarketHub.cmd as this Windows user.")
    print("In Settings, verify the address, enable Email me price alerts and save.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, EOFError) as exc:
        raise SystemExit(
            "Sender setup failed ("
            + type(exc).__name__
            + "). Check the host, port, account and app password."
        ) from None
