"""THE CRS EDITOR PASS, the model's side (owner's acceptance targets for the client comment sheet, 7 Dec 2026: no genuine duplicates,
one independent decision per row). ONE call at the end of a general review, on the connected Claude app, that sees the DRAFT CLIENT
ROWS only (row id, part, class, fields, pages, the request; a row of several points also lists each point's number, field, page and
own words). The model only GROUPS: it never writes a word of a row (two review rounds showed that code cannot prove an AI-written
request keeps the meaning; REVIEW.md: three rounds of one fault kind = change the design). Code checks every grouping here; one that
breaks a rule is ignored (the rows stay as drafted) and counted:

  * JOIN rows that are the same decision, only when every row shares a page with another row of the group, by one of two routes:
    (1) every row has the IDENTICAL set of fields (`aim_review_one_finding.field_of`, the whole name as written: "pressure (barg)" is
    not "pressure", "minimum design temperature" is not "design temperature"; REVIEW.md: never decide "the same field" by trimming
    words); or (2) rows of different fields that the model grouped (code never proposes one), where no two rows rest on page rows
    of their own that each state a value (`_two_values`: "MAWP 20 barg" and "hydrotest pressure 20 barg" are two quantities),
    every two rows rest on one IDENTICAL quoted page line (spaces folded, case kept, never empty) that no other row of the sheet
    rests on (`lines_of`) and that is PROVEN to hold one value only (at most one number, no list mark, at most one value with its unit: `_single`), and every two rows share an ANCHOR in their own words (`anchors`) that NO other row of the client sheet
    holds, decided, rejected and hidden rows included (`sheet`, read from the unmasked page): a number with its unit as written by
    the app's own reader (`claims.extract_measurements`; "7.6 bar" is not "7.6 barg", case kept; never a bound or a tolerance,
    `_bounded`, never "5A/6A"), or an identifier-like token (3 or more characters with a letter, and a digit, or an inner hyphen with
    a capital that does not start a part: "G1.0", "P-101A", "PSV-AB"; never "Single-phase" or "Joule-Thomson", never a date);
    never a page or clause reference, a rule book's number, a word of a cited book's name or clause, or a token of the paper's own
    names (`_of_paper`). Never on a page alone. Both routes: never a value code compared, the comments among the rows of one class
    family (`FAMILIES`) and the please-confirm rows too; a please-confirm row never joins a Recommendation (advice reads "shall" as
    "should"). A please-confirm row may join the comment that asks the same thing: the joined row is a comment. Its words are the
    rows' own, joined by code (`aim_review_editor_pass.joined_words`); every point keeps its own field and value.
  * MOVE points out of a code-composed list of blank values ("Please state the value ...: A (page 2); B (page 2)") into the rows that
    already ask the same field ON THE SAME PAGE: each moved point's field is one of the target's own fields (the same name as
    written, case kept) and its page one of the target's pages, the target asks too (the "ask" family: never advice or a firm
    finding), never a row holding a value code compared, and a comment's point never into a please-confirm row; the target keeps
    its words, and the moved point's own request is always added after "Also:" (composed by the list's own code; a whole-text
    repeat is dropped); the list is composed again by the same code from what is left (or goes). Under one field per row the page
    itself already joins a blank value with the row asking that field on its page, so a move is rare.

No rewrite and no split by the pass.
"""

from __future__ import annotations

import json
import re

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
NO_PAGE, NO_ANCHOR, TWO_VALUES = (
    "rows where a row shares no page with another",
    "rows of different fields where two rows share no value with its unit and no identifier that only they hold",
    "rows of different fields that each state their own value on the paper",
)
NO_LINE = "rows of different fields that do not rest on one quoted line of the paper that only they rest on"
#: A row's quoted page line as a mark of the sheet (`marks`): a line feed first, which no anchor holds (anchors are whole words).
LINE = "\n"
#: The words that make the token after them a reference to a place, never an anchor ("page 12", "clause 4.1a", "table 3B").
_PLACE_WORDS = frozenset(
    {"page", "pages", "p.", "pp.", "clause", "clauses", "cl.", "section", "sec.", "para", "para.", "paragraph",
     "table", "figure", "fig.", "annex", "appendix", "item", "note", "rev", "rev.", "revision", "sheet", "line"}
)  # fmt: skip
#: The families of rule books: the token after one (or a token that starts "<family>-") is a book's number, never an anchor.
_BOOK_WORDS = frozenset(
    {"ISO", "API", "ASME", "NACE", "IEC", "EN", "BS", "ASTM", "MSS", "DIN", "SAES", "SAMSS", "AWS", "ANSI", "NFPA", "IEEE"}
)  # fmt: skip
#: What makes a value a bound or a tolerance, never an anchor ("±0.5 mm", "20 +/- 2 barg", "10-20 barg", "max 20 barg", "at least
#: 20 barg"): a mark right before it, a phrase ending right before it, or a word right after it.
_BOUND_MARKS = (
    "\u00b1",
    "+/-",
    "+-",
    "-",
    "\u2013",
    "\u2212",
    "~",
    "<",
    ">",
    "\u2264",
    "\u2265",
)
_BOUND_BEFORE = (
    "max", "max.", "maximum", "min", "min.", "minimum", "at least", "at most", "not more than", "not less than", "no more than",
    "no less than", "exceed", "exceeds", "exceeding", "up to", "below", "above", "under", "over", "less than", "greater than",
    "more than", "between", "within", "range", "tolerance", "limit", "limited to", "upto",
)  # fmt: skip
_BOUND_AFTER = (
    "\u00b1", "+/-", "+-", "max", "min", "(max", "(min", "or less", "or more", "or above", "or below", "or lower", "or higher",
    "or greater", "and higher", "and lower", "and above", "and below", "and over", "and under", "limit", "-", "\u2013", "to ",
)  # fmt: skip
_EDGE = "()[]{}.,;:!?\"'\u201c\u201d\u2018\u2019"  # the curly quotes written as escapes

TASK = """TASK - GROUP THE ROWS OF THE CLIENT COMMENT SHEET. Below are the draft rows of a comment resolution sheet the COMPANY will send
to the contractor about one document. Each row is ONE decision the contractor must answer. One row per line: id, part, class, fields,
pages, request, and for a row of several points its points (n, field, page, own words); "list" is true for a list of values left blank.
You do NOT write any words: code writes every row from the rows' own words. You only say which rows belong together:
1. JOIN rows that ask the contractor the SAME thing, so it is one decision (for example the same value asked under two checklist
   items, or a please-confirm row asking what a comment already asks). Code joins only rows that share a page, with exactly the
   same fields, or with the same value with its unit or the same identifier that no other row holds. Never join rows that ask
   different things.
2. MOVE points out of a row whose "list" is true into a row on the same page that already asks about that same field: give the
   target row and the point numbers (n) it takes.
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
    prop, by_id: dict, used: set, sheet=None, identity=()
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
    if any(not _fields(r) for r in rows):
        return None, FIELDS
    if not _paged(rows):
        return None, NO_PAGE
    if any(_fields(r) != _fields(rows[0]) for r in rows):
        why = _anchored(rows, sheet, identity)
        if why:
            return None, why
    # the kept row (its words first): the first comment named, else the first row named
    part = target_part(rows)
    rows.sort(key=lambda r: r["part"] != part)
    return {"kind": "join", "part": part, "from": [r["key"] for r in rows], "from_parts": [r["part"] for r in rows],
            "lines": sorted(n for r in rows for n in r["key"])}, None  # fmt: skip


def _paged(rows: list[dict]) -> bool:
    """Every row shares at least one page with another row of the group (both routes; never a join across pages)."""
    return all(
        any(set(r["pages"]) & set(o["pages"]) for o in rows if o is not r) for r in rows
    )


def _of_paper(anchor: str, identity) -> bool:
    """Is this anchor part of the paper's own identity (its file name, shown name, title, number or submittal number)? Compared with
    case and spaces folded, inside the whole name (the safe side: such a token is on every row about the paper)."""
    a = "".join(anchor.split()).casefold()
    return any(a in "".join(str(name).split()).casefold() for name in identity or ())


def _after_bound(before: str) -> bool:
    """Does the text right before a value make it a bound, a tolerance or the end of a range?"""
    b = before.rstrip()
    if b.endswith(_BOUND_MARKS):
        return True
    words = b.casefold().split()
    tail = " ".join(words[-4:])
    if any(tail == w or tail.endswith(" " + w) for w in _BOUND_BEFORE):
        return True
    # "10 to 20 barg", "10 and 20 barg": the end of a range
    return (
        len(words) >= 2
        and words[-1] in ("to", "and", "or")
        and any(c.isdigit() for c in words[-2])
    )


def _before_bound(after: str) -> bool:
    a = after.lstrip().casefold()
    return any(a.startswith(w) for w in _BOUND_AFTER)


def _bounded(sentence: str, value: str, unit: str) -> bool:
    """A value with its unit as written is a bound or a tolerance anywhere in the sentence, or cannot be found as written (the safe
    side: never an anchor)."""
    at, found = 0, False
    while True:
        i = sentence.find(value, at)
        if i < 0:
            return not found
        j = i + len(value)
        k = j + (len(sentence[j:]) - len(sentence[j:].lstrip(" ")))
        prev = sentence[i - 1 : i]
        if sentence.startswith(unit, k) and not (prev.isdigit() or prev == "."):
            found = True
            end = k + len(unit)
            if _after_bound(sentence[:i]) or _before_bound(sentence[end:]):
                return True
            # "5A/6A": a code or a pair of sizes, never a value with its unit
            if sentence[end : end + 1] == "/" and sentence[end + 1 : end + 2].isdigit():
                return True
        at = j


def anchors(row: dict, identity=()) -> frozenset[str]:
    """A row's anchors in its own words (`request`): each number with its unit as the app's reader reads it (`claims`), written as
    "<value> <unit>" with the unit's case kept, unless it is a bound or a tolerance (`_bounded`: a comparator, "\u00b1", "+/-", a
    range, max, min, at least ...); each identifier-like token (3 or more characters holding a letter, and a digit, or a hyphen inside
    with a capital; never a unit alone, never a date). Never the token after a place word (`_PLACE_WORDS`: a page, clause, table ...
    reference) or after a rule book's family (`_BOOK_WORDS`), never a token of a cited book's name or clause (`refs`), never a token
    of the paper's own identity (`_of_paper`)."""
    from app import claims

    refs = {t.strip(_EDGE) for ref in row.get("refs") or () for t in str(ref).split()}
    words = str(row.get("request") or "").split()

    def reference(i: int, w: str) -> bool:
        token, prev = w.strip(_EDGE), words[i - 1].strip(_EDGE) if i else ""
        return (
            (i and words[i - 1].lower() in _PLACE_WORDS)
            or prev in _BOOK_WORDS
            or token.split("-")[0] in _BOOK_WORDS
            or token in refs
        )

    # a reference to a place or to a rule book is no anchor: its token is taken out before anything is read
    kept = [w for i, w in enumerate(words) if not reference(i, w)]
    text = " ".join(kept)
    out: set[str] = set()
    for sentence in claims.split_sentences(text) or [text]:
        for m in claims.extract_measurements(sentence):
            if (
                m.raw_value
                and m.raw_unit
                and not m.comparator
                and not _bounded(sentence, m.raw_value, m.raw_unit)
            ):
                out.add(f"{m.raw_value} {m.raw_unit}")
    for i, word in enumerate(kept):
        token = word.strip(_EDGE)
        if (
            len(token) < 3
            or claims.is_unit(token)
            or not any(c.isalpha() for c in token)
        ):
            continue  # a unit alone ("m3/h"), a bare number, a date in figures
        if _after_bound(" ".join(kept[:i])) or _date(token):
            continue
        # a hyphenated plain word ("single-phase", "Built-up", "Joule-Thomson") names nothing: a hyphen counts only with a capital
        # that is not the first letter of one of its parts ("PSV-A", "HV-ABC")
        if any(c.isdigit() for c in token) or (
            "-" in token[1:-1]
            and any(c.isupper() for part in token.split("-") for c in part[1:])
        ):
            out.add(token)
    return frozenset(a for a in out if not _of_paper(a, identity))


_MONTHS = (
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
)


def _date(token: str) -> bool:
    """ "07-Dec-2026", "Dec-2026", "2026-Dec-07": a date written with a month's name."""
    parts = token.replace("/", "-").replace(".", "-").split("-")
    return len(parts) >= 2 and any(
        p[:3].casefold() in _MONTHS and p.isalpha() for p in parts
    )


def _two_values(rows: list[dict]) -> bool:
    """Do two rows each rest on a page row of their own that states a value (a point's quoted page line holding a number with its
    unit, `page_row`), which the other row does not rest on? Two different page rows, each with its own value ("MAWP 20 barg" and
    "hydrotest pressure 20 barg"), are two quantities, never one decision, however alike their words. A point that does not carry
    the fact counts as its own valued row (the safe side)."""

    def stated(r):
        return {
            ln["page_row"] if "page_row" in ln else ("unknown", r["id"], i)
            for i, ln in enumerate(r.get("lines") or ())
            if ln.get("page_row", True)
        }

    for i, a in enumerate(rows):
        for b in rows[:i]:
            sa, sb = stated(a), stated(b)
            if (sa - sb) and (sb - sa):
                return True
    return False


def lines_of(row: dict) -> frozenset[str]:
    """The quoted page lines a row rests on, as marks (`LINE` first): spaces folded, the case KEPT, never an empty one."""
    return frozenset(
        LINE + q
        for ln in row.get("lines") or ()
        if (q := " ".join(str(ln.get("quote") or "").split()))
    )


#: What makes a line a list: a mark outside a unit token ("20/15", "A216 WCB/CF8M", "20, 15", "20; 15", "300# & 150#", "2 x 3").
_LIST_MARKS = ("/", ",", ";", "&", "+", "\u00d7")
_LIST_WORDS = frozenset({"and", "or", "x"})
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _single(line: str) -> bool:
    """Is a quoted page line PROVEN to hold one value only (the only line two rows of different fields may be joined on)? All of:
    at most ONE number outside a unit token (a digit run inside a code word such as "A216" counts; "m3/h" and "kg/m3" do not); no
    list mark outside a unit token ("/", ",", ";", "&", "+", "and", "or", "x"); at most one value with its unit read by the app's
    reader (`claims`). Anything else is not proven: no join on it (a missed join is WEAK, a false one WRONG)."""
    from app import claims

    text = line.removeprefix(LINE)
    numbers = 0
    for word in text.split():
        core = word.strip(_EDGE)
        # a unit's own "/" and figures ("m3/h", "kg/m3") are no list and no number
        if core and claims.is_unit(core):
            word = word.replace(core, "", 1)
        elif core.casefold() in _LIST_WORDS:
            return False
        if any(mark in word for mark in _LIST_MARKS):
            return False
        numbers += len(_NUMBER.findall(word))
    if numbers > 1:
        return False
    found = [
        m
        for sentence in (claims.split_sentences(text) or [text])
        for m in claims.extract_measurements(sentence)
        if m.raw_unit
    ]
    return len(found) <= 1


def marks(row: dict, identity=()) -> frozenset[str]:
    """A row's marks on the sheet: its anchors and the quoted page lines it rests on."""
    return anchors(row, identity) | lines_of(row)


def sheet_of(rows: list[dict], identity=()) -> list[tuple[str, frozenset[str]]]:
    """[(row id, its marks)] of the given rows: the sheet a join's marks are counted over when no other is given."""
    return [(r["id"], marks(r, identity)) for r in rows]


def _anchored(rows: list[dict], sheet=None, identity=()) -> str | None:
    """Why rows of different fields may not be one row, or None: no two rows each stating its own value of a different field
    (`_two_values`), every two rows rest on one identical quoted page line (`lines_of`) and share an anchor (`anchors`) that NO row of
    the sheet outside the group holds (`sheet`: every client row, decided, rejected and hidden ones included, as [(id, marks)]; the
    rows themselves when not given). Never on a page alone."""
    if _two_values(rows):
        return TWO_VALUES
    sheet = sheet_of(rows, identity) if sheet is None else sheet
    ids = {r["id"] for r in rows}
    elsewhere = {a for rid, held in sheet if rid not in ids for a in held}
    # every two rows rest on one IDENTICAL quoted page line that no other row of the sheet rests on
    # only a line PROVEN to hold one value (`_single`): two rows on a line of several values may be two decisions
    lines = [{q for q in lines_of(r) - elsewhere if _single(q)} for r in rows]
    if any(not lines[i] & lines[j] for i in range(len(rows)) for j in range(i)):
        return NO_LINE
    held = [anchors(r, identity) - elsewhere for r in rows]
    for i in range(len(rows)):
        for j in range(i):
            if not held[i] & held[j]:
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


def checked(
    answer, rows: list[dict], sheet=None, identity=()
) -> tuple[list[dict], dict[str, int]]:
    """(the groupings code accepts, {reason: how many proposals were refused}). Joins first, then moves; a row takes part in one
    grouping at most (a later proposal that names it again is refused). `sheet`: every row of the client sheet with its anchors
    ([(id, anchors)]; the offered rows' ids are their own), `identity`: the paper's own names (`anchors`)."""
    by_id = {r["id"]: r for r in rows}
    sheet = sheet_of(rows, identity) if sheet is None else sheet
    used: set[str] = set()
    changes: list[dict] = []
    refused: dict[str, int] = {}
    for key, check in (("joins", _join), ("moves", _move)):
        props = answer.get(key) if isinstance(answer, dict) else None
        for prop in props if isinstance(props, list) else []:
            change, why = (
                (
                    _join(prop, by_id, used, sheet, identity)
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
