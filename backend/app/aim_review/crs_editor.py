"""THE CRS EDITOR PASS, the model's side (owner's acceptance targets for the client comment sheet, 7 Dec 2026: no genuine duplicates,
one independent decision per row). ONE call at the end of a general review, on the connected Claude app, that sees the DRAFT CLIENT
ROWS only (row id, part, class, fields, pages, the request; a row of several points also lists each point's number, field, page and
own words). The model only GROUPS: it never writes a word of a row (two review rounds showed that code cannot prove an AI-written
request keeps the meaning; REVIEW.md: three rounds of one fault kind = change the design). Code checks every grouping here; one that
breaks a rule is ignored (the rows stay as drafted) and counted:

  * JOIN rows that are the same decision, by one of two routes: (1) every row has the IDENTICAL set of fields
    (`aim_review_one_finding.field_of`, the whole name as written: "pressure (barg)" is not "pressure", "minimum design temperature"
    is not "design temperature"; REVIEW.md: never decide "the same field" by trimming words); or (2) rows of different fields that
    the model grouped, where every row shares a page with another row AND every two rows share an ANCHOR in their own words
    (`anchors`): a number with its unit as written by the app's own reader (`claims.extract_measurements`; "7.6 bar" is not
    "7.6 barg", case kept; a bare number is none), or an identifier-like token of 3 or more characters holding a digit and a letter,
    or a hyphen inside with a digit or a capital ("G1.0", "P-101A"; never "single-phase"); never a page or clause reference, never a word of a cited book's name or clause. Never on
    a page alone. Both routes: never a value code compared, the comments among the rows of one class family (`FAMILIES`) and the
    please-confirm rows too. A please-confirm row may join the comment that asks the same thing: the joined row is a comment. Its
    words are the rows' own, joined by code (`aim_review_editor_pass.joined_words`); every point keeps its own field and value.
  * MOVE points out of a code-composed list of blank values ("Please state the value ...: A (page 2); B (page 2)") into the rows that
    already ask the same field: each moved point's field is one of the target's own fields (the same name as written), never into a
    row holding a value code compared, and a comment's point never into a please-confirm row; the target's words stay as they are,
    the point is only attached; the list is composed again by the same code from what is left (or goes).

No rewrite and no split by the pass.
"""

from __future__ import annotations

import json

from .engine import StepFailed

STEP = "aim_crs_editor"
MAX_TOKENS = 8000
#: A point's own words shown to the editor for a row of several points are cut at this length (the request shows them in full).
LINE_WORDS = 300

#: The class families a join may stay within: a missing value and a clarification question both ask the contractor for something;
#: every other class is its own family (a firm finding never joins a question).
_ASK = "ask"
FAMILIES = {"Missing information": _ASK, "Clarification question": _ASK}

#: Refusal reasons (counted, never with text).
UNKNOWN, TWICE, CODE, CLASS, FIELDS, LINES, NOT_A_LIST, NOT_ITS_FIELD = (
    "unknown row",
    "row used twice",
    "a value compared by code",
    "different class",
    "the rows do not have the same fields",
    "points that are not the row's",
    "only a list of blank values gives points away",
    "a moved point's field is not one of the target row's fields",
)
NO_PAGE, NO_ANCHOR = (
    "rows of different fields where a row shares no page with another",
    "rows of different fields where two rows share no value with its unit and no identifier",
)
#: The words that make the token after them a reference to a place, never an anchor ("page 12", "clause 4.1a", "table 3B").
_PLACE_WORDS = frozenset(
    {"page", "pages", "p.", "pp.", "clause", "clauses", "cl.", "section", "sec.", "para", "para.", "paragraph",
     "table", "figure", "fig.", "annex", "appendix", "item", "note", "rev.", "revision", "sheet", "line"}
)  # fmt: skip
_EDGE = "()[]{}.,;:!?\"'\u201c\u201d\u2018\u2019"  # the curly quotes written as escapes

TASK = """TASK - GROUP THE ROWS OF THE CLIENT COMMENT SHEET. Below are the draft rows of a comment resolution sheet the COMPANY will send
to the contractor about one document. Each row is ONE decision the contractor must answer. One row per line: id, part, class, fields,
pages, request, and for a row of several points its points (n, field, page, own words); "list" is true for a list of values left blank.
You do NOT write any words: code writes every row from the rows' own words. You only say which rows belong together:
1. JOIN rows that ask the contractor the SAME thing, so it is one decision (for example the same value asked under two checklist
   items, or a please-confirm row asking what a comment already asks). Code joins only rows with exactly the same fields, or rows
   that share a page and, between every two of them, the same value with its unit or the same identifier. Never join rows that
   ask different things.
2. MOVE points out of a row whose "list" is true into a row that already asks about that same field: give the target row and the
   point numbers (n) it takes.
Leave out anything you are not sure of. Reply with ONE JSON object only and no other words:
{"joins": [{"rows": ["R1", "R4"]}],
 "moves": [{"row": "R9", "into": [{"row": "R3", "lines": [21]}]}]}
THE ROWS:
%(rows)s"""


# ------------------------------------------------------------------ the call


def shown(rows: list[dict]) -> str:
    """The rows as the editor sees them: one JSON object per line."""
    out = []
    for r in rows:
        item = {"id": r["id"], "part": r["part"], "class": r["class"], "fields": r["fields"], "pages": r["pages"],
                "request": r["request"], "list": bool(r.get("blank_list"))}  # fmt: skip
        if len(r["lines"]) > 1:
            item["points"] = [
                {"n": ln["n"], "field": ln["field"], "page": ln["page"], "words": str(ln["ask"] or "")[:LINE_WORDS]}
                for ln in r["lines"]
            ]  # fmt: skip
        out.append(json.dumps(item, ensure_ascii=False))
    return "\n".join(out)


def ask(model, rows: list[dict], carries: set[str], model_name: str) -> dict:
    """ONE editor call. Raises `StepFailed` (a failed, refused or cut call: the caller keeps every row as drafted and says so)."""
    out = model.ask(
        step=STEP,
        model=model_name,
        system="",
        cached=None,
        prompt=TASK % {"rows": shown(rows)},
        carries=set(carries),
        max_tokens=MAX_TOKENS,
    )
    if not isinstance(out, dict):
        raise StepFailed(f"{STEP}: no_json")
    return out


# ------------------------------------------------------------------ the groupings


def field_key(name) -> str:
    """A field's name as code compares it: the whole name as written (`aim_review_one_finding.field_of`), never a part of it."""
    from app.aim_review_one_finding import field_of

    return field_of({"field": name})


def family(cls: str) -> str:
    return FAMILIES.get(cls, cls)


def target_part(rows: list[dict]) -> str:
    """Where a joined row goes: a please-confirm row joined with a comment is in the comment."""
    return "comment" if any(r["part"] == "comment" for r in rows) else rows[0]["part"]


def _mixable(rows: list[dict]) -> str | None:
    """Why these rows may not become one, or None: never a value code compared; the comments among them of one class family, and the
    please-confirm rows among them of one family too."""
    if any(r["compared"] for r in rows):
        return CODE
    for part in ("comment", "confirmation"):
        if len({family(r["class"]) for r in rows if r["part"] == part}) > 1:
            return CLASS
    return None


def _fields(row: dict) -> frozenset[str]:
    return frozenset(field_key(f) for f in row["fields"])


def _join(prop, by_id: dict, used: set) -> tuple[dict | None, str | None]:
    ids = prop.get("rows") if isinstance(prop, dict) else None
    if (
        not isinstance(ids, list)
        or len(ids) < 2
        or not all(isinstance(i, str) for i in ids)
        or len(set(ids)) != len(ids)
        or any(i not in by_id for i in ids)
    ):
        return None, UNKNOWN
    rows = [by_id[i] for i in ids]
    if used & set(ids):
        return None, TWICE
    why = _mixable(rows)
    if why:
        return None, why
    if any(not _fields(r) for r in rows):
        return None, FIELDS
    if any(_fields(r) != _fields(rows[0]) for r in rows):
        why = _anchored(rows)
        if why:
            return None, why
    # the kept row (its words first): the first comment named, else the first row named
    part = target_part(rows)
    rows.sort(key=lambda r: r["part"] != part)
    return {"kind": "join", "part": part, "from": [r["key"] for r in rows], "from_parts": [r["part"] for r in rows],
            "lines": sorted(n for r in rows for n in r["key"])}, None  # fmt: skip


def anchors(row: dict) -> frozenset[str]:
    """A row's anchors in its own words (`request`): each number with its unit as the app's reader reads it (`claims`), written as
    "<value> <unit>" with the unit's case kept; each identifier-like token (3 or more characters, a digit and a letter, or a hyphen
    inside with a digit or a capital; never a unit alone). Never the token after a place word (`_PLACE_WORDS`: a page, clause, table ... reference) and never a token of a cited
    book's name or clause (`refs`)."""
    from app import claims

    refs = {t.strip(_EDGE) for ref in row.get("refs") or () for t in str(ref).split()}
    words = str(row.get("request") or "").split()
    # a reference to a place or to a cited book is no anchor: its token is taken out before anything is read
    kept = [
        w
        for i, w in enumerate(words)
        if not (i and words[i - 1].lower() in _PLACE_WORDS)
        and w.strip(_EDGE) not in refs
    ]
    text = " ".join(kept)
    out: set[str] = set()
    for sentence in claims.split_sentences(text) or [text]:
        for m in claims.extract_measurements(sentence):
            if m.raw_value and m.raw_unit:
                out.add(f"{m.raw_value} {m.raw_unit}")
    for word in kept:
        token = word.strip(_EDGE)
        if len(token) < 3 or claims.is_unit(
            token
        ):  # a unit alone ("m3/h") anchors nothing
            continue
        has_digit, has_letter = (
            any(c.isdigit() for c in token),
            any(c.isalpha() for c in token),
        )
        # a hyphenated plain word ("single-phase") names nothing: a hyphen counts only with a digit or a capital ("P-101A")
        if (has_digit and has_letter) or (
            "-" in token[1:-1] and (has_digit or any(c.isupper() for c in token))
        ):
            out.add(token)
    return frozenset(out)


def _anchored(rows: list[dict]) -> str | None:
    """Why rows of different fields may not be one row, or None: every row shares a page with another row, and every two rows share
    an anchor (`anchors`). Never on a page alone."""
    for r in rows:
        if not any(set(r["pages"]) & set(o["pages"]) for o in rows if o is not r):
            return NO_PAGE
    marks = [anchors(r) for r in rows]
    for i in range(len(rows)):
        for j in range(i):
            if not marks[i] & marks[j]:
                return NO_ANCHOR
    return None


def _move(prop, by_id: dict, used: set) -> tuple[dict | None, str | None]:
    row = (
        by_id.get(prop.get("row"))
        if isinstance(prop, dict) and isinstance(prop.get("row"), str)
        else None
    )
    into = prop.get("into") if isinstance(prop, dict) else None
    if (
        row is None
        or not isinstance(into, list)
        or not into
        or not all(isinstance(t, dict) and isinstance(t.get("row"), str) for t in into)
    ):
        return None, UNKNOWN
    targets = [by_id.get(t["row"]) for t in into]
    if (
        any(t is None for t in targets)
        or len({t["id"] for t in targets}) != len(targets)
        or row["id"] in {t["id"] for t in targets}
    ):
        return None, UNKNOWN
    if used & {row["id"], *(t["id"] for t in targets)}:
        return None, TWICE
    if not row.get("blank_list"):
        return None, NOT_A_LIST
    groups = [t.get("lines") for t in into]
    if not all(
        isinstance(g, list)
        and g
        and all(isinstance(n, int) and not isinstance(n, bool) for n in g)
        for g in groups
    ):
        return None, LINES
    moved = [n for g in groups for n in g]
    if len(moved) != len(set(moved)) or not set(moved) <= set(row["key"]):
        return None, LINES
    by_n = {ln["n"]: ln for ln in row["lines"]}
    parts = []
    for t, g in zip(targets, groups, strict=True):
        if t["compared"]:
            return None, CODE
        if (
            row["part"] == "comment" and t["part"] != "comment"
        ):  # a comment's point never becomes a please-confirm
            return None, CLASS
        if any(field_key(by_n[n]["field"]) not in _fields(t) for n in g):
            return None, NOT_ITS_FIELD
        parts.append(
            {"part": t["part"], "lines": sorted({*t["key"], *g}), "keep": t["key"]}
        )
    rest = sorted(set(row["key"]) - set(moved))
    if rest:
        parts.append({"part": row["part"], "lines": rest, "rest": True})
    return {"kind": "move", "part": row["part"], "from": [row["key"], *(t["key"] for t in targets)],
            "from_parts": [row["part"], *(t["part"] for t in targets)], "parts": parts}, None  # fmt: skip


def checked(answer, rows: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """(the groupings code accepts, {reason: how many proposals were refused}). Joins first, then moves; a row takes part in one
    grouping at most (a later proposal that names it again is refused)."""
    by_id = {r["id"]: r for r in rows}
    used: set[str] = set()
    changes: list[dict] = []
    refused: dict[str, int] = {}
    for key, check in (("joins", _join), ("moves", _move)):
        props = answer.get(key) if isinstance(answer, dict) else None
        for prop in props if isinstance(props, list) else []:
            change, why = (
                check(prop, by_id, used) if isinstance(prop, dict) else (None, UNKNOWN)
            )
            if change is not None:
                changes.append(change)
                used |= {i for i, r in by_id.items() if r["key"] in change["from"]}
            elif why:
                refused[why] = refused.get(why, 0) + 1
    return changes, refused
