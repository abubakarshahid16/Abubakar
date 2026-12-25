"""A MERGED PDF IS SPLIT INTO ITS DOCUMENTS, inside the normal upload path (WP008, owner 2 Dec 2026).

Before: a file holding many documents combined (a "combine files" export, a correspondence bundle) became ONE
library document: one name, one page range, and a letter inside it could not be found as itself.

NOW, in the ingest worker (never in the upload request: a 4,600-page file must not hold it), at the first pass of a
newly stored PDF (`ingest.IngestionWorker.process`, nothing read yet):

  1. DETECT. Read every page's text once (under `pdf_guard`, a short batch at a time) and the file's outline;
     `merged_detect.plan` decides. Not merged: the plan says 'single' and the file is read in exactly as before.
  2. AUTOMATIC OR OFFER. Only the combine-files signature (file-name bookmarks covering every page from page 1)
     is split by itself. Anything else that looks merged (footer restarts, other bookmarks) is read in WHOLE as
     before and its plan kept as an OFFER: the Documents card asks "Split it into N documents?", and an
     administrator or the uploader may accept (`accept_offer`, POST /api/documents/{id}/split). The worker then
     splits it the same way; the merged file moves to `split_into_parts`, so search and counts stop using it.
     No chunk or row is deleted.
  3. PLAN. Every part with its page range IN THE PARENT, its method, a name, an incomplete note; and whether the
     library already holds it (`merged_dedupe`: every page with the same words) or holds an earlier revision.
  4. SPLIT. Each part not already held is copied page for page (PyMuPDF `insert_pdf`; the merged file is never
     rewritten) and goes through the SAME `upload.ingest` as a person's upload, at BACKFILL priority. `ingest`
     links the new row to its part IN THE SAME TRANSACTION as the row is written (`link_child`), with exactly
     its parent's read grants: a part is never a document this split did not create, never without grants, and
     never wider than its parent. A file the library already held (same bytes) is recorded as held, never
     adopted, never given a grant or a role; held under other access, it is counted, never named.
  5. FINISH. The merged file is kept as the original evidence: status `split_into_parts`.

RESUMABLE: a part's row is 'planned' until its child is linked; a restart takes the next planned part. Deleting the
merged file mid-split stops the split at the next part. ONE SPLIT AT A TIME (`_ONE_SPLIT`). The way back:
MERGED_PDF_SPLIT_ENABLED=false. Reverting this code: a merged file already split stays `split_into_parts`, a status
older code does not know, so its worker reads it in again WHOLE (its parts stay as their own documents).
Nothing here sends anything or logs document text; the plan holds counts and page numbers.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pymupdf

from . import (
    access,
    job_queue,
    merged_dedupe,
    merged_detect,
    merged_names,
    merged_state,
    pdf_guard,
    states,
    stored_paths,
)
from .config import settings
from .db import connect
from .quality import normalise_text

log = logging.getLogger(__name__)

SINGLE, MERGED, OFFER, KEPT_WHOLE = "single", "merged", "offer", "kept_whole"
PLANNED, WRITTEN, DUPLICATE = "planned", "written", "duplicate"
#: Pages read, or copied, per hold of the PyMuPDF lock: short holds, so page images stay quick meanwhile.
SCAN_BATCH = 32
COPY_BATCH = 64

_ONE_SPLIT = threading.Lock()
_progress: dict | None = None
_Beat = Callable[[], None]


class SplitStopped(Exception):
    """The merged file, or this part's plan, is gone: the split stops and no row is left behind."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def progress() -> dict | None:
    """The split under way, as counts only (the ingestion status shows "parts done of N")."""
    return dict(_progress) if _progress else None


def keep_whole(conn, document_id: str, reason: str) -> None:
    """Record that this file is read in whole, never split (a technical-query attachment is read as sent)."""
    conn.execute(
        "INSERT OR IGNORE INTO merged_pdf_plans (document_id, outcome, facts_json, checked_at) VALUES (?, ?, ?, ?)",
        (document_id, KEPT_WHOLE, json.dumps({"reason": reason}), _now()),
    )


def _plan_row(conn, document_id: str):
    return merged_state.plan_row(conn, document_id)


def unfinished(document_id: str) -> bool:
    """A split being carried out now (`merged_state.active`): never one stopped, switched off or given up."""
    conn = connect()
    row = conn.execute(
        "SELECT * FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    return merged_state.active(_plan_row(conn, document_id), row)


def _is_plain_pdf(stored: str) -> bool:
    from . import upload

    path = Path(stored_paths.local(stored))
    # A missing file is left to extraction, which records "stored file is missing" as it always did.
    return (
        path.suffix.lower() == ".pdf"
        and path.exists()
        and upload.image_original(path) is None
    )


def wanted(row) -> bool:
    """True when this document's pass must detect (a new PDF) or carry out a split (decided, not finished)."""
    if not settings.merged_pdf_split_enabled:
        return False
    plan = _plan_row(connect(), row["id"])
    if plan is not None:
        return merged_state.active(plan, row)
    return (
        not row["pages_done"]
        and not row["chunk_count_total"]
        and _is_plain_pdf(row["stored_path"])
    )


# ------------------------------------------------------------------------------------------------ detect


#: The top of a page kept while scanning, to name a part from its own first page (`merged_names`).
HEAD_CHARS = 1500


def scan(path: str, beat: _Beat = lambda: None) -> tuple[list, list, list, list]:
    """The outline, each page's "Page N of M" marks, each page's text key and the top of each page (to name a part
    that starts there). Nothing else of the page text is kept."""
    marks: list[list[tuple[int, int]]] = []
    keys: list[bytes | None] = []
    heads: list[str] = []
    with pdf_guard.opened(path) as pdf:
        with pdf_guard.held():
            toc = pdf.get_toc(simple=True)
            count = pdf.page_count
        for start in range(0, count, SCAN_BATCH):
            with pdf_guard.held():
                texts = [
                    normalise_text(pdf.load_page(n).get_text("text") or "")
                    for n in range(start, min(start + SCAN_BATCH, count))
                ]
            for text in texts:
                marks.append(merged_detect.footer_marks(text))
                keys.append(merged_dedupe.page_key(text))
                heads.append(text[:HEAD_CHARS])
            beat()
    return toc, marks, keys, heads


def _is_query_attachment(conn, document_id: str) -> bool:
    if (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='query_attachments'"
        ).fetchone()
        is None
    ):
        return False
    return (
        conn.execute(
            "SELECT 1 FROM query_attachments WHERE document_id = ?", (document_id,)
        ).fetchone()
        is not None
    )


def _library_comparable(conn, document_id: str) -> bool:
    """Compare with the library only when the parent's readers are known (or access is off)."""
    if settings.auth_mode == access.AUTH_DISABLED:
        return True
    return (
        conn.execute(
            "SELECT 1 FROM document_role_access WHERE document_id = ?", (document_id,)
        ).fetchone()
        is not None
    )


def part_names(parts, heads: list[str]) -> list[str]:
    """Each part's name: its bookmark when that is a file name, else what its own first page says it is
    (`merged_names.from_page`), else "Part N, merged pages X-Y". Never the same name twice."""
    names = []
    firsts = [heads[p.first_page - 1] if p.first_page - 1 < len(heads) else "" for p in parts]
    running = merged_names.running_lines(firsts)
    for number, (part, head) in enumerate(zip(parts, firsts, strict=True), start=1):
        if part.title and merged_detect.FILE_NAME.search(part.title):
            names.append(part.title)
            continue
        names.append(
            merged_names.from_page(head, running)
            or merged_names.fallback(number, part.first_page, part.last_page)
        )
    return merged_names.unique(names)


def _record(
    conn, row, decided: merged_detect.Plan, facts: dict, heads: list[str]
) -> str:
    names = part_names(decided.parts, heads)
    outcome = SINGLE if not decided.merged else MERGED if decided.automatic else OFFER
    with conn:
        conn.execute(
            "INSERT INTO merged_pdf_plans (document_id, outcome, method, parts_total, facts_json, checked_at,"
            " finished_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (row["id"], outcome, decided.method, len(decided.parts), json.dumps(facts), _now(),
             _now() if outcome == SINGLE else None),
        )  # fmt: skip
        for number, (part, name) in enumerate(
            zip(decided.parts, names, strict=True), start=1
        ):
            conn.execute(
                "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title,"
                " incomplete_note) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (row["id"], number, part.first_page, part.last_page, part.method,
                 name, part.incomplete),
            )  # fmt: skip
    return outcome


def _decide(conn, row, beat: _Beat) -> bool:
    """Detect and store the plan. True when the file is split now (the combine-files signature)."""
    if _is_query_attachment(conn, row["id"]):
        with conn:
            keep_whole(
                conn, row["id"], "a technical-query attachment is read as it was sent"
            )
        return False
    if merged_state.part_of_a_part(conn, row["id"]):
        with conn:  # the grant triggers reach two levels: no third level is ever made
            keep_whole(
                conn,
                row["id"],
                "a document split off a split document is not split again",
            )
        return False
    started = time.monotonic()
    toc, marks, keys, heads = scan(stored_paths.local(row["stored_path"]), beat)
    decided = merged_detect.plan(toc, marks)
    facts = {**decided.facts, "seconds": round(time.monotonic() - started, 1)}
    outcome = _record(conn, row, decided, facts, heads)
    log.info(
        "merged pdf check: %s parts=%d outcome=%s",
        row["id"],
        len(decided.parts),
        outcome,
    )
    if outcome == MERGED:
        _mark_duplicates(conn, row["id"], keys, beat)
    return outcome == MERGED


def accept_offer(document_id: str, user_id: str | None = None) -> int:
    """A person accepted the offer: the worker splits the file the same way. Returns the number of parts.
    Raises LookupError when the file holds no offer (`merged_state.accept`)."""
    return merged_state.accept(connect(), document_id, user_id)


# ------------------------------------------------------------------------------------------------ duplicates


def _note(match: merged_dedupe.Match) -> str:
    if match.held.startswith("part:"):
        return match.note.replace(
            "a document already held", "an earlier part of this file"
        )
    return match.note


def _mark_duplicates(conn, parent_id: str, keys: list, beat: _Beat) -> None:
    """Per part: already held (every page the same: not read in), or a possible new revision (read in, noted)."""
    parts = conn.execute(
        "SELECT * FROM merged_pdf_parts WHERE parent_id = ? ORDER BY part_no",
        (parent_id,),
    ).fetchall()
    index = merged_dedupe.HeldIndex()
    if _library_comparable(conn, parent_id):
        sizes = {p["last_page"] - p["first_page"] + 1 for p in parts}
        index = merged_dedupe.held_index(conn, parent_id, sizes, beat)
    with conn:
        for part in parts:
            part_keys = keys[part["first_page"] - 1 : part["last_page"]]
            match = index.match(part_keys)
            if match is None or match.kind == merged_dedupe.REVISION:
                index.add(f"part:{part['part_no']}", part_keys)
            if match is None:
                continue
            sibling = (
                int(match.held.split(":")[1])
                if match.held.startswith("part:")
                else None
            )
            held = None if sibling else match.held
            if match.kind == merged_dedupe.REVISION:
                conn.execute(
                    "UPDATE merged_pdf_parts SET revision_of = ?, duplicate_note = ? WHERE parent_id = ? AND part_no = ?",
                    (held, _note(match), parent_id, part["part_no"]),
                )
                continue
            conn.execute(
                "UPDATE merged_pdf_parts SET state = ?, duplicate_of = ?, duplicate_of_part = ?, duplicate_note = ?,"
                " done_at = ? WHERE parent_id = ? AND part_no = ? AND state = ?",
                (DUPLICATE, held, sibling, _note(match), _now(), parent_id, part["part_no"], PLANNED),
            )  # fmt: skip


def _held_elsewhere(conn, parent_id: str, held_id: str) -> bool:
    """True when a reader of the merged file may not read the held twin: it is counted, never named or widened."""
    if settings.auth_mode == access.AUTH_DISABLED:
        return False
    readers = merged_dedupe.readers_of(conn, [parent_id, held_id])
    return not readers.get(parent_id, set()) <= readers.get(held_id, set())


def _as_held(conn, parent_id: str, part_no: int, held_id: str) -> None:
    """The same file is already held: never adopted, no grant, no role."""
    elsewhere = _held_elsewhere(conn, parent_id, held_id)
    note = "the same file is already held" + (
        " under other access" if elsewhere else ""
    )
    with conn:
        conn.execute(
            "UPDATE merged_pdf_parts SET state = ?, duplicate_of = ?, held_other_access = ?, duplicate_note = ?,"
            " done_at = ? WHERE parent_id = ? AND part_no = ? AND state = ?",
            (DUPLICATE, held_id, int(elsewhere), note, _now(), parent_id, part_no, PLANNED),
        )  # fmt: skip


# ------------------------------------------------------------------------------------------------ split


def _copy_pages(
    pdf, first_page: int, last_page: int, out_path: Path, beat: _Beat
) -> None:
    """Pages first..last (1-based) of the open merged file into a new PDF; the merged file is only read."""
    with pdf_guard.held():
        out = pymupdf.open()
    try:
        for start in range(first_page - 1, last_page, COPY_BATCH):
            with pdf_guard.held():
                out.insert_pdf(
                    pdf, from_page=start, to_page=min(start + COPY_BATCH, last_page) - 1
                )
            beat()
        with pdf_guard.held():
            out.save(str(out_path), garbage=1, deflate=True, no_new_id=True)
    finally:
        with pdf_guard.held():
            out.close()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _held_copy(sha256: str):
    """The document already holding these exact bytes, if any."""
    from . import upload

    return upload.find_by_hash(sha256)


def link_child(conn, split_part: tuple[str, int], child_id: str, sha256: str) -> None:
    """Called by `upload.ingest` INSIDE the transaction that writes the new row: the row becomes this part's child,
    with exactly its parent's grants. A part no longer planned (its merged file deleted, or taken) raises
    `SplitStopped`, and the new row is rolled back with it: no document is ever left unlinked or without grants."""
    parent_id, part_no = split_part
    linked = conn.execute(
        "UPDATE merged_pdf_parts SET state = ?, child_id = ?, child_sha256 = ?, done_at = ?"
        " WHERE parent_id = ? AND part_no = ? AND state = ? AND child_id IS NULL"
        " AND EXISTS (SELECT 1 FROM documents WHERE id = ?)"
        " AND EXISTS (SELECT 1 FROM merged_pdf_plans WHERE document_id = ? AND outcome = ?"
        " AND finished_at IS NULL AND error IS NULL)",
        (
            WRITTEN,
            child_id,
            sha256,
            _now(),
            parent_id,
            part_no,
            PLANNED,
            parent_id,
            parent_id,
            MERGED,
        ),
    ).rowcount
    if not linked:
        raise SplitStopped(
            f"part {part_no} of {parent_id} is no longer waiting to be written"
        )
    access.copy_grants(conn, parent_id, child_id)


def _one_part(conn, parent, part, pdf, beat: _Beat) -> None:
    from . import upload

    temp = settings.upload_dir / f".split-{parent['id']}-{part['part_no']}.pdf"
    sha = None
    try:
        _copy_pages(pdf, part["first_page"], part["last_page"], temp, beat)
        sha = _sha256(temp)
        held = _held_copy(sha)
        if held is not None:
            _as_held(conn, parent["id"], part["part_no"], held["id"])
            return
        with temp.open("rb") as fh:
            child, _job, twin = upload.ingest(
                fh,
                part["title"],
                priority=job_queue.PRIORITY_BACKFILL,
                split_part=(parent["id"], part["part_no"]),
            )
        # the same bytes arrived meanwhile from another upload: never adopted
        if twin is not None:
            _as_held(conn, parent["id"], part["part_no"], child["id"])
        else:
            pass_role(parent["id"])
    except SplitStopped:
        if sha is not None and upload.find_by_hash(sha) is None:
            (settings.upload_dir / f"{sha}.pdf").unlink(
                missing_ok=True
            )  # the stored copy of a rolled-back row
        raise
    finally:
        temp.unlink(missing_ok=True)


def _finish(conn, parent_id: str) -> bool:
    """The merged file moves to `split_into_parts`, only while its split is still running: a split a person stopped
    meanwhile (the plan is an offer again) is never finished, and the file stays one searchable document."""
    if not _still_running(conn, parent_id):
        return False
    status = conn.execute(
        "SELECT status FROM documents WHERE id = ?", (parent_id,)
    ).fetchone()["status"]
    states.check_transition(status, states.SPLIT_INTO_PARTS)
    facts = json.loads(_plan_row(conn, parent_id)["facts_json"])
    with conn:
        finished = conn.execute(
            "UPDATE merged_pdf_plans SET finished_at = ? WHERE document_id = ? AND outcome = ?"
            " AND finished_at IS NULL AND error IS NULL",
            (_now(), parent_id, MERGED),
        ).rowcount
        if (
            not finished
        ):  # stopped between the check and this transaction: nothing changes
            return False
        # a repeat of an earlier part points at what that part became: its own document, or the document it repeats
        conn.execute(
            "UPDATE merged_pdf_parts SET duplicate_of = (SELECT COALESCE(q.child_id, q.duplicate_of)"
            " FROM merged_pdf_parts q WHERE q.parent_id = merged_pdf_parts.parent_id"
            " AND q.part_no = merged_pdf_parts.duplicate_of_part)"
            " WHERE parent_id = ? AND duplicate_of_part IS NOT NULL",
            (parent_id,),
        )
        conn.execute(
            "UPDATE documents SET status = ?, page_count = ?, error_code = NULL, error_message = NULL WHERE id = ?",
            (states.SPLIT_INTO_PARTS, facts.get("pages"), parent_id),
        )
        conn.execute(
            "UPDATE jobs SET state = 'done', updated_at = ? WHERE document_id = ? AND stage IN ('extract', 'chunk')",
            (_now(), parent_id),
        )
    pass_role(parent_id)
    from . import admin_only_papers

    admin_only_papers.on_indexed(parent_id)  # it may repeat a contract paper or a letter that is held and closed
    return True


def _still_running(conn, parent_id: str) -> bool:
    """Read again before every part and before finishing: the merged file still exists and its split is still to be
    carried out (`merged_state.active`): never after a person stopped it, a switch-off or an error."""
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (parent_id,)).fetchone()
    return merged_state.active(_plan_row(conn, parent_id), row)


def _carry_out(conn, row, beat: _Beat, stopping: Callable[[], bool]) -> dict:
    global _progress
    if not json.loads(_plan_row(conn, row["id"])["facts_json"] or "{}").get(
        "duplicates_checked"
    ):
        # an accepted offer: checked now, and named again from what the app has read of its pages meanwhile
        _, _, keys, _ = scan(stored_paths.local(row["stored_path"]), beat)
        _mark_duplicates(conn, row["id"], keys, beat)
        _rename_from_read_pages(conn, row["id"])
    _mark_checked(conn, row["id"])
    parts = conn.execute(
        "SELECT * FROM merged_pdf_parts WHERE parent_id = ? ORDER BY part_no",
        (row["id"],),
    ).fetchall()
    _progress = {
        "parts_done": sum(1 for p in parts if p["state"] != PLANNED),
        "parts_total": len(parts),
    }
    try:
        with pdf_guard.opened(stored_paths.local(row["stored_path"])) as pdf:
            for part in parts:
                if part["state"] != PLANNED:
                    continue
                if stopping() or not _still_running(conn, row["id"]):
                    return {"merged": True, "finished": False, **_progress}
                try:
                    _one_part(conn, row, part, pdf, beat)
                except SplitStopped:
                    return {
                        "merged": True,
                        "finished": False,
                        "stopped": True,
                        **_progress,
                    }
                except Exception as exc:  # noqa: BLE001 - one part's failure is recorded (its kind only) and the others go on
                    _part_failed(conn, row["id"], part["part_no"], exc)
                    continue
                _progress["parts_done"] += 1
                beat()
        done = dict(_progress)
    finally:
        _progress = None
    failed = conn.execute(
        "SELECT COUNT(*) FROM merged_pdf_parts WHERE parent_id = ? AND state = ?",
        (row["id"], PLANNED),
    ).fetchone()[0]
    if not _still_running(conn, row["id"]):
        return {"merged": True, "finished": False, **done}
    if failed:
        return _stopped(
            conn, row["id"], f"{failed} of {len(parts)} documents could not be made"
        )
    return {"merged": True, "finished": _finish(conn, row["id"]), **done}


def _part_failed(conn, parent_id: str, part_no: int, exc: Exception) -> None:
    log.warning(
        "merged pdf split: part %d of %s failed (%s)",
        part_no,
        parent_id,
        type(exc).__name__,
    )
    with conn:
        conn.execute(
            "UPDATE merged_pdf_parts SET error = ? WHERE parent_id = ? AND part_no = ?",
            (type(exc).__name__, parent_id, part_no),
        )


def _not_checked(conn, row, exc: Exception) -> dict:
    """The check itself failed (an unreadable outline or page): the file is read in whole, as before; extraction says
    what it cannot read. A plan already stored is given up as an offer holding the error."""
    log.warning("merged pdf check of %s stopped (%s)", row["id"], type(exc).__name__)
    error = "the file could not be checked"
    if _plan_row(conn, row["id"]) is not None:
        return _stopped(conn, row["id"], error)
    log.warning("merged pdf check failed for %s: %s", row["id"], error)
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO merged_pdf_plans (document_id, outcome, facts_json, checked_at, finished_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (row["id"], SINGLE, json.dumps({"error": error}), _now(), _now()),
        )
    return {"merged": False}


def _stopped(conn, parent_id: str, error: str) -> dict:
    """The split could not be finished: never a stranded file. The plan is an offer again that holds the error; an
    accepted file stays as it was (searchable), a new file is read in whole as before."""
    log.warning("merged pdf split stopped for %s: %s", parent_id, error)
    merged_state.give_up(conn, parent_id, error)
    return {"merged": False, "error": error}


def _rename_from_read_pages(conn, parent_id: str) -> None:
    """Each part still to be made, unless a file-name bookmark named it, is named again from the text the app read of
    its first page since: the page text, or where that names nothing, the text recognised from its picture
    (`page_ocr`), with the merged file's running headers known (`merged_names.running_lines`). A part the page names
    nothing for keeps its name."""
    parts = conn.execute(
        "SELECT part_no, first_page, title, state, method FROM merged_pdf_parts WHERE parent_id = ? ORDER BY part_no",
        (parent_id,),
    ).fetchall()
    texts = [
        tuple(
            conn.execute(
                "SELECT p.text, o.text FROM pages p LEFT JOIN page_ocr o"
                " ON o.document_id = p.document_id AND o.page_no = p.page_no"
                " WHERE p.document_id = ? AND p.page_no = ?",
                (parent_id, part["first_page"]),
            ).fetchone()
            or ()
        )
        for part in parts
    ]
    running = merged_names.running_lines(
        next((t for t in found if (t or "").strip()), "") for found in texts
    )
    eligible = [
        part["state"] == PLANNED
        and not (
            part["method"] == merged_detect.OUTLINE
            and not merged_names.is_fallback(part["title"])
        )
        for part in parts
    ]  # a bookmark's name and a part already made never change, not even by a suffix
    names = []
    for part, found, may in zip(parts, texts, eligible, strict=True):
        name = part["title"]
        for text in found if may else ():
            better = merged_names.from_page(text, running)
            if better:
                name = better
                break
        names.append(name)
    fixed = [p["title"] for p, may in zip(parts, eligible, strict=True) if not may]
    renamed = iter(
        merged_names.unique(
            [n for n, may in zip(names, eligible, strict=True) if may], taken=fixed
        )
    )
    final = [next(renamed) if may else p["title"] for p, may in zip(parts, eligible, strict=True)]
    with conn:
        for part, name in zip(parts, final, strict=True):
            if name != part["title"]:
                conn.execute(
                    "UPDATE merged_pdf_parts SET title = ? WHERE parent_id = ? AND part_no = ?",
                    (name, parent_id, part["part_no"]),
                )


def _mark_checked(conn, parent_id: str) -> None:
    facts = json.loads(_plan_row(conn, parent_id)["facts_json"] or "{}")
    if not facts.get("duplicates_checked"):
        with conn:
            conn.execute(
                "UPDATE merged_pdf_plans SET facts_json = ? WHERE document_id = ?",
                (json.dumps({**facts, "duplicates_checked": True}), parent_id),
            )


def run(
    document_id: str,
    *,
    beat: _Beat = lambda: None,
    stopping: Callable[[], bool] = lambda: False,
) -> dict:
    """Detect (once), then split (resuming). {"merged": False} means: read the file in as before."""
    with _ONE_SPLIT:
        conn = connect()
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if row is None:
            return {"merged": False}
        plan = _plan_row(conn, document_id)
        if plan is None:
            try:
                if not _decide(conn, row, beat):
                    return {"merged": False}
            except Exception as exc:  # noqa: BLE001 - a file the check cannot read is read in as before; logged, recorded
                return _not_checked(conn, row, exc)
            _mark_checked(conn, document_id)
        elif not merged_state.active(plan, row):
            return {"merged": False}
        try:
            return _carry_out(conn, row, beat, stopping)
        except Exception as exc:  # noqa: BLE001 - a split never strands its file: logged, recorded, the file kept
            log.warning(
                "merged pdf split of %s stopped (%s)", document_id, type(exc).__name__
            )
            return _stopped(conn, document_id, "the documents could not be made")


# ------------------------------------------------------------------------------------------------ role


def pass_role(parent_id: str) -> None:
    """The parent's recorded role reaches each part it WROTE whose role is unset or was given by this parent.

    A role a person set on the part itself is kept; a held document a part repeats is never touched. Called when a
    split finishes and whenever the parent's role is set (`classification.set_role`, `classification.confirm`); a
    part's own parts follow through `set_role` in turn."""
    from . import classification

    conn = connect()
    role_row = conn.execute(
        "SELECT document_role FROM document_classification WHERE document_id = ?",
        (parent_id,),
    ).fetchone()
    role = role_row["document_role"] if role_row else None
    if role is None:
        return
    for part in conn.execute(
        "SELECT p.part_no, p.child_id, p.role_inherited, c.document_role FROM merged_pdf_parts p"
        " LEFT JOIN document_classification c ON c.document_id = p.child_id"
        " WHERE p.parent_id = ? AND p.state = ? AND p.child_id IS NOT NULL",
        (parent_id, WRITTEN),
    ).fetchall():
        if (
            part["document_role"] not in (None, part["role_inherited"])
            or part["document_role"] == role
        ):
            continue
        with conn:
            conn.execute(
                "UPDATE merged_pdf_parts SET role_inherited = ? WHERE parent_id = ? AND part_no = ?",
                (role, parent_id, part["part_no"]),
            )
        classification.set_role(part["child_id"], role)
