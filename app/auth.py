"""API keys. The firm always comes from the key, never from the request."""
import hashlib
import secrets
import sqlite3
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException

from .db import connect


@dataclass(frozen=True)
class Caller:
    firm_id: int
    label: str
    role: str


def hash_key(key: str) -> str:
    # Plain SHA-256 is enough because keys are 256-bit random values, not passwords.
    return hashlib.sha256(key.encode()).hexdigest()


def create_firm(conn: sqlite3.Connection, name: str) -> dict[str, str]:
    """Creates a firm with one key per role. Keys are shown once; only hashes are stored."""
    firm_id = conn.execute("INSERT INTO firms (name) VALUES (?)", (name,)).lastrowid
    keys = {}
    for role in ("writer", "reader", "support"):
        keys[role] = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO api_keys (firm_id, label, role, key_hash) VALUES (?, ?, ?, ?)",
            (firm_id, f"{role}-1", role, hash_key(keys[role])),
        )
    return keys


def get_conn():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def get_caller(
    x_api_key: str = Header(default=""), conn: sqlite3.Connection = Depends(get_conn)
) -> Caller:
    row = conn.execute(
        "SELECT firm_id, label, role FROM api_keys WHERE key_hash = ?",
        (hash_key(x_api_key),),
    ).fetchone()
    if row is None:
        raise HTTPException(401, "invalid API key")
    return Caller(row["firm_id"], row["label"], row["role"])


def require(*roles: str):
    def check(caller: Caller = Depends(get_caller)) -> Caller:
        if caller.role not in roles:
            raise HTTPException(403, "this key may not do that")
        return caller
    return check
