from datetime import datetime, timezone

from .conftest import tx


def balance(firm, client="C-1", **params):
    return firm.get(f"/clients/{client}/balance", **params).json()["balances"]


def test_balance_as_of_a_past_date(north):
    north.send(tx("A", day="2026-03-31"), tx("B", "withdrawal", "40.00", day="2026-04-01"))
    assert balance(north, as_of="2026-03-30") == {}
    assert balance(north, as_of="2026-03-31") == {"USD": "100.00"}
    assert balance(north) == {"USD": "60.00"}


def test_currencies_are_never_added_together(north):
    north.send(tx("A"), tx("B", amount="500", currency="JPY"))
    assert balance(north) == {"JPY": "500", "USD": "100.00"}


def test_reversal_fixes_the_past_but_the_old_view_can_be_rebuilt(north):
    tx_id = north.send(tx("A", day="2026-03-31"))["results"][0]["transaction_id"]
    before_fix = datetime.now(timezone.utc).isoformat()
    north.post(f"/transactions/{tx_id}/reverse", {"reason": "wrong client"})
    assert balance(north, as_of="2026-03-31") == {"USD": "0.00"}
    assert balance(north, as_of="2026-03-31", known_at=before_fix) == {"USD": "100.00"}


def test_monthly_summary_nets_out_reversals(north):
    sent = north.send(
        tx("A", amount="100.00"), tx("B", "fee", "5.00"), tx("C", "withdrawal", "20.00"),
        tx("D", "fee", "7.00"), tx("E", "transfer", "10.00", to_client_ref="C-2"),
        tx("F", amount="1.00", day="2026-04-01"))
    wrong_fee = sent["results"][3]["transaction_id"]
    north.post(f"/transactions/{wrong_fee}/reverse", {"reason": "charged twice"})
    months = north.get("/clients/C-1/summary", start="2026-03", end="2026-03").json()["months"]
    assert months == [{"month": "2026-03", "currency": "USD", "inflows": "100.00",
                       "outflows": "30.00", "fees": "5.00", "net_change": "65.00"}]


def test_history_pages_and_links_corrections(north):
    ids = [r["transaction_id"] for r in north.send(tx("A"), tx("B"), tx("C"))["results"]]
    north.post(f"/transactions/{ids[0]}/reverse", {"reason": "wrong amount"})
    page = north.get("/clients/C-1/transactions", limit=2).json()
    assert page["transactions"][0]["reversed_by"] is not None
    rest = north.get("/clients/C-1/transactions", limit=2, after_id=page["next_after_id"]).json()
    assert [t["type"] for t in rest["transactions"]] == ["deposit", "reversal"]


def test_audit_says_who_did_what(north):
    tx_id = north.send(tx("A"), tx("B", amount="-1"))["results"][0]["transaction_id"]
    north.post(f"/transactions/{tx_id}/reverse", {"reason": "wrong client"})
    trail = north.get("/audit").json()
    assert [e["action"] for e in trail] == [
        "transaction.recorded", "batch.received", "transaction.reversed"]
    assert all(e["actor"] == "writer-1" and e["at"] for e in trail)
    assert trail[1]["detail"]["rejected_rows"][0]["index"] == 1
    assert trail[2]["detail"]["reason"] == "wrong client"
