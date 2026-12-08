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

LABEL_TEXT_ONLY = (
    "text layer only: the page is named, no valve or instrument list was read from it"
)
NOT_READ = "no structured reading yet"
_KEEP = (
    "tag",
    "kind",
    "size",
    "line",
    "function",
    "loop",
    "page",
    "box",
    "confidence",
    "text_check",
    "how",
    "list",
)


def _slim(i: dict) -> dict:
    return {k: i[k] for k in _KEEP if k in i}


def _stored(conn, document_id: str) -> list[tuple[int, dict]]:
    out = []
    for n in pid_reading.pages_of(conn, document_id):
        got = pid_reading.stored(conn, document_id, n)
        if got and got["reading"]:
            out.append((n, got["reading"]))
    return out


UNKNOWN_PAGES = "unknown: this file has no checksum on record, so which P&ID pages are still unread cannot be worked out"


def _pid_pages_without_reading(
    conn, document_id: str, have: set[int]
) -> list[int] | None:
    """The P&ID pages (by their picture reading) with no structured reading; None = unknown (no file checksum), never "none unread"."""
    from . import document_parts as DP
    from . import drawing_backfill

    sha = DP.file_sha(conn, document_id) or ""
    return (
        [n for n in drawing_backfill.pid_pages(conn, document_id, sha) if n not in have]
        if sha
        else None
    )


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
        by: dict[str, list] = {
            "valves": [],
            "instruments": [],
            "equipment": [],
            "lines": [],
        }
        for i in got["items"]:
            by.setdefault(i.get("list", "equipment"), []).append(
                _slim({**i, "page": n})
            )
        pages.append({"page": n, **by, "connections": got["connections"],
                      "line_item": _slim({**got["line_item"], "page": n}) if got["line_item"] else None})  # fmt: skip
    text_pages = [
        n
        for n in _text_layer_pages(conn, document_id, line)
        if n not in {p["page"] for p in pages}
    ]
    unread = _pid_pages_without_reading(conn, document_id, have)
    return {
        "line": line,
        "label": pid_reading.LABEL,
        "pages_with_a_structured_reading": sorted(have),
        "pages": pages,
        "valves": sum(len(p["valves"]) for p in pages),
        "instruments": sum(len(p["instruments"]) for p in pages),
        "text_layer_only_pages": {"pages": text_pages, "words": LABEL_TEXT_ONLY}
        if text_pages
        else None,
        "p_and_id_pages_not_read": unread,
        "words": _line_words(line, pages, have)
        + ("" if unread is not None else " " + UNKNOWN_PAGES.capitalize() + "."),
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
        "instruments_by_function": dict(
            sorted(inst.items(), key=lambda kv: (-kv[1], kv[0]))
        ),
        "instrument_functions_guessed_from_tag": guessed,
        "valves_by_kind": dict(sorted(valves.items(), key=lambda kv: (-kv[1], kv[0]))),
        "lines": [
            str(i["tag"]) for i in reading.get("lines", []) if i.get("tag")
        ],  # a line item with no tag is not listed as "None"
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
    unread = _pid_pages_without_reading(conn, document_id, have)
    return {
        "label": pid_reading.LABEL,
        "pages": pages,
        "totals": total,
        "p_and_id_pages_not_read": unread,
        "words": ("" if unread is not None else UNKNOWN_PAGES.capitalize() + ". ")
        + f"{len(have)} page(s) have a structured reading; "
        + (
            f"{total.get('instruments', 0)} instrument(s) and {total.get('valves', 0)} valve(s) read."
            if have
            else "none is read yet, so there is nothing to list."
        ),
    }


# ------------------------------------------------------------------ two P&IDs compared by code (gap list item 2)

LABEL_COMPARE = (
    "compared by code from the stored structured readings of the two documents (the readings themselves are AI readings or code "
    "readings, to be checked). A page with no structured reading is listed, never counted as 'no difference'"
)
#: the attributes a structured reading may hold for an item and that are compared when BOTH sides state them
_ATTRS = ("kind", "function", "size", "spec", "line", "loop")
_NO_COMPARE = {
    "line": "equipment"
}  # an attribute that means nothing on that list is not compared
_DROP = str.maketrans("", "", " \t\"'”″")


def _value(v) -> str:
    """An attribute for matching: lower case, no spaces or inch marks (None and '' are 'not stated', never a value)."""
    return str(v).translate(_DROP).lower() if v is not None else ""


def _collect(conn, document_id: str) -> tuple[dict, set[int]]:
    """{(list, normalised tag): {tag, list, pages, attrs{name: {value: pages}}, from_picture}} over the stored readings, and the pages read."""
    items: dict[tuple[str, str], dict] = {}
    pages: set[int] = set()
    for n, reading in _stored(conn, document_id):
        pages.add(n)
        for name in pid_reading.LISTS:
            for e in reading.get(name, []):
                key = pid_reading.norm(e.get("tag"))
                if not key:  # an item with no tag cannot be matched: it is left out (null renders as nothing)
                    continue
                it = items.setdefault(
                    (name, key),
                    {
                        "tag": str(e["tag"]),
                        "list": name,
                        "pages": set(),
                        "attrs": {},
                        "picture": False,
                    },
                )
                it["pages"].add(n)
                it["picture"] = it["picture"] or bool(pid_reading.from_picture(e))
                for a in _ATTRS:
                    if _NO_COMPARE.get(a) == name:
                        continue
                    v = _value(e.get(a))
                    if v:
                        it["attrs"].setdefault(a, {}).setdefault(
                            v, {"as_read": str(e[a]), "pages": set()}
                        )["pages"].add(n)
    return items, pages


def _text_layer_unread(conn, document_id: str, have: set[int]) -> dict | None:
    """Pages whose text layer names tags but that have no structured reading: apart, labelled (never merged into the comparison)."""
    try:
        rows = conn.execute(
            "SELECT t.page_no, COUNT(*) FROM drawing_tags t JOIN documents d ON d.id = t.document_id WHERE t.document_id = ? AND "
            "t.file_sha256 = d.sha256 GROUP BY t.page_no ORDER BY t.page_no", (str(document_id),)
        ).fetchall()  # fmt: skip
    except sqlite3.Error:  # the text-layer tables are a help; they may not exist
        return None
    pages = {int(p): int(c) for p, c in rows if int(p) not in have}
    return (
        {"pages": sorted(pages), "tags": sum(pages.values()), "words": LABEL_TEXT_ONLY}
        if pages
        else None
    )


def _side(it: dict) -> dict:
    return {"tag": it["tag"], "list": it["list"], "pages": sorted(it["pages"]),
            "read_from": "picture (AI reading)" if it["picture"] else "text layer / lines (code)"}  # fmt: skip


def compare(conn, a: str, b: str) -> dict:
    """Tags and line items in one P&ID only, in both, and the attributes that differ. Stored structured readings only."""
    ia, pa = _collect(conn, a)
    ib, pb = _collect(conn, b)
    only_a = [_side(ia[k]) for k in sorted(ia.keys() - ib.keys())]
    only_b = [_side(ib[k]) for k in sorted(ib.keys() - ia.keys())]
    both, changed = [], []
    for k in sorted(ia.keys() & ib.keys()):
        x, y = ia[k], ib[k]
        both.append(
            {
                "tag": x["tag"],
                "list": k[0],
                "pages_a": sorted(x["pages"]),
                "pages_b": sorted(y["pages"]),
            }
        )
        for attr in _ATTRS:
            va, vb = x["attrs"].get(attr), y["attrs"].get(attr)
            if (
                va and vb and set(va) != set(vb)
            ):  # compared only when both documents state it
                changed.append({
                    "tag": x["tag"], "list": k[0], "attribute": attr,
                    "a": sorted(v["as_read"] for v in va.values()), "pages_a": sorted({p for v in va.values() for p in v["pages"]}),
                    "b": sorted(v["as_read"] for v in vb.values()), "pages_b": sorted({p for v in vb.values() for p in v["pages"]}),
                })  # fmt: skip
    ua, ub = (
        _pid_pages_without_reading(conn, a, pa),
        _pid_pages_without_reading(conn, b, pb),
    )
    side = lambda doc_pages, unread, doc, have: {  # noqa: E731
        "pages_with_a_structured_reading": sorted(doc_pages),
        "p_and_id_pages_not_read": unread,
        "text_layer_only": _text_layer_unread(conn, doc, have),
    }
    words = [
        f"{len(only_a)} item(s) in the first only, {len(only_b)} in the second only, {len(both)} in both, {len(changed)} attribute(s) changed."
    ]
    for name, have, unread in (("first", pa, ua), ("second", pb, ub)):
        if not have:
            words.append(
                f"The {name} document has no structured reading yet, so the comparison says nothing about it."
            )
        if unread is None:
            words.append(f"For the {name} document, {UNKNOWN_PAGES}.")
        elif unread:
            words.append(
                f"The {name} document has {len(unread)} P&ID page(s) not read yet; a difference there is not shown, and it is not 'no difference'."
            )
    return {
        "label": LABEL_COMPARE,
        "only_in_first": only_a,
        "only_in_second": only_b,
        "in_both": both,
        "changed": changed,
        "first": side(pa, ua, a, pa),
        "second": side(pb, ub, b, pb),
        "words": " ".join(words),
    }
