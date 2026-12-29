import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from .conftest import tx


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_bad_rows_do_not_block_good_rows(north, conn):
    result = north.send(tx("A"), tx("B", amount="-5"), None, tx("C"))
    assert [r["status"] for r in result["results"]] == [
        "accepted", "rejected", "rejected", "accepted"]
    assert count(conn, "transactions") == 2


def test_resending_a_file_changes_nothing(north, conn):
    rows = [tx("A"), tx("B", "withdrawal", "30.00")]
    north.send(*rows)
    again = north.send(*rows)
    assert again["duplicate"] == 2 and again["accepted"] == 0
    assert count(conn, "entries") == 2


def test_same_id_with_different_amount_is_rejected_not_overwritten(north, conn):
    north.send(tx("A", amount="100.00"))
    assert north.send(tx("A", amount="999.00"))["rejected"] == 1
    assert conn.execute("SELECT amount_minor FROM transactions").fetchone()[0] == 10000


def test_flags_mark_rows_but_do_not_block_them(north):
    result = north.send(
        tx("A"), tx("B"), tx("C", amount="250000"), tx("D", "withdrawal", "900000", "C-2"))
    assert [r["flags"] for r in result["results"]] == [
        [], ["possible_duplicate"], ["large_amount"], ["large_amount", "negative_balance"]]


def test_transfer_entries_sum_to_zero(north, conn):
    north.send(tx("A", "transfer", to_client_ref="C-2"))
    assert conn.execute("SELECT COUNT(*), SUM(amount_minor) FROM entries").fetchone()[:] == (2, 0)


def test_reversal_adds_an_opposite_transaction_only_once(north, conn):
    tx_id = north.send(tx("A"))["results"][0]["transaction_id"]
    url = f"/transactions/{tx_id}/reverse"
    first = north.post(url, {"reason": "typed twice"})
    assert first.status_code == 201
    assert north.post(url, {"reason": "typed twice"}).status_code == 409
    second_level = f"/transactions/{first.json()['reversal_id']}/reverse"
    assert north.post(second_level, {"reason": "oops"}).status_code == 409
    assert conn.execute("SELECT SUM(amount_minor) FROM entries").fetchone()[0] == 0


@pytest.mark.parametrize("table", ["transactions", "entries", "audit_log"])
def test_history_cannot_be_changed_even_with_sql(north, conn, table):
    north.send(tx("A"))
    for sql in (f"DELETE FROM {table}", f"UPDATE {table} SET firm_id = 99"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(sql)


def test_concurrent_resends_record_once(north, conn):
    rows = [tx(f"T-{i}") for i in range(20)]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: north.send(*rows), range(8)))
    assert sum(r["accepted"] for r in results) == 20
    assert count(conn, "entries") == 20


def test_concurrent_reversals_only_one_wins(north, conn):
    tx_id = north.send(tx("A"))["results"][0]["transaction_id"]
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(
            lambda _: north.post(f"/transactions/{tx_id}/reverse", {"reason": "dup"}).status_code,
            range(8)))
    assert sorted(codes) == [201] + [409] * 7


def test_negative_balance_flag_follows_the_order_inside_one_batch(north):
    result = north.send(
        tx("A", amount="50.00"), tx("B", "withdrawal", "50.00"), tx("C", "fee", "0.01"),
        tx("D", "transfer", "10.00", "C-2", to_client_ref="C-1"), tx("E", "fee", "9.99"))
    assert [r["flags"] for r in result["results"]] == [
        [], [], ["negative_balance"], ["negative_balance"], []]


def test_huge_ids_are_a_client_error_not_a_crash(north):
    assert north.post(f"/transactions/{10**30}/reverse", {"reason": "typo"}).status_code == 422
    assert north.get("/audit", after_id=10**30).status_code == 422
