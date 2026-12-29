"""Read-only questions about the ledger. Every query filters on firm_id."""
import json
import sqlite3
from datetime import datetime

from .ledger import NotFound, timestamp
from .validation import format_amount


def ensure_client(conn: sqlite3.Connection, firm_id: int, client_ref: str) -> None:
    """Another firm's client looks exactly like one that does not exist."""
    if not conn.execute(
        "SELECT 1 FROM entries WHERE firm_id = ? AND client_ref = ? LIMIT 1",
        (firm_id, client_ref),
    ).fetchone():
        raise NotFound("client not found")


def balance(conn, firm_id: int, client_ref: str, as_of: str, known_at: datetime | None) -> dict:
    """as_of: balance at the end of that day. known_at: ignore anything recorded later,
    which reproduces what a report said at that moment, before any corrections."""
    ensure_client(conn, firm_id, client_ref)
    sql = ("SELECT currency, SUM(amount_minor) AS total FROM entries "
           "WHERE firm_id = ? AND client_ref = ? AND effective_date <= ?")
    params: list = [firm_id, client_ref, as_of]
    if known_at:
        sql += " AND recorded_at <= ?"
        params.append(timestamp(known_at))
    rows = conn.execute(sql + " GROUP BY currency ORDER BY currency", params)
    return {
        "client_ref": client_ref, "as_of": as_of,
        "balances": {r["currency"]: format_amount(r["total"], r["currency"]) for r in rows},
    }


def monthly_summary(conn, firm_id: int, client_ref: str, start: str, end: str) -> dict:
    """Reversals keep the kind of the original, so they cancel it in the right column."""
    ensure_client(conn, firm_id, client_ref)
    rows = conn.execute(
        "SELECT substr(effective_date, 1, 7) AS month, currency, "
        "SUM(CASE WHEN kind IN ('deposit', 'transfer_in') THEN amount_minor ELSE 0 END) AS inflows, "
        "SUM(CASE WHEN kind IN ('withdrawal', 'transfer_out') THEN -amount_minor ELSE 0 END) AS outflows, "
        "SUM(CASE WHEN kind = 'fee' THEN -amount_minor ELSE 0 END) AS fees, "
        "SUM(amount_minor) AS net_change "
        "FROM entries WHERE firm_id = ? AND client_ref = ? "
        "AND effective_date >= ? AND effective_date <= ? "
        "GROUP BY month, currency ORDER BY month, currency",
        # '-31' is only an upper bound for text comparison; it need not be a real date.
        (firm_id, client_ref, f"{start}-01", f"{end}-31"),
    )
    return {"client_ref": client_ref, "months": [
        {"month": r["month"], "currency": r["currency"],
         **{k: format_amount(r[k], r["currency"])
            for k in ("inflows", "outflows", "fees", "net_change")}}
        for r in rows
    ]}


def history(conn, firm_id: int, client_ref: str, after_id: int, limit: int) -> dict:
    ensure_client(conn, firm_id, client_ref)
    rows = conn.execute(
        "SELECT t.*, e.kind, e.amount_minor AS signed, r.id AS reversed_by "
        "FROM entries e JOIN transactions t ON t.id = e.transaction_id "
        "LEFT JOIN transactions r ON r.reverses_id = t.id "
        "WHERE e.firm_id = ? AND e.client_ref = ? AND t.id > ? ORDER BY t.id LIMIT ?",
        (firm_id, client_ref, after_id, limit),
    ).fetchall()
    return {
        "transactions": [
            {"id": r["id"], "external_id": r["external_id"], "type": r["type"],
             "kind": r["kind"], "currency": r["currency"],
             "amount": format_amount(r["signed"], r["currency"]),
             "effective_date": r["effective_date"], "recorded_at": r["recorded_at"],
             "recorded_by": r["recorded_by"], "reverses_id": r["reverses_id"],
             "reversed_by": r["reversed_by"], "reason": r["reason"]}
            for r in rows
        ],
        "next_after_id": rows[-1]["id"] if len(rows) == limit else None,
    }


def lookup(conn, firm_id: int, client_ref: str) -> dict:
    """For support staff: enough to confirm the account, with no amounts."""
    ensure_client(conn, firm_id, client_ref)
    row = conn.execute(
        "SELECT MAX(effective_date) AS last_activity, "
        "EXISTS (SELECT 1 FROM flags WHERE firm_id = ? AND client_ref = ?) AS has_flags "
        "FROM entries WHERE firm_id = ? AND client_ref = ?",
        (firm_id, client_ref, firm_id, client_ref),
    ).fetchone()
    return {"client_ref": client_ref, "last_activity": row["last_activity"],
            "has_flags": bool(row["has_flags"])}


def flags(conn, firm_id: int, after_id: int, limit: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id, transaction_id, client_ref, kind, created_at FROM flags "
        "WHERE firm_id = ? AND id > ? ORDER BY id LIMIT ?", (firm_id, after_id, limit))]


def audit_trail(conn, firm_id: int, after_id: int, limit: int) -> list[dict]:
    return [{**dict(r), "detail": json.loads(r["detail"])} for r in conn.execute(
        "SELECT id, at, actor, action, subject, detail FROM audit_log "
        "WHERE firm_id = ? AND id > ? ORDER BY id LIMIT ?", (firm_id, after_id, limit))]
