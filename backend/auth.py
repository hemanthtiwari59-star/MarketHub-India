import hashlib
import hmac
import re
import secrets
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo.errors import DuplicateKeyError

from .db import Store, atomic, audit, database, now, queue

router = APIRouter()
DB = Annotated[Store, Depends(database)]
Role = Literal["buyer", "seller", "analyst", "admin"]
SESSION_MS = 7 * 86_400_000
hash_slots = BoundedSemaphore(2)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Email(Input):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,63}", value):
            raise ValueError("Invalid email")
        return value


class Login(Email):
    password: str = Field(min_length=1, max_length=128)


class Register(Login):
    password: str = Field(min_length=12, max_length=128)
    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]*\S[^\x00-\x1f]*$")


class Profile(Input):
    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]*\S[^\x00-\x1f]*$")
    mail: bool


class Token(Input):
    token: str = Field(min_length=32, max_length=128)


class Reset(Token):
    password: str = Field(min_length=12, max_length=128)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    with hash_slots:
        key = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt),
            n=2**15,
            r=8,
            p=3,
            maxmem=64 * 1024**2,
            dklen=32,
        )
    return salt + ":" + key.hex()


def public(row):
    return {k: row[k] for k in ("id", "name", "email", "verified", "role", "mail", "active")}


def optional_user(request: Request, db: DB):
    session = db.one(
        "sessions", {"digest": digest(request.cookies.get("mh", "")), "expires": {"$gt": now()}}
    )
    row = db.one("users", {"id": session["user_id"], "active": 1}) if session else None
    return public(row) if row else None


def authenticated(user=Depends(optional_user)):
    if not user:
        raise HTTPException(401, "Please sign in to continue.")
    return user


User = Annotated[dict, Depends(authenticated)]


def administrator(user: User):
    if user["role"] != "admin":
        raise HTTPException(403, "Administrator access required.")
    return user


Admin = Annotated[dict, Depends(administrator)]


def start_session(db, request, response, user):
    token = secrets.token_urlsafe(32)
    cfg = request.app.state.cfg
    db.remove("sessions", {"digest": digest(request.cookies.get("mh", ""))})
    db.add("sessions", digest=digest(token), user_id=user["id"], expires=now() + SESSION_MS)
    response.set_cookie(
        "mh",
        token,
        max_age=SESSION_MS // 1000,
        httponly=True,
        secure=cfg.origin.startswith("https:"),
        samesite="lax",
    )
    return public(user)


@router.post("/auth/register", status_code=201)
def register(body: Register, request: Request, response: Response, db: DB):
    pwd = hash_password(body.password)
    with atomic(db):
        try:
            user = db.add(
                "users",
                email=body.email,
                name=body.name.strip(),
                password=pwd,
                created=now(),
                role="buyer",
                verified=0,
                active=1,
                mail=0,
            )
        except DuplicateKeyError:
            raise HTTPException(409, "This email cannot be registered.") from None
        queue(db, "verify", secrets.token_hex(16), user["id"])
        return start_session(db, request, response, user)


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, db: DB):
    row = db.one("users", {"email": body.email})
    test = hash_password(body.password, row["password"].split(":")[0] if row else None)
    if not row or not hmac.compare_digest(test, row["password"]) or not row["active"]:
        raise HTTPException(401, "Incorrect email or password.")
    with atomic(db):
        row = db.one("users", {"id": row["id"], "password": test, "active": 1})
        if not row:
            raise HTTPException(401, "Please sign in again.")
        return start_session(db, request, response, row)


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: DB):
    db.remove("sessions", {"digest": digest(request.cookies.get("mh", ""))})
    response.delete_cookie("mh")
    return {"ok": True}


@router.get("/session")
def session(request: Request, db: DB, user=Depends(optional_user)):
    cfg = request.app.state.cfg
    unread = db.count("notifications", {"user_id": user["id"], "seen": 0}) if user else 0
    discovery = bool(cfg.search_key and db.one("discovery_config")["enabled"])
    return dict(
        user=user,
        unread=unread,
        demo=cfg.demo,
        smtp=bool(cfg.host),
        search1api=bool(cfg.search_key),
        discovery=discovery,
    )


@router.put("/profile")
def profile(body: Profile, db: DB, user: User):
    if body.mail and not user["verified"]:
        raise HTTPException(409, "Verify your email first.")
    db.change("users", {"id": user["id"]}, {"name": body.name.strip(), "mail": int(body.mail)})
    return {"ok": True}


@router.post("/auth/forgot", status_code=202)
def forgot(body: Email, db: DB):
    row = db.one("users", {"email": body.email, "active": 1})
    if row:
        queue(db, "reset", secrets.token_hex(16), row["id"])
    return {"ok": True}


@router.post("/auth/resend", status_code=202)
def resend(user: User, db: DB):
    if not user["verified"]:
        queue(db, "verify", secrets.token_hex(16), user["id"])
    return {"ok": True}


def consume(db, token, kind):
    row = db.collection("tokens").find_one_and_delete(
        {"digest": digest(token), "kind": kind, "expires": {"$gt": now()}}, session=db.session
    )
    if not row:
        raise HTTPException(400, "Link invalid or expired. Request a new one.")
    return row["user_id"]


@router.post("/auth/reset")
def reset(body: Reset, db: DB):
    password = hash_password(body.password)
    with atomic(db):
        uid = consume(db, body.token, "reset")
        db.change("users", {"id": uid}, {"password": password, "verified": 1})
        db.remove("sessions", {"user_id": uid})
        audit(db, "password.reset", actor=uid)
    return {"ok": True}


@router.post("/auth/verify")
def verify(body: Token, db: DB):
    with atomic(db):
        uid = consume(db, body.token, "verify")
        db.change("users", {"id": uid}, {"verified": 1})
    return {"ok": True}
