"""WHOLE-DOCUMENT QUESTIONS ASKED OF THE STORED P&ID READINGS (gap list item 1, 8 Dec 2026; `pid_reading` answers one page at a time and
only when the caller already knows the page).

Pure reading of what is stored: nothing is read, sent or written here. Two questions:

  * `document_line`   "which valves (instruments, equipment) are on line X?" over every page of one document that has a structured
                      reading. A page without a reading is never "no valves": the answer says how many P&ID pages (by their picture
                      reading) have no structured reading yet, and where the page text layer names the line as a tag, that place is
                      listed apart, labelled "text layer only" (no valve list comes from it).
  * `document_summary` "what instruments are on this P&ID?" by page and for the document: counts by list, instruments grouped by their
                      function (the reading's own word, else the ISA letters, said so), valves grouped by kind, the lines, and the
                      pages of the document that are not read yet.

Items are the readings' own (tag as printed, page, box, confidence, how read); the label is that of the reading ("AI reading of the
drawing, to be checked", or the code label). Code adds nothing: no tag, count or connection that is not in a stored reading.
The caller has already checked the document is readable (rule 5); this module takes one document id and never searches the library.
"""

from __future__ import annotations

import sqlite3

from . import pid_reading

LABEL_TEXT_ONLY = "text layer only: the page is named, no valve or instrument list was read from it"
NOT_READ = "no structured reading yet"
_KEEP = ("tag", "kind", "size", "line", "function", "loop", "page", "box", "confidence", "text_check", "how", "list")


def _slim(i: dict) -> dict:
    return {k: i[k] for k in _KEEP if k in i}


def _stored(conn, document_id: str) -> list[tuple[int, dict]]:
    out = []
    for n in pid_reading.pages_of(conn, document_id):
        got = pid_reading.stored(conn, document_id, n)
        if got and got["reading"]:
            out.append((n, got["reading"]))
    return out


def _pid_pages_without_reading(conn, document_id: str, have: set[int]) -> list[int]:
    from . import document_parts as DP
    from . import drawing_backfill

    sha = DP.file_sha(conn, document_id) or ""
    return [n for n in drawing_backfill.pid_pages(conn, document_id, sha) if n not in have] if sha else []


def _text_layer_pages(conn, document_id: str, line: str) -> list[int]:
    from . import drawing_tags

    try:
        hits = drawing_tags.find(conn, line, {document_id}, limit=50)["hits"]
    except sqlite3.Error:  # the text-layer part is a help (its tables may not exist); its failure is never the answer's failure
        return []
    return sorted({int(h["page_no"]) for h in hits if h["document_id"] == document_id})


def document_line(conn, document_id: str, line: str) -> dict:
    """What the stored readings of one document hold on line `line` (page by page), and what they cannot say."""
    stored = _stored(conn, document_id)
    have = {n for n, _ in stored}
    pages = []
    for n, reading in stored:
        got = pid_reading.on_line(reading, line)
        if not (got["items"] or got["connections"] or got["line_item"]):
            continue
        by: dict[str, list] = {"valves": [], "instruments": [], "equipment": [], "lines": []}
        for i in got["items"]:
            by.setdefault(i.get("list", "equipment"), []).append(_slim({**i, "page": n}))
        pages.append({"page": n, **by, "connections": got["connections"],
                      "line_item": _slim({**got["line_item"], "page": n}) if got["line_item"] else None})  # fmt: skip
    text_pages = [n for n in _text_layer_pages(conn, document_id, line) if n not in {p["page"] for p in pages}]
    return {
        "line": line,
        "label": pid_reading.LABEL,
        "pages_with_a_structured_reading": sorted(have),
        "pages": pages,
        "valves": sum(len(p["valves"]) for p in pages),
        "instruments": sum(len(p["instruments"]) for p in pages),
        "text_layer_only_pages": {"pages": text_pages, "words": LABEL_TEXT_ONLY} if text_pages else None,
        "p_and_id_pages_not_read": _pid_pages_without_reading(conn, document_id, have),
        "words": _line_words(line, pages, have),
    }


def _line_words(line: str, pages: list, have: set[int]) -> str:
    if not have:
        return f"No page of this document has a structured P&ID reading yet, so nothing can be said about line {line} from one."
    v = sum(len(p["valves"]) for p in pages)
    i = sum(len(p["instruments"]) for p in pages)
    where = ", ".join(str(p["page"]) for p in pages)
    if not pages:
        return f"Line {line} is not on any of the {len(have)} page(s) with a structured reading (that says nothing about unread pages)."
    return f"Line {line}: {v} valve(s) and {i} instrument(s) read on page(s) {where}; {len(have)} page(s) have a structured reading."


def _function_of(i: dict) -> tuple[str, bool]:
    """(function words, guessed): the reading's own word, else the ISA letters of the tag (a guess, said so)."""
    given = str(i.get("function") or "").strip().lower()
    if given:
        return given, False
    letters, _ = pid_reading.instrument_parts(str(i.get("tag") or ""))
    return (pid_reading.function_words(letters) or "not stated"), bool(letters)


def page_summary(reading: dict) -> dict:
    inst: dict[str, int] = {}
    guessed = 0
    for i in reading.get("instruments", []):
        fn, g = _function_of(i)
        inst[fn] = inst.get(fn, 0) + 1
        guessed += g
    valves: dict[str, int] = {}
    for v in reading.get("valves", []):
        k = str(v.get("kind") or "not stated").lower()
        valves[k] = valves.get(k, 0) + 1
    return {
        "counts": pid_reading.counts(reading),
        "instruments_by_function": dict(sorted(inst.items(), key=lambda kv: (-kv[1], kv[0]))),
        "instrument_functions_guessed_from_tag": guessed,
        "valves_by_kind": dict(sorted(valves.items(), key=lambda kv: (-kv[1], kv[0]))),
        "lines": [str(i.get("tag")) for i in reading.get("lines", [])],
        "instruments": [_slim(i) for i in reading.get("instruments", [])],
        "label": pid_reading.label_of(reading),
    }


def document_summary(conn, document_id: str) -> dict:
    stored = _stored(conn, document_id)
    have = {n for n, _ in stored}
    pages = {str(n): page_summary(r) for n, r in stored}
    total: dict[str, int] = {}
    for s in pages.values():
        for k, v in s["counts"].items():
            total[k] = total.get(k, 0) + v
    return {
        "label": pid_reading.LABEL,
        "pages": pages,
        "totals": total,
        "p_and_id_pages_not_read": _pid_pages_without_reading(conn, document_id, have),
        "words": f"{len(have)} page(s) have a structured reading; "
        + (f"{total.get('instruments', 0)} instrument(s) and {total.get('valves', 0)} valve(s) read." if have else "none is read yet, so there is nothing to list."),
    }
