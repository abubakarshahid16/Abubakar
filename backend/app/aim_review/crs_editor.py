"""THE CRS EDITOR PASS (owner's acceptance targets for the client comment sheet, 7 Dec 2026: no genuine duplicates, one independent
decision per row, concise professional COMPANY comments). ONE call at the end of a general review, on the review's own engine, that
sees the DRAFT CLIENT ROWS only (row id, part, class, fields, pages, the request, the basis; a row of several points also lists each
point's number, field, page and own words). No page of the paper, no quote and no rule text is sent: nothing beyond what the rows
already carry. The model PROPOSES; code checks every proposal here and anything that breaks a rule is ignored (the row stays as
drafted) and counted:

  * JOIN rows that ask the contractor for the same thing (one decision): the comments among them of one class family (`FAMILIES`),
    the please-confirm rows among them of one family too (a please-confirm row joins the comment asking the same thing: the joined
    row is a comment), never a row holding a value code compared (a held standard's Pass or Fail by code), and the rows must be linked
    by a shared page, a shared field (exact folded name) or a shared standard clause. A join takes effect only with ONE valid request.
  * MOVE points of a row listing many asks into the rows that already ask the same thing (each target under the join's rules, its
    request keeping what it asked and naming each field it takes); the row keeps the rest; together the requests keep everything the
    row's request said.
  * SPLIT a row of several points into parts: the parts must partition the row's points exactly (every point once), each with one
    valid request; together they keep everything the row's request said.
  * REWRITE a request: it keeps every number (with its unit), every identifier (standard, clause, tag), every standard name of the
    run and every field name the request had, adds none, names no page (the sheet shows each row's page), carries no template or
    process words and nothing the contractor copy may not carry (`aim_review_contractor.INTERNAL_V2`, the stricter of its two guards), says "requires" / "shall" / "must" only when every basis of the row is a contract
    requirement, and stays under `REQUEST_CAP` characters.

When the page and the files apply a stored request, its FORM is checked again (`form_refusal`: the contractor copy's internal-word
guard of that moment; `aim_review_editor_pass.reword`). Containment is used here only to REFUSE (a field or standard said differently is refused, never joined): a refusal keeps the
draft, which is the safe side (REVIEW.md: never decide "the same field" by trimming words).
"""

from __future__ import annotations

import json
import re

from .engine import StepFailed

STEP = "aim_crs_editor"
MAX_TOKENS = 16000
#: The longest request the editor may write (characters, after spacing is made single).
REQUEST_CAP = 400
#: A point's own words shown to the editor for a row of several points are cut at this length (the request shows them in full).
LINE_WORDS = 300

#: The class families a join may stay within: a missing value and a clarification question both ask the contractor for something;
#: every other class is its own family (a firm finding never joins a question).
_ASK = "ask"
FAMILIES = {"Missing information": _ASK, "Clarification question": _ASK}

#: Refusal reasons (counted, never with text).
UNKNOWN, TWICE, PART, CODE, CLASS, UNLINKED, LINES = (
    "unknown row",
    "row used twice",
    "different part",
    "a value compared by code",
    "different class",
    "no shared page, field or clause",
    "parts do not cover the row's points exactly",
)
EMPTY, LONG, PAGE, TEMPLATE, INTERNAL_WORDS, OBLIGATION = (
    "empty request",
    "request too long",
    "page number in the request",
    "template or process words",
    "words the contractor copy may not carry",
    "requirement word without a contract basis",
)
#: Any mention of the review's library ("the library does not hold ...", "the review's library does not ...", "... in the library"):
#: a request to the contractor never speaks of where the reviewer looked, and the contractor copy's own rewording (`for_contractor`)
#: covers only one phrasing of it.
LIBRARY = "the review's library words"
_LIBRARY_WORDS = re.compile(r"(?i)\blibrar(?:y|ies)\b")
NUMBER_LOST, NUMBER_ADDED, UNIT, STANDARD, FIELD_LOST, FIELD_ADDED = (
    "a number was dropped",
    "a number was added",
    "a number's unit changed",
    "a standard was dropped or added",
    "a field name was dropped",
    "a field name was added",
)
MEANING, MOVED, NAME_ADDED = (
    "a comparison or negation word was dropped or added",
    "a value was put with another field",
    "a capitalised name or code was added",
)

_PAGE_REF = re.compile(
    r"\(?\b(?:on\s+|see\s+)?(?:pages?|pg\.?|p\.)\s*\d+(?:\s*(?:,|and|to|&|-|\u2013)\s*\d+)*\)?",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d+(?:\.\d+)*")
_OBLIGATION = re.compile(
    r"\b(?:requires?|required|requirements?|shall|must|mandatory|mandates?|obligatory|should|ought to|needs? to)\b",
    re.IGNORECASE,
)
#: Words that bound or turn a value round: a request keeps each one its draft has and adds none (sign words count as written).
_COMPARE = re.compile(
    r"\b(?:at least|at most|not less than|not more than|no less than|no more than|less than|more than|greater than|lower than|"
    r"higher than|minimum|maximum|min|max|below|above|up to|exceeds?|exceeding|within|between)\b|[\u2264\u2265<>]",
    re.IGNORECASE,
)
_NEGATION = re.compile(r"\b(?:not|no|never|none|without|cannot)\b|n't\b", re.IGNORECASE)
#: A capitalised name or code (two or more capitals: a standard's publisher, a tag prefix): a request names none its rows do not.
_CAPITALS = re.compile(r"\b[A-Z][A-Z0-9&]+\b")
#: The parties a COMPANY request may name although the draft did not.
_PARTIES = {"COMPANY", "CONTRACTOR", "VENDOR", "SUPPLIER"}
#: The draft's own template and the app's process words: never in a request the editor writes.
_TEMPLATE = re.compile(
    r"leaves? blank or marks? to be confirmed|\bpaper says\b|\brule says\b|\bwe ask\b|\bthe same point at\b|\bthe paper\b"
    r"|\balso:|\bchecklist\b|\bto be checked\b",
    re.IGNORECASE,
)

TASK = """TASK - EDIT THE CLIENT COMMENT SHEET. Below are the draft rows of a comment resolution sheet the COMPANY will send to the
contractor about one document. Each row is ONE decision the contractor must answer. One row per line: id, part, class, fields, pages,
request, basis, contract ("yes" when every basis of the row is a requirement of the project contract or specification), and for a
row of several points its points (n, field, page, own words).
Make the sheet read as a senior COMPANY engineer writes it. You may propose three kinds of change; code checks every one and ignores
any that breaks a rule below (the row then stays as drafted).
1. JOIN rows that ask the contractor for the SAME thing, so it is one decision: the same value, document or concern asked by
   several rows, also under different checklist items or field names (for example the same value asked once per tag, one value asked
   under two standards, a please-confirm row asking what a comment already asks: it joins the comment). Comments of one class only.
   Give the row ids and ONE request for the joined row. Never join rows that ask for different things, even on one page.
2. MOVE points out of a row that lists many asks into the rows that already ask the same thing: for each target row its id, the
   point numbers (n) it takes and ONE request covering what it asked and what it takes; "rest" is the request for the points left
   (leave "rest" out when none are left).
3. SPLIT a row that holds two or more UNRELATED asks: give its parts; each part lists the point numbers (n) it keeps (every point
   of the row in exactly one part) and has ONE request.
4. REWRITE a row's request concisely: one or two sentences, COMPANY voice addressed to the contractor ("Please state ...",
   "Please provide ...", "Please confirm ..."), actionable.
RULES for every request you write: keep every number with its unit and sign as written, every word that bounds or negates a value
("at least", "maximum", "not", ...), every standard and clause identifier and every field name the row's request has (a joined row:
every joined row's), each value with its own field; add no number, standard, clause, field or name that the request does not have; no
page number (the sheet shows each row's page); none of the draft's template words ("leaves blank or marks to be confirmed", "Paper says",
"We ask", "the paper"); never name the AI, a model, a reviewer, the checklist or a library; write "requires", "shall", "must",
"should" or "needs to" only when the row's contract is "yes", otherwise write "per <standard> (contract applicability to be confirmed)"; at most 400 characters.
Leave a row out of your answer when its request is already concise and correct.
Reply with ONE JSON object only and no other words:
{"joins": [{"rows": ["R1", "R4"], "request": "..."}],
 "moves": [{"row": "R9", "into": [{"row": "R3", "lines": [21, 22], "request": "..."}], "rest": "..."}],
 "splits": [{"row": "R7", "parts": [{"lines": [12, 13], "request": "..."}, {"lines": [14], "request": "..."}]}],
 "rewrites": [{"row": "R2", "request": "..."}]}
THE ROWS:
%(rows)s"""


# ------------------------------------------------------------------ the call


def shown(rows: list[dict]) -> str:
    """The rows as the editor sees them: one JSON object per line."""
    out = []
    for r in rows:
        item = {"id": r["id"], "part": r["part"], "class": r["class"], "fields": r["fields"], "pages": r["pages"],
                "request": r["request"], "basis": r["basis"], "contract": "yes" if r["contract"] else "no"}  # fmt: skip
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


# ------------------------------------------------------------------ the text check


def fold(text) -> str:
    """Lower case, every run of characters that are not letters or digits made one space (a field or a standard compared whole)."""
    return " ".join(re.sub(r"[^0-9a-z]+", " ", str(text or "").casefold()).split())


def _has(text_folded: str, name_folded: str) -> bool:
    return bool(name_folded) and f" {name_folded} " in f" {text_folded} "


def _numbers(text: str) -> set:
    """Every number as written (digits) and every stated value with its sign (the app's own reader, `numparse`)."""
    from app import numparse

    plain = _PAGE_REF.sub(" ", text)
    return set(_NUMBER.findall(plain)) | {
        ("value", k) for k in numparse.stated_number_keys(plain)
    }


def _measures(text: str) -> set[tuple[str, str]] | None:
    """(value, unit, comparator) of every number with a unit the app's unit reader knows, the value and the unit AS WRITTEN (never
    converted or normalised: "10 barg" is not "10 bar", "1.6 mm" not "1.6 in", "5 MW" not "5 mW"); None when it cannot read the text."""
    from app import claims

    try:
        found = claims.extract_measurements(_PAGE_REF.sub(" ", text))
    except (
        ValueError,
        TypeError,
        ArithmeticError,
    ):  # an unreadable text is refused (the draft stays), never guessed
        return None
    return {(str(m.raw_value), str(m.raw_unit), str(m.comparator or "")) for m in found}


def _identifiers(text: str) -> set[str]:
    """The standard, clause and tag identifiers in the text, by the app's own identifier reader (`fts_index.IDENTIFIER`: a code
    of letters and a number, a clause number, a tag), spacing and hyphens made one space; never a list of standards here."""
    from app.fts_index import IDENTIFIER

    return {
        " ".join(re.split(r"[\s\-]+", m)).casefold()
        for m in IDENTIFIER.findall(_PAGE_REF.sub(" ", text))
    }


def _without(text: str, names: list[str]) -> str:
    """The text with every named field taken out (a field's own words, such as "NPSH required", are not an obligation)."""
    out = text
    for name in sorted({n for n in names if n}, key=len, reverse=True):
        out = re.sub(re.escape(name), " ", out, flags=re.IGNORECASE)
    return out


def _words(pattern: re.Pattern, text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for m in pattern.finditer(text):
        w = " ".join(m.group(0).casefold().split())
        out[w] = out.get(w, 0) + 1
    return out


def _fewer(a: dict[str, int], b: dict[str, int]) -> bool:
    """`b` lacks some word of `a` (counted)."""
    return any(b.get(w, 0) < n for w, n in a.items())


def _negated_values(text: str) -> int:
    """How many negation words stand in a sentence that holds a number (a negated value: "is not 25 kW")."""
    parts = re.split(r"[.;!?](?:\s|$)", text)
    return sum(sum(_words(_NEGATION, x).values()) for x in parts if re.search(r"\d", x))


def meaning_refusal(
    text: str, original: str, said: str, own: list[str], keep: bool = True
) -> str | None:
    """A comparison word ("at least", "maximum", ...) dropped (with `keep`) or added, a negation added, or a negated value's
    negation dropped; field names are taken out first (a field called "minimum ..." is no comparison)."""
    t, o, w = (_without(x, own) for x in (text, original, said))
    if (keep and _fewer(_words(_COMPARE, o), _words(_COMPARE, t))) or _fewer(
        _words(_COMPARE, t), _words(_COMPARE, w)
    ):
        return MEANING
    if _fewer(_words(_NEGATION, t), _words(_NEGATION, w)):
        return MEANING
    if keep and _negated_values(o) > sum(_words(_NEGATION, t).values()):
        return MEANING
    return None


def _pairs(text: str, fields: list[str]) -> tuple[set[tuple], set[str]]:
    """({(field, value, unit, comparator)} of each value with a unit and the nearest field named before it, {the fields named})."""
    low, spots = text.casefold(), []
    for f in {fold(x) for x in fields if len(fold(x)) >= 3}:
        pat = (
            r"(?<![0-9a-z])"
            + r"[^0-9a-z]+".join(map(re.escape, f.split()))
            + r"(?![0-9a-z])"
        )
        spots += [(m.end(), -m.start(), f) for m in re.finditer(pat, low)]
    spots.sort()
    out = set()
    for value, unit, comp in _measures(text) or ():
        pat = (
            r"(?<![0-9.])"
            + re.escape(value.casefold())
            + r"\s*"
            + re.escape(unit.casefold())
        )
        for m in re.finditer(pat, low):
            before = [sp for sp in spots if sp[0] <= m.start()]
            out.add((before[-1][2] if before else None, value, unit, comp))
    return out, {sp[2] for sp in spots}


def moved_refusal(text: str, said: str, own: list[str]) -> str | None:
    """With two or more fields named, every value must stand after the field the rows said it with (no value moved to another field)."""
    new, named = _pairs(text, own)
    if len(named) < 2:
        return None
    old, _named = _pairs(said, own)
    return MOVED if any(p[0] is not None and p not in old for p in new) else None


def names_refusal(text: str, said: str) -> str | None:
    """A capitalised name or code the rows did not say (a standard's publisher named bare, "per NORSOK"): refused."""
    have = set(_CAPITALS.findall(said)) | _PARTIES
    return NAME_ADDED if set(_CAPITALS.findall(text)) - have else None


def _form(text) -> str | None:
    return " ".join(text.split()) if isinstance(text, str) else None


def form_refusal(
    text: str | None, contract: bool, field_names: list[str]
) -> str | None:
    """The checks of a request's FORM alone: not empty, under the cap, no page, no template, nothing internal, no word of
    the review's library and nothing the contractor copy would reword (`aim_review_contractor.for_contractor`), no obligation word
    without a contract basis."""
    from app import aim_review_contractor as C

    if not text:
        return EMPTY
    if len(text) > REQUEST_CAP:
        return LONG
    if _PAGE_REF.search(text):
        return PAGE
    if _TEMPLATE.search(text):
        return TEMPLATE
    if any(re.search(pattern, text) for pattern, _what in C.INTERNAL_V2) or any(
        h and h in text for h in C.HIDDEN
    ):
        return INTERNAL_WORDS
    if _LIBRARY_WORDS.search(text) or C.for_contractor(text) != text:
        return LIBRARY
    if not contract and _OBLIGATION.search(_without(text, field_names)):
        return OBLIGATION
    return None


def content_refusal(
    text: str,
    original: str,
    own: list[str],
    universe: dict,
    keep: bool = True,
    said: str | None = None,
) -> str | None:
    """The checks of a request's CONTENT against the draft it replaces: with `keep`, every number, (number, unit), identifier
    (standard, clause, tag), standard name and own field name of the draft (`original`) is still there; always, nothing of these is added beyond what the
    rows the editor saw say (`said`: the drafts and each point's own words; the draft alone when not given): no field of another row,
    no standard of the run, no number or family they do not have."""
    said = original if said is None else said
    new, old, allowed = fold(text), fold(original), fold(said)
    if keep and _numbers(original) - _numbers(text):
        return NUMBER_LOST
    if _numbers(text) - _numbers(said):
        return NUMBER_ADDED
    m_new, m_old, m_said = _measures(text), _measures(original), _measures(said)
    if (
        m_new is None
        or m_old is None
        or m_said is None
        or (keep and m_old - m_new)
        or (m_new - m_said)
    ):
        return UNIT
    if (keep and _identifiers(original) - _identifiers(text)) or (
        _identifiers(text) - _identifiers(said)
    ):
        return STANDARD
    for std in universe.get("standards", ()):
        if (keep and _has(old, std) and not _has(new, std)) or (
            _has(new, std) and not _has(allowed, std)
        ):
            return STANDARD
    own_keys = {fold(f) for f in own}
    if keep and any(_has(old, f) and not _has(new, f) for f in own_keys):
        return FIELD_LOST
    why = (
        meaning_refusal(text, original, said, own, keep)
        or moved_refusal(text, said, own)
        or names_refusal(text, said)
    )
    if why:
        return why
    if any(
        len(f) >= 3 and f not in own_keys and _has(new, f) and not _has(allowed, f)
        for f in universe.get("fields", ())
    ):
        return FIELD_ADDED
    return None


def text_refusal(text, original: str, own: list[str], contract: bool, universe: dict, keep: bool = True,
                 said: str | None = None) -> str | None:  # fmt: skip
    """None when `text` may replace `original` (the draft); else the reason it may not."""
    t = _form(text)
    return form_refusal(t, contract, own) or content_refusal(
        t, original, own, universe, keep, said
    )


def said_of(row: dict) -> str:
    """Everything the editor was shown of a row: its request and, for a row of several points, each point's own words (`shown`)."""
    lines = row.get("lines") or []
    return "\n".join(
        [
            row["request"],
            *(str(ln.get("ask") or "")[:LINE_WORDS] for ln in lines if len(lines) > 1),
        ]
    )


def _whole_kept(parts: list[str], original: str, own: list[str]) -> str | None:
    """A split's parts together keep every number, (number, unit), identifier and own field name of the row's draft."""
    joined = "\n".join(parts)
    if _numbers(original) - _numbers(joined):
        return NUMBER_LOST
    m_joined, m_old = _measures(joined), _measures(original)
    if m_joined is None or m_old is None or m_old - m_joined:
        return UNIT
    if _identifiers(original) - _identifiers(joined):
        return STANDARD
    old, new = fold(original), fold(joined)
    if any(_has(old, f) and not _has(new, f) for f in {fold(x) for x in own}):
        return FIELD_LOST
    return (
        MEANING
        if _fewer(
            _words(_COMPARE, _without(original, own)),
            _words(_COMPARE, _without(joined, own)),
        )
        else None
    )


# ------------------------------------------------------------------ the proposals


def family(cls: str) -> str:
    return FAMILIES.get(cls, cls)


def _linked(rows: list[dict]) -> bool:
    """Every row reaches every other through rows that share a page, a field (exact folded name) or a standard clause."""

    def shares(a: dict, b: dict) -> bool:
        return bool(
            set(a["pages"]) & set(b["pages"])
            or {fold(f) for f in a["fields"]} & {fold(f) for f in b["fields"]}
            or {tuple(c) for c in a["cites"]} & {tuple(c) for c in b["cites"]}
        )

    seen, todo = {0}, [0]
    while todo:
        i = todo.pop()
        for j, r in enumerate(rows):
            if j not in seen and shares(rows[i], r):
                seen.add(j)
                todo.append(j)
    return len(seen) == len(rows)


#: Where a joined row goes: a please-confirm row joined with a comment on the same subject becomes part of that comment.
def target_part(rows: list[dict]) -> str:
    return "comment" if any(r["part"] == "comment" for r in rows) else rows[0]["part"]


def _mixable(rows: list[dict]) -> str | None:
    """Why these rows may not become one, or None: never a value code compared; the comments among them of one class family, and
    the please-confirm rows among them of one family too (a please-confirm row may join the comment that asks the same thing)."""
    if any(r["compared"] for r in rows):
        return CODE
    for part in ("comment", "confirmation"):
        if len({family(r["class"]) for r in rows if r["part"] == part}) > 1:
            return CLASS
    if not _linked(rows):
        return UNLINKED
    return None


def _move(
    prop, by_id: dict, used: set, universe: dict
) -> tuple[dict | None, str | None]:
    """MOVE points of one row (a row that lists many asks) into the rows that already ask the same thing: each target gets ONE
    request covering what it asked and the points it takes; the row keeps the rest (`rest`), or goes when nothing is left. Every
    point stays in exactly one row; together the requests keep everything the moved row's request said."""
    row = by_id.get(str(prop.get("row"))) if isinstance(prop, dict) else None
    into = prop.get("into") if isinstance(prop, dict) else None
    if (
        row is None
        or not isinstance(into, list)
        or not into
        or not all(isinstance(t, dict) for t in into)
    ):
        return None, UNKNOWN
    targets = [by_id.get(str(t.get("row"))) for t in into]
    if (
        any(t is None for t in targets)
        or len({t["id"] for t in targets}) != len(targets)
        or row in targets
    ):
        return None, UNKNOWN
    if used & {row["id"], *(t["id"] for t in targets)}:
        return None, TWICE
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
    rest_lines = sorted(set(row["key"]) - set(moved))
    texts, made = [], []
    for t, g, prop_t in zip(targets, groups, into, strict=True):
        piece = _piece(row, g, by_n)
        why = _mixable([t, piece])
        if why:
            return None, why
        own = [*t["fields"], *piece["fields"]]
        why = text_refusal(
            prop_t.get("request"), "\n".join([t["request"], *piece["fields"]]), own, t["contract"] and row["contract"],
            universe, said="\n".join([said_of(t), said_of(row)]),
        )  # fmt: skip
        if why:
            return None, why
        texts.append(_form(prop_t["request"]))
        made.append(
            {
                "part": target_part([t, piece]),
                "lines": sorted({*t["key"], *g}),
                "request": texts[-1],
            }
        )
    if rest_lines:
        rest = prop.get("rest")
        own = [by_n[n]["field"] for n in rest_lines if by_n.get(n, {}).get("field")]
        why = text_refusal(
            rest,
            row["request"],
            own,
            row["contract"],
            universe,
            keep=False,
            said=said_of(row),
        )
        if why:
            return None, why
        texts.append(_form(rest))
        made.append({"part": row["part"], "lines": rest_lines, "request": texts[-1]})
    why = _whole_kept(texts, row["request"], row["fields"])
    if why:
        return None, why
    return {"kind": "move", "part": row["part"], "from": [row["key"], *(t["key"] for t in targets)],
            "from_parts": [row["part"], *(t["part"] for t in targets)], "parts": made}, None  # fmt: skip


def _piece(row: dict, lines: list[int], by_n: dict) -> dict:
    """The moved points of `row` as a row of their own (for the link and class checks)."""
    got = [by_n[n] for n in lines]
    return {**row, "id": row["id"] + "*", "key": lines, "lines": got, "cites": [],
            "fields": list(dict.fromkeys(ln["field"] for ln in got if ln["field"])),
            "pages": sorted({ln["page"] for ln in got if ln["page"] is not None})}  # fmt: skip


def _join(
    prop, by_id: dict, used: set, universe: dict
) -> tuple[dict | None, str | None]:
    ids = prop.get("rows") if isinstance(prop, dict) else None
    if (
        not isinstance(ids, list)
        or len(ids) < 2
        or len(set(map(str, ids))) != len(ids)
        or any(str(i) not in by_id for i in ids)
    ):
        return None, UNKNOWN
    rows = [by_id[str(i)] for i in ids]
    if used & {r["id"] for r in rows}:
        return None, TWICE
    why = _mixable(rows)
    if why:
        return None, why
    own = [f for r in rows for f in r["fields"]]
    original = "\n".join(r["request"] for r in rows)
    said = "\n".join(said_of(r) for r in rows)
    why = text_refusal(
        prop.get("request"),
        original,
        own,
        all(r["contract"] for r in rows),
        universe,
        said=said,
    )
    if why:
        return None, why
    lines = sorted(n for r in rows for n in r["key"])
    return {"kind": "join", "part": target_part(rows), "from": [r["key"] for r in rows], "from_parts": [r["part"] for r in rows],
            "lines": lines, "request": _form(prop["request"])}, None  # fmt: skip


def _split(
    prop, by_id: dict, used: set, universe: dict
) -> tuple[dict | None, str | None]:
    row = by_id.get(str(prop.get("row"))) if isinstance(prop, dict) else None
    if row is None:
        return None, UNKNOWN
    if row["id"] in used:
        return None, TWICE
    parts = prop.get("parts")
    if (
        not isinstance(parts, list)
        or len(parts) < 2
        or not all(isinstance(p, dict) for p in parts)
    ):
        return None, LINES
    groups = [p.get("lines") for p in parts]
    if not all(
        isinstance(g, list)
        and g
        and all(isinstance(n, int) and not isinstance(n, bool) for n in g)
        for g in groups
    ):
        return None, LINES
    flat = [n for g in groups for n in g]
    if len(flat) != len(set(flat)) or set(flat) != set(row["key"]):
        return None, LINES
    by_n = {ln["n"]: ln for ln in row["lines"]}
    texts = []
    for p, g in zip(parts, groups, strict=True):
        own = [by_n[n]["field"] for n in g if by_n.get(n, {}).get("field")]
        why = text_refusal(
            p.get("request"),
            row["request"],
            own,
            row["contract"],
            universe,
            keep=False,
            said=said_of(row),
        )
        if why:
            return None, why
        texts.append(_form(p["request"]))
    why = _whole_kept(texts, row["request"], row["fields"])
    if why:
        return None, why
    out = [
        {"lines": sorted(g), "request": t} for g, t in zip(groups, texts, strict=True)
    ]
    return {
        "kind": "split",
        "part": row["part"],
        "from": row["key"],
        "parts": out,
    }, None


def _rewrite(
    prop, by_id: dict, used: set, universe: dict
) -> tuple[dict | None, str | None]:
    row = by_id.get(str(prop.get("row"))) if isinstance(prop, dict) else None
    if row is None:
        return None, UNKNOWN
    if row["id"] in used:
        return None, TWICE
    why = text_refusal(
        prop.get("request"),
        row["request"],
        row["fields"],
        row["contract"],
        universe,
        said=said_of(row),
    )
    if why:
        return None, why
    text = _form(prop["request"])
    if text == _form(row["request"]):
        return None, None  # no change: nothing applied, nothing refused
    return {
        "kind": "rewrite",
        "part": row["part"],
        "lines": row["key"],
        "request": text,
    }, None


def checked(
    answer: dict, rows: list[dict], universe: dict
) -> tuple[list[dict], dict[str, int]]:
    """(the changes code accepts, {reason: how many proposals were refused}). Joins first, then moves, splits, rewrites; a row takes
    part in one change at most (a later proposal that names it again is refused)."""
    by_id = {r["id"]: r for r in rows}
    used: set[str] = set()
    changes: list[dict] = []
    refused: dict[str, int] = {}
    for key, check, ids in (
        ("joins", _join, lambda p: [str(i) for i in p.get("rows") or []]),
        (
            "moves",
            _move,
            lambda p: [
                str(p.get("row")),
                *(
                    str(t.get("row"))
                    for t in p.get("into") or []
                    if isinstance(t, dict)
                ),
            ],
        ),
        ("splits", _split, lambda p: [str(p.get("row"))]),
        ("rewrites", _rewrite, lambda p: [str(p.get("row"))]),
    ):
        props = answer.get(key) if isinstance(answer, dict) else None
        for prop in props if isinstance(props, list) else []:
            change, why = (
                check(prop, by_id, used, universe)
                if isinstance(prop, dict)
                else (None, UNKNOWN)
            )
            if change is not None:
                changes.append(change)
                used |= set(ids(prop))
            elif why:
                refused[why] = refused.get(why, 0) + 1
    return changes, refused
