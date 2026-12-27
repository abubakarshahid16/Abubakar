"""GET /api/admin/running: is every background job at work, is the mailbox read, how old is the backup (`background_watch`).
Administrators only; anyone else gets the same 404 as on every administration route."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import admin as admin_mod
from .. import background_watch

router = APIRouter()


class StartedAgain(BaseModel):
    what: str
    times: int = Field(description="in the last hour")
    last: str


class Running(BaseModel):
    problems: list[str] = Field(description="fixed plain sentences; empty: all is well")
    started_again: list[StartedAgain]
    backup: str
    backup_at: str | None = None


@router.get("/api/admin/running", response_model=Running)
def running(_admin: dict | None = Depends(admin_mod.current_admin)) -> dict:
    return background_watch.state()
