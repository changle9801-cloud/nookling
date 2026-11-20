"""The owner of the home: who they are, their password, and the browsers they are signed in on."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time

from .db import Database

LETTER_MAX = 2000

NAME_MAX = 20
PASSWORD_MIN, PASSWORD_MAX = 8, 200
SESSION_DAYS = 30  # a browser stays signed in while it is used at least this often
SEEN_EVERY = 3600  # how stale last_seen_at may get before a visit writes it again

# scrypt at these costs takes about 16 MB and a few tens of milliseconds per check.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1

clock = time.time  # tests move time by replacing this


class OwnerError(Exception):
    """Something the owner asked for that cannot be done; the message is for them."""


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    b64 = base64.b64encode
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${b64(salt).decode()}${b64(key).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, key = stored.split("$")
        if kind != "scrypt":
            return False
        expected = base64.b64decode(key)
        got = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except ValueError:
        return False
    return hmac.compare_digest(got, expected)


def check_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise OwnerError("写一个称呼")
    if len(name) > NAME_MAX:
        raise OwnerError(f"称呼最多 {NAME_MAX} 个字")
    return name


def check_password(password: str) -> str:
    if len(password or "") < PASSWORD_MIN:
        raise OwnerError(f"密码至少 {PASSWORD_MIN} 位")
    if len(password) > PASSWORD_MAX:
        raise OwnerError(f"密码最多 {PASSWORD_MAX} 位")
    return password


def is_set_up(db: Database) -> bool:
    return db.one("SELECT 1 FROM owner") is not None


def name(db: Database) -> str | None:
    row = db.one("SELECT name FROM owner")
    return row["name"] if row else None


def letter(db: Database) -> str:
    """What the owner wrote to the family, in their own words; "" until they do. No rule of ours: it is theirs."""
    row = db.one("SELECT value FROM home WHERE key = 'letter'")
    return row["value"] if row else ""


def set_letter(db: Database, text: str) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES ('letter', ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (text.strip()[:LETTER_MAX],),
    )


def letter_block(db: Database) -> str:
    """The letter as she is told it, whenever she thinks or talks."""
    text = letter(db)
    return f"{name(db) or '主人'}写给你们的话：\n{text}" if text else ""


def set_up(db: Database, owner_name: str, password: str) -> None:
    """The first run: who the home belongs to. Only ever once."""
    owner_name, password = check_name(owner_name), check_password(password)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(clock()))
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM owner").fetchone():
            raise OwnerError("这个家已经设置过了")
        conn.execute(
            "INSERT INTO owner (id, name, password_hash, created_at) VALUES (1, ?, ?, ?)",
            (owner_name, hash_password(password), stamp),
        )


def password_ok(db: Database, password: str) -> bool:
    row = db.one("SELECT password_hash FROM owner")
    return bool(row) and verify_password(password or "", row["password_hash"])


def reset_password(db: Database, password: str) -> None:
    """A new password, from the command line; every browser has to sign in again."""
    password = check_password(password)
    if not is_set_up(db):
        raise OwnerError("这个家还没设置过，打开页面跟着向导走就行")
    with db.transaction() as conn:
        conn.execute("UPDATE owner SET password_hash = ?", (hash_password(password),))
        conn.execute("DELETE FROM sessions")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Database) -> str:
    """A new signed-in browser; returns the token for its cookie. Long-unused sessions are dropped here."""
    token, now = secrets.token_urlsafe(32), int(clock())
    with db.transaction() as conn:
        conn.execute("DELETE FROM sessions WHERE last_seen_at < ?", (now - SESSION_DAYS * 86400,))
        conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (_digest(token), now, now))
    return token


def session_ok(db: Database, token: str | None) -> bool:
    """Whether this cookie is signed in; using it keeps it signed in."""
    if not token:
        return False
    now = int(clock())
    row = db.one("SELECT last_seen_at FROM sessions WHERE token_hash = ?", (_digest(token),))
    if not row or row["last_seen_at"] < now - SESSION_DAYS * 86400:
        return False
    if row["last_seen_at"] < now - SEEN_EVERY:
        db.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (now, _digest(token)))
    return True


def end_session(db: Database, token: str | None) -> None:
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))
