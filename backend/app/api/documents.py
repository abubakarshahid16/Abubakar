"""Documents: upload, list, read, delete, the ingest steps and the bulk role change.

Moved out of main.py with no logic change (planner order 73, #692; system map target structure).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import JSONResponse

from .. import (
    access,
    document_derived,
    document_names,
    document_refs,
    errors,
    merged_split,
    merged_state,
    merged_view,
    ocr_box_import,
    orphan_guard,
    readable_refs,
    reading_state,
    schemas,
    sealed_delete,
    stored_paths,
)
from .. import admin as admin_mod
from .. import chunker as chunk_mod
from .. import classification as classification_mod
from .. import document_copies
from .. import document_kind as document_kind_mod
from .. import extract as extract_mod
from .. import fts_index as keyword_mod
from .. import ingest as ingest_mod
from .. import (
    reading_control as reading_control_mod,
)
from .. import reports as reports_mod
from .. import review as review_mod
from .. import submittal_review as submittal_review_mod
from .. import table_consistency as table_consistency_mod
from .. import technical_queries as technical_queries_mod
from .. import upload as upload_mod
from ..api_utils import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    _require_identity_to_write,
    reject_unknown_params,
    require_document,
)
from ..config import settings
from ..db import connect

router = APIRouter()


@router.get("/api/documents/upload-disciplines", response_model=schemas.UploadDisciplines,
            responses={**schemas.ERRORS_401})
def upload_disciplines(scope: access.AccessScope = Depends(access.current_scope)):
    """The disciplines this caller may make an upload visible to (#609), and
    the default: their own. Empty and not required with authentication off."""
    if scope.user_id is None:
        _require_identity_to_write(scope)
        return {"required": False, "choices": [], "default": []}
    return {"required": True, **access.upload_discipline_choices(scope.user_id)}


@router.post("/api/documents", response_model=schemas.UploadAccepted,
             responses={**schemas.ERRORS_400, **schemas.ERRORS_401, **schemas.ERRORS_422})
async def upload_document(
    file: UploadFile = File(...),
    disciplines: list[str] | None = Form(None),
    uploaded_from: str | None = Form(None),
    document_role: str | None = Form(None),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Accept an identified upload, visible to the disciplines it names (#609).

    With an identity, at least one discipline is required and is checked
    BEFORE the bytes are stored, so no document is left visible to nobody.
    With authentication off every caller reads every document and grants
    decide nothing, so none are asked for or written."""
    admin_role, discipline_roles = upload_preflight(scope, disciplines, document_role)
    try:
        row, job_id, duplicate_of = upload_mod.ingest(
            file.file, file.filename or "", grants=upload_grants(scope, admin_role, discipline_roles))
    except upload_mod.UploadError as e:
        return JSONResponse(
            status_code=400,
            content={"code": e.code, "message": e.message, "detail": e.detail},
        )
    return upload_finish(scope, row, job_id, duplicate_of, admin_role=admin_role,
                         discipline_roles=discipline_roles, document_role=document_role,
                         uploaded_from=uploaded_from)


def upload_preflight(scope: access.AccessScope, disciplines: list[str] | None,
                     document_role: str | None) -> tuple[str | None, list[str]]:
    """The checks every upload passes BEFORE any byte is stored: an identity, a known role, the admin role
    configured, and disciplines this caller may choose. Shared by the one-request upload and the resumable
    one (`api/uploads.py`), which runs it when the upload starts and again before it is finished.
    Returns (admin role id, discipline role ids); both empty with sign-in off."""
    _require_identity_to_write(scope)
    if document_role is not None and document_role not in classification_mod.ROLES:
        raise HTTPException(status_code=422, detail=errors.safe_error(errors.INVALID_PARAMETER, "unknown document role"))
    admin_role: str | None = None
    discipline_roles: list[str] = []
    if scope.user_id is not None:
        try:
            admin_role, _uploader_is_admin = access.upload_admin_role(scope.user_id)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        try:
            discipline_roles = access.resolve_upload_disciplines(scope.user_id, disciplines)
        except access.UploadDisciplineRefused as exc:
            raise HTTPException(status_code=422, detail=errors.safe_error(
                errors.INVALID_PARAMETER, str(exc))) from exc
    return admin_role, discipline_roles


def upload_grants(scope: access.AccessScope, admin_role: str | None,
                  discipline_roles: list[str]) -> upload_mod.UploadGrants | None:
    """The grants `upload.ingest` writes with a new document's row (#79); None with sign-in off."""
    if admin_role is None or scope.user_id is None:
        return None
    return upload_mod.UploadGrants(admin_role, discipline_roles, scope.user_id)


def upload_finish(scope: access.AccessScope, row, job_id: str | None, duplicate_of: str | None, *,
                  admin_role: str | None, discipline_roles: list[str], document_role: str | None,
                  uploaded_from: str | None) -> dict:
    """After `upload.ingest` stored (or matched) the file: grants, the filing of a held query attachment,
    the upload context, and the answer. Shared by both upload routes, so a resumable upload ends exactly
    like a one-request upload."""
    filed_now = duplicate_of is not None and technical_queries_mod.file_if_unfiled_attachment(
        duplicate_of, scope, document_role)  # a paper held as an unfiled technical-query attachment: this upload FILES it, on purpose
    # A new document's grants were written by `upload.ingest` with its row (#79).
    if duplicate_of is not None and not (scope.may_read(duplicate_of) or filed_now):
        return {"document": None, "job_id": "", "duplicate_of": None,
                "awaiting_grant": True}
    # Order 14 lane E (switch inside): only for a new upload or a duplicate this caller may read (R99, rule 5): a caller who
    # cannot read the held document writes no kind row, no role suggestion and no upload context onto it.
    document_kind_mod.after_upload(row["id"], uploaded_from, duplicate_of is not None)
    # A new upload is readable by its uploader at once: an engineer may only
    # choose their own disciplines, and an administrator holds every document.
    return {
        "document": upload_mod.to_api(row),
        "job_id": job_id or "",
        "duplicate_of": duplicate_of,
        "awaiting_grant": False,
    }


@router.get(
    "/api/document-reading",
    response_model=reading_state.DocumentReadings,
    tags=["documents"],
)
def document_reading(scope: access.AccessScope = Depends(access.current_scope)) -> dict:
    """What was read of each document this caller may read: counts and places, as the status
    line shows them. Empty with `one_checked_definition_enabled` off (`reading_state`)."""
    return {"documents": reading_state.readable(scope)}


def review_statuses(ids: list[str]) -> dict[str, str]:
    """FTU-1: THE review status of each document the route already selected for this caller (the list and the single route alike):
    `submittal_review.review_status_for`, the latest run's status, `not_reviewed` when there is no run."""
    got = submittal_review_mod.review_status_for(ids, allowed_document_ids=frozenset(ids))
    return {d: got.get(d, "not_reviewed") for d in ids}


def last_complete_reviews(ids: list[str]) -> dict[str, str]:
    """P8: when each document's newest complete review finished (`submittal_review.last_complete_review_for`); absent when none."""
    return submittal_review_mod.last_complete_review_for(ids, allowed_document_ids=frozenset(ids))


@router.get("/api/documents", response_model=list[schemas.Document],
            responses=schemas.ERRORS_422)
def list_documents(request: Request, response: Response,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
    sort: str = Query("uploaded_at"),
    direction: str = Query("desc"),
    q: str | None = Query(None, max_length=200),
    status: str | None = Query(None),
    document_role: list[str] | None = Query(None),
    exclude_role: list[str] | None = Query(None),
    discipline: list[str] | None = Query(None),
    equipment_type: list[str] | None = Query(None),
    project: list[str] | None = Query(None),
    kind: list[str] | None = Query(None, max_length=30, description="what a paper is: the Documents page's type buttons"),
    scope: access.AccessScope = Depends(access.current_scope),
):
    reject_unknown_params(request, {"limit", "offset", "sort", "direction", "q",
                                    "status", "document_role", "exclude_role", "discipline",
                                    "equipment_type", "project", "kind"})
    sort_columns = {"uploaded_at": "uploaded_at", "filename": document_names.shown_sql(""),
                    "status": "status", "size_bytes": "size_bytes"}
    if sort not in sort_columns:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, "sort must be one of: uploaded_at, filename, status, size_bytes"))
    if direction not in {"asc", "desc"}:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, "direction must be asc or desc"))
    if status is not None and status not in schemas.DocStatus.__args__:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, "unknown document status"))
    for role in (*(document_role or ()), *(exclude_role or ())):
        # Refused at the boundary, like every other vocabulary on this route.
        # An unknown role would otherwise match nothing and read to the user as
        # "there are no contractor submittals" rather than "that is not a role".
        if role not in schemas.DocumentRole.__args__:
            raise HTTPException(status_code=422, detail=errors.safe_error(
                errors.INVALID_PARAMETER, "unknown document role"))
    # THE METADATA FILTER, AND THE ONE PLACE IT IS APPLIED.
    #
    # It goes through `classification.restrict`, which intersects the matched
    # ids with the scope and returns a NARROWER scope - never an id set
    # assembled here. Two consequences that are the whole point:
    #   * a filter can only ever shrink what this route may see, so no
    #     combination of query parameters can reveal a document the caller
    #     holds no grant for (mutation M11 flips the & to a | and this route's
    #     permission tests fail);
    #   * a filter that matches NOTHING yields an empty scope rather than
    #     falling back to the corpus, because the caller asked for a role and
    #     an empty answer is the honest one (mutation M14).
    wanted = classification_mod.ScopeFilter(
        disciplines=tuple(discipline or ()),
        roles=tuple(document_role or ()),
        equipment_types=tuple(equipment_type or ()),
        projects=tuple(project or ()),
        kinds=tuple(kind or ()),
    )
    readable_scope = scope  # what the caller may open: the filter below narrows the LIST, not what a row may name
    scope, metadata_filtered = classification_mod.restrict(scope, wanted)
    conn = connect()
    # Filtered IN THE QUERY, not after it. Selecting every document and
    # dropping the unauthorised ones in Python would work here because there is
    # no LIMIT - but it is the same shape as the retrieval defect fixed in the
    # previous commit, and the next person to add pagination to this route
    # would silently turn it into that bug. The scope belongs in the WHERE
    # clause on principle, not because this particular query needs it.
    allowed = sorted(scope.allowed_document_ids)
    # `unrestricted` means "grants do not narrow this caller"; it does NOT mean
    # "ignore the id set". A metadata filter narrows an unrestricted scope's
    # id set while carrying `unrestricted` through untouched (see
    # classification.restrict), so skipping the IN clause on `unrestricted`
    # alone would apply the filter for ordinary users and silently drop it for
    # an administrator - the filter working everywhere except where it is least
    # likely to be noticed.
    enumerate_ids = metadata_filtered or not scope.unrestricted or bool(scope.query_attachment_ids)  # an unfiled technical-query attachment is never listed
    if enumerate_ids and not allowed:
        response.headers["X-Total-Count"] = "0"
        response.headers["X-Limit"] = str(limit)
        response.headers["X-Offset"] = str(offset)
        return []
    if not enumerate_ids:
        where: list[str] = []
        params: list[object] = []
    else:
        marks = ",".join("?" * len(allowed))
        where = [f"id IN ({marks})"]
        params = list(allowed)
    now = document_copies.aside(conn)  # a paper held twice is one row; a copy whose kept paper is not in this list (not readable) stays
    second = [c for c, kept in now.items() if kept in scope.allowed_document_ids]
    if second:
        where.append("id NOT IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(second))
    if q:
        where.append(f"(LOWER(filename) LIKE ? OR LOWER({document_names.shown_sql('')}) LIKE ?"
                     " OR id IN (SELECT c.kept_id FROM document_copies c JOIN documents d ON d.id = c.document_id"
                     " WHERE c.document_id IN (SELECT value FROM json_each(?)) AND LOWER(d.filename) LIKE ?))")  # or by its copy's name
        words = f"%{q.strip().lower()}%"
        params.extend([words, words, json.dumps([c for c in second if c in scope.allowed_document_ids]), words])
    if status:
        where.append("status = ?")
        params.append(status)
    if exclude_role:
        # Only ever NARROWS what the scope allowed (an extra AND). A paper with no role recorded has no classification row or an
        # empty role, so it stays in the list: a review page that excludes only rule books still shows it.
        marks = ",".join("?" * len(exclude_role))
        where.append(
            "id NOT IN (SELECT document_id FROM document_classification"
            f" WHERE document_role IN ({marks}))"
        )
        params.extend(exclude_role)
    where_sql = " AND ".join(where) or "1 = 1"
    total = conn.execute(f"SELECT COUNT(*) FROM documents WHERE {where_sql}", params).fetchone()[0]
    order = f"{sort_columns[sort]} {'ASC' if direction == 'asc' else 'DESC'}"
    rows = conn.execute(
        f"SELECT * FROM documents WHERE {where_sql} ORDER BY {order}, id LIMIT ? OFFSET ?",
        [*params, limit, offset],
    ).fetchall()
    # Excluded PAGES carried on the list, so the card can warn without a
    # second request. The Documents screen said "3 excluded" for chunks and
    # said nothing at all about a dropped page that held an entire clause.
    dropped = {
        r["document_id"]: dict(r)
        for r in conn.execute(
            """SELECT document_id,
                      COUNT(*) AS pages_excluded,
                      COALESCE(SUM(text_length), 0) AS characters_dropped,
                      COALESCE(SUM(clause_headings), 0) AS pages_with_clause_headings
               FROM exclusions WHERE scope = 'page' GROUP BY document_id"""
        )
    }
    # The submittal-review columns the Documents page shows, and the REVIEW
    # STATUS, which is derived from review_runs rather than stored (see
    # schemas.ReviewStatus). Fetched for this page of rows only - a join would
    # be fine here too, but the review tables are owned by another module and
    # this keeps the authority for "has it been reviewed" in that module.
    page_ids = [row["id"] for row in rows]
    review_status = review_statuses(page_ids)
    last_complete = last_complete_reviews(page_ids)
    metadata = {}
    if page_ids:
        marks = ",".join("?" * len(page_ids))
        metadata = {
            r["document_id"]: dict(r)
            for r in conn.execute(
                f"""SELECT document_id, document_role, document_number, title,
                           revision, equipment_type, project, discipline,
                           superseded_by
                    FROM document_classification
                    WHERE document_id IN ({marks})""", page_ids)
        }
    # THE FULL CLASSIFICATION, ON THE LIST. The Documents page used to ask
    # `GET /documents/{id}/classification` once per document (about 100
    # requests on every load). The ids here are exactly the rows this caller's
    # scope already selected above, so nothing is added to what they may read.
    # A document with no classification row gets the same empty record the
    # single route returns.
    classifications = classification_mod.of_documents(page_ids)
    # WP008: a merged PDF's split, a part's place in it
    merged = merged_view.fields_for(page_ids, scope)
    out = []
    for row in rows:
        doc = upload_mod.to_api(row) | merged.get(row["id"], {})
        doc["classification"] = {
            **(classifications.get(row["id"]) or classification_mod.empty_record(row["id"])),
            "document_id": row["id"]}
        meta = metadata.get(row["id"], {})
        for field in ("document_role", "document_number", "title", "revision",
                      "equipment_type", "project", "superseded_by"):
            # Null renders as nothing. Absent metadata and a null column are
            # the same answer - not recorded - and neither becomes a default.
            doc[field] = meta.get(field)
        doc["review_status"] = review_status[row["id"]]
        doc["last_complete_review_at"] = last_complete.get(row["id"])
        info = dropped.get(row["id"], {})
        doc["pages_excluded"] = info.get("pages_excluded", 0)
        doc["pages_excluded_characters"] = info.get("characters_dropped", 0)
        doc["pages_excluded_with_clause_headings"] = info.get(
            "pages_with_clause_headings", 0
        )
        out.append(doc)
    # rule 5: a row may point at the paper that replaced it; one the caller may not open is counted, never named
    readable_refs.hide_superseded(out + [d["classification"] for d in out], readable_scope.allowed_document_ids)
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Limit"] = str(limit)
    response.headers["X-Offset"] = str(offset)
    return out


def _refuse_in_flight(conn, document_id: str) -> None:
    """A general review running or queued for this document (its paper, a book on its list, its Round 2's earlier revision):
    409, nothing removed (`sealed_delete.in_flight`)."""
    if busy := sealed_delete.in_flight(conn, document_id):
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.DOCUMENT_IN_REVIEW, sealed_delete.IN_FLIGHT_WORDS, document_id=document_id) | {"review_run_ids": busy})


@router.delete("/api/documents/{document_id}", response_model=schemas.DeletedDocument,
               responses={**schemas.ERRORS_400, **schemas.ERRORS_404, **schemas.ERRORS_422})
def delete_document(document_id: str, request: Request, confirm: bool = Query(False),
    acknowledge_orphaned_findings: bool = Query(False),
    scope: access.AccessScope = Depends(access.current_scope),
    _admin: dict | None = Depends(admin_mod.current_admin),
):
    """Remove a document and everything derived from it.

    ADMIN ONLY (r2 S1): a READ grant lets a caller see a document, not destroy
    it. A non-admin gets the admin surface's silent 404.

    Requires confirm=true - a destructive endpoint should not fire on a
    mistyped URL. Removes chunks, pages, vectors, exclusions, jobs, cached
    page images and the stored PDF.

    B38: deleting a STANDARD cascades into its requirement rows. If review
    findings cite them, the attempt is recorded and refused (409) unless
    acknowledge_orphaned_findings=true.

    Deleting a SUBMITTAL (a contractor's datasheet) cascades directly over
    `review_findings.document_id ... ON DELETE CASCADE` (review.py) - every
    CRS finding ever recorded against it. Same guard, same flag, checked
    over that column instead of `standard_requirements`.
    """
    reject_unknown_params(request, {"confirm", "acknowledge_orphaned_findings"})
    doc = require_document(document_id, scope)
    if not confirm:
        # owner, 16 Dec 2026: the confirmation says what happens to the general reviews (`sealed_access`): cleared or sealed
        reviews_words, reviews = sealed_delete.confirm_words(connect(), document_id)
        return JSONResponse(
            status_code=400,
            content={"detail": errors.safe_error(
                errors.CONFIRM_REQUIRED,
                f"pass confirm=true to delete; this cannot be undone. {reviews_words}",
                document_id=document_id,
            )} | {"filename": doc["filename"], "retrievable_chunks": doc["chunk_count"], "reviews_words": reviews_words,
                  **reviews},
        )

    _refuse_in_flight(connect(), document_id)  # asked again inside the delete's own write lock, below
    if rules := document_derived.refusal(connect(), document_id):  # rules a person decided on are never erased
        raise HTTPException(status_code=409, detail=errors.safe_error(errors.ORPHANING_REFUSED, rules, document_id=document_id))
    # B38, BEFORE anything is removed: a refusal must leave the document whole.
    orphan_guard.check(
        "document_delete", requirement_where="standard_document_id = ?",
        params=(document_id,), document_id=document_id,
        acknowledge=acknowledge_orphaned_findings,
        actor={"id": scope.user_id} if scope.user_id else None)
    # Same guard, the SUBMITTAL side: review_findings.document_id cascades
    # directly, not through standard_requirements - see orphan_guard.py.
    orphan_guard.check_submittal_delete(
        "submittal_delete", document_id=document_id,
        acknowledge=acknowledge_orphaned_findings,
        actor={"id": scope.user_id} if scope.user_id else None)

    # Reports quote this document: their FILES go, their ROWS stay (the record survives). Every file is only LISTED here and
    # removed after the transaction commits: a refused delete (a foreign key that restricts it) leaves every file in place.
    conn = connect()
    report_paths = reports_mod.report_paths_citing(conn, document_id)
    citing_pdfs = document_refs.citing_report_files(document_id)  # #1053: read before the cascade nulls the citation
    removed = {"review_pdfs_of_citing_submittals": len(citing_pdfs)}
    actor = {"id": scope.user_id, "email": (_admin or {}).get("email")} if scope.user_id else None
    # The keyword tables' schema step runs a script, and a script COMMITS whatever the transaction already holds: it runs
    # before the transaction, so a refused delete rolls back everything (the erased text included).
    keyword_mod.ensure_schema(conn)
    ocr_box_import.allow_delete_after_document(conn)  # schema only: an OCR box may go once its document is gone
    with conn:
        if not conn.in_transaction:  # the write lock first: no review starts between the in-flight check and the delete
            conn.execute("BEGIN IMMEDIATE")
        _refuse_in_flight(conn, document_id)
        reports_mod.suppress_reports_citing(conn, document_id)
        removed.update(document_refs.erase_document_text(  # #436: its copied text goes too
            conn, document_id, doc["filename"], actor=actor))
        removed["canonical_field_names"] = document_refs.forget_quotes(conn, document_id)  # #437, before the chunk cascade
        removed["contract_reading_notes"] = document_refs.forget_reading_notes(conn, document_id)  # W19 section reader
        removed["drawing_rows"] = document_refs.forget_drawing_rows(conn, document_id)  # goal 11: tags, sheets, line readings
        removed["document_parts"] = document_refs.forget_document_parts(conn, document_id)  # picture and table readings
        # owner, 16 Dec 2026 (`sealed_access`): an unsigned general review of this paper is cleared in place, a signed or issued
        # one is sealed, a review resting on it as a rule book is sealed, a saved checklist naming it is retired
        sealing = sealed_delete.plan(conn, document_id)
        removed["reviews_cleared"] = len(sealing["clear"])
        removed["review_rows_cleared"] = sealed_delete.clear_unsigned(conn, sealing["clear"])
        removed["review_rows_cleared"] += sealed_delete.clear_earlier(conn, sealing["clear_earlier"])
        removed["reviews_sealed"] = len(sealing["seal_paper"]) + len(sealing["seal_book"]) + len(sealing["seal_earlier"])
        removed["checklists_retired"] = sealed_delete.retire_checklists(conn, sealing["checklists"])
        removed.update(document_derived.forget(conn, document_id))  # the older tables' text (owner, 16 Dec 2026)
        keyword_mod.delete_document_rows(conn, document_id)  # every keyword table, the labelled one too
        for table in ("chunk_vectors", "exclusions", "chunks", "pages", "jobs"):
            cur = conn.execute(f"DELETE FROM {table} WHERE document_id = ?", (document_id,))
            removed[table] = cur.rowcount
        cur = conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        removed["documents"] = cur.rowcount
        removed["ocr_box"] = document_derived.forget_ocr_boxes(conn, document_id)
        # The record of the delete commits with the delete (ids and counts only); the seal rows name it.
        audit_id = document_refs.record_document_deleted(conn, document_id, removed, actor=actor)
        sealed_delete.seal(conn, document_id, sealing, audit_id)

    for path in [*report_paths, *citing_pdfs]:  # only now: the delete has committed
        path.unlink(missing_ok=True)
    files_removed = 0
    for stored in upload_mod.stored_files(Path(stored_paths.local(doc["stored_path"]))):
        if stored.exists():
            stored.unlink()
            files_removed += 1
    if (cache := settings.data_dir / "page_images").exists():
        for img in cache.glob(f"{doc['sha256'][:16]}_*.png"):
            img.unlink()
            files_removed += 1
    converted = settings.data_dir / "word_pdf" / f"{doc['sha256']}.pdf"  # a Word file's cached page conversion (`word_render`)
    if re.fullmatch(r"[0-9a-f]{64}", str(doc["sha256"])) and converted.exists():
        converted.unlink()
        files_removed += 1
    files_removed += review_mod.remove_report_files(document_id) + removed.pop("review_pdfs_of_citing_submittals")  # #437, #1053: audited, not in the response

    return {
        "deleted": document_id,
        "filename": doc["filename"],
        "rows_removed": removed,
        "files_removed": files_removed,
    }


@router.get("/api/documents/{document_id}", response_model=schemas.Document,
            responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def get_document(document_id: str, request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    reject_unknown_params(request, set())
    require_document(document_id, scope)
    row = connect().execute(
        "SELECT * FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    merged = merged_view.fields_for([document_id], scope)[document_id]
    doc = upload_mod.to_api(row) | merged
    # FTU-1: the list's own derivation, never the schema's default "not_reviewed" for every paper
    doc["review_status"] = review_statuses([document_id])[document_id]
    doc["last_complete_review_at"] = last_complete_reviews([document_id]).get(document_id)
    return doc


def _refuse_split(doc) -> None:
    """WP008: a merged file split into its documents is kept as the original and never read in itself; its
    documents are. Reading it again would index every page twice."""
    if doc["status"] == "split_into_parts" or merged_split.unfinished(doc["id"]):
        raise HTTPException(
            status_code=409,
            detail=errors.safe_error(
                errors.INVALID_PARAMETER,
                "this file was split into separate documents; read those in instead",
            ),
        )


@router.post(
    "/api/documents/{document_id}/split",
    response_model=schemas.SplitAccepted,
    responses={
        **schemas.ERRORS_401,
        403: {
            "model": schemas.ErrorEnvelope,
            "description": "Only an administrator or the person who uploaded it may split it",
        },
        **schemas.ERRORS_404,
        **schemas.ERRORS_409,
        **schemas.ERRORS_422,
    },
)
def split_document(
    document_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """WP008: accept the offer to split a file that looks like several documents put together. An administrator or
    the uploader; the worker splits it the same way as an automatic split. Nothing is deleted."""
    reject_unknown_params(request, set())
    _require_identity_to_write(scope)
    require_document(document_id, scope)
    if not merged_view.may_split(connect(), document_id, scope):
        raise HTTPException(
            status_code=403,
            detail=errors.safe_error(
                errors.INVALID_PARAMETER,
                "only an administrator or the person who uploaded it may split this file",
            ),
        )
    try:
        total = merged_split.accept_offer(document_id, scope.user_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=409,
            detail=errors.safe_error(errors.INVALID_PARAMETER, str(exc)),
        ) from exc
    return {"document_id": document_id, "parts_total": total}


@router.post(
    "/api/documents/{document_id}/split/withdraw",
    response_model=schemas.SplitAccepted,
    responses={
        **schemas.ERRORS_401,
        403: {
            "model": schemas.ErrorEnvelope,
            "description": "Only an administrator or the person who accepted it may stop the split",
        },
        **schemas.ERRORS_404,
        **schemas.ERRORS_409,
        **schemas.ERRORS_422,
    },
)
def withdraw_split(
    document_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """WP008: stop an accepted split that has not finished. The file stays one searchable document; the documents
    already split off stay in the library."""
    reject_unknown_params(request, set())
    _require_identity_to_write(scope)
    require_document(document_id, scope)
    conn = connect()
    plan = merged_state.plan_row(conn, document_id)
    if plan is None or not merged_view.may_withdraw(plan, scope):
        raise HTTPException(
            status_code=403,
            detail=errors.safe_error(
                errors.INVALID_PARAMETER,
                "only an administrator or the person who accepted it may stop this split",
            ),
        )
    try:
        merged_state.withdraw(conn, document_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=409,
            detail=errors.safe_error(errors.INVALID_PARAMETER, str(exc)),
        ) from exc
    return {"document_id": document_id, "parts_total": plan["parts_total"]}


@router.get(
    "/api/documents/{document_id}/parts",
    response_model=list[schemas.MergedPart],
    responses={**schemas.ERRORS_404, **schemas.ERRORS_422},
)
def merged_parts(
    document_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """WP008: the parts a merged PDF was split into, in page order; empty for any other document."""
    reject_unknown_params(request, set())
    require_document(document_id, scope)
    return merged_view.parts(document_id, scope)


@router.post("/api/documents/{document_id}/extract", response_model=schemas.ExtractResult,
             responses=schemas.ERRORS_404)
def extract(document_id: str,
    scope: access.AccessScope = Depends(access.current_scope),
    _admin: dict | None = Depends(admin_mod.current_admin),
):
    """Extract pages in batches. Resumes from the last completed batch."""
    _refuse_split(require_document(document_id, scope))
    return extract_mod.extract_document(document_id)


def _may_control_reading(scope: access.AccessScope, document_id: str) -> None:
    """The person who uploaded the document (its grants name them), or an administrator. Sign-in off: anyone."""
    if scope.is_admin:
        return
    uploaded = scope.user_id is not None and connect().execute(
        "SELECT 1 FROM document_role_access WHERE document_id = ? AND granted_by = ? LIMIT 1",
        (document_id, scope.user_id)).fetchone() is not None
    if not uploaded:
        raise HTTPException(status_code=403, detail=errors.safe_error(
            errors.UPLOADER_ONLY,
            "Only the person who uploaded this document, or an administrator, can stop or restart its reading.",
            document_id=document_id))


_READING_REFUSALS = {
    **schemas.ERRORS_404, **schemas.ERRORS_401, **schemas.ERRORS_409,
    403: {"model": schemas.ErrorEnvelope, "description": "Not the uploader and not an administrator"},
}


@router.post("/api/documents/{document_id}/stop-reading", response_model=schemas.ReadingControl,
             responses=_READING_REFUSALS)
def stop_reading(document_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """Stop reading a document that is still being read (owner order of 2 Dec 2026). The file stays stored with
    every page read so far; `read-again` continues from there (`reading_control`)."""
    _require_identity_to_write(scope)
    require_document(document_id, scope)
    _may_control_reading(scope, document_id)
    try:
        outcome = reading_control_mod.stop(document_id)
    except reading_control_mod.NotStoppable as exc:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.READING_NOT_STOPPABLE, exc.message, document_id=document_id)) from exc
    message = ("Reading stopped. The file and the pages read so far are kept."
               if outcome == "stopped" else
               "Stopping. The reading ends when the step it is doing now is finished. A long step can take some minutes.")
    return {"document_id": document_id, "status": outcome, "message": message}


@router.post("/api/documents/{document_id}/read-again", response_model=schemas.ReadingControl,
             responses=_READING_REFUSALS)
def read_again(document_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """Read a stopped document again, from where it stopped: pages already read are not read twice."""
    _require_identity_to_write(scope)
    require_document(document_id, scope)
    _may_control_reading(scope, document_id)
    try:
        reading_control_mod.read_again(document_id)
    except reading_control_mod.NotStoppable as exc:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.READING_NOT_STOPPABLE, exc.message, document_id=document_id)) from exc
    return {"document_id": document_id, "status": "extracting",
            "message": "Reading again. It continues from where it stopped."}


@router.post("/api/documents/{document_id}/chunk", response_model=schemas.ChunkResult,
             responses=schemas.ERRORS_404)
def chunk(document_id: str, force: bool = Query(False),
    acknowledge_orphaned_findings: bool = Query(False),
    scope: access.AccessScope = Depends(access.current_scope),
    _admin: dict | None = Depends(admin_mod.current_admin),
):
    """Chunk an extracted document.

    Short-circuits when the document already has chunks and its content has
    not changed, matching how /extract resumes rather than redoing work.
    Pass force=true to rebuild. B38: a rebuild that would cascade away
    requirement rows review findings cite is refused (409) unless
    acknowledge_orphaned_findings=true.
    """
    _refuse_split(require_document(document_id, scope))
    return chunk_mod.chunk_document(
        document_id, force=force,
        acknowledge_orphaned_findings=acknowledge_orphaned_findings)


@router.post("/api/documents/{document_id}/embed", response_model=schemas.EmbedResult,
             responses=schemas.ERRORS_404)
def embed(document_id: str,
    scope: access.AccessScope = Depends(access.current_scope),
    _admin: dict | None = Depends(admin_mod.current_admin),
):
    """Embed any retrievable chunks that do not yet have a vector."""
    _refuse_split(require_document(document_id, scope))
    worker = ingest_mod.get_worker()
    embedded = worker.embed_pending(document_id)
    worker._finish_if_embedded(document_id)
    row = connect().execute(
        "SELECT chunk_count, embedded_count, status, indexed_at FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    return {
        "document_id": document_id,
        "embedded_this_run": embedded,
        "embedded_count": row["embedded_count"],
        "chunk_count": row["chunk_count"],
        "status": row["status"],
        "indexed_at": row["indexed_at"],
    }


@router.post("/api/documents/{document_id}/index-keyword",
             response_model=schemas.KeywordIndexResult, responses=schemas.ERRORS_404)
def index_keyword(document_id: str,
    scope: access.AccessScope = Depends(access.current_scope),
    _admin: dict | None = Depends(admin_mod.current_admin),
):
    """Build the keyword index for one document. Needs no vectors."""
    _refuse_split(require_document(document_id, scope))
    return keyword_mod.index_document(document_id)


@router.get(
    "/api/documents/{document_id}/table-consistency",
    response_model=table_consistency_mod.TableConsistency,
    responses={**schemas.ERRORS_404, **schemas.ERRORS_422},
)
def document_table_consistency(
    document_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Internal consistency of the document's numeric tables (#531): bands that
    overlap or leave a gap, a Total that is not the sum, a column that is not
    its own stated formula. Each finding names the page, chunk, rows and cells.
    It never says a table is consistent: `checks_run` says what was checked and
    a table with nothing to check is counted as such. Scope: the caller's
    grants (404 for a document they may not read)."""
    reject_unknown_params(request, set())
    require_document(document_id, scope)
    return table_consistency_mod.check_document(
        document_id, allowed_document_ids=scope.allowed_document_ids
    )


@router.post("/api/documents/bulk/role", response_model=schemas.BulkRoleResult,
             responses={**schemas.ERRORS_404, **schemas.ERRORS_422,
                        207: {"model": schemas.BulkRoleResult,
                              "description": "Some documents were not updated; "
                                             "`failed` names each one"}})
def bulk_set_document_role(
    body: schemas.BulkRoleUpdate,
    request: Request,
    response: Response,
    scope: access.AccessScope = Depends(access.current_scope),
    actor: dict | None = Depends(admin_mod.current_admin),
):
    """Set one role on many documents. THE SAME PERMISSION, N TIMES.

    THE GATE IS NOT LOOSENED FOR BULK, and that is the only interesting thing
    about this route. `admin_mod.current_admin` is the identical dependency
    `put_document_classification` uses, and `require_document(id, scope)` is
    run for EVERY id rather than once for the first or not at all. A bulk
    endpoint is the classic place for an authorisation check to become a
    formality - it is written once, the loop is inside, and nobody notices that
    the loop does not re-ask. Here the loop IS the asking.

    Unknown and out-of-scope ids get the SAME `not_found` answer, for the
    reason `require_document` gives: a distinct refusal for "exists but not
    yours" is an existence oracle, and it would be a worse one here than
    anywhere else - a caller could probe forty ids per request.

    NOT ALL-OR-NOTHING, DELIBERATELY. The valid documents are written and the
    invalid ones are named. A bulk action's ids come from a list the person has
    been looking at for a while, and the common failure is one document deleted
    in another tab; refusing the other thirty-nine because of it makes them
    redo the selection to achieve exactly what this request already could. The
    status goes to 207 when anything failed, so a client that checks only the
    status code still cannot read a partial write as a complete one.

    It sets the ROLE ALONE (`classification.set_role`), not a classification.
    Reusing the PUT would replace the whole record and wipe the title, revision
    and project on every document selected - a bulk action must not destroy
    metadata that nobody asked it to touch.

    NOT ACCESS CONTROL (rule 5). A role says what a document is for; the grant
    tables say who may read it, and nothing here writes one.
    """
    reject_unknown_params(request, set())
    # Order-preserving dedup. The same id twice is a UI that double-counted,
    # not a request to write twice, and leaving it would report the document
    # once as updated and once as unchanged in the same response.
    ids = list(dict.fromkeys(body.document_ids))

    updated: list[str] = []
    unchanged: list[str] = []
    failed: list[dict] = []
    for document_id in ids:
        try:
            require_document(document_id, scope)
        except HTTPException:
            failed.append({"document_id": document_id, "reason": "not_found"})
            continue
        changed = classification_mod.set_role(document_id, body.document_role)
        (updated if changed else unchanged).append(document_id)

    if failed:
        response.status_code = 207
    # One audit row for the request, not one per document: this was a single
    # decision by a single person, and forty rows would bury the next one.
    # Ids are counted rather than listed - `detail` is response-safe only.
    admin_mod._audit(
        "documents.role_bulk_set", actor, "document", None,
        detail=(f"{body.document_role}: {len(updated)} changed, "
                f"{len(unchanged)} already held it, {len(failed)} not found "
                f"of {len(ids)} requested"))
    return {"document_role": body.document_role, "requested": len(ids),
            "updated": updated, "unchanged": unchanged, "failed": failed}


def _may_edit_names(scope: access.AccessScope, document_id: str) -> dict | None:
    """The library-metadata capability (the admin capability, as for a classification change), asked AFTER the read check:
    a document outside the caller's access answers 404 and is never named; a reader without the capability answers 403."""
    require_document(document_id, scope)
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail=errors.safe_error(
            errors.EDITOR_ONLY, "renaming a document needs the library editor permission"))
    if not scope.user_id:
        return None
    row = connect().execute("SELECT id, email FROM users WHERE id = ?", (scope.user_id,)).fetchone()
    return dict(row) if row else {"id": scope.user_id}


@router.patch("/api/documents/{document_id}/name", response_model=schemas.DocumentName,
              responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def rename_document(document_id: str, body: schemas.DocumentNameUpdate,
                    scope: access.AccessScope = Depends(access.current_scope)):
    """Correct the NAME SHOWN for a document. Display only: the id, checksum, stored file, index, grants, role,
    classification, citations and review runs are untouched. The old name goes to the history with who and when."""
    actor = _may_edit_names(scope, document_id)
    try:
        result = document_names.rename(document_id, body.name, (actor or {}).get("id"))
    except document_names.InvalidName as exc:
        raise HTTPException(status_code=422, detail=errors.safe_error(errors.INVALID_PARAMETER, str(exc))) from exc
    if result["changed"]:
        admin_mod._audit("documents.rename", actor, "document", document_id, detail="shown name changed")
    return result


@router.get("/api/documents/{document_id}/name-history", response_model=schemas.DocumentNameHistory,
            responses={**schemas.ERRORS_404})
def document_name_history(document_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """Every rename of the shown name, oldest first (who, when, was, now). Readable by anyone who may read the document."""
    row = require_document(document_id, scope)
    return {"document_id": document_id, "shown_name": document_names.shown(row),
            "history": document_names.history(document_id)}
