"""A MERGED PDF IS SPLIT INTO ITS DOCUMENTS, inside the normal upload path (WP008, owner 2 Dec 2026).

Before: a file holding many documents combined (a "combine files" export, a correspondence bundle) became ONE
library document: one name, one page range, and a contract or a letter inside it could not be found as itself.

NOW, in the ingest worker (never in the upload request: a 4,600-page file must not hold it), at the first pass of a
newly stored PDF (`ingest.IngestionWorker.process`, status queued, nothing read yet):

  1. DETECT. Read every page's text once (under `pdf_guard`, a short batch at a time) and the file's outline;
     `merged_detect.plan` decides. Not merged: the plan says 'single' and the file is read in exactly as before.
  2. PLAN. Every part with its page range IN THE PARENT, its method (outline, footer, gap), a name, an
     incomplete note; and whether it is already held (`merged_dedupe`: the same words, other bytes). Stored once,
     in one transaction (`merged_pdf_plans`, `merged_pdf_parts`), so a restart never plans twice.
  3. SPLIT. Each part not already held is copied page for page into its own PDF (PyMuPDF `insert_pdf`; the
     merged file is never rewritten) and goes through the SAME `upload.ingest` as a person's upload: SHA-256
     dedupe, the classification suggestion and Claude auto-approval all apply, and the worker reads it in at
     BACKFILL priority, so a person's own upload goes first. Each part gets EXACTLY its parent's read grants
     (`access.copy_grants`: never wider) and its parent's recorded role (`pass_role`).
  4. FINISH. The merged file is kept as the original evidence, NOT indexed a second time: status
     `split_into_parts`, a terminal state the Documents screen words as "split into N parts".

RESUMABLE: a part's row is 'planned' until its child exists; the child's file hash is recorded before it is
ingested, so a restart after the ingest adopts that child rather than making a second one. ONE SPLIT AT A TIME
(`_ONE_SPLIT`). The way back: MERGED_PDF_SPLIT_ENABLED=false (a plan not finished is then read in whole).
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
    pdf_guard,
    states,
    stored_paths,
)
from .config import settings
from .db import connect
from .quality import normalise_text

log = logging.getLogger(__name__)

SINGLE, MERGED, KEPT_WHOLE = "single", "merged", "kept_whole"
PLANNED, WRITTEN, DUPLICATE = "planned", "written", "duplicate"
#: Pages read, or copied, per hold of the PyMuPDF lock: short holds, so page images stay quick meanwhile.
SCAN_BATCH = 32
COPY_BATCH = 64

_ONE_SPLIT = threading.Lock()
_progress: dict | None = None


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
    """True when this document's pass must detect (a new PDF) or finish a split (a plan not yet carried out)."""
    if not settings.merged_pdf_split_enabled:
        return False
    plan = (
        connect()
        .execute(
            "SELECT outcome, finished_at FROM merged_pdf_plans WHERE document_id = ?",
            (row["id"],),
        )
        .fetchone()
    )
    if plan is not None:
        return plan["outcome"] == MERGED and plan["finished_at"] is None
    return (
        not row["pages_done"]
        and not row["chunk_count_total"]
        and _is_plain_pdf(row["stored_path"])
    )


# ------------------------------------------------------------------------------------------------ detect


def scan(path: str, beat: Callable[[], None] = lambda: None) -> tuple[list, list, list]:
    """The outline, each page's "Page N of M" marks and each page's text key. No page text is kept."""
    marks: list[list[tuple[int, int]]] = []
    keys: list[bytes | None] = []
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
            beat()
    return toc, marks, keys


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


def _duplicates(
    conn, parent_id: str, parts, keys, facts: dict
) -> list[merged_dedupe.Match | None]:
    """For each part: the held document or earlier part it repeats, or None."""
    index = merged_dedupe.HeldIndex()
    facts["library_compared"] = _library_comparable(conn, parent_id)
    if facts["library_compared"]:
        index = merged_dedupe.held_index(
            conn, parent_id, {part.pages for part in parts}
        )
    found: list[merged_dedupe.Match | None] = []
    for number, part in enumerate(parts, start=1):
        part_keys = keys[part.first_page - 1 : part.last_page]
        match = index.match(part_keys)
        found.append(match)
        if match is None:
            index.add(f"part:{number}", part_keys)
    facts["duplicate_parts"] = sum(1 for match in found if match is not None)
    facts["pages_without_text"] = sum(1 for key in keys if key is None)
    return found


def part_name(part: merged_detect.Part, parent_name: str) -> str:
    """The bookmark's file name when it is one, else "<parent name> - pages a-b"."""
    if part.title and merged_detect.FILE_NAME.search(part.title):
        return part.title
    return f"{Path(parent_name).stem} - pages {part.first_page}-{part.last_page}.pdf"


def _note(match: merged_dedupe.Match | None) -> str | None:
    if match is None:
        return None
    if match.held.startswith("part:"):
        return match.note.replace(
            "a document already held", "an earlier part of this file"
        )
    return match.note


def _record(conn, row, decided: merged_detect.Plan, found: list, facts: dict) -> None:
    outcome = MERGED if decided.merged else SINGLE
    with conn:
        conn.execute(
            "INSERT INTO merged_pdf_plans (document_id, outcome, method, parts_total, facts_json, checked_at,"
            " finished_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                row["id"],
                outcome,
                decided.method,
                len(decided.parts),
                json.dumps(facts),
                _now(),
                None if decided.merged else _now(),
            ),
        )
        for number, (part, match) in enumerate(
            zip(decided.parts, found, strict=True), start=1
        ):
            held = match.held if match else None
            conn.execute(
                "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title,"
                " incomplete_note, state, duplicate_of, duplicate_of_part, duplicate_note, done_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row["id"],
                    number,
                    part.first_page,
                    part.last_page,
                    part.method,
                    part_name(part, row["filename"]),
                    part.incomplete,
                    DUPLICATE if match else PLANNED,
                    held if held and not held.startswith("part:") else None,
                    int(held.split(":")[1])
                    if held and held.startswith("part:")
                    else None,
                    _note(match),
                    _now() if match else None,
                ),
            )


def _decide(conn, row, beat: Callable[[], None]) -> bool:
    """Detect and store the plan. True when the file is merged."""
    if _is_query_attachment(conn, row["id"]):
        with conn:
            keep_whole(
                conn, row["id"], "a technical-query attachment is read as it was sent"
            )
        return False
    started = time.monotonic()
    toc, marks, keys = scan(stored_paths.local(row["stored_path"]), beat)
    decided = merged_detect.plan(toc, marks)
    facts = {**decided.facts, "seconds": round(time.monotonic() - started, 1)}
    found = (
        _duplicates(conn, row["id"], decided.parts, keys, facts)
        if decided.merged
        else []
    )
    _record(conn, row, decided, found, facts)
    log.info(
        "merged pdf check: %s parts=%d method=%s",
        row["id"],
        len(decided.parts),
        decided.method,
    )
    return decided.merged


# ------------------------------------------------------------------------------------------------ split


def _copy_pages(pdf, first_page: int, last_page: int, out_path: Path) -> None:
    """Pages first..last (1-based) of the open merged file into a new PDF; the merged file is only read."""
    with pdf_guard.held():
        out = pymupdf.open()
    try:
        for start in range(first_page - 1, last_page, COPY_BATCH):
            with pdf_guard.held():
                out.insert_pdf(
                    pdf, from_page=start, to_page=min(start + COPY_BATCH, last_page) - 1
                )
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


def _settle(conn, parent_id: str, part_no: int, **values) -> None:
    sets = ", ".join(f"{column} = ?" for column in values)
    with conn:
        conn.execute(
            f"UPDATE merged_pdf_parts SET {sets}, done_at = ? WHERE parent_id = ? AND part_no = ?",
            (*values.values(), _now(), parent_id, part_no),
        )


def _adopt(conn, parent_id: str, part_no: int, child_id: str) -> None:
    """The part's own document: its child row, its parent's grants exactly, its parent's role."""
    with conn:
        conn.execute(
            "UPDATE merged_pdf_parts SET state = ?, child_id = ?, done_at = ? WHERE parent_id = ? AND part_no = ?",
            (WRITTEN, child_id, _now(), parent_id, part_no),
        )
        access.copy_grants(conn, parent_id, child_id)
    pass_role(parent_id)


def _one_part(conn, parent, part, pdf) -> None:
    from . import upload

    if part["child_sha256"]:
        mine = upload.find_by_hash(part["child_sha256"])
        if (
            mine is not None
        ):  # a restart after the ingest: this child is the one made then
            _adopt(conn, parent["id"], part["part_no"], mine["id"])
            return
    temp = settings.upload_dir / f".split-{parent['id']}-{part['part_no']}.pdf"
    try:
        _copy_pages(pdf, part["first_page"], part["last_page"], temp)
        sha = _sha256(temp)
        held = upload.find_by_hash(sha)
        if held is not None:
            _settle(
                conn,
                parent["id"],
                part["part_no"],
                state=DUPLICATE,
                duplicate_of=held["id"],
                duplicate_note="the same file is already held",
            )
            return
        with conn:
            conn.execute(
                "UPDATE merged_pdf_parts SET child_sha256 = ? WHERE parent_id = ? AND part_no = ?",
                (sha, parent["id"], part["part_no"]),
            )
        with temp.open("rb") as fh:
            child, _job, _dup = upload.ingest(
                fh, part["title"], priority=job_queue.PRIORITY_BACKFILL
            )
        _adopt(conn, parent["id"], part["part_no"], child["id"])
    finally:
        temp.unlink(missing_ok=True)


def _finish(conn, parent_id: str) -> None:
    status = conn.execute(
        "SELECT status FROM documents WHERE id = ?", (parent_id,)
    ).fetchone()["status"]
    states.check_transition(status, states.SPLIT_INTO_PARTS)
    facts = json.loads(
        conn.execute(
            "SELECT facts_json FROM merged_pdf_plans WHERE document_id = ?",
            (parent_id,),
        ).fetchone()[0]
    )
    with conn:
        conn.execute(
            "UPDATE merged_pdf_parts SET duplicate_of = (SELECT q.child_id FROM merged_pdf_parts q"
            " WHERE q.parent_id = merged_pdf_parts.parent_id AND q.part_no = merged_pdf_parts.duplicate_of_part)"
            " WHERE parent_id = ? AND duplicate_of_part IS NOT NULL",
            (parent_id,),
        )
        conn.execute(
            "UPDATE documents SET status = ?, page_count = ?, error_code = NULL, error_message = NULL WHERE id = ?",
            (states.SPLIT_INTO_PARTS, facts.get("pages"), parent_id),
        )
        conn.execute(
            "UPDATE merged_pdf_plans SET finished_at = ? WHERE document_id = ?",
            (_now(), parent_id),
        )
        conn.execute(
            "UPDATE jobs SET state = 'done', updated_at = ? WHERE document_id = ? AND stage IN ('extract', 'chunk')",
            (_now(), parent_id),
        )


def _carry_out(
    conn, row, beat: Callable[[], None], stopping: Callable[[], bool]
) -> dict:
    global _progress
    parts = conn.execute(
        "SELECT * FROM merged_pdf_parts WHERE parent_id = ? ORDER BY part_no",
        (row["id"],),
    ).fetchall()
    _progress = {
        "parts_done": sum(1 for part in parts if part["state"] != PLANNED),
        "parts_total": len(parts),
    }
    try:
        with pdf_guard.opened(stored_paths.local(row["stored_path"])) as pdf:
            for part in parts:
                if part["state"] != PLANNED:
                    continue
                if stopping():
                    return {"merged": True, "finished": False, **_progress}
                _one_part(conn, row, part, pdf)
                _progress["parts_done"] += 1
                beat()
        done = dict(_progress)
    finally:
        _progress = None
    _finish(conn, row["id"])
    return {"merged": True, "finished": True, **done}


def run(
    document_id: str,
    *,
    beat: Callable[[], None] = lambda: None,
    stopping: Callable[[], bool] = lambda: False,
) -> dict:
    """Detect (once), then split (resuming). {"merged": False} means: read the file in as before."""
    with _ONE_SPLIT:
        conn = connect()
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        plan = conn.execute(
            "SELECT outcome FROM merged_pdf_plans WHERE document_id = ?", (document_id,)
        ).fetchone()
        if plan is None and not _decide(conn, row, beat):
            return {"merged": False}
        if plan is not None and plan["outcome"] != MERGED:
            return {"merged": False}
        return _carry_out(conn, row, beat, stopping)


# ------------------------------------------------------------------------------------------------ role


def pass_role(parent_id: str) -> None:
    """The parent's recorded role reaches each written part whose role is unset or was given by this parent.

    A role a person set on the part itself is kept. Called after a part is written and whenever the parent's
    role is set (`classification.set_role`, `classification.confirm`); a part's own parts follow through
    `set_role` in turn."""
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
