"""READING A TECHNICAL QUERY'S ATTACHMENT PICTURES through the Claude app connected to this computer (owner, 1 Dec 2026, WORK
PACKAGE 007 AUTHORIZATION, purpose 2: "... Word and PDF attachments, tables, formulas, drawings and pictures"; CLAUDE.md rule 1).

Once per attachment, in the query's background preparation (`technical_query_jobs.run_job`), never while a person waits: the
pictures stored in a Word attachment and the pages of a PDF attachment that hold a drawing, a diagram, a graph, a picture,
equations or a scan are handed to the app as images, one at a time, and what it reads is stored in the common store
(`document_parts`, method claude_mcp, with the app's AI mark, `aim_review_gate.AI_MARK`), exactly as a review reads its paper (`aim_review.parts.read`
is reused as it is). From there the readings reach the query's Claude-app draft as labelled context (`technical_query_material`),
never as a source, never as the author's words.

What may go: only THIS query's own attachments the caller may send (`technical_query_material.own_attachment_ids`), never a
blocked one (the client's register by name or checksum), declared with `claude_approved.technical_query_lane(...,
own_attachments=...)` and recorded in the query's consent record (`technical_query_claude.record`) BEFORE anything is handed over.
Only the connected app (`claude_host.HostProvider`, USD 0), never the Claude API: the gate lets a query's own attachments through
only inside the app's own check (`claude_app_lane`). Nothing is asked while a review step waits for the app, and one pass stops
after `BUDGET_SECONDS`: what is left stays "not read yet" with that reason and is read on a later pass.
"""

from __future__ import annotations

import json
import logging
import time
from types import SimpleNamespace

from . import claude_host
from . import reasoning_provider as rp

log = logging.getLogger(__name__)

STEP = "tq_attachment_picture"
#: The longest one pass may spend asking the app (the rest is read on a later pass and says so meanwhile).
BUDGET_SECONDS = 600
WHY_LATER = "not read yet: the query's picture reading stopped (time, Stop, or a review waiting for the app); read on a later pass"
#: The reasons the review's reader stores when it is stopped; for a query they mean `WHY_LATER`.
_STOPPED_REASONS = ("not read: the review was stopped",)
SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string"},
        "reading": {"type": "string"},
        "not_understood": {"type": "string"},
    },
    "required": ["kind", "reading", "not_understood"],
}


def _image(png: bytes) -> rp.PageImage:
    """The reader hands PNG bytes (`part_reading.to_png`); a packet carries a `PageImage` (base64)."""
    import base64

    return rp.PageImage(
        media_type="image/png",
        data=base64.b64encode(png).decode("ascii"),
        width=0,
        height=0,
    )


class _AppReader:
    """The review's picture-reader contract (`ask`, `meter`, `engine`) answered by the connected Claude app for ONE query."""

    def __init__(self) -> None:
        from .aim_review import host_model

        self.engine = (
            host_model.ENGINE
        )  # the reuse of `aim_review.parts.read` asks the app only for this engine
        self.meter = SimpleNamespace(calls=[])

    def ask(self, *, step: str, model: str, system: str, cached: str | None, prompt: str, carries, max_tokens: int,
            effort: str | None = None, images: tuple[bytes, ...] = ()):  # fmt: skip
        from . import claude_approved

        del model, effort
        docs = frozenset(str(c) for c in carries or ())
        packet = rp.Packet(prompt=prompt, system=system + (cached or ""), num_ctx=8192, num_predict=int(max_tokens), step=STEP,
                           images=tuple(_image(i) for i in images), json_schema=SCHEMA)  # fmt: skip
        with (
            claude_approved.carrying(docs),
            claude_approved.technical_query_lane(docs, own_attachments=docs),
        ):
            response = claude_host.HostProvider(
                claude_host.TECHNICAL_QUERY, step=STEP
            ).reason(packet)
        self.meter.calls.append(
            SimpleNamespace(model=response.model_tag, step=step, ok=True)
        )
        try:
            answer = json.loads(response.text)
        except ValueError:
            return None
        return answer if isinstance(answer, dict) else None


def _relabel_stopped(conn, document_id: str) -> None:
    """A part the review's reader stored as stopped says, for a query, why and that it will be read later."""
    from . import document_parts as DP

    with conn:
        conn.execute(
            f"UPDATE {DP.TABLE} SET reason = ? WHERE document_id = ? AND state = ? AND reason IN "
            f"({','.join('?' for _ in _STOPPED_REASONS)})",
            (WHY_LATER, document_id, DP.REFUSED, *_STOPPED_REASONS),
        )


def read(
    query_id: str, allowed_document_ids, user_id: str | None, *, stop=None
) -> dict:
    """Read the pictures of this query's own attachments through the app; counts by state, or {"skipped": why}. Never raises: a
    break leaves the parts "not read" with their reason, and the query goes on as before."""
    from . import claude_approved, technical_query_claude, technical_query_material
    from .aim_review import parts
    from .db import connect

    ready, why = claude_host.ready(claude_host.TECHNICAL_QUERY)
    if not ready:
        return {"skipped": why}
    if not parts.on():
        return {"skipped": "picture reading is switched off"}
    if claude_host.busy_with_review():
        return {"skipped": "a review step is waiting for the Claude app"}
    try:
        with connect() as conn:
            own = sorted(d for d in technical_query_material.own_attachment_ids(conn, query_id, allowed_document_ids)
                         if not technical_query_material._blocked(conn, d))  # fmt: skip
            if not own:
                return {"skipped": "no attachment to read"}
            technical_query_claude.record(
                conn, query_id, frozenset(own), user_id
            )  # before anything is handed over
        deadline = time.monotonic() + BUDGET_SECONDS

        def stopped() -> bool:
            return (
                time.monotonic() > deadline
                or (stop is not None and stop())
                or claude_host.busy_with_review()
            )

        reader, counts = _AppReader(), {}
        for doc in own:
            with connect() as conn:
                pages = {int(r[0]): str(r[1] or "") for r in conn.execute(
                    "SELECT page_no, text FROM pages WHERE document_id = ?", (doc,))}  # fmt: skip
                with claude_approved.technical_query_lane({doc}, own_attachments={doc}):
                    parts.read(
                        conn,
                        doc,
                        SimpleNamespace(pages=pages),
                        reader,
                        cancelled=stopped,
                    )
                _relabel_stopped(conn, doc)
                from . import document_parts as DP

                for kind, by in DP.counts(
                    DP.of(conn, doc, DP.file_sha(conn, doc) or "")
                ).items():
                    for state, n in by.items():
                        counts[f"{kind} {state}"] = counts.get(f"{kind} {state}", 0) + n
        return counts
    except Exception as exc:  # noqa: BLE001 - never a failed query: the parts stay "not read" and say why
        log.warning("technical query pictures: stopped (%s)", type(exc).__name__)
        return {"skipped": f"stopped ({type(exc).__name__})"}
