"""THE CRS EDITOR PASS, the model's side (owner's acceptance targets for the client comment sheet, 7 Dec 2026: no genuine duplicates,
one independent decision per row). ONE call at the end of a general review, on the connected Claude app, that sees the DRAFT CLIENT
ROWS only (row id, part, class, fields, pages, the request; a row of several points also lists each point's number, field, page and
own words). The model only GROUPS: it never writes a word of a row (two review rounds showed that code cannot prove an AI-written
request keeps the meaning; REVIEW.md: three rounds of one fault kind = change the design). Code checks every grouping here; one that
breaks a rule is ignored (the rows stay as drafted) and counted:

  * JOIN rows that are the same decision, only when every row has the IDENTICAL set of fields (`aim_review_one_finding.field_of`,
    the whole name as written: "pressure (barg)" is not "pressure", "minimum design temperature" is not "design temperature";
    REVIEW.md: never decide "the same field" by trimming words), never a field 3 or more client rows of the sheet hold (`GENERIC`: a
    notes field or a heading says nothing about the decision), and every row shares a page with another row of the group. Rows of
    different fields are never joined (three review rounds found ways for them to pass a quoted-line or an anchor rule: REVIEW.md,
    change the design; a missed join is WEAK, a false one WRONG). Never a value code compared, the comments among the rows of one
    class family (`FAMILIES`) and the please-confirm rows too; a please-confirm row never joins a Recommendation (advice reads
    "shall" as "should"). A please-confirm row may join the comment that asks the same thing: the joined row is a comment. Its words
    are the rows' own, joined by code (`aim_review_editor_pass.joined_words`); every point keeps its own field and value.
  * MOVE points out of a code-composed list of blank values ("Please state the value ...: A (page 2); B (page 2)") into the rows that
    already ask the same field ON THE SAME PAGE: each moved point's field is one of the target's own fields (the same name as
    written, case kept) and its page one of the target's pages, the target asks too (the "ask" family: never advice or a firm
    finding), never a row holding a value code compared, and a comment's point never into a please-confirm row; the target keeps
    its words, and the moved point's own request is always added after "Also:" (composed by the list's own code; a whole-text
    repeat is dropped); the list is composed again by the same code from what is left (or goes). Under one field per row the page
    itself already joins a blank value with the row asking that field on its page, so a move is rare.

No rewrite and no split by the pass.

ON A WRITTEN PAPER (`WRITTEN_KINDS`: a contract, a specification, a procedure, a study;
16 Dec 2026, independent score of a live contract review: 5 of 18 WEAK rows were one point issued twice, by the writer and by the
checking engineer, under two names of the same place, and the field rule refused 3 of the 5 joins the editor would have asked for):
a row's "field" is the reviewer's own free name for the place in the paper ("6.3.4 vs 9.1.10 key personnel" and "6.3.4 removal of
key personnel"), never a value field of the paper, so two names of one point never match as written and the field rule cannot tell
anything. There a join the AI proposes is accepted WITHOUT the identical-fields rule (`WRITTEN_JOIN`); every other check stays (one
class family, no value compared by code, the rows share a page, no generic field, each row once). Code still decides nothing by the
rows' words: it only applies the AI's grouping, and every point keeps its own field and words (`joined_words`). On such a join
EVERY pair of rows shares a page (no chain across pages), and the row carries the team note "joined by the AI, to be checked" (never
in the comment's words). Every other kind (a datasheet, "other", a drawing, a calculation, unknown) keeps the identical-fields rule.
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
NO_PAGE = "rows where a row shares no page with another"
GENERIC = (
    "rows of a field that many rows of the sheet hold (a notes field or a heading)"
)
#: A field held by this many client rows of the sheet or more is generic (notes, a section heading): its rows are never joined on it.
GENERIC_AT = 3
#: The name of the written-paper join rule (module docstring), for the record and the tests.
WRITTEN_JOIN = "a written paper: rows of one point under different field names may join"

TASK = """TASK - GROUP THE ROWS OF THE CLIENT COMMENT SHEET. Below are the draft rows of a comment resolution sheet the COMPANY will send
to the contractor about one document. Each row is ONE decision the contractor must answer. One row per line: id, part, class, fields,
pages, request, and for a row of several points its points (n, field, page, own words); "list" is true for a list of values left blank.
You do NOT write any words: code writes every row from the rows' own words. You only say which rows belong together:
1. JOIN rows that ask the contractor the SAME thing, so it is one decision (for example the same value asked under two checklist
   items, or a please-confirm row asking what a comment already asks). %(rule)s Never join rows that ask different things.
2. MOVE points out of a row whose "list" is true into a row on the same page that already asks about that same field: give the
   target row and the point numbers (n) it takes.
%(written)sLeave out anything you are not sure of. Reply with ONE JSON object only and no other words:
{"joins": [{"rows": ["R1", "R4"]}],
 "moves": [{"row": "R9", "into": [{"row": "R3", "lines": [21]}]}]}
THE ROWS:
%(rows)s"""


#: Told to the editor on a written paper (`written`): there the field rule does not apply, so it is not promised.
WRITTEN_NOTE = """ON THIS PAPER a row's "fields" are the reviewer's own names for a place in the paper, and the rows were written by
different reviewers (a writer, a checking engineer, a page-by-page reader): the SAME point may stand in two rows under two names. Join
such rows when they ask the contractor the same thing; code then joins rows that share a page even when their fields are named
differently. Never join two different points of one clause.
"""
#: Told on a datasheet-like paper (as before).
FIELDS_NOTE = ""
FIELDS_RULE = (
    "Code joins only rows that share a page and have exactly\n   the same fields."
)
WRITTEN_RULE = "Code joins only rows that share a page."


#: The kinds whose rows' fields are the reviewers' own free names for a place in running text (a clause, a step): a CLOSED list
#: (review of #2273). A contract, a specification and a procedure are prose; "study" is the same prose (a HAZOP or a report: its
#: findings are named by section). Every other kind ("other", a drawing, a calculation, a datasheet, unknown) keeps the
#: identical-fields rule: its fields may be value fields of the paper.
WRITTEN_KINDS = frozenset({"contract", "specification", "procedure", "study"})


def written(kind) -> bool:
    """A paper whose rows' fields are the reviewers' own free names (`WRITTEN_KINDS`, the paper's recorded kind)."""
    return str(kind or "").strip().lower() in WRITTEN_KINDS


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


def prompt(rows: list[dict], kind=None) -> str:
    """The editor's request: on a written paper (`written`) it is told the same point may stand under two names."""
    free = written(kind)
    return TASK % {
        "rows": shown(rows),
        "written": WRITTEN_NOTE if free else FIELDS_NOTE,
        "rule": WRITTEN_RULE if free else FIELDS_RULE,
    }


def ask(model, rows: list[dict], carries: set[str], model_name: str, kind=None) -> dict:
    """ONE editor call. Raises `StepFailed` (a failed, refused or cut call: the caller keeps every row as drafted and says so)."""
    out = model.ask(
        step=STEP,
        model=model_name,
        system="",
        cached=None,
        prompt=prompt(rows, kind),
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
    # a please-confirm row's words never go into advice: a Recommendation's request reads "shall" as "should" (`as_advice`)
    from app.aim_review_card import RECOMMEND

    if any(r["part"] == "confirmation" for r in rows) and any(
        r["part"] == "comment" and r["class"] == RECOMMEND for r in rows
    ):
        return CLASS
    return None


def _as_written(name) -> str:
    """A field's name as written for a move: spaces folded and one trailing ":" or "." left out, the case KEPT (a unit's case is
    part of it: "Power (mW)" is not "Power (MW)")."""
    t = " ".join(str(name or "").split())
    return t[:-1].rstrip() if t.endswith((":", ".")) else t


def _fields(row: dict) -> frozenset[str]:
    return frozenset(field_key(f) for f in row["fields"])


def _join(
    prop, by_id: dict, used: set, held=None, free: bool = False
) -> tuple[dict | None, str | None]:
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
    # only rows of the IDENTICAL set of fields (three review rounds found ways for rows of different fields to pass a line or an
    # anchor rule: REVIEW.md, change the design; a missed join is WEAK, a false one WRONG)
    # on a written paper (`free`, `WRITTEN_JOIN`) the fields are the reviewers' own names of a place: not compared
    if any(
        not _fields(r) or (not free and _fields(r) != _fields(rows[0])) for r in rows
    ):
        return None, FIELDS
    if not _paged(rows, every_pair=free):
        return None, NO_PAGE
    # a field many rows of the sheet hold (notes, a heading) says nothing about the decision: never joined on it
    if any((held or {}).get(f, 0) >= GENERIC_AT for r in rows for f in _fields(r)):
        return None, GENERIC
    # the kept row (its words first): the first comment named, else the first row named
    part = target_part(rows)
    rows.sort(key=lambda r: r["part"] != part)
    change = {"kind": "join", "part": part, "from": [r["key"] for r in rows], "from_parts": [r["part"] for r in rows],
              "lines": sorted(n for r in rows for n in r["key"])}  # fmt: skip
    if free and any(_fields(r) != _fields(rows[0]) for r in rows):
        change["free"] = (
            True  # joined under `WRITTEN_JOIN`: the team note says so (`aim_review_editor_pass.team_words`)
        )
    return change, None


def _paged(rows: list[dict], every_pair: bool = False) -> bool:
    """Every row shares at least one page with another row of the group (both routes; never a join across pages). `every_pair` (a
    written paper's join, `WRITTEN_JOIN`): EVERY pair of rows shares a page, so no chain 3 -> 3/4 -> 4 joins rows of two pages."""
    if every_pair:
        return all(
            set(r["pages"]) & set(o["pages"])
            for i, r in enumerate(rows)
            for o in rows[i + 1 :]
        )
    return all(
        any(set(r["pages"]) & set(o["pages"]) for o in rows if o is not r) for r in rows
    )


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
        if (
            family(t["class"]) != _ASK or family(row["class"]) != _ASK
        ):  # a blank value asks: only into a row that asks too
            return None, CLASS
        # the name as written, case KEPT: "Power (mW)" is not "Power (MW)"
        named = {_as_written(f) for f in t["fields"]}
        if any(_as_written(by_n[n]["field"]) not in named for n in g):
            return None, NOT_ITS_FIELD
        # a blank value goes only to a row asking on its own page
        if any(by_n[n].get("page") not in t["pages"] for n in g):
            return None, NO_PAGE
        parts.append(
            {"part": t["part"], "lines": sorted({*t["key"], *g}), "keep": t["key"]}
        )
    rest = sorted(set(row["key"]) - set(moved))
    if rest:
        parts.append({"part": row["part"], "lines": rest, "rest": True})
    return {"kind": "move", "part": row["part"], "from": [row["key"], *(t["key"] for t in targets)],
            "from_parts": [row["part"], *(t["part"] for t in targets)], "parts": parts}, None  # fmt: skip


def held_by(rows) -> dict[str, int]:
    """{field as code compares it: how many of these rows hold it} (a row counts once per field)."""
    out: dict[str, int] = {}
    for r in rows:
        for f in _fields(r):
            out[f] = out.get(f, 0) + 1
    return out


def checked(
    answer, rows: list[dict], held: dict[str, int] | None = None, kind=None
) -> tuple[list[dict], dict[str, int]]:
    """(the groupings code accepts, {reason: how many proposals were refused}). Joins first, then moves; a row takes part in one
    grouping at most (a later proposal that names it again is refused). `held`: how many client rows of the sheet hold each field
    (`held_by`; the given rows when not given). `kind`: the paper's kind; on a written paper (`written`) a join is not refused for
    rows whose fields are named differently (`WRITTEN_JOIN`)."""
    free = written(kind)
    by_id = {r["id"]: r for r in rows}
    held = held_by(rows) if held is None else held
    used: set[str] = set()
    changes: list[dict] = []
    refused: dict[str, int] = {}
    for key, check in (("joins", _join), ("moves", _move)):
        props = answer.get(key) if isinstance(answer, dict) else None
        for prop in props if isinstance(props, list) else []:
            change, why = (
                (
                    _join(prop, by_id, used, held, free)
                    if check is _join
                    else check(prop, by_id, used)
                )
                if isinstance(prop, dict)
                else (None, UNKNOWN)
            )
            if change is not None:
                changes.append(change)
                used |= {i for i, r in by_id.items() if r["key"] in change["from"]}
            elif why:
                refused[why] = refused.get(why, 0) + 1
    return changes, refused
