"""HTTP layer: authentication, input shapes and status codes. Rules live in ledger.py."""
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import ledger
from .auth import Caller, get_conn, require
from .db import init_db

MAX_ROWS = 1000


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
    tx_id: int, body: ReversalRequest,
    caller: Caller = Depends(can_write), conn=Depends(get_conn),
):
    return ledger.reverse(conn, caller, tx_id, body.reason)
