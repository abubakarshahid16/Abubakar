"""The Administration page's Library health section (owner, 16 Dec 2026).

GET  /api/admin/library-health: counts of the whole library (`library_health.counts`): documents whose vectors dense search cannot
     use, the re-embed queue, documents with no kind (never routed, or waiting for an engineer), and classification gaps; and the
     classification backfill's progress (`library_classify.progress`). Counts only, never a title or an id.
POST /api/admin/library-health/re-embed: queue the stale documents for the worker's own embed step (idempotent).
POST /api/admin/library-health/classify: start one classification backfill run on its own line (`library_classify`): code steps
     first, then ONE reasoning step on the Claude app connected to this computer (never the local model, never the Claude API).
Administrators only (`admin.current_admin`: anyone else gets the same 404 as every admin route).
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import admin as admin_mod
from .. import library_classify, library_health

router = APIRouter()


class ReEmbedQueue(BaseModel):
    queued: int
    running: int
    done: int
    poisoned: int


class ClassifyPasses(BaseModel):
    done: int
    refused: int
    not_eligible: int
    not_read: int


class ClassifyProgress(BaseModel):
    running: bool
    done_this_run: int
    last_reason: str | None = None
    passes: ClassifyPasses
    waiting: int | None = None


class LibraryHealth(BaseModel):
    count_error: str | None = Field(None, description="the plain reason the last count failed and when it is tried again")
    counting: bool = Field(False, description="true while the counts are worked out in the background (null counts: ask again)")
    of_documents: int | None = Field(None, description="every document held: the boundary of every count here")
    stale_vector_documents: int | None = None
    stale_vectors: int | None = None
    re_embed_queue: ReEmbedQueue | None = None
    kind_not_routed: int | None = None
    kind_needs_engineer: int | None = None
    kind_suggested: int | None = None
    kind_confirmed: int | None = None
    no_subjects: int | None = None
    no_equipment_type: int | None = None
    no_equipment_tags: int | None = None
    no_discipline: int | None = None
    no_standard_family: int | None = None
    classify: ClassifyProgress


class ReEmbedQueued(BaseModel):
    stale_documents: int
    queued: int
    already_queued: int


class ClassifyAsk(BaseModel):
    limit: int = Field(50, ge=1, le=1000, description="at most this many documents in this run, one at a time")


class ClassifyStarted(BaseModel):
    started: bool
    words: str


@router.get("/api/admin/library-health", response_model=LibraryHealth)
def library_health_counts(_admin: dict | None = Depends(admin_mod.current_admin)) -> dict:
    """Answers at once: the last finished count, or a shell that says "counting" while the first one runs in the background, or the
    plain reason the count failed and when it is tried again (at most once a minute)."""
    value, running, failed = library_health.cached(lambda: {**library_health.counts(), "classify": library_classify.progress()})
    error = None
    if failed is not None and not running:
        again = time.strftime("%H:%M", time.localtime(failed["wall"] + library_health.CACHE_SECONDS))
        error = f"The library could not be counted ({failed['reason']}). It is tried again at {again}."
    if value is None:
        state = library_classify._STATE
        return {"counting": error is None, "count_error": error, "classify": {
            "running": bool(state.get("running")), "done_this_run": int(state.get("done") or 0),
            "last_reason": state.get("last_reason"), "passes": {"done": 0, "refused": 0, "not_eligible": 0, "not_read": 0},
            "waiting": None}}
    live = {"running": bool(library_classify._STATE.get("running")), "done_this_run": int(library_classify._STATE.get("done") or 0),
            "last_reason": library_classify._STATE.get("last_reason")}  # the run's own state is cheap and always current
    return {**value, "classify": {**value["classify"], **live}, "counting": running, "count_error": error}


@router.post("/api/admin/library-health/re-embed", response_model=ReEmbedQueued)
def library_health_re_embed(actor: dict | None = Depends(admin_mod.current_admin)) -> dict:
    out = library_health.queue_stale(actor_user_id=(actor or {}).get("id"), why="administrator")
    library_health.forget()
    return out


@router.post("/api/admin/library-health/classify", response_model=ClassifyStarted)
def library_health_classify(body: ClassifyAsk, actor: dict | None = Depends(admin_mod.current_admin)) -> dict:
    started = library_classify.start_in_background(body.limit, user_id=(actor or {}).get("id"))
    library_health.forget()
    return {
        "started": started,
        "words": (
            f"Started: up to {body.limit} documents, one at a time, read by the Claude app connected to this computer."
            if started
            else "A classification run is already going; this one was not started."
        ),
    }
