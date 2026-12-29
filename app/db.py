"""SQLite schema and connection handling.

Money is stored as integer minor units (cents), never as floats.
transactions, entries and audit_log are append-only: triggers block UPDATE and DELETE.
"""
import os
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS firms (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS api_keys (
    id       INTEGER PRIMARY KEY,
    firm_id  INTEGER NOT NULL REFERENCES firms(id),
    label    TEXT NOT NULL,
    role     TEXT NOT NULL CHECK (role IN ('writer', 'reader', 'support')),
    key_hash TEXT NOT NULL UNIQUE
);

-- One row per business event. external_id is the sender's own id for it.
CREATE TABLE IF NOT EXISTS transactions (
    id             INTEGER PRIMARY KEY,
    firm_id        INTEGER NOT NULL REFERENCES firms(id),
    external_id    TEXT NOT NULL,
    type           TEXT NOT NULL
                   CHECK (type IN ('deposit', 'withdrawal', 'fee', 'transfer', 'reversal')),
    client_ref     TEXT NOT NULL,
    to_client_ref  TEXT,
    currency       TEXT NOT NULL,
    amount_minor   INTEGER NOT NULL CHECK (amount_minor > 0),
    effective_date TEXT NOT NULL,
    recorded_at    TEXT NOT NULL,
    recorded_by    TEXT NOT NULL,
    reverses_id    INTEGER UNIQUE,          -- a transaction can be reversed only once
    reason         TEXT,
    UNIQUE (firm_id, external_id),          -- duplicate protection of last resort
    UNIQUE (firm_id, id),
    FOREIGN KEY (firm_id, reverses_id) REFERENCES transactions (firm_id, id)
);

-- Signed effect on one client's balance. A transfer has two entries that sum to zero.
CREATE TABLE IF NOT EXISTS entries (
    id             INTEGER PRIMARY KEY,
    firm_id        INTEGER NOT NULL,
    transaction_id INTEGER NOT NULL,
    client_ref     TEXT NOT NULL,
    kind           TEXT NOT NULL
                   CHECK (kind IN ('deposit', 'withdrawal', 'fee', 'transfer_in', 'transfer_out')),
    currency       TEXT NOT NULL,
    amount_minor   INTEGER NOT NULL,
    effective_date TEXT NOT NULL,
    recorded_at    TEXT NOT NULL,
    -- the composite key makes it impossible to attach an entry to another firm's transaction
    FOREIGN KEY (firm_id, transaction_id) REFERENCES transactions (firm_id, id)
);
CREATE INDEX IF NOT EXISTS ix_entries_client
    ON entries (firm_id, client_ref, currency, effective_date, kind, amount_minor);
CREATE INDEX IF NOT EXISTS ix_entries_tx ON entries (firm_id, transaction_id);

CREATE TABLE IF NOT EXISTS flags (
    id             INTEGER PRIMARY KEY,
    firm_id        INTEGER NOT NULL,
    transaction_id INTEGER NOT NULL,
    client_ref     TEXT NOT NULL,
    kind           TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    FOREIGN KEY (firm_id, transaction_id) REFERENCES transactions (firm_id, id)
);
CREATE INDEX IF NOT EXISTS ix_flags_client ON flags (firm_id, client_ref);

CREATE TABLE IF NOT EXISTS audit_log (
    id      INTEGER PRIMARY KEY,
    firm_id INTEGER NOT NULL REFERENCES firms(id),
    at      TEXT NOT NULL,
    actor   TEXT NOT NULL,
    action  TEXT NOT NULL,
    subject TEXT,
    detail  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_firm ON audit_log (firm_id, id);
"""

APPEND_ONLY = ("transactions", "entries", "audit_log")


def db_path() -> str:
    return os.environ.get("LEDGER_DB", "ledger.db")


def connect() -> sqlite3.Connection:
    # isolation_level=None: we write BEGIN/COMMIT ourselves, so locking is explicit.
    conn = sqlite3.connect(
        db_path(), timeout=10, isolation_level=None, check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")  # readers do not block the writer
        conn.executescript(SCHEMA)
        for table in APPEND_ONLY:
            for op in ("UPDATE", "DELETE"):
                conn.execute(
                    f"CREATE TRIGGER IF NOT EXISTS no_{op.lower()}_{table} "
                    f"BEFORE {op} ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
                )
    finally:
        conn.close()


@contextmanager
def write_tx(conn: sqlite3.Connection):
    """Take the write lock BEFORE reading, so check-then-insert cannot race."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
