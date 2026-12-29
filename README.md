Install (Python 3.11+): `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt`
Create a firm (prints its API keys once): `python -m app.manage "Northbridge"`
Run: `uvicorn app.main:app`, then open http://127.0.0.1:8000/docs and send a key in the `X-API-Key` header.
Send rows: `curl localhost:8000/transactions/batch -H "X-API-Key: $WRITER_KEY" -H 'Content-Type: application/json' -d '{"rows":[{"external_id":"T-1","type":"deposit","client_ref":"C-1","currency":"USD","amount":"100.50","effective_date":"2026-03-31"}]}'`
Test: `python -m pytest`
