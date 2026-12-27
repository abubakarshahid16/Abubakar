"""Speech for the question box (owner, 25 Dec 2026; `heard`). Nothing here asks the assistant: the words go back to the person's box.

    GET  /api/assistant/voice   the languages this computer can read by itself; none: the screen shows no microphone.
    POST /api/assistant/voice   one recording (WAV, 16 kHz, mono, 16 bit, one minute at most) and the words in it. Neither is kept.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from .. import access, heard, project_news, schemas
from ..api_utils import _require_identity_to_write, reject_unknown_params

router = APIRouter()


class VoiceOut(BaseModel):
    languages: list[str]


class HeardOut(BaseModel):
    text: str


@router.get("/api/assistant/voice", response_model=VoiceOut, responses={**schemas.ERRORS_401})
def voice(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    return {"languages": heard.ready()}


@router.post("/api/assistant/voice", response_model=HeardOut, responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
async def hear(request: Request, language: str = "en-US", scope: access.AccessScope = Depends(access.current_scope)):
    _require_identity_to_write(scope)
    reject_unknown_params(request, {"language"})
    if not heard.ready():
        raise HTTPException(status_code=404, detail="this computer cannot turn speech into text")
    sound = bytearray()
    async for part in request.stream():
        sound += part
        if len(sound) > heard.MOST_BYTES:
            raise HTTPException(status_code=422, detail="Speak for one minute at most.")
    try:
        text = await run_in_threadpool(heard.hear, bytes(sound), language if language in heard.ready() else heard.ready()[0])
        return {"text": await run_in_threadpool(lambda: heard.put_right(text, standards=heard.standards_of(scope), names=" ".join(project_news.words())))}
    except heard.NotHeard as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
