import pytest

from .conftest import tx


@pytest.mark.parametrize("path", [
    "balance", "transactions", "lookup", "summary?start=2026-01&end=2026-12"])
def test_other_firms_client_looks_like_it_does_not_exist(north, south, path):
    north.send(tx("A"))
    other = south.get(f"/clients/C-1/{path}")
    missing = south.get(f"/clients/NOBODY/{path}")
    assert other.status_code == missing.status_code == 404
    assert other.json() == missing.json()


def test_firms_may_share_client_refs_and_external_ids(north, south):
    north.send(tx("A", amount="100.00"))
    assert south.send(tx("A", amount="7.00"))["accepted"] == 1
    assert south.get("/clients/C-1/balance").json()["balances"] == {"USD": "7.00"}
    assert north.get("/clients/C-1/balance").json()["balances"] == {"USD": "100.00"}


def test_cannot_reverse_another_firms_transaction(north, south):
    tx_id = north.send(tx("A"))["results"][0]["transaction_id"]
    reply = south.post(f"/transactions/{tx_id}/reverse", {"reason": "not mine"})
    assert reply.status_code == 404
    assert north.get("/clients/C-1/balance").json()["balances"] == {"USD": "100.00"}


def test_flags_and_audit_are_per_firm(north, south):
    north.send(tx("A", amount="500000"))
    assert north.get("/flags").json() and north.get("/audit").json()
    assert south.get("/flags").json() == [] and south.get("/audit").json() == []


def test_roles(north):
    north.send(tx("A"))
    batch = {"rows": [tx("B")]}
    assert north.post("/transactions/batch", batch, role="reader").status_code == 403
    assert north.post("/transactions/batch", batch, role="support").status_code == 403
    for path in ("/clients/C-1/balance", "/clients/C-1/transactions", "/audit", "/flags"):
        assert north.get(path, role="support").status_code == 403


def test_support_lookup_shows_no_amounts(north):
    north.send(tx("A"))
    assert north.get("/clients/C-1/lookup", role="support").json() == {
        "client_ref": "C-1", "last_activity": "2026-03-10", "has_flags": False}


def test_missing_or_wrong_key(client):
    assert client.get("/audit").status_code == 401
    assert client.get("/audit", headers={"X-API-Key": "guess"}).status_code == 401
