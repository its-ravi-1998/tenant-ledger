"""HTTP layer: authentication, input shapes and status codes. Rules live in ledger.py."""
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, Field

from . import ledger, reports
from .auth import Caller, get_conn, require
from .db import init_db

MAX_ROWS = 1000
MAX_ID = 2**63 - 1  # largest integer SQLite can hold


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Tenant Ledger", lifespan=lifespan)

can_write = require("writer")
can_read = require("writer", "reader")
can_lookup = require("writer", "reader", "support")


@app.exception_handler(ledger.NotFound)
def not_found(_: Request, exc: ledger.NotFound):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(ledger.Conflict)
def conflict(_: Request, exc: ledger.Conflict):
    return JSONResponse({"detail": str(exc)}, status_code=409)


class Batch(BaseModel):
    # Any, on purpose: one malformed row must not fail the whole file.
    rows: list[Any] = Field(min_length=1, max_length=MAX_ROWS)


class ReversalRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@app.post("/transactions/batch")
def post_batch(batch: Batch, caller: Caller = Depends(can_write), conn=Depends(get_conn)):
    return ledger.ingest(conn, caller, batch.rows)


@app.post("/transactions/{tx_id}/reverse", status_code=201)
def post_reversal(
    tx_id: Annotated[int, Path(ge=1, le=MAX_ID)], body: ReversalRequest,
    caller: Caller = Depends(can_write), conn=Depends(get_conn),
):
    return ledger.reverse(conn, caller, tx_id, body.reason)


Month = Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]
AfterId = Annotated[int, Query(ge=0, le=MAX_ID)]
Limit = Annotated[int, Query(ge=1, le=500)]


@app.get("/clients/{client_ref}/balance")
def get_balance(
    client_ref: str, as_of: date | None = None, known_at: AwareDatetime | None = None,
    caller: Caller = Depends(can_read), conn=Depends(get_conn),
):
    day = as_of or datetime.now(timezone.utc).date()
    return reports.balance(conn, caller.firm_id, client_ref, day.isoformat(), known_at)


@app.get("/clients/{client_ref}/summary")
def get_summary(
    client_ref: str, start: Month, end: Month,
    caller: Caller = Depends(can_read), conn=Depends(get_conn),
):
    return reports.monthly_summary(conn, caller.firm_id, client_ref, start, end)


@app.get("/clients/{client_ref}/transactions")
def get_history(
    client_ref: str, after_id: AfterId = 0, limit: Limit = 100,
    caller: Caller = Depends(can_read), conn=Depends(get_conn),
):
    return reports.history(conn, caller.firm_id, client_ref, after_id, limit)


@app.get("/clients/{client_ref}/lookup")
def get_lookup(client_ref: str, caller: Caller = Depends(can_lookup), conn=Depends(get_conn)):
    return reports.lookup(conn, caller.firm_id, client_ref)


@app.get("/flags")
def get_flags(
    after_id: AfterId = 0, limit: Limit = 100,
    caller: Caller = Depends(can_read), conn=Depends(get_conn),
):
    return reports.flags(conn, caller.firm_id, after_id, limit)


@app.get("/audit")
def get_audit(
    after_id: AfterId = 0, limit: Limit = 100,
    caller: Caller = Depends(can_read), conn=Depends(get_conn),
):
    return reports.audit_trail(conn, caller.firm_id, after_id, limit)
