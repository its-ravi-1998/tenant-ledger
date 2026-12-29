import pytest
from fastapi.testclient import TestClient

from app.auth import create_firm
from app.db import connect, init_db
from app.main import app


class Firm:
    """A firm's keys plus small helpers, so tests read like a story."""

    def __init__(self, client, keys):
        self.client, self.keys = client, keys

    def get(self, url, role="reader", **params):
        return self.client.get(url, params=params or None, headers={"X-API-Key": self.keys[role]})

    def post(self, url, body, role="writer"):
        return self.client.post(url, json=body, headers={"X-API-Key": self.keys[role]})

    def send(self, *rows):
        response = self.post("/transactions/batch", {"rows": list(rows)})
        assert response.status_code == 200, response.text
        return response.json()


def tx(external_id, type="deposit", amount="100.00", client="C-1", day="2026-03-10", **extra):
    return {"external_id": external_id, "type": type, "client_ref": client,
            "currency": "USD", "amount": amount, "effective_date": day, **extra}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "test.db"))
    init_db()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def conn(client):
    connection = connect()
    yield connection
    connection.close()


@pytest.fixture
def north(client, conn):
    return Firm(client, create_firm(conn, "Northbridge"))


@pytest.fixture
def south(client, conn):
    return Firm(client, create_firm(conn, "Southgate"))
