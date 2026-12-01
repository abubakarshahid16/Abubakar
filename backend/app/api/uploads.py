"""A large upload sent in parts: start, send a part, see what arrived, finish, cancel (owner order of 2 Dec 2026).

The checks are the one-request upload's own (`documents.upload_preflight`): an identity, a known role, the
admin role configured and disciplines the caller may choose - run when the upload starts, so nothing is sent
for an upload that would be refused, and again when it is finished, because grants can change in between.
The finished file goes through `upload.ingest`, the one ingest path, and ends with `documents.upload_finish`,
so its grants, its filing and its answer are exactly a one-request upload's.

Only the person who started an upload (or an administrator) sees, continues or cancels it; anyone else gets
the same "not found" as an id that never existed.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from .. import access, errors, schemas
from .. import upload as upload_mod
from .. import upload_sessions as sessions
from ..api_utils import _require_identity_to_write
from .documents import upload_finish, upload_grants, upload_preflight

router = APIRouter()

_REFUSALS = {
    403: {
        "model": schemas.ErrorEnvelope,
        "description": "Not the person who started the upload",
    },
    507: {"model": schemas.ErrorEnvelope, "description": "Not enough free disk space"},
    **schemas.ERRORS_400,
    **schemas.ERRORS_401,
    **schemas.ERRORS_404,
    **schemas.ERRORS_409,
    **schemas.ERRORS_422,
}


def _refuse(exc: sessions.SessionError) -> HTTPException:
    return HTTPException(
        status_code=exc.status, detail=errors.safe_error(exc.code, exc.message)
    )


def _own(
    session_id: str, scope: access.AccessScope, *, to_continue: bool = False
) -> sessions.Session:
    """The upload, for its owner or an administrator; anyone else gets "not found". `to_continue` (send a part,
    finish): the owner only. An administrator may look at someone's upload and cancel it, never finish it as
    them: the finished document's grants are the uploader's."""
    _require_identity_to_write(scope)
    try:
        session = sessions.load(session_id)
    except sessions.SessionError as exc:
        raise _refuse(exc) from exc
    if session is None or not sessions.visible_to(
        session,
        user_id=scope.user_id,
        unrestricted=scope.unrestricted,
        is_admin=scope.is_admin,
    ):
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(
                errors.NOT_FOUND,
                "This upload was not found. Choose the file again to start over.",
            ),
        )
    if to_continue and not scope.unrestricted and session.owner != scope.user_id:
        raise HTTPException(
            status_code=403,
            detail=errors.safe_error(
                errors.UPLOADER_ONLY,
                "Only the person who started this upload can continue or finish it.",
            ),
        )
    return session


def _progress(session: sessions.Session) -> dict:
    got = sessions.received(session)
    answer = sessions.result(session)
    received_bytes = sum(sessions.expected_part_size(session, n) for n in got)
    if answer is not None:
        got, received_bytes = list(range(session.total_chunks)), session.size
    return {
        "id": session.id,
        "name": session.name,
        "size": session.size,
        "chunk_bytes": session.chunk_bytes,
        "total_chunks": session.total_chunks,
        "received": got,
        "received_bytes": received_bytes,
        "finished": answer is not None,
        "result": answer,
    }


@router.post("/api/uploads", response_model=schemas.UploadProgress, responses=_REFUSALS)
def start_upload(
    body: schemas.UploadStart, scope: access.AccessScope = Depends(access.current_scope)
):
    """Start an upload in parts. Refused here, before any part is sent, for every reason the one-request
    upload would refuse it before storing: no identity, an unknown role, disciplines not the caller's, a
    file over the size limit."""
    upload_preflight(scope, body.disciplines, body.document_role)
    sessions.sweep()
    try:
        session = sessions.create(
            owner=scope.user_id,
            name=body.name,
            size=body.size,
            sha256=body.sha256,
            disciplines=body.disciplines,
            document_role=body.document_role,
            uploaded_from=body.uploaded_from,
        )
    except sessions.SessionError as exc:
        raise _refuse(exc) from exc
    return _progress(session)


@router.get(
    "/api/uploads/{upload_id}",
    response_model=schemas.UploadProgress,
    responses=_REFUSALS,
)
def upload_progress(
    upload_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    """Which parts arrived, so the page continues an upload after a dropped connection or a reload."""
    sessions.sweep()
    session = _own(upload_id, scope)
    sessions.touch(session)
    return _progress(session)


@router.put(
    "/api/uploads/{upload_id}/chunks/{part}",
    response_model=schemas.UploadPartStored,
    responses=_REFUSALS,
)
async def put_upload_part(
    upload_id: str,
    part: int,
    request: Request,
    sha256: str = Header(..., alias="X-Chunk-Sha256"),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Store one part (the raw bytes as the body; its SHA-256 in `X-Chunk-Sha256`). Read as it arrives and
    written straight to disk. A part sent twice is accepted again; a part whose bytes or size do not match
    is refused and not kept."""
    session = _own(upload_id, scope, to_continue=True)
    try:
        had = await sessions.put_part(session, part, sha256, request.stream())
    except sessions.SessionError as exc:
        raise _refuse(exc) from exc
    return {
        "part": part,
        "already_had": had,
        "received_count": len(sessions.received(session)),
    }


@router.post(
    "/api/uploads/{upload_id}/complete",
    response_model=schemas.UploadProgress,
    responses=_REFUSALS,
)
def complete_upload(
    upload_id: str,
    body: schemas.UploadFinish | None = None,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Finish: the parts, read in order as one file, go through the one ingest path with the whole-file
    check code given at the start. Asked again after a lost answer, it gives the same answer.

    The page sends who the person NOW wants the file visible to: a choice that differs from the one the upload
    started with is refused (the file is never granted to a discipline the person has since unticked)."""
    session = _own(upload_id, scope, to_continue=True)
    if sessions.result(session) is not None:
        return _progress(session)
    if body is not None and (
        (
            body.disciplines is not None
            and sorted({d for d in body.disciplines if d}) != session.disciplines
        )
        or (body.uploaded_from or None) != (session.uploaded_from or None)
    ):
        raise HTTPException(
            status_code=409,
            detail=errors.safe_error(
                errors.INVALID_PARAMETER,
                "Who may see this file changed after the upload started. Start the upload again.",
            ),
        )
    admin_role, discipline_roles = upload_preflight(
        scope, session.disciplines, session.document_role
    )
    try:
        reader = sessions.begin_finish(session)
    except sessions.SessionError as exc:
        raise _refuse(exc) from exc
    try:
        try:
            row, job_id, duplicate_of = upload_mod.ingest(
                reader,
                session.name,
                expected_sha256=session.sha256,
                grants=upload_grants(scope, admin_role, discipline_roles),
            )
        finally:
            reader.close()
    except upload_mod.UploadError as exc:
        # The whole file is refused (changed, not a PDF, too large ...): its parts are useless, so they go.
        sessions.cancel(session)
        status = 422 if exc.code == errors.UPLOAD_CHANGED else 400
        # The one-request upload's own code and sentence (`not_pdf`, `too_large`, `unsupported_office` ...).
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": errors.redact(exc.message)},
        ) from exc
    except Exception:
        # an unexpected failure: the parts stay, and finishing can be tried again
        sessions.release_finish(session)
        raise
    try:
        answer = upload_finish(
            scope,
            row,
            job_id,
            duplicate_of,
            admin_role=admin_role,
            discipline_roles=discipline_roles,
            document_role=session.document_role,
            uploaded_from=session.uploaded_from,
        )
    except Exception:
        sessions.release_finish(session)
        raise
    try:
        sessions.end_finish(
            session,
            schemas.UploadAccepted.model_validate(answer).model_dump(mode="json"),
        )
    except Exception:
        # The document is stored with its grants; only the bookkeeping failed. Without the marker a repeated
        # finish ingests again, finds the duplicate and answers it - never "busy" until a restart.
        sessions.release_finish(session)
        raise
    return _progress(session)


@router.delete(
    "/api/uploads/{upload_id}",
    response_model=schemas.UploadCancelled,
    responses=_REFUSALS,
)
def cancel_upload(
    upload_id: str, scope: access.AccessScope = Depends(access.current_scope)
):
    """Cancel: this upload's own temporary parts are removed. A document already stored is not touched."""
    session = _own(upload_id, scope)
    if sessions.result(session) is not None:
        # Finished: the document is stored, and cancelling would wrongly say nothing was kept.
        raise HTTPException(
            status_code=409,
            detail=errors.safe_error(
                errors.UPLOAD_BUSY,
                "This upload is already finished, so the document is kept. Delete it from the list if it is not wanted.",
            ),
        )
    if sessions.finishing(session):
        raise HTTPException(
            status_code=409,
            detail=errors.safe_error(
                errors.UPLOAD_BUSY,
                "This upload is being finished and can no longer be cancelled.",
            ),
        )
    sessions.cancel(session)
    return {"cancelled": True}
