"""Ledger rules. Every function takes firm_id first and every query filters on it."""
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from .auth import Caller
from .db import write_tx
from .validation import Row, validate_row

# Amounts (in minor units) at or above these are flagged for a human, never blocked.
LARGE_AMOUNT = {
    "USD": 10_000_000, "EUR": 10_000_000, "GBP": 10_000_000,
    "INR": 1_000_000_000, "JPY": 15_000_000,
}


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def timestamp(moment: datetime | None = None) -> str:
    """Fixed-width UTC text, so comparing strings is the same as comparing times."""
    moment = moment or datetime.now(timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def audit(conn, caller: Caller, action: str, subject: str | None, detail: dict) -> None:
    conn.execute(
        "INSERT INTO audit_log (firm_id, at, actor, action, subject, detail) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (caller.firm_id, timestamp(), caller.label, action, subject, json.dumps(detail)),
    )


# ---------- writing ----------

def signed_entries(row: Row) -> list[tuple[str, str, int]]:
    """(client_ref, kind, signed amount) for each balance the row touches."""
    if row.type == "deposit":
        return [(row.client_ref, "deposit", row.amount_minor)]
    if row.type == "transfer":
        return [
            (row.client_ref, "transfer_out", -row.amount_minor),
            (row.to_client_ref, "transfer_in", row.amount_minor),
        ]
    return [(row.client_ref, row.type, -row.amount_minor)]  # withdrawal or fee


def same_content(existing: sqlite3.Row, row: Row) -> bool:
    return all(
        existing[field] == getattr(row, field)
        for field in ("type", "client_ref", "to_client_ref", "currency",
                      "amount_minor", "effective_date")
    )


class RunningBalances:
    """Current balances, read from the database once per client and then kept in memory.

    Only safe inside write_tx: the write lock guarantees nobody else changes them.
    """

    def __init__(self, conn, firm_id: int):
        self.conn, self.firm_id, self.cache = conn, firm_id, {}

    def add(self, client_ref: str, currency: str, amount: int) -> int:
        """Applies the amount and returns the new balance."""
        key = (client_ref, currency)
        if key not in self.cache:
            self.cache[key] = self.conn.execute(
                "SELECT COALESCE(SUM(amount_minor), 0) FROM entries "
                "WHERE firm_id = ? AND client_ref = ? AND currency = ?",
                (self.firm_id, client_ref, currency),
            ).fetchone()[0]
        self.cache[key] += amount
        return self.cache[key]


def find_flags(conn, firm_id: int, row: Row, balances: RunningBalances) -> list[str]:
    """Must run exactly once per accepted row, before the row is inserted."""
    flags = []
    if row.amount_minor >= LARGE_AMOUNT[row.currency]:
        flags.append("large_amount")

    client, kind, amount = signed_entries(row)[0]
    twin = conn.execute(
        "SELECT 1 FROM entries e WHERE firm_id = ? AND client_ref = ? AND currency = ? "
        "AND effective_date = ? AND kind = ? AND amount_minor = ? "
        "AND NOT EXISTS (SELECT 1 FROM transactions r WHERE r.reverses_id = e.transaction_id) "
        "LIMIT 1",
        (firm_id, client, row.currency, row.effective_date, kind, amount),
    ).fetchone()
    if twin:
        flags.append("possible_duplicate")

    for client_ref, _, change in signed_entries(row):
        if balances.add(client_ref, row.currency, change) < 0 and change < 0:
            flags.append("negative_balance")
    return flags


def insert_transaction(
    conn, caller: Caller, row: Row, balances: RunningBalances
) -> tuple[int, list[str]]:
    now = timestamp()
    flags = find_flags(conn, caller.firm_id, row, balances)
    tx_id = conn.execute(
        "INSERT INTO transactions (firm_id, external_id, type, client_ref, to_client_ref, "
        "currency, amount_minor, effective_date, recorded_at, recorded_by) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (caller.firm_id, row.external_id, row.type, row.client_ref, row.to_client_ref,
         row.currency, row.amount_minor, row.effective_date, now, caller.label),
    ).lastrowid
    for client_ref, kind, amount in signed_entries(row):
        conn.execute(
            "INSERT INTO entries (firm_id, transaction_id, client_ref, kind, currency, "
            "amount_minor, effective_date, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (caller.firm_id, tx_id, client_ref, kind, row.currency, amount,
             row.effective_date, now),
        )
    for flag in flags:
        conn.execute(
            "INSERT INTO flags (firm_id, transaction_id, client_ref, kind, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (caller.firm_id, tx_id, row.client_ref, flag, now),
        )
    return tx_id, flags


def ingest(conn, caller: Caller, raw_rows: list[Any]) -> dict:
    """Good rows are saved, bad rows are reported, and re-sending a file changes nothing."""
    today = datetime.now(timezone.utc).date()
    results = []
    with write_tx(conn):
        balances = RunningBalances(conn, caller.firm_id)
        for index, raw in enumerate(raw_rows):
            row, errors = validate_row(raw, today)
            result: dict[str, Any] = {"index": index}
            if row is None:
                result.update(status="rejected", errors=errors)
                results.append(result)
                continue
            result["external_id"] = row.external_id
            existing = conn.execute(
                "SELECT * FROM transactions WHERE firm_id = ? AND external_id = ?",
                (caller.firm_id, row.external_id),
            ).fetchone()
            if existing is None:
                tx_id, flags = insert_transaction(conn, caller, row, balances)
                audit(conn, caller, "transaction.recorded", str(tx_id), {"flags": flags})
                result.update(status="accepted", transaction_id=tx_id, flags=flags)
            elif same_content(existing, row):
                result.update(status="duplicate", transaction_id=existing["id"])
            else:
                # Same id, different data: never guess which one is right.
                result.update(
                    status="rejected",
                    errors=["external_id was already used with different data"],
                )
            results.append(result)

        counts = {
            status: sum(r["status"] == status for r in results)
            for status in ("accepted", "duplicate", "rejected")
        }
        rejected = [
            {"index": r["index"], "errors": r["errors"]}
            for r in results if r["status"] == "rejected"
        ]
        audit(conn, caller, "batch.received", None, {**counts, "rejected_rows": rejected})
    return {**counts, "results": results}


def reverse(conn, caller: Caller, tx_id: int, reason: str) -> dict:
    """Corrects a mistake by adding an opposite transaction. The original stays as it was.

    The reversal uses the original effective date, so past balances become correct.
    recorded_at still shows when it was done, so known_at can rebuild the old view.
    """
    firm_id = caller.firm_id
    with write_tx(conn):
        original = conn.execute(
            "SELECT * FROM transactions WHERE firm_id = ? AND id = ?", (firm_id, tx_id)
        ).fetchone()
        if original is None:
            raise NotFound("transaction not found")
        if original["type"] == "reversal":
            raise Conflict("a reversal cannot be reversed; record a new transaction")
        done = conn.execute(
            "SELECT id FROM transactions WHERE firm_id = ? AND reverses_id = ?",
            (firm_id, tx_id),
        ).fetchone()
        if done:
            raise Conflict(f"already reversed by transaction {done['id']}")

        now = timestamp()
        # '#' is not allowed in incoming ids, so this can never clash with a sender's id.
        reversal_id = conn.execute(
            "INSERT INTO transactions (firm_id, external_id, type, client_ref, to_client_ref, "
            "currency, amount_minor, effective_date, recorded_at, recorded_by, reverses_id, "
            "reason) VALUES (?, ?, 'reversal', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (firm_id, f"reversal#{tx_id}", original["client_ref"], original["to_client_ref"],
             original["currency"], original["amount_minor"], original["effective_date"],
             now, caller.label, tx_id, reason),
        ).lastrowid
        conn.execute(
            "INSERT INTO entries (firm_id, transaction_id, client_ref, kind, currency, "
            "amount_minor, effective_date, recorded_at) "
            "SELECT firm_id, ?, client_ref, kind, currency, -amount_minor, effective_date, ? "
            "FROM entries WHERE firm_id = ? AND transaction_id = ?",
            (reversal_id, now, firm_id, tx_id),
        )
        audit(conn, caller, "transaction.reversed", str(tx_id),
              {"reversal_id": reversal_id, "reason": reason})
    return {"reversal_id": reversal_id, "reverses_id": tx_id}
