"""The project in 3D (owner, 27 Dec 2026; `project_view`).

    GET /api/project-view               may this person open it, and for an administrator who else may.
    GET /api/project-view/page          the visual itself, as text for the page's closed frame; 404 for who may not open it.
    GET /api/project-view/card-picture  the still picture of the Dashboard card; 404 for who may not open the view, or when there is none.
    GET /api/project-view/sign-in-picture   the still picture behind the sign-in page: open to everybody, it is shown before sign-in.
    GET /api/project-view/film          the short silent film over both pictures: as open as the picture behind the sign-in page.
    GET /api/project-view/name          the project's name, for the same page and as open: that one line and nothing else.
    PUT /api/project-view/people/{id}   an administrator lets one person open it, or takes it back.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import access, errors, project_view, schemas
from ..api_utils import _require_identity_to_write, reject_unknown_params

router = APIRouter()


class ProjectNameOut(BaseModel):
    #: None: this computer holds no name
    name: str | None = None


class ProjectViewPerson(BaseModel):
    id: str
    name: str
    allowed: bool


class ProjectViewOut(BaseModel):
    #: False: no visual on this computer, switched off, or this person may not open it; which of these is not said
    open: bool
    #: may this person say who opens it
    may_set: bool = False
    people: list[ProjectViewPerson] = []


class ProjectViewAllowed(BaseModel):
    allowed: bool


def _missing(what: str) -> HTTPException:
    return HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, what))


def _kept(request: Request, file, media_type: str, storing: str) -> Response:
    """A picture or film the browser keeps and only asks about: 304 while its copy is still the one here, so that it is not sent again at
    every opening of the page. A part of a film that is asked for is sent as asked."""
    answer = FileResponse(file, media_type=media_type, headers={"Cache-Control": storing}, stat_result=os.stat(file))
    known = [t.strip().removeprefix("W/") for t in request.headers.get("if-none-match", "").split(",")]
    if answer.headers["etag"] not in known:
        return answer
    return Response(status_code=304, headers={k: answer.headers[k] for k in ("etag", "last-modified", "cache-control")})


def _shown(scope: access.AccessScope) -> dict:
    if not project_view.here() or not project_view.may_open(scope):
        return {"open": False}
    return {"open": True, "may_set": scope.is_admin, "people": project_view.people() if scope.is_admin else []}


@router.get("/api/project-view", response_model=ProjectViewOut, responses={**schemas.ERRORS_401})
def project_view_state(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)  # signed in: the same 401 as everywhere
    reject_unknown_params(request, set())
    return _shown(scope)


@router.get("/api/project-view/page", response_class=FileResponse, responses={200: {"content": {"text/plain": {}}}, **schemas.ERRORS_401})
def project_view_page(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    if not project_view.here() or not project_view.may_open(scope):
        raise _missing("there is no 3D view to open")
    # plain text on purpose (see `project_view`): no copy is kept by the browser for the next person at this computer
    return FileResponse(project_view.path(), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store"})


@router.get("/api/project-view/card-picture", response_class=FileResponse, responses={200: {"content": {"image/jpeg": {}}}, **schemas.ERRORS_401})
def project_view_card_picture(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    picture = project_view.still(project_view.CARD_PICTURE)
    if picture is None or not project_view.here() or not project_view.may_open(scope):
        raise _missing("there is no picture to show")
    return _kept(request, picture, "image/jpeg", "private, no-cache")


@router.get(
    "/api/project-view/sign-in-picture",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}, 204: {"description": "there is no picture"}},
)
def project_view_sign_in_picture(request: Request):
    """Answers without a sign-in, as the name does: one fixed picture with no name or figure in it. 204: there is none, which is no fault."""
    reject_unknown_params(request, set())
    picture = project_view.still(project_view.SIGN_IN_PICTURE)
    if picture is None:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return _kept(request, picture, "image/jpeg", "no-cache")


@router.get(
    "/api/project-view/film",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}}}, 204: {"description": "there is no film"}},
)
def project_view_film(request: Request):
    """Answers without a sign-in, like the picture it plays over, and in parts, as a browser asks for a film. 204: there is none."""
    reject_unknown_params(request, set())
    film = project_view.film()
    if film is None:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return _kept(request, film, "video/mp4", "no-cache")


@router.get("/api/project-view/name", response_model=ProjectNameOut)
def project_view_name(request: Request):
    """Shown before sign-in (owner, 27 Dec 2026): the one line an administrator of this computer put there."""
    reject_unknown_params(request, set())
    return {"name": project_view.name()}


@router.put("/api/project-view/people/{user_id}", response_model=ProjectViewOut, responses={**schemas.ERRORS_401})
def project_view_allow(user_id: str, body: ProjectViewAllowed, request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    if not scope.is_admin:
        raise HTTPException(status_code=403, detail="only an administrator can do this")
    if not project_view.allow(user_id, body.allowed, scope.user_id):
        raise _missing("there is no such account")
    return _shown(scope)
