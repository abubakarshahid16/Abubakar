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
    waiting: int


class LibraryHealth(BaseModel):
    of_documents: int = Field(description="every document held: the boundary of every count here")
    stale_vector_documents: int
    stale_vectors: int
    re_embed_queue: ReEmbedQueue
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
    return {**library_health.counts(), "classify": library_classify.progress()}


@router.post("/api/admin/library-health/re-embed", response_model=ReEmbedQueued)
def library_health_re_embed(actor: dict | None = Depends(admin_mod.current_admin)) -> dict:
    return library_health.queue_stale(actor_user_id=(actor or {}).get("id"), why="administrator")


@router.post("/api/admin/library-health/classify", response_model=ClassifyStarted)
def library_health_classify(body: ClassifyAsk, actor: dict | None = Depends(admin_mod.current_admin)) -> dict:
    started = library_classify.start_in_background(body.limit, user_id=(actor or {}).get("id"))
    return {
        "started": started,
        "words": (
            f"Started: up to {body.limit} documents, one at a time, read by the Claude app connected to this computer."
            if started
            else "A classification run is already going; this one was not started."
        ),
    }
